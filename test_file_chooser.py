# SPDX-License-Identifier: GPL-3.0-only
"""48Link file browsing on a synthetic directory with synthetic preferences."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QCoreApplication, QEvent, QFileInfo
from PyQt5.QtWidgets import QApplication, QFileDialog, QFileIconProvider, QLineEdit

from file_chooser import FileChooser
from link48 import Window


class FileChooserTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "settings"),
            "XDG_DATA_HOME": str(self.root / "data"), "XDG_CACHE_HOME": str(self.root / "cache"),
        }))
        self.app = QApplication.instance() or QApplication([])
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        self.folder = self.root / "files"
        self.folder.mkdir()
        self.one = self.folder / "one.rpl"
        self.two = self.folder / "two.rpl"
        self.one.touch()
        self.two.touch()

    def test_icon_lookup_uses_no_path_based_qt_icons(self):
        # Qt's Wayland implementation of the QFileInfo overload sniffs contents.
        # Exercise the real installed provider and forbid that overload even on
        # hosts where the offscreen Qt platform does not read file contents.
        dialog = FileChooser(None, "Choose", self.folder, "", QFileDialog.ExistingFile, QFileDialog.Options())
        self.addCleanup(dialog.deleteLater)
        hidden = self.folder / ".fixture-hidden"
        hidden.touch()
        with patch.object(QFileIconProvider, "icon", side_effect=AssertionError("unexpected icon probe")):
            for item in (self.folder, self.one, hidden):
                self.assertFalse(dialog.iconProvider().icon(QFileInfo(str(item))).isNull())

    def test_single_multiple_directory_and_cancel_follow_qt_selection(self):
        def select(dialog):
            self.assertTrue(dialog.testOption(QFileDialog.DontUseNativeDialog))
            self.assertEqual(Path(dialog.directory().absolutePath()), self.folder)
            if dialog.fileMode() == QFileDialog.ExistingFiles:
                dialog.findChild(QLineEdit, "fileNameEdit").setText('"one.rpl" "two.rpl"')
            elif dialog.fileMode() == QFileDialog.ExistingFile:
                dialog.selectFile(self.one.name)
            return QFileDialog.Accepted

        with patch.object(FileChooser, "exec_", select):
            self.assertEqual(FileChooser.getExistingDirectory(None, "Folder", self.folder), str(self.folder))
            chosen, _ = FileChooser.getOpenFileName(None, "Open", self.folder)
            self.assertEqual(chosen, str(self.one))
            chosen, _ = FileChooser.getOpenFileNames(None, "Open", self.folder, "RPL (*.rpl)")
            self.assertEqual(set(chosen), {str(self.one), str(self.two)})
        with patch.object(FileChooser, "exec_", return_value=QFileDialog.Rejected):
            self.assertEqual(FileChooser.getOpenFileNames(None, "Open", self.folder), ([], ""))
            self.assertEqual(FileChooser.getExistingDirectory(None, "Folder", self.folder), "")

    def test_save_initial_filename_selected_filter_and_overwrite_option(self):
        def select(dialog):
            self.assertEqual(dialog.acceptMode(), QFileDialog.AcceptSave)
            self.assertEqual(dialog.selectedFiles(), [str(self.one)])
            dialog.selectNameFilter("Text (*.txt)")
            self.assertEqual(dialog.testOption(QFileDialog.DontConfirmOverwrite), disable_confirmation)
            return QFileDialog.Accepted

        with patch.object(FileChooser, "exec_", select):
            for disable_confirmation in (False, True):
                options = QFileDialog.DontConfirmOverwrite if disable_confirmation else QFileDialog.Options()
                result = FileChooser.getSaveFileName(None, "Save", self.one,
                                                      "RPL (*.rpl);;Text (*.txt)", options)
                self.assertEqual(result, (str(self.one.with_suffix(".txt")), "Text (*.txt)"))

    def test_pc_listing_filters_hidden_entries_before_accessing_metadata(self):
        (self.folder / ".hidden.rpl").touch()
        missing = self.folder / "changed.rpl"
        missing.touch()
        (self.folder / "unrelated.png").touch()
        (self.folder / "linked.rpl").symlink_to(self.one)
        window = Window(self.folder)
        self.addCleanup(window.deleteLater)
        lstat = Path.lstat
        def checked_stat(path, *args, **kwargs):
            self.assertFalse(path.parent == self.folder and (path.name.startswith(".") or path.suffix == ".png"))
            if path == missing:
                raise FileNotFoundError(str(path))
            return lstat(path, *args, **kwargs)
        with patch.object(Path, "lstat", checked_stat):
            window.load_local()
        names = {window.pc.item(row, 0).text() for row in range(window.pc.rowCount())}
        self.assertIn("one.rpl", names)
        self.assertTrue({".hidden.rpl", "unrelated.png", "linked.rpl", "changed.rpl"}.isdisjoint(names))
