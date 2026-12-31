# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Smoke and interaction tests for Qt in an isolated, empty folder."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PyQt5.QtCore import QLocale, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from core import Listing, backup
from i18n import configure_language
from link48 import Window, app_setup, current
from dialogs import Editor

BASE = Path(__file__).resolve().parent
FIXTURES = BASE / "tests" / "fixtures"


class WaylandAccessibility(unittest.TestCase):
    """Keep the first adapter export behind the Qt connection in the event queue."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def exercise(self, connected, registered):
        from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot
        from link48 import _WaylandAccessibility

        events = []

        class DBusConnection(QObject):
            enabledChanged = pyqtSignal(bool)

            @pyqtSlot(str)
            def connectA11yBus(self, address):
                events.append(("connect", address))

        helper = DBusConnection()
        helper.enabledChanged.connect(lambda enabled: events.append(("activate", enabled)))
        _WaylandAccessibility(self.app, "unix:path=/example")
        watcher = QObject(helper)
        self.assertEqual(events, [])
        with patch("PyQt5.QtDBus.QDBusConnection") as connection, patch("link48.qWarning") as warning:
            bus = connection.return_value
            bus.isConnected.return_value = connected
            bus.objectRegisteredAt.return_value = object() if registered else None
            self.app.processEvents()
            another = QObject(helper)
            self.app.processEvents()
            connection.assert_called_once_with("a11y")
            if not connected:
                warning.assert_called_once()
            else:
                warning.assert_not_called()
        self.assertIs(watcher.parent(), another.parent())
        return events

    def test_connect_then_export_once(self):
        self.assertEqual(self.exercise(True, False), [("connect", "unix:path=/example"), ("activate", True)])

    def test_no_export_without_a_connection(self):
        self.assertEqual(self.exercise(False, False), [("connect", "unix:path=/example")])

    def test_do_not_repeat_an_existing_export(self):
        self.assertEqual(self.exercise(True, True), [("connect", "unix:path=/example")])

    def test_scope_is_the_reviewed_wayland_snap(self):
        from unittest.mock import Mock
        from link48 import _WaylandAccessibility

        for snap, platform, version in ((False, "wayland", "5.15.18"), (True, "xcb", "5.15.18"),
                                         (True, "wayland", "5.15.19"), (True, "offscreen", "5.15.18")):
            app = Mock()
            app.platformName.return_value = platform
            with patch("link48.snap_runtime", return_value=snap), patch("link48.qVersion", return_value=version), \
                    patch("PyQt5.QtDBus.QDBusConnection") as connection:
                _WaylandAccessibility.install(app)
                connection.sessionBus.assert_not_called()


class DemoWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name)
        self.win = Window(self.dest)
        self.win.show()
        self.app.processEvents()
        self.addCleanup(self.win.close)
        self.dialog = patch("link48.alert", return_value=True)
        self.alert = self.dialog.start()
        self.addCleanup(self.dialog.stop)

    def wait(self):
        for _ in range(150):
            QTest.qWait(10)
            if not self.win.busy:
                return
        self.fail("Job did not return")

    def test_initial_and_refresh(self):
        w = self.win
        self.assertTrue(w.link.demo)
        self.assertFalse(w.send_btn.isEnabled())
        self.assertEqual((w.pc.rowCount(),w.hp.rowCount()), (3,3))
        w.refresh_btn.click()
        self.wait()
        self.assertEqual(w.hp.rowCount(),3)

    def test_file_tables_identify_their_side_after_reload(self):
        w = self.win
        for phase in ("initial", "empty", "reloaded"):
            with self.subTest(phase=phase):
                if phase == "empty":
                    w.folder = self.dest / "empty"
                    w.folder.mkdir()
                    w.load_local()
                    w.show_list(Listing(()))
                elif phase == "reloaded":
                    w.folder = self.dest
                    w.load_local()
                    w.show_list(w.demo.listing())
                for grid in (w.pc, w.hp):
                    self.assertEqual(grid.rowCount(), 0 if phase == "empty" else 3)
                    self.assertEqual([grid.horizontalHeaderItem(i).text() for i in range(grid.columnCount())],
                                     ["Name", "Type", "Size"])
                    self.assertIsNone(current(grid))
                self.assertEqual((w.pc.accessibleName(), w.hp.accessibleName()), ("This PC", "HP 48GX"))

    def test_first_tab_enters_table_without_changing_the_current_cell(self):
        from PyQt5.QtTest import QSignalSpy
        for grid in (self.win.pc, self.win.hp):
            with self.subTest(grid=grid):
                self.assertIsNone(current(grid))
                changes = QSignalSpy(grid.selectionModel().currentChanged)
                for _ in range(20):
                    if grid.hasFocus():
                        break
                    QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
                self.assertTrue(grid.hasFocus())
                self.assertEqual(len(changes), 0)
                self.assertIsNone(current(grid))
                QTest.keyClick(grid, Qt.Key_Down)
                self.assertEqual(grid.currentRow(), 1)
                self.assertEqual(len(changes), 1)
                self.assertIsNotNone(current(grid))

    @patch("PyQt5.QtDBus.QDBusConnection")
    def test_changed_row_count_renews_accessible_table_and_preserves_focus(self, connection):
        connection.return_value.isConnected.return_value = True
        w = self.win
        for side, following in (("pc", w.open_btn), ("hp", w.library_btn)):
            with self.subTest(side=side):
                grid = getattr(w, side)
                grid.setFocus()
                grid.selectRow(1)
                self.app.processEvents()
                self.assertIsNotNone(current(grid))
                title = grid.accessibleName()
                if side == "pc":
                    w.folder = self.dest / "vacant"
                    w.folder.mkdir()
                    w.load_local()
                else:
                    w.show_list(Listing(()))
                empty = getattr(w, side)
                self.assertIsNot(empty, grid)
                self.assertIs(self.app.focusWidget(), empty)
                self.assertEqual(empty.accessibleName(), title)
                self.assertIsNone(current(empty))
                QTest.keyClick(empty, Qt.Key_Tab)
                self.assertIs(self.app.focusWidget(), following)
                QTest.keyClick(following, Qt.Key_Tab, Qt.ShiftModifier)
                self.assertIs(self.app.focusWidget(), empty)
                if side == "pc":
                    w.folder = self.dest
                    w.load_local()
                else:
                    w.show_list(w.demo.listing())
                restored = getattr(w, side)
                self.assertIsNot(restored, empty)
                self.assertIs(self.app.focusWidget(), restored)
                self.assertEqual(restored.accessibleName(), title)
                self.assertIsNone(current(restored))
                restored.selectRow(0)
                self.assertTrue((w.send_btn if side == "pc" else w.get_btn).isEnabled())

    def test_table_uses_the_supplied_heading(self):
        from link48 import pane

        title = "Denne PC-en"
        card, grid, *_ = pane(title, "computer")
        self.addCleanup(card.deleteLater)
        self.assertEqual(grid.accessibleName(), title)

    def test_tab_leaves_file_tables_and_preserves_selection(self):
        w = self.win

        def press(key, modifiers=Qt.NoModifier):
            QTest.keyClick(self.app.focusWidget(), key, modifiers)
            self.app.processEvents()

        for table, previous, following in ((w.pc, w.refresh_btn, w.open_btn),
                                           (w.hp, w.get_btn, w.backup_btn)):
            for _ in range(8):
                if self.app.focusWidget() is table:
                    break
                press(Qt.Key_Tab)
            self.assertIs(self.app.focusWidget(), table)
            for width in (1100, 640, 1100):
                w.resize(width, 720)
                self.app.processEvents()
                press(Qt.Key_End, Qt.ControlModifier)
                press(Qt.Key_Home, Qt.ControlModifier)
                for row in range(3):
                    if row:
                        press(Qt.Key_Down)
                        press(Qt.Key_Right)
                    self.assertEqual((table.currentRow(), table.currentColumn()), (row, row))
                    selected = current(table)
                    self.assertIsNotNone(selected)
                    for direction, neighbor, reverse in ((Qt.NoModifier, following, Qt.ShiftModifier),
                                                         (Qt.ShiftModifier, previous, Qt.NoModifier)):
                        press(Qt.Key_Tab, direction)
                        self.assertIs(self.app.focusWidget(), neighbor)
                        press(Qt.Key_Tab, reverse)
                        self.assertIs(self.app.focusWidget(), table)
                        self.assertEqual(current(table), selected)

    def test_send_get_zip(self):
        w = self.win
        w.pc.selectRow(1)
        orig = current(w.pc).read_bytes()
        with patch("link48.QInputDialog.getText", return_value=("MIDDEL",True)):
            w.send_btn.click()
            self.wait()
            self.assertEqual(w.link.get("MIDDEL"), orig)
            self.assertEqual(w.hp.rowCount(), 4)
            w.send_btn.click()
            self.assertIn("already exists", str(self.alert.call_args))
        w.hp.selectRow(3)
        w.get_btn.click()
        self.wait()
        self.assertEqual((self.dest/"MIDDEL_1.rpl").read_bytes(), orig)
        w.backup_btn.click()
        self.wait()
        self.assertEqual(len(list(self.dest.glob("DEMO_*.zip"))),1)

    def test_editor(self):
        w = self.win
        editor = Editor(w, self.dest)
        editor.name.setText("ADDER")
        editor.editor.setPlainText("%%HP: T(3)A(D)F(.);\n« + »")
        editor.save()
        self.assertIn(rb"\<< + \>>", editor.saved.read_bytes())

    def test_offline(self):
        w = self.win
        with patch("link48.ports", return_value=[]), patch("link48.show_connection_problem") as problem:
            w.port.setCurrentIndex(w.port.findData("physical"))
            self.assertIsNone(w.link)
            self.assertEqual(w.hp.rowCount(), 0)
            w.connect_btn.click()
            self.wait()
        problem.assert_called_once()
        self.assertIsNone(w.link)
        self.assertFalse(w.send_btn.isEnabled())
        w.port.setCurrentIndex(0)
        self.assertEqual(w.hp.rowCount(), 3)


class LanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name)
        self.addCleanup(configure_language, self.app)

    def select_language(self, language, catalog_dir=FIXTURES):
        with patch.dict(os.environ, {"LINK48_LANGUAGE": language}):
            configure_language(self.app, catalog_dir=catalog_dir)

    def test_english_default_on_norwegian_desktop(self):
        # Qt reads the system locale at process startup.
        env = dict(os.environ, LANG="nb_NO.UTF-8", LC_ALL="nb_NO.UTF-8", LANGUAGE="nb_NO",
                   XDG_RUNTIME_DIR=str(self.dest), QT_QPA_PLATFORM="offscreen")
        env.pop("LINK48_LANGUAGE", None)
        script = """\
