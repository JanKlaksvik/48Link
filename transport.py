# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""48Link • C-Kermit adapter. Never sends a REMOTE HOST or a purge command."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager, nullcontext
import errno
import fcntl
from functools import partial
import os
from pathlib import Path
import pty
import re
import shutil
import stat
import subprocess
import tempfile
import termios
import threading
import time
import tty

from core import CURRENT_DIRECTORY, Entry, Listing, Issue, classify, read_small, check_name, new_name
from bundled_engine import snap_runtime
from i18n import translate
import serial_guard

PORT = re.compile(r"/dev/tty(USB|ACM|S)([0-9]+)")
DIRECTORY_HEADER = re.compile(
    r"(?P<path>\{[ \t]*HOME(?:[ \t]+[^\s{}\x00-\x1f\x7f]+)*[ \t]*\})(?:[ \t]+[0-9]+(?:\.5)?)?"
)
ROW = re.compile(r"(\S+)\s+([0-9]+(?:[.,][0-9]+)?)\s+(.+?)\s+([0-9]+[.,]?)")
OK = "48LINK_JOB_COMPLETE"
SEND_FAILED = "48LINK_SEND_FAILED"
LIST_STATS = "48LINK_LIST_STATS"
LIST_COUNTERS = re.compile(rb"^" + LIST_STATS.encode("ascii") + rb" (\d{1,10}) (\d{1,10}) (\d{1,10})\r?$", re.M)


def ports():
    families = {"USB": 0, "ACM": 1, "S": 2}
    devices = []
    for path in Path("/dev").glob("tty*"):
        match = PORT.fullmatch(str(path))
        if not match:
            continue
        family, number = match.groups()
        try:
            if path.is_symlink() or not path.is_char_device():
                continue
            if family == "S" and not (Path("/sys/class/tty") / path.name / "device/driver").exists():
                continue
        except OSError:
            # The device can disappear or be hidden by confinement during enumeration.
            continue
        devices.append((families[family], int(number), str(path)))
    return [path for _, _, path in sorted(devices)]


def parse_listing(raw, *, require_content=False):
    name = CURRENT_DIRECTORY
    items, unknown = [], []
    for text in raw.decode("latin1").splitlines():
        line = text.strip()
        if not line:
            continue
        if line.startswith("{"):
            header = DIRECTORY_HEADER.fullmatch(line)
            if header and name == CURRENT_DIRECTORY and not items:
                # The GX can append a free-byte count that varies between listings.
                name = header["path"]
            else:
                unknown.append(line[:180])
            continue
        if re.fullmatch(r"Name\s+(Length|Size|Bytes)\s+Type\s+(Checksum|CRC)", line, re.I):
            continue
        if re.fullmatch(r"[-= ]{3,}", line) or re.fullmatch(r"\d+([.,]\d+)?\s+bytes?\s+free\.?", line, re.I):
            continue
        fields = ROW.fullmatch(line)
        if not fields:
            unknown.append(line[:180])
            continue
        key, size, kind, checksum = fields.groups()
        items.append(Entry(key, float(size.replace(",", ".")), kind, checksum))
    if unknown and not items:
        raise Issue(translate("Transport", "Unrecognized response from the Kermit server. "
                              "No objects were transferred.\n{details}").format(details="\n".join(unknown[:4])))
    if not items and name == CURRENT_DIRECTORY:
        missing = translate("Transport", "The response contains no directory header or object entries.")
        if require_content:
            raise Issue(missing)
        unknown.append(missing)
    return Listing(tuple(items), name, tuple(unknown))


def job(port, action, name="", mode="BIN"):
    if not PORT.fullmatch(port):
        raise Issue(translate("Transport", "Select a USB serial port or an RS-232 port."))
    return _script(port, action, name, mode)


