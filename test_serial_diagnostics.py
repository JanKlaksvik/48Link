# SPDX-License-Identifier: GPL-3.0-only
"""Physical connection diagnostics using synthetic devices and snapd reports."""
import errno
import os
import subprocess
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QTextCursor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QLabel, QPushButton,
                             QScrollArea, QTextEdit, QWidget)

import serial_diagnostics as diagnostics
from core import Issue, Listing
from style import apply_desktop_theme
from transport import Kermit, KermitFailure, SerialPortError, TransferTimeout


PORT = "/dev/ttyUSB2"
DISCOVERY = """name:          serial-port
summary:       allows accessing a specific serial port
plugs:
  - 48link-i:serial-port:
      path: /dev/ttyUSB2
slots:
  - snapd:an-adapter-1 (USB UART):
      path: /dev/ttyUSB10
  - snapd:an-adapter-2 (second adapter):
      path:     /dev/ttyUSB2
"""


def client_error(error):
    return Mock(port=PORT, listing=Mock(side_effect=error))


class ConnectionHelpTests(unittest.TestCase):
    def test_success_uses_the_original_listing_without_probing_snapd(self):
        wire = Mock(port=PORT)
        wire.listing.return_value = Listing((), "{ HOME }")
        with patch.object(diagnostics, "serial_plug_connected") as probe:
            self.assertIs(diagnostics.physical_listing(wire), wire.listing.return_value)
        wire.listing.assert_called_once_with()
        probe.assert_not_called()

    def test_missing_denied_busy_timeout_and_cancel_are_distinct(self):
        with patch.object(diagnostics, "snap_runtime", return_value=False):
            for cause, title, advice in (
                    (SerialPortError(errno.ENOENT, PORT), "Serial device unavailable", "Plug in"),
                    (SerialPortError(errno.ENODEV, PORT), "Serial device unavailable", "Plug in"),
                    (SerialPortError(errno.EACCES, PORT), "Serial port permission denied", "sign back in"),
                    (SerialPortError(errno.EPERM, PORT), "Serial port permission denied", "administrator"),
                    (SerialPortError(errno.EBUSY, PORT), "Serial port busy", "Close or disconnect"),
                    (SerialPortError(errno.EAGAIN, PORT), "Serial port busy", "Close or disconnect"),
                    (TransferTimeout("The operation timed out."), "Calculator communication timed out", "Kermit server")):
                with self.subTest(cause=cause):
                    problem = diagnostics.physical_listing(client_error(cause))
                    self.assertEqual(problem.title, title)
                    self.assertIn(advice, problem.advice)
                    self.assertEqual(problem.details, str(cause))
            self.assertEqual(diagnostics.physical_listing(None).title, "Select a serial port")
            with self.assertRaisesRegex(Issue, "canceled"):
                diagnostics.physical_listing(client_error(Issue("Operation canceled.")))

    def test_ckermit_failure_keeps_actual_diagnostics(self):
        with patch.object(diagnostics, "snap_runtime", return_value=False):
            for line, expected in ((PORT + ": Device or resource busy", "Serial port busy"),
                                   ("Sorry, device is in use: " + PORT, "Serial port busy"),
                                   (PORT + " is locked", "Serial port busy"),
                                   ("/var/lock: Permission denied", "Serial lock permission denied"),
                                   (PORT + ": Permission denied", "Serial port permission denied"),
                                   ("Protocol: Too many retries", "Calculator communication timed out")):
                with self.subTest(line=line):
                    problem = diagnostics.physical_listing(client_error(KermitFailure("Transfer failed.", line)))
                    self.assertEqual(problem.title, expected)
                    self.assertEqual(problem.details, line)
            failure = KermitFailure("Summary with 'timed out'", "unexpected server response")
            with self.assertRaises(KermitFailure):
                diagnostics.physical_listing(client_error(failure))

    def test_physical_listing_classifies_missing_port_without_starting_kermit(self):
        with patch("transport.os.lstat", side_effect=FileNotFoundError(errno.ENOENT, "No such file", PORT)), \
                patch("transport.snap_runtime", return_value=True), \
                patch("transport.shutil.which", return_value="/usr/bin/kermit"), \
                patch.object(diagnostics, "snap_runtime", return_value=False), patch("transport.subprocess.Popen") as child:
            self.assertEqual(diagnostics.physical_listing(Kermit(PORT)).title, "Serial device unavailable")
            child.assert_not_called()

    def test_snapctl_distinguishes_disconnected_from_probe_error(self):
        cmd = ["/usr/bin/snapctl", "is-connected", "serial-port"]
        for code, output, expected in ((0, b"", True), (1, b"", False), (1, b"error: snapd unavailable", None),
                                       (126, b"Permission denied", None), (10, b"", None)):
            with self.subTest(code=code, output=output), patch.object(
                    diagnostics.subprocess, "run", return_value=subprocess.CompletedProcess(cmd, code, output)) as run:
                self.assertIs(diagnostics.serial_plug_connected(), expected)
                self.assertEqual(run.call_args.args[0], cmd)
                self.assertLessEqual(run.call_args.kwargs["timeout"], 2)
        for exc in (FileNotFoundError(), subprocess.TimeoutExpired(cmd, 2)):
            with patch.object(diagnostics.subprocess, "run", side_effect=exc):
                self.assertIsNone(diagnostics.serial_plug_connected())

    def test_snap_permission_and_empty_selector_use_actual_instance(self):
        with patch.object(diagnostics, "snap_runtime", return_value=True), \
                patch.dict(os.environ, {"SNAP_NAME": "48link-i", "SNAP_INSTANCE_NAME": "48link-i_trial"}):
            client = client_error(SerialPortError(errno.EACCES, "OS details"))
            for status, phrase in ((True, "connected slot"), (False, "is disconnected"), (None, "could not determine")):
                with self.subTest(status=status), patch.object(diagnostics, "serial_plug_connected", return_value=status):
                    for wire in (client, None):
                        problem = diagnostics.physical_listing(wire)
                        self.assertEqual(problem.instance, "48link-i_trial")
                        self.assertIn(phrase, problem.advice)
                        self.assertEqual(problem.command, diagnostics.DISCOVER_SLOTS)
                        self.assertNotIn("sudo", problem.command)
                        if status is True:
                            self.assertIn("snap connections 48link-i_trial", problem.advice)
            with patch.dict(os.environ, {"SNAP_INSTANCE_NAME": "48link;false"}), \
                    patch.object(diagnostics, "serial_plug_connected", return_value=False):
                self.assertEqual(diagnostics.physical_listing(client).instance, "")

    def test_match_exact_path_and_ignore_other_interfaces_and_plugs(self):
        match = diagnostics.matching_slot
        self.assertEqual(match(DISCOVERY, PORT), "snapd:an-adapter-2")
        self.assertEqual(match(DISCOVERY.replace("\n", "\r\n"), PORT), "snapd:an-adapter-2")
        self.assertEqual(match(DISCOVERY.replace("snapd:an-adapter-2 (second adapter)", "gadget"), PORT),
                         "gadget:serial-port")
        self.assertEqual(match(DISCOVERY.replace("snapd:an-adapter-2", ":device2"), PORT), ":device2")
        for report in (DISCOVERY.split("slots:")[0], DISCOVERY.replace("name:          serial-port", "name: content"),
                       DISCOVERY.replace("ttyUSB10", "ttyUSB2"), DISCOVERY.replace("adapter-1", "adapter-2"),
                       DISCOVERY.replace("snapd:an-adapter-2", "snapd:bad;true"), DISCOVERY + "\x1b[0m",
                       DISCOVERY + "      path: /dev/ttyUSB3\n", DISCOVERY + DISCOVERY):
            with self.subTest(report=report):
                self.assertIsNone(match(report, PORT))
        self.assertIsNone(match(DISCOVERY, "/dev/ttyUSB20"))
        self.assertIsNone(match(DISCOVERY, ""))

    def test_command_copy_and_paste_are_explicit_and_inert(self):
        app = QApplication.instance() or QApplication([])
        clipboard = app.clipboard()
        problem = diagnostics.ConnectionProblem("Port denied", "Check access.", "Denied", PORT,
                                                diagnostics.DISCOVER_SLOTS, "48link-i_trial")

        def interact(dialog):
            command, = dialog.findChildren(QTextEdit)
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            self.assertTrue(command.isReadOnly())
            self.assertEqual(command.toPlainText(), diagnostics.DISCOVER_SLOTS)
            buttons["Copy Command"].click()
            self.assertEqual(clipboard.text(), diagnostics.DISCOVER_SLOTS)
            clipboard.setText(DISCOVERY)
            self.assertEqual(command.toPlainText(), diagnostics.DISCOVER_SLOTS)
            buttons["Paste Adapter Details"].click()
            self.assertEqual(clipboard.text(), DISCOVERY)
            buttons["Copy Command"].click()
            self.assertEqual(clipboard.text(), "sudo snap connect 48link-i_trial:serial-port snapd:an-adapter-2")
            clipboard.setText("no report")
            buttons["Paste Adapter Details"].click()
            self.assertEqual(command.toPlainText(), diagnostics.DISCOVER_SLOTS)
            return QDialog.Rejected

        with patch.object(QDialog, "exec_", interact), patch.object(diagnostics.subprocess, "run") as execution:
            diagnostics.show_connection_problem(None, problem)
            execution.assert_not_called()

    def test_matched_adapter_replaces_discovery_instructions_until_a_match_fails(self):
        app = QApplication.instance() or QApplication([])
        problem = diagnostics.ConnectionProblem("Port denied", "Check access.", "", PORT,
                                                diagnostics.DISCOVER_SLOTS, "48link-i")

        def interact(dialog):
            dialog.show()
            paste = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Paste Adapter Details")
            command, = dialog.findChildren(QTextEdit)

            def visible_help():
                return " ".join(label.text() for label in dialog.findChildren(QLabel) if label.isVisible())

            initial = visible_help()
            self.assertIn("Copy its output", initial)
            app.clipboard().setText(DISCOVERY)
            paste.click()
            matched = visible_help()
            self.assertIn(f"Adapter {PORT} matched", matched)
            for step in ("Copy Command", "host terminal", "run it", "select Connect"):
                self.assertIn(step, matched)
            self.assertNotIn("Copy its output", matched)
            app.clipboard().setText(DISCOVERY.replace(PORT + "\n", "/dev/ttyACM3\n"))
            paste.click()
            self.assertIn(initial, visible_help())
            self.assertIn("A unique slot", visible_help())
            self.assertNotIn("authorize the adapter", visible_help())
            self.assertEqual(command.toPlainText(), diagnostics.DISCOVER_SLOTS)
            app.clipboard().setText(DISCOVERY)
            paste.click()
            self.assertEqual(visible_help(), matched)
            return QDialog.Rejected

        with patch.object(QDialog, "exec_", interact):
            diagnostics.show_connection_problem(None, problem)

    def test_complete_authorization_command_stays_visible_at_narrow_widths_in_all_themes(self):
        app = QApplication.instance() or QApplication([])
        old_mode = getattr(getattr(app, "appearance", None), "mode", "dark")
        self.addCleanup(apply_desktop_theme, app, old_mode)
        parent = QWidget()
        parent.resize(320, 550)
        instance = "48link-serial-connection-validation_desktop"
        slot = "usbserial" + "x" * 50
        report = DISCOVERY.replace("an-adapter-2", slot)
        expected = f"sudo snap connect {instance}:serial-port snapd:{slot}"
        problem = diagnostics.ConnectionProblem("Port denied", "Check access.", "", PORT,
                                                diagnostics.DISCOVER_SLOTS, instance)

        def interact(dialog):
            dialog.show()
            app.processEvents()
            self.assertLessEqual(dialog.width(), parent.width())
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            command, = dialog.findChildren(QTextEdit)
            self.assertEqual(command.accessibleName(), "Terminal command")
            app.clipboard().setText(report)
            buttons["Paste Adapter Details"].click()
            for width in (320, 530, 280):
                with self.subTest(width=width):
                    dialog.resize(width, dialog.height())
                    app.processEvents()
                    self.assertEqual(dialog.width(), width)
                    self.assertEqual(command.toPlainText(), expected)
                    lines = command.document().firstBlock().layout()
                    self.assertGreater(lines.lineCount(), 1)
                    viewport = command.viewport().rect()
                    for i in range(lines.lineCount()):
                        self.assertLessEqual(lines.lineAt(i).naturalTextWidth(), viewport.width())
                    cursor = QTextCursor(command.document())
                    for position in (0, len(expected)):
                        cursor.setPosition(position)
                        self.assertTrue(viewport.contains(command.cursorRect(cursor)))
                    self.assertEqual(command.horizontalScrollBar().maximum(), 0)
                    self.assertEqual(command.verticalScrollBar().maximum(), 0)
                    buttons["Copy Command"].click()
                    self.assertEqual(app.clipboard().text(), expected)
            return QDialog.Rejected

        for mode in ("dark", "light", "system"):
            with self.subTest(mode=mode), patch.object(QDialog, "exec_", interact):
                apply_desktop_theme(app, mode)
                diagnostics.show_connection_problem(parent, problem)

    def test_vertically_compressed_dialog_keeps_commands_and_actions_visible(self):
        app = QApplication.instance() or QApplication([])
        problem = diagnostics.ConnectionProblem("Port denied", "Check access.", "Serial status.\n" * 30,
                                                PORT, diagnostics.DISCOVER_SLOTS, "48link-j")

        def interact(dialog):
            dialog.show()
            app.processEvents()
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            command, = dialog.findChildren(QTextEdit)
            messages, = dialog.findChildren(QScrollArea)
            app.clipboard().setText(DISCOVERY)
            buttons["Paste Adapter Details"].click()
            dialog.resize(320, 220)
            app.processEvents()
            self.assertLessEqual(dialog.height(), dialog.screen().availableGeometry().height())
            for control in (command, *buttons.values()):
                top_left = control.mapTo(dialog, control.rect().topLeft())
                self.assertTrue(dialog.rect().contains(control.rect().translated(top_left)))
            self.assertEqual(command.verticalScrollBar().maximum(), 0)
            self.assertEqual(command.horizontalScrollBar().maximum(), 0)
            self.assertGreater(messages.verticalScrollBar().maximum(), 0)
            instructions = next(label for label in messages.findChildren(QLabel) if "authorize" in label.text())
            self.assertGreaterEqual(instructions.height(), instructions.heightForWidth(instructions.width()))
            messages.verticalScrollBar().setValue(messages.verticalScrollBar().maximum())
            self.assertTrue(messages.viewport().rect().contains(
                instructions.mapTo(messages.viewport(), instructions.rect().bottomLeft())))
            buttons["Copy Command"].click()
            self.assertEqual(app.clipboard().text(), "sudo snap connect 48link-j:serial-port snapd:an-adapter-2")
            return QDialog.Rejected

        with patch.object(QDialog, "exec_", interact):
            diagnostics.show_connection_problem(None, problem)

    def test_close_and_escape_release_the_dialog_and_command_document(self):
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        problem = diagnostics.ConnectionProblem("Port denied", "Check access.", "", PORT,
                                                diagnostics.DISCOVER_SLOTS, "48link-j")
        for action in ("Close", "Escape"):
            with self.subTest(action=action):
                destroyed = Mock()

                def dismiss():
                    dialog = app.activeModalWidget()
                    dialog.findChild(QTextEdit).document().destroyed.connect(lambda: destroyed())
                    if action == "Close":
                        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Close).click()
                    else:
                        QTest.keyClick(dialog, Qt.Key_Escape)

                QTimer.singleShot(0, dismiss)
                diagnostics.show_connection_problem(parent, problem)
                self.assertFalse(parent.findChildren(QDialog))
                destroyed.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
