# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Execute an editor snapshot on a private GX. All RPL evaluation runs in firmware."""
from contextlib import nullcontext
from hashlib import sha256
from dataclasses import dataclass, replace
import secrets
from threading import Event, Thread
from time import monotonic

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from core import Entry, Issue, read_small, rpl
from emulator import ROM_SHA256, _LETTER_KEYS, _transfer_keys
from i18n import translate
from recovery import RunJournal, approved_reference, cleanup_command, retire_absent_run
from run_source import parse_inputs, temporary_program, unused_name
from tools.saturnus.private_control import ControlError
from transport import DIRECTORY_HEADER, EmulatorKermit


@dataclass(frozen=True)
class RunObjects:
    program: str
    driver: str
    receipt: str
    token: str


def allocate_objects(listing):
    if listing.unknown or not DIRECTORY_HEADER.fullmatch(listing.path):
        raise Issue(translate("ProgramRun", "Cannot verify the current calculator directory."))
    names = []
    for _ in range(3):
        name = unused_name(listing)
        names.append(name)
        listing = replace(listing, items=(*listing.items, Entry(name, 0, "")))
    return RunObjects(*names, secrets.token_hex(10).upper())


def driver_source(objects, inputs, cleanup=None):
    """A firmware receipt distinguishes actual completion, ERRM, and interruption.

    Collect copies of our own uploaded objects in *lists*, so comparing them
    after execution cannot evaluate programs or affect the user's stack.
    """
    program, driver, receipt = objects.program, objects.driver, objects.receipt
    # Use fresh local names to avoid shadowing names in the user's program.
    path, source, command, message = ("l" + objects.token + c for c in "pdcm")
    operation = cleanup_command(cleanup, source) if cleanup else " ".join((*inputs, program))
    lines = [r"\<<", f"PATH '{program}' RCL 1 \\->LIST '{driver}' RCL 1 \\->LIST",
             f"\\-> {path} {source} {command} \\<<",
             f"IFERR {operation}",
             f'THEN "{objects.token}ERR " ERRM + ELSE "{objects.token}OK" END',
             f"\\-> {message} \\<<",
             f"IF PATH {path} SAME '{receipt}' VTYPE -1 SAME AND THEN {message} '{receipt}' STO END",
             "3 TRANSIO -35 CF SERVER",
             f"IF PATH {path} SAME THEN"]
    # Only purge an object still present *in this directory* with the expected
    # value. An interrupted run may leave its objects for the user to inspect.
    for name, original, is_program in ((receipt, message, False), (program, source, True),
                                       (driver, command, True)):
        packed = r"1 \->LIST " if is_program else ""
        lines.append(f"IF VARS '{name}' POS THEN IF '{name}' RCL {packed}{original} SAME "
                     f"THEN '{name}' PURGE END END")
    lines.extend(["END", r"\>> \>> \>>"])
    return rpl("\n".join(lines))


def require_object(listing, path, name, kind):
    if (listing.unknown or listing.path != path
            or [(item.name, item.kind.casefold()) for item in listing.items
                if item.name.casefold() == name.casefold()] != [(name, kind.casefold())]):
        raise Issue(translate("ProgramRun", "The GX did not confirm {name} as a {kind} in the expected directory.")
                    .format(name=name, kind=kind))

    return next(item for item in listing.items if item.name == name)


def read_receipt(data, token):
    header, _, body = data.partition(b"\n")
    if header.rstrip(b"\r").startswith(b"%%HP: T(3)"):
        value = body.strip()
        expected = token.encode("ascii")
        if value == b'"' + expected + b'OK"':
            return ""
        if value.startswith(b'"' + expected + b'ERR ') and value.endswith(b'"'):
            detail = value[len(expected) + 5:-1].decode("ascii", "replace")
            return translate("ProgramRun", "Calculator error: {error}").format(error=detail)
    raise Issue(translate("ProgramRun", "The calculator did not return this run’s completion receipt."))