def _script(port, action, name, mode, emulator=False):
    if mode not in {"BIN", "ASC"}:
        raise Issue(translate("Transport", "Unknown transfer mode."))
    if action in ("get", "send"):
        check_name(name)
    commands = {"list": "remote directory > index.dat", "get": f"get {name} result.dat",
                "send": f"send payload.dat {name}", "finish": "finish", "probe": "echo TEST_PORT"}
    lines = ["set exit warning off", "set take error on", "set modem type none",
             "set carrier-watch off", "set line " + port, "set speed 9600",
             "set flow none", "set parity none", "set block-check 3", "set prefixing all",
             "set receive pathnames off", "set file names literal", "set transfer mode manual",
             "set file type " + ("binary" if mode == "BIN" else "text")]
    if action == "send" and mode == "BIN" and not emulator:
        # Setup errors must abort before SEND. Only the transfer has a failure handler.
        lines.extend(["set window-size 1", "set retry 3", "set send pause 100",
                      "set send packet-length 40", "set take error off", commands[action],
                      "if fail goto send_failed", "echo " + OK, "exit 0",
                      ":send_failed", rf"echo {SEND_FAILED} \v(xfermsg)", "statistics /brief", "exit 1"])
    else:
        if action == "list":
            lines.append(rf"define on_exit echo {LIST_STATS} \v(xfer_retransmits) \v(xfer_badpackets) \v(xfer_timeouts)")
        if emulator and action == "send":
            lines.append("set send packet-length 80")
        lines.extend([commands[action], "if fail exit 1", "echo " + OK, "exit 0"])
    return "\n".join(lines) + "\n"


def _failure_details(log):
    # Keep the reason even when progress output or statistics exceed the usual log excerpt.
    failure = re.search(rf"^{SEND_FAILED}\b(.*)$", log, re.MULTILINE)
    if not failure:
        return log[-700:]
    reason = failure[1].strip() or log[:failure.start()].rstrip()[-700:]
    statistics = log[failure.end():].strip()
    return (reason + "\n" + statistics).strip()


class PrivatePTY:
    """One user-owned wire between a managed emulator process and C-Kermit."""

    def __init__(self):
        self._lock = threading.Lock()
        self._operation = threading.RLock()
        self._loaned = False
        self.inherit_slave = snap_runtime()
        self.cancel_event = threading.Event()
        self.master, self.slave = pty.openpty()
        try:
            os.fchmod(self.slave, 0o600)
            if self.inherit_slave:
                # This session already holds both ends. Refuse any later pathname opens.
                fcntl.ioctl(self.slave, termios.TIOCEXCL)
            tty.setraw(self.slave)
            self.device_path()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        with self._lock:
            self.cancel_event.set()
            if self.master >= 0:
                os.close(self.master)
                os.close(self.slave)
                self.master = self.slave = -1

    def _validated_path(self):
        if self.slave < 0:
            raise Issue(translate("Transport", "The emulator serial session has ended."))
        try:
            path = os.ttyname(self.slave)
            node = os.lstat(path)
            held = os.fstat(self.slave)
        except OSError as exc:
            raise Issue(translate("Transport", "The private emulator serial port is unavailable.")) from exc
        if (not re.fullmatch(r"/dev/pts/[0-9]+", path) or not stat.S_ISCHR(node.st_mode)
                or not os.path.samestat(node, held) or node.st_uid != os.getuid()
                or stat.S_IMODE(node.st_mode) != 0o600):
            raise Issue(translate("Transport", "The emulator serial port failed its ownership or identity check."))
        return path

    def device_path(self):
        with self._lock:
            return self._validated_path()

    @contextmanager
    def kermit_operation(self):
        if not self.inherit_slave:
            yield
            return
        if not self._operation.acquire(blocking=False):
            raise Issue(translate("Transport", "Another Kermit operation is using this emulator session."))
        try:
            yield
        finally:
            self._operation.release()

    @contextmanager
    def job_port(self):
        # close() may run during child startup. Pin the exact endpoint for the
        # lifetime of the job, without blocking shutdown from signaling cancellation.
        with self.kermit_operation():
            with self._lock:
                path = self._validated_path()
                if self.inherit_slave:
                    # The operation lock is reentrant for the preflight and SEND,
                    # but even its owner may lend only one descriptor at a time.
                    if self._loaned:
                        raise Issue(translate("Transport", "Another Kermit operation is using this emulator session."))
                    held = fcntl.fcntl(self.slave, fcntl.F_DUPFD_CLOEXEC, 3)
                    self._loaned = True
                else:
                    held = os.dup(self.master)  # Keep the slave pathname from being recycled.
            try:
                yield held if self.inherit_slave else path
            finally:
                with self._lock:
                    os.close(held)
                    self._loaned = False


