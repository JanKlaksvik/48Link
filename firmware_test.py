# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Run one editor program on a newly booted private HP 48GX revision R."""
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import secrets
from pathlib import Path
import socket
import subprocess
import tempfile
import time

from bundled_engine import bundled_engine_path, snap_runtime, verified_gx_engine
from core import Issue, LIMIT, new_name, rpl
from emulator import READY, ROM_SHA256, _LETTER_KEYS, _server_keys, engine_unavailable
from i18n import translate
from integrity import compare_payload
from program_runner import RunObjects, require_object
from rpl_charset import escape_character
from rpl_test_suite import Case, MAX_STACK
from run_source import encode_program, parse_inputs
from tools.saturnus.private_control import ControlError, PrivateControl
from transport import EmulatorKermit, PrivatePTY, TransferTimeout

# Verified 48L-011B1 private build used in the revision R acceptance trials.
ENGINE_SIZE = 5598112
ENGINE_SHA256 = "f440f992370cb419a268ffd069f053fe5847f5ad026b5d926f87841a634294e9"


@dataclass(frozen=True)
class FirmwareConfig:
    executable: Path
    rom: Path

    def __post_init__(self):
        for name in ("executable", "rom"):
            object.__setattr__(self, name, Path(getattr(self, name)).expanduser().absolute())


@dataclass(frozen=True)
class Observation:
    actual: tuple[str, ...] | None
    error: str | None
    duration: float
    receipt_sha256: str = ""


class FirmwareFailure(Exception):
    def __init__(self, message, duration=0.0):
        super().__init__(message)
        self.duration = duration


class TestCancelled(FirmwareFailure):
    pass


class TestTimeout(FirmwareFailure):
    pass


class UnverifiedResult(FirmwareFailure):
    pass


# Revision R binary object prologs and list terminator, in Saturn nibble order.
_REAL, _STRING, _LIST, _END = 0x02933, 0x02A2C, 0x02A74, 0x0312B


def _invalid():
    return UnverifiedResult(translate("FirmwareTest", "The calculator returned an incomplete or unsupported binary result."))


