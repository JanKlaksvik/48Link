# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Firmware-run state and transfer safeguards without an installed ROM."""
import os
from pathlib import Path
from threading import Event
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core import Entry, Issue, Listing, new_name, rpl
from emulator import EmulatorSession, ROM_SHA256
from program_runner import ProgramRunner, RunObjects, allocate_objects, driver_source, read_receipt


ROWS = ("." * 130 + "#",) * 64
FLAGS = dict.fromkeys(("leftshift", "rightshift", "alpha", "busy", "transmit", "suspended"), False)
NAMES = RunObjects("LRABC", "LRDEF", "LRGHI", "ABCDEF")


class Control:
    def __init__(self):
        self.status = {"running": True, "control": "socketpair", "model": "48gx", "romSha256": ROM_SHA256}
        self.screen = {"rows": list(ROWS), "displayOn": True, "annunciators": FLAGS.copy()}
        self.keys = []

    def program_request(self, action, payload, cancelled):
        if action == "check":
            return self.status, self.screen
        self.keys.append(payload)


class FakeLink:
    def __init__(self, endpoint, profile):
        self.endpoint = endpoint
        self.items = {"KEEPME": "Real"}
        self.server_exits = 0
        self.sent = []
        self.user_type = "Program"
        self.receipt = rpl('"ABCDEFOK"')
        self.include_marker = True
        self.path = "{ HOME }"
        self.unknown = ()

    def listing(self):
        return Listing(tuple(Entry(name, 10, kind) for name, kind in self.items.items()), self.path, self.unknown)

    def send(self, name, data, *, expected_path=None):
        if expected_path is not None and expected_path != self.path:
            raise Issue("directory changed")
        new_name(self.listing(), name)
        self.sent.append((name, data))
        self.items[name] = self.user_type if name == NAMES.program else "Program"

    def disconnect(self):
        self.server_exits += 1
        if self.include_marker:
            self.items[NAMES.receipt] = "String"

    def get(self, name):
        if name == NAMES.receipt:
            return self.receipt
        return dict(self.sent)[name]


