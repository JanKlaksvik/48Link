# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Editor draft, confirmation and control ownership through the actual Qt widgets."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QApplication

from dialogs import RunProgramDialog
from emulator import EmulatorConfig, PRIVATE_ENGINE
from link48 import Window, app_setup
from test_calculator_window import LiveSession


FRAME = ["." * 131] * 63 + ["#" * 131]


class ControlledRun(QObject):
    progress = pyqtSignal(str)
    failed = pyqtSignal(str)
    finished = pyqtSignal()
    confirmationRequested = pyqtSignal(str)

    def __init__(self, session, parent):
        super().__init__(parent)
        self.session = session
        self.active = False
        self.started = None
        self.answers = []

    def ready(self):
        return self.session.keyboard_enabled

    def start(self, source, inputs, frame):
        self.started = source, inputs, frame
        self.active = True
        self.session._state("executing")

    def confirm_execution(self, approved, frame):
        self.answers.append((approved, frame))

    def cancel(self):
        self.active = False
        self.session._state("uncertain")
        self.failed.emit("Run canceled")

    def complete(self):
        self.active = False
        self.session._state("disconnected")
        self.finished.emit()


class ExecutionWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        with patch("link48.EmulatorSession", LiveSession), patch("link48.ProgramRunner", ControlledRun):
            self.w = Window(self.folder)
        self.w.emulator_config = EmulatorConfig(PRIVATE_ENGINE, self.folder / "rom", self.folder / "profile", True)
        self.w.show()
        self.addCleanup(self.cleanup_window)

    def cleanup_window(self):
        if self.w.run_dialog:
            self.w.run_dialog.reject()
        with patch("link48.alert"), patch("dialogs.alert", return_value=True):
            if self.w.program_runner.active:
                self.w.program_runner.cancel()
            self.w.session.ended()
            self.w.close()
            self.app.processEvents()

    def begin(self):
        self.w.start_action.trigger()
        editor = self.w.edit(self.folder / "MIDDEL.rpl")
        editor.editor.setPlainText("« 2 * »")
        editor.editor.document().setModified(True)
        editor.run_btn.click()
        return editor

    def check_frame(self):
        dialog = self.w.run_dialog
        self.w.session.screenChanged.emit(FRAME)
        dialog.ready.setChecked(True)
        self.assertTrue(dialog.run_btn.isEnabled())
        return dialog

    def test_menu_target_and_draft_survive_cancel_without_disk_changes(self):
        disk = (self.folder / "MIDDEL.rpl").read_bytes()
        self.assertFalse(self.w.run_program_action.isEnabled())
        editor = self.begin()
        self.assertTrue(self.w.is_emulator)
        self.assertFalse(self.w.run_dialog.run_btn.isEnabled())
        self.w.connect()
        self.w.stop_emulator()
        self.w.panel_key_down("2")
        self.assertEqual(self.w.session.state, "running")
        self.assertFalse(self.w.session.control_jobs)
        self.w.run_dialog.reject()
        self.assertIsNone(self.w.program_runner.started)
        self.assertTrue(editor.isVisible())
        self.assertTrue(editor.editor.document().isModified())
        self.assertEqual((self.folder / "MIDDEL.rpl").read_bytes(), disk)
        self.w.run_program_action.trigger()
        self.assertIsInstance(self.w.run_dialog, RunProgramDialog)

    def test_unsaved_snapshot_and_inputs_lock_transfer_and_keyboard_to_completion(self):
        disk = (self.folder / "MIDDEL.rpl").read_bytes()
        editor = self.begin()
        dialog = self.check_frame()
        dialog.with_inputs.setChecked(True)
        dialog.inputs.setPlainText("2\n4")
        dialog.run_btn.click()
        source, inputs, frame = self.w.program_runner.started
        self.assertEqual(frame, tuple(FRAME))
        self.assertIn(rb"\<< 2 * \>>", source)
        self.assertEqual(inputs, ("2", "4"))
        self.assertTrue(self.w.busy)
        self.assertFalse(self.w.connect_btn.isEnabled())
        self.assertFalse(self.w.stop_action.isEnabled())
        self.assertFalse(self.w.run_program_action.isEnabled())
        self.assertFalse(self.w.calculator_panel.buttons["2"].isEnabled())
        self.assertTrue(self.w.screen_timer.isActive())
        self.w.program_runner.confirmationRequested.emit("Inspect the stack after FINISH.")
        self.assertFalse(self.w.run_dialog.run_btn.isEnabled())
        self.check_frame().run_btn.click()
        self.assertEqual(self.w.program_runner.answers, [(True, tuple(FRAME))])
        self.w.program_runner.complete()
        self.assertFalse(self.w.busy)
        self.assertTrue(self.w.calculator_panel.buttons["2"].isEnabled())
        self.assertEqual(editor.editor.toPlainText(), "« 2 * »")
        self.assertEqual((self.folder / "MIDDEL.rpl").read_bytes(), disk)
        self.assertIn("Program completed", self.w.log.toPlainText())
        self.assertTrue(self.w.return_editor_btn.isVisible())
        self.w.return_editor_btn.click()
        self.assertTrue(editor.isVisible())
        self.assertFalse(self.w.return_editor_btn.isVisible())

    def test_consent_controls_remain_below_the_full_lcd(self):
        for prompt in (None, "Inspect the stack before executing the program."):
            dialog = RunProgramDialog(self.w, prompt)
            dialog.show()
            QApplication.processEvents()
            dialog.resize(20, 20)
            QApplication.processEvents()
            self.assertLess(dialog.lcd.geometry().bottom(), dialog.ready.geometry().top())
            self.assertLess(dialog.ready.geometry().bottom(), dialog.run_btn.geometry().top())
            dialog.reject()

    def test_changed_frame_requires_new_approval_and_numeric_mode_requires_numbers(self):
        self.begin()
        dialog = self.check_frame()
        self.w.session.screenChanged.emit(list(reversed(FRAME)))
        self.assertFalse(dialog.ready.isChecked())
        self.assertFalse(dialog.run_btn.isEnabled())
        dialog.with_inputs.setChecked(True)
        dialog.ready.setChecked(True)
        with patch("dialogs.alert") as info:
            dialog.run_btn.click()
            info.assert_called_once()
        self.assertIsNone(self.w.program_runner.started)
        self.assertTrue(dialog.isVisible())

    def test_existing_stack_and_cancel_restore_manual_recovery_controls(self):
        self.begin()
        self.check_frame().run_btn.click()
        self.assertEqual(self.w.program_runner.started[1], ())
        with patch("link48.alert"):
            self.w.stop_btn.click()
        self.assertFalse(self.w.busy)
        self.assertEqual(self.w.session.state, "uncertain")
        self.assertFalse(self.w.run_program_action.isEnabled())
        self.assertTrue(self.w.calculator_panel.return_button.isVisible())

    def test_declining_execution_sends_no_approved_frame(self):
        self.begin()
        self.check_frame().run_btn.click()
        self.w.program_runner.confirmationRequested.emit("Inspect the stack after FINISH.")
        self.w.run_dialog.reject()
        self.assertEqual(self.w.program_runner.answers, [(False, None)])

    def test_lost_emulator_dismisses_initial_consent_without_transfer(self):
        editor = self.begin()
        self.check_frame()
        self.w.session.ended("Engine exited")
        self.assertIsNone(self.w.run_dialog)
        self.assertIsNone(self.w.program_runner.started)
        self.assertTrue(editor.isVisible())
        self.assertFalse(editor.run_btn.isEnabled())

    def test_main_window_close_cannot_silently_discard_hidden_draft(self):
        editor = self.begin()
        self.check_frame().run_btn.click()
        self.w.program_runner.complete()
        self.assertTrue(editor.isHidden())
        with patch("dialogs.alert", return_value=False) as confirm:
            self.assertFalse(self.w.close())
            confirm.assert_called_once()
        self.assertIs(editor, self.w.editor_window)
        self.assertTrue(editor.isVisible())
        self.assertEqual(editor.editor.toPlainText(), "« 2 * »")

    def test_invalid_editor_contents_do_not_open_transfer_or_confirmation(self):
        self.w.start_action.trigger()
        editor = self.w.edit()
        editor.editor.setPlainText("1 2 +")
        with patch("link48.alert") as info:
            editor.run_btn.click()
            info.assert_called_once()
        self.assertIsNone(self.w.run_dialog)
        self.assertIsNone(self.w.program_runner.started)