class _Nibbles:
    """Bounded little-endian HP binary object reader. No calculator code is evaluated."""

    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def take(self, width):
        if self.pos + width > len(self.data) * 2:
            raise _invalid()
        value = 0
        for offset in range(width):
            at = self.pos + offset
            digit = (self.data[at // 2] >> (4 * (at % 2))) & 15
            value |= digit << (4 * offset)
        self.pos += width
        return value

    def bcd(self, count):
        digits = [self.take(1) for _ in range(count)]
        if any(d > 9 for d in digits):
            raise _invalid()
        return "".join(str(d) for d in reversed(digits))

    def real(self):
        exponent = int(self.bcd(3))
        if exponent >= 500:
            exponent -= 1000
        mantissa = self.bcd(12)
        sign = self.take(1)
        if sign not in (0, 9) or exponent < -499:
            raise _invalid()
        if mantissa[0] == "0":
            if int(mantissa) or exponent or sign:
                raise _invalid()
            return "0"
        digits = tuple(map(int, mantissa.rstrip("0")))
        return str(Decimal((int(sign == 9), digits, exponent - len(digits) + 1)))

    def string(self):
        if self.take(5) != _STRING:
            raise _invalid()
        size = self.take(5) - 5
        if not 0 <= size <= 2048 or size % 2:
            raise _invalid()
        return "".join(escape_character(f"\\{self.take(2):03}") for _ in range(size // 2))


def decode_receipt(data, token, rom):
    """Return deepest-first real numbers or the exact trapped firmware message."""
    if len(data) > LIMIT or not data.startswith(b"HPHP48-R"):
        raise _invalid()
    stream = _Nibbles(data[8:])
    if stream.take(5) != _LIST:
        raise _invalid()
    status = stream.string()
    if status == token + "ERR":
        error, actual = stream.string(), None
    elif status == token + "OK":
        if stream.take(5) != _LIST:
            raise _invalid()
        numbers = []
        while (tag := stream.take(5)) != _END:
            if len(numbers) >= MAX_STACK:
                raise _invalid()
            value = stream
            if tag != _REAL:
                # The GX can store embedded constants as five-nibble references
                # (e.g. zero at 2A2B4). Resolve only plain reals in fixed low
                # ROM. The caller has verified the complete revision R image.
                if tag >= 0x80000:
                    raise _invalid()
                value = _Nibbles(rom, tag)
                if value.take(5) != _REAL:
                    raise UnverifiedResult(translate("FirmwareTest", "The returned stack contains a non-real or unsupported object."))
            numbers.append(value.real())
        actual, error = tuple(numbers), None
    else:
        raise _invalid()
    if stream.take(5) != _END:
        raise _invalid()
    if stream.pos % 2 and stream.take(1) != 0:
        raise _invalid()
    if stream.pos != len(stream.data) * 2:
        raise _invalid()
    return actual, error


class _Deadline:
    """Shared predicate so C-Kermit observes cancellation and the execution deadline."""
    def __init__(self, cancelled):
        self.cancelled = cancelled
        self.began = None
        self.elapsed = 0.0
        self.until = time.monotonic() + 120
        self.executing = False
        self.process = None

    def duration(self):
        return time.monotonic() - self.began if self.executing else self.elapsed

    def is_set(self):
        return (self.cancelled.is_set() or time.monotonic() >= self.until
                or (self.process is not None and self.process.poll() is not None))

    def check(self):
        if self.cancelled.is_set():
            raise TestCancelled(translate("FirmwareTest", "The test was canceled."), self.duration())
        if self.process is not None and self.process.poll() is not None:
            raise FirmwareFailure(translate("FirmwareTest", "The private calculator exited unexpectedly."), self.duration())
        if time.monotonic() >= self.until:
            if self.executing:
                raise TestTimeout(translate("FirmwareTest", "The execution deadline expired before the calculator confirmed completion."), self.duration())
            raise FirmwareFailure(translate("FirmwareTest", "The private calculator setup or result transfer timed out."), self.duration())

    def start(self, seconds):
        self.began = time.monotonic()
        self.until = self.began + seconds
        self.executing = True

    def completed(self):
        self.check()
        self.elapsed = self.duration()
        self.executing = False
        self.until = time.monotonic() + 60


def _objects(listing):
    # A fresh cold HOME gives each run the same visible harness names.
    # Abort on collision instead of exposing a different directory to the test.
    return RunObjects(new_name(listing, "LTESTPROG"), new_name(listing, "LTESTDO"),
                      new_name(listing, "LTESTOUT"), secrets.token_hex(10).upper())


def _driver(names, inputs):
    # All results live in a single nonce-tagged envelope. Capture the full
    # actual stack before adding metadata. Never store over a user-created name.
    operation = " ".join((*inputs, names.program))
    return rpl("\n".join((
        r"\<< 1 RDZ",
        f"IFERR {operation}",
        f'THEN "{names.token}ERR" ERRM',
        f'ELSE DEPTH \\->LIST "{names.token}OK" SWAP END',
        f"2 \\->LIST HOME IF '{names.receipt}' VTYPE -1 SAME",
        f"THEN '{names.receipt}' STO ELSE DROP END",
        # GX renders the free-memory suffix using the current display mode.
        # Restore the baseline format after capturing the value and ERRM.
        r"STD -51 CF 3 TRANSIO -35 SF SERVER \>>",
    )))


def _tap(control, key, deadline):
    deadline.check()
    control.key_down(key)
    deadline.cancelled.wait(0.08)
    control.key_up(key)
    deadline.check()
    deadline.cancelled.wait(0.09)


@contextmanager
def _calculator(config, directory, deadline):
    """No load or save argument. All RAM belongs to this single child process."""
    startup = directory / "cold.keys"
    startup.write_text(_server_keys("ASC", False), encoding="ascii")
    logpath = directory / "saturnus.log"
    with PrivatePTY() as endpoint, logpath.open("xb") as log:
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        with parent, child:
            cmd = [config.executable, "run", "--model", "48gx", "--rom", config.rom,
                   "--serial", "stdio", "--control-fd", str(child.fileno()), "--keys", startup]
            proc = subprocess.Popen(cmd, cwd=directory, stdin=endpoint.master, stdout=endpoint.master,
                                    stderr=log, pass_fds=(child.fileno(),), close_fds=True)
            child.close()
            deadline.process = proc
            try:
                with PrivateControl(parent, timeout=1.5) as control:
                    with logpath.open("rb") as diagnostics:
                        while READY not in diagnostics.read(4096):
                            deadline.check()
                            deadline.cancelled.wait(0.05)
                            diagnostics.seek(0)
                    deadline.check()
                    status = control.status()
                    if (status.get("running") is not True or status.get("model") != "48gx"
                            or status.get("romSha256") != ROM_SHA256 or status.get("serial") != "stdio"
                            or status.get("control") != "socketpair"):
                        raise FirmwareFailure(translate("FirmwareTest", "Saturnus could not confirm the private HP48GX revision R target."))
                    link = EmulatorKermit(endpoint, directory)
                    link.cancel_event = deadline
                    yield control, link
                    deadline.check()
                    control.shutdown()
                    if proc.wait(timeout=3) != 0:
                        raise FirmwareFailure(translate("FirmwareTest", "The private calculator exited unexpectedly."))
            except (Issue, OSError, ControlError):
                deadline.check()
                raise
            finally:
                deadline.process = None
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def _upload(link, name, data):
    path = "{ HOME }"
    link.send(name, data, expected_path=path)
    require_object(link.listing(), path, name, "Program")
    if compare_payload(data, link.get(name)).state == "failed":
        raise FirmwareFailure(translate("FirmwareTest", "Program read-back did not match the upload."))


def run_case(config: FirmwareConfig, source: str, case: Case, cancelled) -> Observation:
    """Boot, execute and dispose. The case timeout includes the Kermit completion acknowledgment."""
    deadline = _Deadline(cancelled)
    deadline.check()
    try:
        reason = engine_unavailable()
        if reason:
            raise FirmwareFailure(reason)
        if snap_runtime():
            if config.executable != bundled_engine_path():
                raise FirmwareFailure(translate("FirmwareTest", "This Snap uses its bundled Saturnus engine for testing."))
        elif not verified_gx_engine(config.executable):
            if not config.executable.is_file() or config.executable.stat().st_size != ENGINE_SIZE:
                raise FirmwareFailure(translate("FirmwareTest", "Select the verified 48Link private Saturnus 0.12.1 executable."))
            with config.executable.open("rb") as binary:
                if hashlib.file_digest(binary, "sha256").hexdigest() != ENGINE_SHA256:
                    raise FirmwareFailure(translate("FirmwareTest", "Select the verified 48Link private Saturnus 0.12.1 executable."))
        version = subprocess.run([config.executable, "--version"], check=True, timeout=4,
                                 stdin=subprocess.DEVNULL, capture_output=True)
        if version.stdout.strip() != b"saturnus 0.12.1":
            raise FirmwareFailure(translate("FirmwareTest", "The tests require Saturnus 0.12.1 with private control."))
        path = Path(config.rom)
        if path.stat().st_size != 524288:
            raise FirmwareFailure(translate("FirmwareTest", "Select the verified HP48GX revision R ROM."))
        rom = path.read_bytes()
        if hashlib.sha256(rom).hexdigest() != ROM_SHA256:
            raise FirmwareFailure(translate("FirmwareTest", "Select the verified HP48GX revision R ROM."))
        inputs = parse_inputs(" ".join(case.inputs))
        program = encode_program(source)
        with tempfile.TemporaryDirectory(prefix="48link-rpl-test-") as directory:
            with _calculator(config, Path(directory), deadline) as (control, link):
                listing = link.listing()
                if listing.path != "{ HOME }" or listing.unknown:
                    raise FirmwareFailure(translate("FirmwareTest", "The test calculator did not start in HOME."))
                names = _objects(listing)
                _upload(link, names.program, program)
                _upload(link, names.driver, _driver(names, inputs))
                link.disconnect()
                for key in ("alpha", "alpha", *(_LETTER_KEYS[c] for c in names.driver)):
                    _tap(control, key, deadline)
                deadline.start(case.timeout)
                _tap(control, "enter", deadline)
                while True:
                    deadline.check()
                    try:
                        listing = link.listing()
                        break
                    except TransferTimeout:
                        # A long program may outlast one read-only directory request.
                        deadline.check()
                deadline.completed()
                try:
                    require_object(listing, "{ HOME }", names.receipt, "List")
                except Issue as exc:
                    raise UnverifiedResult(str(exc), deadline.duration()) from exc
                data = link.readback(names.receipt)
                actual, error = decode_receipt(data, names.token, rom)
        return Observation(actual, error, deadline.elapsed, hashlib.sha256(data).hexdigest())
    except FirmwareFailure as exc:
        exc.duration = deadline.duration()
        raise
    except (OSError, ValueError, ControlError, Issue, subprocess.SubprocessError) as exc:
        deadline.check()
        raise FirmwareFailure(str(exc), deadline.duration()) from exc
