# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise target controls and worker completion using a deterministic Qt session."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QSettings
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog

from core import Entry, Listing
from emulator import EmulatorConfig, EmulatorSession
from emulator_setup import EmulatorSetup, load_config
from link48 import Window, app_setup
from transport import Kermit


class ControlledSession(EmulatorSession):
    """Emit process events explicitly. Keep the production connection state machine."""
    @property
    def active(self):
        return self.state not in {"stopped", "error"}

    def start(self, config, mode="ASC"):
        self.config, self.mode = config, mode
        self._state("starting")

    def _request_stop(self):
        self._state("stopping")

    def ready(self):
        if self._restart_mode:
            self.mode, self._restart_mode = self._restart_mode, None
        self.endpoint = object()
        self._state("running")

    def ended(self, error=""):
        self.endpoint = None
        self.last_error = error
        self._state("error" if error else "stopped")
        if error:
            self.errorOccurred.emit(error)


class CalculatorClient(Kermit):
    def __init__(self, endpoint, profile):
        super().__init__("emulator")
        self.emulator_profile = profile
        self.finishes = 0

    def listing(self):
        return Listing((Entry("MIDDEL", 14, "Program"),), "{ HOME }")

    def disconnect(self):
        self.finishes += 1


class EmulatorWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with patch("link48.EmulatorSession", ControlledSession):
            self.w = Window(self.root)
        client = patch("link48.EmulatorKermit", CalculatorClient)
        client.start()
        self.addCleanup(client.stop)
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.session.ended)
        alerts = patch("link48.alert", return_value=True)
        self.alert = alerts.start()
        self.addCleanup(alerts.stop)
        self.config = EmulatorConfig(self.root / "saturnus", self.root / "rom", self.root / "profile")
        self.w.port.setCurrentIndex(self.w.port.findData("emulator"))

    def until(self, predicate):
        end = time.monotonic() + 3
        while not predicate():
            if time.monotonic() > end:
                self.fail("Timed out while waiting for the Qt operation")
            QTest.qWait(5)

    def start_and_connect(self):
        w = self.w
        w.emulator_config = self.config
        w.start_emulator_btn.click()
        self.assertEqual(w.session.state, "starting")
        self.assertFalse(w.connect_btn.isEnabled())
        w.session.ready()
        self.assertEqual(w.state.text(), "Emulator running")
        w.connect_btn.click()
        self.until(lambda: not w.busy)
        self.assertEqual(w.session.state, "connected")

    def test_target_controls_and_physical_serial_selection(self):
        w = self.w
        self.assertEqual([w.port.itemText(i) for i in range(w.port.count())],
                         ["Offline Demo", "Physical Calculator", "HP48GX Emulator"])
        self.assertTrue(w.emulator_bar.isVisible())
        self.assertTrue(w.setup_btn.isEnabled())
        self.assertFalse(w.connect_btn.isEnabled())
        self.assertTrue(w.serial_port.isHidden())
        w.port.setCurrentIndex(w.port.findData("physical"))
        self.assertTrue(w.emulator_bar.isHidden())
        with patch("link48.ports", return_value=["/dev/ttyUSB17"]):
            w.scan_btn.click()
        w.serial_port.setCurrentIndex(w.serial_port.findData("/dev/ttyUSB17"))
        with patch.object(Kermit, "listing", return_value=Listing(())), patch.object(Kermit, "disconnect"):
            w.connect_btn.click()
            self.until(lambda: not w.busy)
            self.assertEqual(w.link.port, "/dev/ttyUSB17")
            w.connect_btn.click()
            self.until(lambda: not w.busy)
        w.port.setCurrentIndex(w.port.findData("demo"))
        self.assertIs(w.link, w.demo)

    def test_setup_validation_and_persistence(self):
        w = self.w
        file = str(self.root / "preferences.ini")
        w.preferences = QSettings(file, QSettings.IniFormat)
        dialog = EmulatorSetup(w, self.config)
        dialog.accept()
        self.assertTrue(dialog.problem.text())
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertFalse(self.config.profile.exists())

        def save(dialog):
            dialog.executable.setText(str(self.config.executable))
            dialog.rom.setText(str(self.config.rom))
            dialog.profile.setText(str(self.config.profile))
            dialog.accept()
            return dialog.result()

        with patch("emulator_setup.validate_config") as validate, patch.object(EmulatorSetup, "exec_", save):
            w.setup_btn.click()
            validate.assert_called_once_with(self.config)
        w.preferences.sync()
        self.assertEqual(load_config(QSettings(file, QSettings.IniFormat)), self.config)
        self.assertEqual(w.emulator_config, self.config)
        self.assertEqual(w.session.state, "stopped")

    def test_finish_then_change_mode_and_reconnect(self):
        w = self.w
        self.start_and_connect()
        first = w.link
        self.assertFalse(w.mode_combo.isEnabled())
        self.assertFalse(w.backup_btn.isEnabled())
        self.assertFalse(w.port.isEnabled())
        w.connect_btn.click()
        self.until(lambda: not w.busy)
        self.assertEqual(first.finishes, 1)
        self.assertEqual(w.state.text(), "Kermit disconnected")
        self.assertIsNone(w.link)
        w.mode_combo.setCurrentIndex(w.mode_combo.findData("BIN"))
        w.connect_btn.click()
        self.assertEqual(w.session.state, "stopping")
        w.session.ready()
        self.until(lambda: w.session.state == "connected" and not w.busy)
        self.assertIsNot(w.link, first)
        self.assertEqual(w.session.mode, "BIN")
        self.assertTrue(w.backup_btn.isEnabled())
        w.pc.selectRow(0)
        w.send_btn.click()
        self.assertIn("requires ASC", str(self.alert.call_args))
        self.assertFalse(w.busy)
        w.show_list(Listing(w.listing.items, w.listing.path, ("unrecognized record",)))
        self.assertFalse(w.send_btn.isEnabled())
        self.assertFalse(w.backup_btn.isEnabled())
        w.stop_emulator_btn.click()
        self.assertIsNone(w.link)
        w.session.ended()
        self.assertTrue(w.port.isEnabled())

    def test_unexpected_exit_discards_late_directory_and_cancels_worker(self):
        w = self.w
        self.start_and_connect()
        started, release = Event(), Event()

        def delayed():
            started.set()
            release.wait(2)
            return Listing((Entry("STALE", 3, "String"),))

        with patch.object(w.link, "listing", side_effect=delayed):
            w.refresh_btn.click()
            self.until(started.is_set)
            w.session.ended("Unexpected emulator exit")
            self.assertTrue(w.cancel.is_set())
            release.set()
            self.until(lambda: not w.busy)
        self.assertEqual(w.notice.text(), "Unexpected emulator exit")
        self.assertIsNone(w.link)
        self.assertEqual(w.hp.rowCount(), 0)
        self.assertFalse(w.send_btn.isEnabled())
        self.assertTrue(w.start_emulator_btn.isEnabled())

    def test_close_cancels_worker_then_waits_for_shutdown(self):
        w = self.w
        self.start_and_connect()
        canceled = w.link.cancel_event
        started = Event()

        def delayed():
            started.set()
            canceled.wait(2)
            return Listing(())

        with patch.object(w.link, "listing", side_effect=delayed):
            w.refresh_btn.click()
            self.until(started.is_set)
            w.close()
            self.assertTrue(canceled.is_set())
            self.until(lambda: w.session.state == "stopping")
        self.assertTrue(w.isVisible())
        w.session.ended()
        self.until(lambda: not w.isVisible())
        self.alert.assert_not_called()

    def test_failed_shutdown_keeps_error_visible(self):
        w = self.w
        self.start_and_connect()
        w.close()
        self.assertEqual(w.session.state, "stopping")
        w.session.ended("Cannot save calculator state")
        self.app.processEvents()
        self.assertTrue(w.isVisible())
        self.assertEqual(w.notice.text(), "Cannot save calculator state")
        self.assertTrue(w.start_emulator_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
