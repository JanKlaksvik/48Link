# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Check calculator docking and integration with the emulator transfer state machine."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QSettings, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from emulator import EmulatorConfig, PRIVATE_ENGINE
from emulator_setup import EmulatorSetup, STOCK_ENGINE, load_config, save_config
from link48 import Window, app_setup
from test_emulator_ui import CalculatorClient, ControlledSession


class LiveSession(ControlledSession):
    """Use the production state transitions with a deterministic private worker."""

    def __init__(self, parent):
        super().__init__(parent)
        self.control_jobs = []
        self.frames_requested = 0

    def start(self, config, mode="ASC"):
        super().start(config, mode)
        if config.private:
            self._control = self
            self._phase = "calculator"
        self.ready()

    def accepts_press(self):
        return True

    def submit(self, name, *args):
        self.control_jobs.append((name, *args))

    def request_screen(self):
        self.frames_requested += 1
        self.screenChanged.emit(["." * 131] * 64)

    def session_callback(self, name):
        # The real worker signals the end of these transitions asynchronously.
        if name == "prepare":
            self._phase = "server"
            self._state("running")
        else:
            self._phase = "calculator"
            self._state("disconnected")


class CalculatorWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        with patch("link48.EmulatorSession", LiveSession):
            self.window = Window(self.directory)
        self.w = self.window
        self.w.show()
        self.w.port.setCurrentIndex(self.w.port.findData("emulator"))
        self.w.emulator_config = EmulatorConfig(PRIVATE_ENGINE, self.directory / "rom",
                                                self.directory / "profile", private=True)
        self.w.start_emulator_btn.click()
        self.app.processEvents()
        self.addCleanup(self.w.close)
        self.addCleanup(self.w.session.ended)
        client = patch("link48.EmulatorKermit", CalculatorClient)
        client.start()
        self.addCleanup(client.stop)

    def wait_for(self, predicate):
        until = time.monotonic() + 2
        while not predicate():
            if time.monotonic() > until:
                self.fail("Qt event timed out")
            QTest.qWait(5)

    def connect_to_server(self):
        self.w.connect_btn.click()
        self.assertEqual(self.w.session.state, "preparing")
        self.w.session.session_callback("prepare")
        self.wait_for(lambda: self.w.session.state == "connected" and not self.w.busy)

    def test_dock_close_reopen_and_hidden_refresh(self):
        w, dock = self.w, self.w.calculator_panel
        self.assertTrue(w.panel_btn.isChecked())
        self.assertEqual(dock.mode, "calculator")
        self.assertTrue(w.screen_timer.isActive())
        dock.setFloating(True)
        self.assertTrue(dock.isFloating())
        dock.close()
        self.assertFalse(w.panel_btn.isChecked())
        self.assertFalse(w.screen_timer.isActive())
        frames = w.session.frames_requested
        QTest.qWait(145)
        self.assertEqual(w.session.frames_requested, frames)
        w.panel_btn.click()
        self.assertTrue(dock.isVisible())
        self.assertTrue(dock.isFloating())
        self.assertTrue(w.screen_timer.isActive())
        dock.setFloating(False)
        self.assertEqual(w.dockWidgetArea(dock), Qt.RightDockWidgetArea)

    def test_keyboard_locked_during_prepare_and_jobs_and_finish_rearms_it(self):
        w, dock = self.w, self.w.calculator_panel
        self.assertTrue(dock.buttons["2"].isEnabled())
        self.connect_to_server()
        self.assertEqual(dock.mode, "server")
        self.assertFalse(dock.buttons["2"].isEnabled())
        transfer_started, release = Event(), Event()
        client = w.link

        def listing():
            transfer_started.set()
            release.wait(2)
            return CalculatorClient.listing(client)

        with patch.object(client, "listing", side_effect=listing):
            w.refresh_btn.click()
            try:
                self.wait_for(transfer_started.is_set)
                self.assertEqual(dock.mode, "transfer")
                self.assertFalse(dock.return_button.isVisible())
                prior_jobs = list(w.session.control_jobs)
                dock.keyDown.emit("2")
                self.assertEqual(w.session.control_jobs, prior_jobs)
            finally:
                release.set()
            self.wait_for(lambda: not w.busy)
        dock.return_button.click()
        self.wait_for(lambda: not w.busy and w.session.state == "disconnected")
        self.assertEqual(client.finishes, 1)
        self.assertIsNone(w.link)
        self.assertEqual(dock.mode, "calculator")
        QTest.mouseClick(dock.buttons["2"], Qt.LeftButton)
        self.assertEqual(w.session.control_jobs[-2:], [("down", "2"), ("up", "2")])

    def test_transfer_failure_requires_explicit_recovery(self):
        w, dock = self.w, self.w.calculator_panel
        self.connect_to_server()
        with patch("link48.alert"), patch.object(w.link, "listing", side_effect=OSError("interrupted")):
            w.refresh_btn.click()
            self.wait_for(lambda: not w.busy)
        self.assertEqual(w.session.state, "uncertain")
        self.assertEqual(dock.mode, "uncertain")
        self.assertFalse(w.connect_btn.isEnabled())
        self.assertFalse(dock.buttons["enter"].isEnabled())
        with patch("link48.alert", return_value=False):
            dock.return_button.click()
        self.assertEqual(w.session.state, "uncertain")
        with patch("link48.alert", return_value=True):
            dock.return_button.click()
        self.assertEqual(w.session.state, "preparing")
        self.assertEqual(w.session.control_jobs[-1][0], "return")
        w.session.session_callback("return")
        self.assertTrue(dock.buttons["enter"].isEnabled())

    def test_setup_engine_presets_and_legacy_preferences(self):
        settings = QSettings(str(self.directory / "settings.ini"), QSettings.IniFormat)
        config = self.w.emulator_config
        save_config(settings, config)
        self.assertTrue(load_config(settings).private)
        settings.remove("emulator/private")
        self.assertFalse(load_config(settings).private)
        dialog = EmulatorSetup(self.w, config)
        self.assertEqual(dialog.engine_combo.currentData(), "private")
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("stock"))
        self.assertEqual(dialog.executable.text(), str(STOCK_ENGINE))
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        self.assertEqual(dialog.executable.text(), str(PRIVATE_ENGINE))


if __name__ == "__main__":
    unittest.main()