class TransferTimeout(Issue):
    """C-Kermit exceeded its host-side operation deadline."""


class SerialPortError(Issue):
    def __init__(self, code, message):
        super().__init__(message)
        self.errno = code


class KermitFailure(Issue):
    def __init__(self, message, details):
        super().__init__(f"{message}\n{details}")
        self.details = details


class UploadInterrupted(Issue):
    """The SEND was attempted. Its outcome must be checked before retrying."""


def _check_uucp_lock(port):
    # Strict confinement permits reading the directory, but not the lockfiles.
    # Leave even a stale lock to the program or operator that owns it.
    try:
        locks = os.listdir("/run/lock")
    except OSError as exc:
        raise Issue(translate("Transport", "Cannot check the serial lock directory: {error}").format(error=exc)) from exc
    if "LCK.." + Path(port).name in locks:
        raise SerialPortError(errno.EBUSY, translate("Transport", "A serial lock already exists for {port}.").format(port=port))


def _configure_physical_line(fd, saved):
    frame_mask = (termios.CSIZE | termios.PARENB | termios.PARODD | termios.CSTOPB |
                  termios.CRTSCTS | termios.CLOCAL | termios.CREAD)
    frame = termios.CS8 | termios.CLOCAL | termios.CREAD
    mode = saved.copy()
    mode[0] = mode[1] = mode[3] = 0  # Raw input/output, including no XON/XOFF.
    mode[2] = (mode[2] & ~frame_mask) | frame
    mode[4] = mode[5] = termios.B9600
    mode[6] = saved[6].copy()
    mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
    termios.tcsetattr(fd, termios.TCSANOW, mode)
    # Some drivers accept tcsetattr but discard unsupported changes.
    actual = termios.tcgetattr(fd)
    if (actual[2] & frame_mask != frame or actual[4:6] != mode[4:6] or
            actual[0] or actual[1] & termios.OPOST or actual[3] or
            actual[6][termios.VMIN] != 1 or actual[6][termios.VTIME] != 0):
        raise Issue(translate("Transport", "The serial adapter did not accept raw 9600 baud, 8N1 without flow control."))
    os.set_blocking(fd, True)


@contextmanager
def _open_physical_serial(port, trace=None):
    """Hold the selected Linux tty until the operation's C-Kermit children exit."""
    if not PORT.fullmatch(port):
        raise Issue(translate("Transport", "Select a USB serial port or an RS-232 port."))
    cleanup = ExitStack()
    completed = False
    try:
        try:
            node = os.lstat(port)
            if not stat.S_ISCHR(node.st_mode):
                raise Issue(translate("Transport", "The selected serial port is not a character device."))
            _check_uucp_lock(port)
            flags = os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
            if trace:
                trace.mark("tty opening")
            fd = os.open(port, flags)
            if fd < 3:
                low_fd = fd
                try:
                    fd = fcntl.fcntl(low_fd, fcntl.F_DUPFD_CLOEXEC, 3)
                finally:
                    # The original descriptor occupied a standard stream.
                    os.close(low_fd)
            cleanup.callback(os.close, fd)
            opened = os.fstat(fd)
            if not os.path.samestat(node, opened) or node.st_rdev != opened.st_rdev or not os.isatty(fd):
                raise Issue(translate("Transport", "The serial port changed or is not a terminal."))
            # flock arbitrates between simultaneous opens before either caller can
            # set TIOCEXCL. TIOCEXCL then prevents new opens by ordinary tty users.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.ioctl(fd, termios.TIOCEXCL)
            cleanup.callback(fcntl.ioctl, fd, termios.TIOCNXCL)
            _check_uucp_lock(port)

            saved = termios.tcgetattr(fd)
            if trace:
                trace.serial("tty locked", fd)
                cleanup.callback(trace.serial, "after restore attempt", fd)
            # Arm a second holder before changing the line. The GUI still
            # restores on normal exits, including cancellation and child failure.
            lease = cleanup.enter_context(serial_guard.supervise(fd))
            cleanup.callback(lease.restore, saved)
            _configure_physical_line(fd, saved)
            if trace:
                trace.serial("raw 9600 8N1 configured", fd)
        except (OSError, termios.error) as exc:
            code = exc.args[0] if exc.args else None  # termios.error can lack the errno attribute.
            if code in (errno.EBUSY, errno.EAGAIN):
                raise SerialPortError(code, translate("Transport", "The serial port {port} is in use.").format(port=port)) from exc
            raise SerialPortError(code, translate("Transport", "Could not open or configure {port}: {reason}").format(
                port=port, reason=exc)) from exc
        yield fd
        completed = True
    finally:
        # ExitStack attempts every cleanup, even if a USB unplug prevents a tty
        # ioctl. Preserve a transfer/cancellation error when cleanup also fails.
        try:
            cleanup.close()
            if trace:
                trace.mark("tty cleanup complete")
        except (OSError, termios.error) as exc:
            if trace:
                trace.mark("tty cleanup error")
            if completed:
                raise Issue(translate("Transport", "Could not restore {port}: {reason}").format(
                    port=port, reason=exc)) from exc


