# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Run a snapshot of an editor suite outside the Qt GUI thread."""
import threading
import time

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from core import Issue
from firmware_test import (
    FirmwareConfig as TestConfig, FirmwareFailure, TestCancelled, TestTimeout,
    UnverifiedResult, run_case,
)
from i18n import translate
from rpl_test_suite import Case, assess, incomplete
from run_source import encode_program


class _Batch(QThread):
    caseStarted = pyqtSignal(str)
    caseFinished = pyqtSignal(object)

    def __init__(self, config, source, cases, execute, parent):
        super().__init__(parent)
        self.config = config
        self.source = source
        self.cases = cases
        self.execute = execute
        self.cancelled = threading.Event()

    def run(self):
        stop_reason = ""
        for case in self.cases:
            if self.cancelled.is_set() or stop_reason:
                detail = stop_reason or translate("RplTests", "Cancelled before this case started.")
                self.caseFinished.emit(incomplete(case, "UNVERIFIED", detail))
                continue
            self.caseStarted.emit(case.name)
            start = time.monotonic()
            try:
                observation = self.execute(self.config, self.source, case, self.cancelled)
                if self.cancelled.is_set():
                    result = incomplete(case, "UNVERIFIED", translate("RplTests", "Execution cancelled."),
                                        observation.duration)
                else:
                    result = assess(case, observation.actual, observation.error, observation.duration,
                                    observation.receipt_sha256)
            except (TestCancelled, UnverifiedResult) as exc:
                if isinstance(exc, TestCancelled):
                    self.cancelled.set()
                result = incomplete(case, "UNVERIFIED", str(exc), exc.duration)
            except TestTimeout as exc:
                result = incomplete(case, "ERROR", str(exc), exc.duration)
            except Exception as exc:
                # A failed engine launch or cleanup invalidates this run. Preserve
                # completed results and report unattempted cases individually.
                duration = exc.duration if isinstance(exc, FirmwareFailure) else time.monotonic() - start
                result = incomplete(case, "ERROR", str(exc), duration)
                stop_reason = translate("RplTests", "Not run after a test infrastructure error.")
            self.caseFinished.emit(result)


class TestRunner(QObject):
    caseStarted = pyqtSignal(str)
    caseFinished = pyqtSignal(object)
    finished = pyqtSignal()

    def __init__(self, parent=None, *, execute=run_case):
        super().__init__(parent)
        self._execute = execute
        self._worker = None

    @property
    def busy(self):
        return self._worker is not None

    def start(self, config, source, cases):
        if self.busy:
            raise ValueError(translate("RplTests", "A test run is already in progress."))
        if not isinstance(config, TestConfig):
            raise ValueError(translate("RplTests", "Select the private Saturnus executable and revision R ROM."))
        cases = tuple(cases)
        if not cases or not all(isinstance(case, Case) for case in cases):
            raise ValueError(translate("RplTests", "Select at least one valid test case."))
        try:
            encode_program(source)
        except Issue as exc:
            raise ValueError(str(exc)) from exc

        worker = _Batch(config, source, cases, self._execute, self)
        worker.caseStarted.connect(self.caseStarted)
        worker.caseFinished.connect(self.caseFinished)
        worker.finished.connect(self._finished)
        self._worker = worker
        worker.start()

    def cancel(self):
        if self._worker is not None:
            self._worker.cancelled.set()

    def _finished(self):
        self._worker.deleteLater()
        self._worker = None
        self.finished.emit()
