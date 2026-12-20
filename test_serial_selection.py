# SPDX-License-Identifier: GPL-3.0-only
"""Discover and select physical serial ports using synthetic device inventories."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QEvent, QSettings
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core import Entry, Issue, Listing, rpl
from link48 import Window
from transport import Kermit, UploadInterrupted, ports


class PortDiscoveryTests(unittest.TestCase):
    def test_numeric_order_device_filter_and_unavailable_nodes(self):
        names = ("ttyS10", "tty0", "ttyUSB10", "ttyACM8", "ttyS2", "ttyACM10", "ttyUSB2",
                 "ttyS9", "ttyUSB1", "ttyUSB3", "ttyUSB0", "ttyACM0", "ttyACMx")
        paths = [Path("/dev") / n for n in names]

        def character(path):
            if path.name == "ttyUSB3":
                raise PermissionError
            return path.name != "ttyUSB1"

        with patch.object(Path, "glob", return_value=paths), \
             patch.object(Path, "is_symlink", lambda p: p.name == "ttyUSB0"), \
             patch.object(Path, "is_char_device", character), \
             patch.object(Path, "exists", lambda p: p.parts[-3] != "ttyS9"):
            self.assertEqual(ports(), ["/dev/" + n for n in (
                "ttyUSB2", "ttyUSB10", "ttyACM0", "ttyACM8", "ttyACM10", "ttyS2", "ttyS10")])


class SerialSelectionTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "XDG_DATA_HOME": str(self.root / "data"), "XDG_CONFIG_HOME": str(self.root / "settings"),
            "XDG_CACHE_HOME": str(self.root / "cache"), "LINK48_SNAP_RUNTIME": "0",
        }))
        self.settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        self.enterContext(patch("link48.QSettings", return_value=self.settings))
        self.inventory = self.enterContext(patch("link48.ports", return_value=["/dev/ttyS1"]))
        self.listing = Listing((Entry("EXISTING", 12, "Program"),), "{ HOME }")
        self.list_ports = self.enterContext(patch.object(Kermit, "listing", return_value=self.listing))
        self.enterContext(patch.object(Kermit, "disconnect"))
        self.enterContext(patch("link48.alert"))
        self.w = self.window()

    def window(self):
        w = Window()
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        w.show()
        self.app.processEvents()
        return w

    def physical(self, window=None):
        w = window or self.w
        w.port.setCurrentIndex(w.port.findData("physical"))

    def until(self, condition):
        end = time.monotonic() + 3
        while not condition() and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(condition())

    def connect(self):
        self.w.connect_btn.click()
        self.until(lambda: not self.w.busy)
        self.assertIsInstance(self.w.link, Kermit)

    def test_hotplug_discovers_additions_and_removals_only_in_physical_mode(self):
        w = self.w
        self.inventory.assert_not_called()
        w.port_timer.setInterval(20)
        self.physical()
        self.assertEqual(w.selected_serial_port(), "/dev/ttyS1")
        self.inventory.return_value = ["/dev/ttyUSB12", "/dev/ttyS1"]
        self.until(lambda: w.selected_serial_port() == "/dev/ttyUSB12")
        self.inventory.return_value = ["/dev/ttyS1"]
        self.until(lambda: w.serial_port.findData("/dev/ttyUSB12") == -1)
        self.assertEqual(w.selected_serial_port(), "")
        self.assertEqual(w.serial_port.currentIndex(), -1)
        self.assertEqual(w.serial_port.lineEdit().placeholderText(), "Select serial port…")
        self.assertGreaterEqual(w.serial_port.findData("/dev/ttyS1"), 0)
        self.inventory.return_value = []
        self.until(lambda: not w.selected_serial_port())
        self.assertFalse(self.w.busy)
        self.list_ports.assert_not_called()
        w.port.setCurrentIndex(w.port.findData("emulator"))
        self.assertFalse(w.port_timer.isActive())

    def test_manual_choice_and_in_progress_entry_survive_detection(self):
        self.inventory.return_value = ["/dev/ttyUSB1", "/dev/ttyS1"]
        self.physical()
        w = self.w
        w.serial_port.setCurrentIndex(w.serial_port.findData("/dev/ttyS1"))
        w.serial_port.activated[str].emit(w.serial_port.currentText())
        self.inventory.return_value = ["/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyS1"]
        w.scan_btn.click()
        self.assertEqual(w.selected_serial_port(), "/dev/ttyS1")
        editor = w.serial_port.lineEdit()
        editor.selectAll()
        QTest.keyClicks(editor, "/dev/ttyACM17")
        editor.setCursorPosition(7)
        self.inventory.return_value = []
        w.scan_btn.click()
        self.assertEqual(w.selected_serial_port(), "/dev/ttyACM17")
        self.assertEqual(editor.cursorPosition(), 7)
        self.connect()
        self.assertEqual(w.link.port, "/dev/ttyACM17")

    def test_last_successful_port_is_restored_without_overriding_manual_choice(self):
        self.inventory.return_value = ["/dev/ttyUSB1", "/dev/ttyUSB23"]
        self.physical()
        w = self.w
        w.serial_port.setCurrentIndex(1)
        self.assertFalse(self.settings.contains("last_serial_port"))
        self.connect()
        self.settings.sync()
        self.assertEqual(self.settings.value("last_serial_port"), "/dev/ttyUSB23")
        other = self.window()
        self.physical(other)
        self.assertEqual(other.selected_serial_port(), "/dev/ttyUSB23")
        other.serial_port.setCurrentIndex(0)
        self.list_ports.side_effect = Issue("Test listing failed")
        other.connect_btn.click()
        self.until(lambda: not other.busy)
        self.assertIsNone(other.link)
        self.assertEqual(self.settings.value("last_serial_port"), "/dev/ttyUSB23")

    def test_unplug_during_initial_listing_cannot_complete_the_old_connection(self):
        self.inventory.return_value = ["/dev/ttyUSB2", "/dev/ttyS1"]
        self.physical()
        started, release = Event(), Event()

        def late_listing():
            started.set()
            release.wait(timeout=3)
            return self.listing

        self.list_ports.side_effect = late_listing
        self.w.connect_btn.click()
        self.until(started.is_set)
        self.inventory.return_value = ["/dev/ttyS1"]
        self.w._refresh_serial_ports()
        release.set()
        self.until(lambda: not self.w.busy)
        self.assertIsNone(self.w.link)
        self.assertFalse(self.settings.contains("last_serial_port"))
        self.assertFalse(self.w.listing.items)

    def test_connected_port_stays_selected_until_its_adapter_is_removed(self):
        self.inventory.return_value = ["/dev/ttyACM1", "/dev/ttyS1"]
        self.physical()
        self.connect()
        old = self.w.link
        self.inventory.return_value = ["/dev/ttyUSB0", "/dev/ttyACM1"]
        self.w._refresh_serial_ports()
        self.assertIs(self.w.link, old)
        self.assertEqual(self.w.selected_serial_port(), "/dev/ttyACM1")
        self.inventory.return_value = ["/dev/ttyUSB0"]
        self.w._refresh_serial_ports()
        self.assertIsNone(self.w.link)
        self.assertFalse(self.w.listing.items)
        self.assertEqual(self.w.selected_serial_port(), "")
        self.assertTrue(self.w.connect_btn.isEnabled())
        self.list_ports.assert_called_once()

    def test_wait_for_removed_usb_through_scans_then_reselect_remembered_port(self):
        legacy = "/dev/ttyS1"
        remembered = "/dev/ttyACM7"
        self.inventory.return_value = [remembered, legacy]
        self.physical()
        self.connect()
        self.inventory.return_value = [legacy]
        self.w._refresh_serial_ports()
        self.assertEqual(self.w.selected_serial_port(), "")
        for devices in ([legacy], ["/dev/ttyUSB0", legacy], []):
            self.inventory.return_value = devices
            self.w.scan_btn.click()
            self.assertEqual(self.w.serial_port.currentIndex(), -1)
            self.assertEqual(self.w.selected_serial_port(), "")
        self.inventory.return_value = ["/dev/ttyUSB0", remembered, legacy]
        self.w.scan_btn.click()
        self.assertEqual(self.w.selected_serial_port(), remembered)
        self.assertEqual(self.settings.value("last_serial_port"), remembered)
        self.assertIsNone(self.w.link)
        self.list_ports.assert_called_once()

    def test_manual_choice_while_usb_absent_takes_priority_when_it_returns(self):
        usb, legacy = "/dev/ttyUSB2", "/dev/ttyS1"
        self.inventory.return_value = [usb, legacy]
        self.physical()
        self.connect()
        self.inventory.return_value = [legacy]
        self.w._refresh_serial_ports()
        self.assertEqual(self.w.selected_serial_port(), "")
        combo = self.w.serial_port
        combo.setCurrentIndex(combo.findData(legacy))
        combo.activated[str].emit(legacy)
        self.inventory.return_value = [usb, legacy]
        self.w.scan_btn.click()
        self.assertEqual(self.w.selected_serial_port(), legacy)
        self.assertEqual(self.settings.value("last_serial_port"), usb)
        self.assertIsNone(self.w.link)
        self.list_ports.assert_called_once()

    def test_returning_usb_before_first_connection_reselects_without_saving_or_connecting(self):
        usb, legacy = "/dev/ttyUSB4", "/dev/ttyS1"
        self.inventory.return_value = [usb, legacy]
        self.physical()
        self.assertEqual(self.w.selected_serial_port(), usb)
        self.inventory.return_value = [legacy]
        self.w.scan_btn.click()
        self.assertEqual(self.w.selected_serial_port(), "")
        self.inventory.return_value = [usb, legacy]
        self.w.scan_btn.click()
        self.assertEqual(self.w.selected_serial_port(), usb)
        self.assertFalse(self.settings.contains("last_serial_port"))
        self.assertIsNone(self.w.link)
        self.list_ports.assert_not_called()

    def test_removing_manual_usb_choice_leaves_other_present_remembered_port_unselected(self):
        remembered, manual = "/dev/ttyUSB2", "/dev/ttyUSB5"
        self.settings.setValue("last_serial_port", remembered)
        w = self.window()
        self.inventory.return_value = [remembered, manual]
        self.physical(w)
        self.assertEqual(w.selected_serial_port(), remembered)
        w.serial_port.setCurrentIndex(w.serial_port.findData(manual))
        w.serial_port.activated[str].emit(manual)
        self.inventory.return_value = [remembered]
        w.scan_btn.click()
        self.assertEqual(w.selected_serial_port(), "")
        self.inventory.return_value = []
        w.scan_btn.click()
        self.inventory.return_value = [remembered]
        w.scan_btn.click()
        self.assertEqual(w.selected_serial_port(), remembered)
        self.list_ports.assert_not_called()

    def test_unplug_cancels_upload_and_keeps_ambiguous_payload_for_inspection(self):
        self.inventory.return_value = ["/dev/ttyUSB2", "/dev/ttyUSB3"]
        self.physical()
        self.connect()
        old = self.w.link
        entered = Event()

        def interrupted(name, data, *, expected_path):
            entered.set()
            if not old.cancel_event.wait(timeout=3):
                raise AssertionError("Removal did not cancel the transfer")
            raise UploadInterrupted("Delivery uncertain")

        data = rpl(r"\<< 2 + \>>")
        with patch.object(old, "send", side_effect=interrupted) as send, \
             patch("link48.QInputDialog.getText", return_value=("CHECK", True)):
            self.w.send_snapshot(data, "sample.rpl", "CHECK", self.w)
            self.until(entered.is_set)
            self.inventory.return_value = ["/dev/ttyUSB3"]
            self.w._refresh_serial_ports()
            self.until(lambda: not self.w.busy)
        send.assert_called_once()
        self.assertIsNone(self.w.link)
        self.assertFalse(self.w.listing.items)
        self.assertEqual(self.w.selected_serial_port(), "")
        self.assertEqual(self.w.pending_uploads[(("physical", "/dev/ttyUSB2"), "{ HOME }", "CHECK")], data)
        self.assertIn("inspect the object before retrying", self.w.log.toPlainText())


if __name__ == "__main__":
    unittest.main()