from pathlib import Path
import errno, json, os, sys
from PyQt5.QtCore import QLocale
from link48 import Window, app_setup, size_str
from dialogs import Editor
app = app_setup()
window = Window(Path(sys.argv[1]))
editor = Editor(window, window.folder)
print(json.dumps([QLocale.system().name(), QLocale().language() == QLocale.English,
                  window.scan_btn.text(), editor.windowTitle(), size_str(1536), os.strerror(errno.ENOENT)]))
"""
        output = subprocess.check_output([sys.executable, "-B", "-c", script, str(self.dest)],
                                         cwd=BASE, env=env, text=True)
        self.assertEqual(json.loads(output), ["nb_NO", True, "Scan", "48Link · User RPL Editor",
                                             "1.5 KiB", "No such file or directory"])

    def test_regional_catalog_translates_widgets_and_placeholders(self):
        self.select_language("fr_CA")
        self.assertEqual(QLocale().name(), "fr_CA")
        window = Window(self.dest)
        editor = Editor(window, self.dest)
        self.assertEqual(window.scan_btn.text(), "Détecter")
        self.assertEqual(window.pc_count.text(), "3 fichiers")
        self.assertEqual(editor.name.placeholderText(), "Nom de fichier sans .rpl")
        self.assertEqual(window.get_btn.text(), "Receive to PC")  # Untranslated key.

    def test_missing_and_invalid_catalogs_fall_back_to_english(self):
        (self.dest / "48link_de.qm").write_bytes(b"invalid test catalog")
        for language in ("es", "de"):
            with self.subTest(language=language):
                self.select_language("fr_CA")
                self.select_language(language, self.dest)
                self.assertEqual(QLocale().language(), QLocale.English)
                self.assertEqual(Window(self.dest).scan_btn.text(), "Scan")

    def test_backup_keeps_data_identifiers_under_translation(self):
        self.select_language("fr_CA")
        window = Window(self.dest)
        payload = b"HPHP48-R\x00\x01\x02"
        window.demo.send("TEST", payload)
        listing = Listing(window.demo.listing().items)  # Listing without a path from the calculator.
        with patch.object(window.demo, "listing", return_value=listing):
            window.show_list(listing)
            self.assertEqual(window.hp_path.text(), "Répertoire courant")
            row = window.hp.rowCount() - 1
            self.assertEqual(window.hp.item(row, 0).text(), "TEST")
            self.assertEqual(window.hp.item(row, 1).text(), "Objet binaire")
            with ZipFile(backup(window.demo, self.dest)) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["format"], "GXLink 1")
                self.assertEqual(manifest["path"], "Aktiv mappe")
                entry = next(item for item in manifest["objects"] if item["name"] == "TEST")
                self.assertEqual(entry["type"], "Binærobjekt")
                self.assertEqual(archive.read("objects/TEST.hp"), payload)


if __name__ == "__main__":
    unittest.main()
