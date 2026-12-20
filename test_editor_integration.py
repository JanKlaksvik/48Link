# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Editor-to-window handoff, snapshot isolation and existing transfer safeguards."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from core import Listing, rpl
from emulator import EmulatorConfig, PRIVATE_ENGINE
from link48 import Window, app_setup
from test_calculator_window import LiveSession
from test_execution_ui import ControlledRun


class EditorIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        with patch("link48.EmulatorSession", LiveSession), patch("link48.ProgramRunner", ControlledRun):
            self.win = Window(self.folder)
        self.win.emulator_config = EmulatorConfig(PRIVATE_ENGINE, self.folder / "rom", self.folder / "profile", True)
        self.win.show()
        self.addCleanup(self.close_window)
        self.alert = self.enterContext(patch("link48.alert"))

    def close_window(self):
        with patch("dialogs.alert", return_value=True):
            self.win.close()
        self.app.processEvents()

    def wait_for_transfer(self):
        for _ in range(200):
            if not self.win.busy:
                return
            QTest.qWait(10)
        self.fail(self.win.log.toPlainText())

    def change(self, editor, contents):
        editor.editor.selectAll()
        editor.editor.insertPlainText(contents)

    def test_wayland_tool_windows_show_and_restore_without_requesting_activation(self):
        with patch.object(QApplication, "platformName", return_value="wayland") as platform, \
                patch.object(QWidget, "activateWindow") as activate:
            self.assertTrue(self.win.open_manual().isVisible())
            self.assertTrue(self.win.open_support().isVisible())
            editor = self.win.edit()
            self.assertTrue(editor.isVisible())
            self.assertTrue(editor.open_test_manager().isVisible())
            browser = editor.open_reference("DUP")
            self.assertTrue(browser.isVisible())
            editor.insert_reference("DUP")
            self.assertTrue(browser.isHidden())
            self.assertIn("DUP", editor.editor.toPlainText())
            editor.editor.document().setModified(False)
            platform.return_value = "wayland-egl"
            editor.showMinimized()
            self.win.reopen_editor()
            self.assertTrue(editor.isVisible())
            self.assertFalse(editor.isMinimized())
            activate.assert_not_called()

    def test_xcb_reopening_editor_requests_activation(self):
        editor = self.win.edit()
        with patch.object(QApplication, "platformName", return_value="xcb"), \
                patch.object(editor, "activateWindow") as activate:
            self.win.reopen_editor()
            activate.assert_called_once_with()

    def test_reopening_local_file_activates_its_unsaved_tab(self):
        original = self.folder / "MIDDEL.rpl"
        disk = original.read_bytes()
        editor = self.win.edit(original)
        self.change(editor, "« 123 »")
        other = self.win.edit(self.folder / "DOBBEL.rpl")
        self.assertIs(editor, other)
        self.assertNotEqual(other.editor.toPlainText(), "« 123 »")
        self.win.edit(original)
        self.assertEqual(editor.editor.toPlainText(), "« 123 »")
        self.assertEqual(editor.tabs.count(), 2)
        self.assertEqual(original.read_bytes(), disk)

    def test_send_uses_verified_snapshot_of_active_unsaved_tab(self):
        original = self.folder / "MIDDEL.rpl"
        disk = original.read_bytes()
        editor = self.win.edit(original)
        self.change(editor, "« 123 »")
        self.win.verify_action.setChecked(True)
        self.win.pc.clearSelection()

        def approve(*args, **kwargs):
            self.assertIn("Read-back verification is enabled", args[2])
            self.assertIn("MIDDEL", args[2])
            # A later tab change cannot substitute a different document.
            self.win.edit(self.folder / "DOBBEL.rpl")
            return "DRAFT", True

        with patch("link48.QInputDialog.getText", side_effect=approve):
            editor.send_btn.click()
        self.wait_for_transfer()
        self.assertEqual(self.win.demo.get("DRAFT"), rpl(r"\<< 123 \>>"))
        self.assertIn("Transfer verified", self.win.log.toPlainText())
        self.assertEqual(original.read_bytes(), disk)
        self.win.edit(original)
        self.assertTrue(editor.editor.document().isModified())

    def test_cancel_collision_and_unreadable_directory_never_send(self):
        editor = self.win.edit(self.folder / "MIDDEL.rpl")
        before = self.win.demo.data.copy()
        with patch("link48.QInputDialog.getText", return_value=("NEW", False)):
            editor.send_btn.click()
        with patch("link48.QInputDialog.getText", return_value=("kvadrat", True)):
            editor.send_btn.click()
        self.assertIn("already exists", str(self.alert.call_args))
        self.win.show_list(Listing((), unknown=("???",)))
        self.assertFalse(editor.send_btn.isEnabled())
        self.assertEqual(self.win.demo.data, before)

    def test_destination_change_while_approving_send_preserves_objects(self):
        editor = self.win.edit(self.folder / "MIDDEL.rpl")

        def change_directory(*args, **kwargs):
            self.win.show_list(Listing((), "{ HOME CHILD }"))
            return "DRAFT", True

        with patch("link48.QInputDialog.getText", side_effect=change_directory):
            editor.send_btn.click()
        self.assertNotIn("DRAFT", self.win.demo.data)
        self.assertIn("directory changed", str(self.alert.call_args))

    def test_editor_payload_with_nonbreaking_space_is_never_sent_or_run(self):
        editor = self.win.edit()
        self.change(editor, '« "A\u00a0B" »')
        with patch("link48.QInputDialog.getText") as prompt:
            editor.send_btn.click()
            prompt.assert_not_called()
        self.assertIn("HP escape", str(self.alert.call_args))
        self.win.start_action.trigger()
        editor.run_btn.click()
        self.assertIsNone(self.win.run_dialog)
        self.assertIsNone(self.win.program_runner.started)
        self.assertIn("Cannot run", str(self.alert.call_args))
        self.win.session.ended()

    def test_send_disabled_in_offline_connection_and_busy_window(self):
        editor = self.win.edit()
        self.win.busy = True
        self.win.enable()
        self.assertFalse(editor.send_btn.isEnabled())
        self.win.busy = False
        self.win.port.setCurrentIndex(self.win.port.findData("physical"))
        self.assertIsNone(self.win.link)
        self.assertFalse(editor.send_btn.isEnabled())
        self.assertFalse(editor.run_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
