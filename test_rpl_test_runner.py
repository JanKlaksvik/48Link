# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Qt batch scheduling with synthetic observations, separate from the revision R live trial."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import threading
import unittest

from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication

from firmware_test import Observation
from rpl_test_runner import TestConfig, TestRunner
from rpl_test_suite import Case


class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.config = TestConfig(Path("engine"), Path("rom"))
        self.one = Case("one", expected=("1",))
        self.two = Case("two", expected=("2",))

    def test_runs_snapshot_off_gui_thread_in_order(self):
        seen = []
        main = threading.get_ident()

        def run(config, source, case, cancelled):
            seen.append((config, source, case, threading.get_ident()))
            return Observation(("1",), None, .25)

        runner = TestRunner(execute=run)
        started = QSignalSpy(runner.caseStarted)
        results = QSignalSpy(runner.caseFinished)
        done = QSignalSpy(runner.finished)
        cases = [self.one, self.two]
        runner.start(self.config, "« 1 »", cases)
        cases.clear()
        self.assertTrue(done.wait(3000))
        self.assertEqual([x[0] for x in started], ["one", "two"])
        self.assertEqual([x[0].status for x in results], ["PASS", "FAIL"])
        self.assertFalse(runner.busy)
        self.assertTrue(all(source == "« 1 »" and ident != main for _, source, _, ident in seen))

    def test_cancellation_keeps_completed_results_and_marks_queued_cases(self):
        gate = threading.Event()
        ran = []
        def run(config, source, case, cancelled):
            ran.append(case.name)
            if case.name == "two":
                gate.set()
                if not cancelled.wait(2):
                    raise RuntimeError("Cancel was not delivered")
            return Observation(("1",), None, .1)

        runner = TestRunner(execute=run)
        results = QSignalSpy(runner.caseFinished)
        done = QSignalSpy(runner.finished)
        runner.start(self.config, "« 1 »", (self.one, self.two, Case("three")))
        try:
            self.assertTrue(gate.wait(1))
            self.assertTrue(runner.busy)
            with self.assertRaises(ValueError):
                runner.start(self.config, "« 1 »", (self.one,))
        finally:
            runner.cancel()
        self.assertTrue(done.wait(3000))
        self.assertEqual(ran, ["one", "two"])
        self.assertEqual([x[0].status for x in results], ["PASS", "UNVERIFIED", "UNVERIFIED"])
        self.assertIsNone(results[2][0].actual)

    def test_invalid_source_config_or_empty_selection_cannot_launch(self):
        runner = TestRunner(execute=lambda *args: self.fail("unexpected launch"))
        for config, source, cases in ((self.config, "unfinished", (self.one,)),
                                      (None, "« 1 »", (self.one,)), (self.config, "« »", ())):
            with self.subTest(source=source), self.assertRaises(ValueError):
                runner.start(config, source, cases)
        self.assertFalse(runner.busy)

    def test_infrastructure_error_aborts_remainder_without_fabricated_stack(self):
        def run(*args):
            raise OSError("Engine exited")
        runner = TestRunner(execute=run)
        results = QSignalSpy(runner.caseFinished)
        done = QSignalSpy(runner.finished)
        runner.start(self.config, "« »", [self.one, self.two])
        self.assertTrue(done.wait(3000))
        self.assertEqual([r[0].status for r in results], ["ERROR", "UNVERIFIED"])
        self.assertTrue(all(r[0].actual is None for r in results))