class Kermit:
    demo = False

    def __init__(self, port):
        self.title = self.port = port
        self.cancel_event = threading.Event()
        self.list_stats = None
        self.trace = None

    def _execute(self, action, name="", data=None, *, _physical_fd=None):
        if action == "list":
            self.list_stats = None
        mode = classify(data) if data is not None else "BIN"
        if self.cancel_event.is_set():
            raise Issue(translate("Transport", "Transfer canceled. Check the current directory on the calculator "
                                  "before trying again."))
        exe = shutil.which("kermit")
        if exe is None:
            raise Issue(translate("Transport", "C-Kermit is missing. Install it with sudo apt install ckermit."))
        if _physical_fd is None:
            script_context = self._job_script(action, name, mode)
        else:
            script_context = nullcontext((_script(str(_physical_fd), action, name, mode), (_physical_fd,)))
        with script_context as (script, pass_fds):
            return self._run(exe, action, script, data, pass_fds=pass_fds)

    @contextmanager
    def _job_script(self, action, name, mode):
        script = job(self.port, action, name, mode)
        if snap_runtime():
            with _open_physical_serial(self.port, self.trace) as fd:
                yield _script(str(fd), action, name, mode), (fd,)
            return
        serial = Path(self.port)
        try:
            node = serial.lstat()
        except OSError as exc:
            raise SerialPortError(exc.errno, str(exc)) from exc
        if not stat.S_ISCHR(node.st_mode):
            raise Issue(translate("Transport", "The selected serial port is not a character device."))
        if not os.access(serial, os.R_OK | os.W_OK):
            raise SerialPortError(errno.EACCES, translate("Transport", "Permission denied for {port}. See Help for dialout group access. "
                                                         "Run 48Link as your regular user.").format(port=serial))
        yield script, ()

    def _recovery_hint(self):
        return translate("Transport", "Check the serial port, select Wire at 9600 baud on the calculator, "
                         "and start the Kermit server.")

    def _run(self, exe, action, script, data, *, pass_fds=()):
        trace = self.trace if action in ("list", "finish") else None
        lease = serial_guard.current(pass_fds)
        if lease:
            lease.check()
        with tempfile.TemporaryDirectory(prefix="48link-", dir=lease.directory if lease else None) as tmp, ExitStack() as cleanup:
            work = Path(tmp)
            if trace and cleanup.enter_context(trace.capture(work)):
                script = script.replace("set take error on\n", "set take error on\nlog packets events.pipe\n", 1)
            (work / "job.ksc").write_text(script, encoding="ascii")
            if data is not None:
                (work / "payload.dat").write_bytes(data)
            # The peer cannot supply a command-line argument or choose a local destination.
            if self.cancel_event.is_set():
                raise Issue(translate("Transport", "The operation was canceled."))
            if trace:
                trace.mark("C-Kermit starting")
            command = [exe, "-Y", "-C", "take job.ksc,exit 1"]
            inherited = pass_fds
            if lease:
                command = lease.command(command)
                inherited = (*pass_fds, lease.request, lease.reply)
            proc = subprocess.Popen(
                command, cwd=work,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                pass_fds=inherited,
                env={**os.environ, "LC_ALL": "C", "TERM": "dumb"},
            )
            output = b""
            try:
                if trace:
                    trace.mark(f"C-Kermit started pid={proc.pid}")
                until = time.monotonic() + (30 if action in ("list", "finish", "probe") else 600)
                while True:
                    try:
                        output = proc.communicate(timeout=0.03 if lease else 0.15)[0]
                        break
                    except subprocess.TimeoutExpired:
                        if lease:
                            try:
                                lease.check()
                            except OSError:
                                proc.kill()
                                proc.wait()
                                raise
                        if self.cancel_event.is_set():
                            if trace:
                                trace.mark("host cancellation")
                            message = translate("Transport", "The operation was canceled.")
                            raise Issue(f"{message} {self._recovery_hint()}")
                        if time.monotonic() > until:
                            if trace:
                                trace.mark("host deadline")
                            message = translate("Transport", "The operation timed out.")
                            raise TransferTimeout(f"{message} {self._recovery_hint()}")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        if trace:
                            trace.mark("C-Kermit kill")
                        proc.kill()
                    output = proc.communicate()[0]
                if trace:
                    cleanup.close()  # Drain the packet pipe before reporting the final counters.
                    trace.mark(f"C-Kermit exited status={proc.returncode}")
                    if pass_fds:
                        trace.serial("child released tty", pass_fds[0])
                if action == "list":
                    counters = LIST_COUNTERS.search(output)
                    if counters:
                        self.list_stats = tuple(map(int, counters.groups()))
                        output = output[:counters.start()] + output[counters.end():]
                    if trace:
                        trace.mark(f"final xfer (retransmits, damaged, timeouts)={self.list_stats}")
            if lease:
                lease.check()
            log = output.decode("utf-8", "replace").strip()
            if proc.returncode or OK not in (s.strip() for s in log.splitlines()):
                message = translate("Transport", "C-Kermit did not complete the operation.")
                raise KermitFailure(f"{message} {self._recovery_hint()}", _failure_details(log))
            if action in ("list", "get"):
                target = work / ("index.dat" if action == "list" else "result.dat")
                if not target.exists():
                    raise Issue(translate("Transport", "C-Kermit reported success, but the received file is missing."))
                if trace:
                    trace.mark("directory file received")
                return read_small(target)

    def listing(self):
        return parse_listing(self._execute("list"), require_content=True)

    def _upload_port(self):
        if not snap_runtime():
            return nullcontext()
        if self.cancel_event.is_set():
            raise Issue(translate("Transport", "The operation was canceled."))
        return _open_physical_serial(self.port)

    def send(self, name, data, *, expected_path=None):
        attempted = False
        try:
            # The Snap physical transport retains exclusive ownership between its
            # final directory check and the single SEND, including across processes.
            with self._upload_port() as fd:
                execute = self._execute if fd is None else partial(self._execute, _physical_fd=fd)
                current = self.listing() if fd is None else parse_listing(execute("list"), require_content=True)
                if expected_path is not None and current.path != expected_path:
                    raise Issue(translate("Transport", "The calculator directory changed before the upload."))
                new_name(current, name)
                attempted = True
                execute("send", name, data)
        except (Issue, OSError) as error:
            if not attempted or expected_path is None:
                raise
            raise UploadInterrupted(translate(
                "Transport", "Upload outcome unknown for {name}. Inspect the destination before retrying.\n{reason}"
            ).format(name=name, reason=error)) from error

    def readback(self, name):
        """Bounded wire bytes, retained even if a corrupt object lost its format header."""
        return self._execute("get", name)

    def get(self, name):
        data = self.readback(name)
        classify(data)
        return data

    def disconnect(self):
        self._execute("finish")


class EmulatorKermit(Kermit):
    def __init__(self, endpoint: PrivatePTY, profile):
        super().__init__(endpoint.device_path())
        self.endpoint = endpoint
        self.cancel_event = endpoint.cancel_event
        self.emulator_profile = Path(profile).resolve()
        self.title = translate("Transport", "HP48GX Emulator")

    @contextmanager
    def _job_script(self, action, name, mode):
        with self.endpoint.job_port() as port:
            script = _script(str(port), action, name, mode, emulator=True)
            yield script, (port,) if self.endpoint.inherit_slave else ()

    def _upload_port(self):
        # Keep the last overwrite check and its SEND under the same session owner.
        return self.endpoint.kermit_operation()

    def _recovery_hint(self):
        return translate("Transport", "Check the emulator state and reconnect to its Kermit server.")
