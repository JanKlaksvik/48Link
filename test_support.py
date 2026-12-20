# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Voluntary support via the real Help menu. Browser handoffs are intercepted.

The reserved .invalid hostname is an inert test fixture, never a project URL.
"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QIcon
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QLineEdit

from core import VERSION
from link48 import Window, app_setup
from support import SupportDialog, donation_url
from style import apply_desktop_theme


FIXTURE_URL = "https://support.invalid/development?reference=qa%20case"


class SupportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = self.folder / "support.json"
        opener = patch.object(QDesktopServices, "openUrl", return_value=True)
        self.open_url = opener.start()
        self.addCleanup(opener.stop)

    def configure(self, value):
        self.config.write_text(json.dumps({"donation_url": value}), encoding="utf-8")

    def dialog(self):
        dialog = SupportDialog(config_path=self.config)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def window(self):
        win = Window(self.folder / "programs")
        self.addCleanup(win.deleteLater)
        self.addCleanup(win.close)
        win.show()
        self.app.processEvents()
        return win

    def test_support_dialog_explains_choices_and_displays_the_application_icon(self):
        previous = self.app.windowIcon()
        self.addCleanup(self.app.setWindowIcon, previous)
        icon = QIcon(str(Path(__file__).with_name("snap") / "gui" / "icon.png"))
        self.assertFalse(icon.isNull())
        self.app.setWindowIcon(icon)
        dialog = self.dialog()
        labels = dialog.findChildren(QLabel)
        words = " ".join(label.text() for label in labels).casefold()
        for term in ("free", "all features", "without payment", "voluntary", "development",
                     "maintenance", "testing", "documentation"):
            self.assertIn(term, words)
        pixels = [label.pixmap() for label in labels if label.pixmap() and not label.pixmap().isNull()]
        self.assertTrue(any(icon.pixmap(pm.size()).toImage() == pm.toImage() for pm in pixels))
        self.assertFalse(dialog.findChildren(QLineEdit))
        self.open_url.assert_not_called()

    def test_missing_empty_and_malformed_configuration_disable_the_button(self):
        for data in (None, b"{}", b'{"donation_url": ""}', b'{"donation_url": null}',
                     b'{"donation_url": []}', b"[]", b"{", b"\xff"):
            with self.subTest(data=data):
                if data is not None:
                    self.config.write_bytes(data)
                self.assertIsNone(donation_url(self.config))
                dialog = self.dialog()
                self.assertFalse(dialog.donate_button.isEnabled())
                self.assertTrue(dialog.status_label.text().strip())
                dialog.donate_button.click()
                dialog.close()
        self.open_url.assert_not_called()

    def test_support_text_follows_light_and_dark_desktop_palettes(self):
        palette = self.app.palette()
        stylesheet = self.app.styleSheet()
        self.addCleanup(self.app.setPalette, palette)
        self.addCleanup(self.app.setStyleSheet, stylesheet)
        for dark in (False, True):
            with self.subTest(dark=dark), patch.dict(os.environ, GTK_THEME="Adwaita:dark" if dark else "Adwaita"):
                apply_desktop_theme(self.app)
                dialog = self.dialog()
                background = dialog.palette().window().color().lightness()
                status_text = dialog.status_label.palette().windowText().color().lightness()
                self.assertEqual(background < 128, dark)
                self.assertEqual(status_text > background, dark)
                dialog.close()

    def test_invalid_or_non_web_addresses_stay_disabled(self):
        for value in ("relative/page", "//support.invalid/path", "https:///missing-host",
                      "file:///tmp/fixture", "mailto:fixture@support.invalid", "javascript:void(0)",
                      "http://support.invalid", "https://user:pass@support.invalid/path",
                      "https://support.invalid:invalid", "https://sup port.invalid"):
            with self.subTest(value=value):
                self.configure(value)
                self.assertIsNone(donation_url(self.config))
                dialog = self.dialog()
                self.assertFalse(dialog.donate_button.isEnabled())
                dialog.donate_button.click()
                dialog.close()
        self.open_url.assert_not_called()

    def test_explicit_click_hands_the_exact_configured_qurl_to_the_browser(self):
        self.configure(FIXTURE_URL)
        dialog = self.dialog()
        self.assertTrue(dialog.donate_button.isEnabled())
        self.open_url.assert_not_called()
        QTest.mouseClick(dialog.donate_button, Qt.LeftButton)
        self.open_url.assert_called_once()
        url, = self.open_url.call_args.args
        self.assertIsInstance(url, QUrl)
        self.assertEqual(bytes(url.toEncoded()), FIXTURE_URL.encode("ascii"))

    def test_failed_browser_handoff_shows_feedback_and_allows_explicit_retry(self):
        self.open_url.side_effect = [False, True]
        self.configure(FIXTURE_URL)
        dialog = self.dialog()
        status = dialog.status_label.text()
        QTest.mouseClick(dialog.donate_button, Qt.LeftButton)
        failure = dialog.status_label.text()
        self.assertNotEqual(failure, status)
        self.assertIn("browser", failure.casefold())
        self.assertTrue(dialog.status_label.isVisible())
        self.assertTrue(dialog.donate_button.isEnabled())
        self.assertEqual(self.open_url.call_count, 1)
        QTest.mouseClick(dialog.donate_button, Qt.LeftButton)
        self.assertEqual(self.open_url.call_count, 2)
        self.assertNotEqual(dialog.status_label.text(), failure)
        self.assertIn("support.invalid", dialog.status_label.text())

    def test_help_menu_opens_support_only_on_request(self):
        self.configure(FIXTURE_URL)
        with patch("support.SUPPORT_CONFIG", self.config):
            win = self.window()
            help_menu = next(a.menu() for a in win.menuBar().actions() if a.text() == "Help")
            actions = {a.text(): a for a in help_menu.actions()}
            self.assertIn("User Manual", actions)
            self.assertIn("Support Development", actions)
            with patch("link48.QMessageBox.about") as about:
                actions["About 48Link"].trigger()
                about.assert_called_once()
                about_text = about.call_args.args[2]
                self.assertIn(VERSION, about_text)
                self.assertIn("free to use", about_text)
                self.assertIn("without payment", about_text)
                self.assertIn("Help → Support Development", about_text)
                self.assertIn("48Link is a private project owned by Jan Olsen.", about_text)
                self.assertIn("GPL-3.0-only", about_text)
                self.assertIn("LICENSE", about_text)
                self.assertIn("48Link is not affiliated with or endorsed by HP.", about_text)
            self.assertFalse(win.findChildren(SupportDialog))
            actions["Support Development"].trigger()
            self.app.processEvents()
            self.assertTrue(win.support_window.isVisible())
            self.assertTrue(win.support_window.donate_button.isEnabled())
            win.support_window.close()
            self.config.unlink()
            actions["Support Development"].trigger()
            self.assertFalse(win.support_window.donate_button.isEnabled())
            win.support_window.close()
        self.open_url.assert_not_called()

    def test_offline_demo_and_manual_work_with_missing_support_configuration(self):
        with patch("support.SUPPORT_CONFIG", self.config), \
                patch("socket.socket.connect", side_effect=AssertionError("Unexpected network connection")):
            win = self.window()
            self.assertTrue(win.link.demo)
            win.support_action.trigger()
            self.assertFalse(win.support_window.donate_button.isEnabled())
            win.support_window.close()
            win.pc.selectRow(1)
            original = (win.folder / "MIDDEL.rpl").read_bytes()
            with patch("link48.QInputDialog.getText", return_value=("TESTOFFLINE", True)):
                win.send_btn.click()
                for _ in range(150):
                    if not win.busy:
                        break
                    QTest.qWait(10)
            self.assertFalse(win.busy)
            self.assertEqual(win.demo.get("TESTOFFLINE"), original)
            win.manual_action.trigger()
            self.assertTrue(win.manual_window.isVisible())
            self.assertIn("index.html", win.manual_window.pages)
            win.manual_window.close()
        self.open_url.assert_not_called()
