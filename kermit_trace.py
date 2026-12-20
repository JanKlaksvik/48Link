# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Opt-in directory diagnostics. Only protocol metadata leaves the private pipe."""
from array import array
from collections import Counter, deque
from contextlib import contextmanager, ExitStack
import fcntl
import os
import re
import termios
import threading
from time import monotonic_ns


# C-Kermit 10 packet log: direction, sequence, seconds, ^A, length, sequence, type.
# A capital S denotes a retransmission. Never copy arbitrary fields or packet bodies.
PACKET = re.compile(rb"^([sSr])-(\d{2})-\d+-\^A..([ISGNXYDZBEF])")
NOTICE = re.compile(rb"^[rs#]-(?:xx|\d+)-\d+-<([^>]+)>$")
PHASES = {"I": "initialization", "G": "command", "S": "negotiation",
          "X": "directory header", "D": "directory data", "Z": "end of file",
          "B": "end of transaction", "E": "error"}


def _read_int(fd, request):
    value = array("i", [0])
    try:
        fcntl.ioctl(fd, request, value)
    except OSError:
        return None
    return value[0]


class DirectoryTrace:
    """One Connect, Refresh or Disconnect. The UI retains bounded, in-memory records."""

    def __init__(self, operation):
        self.lines = deque(maxlen=4096)
        self.counts = Counter()
        self.phase = "setup"
        self.last_received = None
        self.packets = 0
        self.mark(operation)

    def mark(self, event):
        self.lines.append(f"{monotonic_ns()} ns  {event}")

    def problem(self, event):
        self.counts[event] += 1
        self.mark(event)

    def serial(self, stage, fd):
        try:
            hupcl = int(bool(termios.tcgetattr(fd)[2] & termios.HUPCL))
        except (OSError, termios.error):
            hupcl = "?"
        signals = _read_int(fd, termios.TIOCMGET)
        if signals is None:
            pins = "DTR/RTS unavailable"
        else:
            pins = f"DTR={int(bool(signals & termios.TIOCM_DTR))} RTS={int(bool(signals & termios.TIOCM_RTS))}"
        rx = _read_int(fd, termios.FIONREAD)
        tx = _read_int(fd, termios.TIOCOUTQ)
        self.mark(f"{stage}  HUPCL={hupcl} {pins}  "
                  f"queued bytes RX={rx if rx is not None else '?'} TX={tx if tx is not None else '?'}")

    def packet(self, line):
        match = PACKET.match(line)
        if match:
            self.packets += 1
            flag, seq, kind = match.groups()
            kind = kind.decode("ascii")
            self.phase = PHASES.get(kind, self.phase)
            direction = "RX" if flag == b"r" else "TX"
            event = f"{self.phase}  {direction} {kind}{int(seq)}"
            if direction == "RX":
                # FINISH normally receives Y0 for both I0 and G0.
                identity = (self.phase, kind, seq)
                if self.last_received == identity:
                    event += " repeated"
                    self.counts["repeated RX type and sequence"] += 1
                self.last_received = identity
            if flag == b"S":
                event += " retransmit"
                self.counts["retransmit"] += 1
            if kind == "N":
                event += " NAK"
                self.counts["NAK"] += 1
            if kind == "E":
                self.counts["error"] += 1
            if kind in ("I", "S", "Y") and seq == b"00" and self.phase in ("initialization", "negotiation"):
                # CHKT is parameter 8 of an init exchange. Emit only known codes.
                check = line[match.end() + 7:match.end() + 8]
                if check in (b"1", b"2", b"3"):
                    event += " block-check=" + check.decode("ascii")
            self.mark(event)
            return

        notice = NOTICE.fullmatch(line.rstrip(b"\r\n"))
        token = notice[1] if notice else b""
        if token == b"timeout":
            reason = "timeout"
        elif token == b"reconstructed":
            reason = "packet reconstructed"
        elif token == b"crunched:chklen":
            reason = "invalid check length"
        elif token.startswith(b"crunched:chk"):
            reason = "checksum rejection"
        elif token.startswith(b"crunched"):
            reason = "damaged packet"
        elif token == b"echo:ignored":
            reason = "echo ignored"
        else:
            reason = "unrecognized packet event"
        self.counts[reason] += 1
        self.mark(f"{self.phase}  {reason}")

    def _consume(self, stream):
        try:
            while line := stream.readline(32768):
                self.packet(line)
        except OSError:
            self.problem("Packet trace interrupted")

    @contextmanager
    def capture(self, work):
        # An open writer keeps the reader alive across child startup. Once the
        # process has exited, closing that writer lets the reader drain to EOF.
        with ExitStack() as cleanup:
            path = work / "events.pipe"
            try:
                os.mkfifo(path, 0o600)
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                stream = cleanup.enter_context(os.fdopen(fd, "rb"))
                os.set_blocking(fd, True)
                keep = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                try:
                    reader = threading.Thread(target=self._consume, args=(stream,), name="48Link packet trace")
                    reader.start()
                    cleanup.callback(reader.join)
                finally:
                    cleanup.callback(os.close, keep)
            except (OSError, RuntimeError):
                self.problem("Packet trace unavailable")
                yield False
                return
            try:
                yield True
            finally:
                cleanup.close()
                if not self.packets:
                    self.problem("No packet events captured")
