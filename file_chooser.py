# SPDX-License-Identifier: GPL-3.0-only
"""Qt widget file choosers that use file metadata to display directory entries."""
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt5.QtCore import QFileInfo
from PyQt5.QtWidgets import QFileDialog, QFileIconProvider


class _MetadataIcons(QFileIconProvider):
    def __init__(self):
        super().__init__()
        self.file_icon = super().icon(QFileIconProvider.File)
        self.folder_icon = super().icon(QFileIconProvider.Folder)

    def icon(self, entry):
        if isinstance(entry, QFileInfo):
            return self.folder_icon if entry.isDir() else self.file_icon
        return super().icon(entry)


class FileChooser(QFileDialog):
    def __init__(self, parent, caption, initial, filters, mode, options):
        # QFileDialog starts a background scan in its constructor. Install our
        # provider before letting that scan see the user's directory.
        with TemporaryDirectory(prefix="48link-picker-") as empty:
            super().__init__(parent, caption, empty, filters)
            self.setOptions(options | QFileDialog.DontUseNativeDialog)
            self._metadata_icons = _MetadataIcons()
            self.setIconProvider(self._metadata_icons)
            self.setFileMode(mode)
            if mode == QFileDialog.AnyFile:
                self.setAcceptMode(QFileDialog.AcceptSave)
            target = Path(initial).absolute() if initial else Path.home()
            if target.is_dir():
                self.setDirectory(str(target))
            else:
                self.setDirectory(str(target.parent))
                if mode != QFileDialog.Directory:
                    self.selectFile(target.name)

    @classmethod
    def _choose(cls, parent, caption, initial, filters, mode, options):
        chooser = cls(parent, caption, initial, filters, mode, options)
        try:
            if chooser.exec_() == QFileDialog.Accepted:
                return chooser.selectedFiles(), chooser.selectedNameFilter()
            return [], ""
        finally:
            chooser.deleteLater()

    @classmethod
    def getExistingDirectory(cls, parent, caption, initial, options=QFileDialog.ShowDirsOnly):
        files, _ = cls._choose(parent, caption, initial, "", QFileDialog.Directory, options)
        return files[0] if files else ""

    @classmethod
    def getOpenFileNames(cls, parent, caption, initial, filters="", options=QFileDialog.Options()):
        return cls._choose(parent, caption, initial, filters, QFileDialog.ExistingFiles, options)

    @classmethod
    def getOpenFileName(cls, parent, caption, initial, filters="", options=QFileDialog.Options()):
        files, selected = cls._choose(parent, caption, initial, filters, QFileDialog.ExistingFile, options)
        return (files[0] if files else ""), selected

    @classmethod
    def getSaveFileName(cls, parent, caption, initial, filters="", options=QFileDialog.Options()):
        files, selected = cls._choose(parent, caption, initial, filters, QFileDialog.AnyFile, options)
        return (files[0] if files else ""), selected
