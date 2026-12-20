# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Syntax colors in real Qt editor tabs, including view changes and transfer snapshots."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QSettings
from PyQt5.QtGui import QPalette, QTextCursor
from PyQt5.QtWidgets import QApplication, QWidget

from core import HEADER, rpl
from editor_workspace import Editor
from rpl_highlighter import RplHighlighter
from style import apply_desktop_theme


def color_at(page, line, column):
    block = page.document().findBlockByNumber(line)
    for span in block.layout().formats():
        if span.start <= column < span.start + span.length:
            return span.format.foreground().color()
    return None


def luminance(color):
    rgb = (color.redF(), color.greenF(), color.blueF())
    return sum(weight * (channel / 12.92 if channel <= 0.04045 else ((channel + .055) / 1.055) ** 2.4)
               for weight, channel in zip((.2126, .7152, .0722), rgb))


class SyntaxWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.parent = QWidget()
        self.parent.preferences = QSettings(str(self.folder / "settings.ini"), QSettings.IniFormat)
        self.addCleanup(self.parent.deleteLater)
        self.window = Editor(self.parent, self.folder)
        self.window.show()
        self.app.processEvents()

    def test_view_toggle_defaults_on_and_persists_for_existing_and_future_tabs(self):
        w = self.window
        self.assertTrue(w.syntax_action.isChecked())
        first = w.editor
        first.setPlainText("DUP")
        second = w.new_document()
        second.setPlainText("DROP")
        self.app.processEvents()
        self.assertIsNot(first.highlighter, second.highlighter)
        self.assertIsNotNone(color_at(first, 0, 0))
        self.assertIsNotNone(color_at(second, 0, 0))
        w.syntax_action.trigger()
        third = w.new_document()
        third.setPlainText("SWAP")
        self.app.processEvents()
        for tab in (first, second, third):
            self.assertIsNone(color_at(tab, 0, 0))
        reopened = Editor(self.parent, self.folder)
        self.assertFalse(reopened.syntax_action.isChecked())
        self.assertFalse(self.parent.preferences.value("editor/syntaxHighlighting", True, type=bool))
        w.syntax_action.trigger()
        for tab in (first, second, third):
            self.assertIsNotNone(color_at(tab, 0, 0))

    def test_multiline_state_and_local_edits_stay_in_their_own_document(self):
        first = self.window.editor
        first.setPlainText('"example\nDUP"')
        second = self.window.new_document()
        second.setPlainText("DUP\nDUP")
        self.app.processEvents()
        string_color = color_at(first, 1, 0)
        command = color_at(second, 0, 0)
        self.assertIsNotNone(string_color)
        self.assertIsNotNone(command)
        self.assertNotEqual(command, string_color)
        self.assertEqual(color_at(second, 1, 0), command)
        first.setPlainText("DUP\nDUP")
        self.app.processEvents()
        self.assertEqual(color_at(first, 1, 0), command)
        self.assertEqual(color_at(second, 1, 0), command)

    def test_theme_switch_recolors_tabs_with_readable_contrast_and_keeps_caret(self):
        w = self.window
        original_sheet, original_palette = self.app.styleSheet(), self.app.palette()
        self.addCleanup(self.app.setPalette, original_palette)
        self.addCleanup(self.app.setStyleSheet, original_sheet)
        clean = w.editor
        clean.setPlainText("IF DUP 2 + THEN DROP END")
        other = w.new_document()
        other.setPlainText("DUP")
        last = None
        for dark in (False, True, False):
            with patch.dict(os.environ, GTK_THEME="Adwaita:dark" if dark else "Adwaita"):
                apply_desktop_theme(self.app)
                self.app.processEvents()
                background = clean.palette().color(QPalette.Base)
                self.assertEqual(background.lightness() < 128, dark)
                command = color_at(clean, 0, 3)
                self.assertEqual(command, color_at(other, 0, 0))
                self.assertIsNotNone(command)
                self.assertNotEqual(last, command)
                last = command
                for fmt in clean.highlighter.formats.values():
                    levels = sorted((luminance(background), luminance(fmt.foreground().color())))
                    self.assertGreaterEqual((levels[1] + .05) / (levels[0] + .05), 4.5)
                self.assertEqual(clean.textCursor().position(), 0)
                self.assertFalse(clean.document().isModified())

    def test_recolor_preserves_source_selection_dirty_state_and_undo_redo_chain(self):
        w = self.window
        file = self.folder / "LOCAL.rpl"
        original = rpl(r'\<< "DUP" @ IF @ 2 \>>')
        file.write_bytes(original)
        page = w.open_source(file)
        undo = page.document()
        self.app.processEvents()
        self.assertFalse(undo.isModified())
        w.syntax_action.trigger()
        w.syntax_action.trigger()
        self.app.processEvents()
        self.assertFalse(undo.isModified())
        self.assertEqual(w.transfer_bytes(), original)
        self.assertEqual(w.save_status.text(), "Saved")
        cursor = page.textCursor()
        cursor.movePosition(QTextCursor.End)
        with_edit = page.source_text() + "@ π and √ @"
        cursor.insertText("@ π and √ @")
        cursor.insertBlock()
        cursor.insertText("DUP")
        page.undo()
        self.assertTrue(undo.isRedoAvailable())
        cursor = page.textCursor()
        cursor.setPosition(5)
        cursor.setPosition(2, QTextCursor.KeepAnchor)
        page.setTextCursor(cursor)
        draft = page.source_text()
        transfer = w.transfer_bytes()
        self.assertTrue(draft.startswith(with_edit))
        w.syntax_action.trigger()
        w.syntax_action.trigger()
        self.app.processEvents()
        self.assertEqual(page.source_text(), draft)
        self.assertEqual(w.transfer_bytes(), transfer)
        self.assertEqual((page.textCursor().position(), page.textCursor().anchor()), (2, 5))
        self.assertTrue(undo.isModified())
        self.assertTrue(undo.isRedoAvailable())
        self.assertEqual(w.save_status.text(), "Modified")
        page.redo()
        self.assertTrue(page.source_text().endswith("DUP"))
        page.undo()
        self.assertEqual(page.source_text(), draft)
        self.assertEqual(file.read_bytes(), original)

    def test_single_line_edit_recolors_a_bounded_number_of_blocks(self):
        w = self.window
        page = w.editor
        page.setPlainText(HEADER + "\n" + "\n".join(["DUP 5 +"] * 4000))
        self.app.processEvents()
        visits = []
        original = RplHighlighter.highlightBlock

        def counted(highlighter, source):
            visits.append(highlighter.currentBlock().blockNumber())
            original(highlighter, source)

        with patch.object(RplHighlighter, "highlightBlock", counted):
            cursor = QTextCursor(page.document().findBlockByNumber(2000))
            cursor.insertText("DROP ")
            self.app.processEvents()
        self.assertIn(2000, visits)
        self.assertLessEqual(len(visits), 3)
        self.assertIsNotNone(color_at(page, 2000, 0))
