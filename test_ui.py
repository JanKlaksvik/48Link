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

from PyQt5.QtCore import QLocale
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from core import Listing, backup
from i18n import configure_language
from link48 import Window, app_setup, current
from dialogs import Editor

BASE = Path(__file__).resolve().parent
FIXTURES = BASE / "tests" / "fixtures"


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