class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.s = EmulatorSession()
        self.s._control = Control()
        self.s._phase = "calculator"
        self.s._ready = True
        self.s.state = "running"
        self.s.config = type("Config", (), {"profile": Path(self.enterContext(TemporaryDirectory()))})()
        self.s.endpoint = type("Endpoint", (), {"cancel_event": Event()})()
        self.runner = ProgramRunner(self.s)
        self.ok, self.errors, self.prompts = [], [], []
        self.runner.finished.connect(lambda: self.ok.append(True))
        self.runner.failed.connect(self.errors.append)
        self.runner.confirmationRequested.connect(self.prompts.append)
        self.link = FakeLink(self.s.endpoint, self.s.config.profile)
        self.enterContext(patch("program_runner.EmulatorKermit", return_value=self.link))
        self.enterContext(patch("program_runner.allocate_objects", return_value=NAMES))

    def wait(self, condition):
        end = time.monotonic() + 3
        while not condition() and time.monotonic() < end:
            QTest.qWait(5)
        self.assertTrue(condition())

    def start(self, inputs=("2", "4"), rows=ROWS):
        self.runner.start(rpl(r"\<< + 2 / \>>"), inputs, rows)

    def finish(self):
        self.wait(lambda: not self.runner.active)

    def test_private_target_and_fresh_idle_state_are_required(self):
        for state in ("connected", "uncertain", "stopped", "preparing"):
            self.s.state = state
            with self.assertRaises(Issue):
                self.start()
        self.s.state = "running"
        self.s._pressed.add("alpha")
        with self.assertRaises(Issue):
            self.start()
        self.s._pressed.clear()
        with self.assertRaises(Issue):
            self.start(rows=None)
        self.s._control = None
        with self.assertRaises(Issue):
            self.start()
        self.assertFalse(self.link.sent)

    def test_refuses_changed_first_frame_or_mismatched_rom_before_typing(self):
        self.start(rows=("different",))
        self.finish()
        self.assertFalse(self.s._control.keys)
        self.s._control.status["romSha256"] = "other"
        self.start()
        self.finish()
        self.assertFalse(self.s._control.keys)
        self.assertEqual(len(self.errors), 2)

    def test_indicators_and_display_must_be_known_idle(self):
        for name in FLAGS:
            with self.subTest(name=name):
                self.s._control.screen["annunciators"][name] = True
                self.start()
                self.finish()
                self.s._control.screen["annunciators"][name] = False
        self.s._control.screen["displayOn"] = False
        self.start()
        self.finish()
        self.s._control.screen["displayOn"] = True
        self.s._control.screen.pop("annunciators")
        self.start()
        self.finish()
        self.assertFalse(self.s._control.keys)
        self.assertFalse(self.ok)

    def test_firmware_receipt_required_with_exclusive_target_and_two_confirmations(self):
        self.start()
        self.wait(lambda: self.prompts)
        self.assertFalse(self.s.keyboard_enabled)
        self.s.key_down("enter")
        with self.assertRaises(Issue):
            self.s.prepare_connection("ASC")
        with self.assertRaises(Issue):
            self.start()
        self.assertEqual(len(self.s._control.keys), 1)
        self.runner.confirm_execution(True, ROWS)
        self.finish()
        self.assertEqual(self.link.server_exits, 2)
        self.assertEqual(self.ok, [True])
        self.assertEqual(self.link.sent[0], (NAMES.program, rpl(r"\<< + 2 / \>>")))
        self.assertIn(b"IFERR 2 4 LRABC", self.link.sent[1][1])
        self.assertNotIn(b"CLEAR", self.link.sent[1][1])
        self.assertEqual(self.link.items["KEEPME"], "Real")
        self.assertTrue(self.s.keyboard_enabled)

    def test_second_decline_or_changed_frame_never_executes(self):
        self.start()
        self.wait(lambda: self.prompts)
        self.runner.confirm_execution(False)
        self.finish()
        self.assertEqual(len(self.s._control.keys), 1)
        self.assertTrue(self.s.keyboard_enabled)
        self.link.items = {"KEEPME": "Real"}
        self.prompts.clear()
        self.start()
        self.wait(lambda: self.prompts)
        self.runner.confirm_execution(True, ("stale",))
        self.finish()
        self.assertEqual(len(self.s._control.keys), 2)
        self.assertFalse(self.ok)

    def test_invalid_firmware_type_and_collision_never_dispatch_execution(self):
        self.link.user_type = "String"
        self.start()
        self.finish()
        self.assertFalse(self.prompts)
        self.assertFalse(self.ok)
        self.assertEqual([name for name, data in self.link.sent], [NAMES.program])

    def test_no_success_on_mismatching_marker_and_no_second_finish(self):
        self.link.receipt = rpl('"another run"')
        self.start()
        self.wait(lambda: self.prompts)
        self.runner.confirm_execution(True, ROWS)
        self.finish()
        self.assertFalse(self.ok)
        self.assertEqual(self.link.server_exits, 1)
        self.assertEqual(self.s.state, "uncertain")

    def test_firmware_error_is_reported_after_return_to_calculator(self):
        self.link.receipt = rpl('"ABCDEFERR Too Few Arguments"')
        self.start(inputs=())
        self.wait(lambda: self.prompts)
        self.runner.confirm_execution(True, ROWS)
        self.finish()
        self.assertIn("Too Few Arguments", self.errors[0])
        self.assertFalse(self.ok)
        self.assertTrue(self.s.keyboard_enabled)
        self.assertEqual(self.link.server_exits, 2)

    def test_timeout_stops_waiting_without_typing_or_clearing_stack(self):
        self.start()
        self.wait(lambda: self.prompts)
        self.runner._timeout()
        self.finish()
        self.assertIn("timed out", self.errors[0])
        self.assertTrue(self.s.endpoint.cancel_event.is_set())
        self.assertEqual(len(self.s._control.keys), 1)

    def test_unknown_directory_or_existing_name_cannot_be_used(self):
        for listing in (Listing((), "{ HOME }", ("?",)), Listing((), "unknown")):
            with self.assertRaises(Issue):
                allocate_objects(listing)
        self.link.items[NAMES.program.lower()] = "Real"
        self.start()
        self.finish()
        self.assertFalse(self.link.sent)
        self.assertEqual(self.link.items[NAMES.program.lower()], "Real")

    def test_termination_during_transfer_stops_worker_and_prevents_key_replay(self):
        entered = Event()

        def interrupted_listing():
            entered.set()
            self.s.endpoint.cancel_event.wait(1)
            raise Issue("interrupted")

        self.enterContext(patch.object(self.link, "listing", side_effect=interrupted_listing))
        self.start()
        self.wait(entered.is_set)
        self.s._state("stopping")
        self.finish()
        self.assertFalse(self.ok)
        self.assertEqual(len(self.s._control.keys), 1)
        self.assertIn("session ended", self.errors[0])
        self.assertEqual(self.s.state, "stopping")

    def test_unexpected_adapter_failure_cannot_report_success(self):
        self.enterContext(patch.object(self.link, "listing", side_effect=RuntimeError("adapter failed")))
        self.start()
        self.finish()
        self.assertFalse(self.ok)
        self.assertIn("adapter failed", self.errors[0])
        self.assertEqual(self.s.state, "uncertain")

    def test_receipt_parsing_and_cleanup_scope(self):
        self.assertEqual(read_receipt(b'%%HP: T(3)A(D)F(.);\r\n"ABCDEFOK"', NAMES.token), "")
        for bad in (b'"ABCDEFOK"', rpl('"ABCDEFOK not finished"'), rpl('"GHIJKLOK"')):
            with self.assertRaises(Issue):
                read_receipt(bad, NAMES.token)
        driver = driver_source(NAMES, ()).decode("ascii")
        self.assertIn("IF PATH ", driver)
        for name in (NAMES.program, NAMES.driver, NAMES.receipt):
            self.assertIn(f"IF VARS '{name}' POS THEN IF '{name}' RCL", driver)
            self.assertIn(f"SAME THEN '{name}' PURGE", driver)
        self.assertNotIn("CLEAR", driver)