class ProgramRunner(QObject):
    progress = pyqtSignal(str)
    confirmationRequested = pyqtSignal(str)
    finished = pyqtSignal()
    failed = pyqtSignal(str)
    _review = pyqtSignal(object)
    _frame = pyqtSignal(object)
    _done = pyqtSignal(str, bool)

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.active = False
        self._endpoint = None
        self._review.connect(self._show_review, Qt.QueuedConnection)
        self._frame.connect(session.screenChanged.emit, Qt.QueuedConnection)
        self._done.connect(self._finish, Qt.QueuedConnection)
        session.stateChanged.connect(self._session_changed)
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._timeout)

    def ready(self):
        return not self.active and self.session.keyboard_enabled

    def start_cleanup(self, item, confirmed_rows, *, approved=False):
        if not approved or not item.cleanable:
            raise Issue(translate("Recovery", "Approve the selected verified object before cleanup."))
        if not self.ready() or str(self.session.config.profile.resolve()) != item.profile:
            raise Issue(translate("Recovery", "Select the original emulator profile before cleanup."))
        self._start(None, (), confirmed_rows, item)

    def start(self, encoded_bytes, input_strings, confirmed_rows):
        self._start(encoded_bytes, input_strings, confirmed_rows, None)

    def _start(self, encoded_bytes, input_strings, confirmed_rows, cleanup):
        """The caller must first obtain explicit confirmation of the live idle LCD."""
        if not self.ready():
            raise Issue(translate("ProgramRun", "An idle private HP48GX emulator is required."))
        if not confirmed_rows:
            raise Issue(translate("ProgramRun", "Inspect and confirm the live calculator LCD before starting."))
        self._confirmed_rows = tuple(confirmed_rows)
        inputs = parse_inputs(" ".join(input_strings))
        control, endpoint = self.session.claim_program()
        self._endpoint = endpoint
        self._cancel = Event()
        self._decision = Event()
        self._approved = False
        self._awaiting = False
        self._reason = ""
        self.active = True
        self._watchdog.start(180000)
        Thread(target=self._run, args=(control, endpoint, self.session.config.profile, encoded_bytes, inputs, cleanup),
               name="48Link firmware run", daemon=True).start()

    def _cancel_with(self, reason):
        if self.active:
            self._reason = reason
            self._cancel.set()
            self._endpoint.cancel_event.set()
            self._decision.set()

    def cancel(self):
        self._cancel_with(translate("ProgramRun", "Run canceled. Inspect the calculator before retrying."))

    def _timeout(self):
        self._cancel_with(translate("ProgramRun", "Run timed out. Inspect the calculator before retrying."))

    def _session_changed(self, state):
        if self.active and state in {"stopping", "stopped", "error"}:
            self._cancel_with(translate("ProgramRun", "The emulator session ended during the run."))

    def _show_review(self, rows):
        if self.active and not self._cancel.is_set():
            self._watchdog.stop()
            self._awaiting = True
            self.session.screenChanged.emit(rows)
            self.confirmationRequested.emit(translate("ProgramRun", "The program is on the calculator. "
                                                       "Confirm the idle, unshifted stack before execution."))

    def confirm_execution(self, approved, confirmed_rows=None):
        if self.active and self._awaiting:
            self._awaiting = False
            self._approved = bool(approved) and bool(confirmed_rows)
            self._confirmed_rows = tuple(confirmed_rows or ())
            self._watchdog.start(90000)
            self._decision.set()

    def _finish(self, error, calculator_ready):
        self._watchdog.stop()
        self.active = False
        self._awaiting = False
        self.session.release_program(self._endpoint, calculator_ready)
        self._endpoint = None
        if error:
            self.failed.emit(error)
        else:
            self.finished.emit()

    def _check_cancel(self):
        if self._cancel.is_set():
            raise Issue(self._reason)

    def _check_gx(self, control, confirmed_rows=None, settle=False, after_cleanup_finish=False):
        # After FINISH the server's reply may precede the firmware's LCD redraw.
        # Wait only after FINISH; compare the user's exact frame before either
        # automatic keyboard sequence. Never reinterpret an editor as the stack.
        deadline = monotonic() + 5
        while True:
            self._check_cancel()
            status, screen = control.program_request("check", None, self._cancel)
            if (status.get("running") is not True or status.get("model") != "48gx"
                    or status.get("control") != "socketpair" or status.get("romSha256") != ROM_SHA256):
                raise Issue(translate("ProgramRun", "The private control channel could not verify the running HP48GX."))
            flags = screen.get("annunciators")
            rows = screen["rows"]
            idle = (screen.get("displayOn") is True and any("#" in row for row in rows)
                    and isinstance(flags, dict) and all(flags.get(key) is False for key in
                    ("leftshift", "rightshift", "alpha", "busy", "transmit", "suspended")))
            if confirmed_rows is not None and tuple(rows) != confirmed_rows:
                raise Issue(translate("ProgramRun", "The calculator display changed after confirmation. "
                                      "Inspect the new display before retrying."))
            if idle:
                break
            # Cleanup starts directly after an explicitly approved FINISH. The GX
            # can still show the I/O annunciator for a few frames on the same stack.
            io_finishing = (after_cleanup_finish and screen.get("displayOn") is True
                            and any("#" in row for row in rows) and isinstance(flags, dict)
                            and all(flags.get(key) is False for key in
                                    ("leftshift", "rightshift", "alpha", "suspended"))
                            and all(type(flags.get(key)) is bool for key in ("busy", "transmit"))
                            and (flags["busy"] or flags["transmit"]))
            if not (settle or io_finishing) or monotonic() >= deadline:
                raise Issue(translate("ProgramRun", "The LCD, keyboard or activity indicators do not confirm an idle "
                                      "calculator. Inspect the display and return to the normal stack."))
            self._cancel.wait(0.1)
        self._check_cancel()
        return rows

    def _run(self, control, endpoint, profile, data, inputs, cleanup):
        ready = True
        objects = None
        error = translate("ProgramRun", "The run ended without a verified firmware receipt.")
        try:
            with (nullcontext() if cleanup else temporary_program(data)) as program_file:
                client = EmulatorKermit(endpoint, profile)
                self._check_gx(control, self._confirmed_rows, after_cleanup_finish=cleanup is not None)
                ready = False
                self.progress.emit(translate("ProgramRun", "Starting the calculator’s Kermit server."))
                control.program_request("keys", _transfer_keys("ASC"), self._cancel)
                self._check_cancel()
                listing = client.listing()
                if cleanup:
                    source, kind = approved_reference(client, cleanup)
                    if listing.path != cleanup.directory:
                        raise Issue(translate("Recovery", "The GX directory changed after approval."))
                else:
                    source, kind = read_small(program_file), "Program"
                objects = allocate_objects(listing)
                driver = driver_source(objects, inputs, cleanup)
                journal = RunJournal(profile, listing.path, objects, source, driver, kind)
                path = listing.path
                self.progress.emit(translate("ProgramRun", "Sending {name} and verifying the firmware object type.")
                                   .format(name=objects.program))
                client.send(objects.program, source, expected_path=path)
                received = require_object(client.listing(), path, objects.program, kind)
                source_readback = client.get(objects.program)
                journal.acknowledge("program", received, source_readback)
                if cleanup and sha256(source_readback).hexdigest() != cleanup.digest:
                    raise Issue(translate("Recovery", "The GX reference copy differs from the approved object."))
                client.send(objects.driver, driver, expected_path=path)
                directory = client.listing()
                received = require_object(directory, path, objects.driver, "Program")
                journal.acknowledge("driver", received, client.get(objects.driver))
                require_object(directory, path, objects.program, kind)
                client.disconnect()
                ready = True
            self._review.emit(self._check_gx(control, settle=True))
            self._decision.wait()
            self._check_cancel()
            if not self._approved:
                raise Issue(translate("ProgramRun", "Execution was declined. No program or inputs were executed."))
            self._check_gx(control, self._confirmed_rows)
            self.progress.emit(translate("ProgramRun", "Running on the HP48GX. Waiting for the firmware receipt."))
            ready = False
            keys = ["alpha", "alpha", *(_LETTER_KEYS[c] for c in objects.driver), "enter"]
            control.program_request("keys", keys, self._cancel)
            self._check_cancel()
            directory = client.listing()
            received = require_object(directory, path, objects.receipt, "String")
            receipt = client.get(objects.receipt)
            outcome = read_receipt(receipt, objects.token)
            journal.acknowledge("receipt", received, receipt)
            if cleanup and not outcome and any(row.name.casefold() == cleanup.name.casefold() for row in directory.items):
                raise Issue(translate("Recovery", "The selected object is still present after cleanup."))
            if cleanup and not outcome:
                retire_absent_run(profile, cleanup, directory)
            client.disconnect()
            self._frame.emit(self._check_gx(control, settle=True))
            ready = True
            error = outcome
            journal.close_completed()
        except (Issue, ControlError, OSError, ValueError) as exc:
            error = self._reason or str(exc)
            if objects:
                error += "\n" + translate("ProgramRun", "Inspect these temporary names before retrying: {names}.").format(
                    names=", ".join((objects.program, objects.driver, objects.receipt)))
        except Exception as exc:
            # A programming or adapter failure must never promote an incomplete
            # run to success. Leave ambiguous calculator state for inspection.
            ready = False
            error = translate("ProgramRun", "Unexpected execution failure: {error}").format(error=exc)
        finally:
            self._done.emit(error, ready)
