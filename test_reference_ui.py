# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the offline reference using real editor tabs, Qt actions and key events."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QTextCursor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget

from command_reference import entries, lookup
from core import HEADER
from editor_workspace import Editor, draft_bytes


class ReferenceEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = QWidget()
        self.w = Editor(self.parent, Path(tmp.name))
        self.w.show()
        self.w.activateWindow()
        self.app.processEvents()

    def tearDown(self):
        self.w.completer.popup().hide()
        self.parent.hide()
        self.w.hide()
        self.parent.deleteLater()
        self.app.processEvents()

    def source(self, text, position=None):
        page = self.w.editor
        page.setPlainText(text)
        page.document().setModified(False)
        cursor = page.textCursor()
        cursor.setPosition(page.document().characterCount() - 1 if position is None else position)
        page.setTextCursor(cursor)
        page.setFocus()
        self.app.processEvents()
        return page

    def complete(self):
        QTest.keyClick(self.w.editor, Qt.Key_Space, Qt.ControlModifier)
        self.app.processEvents()
        return self.w.completer.popup()

    def help_key(self):
        QTest.keyClick(self.w.editor, Qt.Key_F1)
        self.app.processEvents()

    def test_browser_action_search_filter_and_empty_state(self):
        reference = next(action.menu() for action in self.w.menu.actions() if action.text() == "&Reference")
        reference.actions()[0].trigger()
        browser = self.w.reference_window
        self.assertTrue(browser.isVisible())
        self.assertEqual(browser.names.count(), len(entries()))
        browser.query.setText("dup")
        self.assertEqual(browser.current.name, "DUP")
        browser.category.setCurrentIndex(browser.category.findData("Trigonometry"))
        browser.query.setText("sin")
        self.assertEqual(browser.current.name, "SIN")
        for i in range(browser.names.count()):
            self.assertEqual(lookup(browser.names.item(i).text()).category, "Trigonometry")
        browser.query.setText("nonexistentXYZ9000")
        self.assertEqual(browser.names.count(), 0)
        self.assertFalse(browser.insert_command.isEnabled())
        self.assertFalse(browser.insert_example.isEnabled())
        self.assertIn("No matching commands", browser.details.toPlainText())

    def test_details_show_stack_examples_verification_and_offline_source(self):
        browser = self.w.open_reference("SQ")
        cmd = browser.current
        details = browser.details.toPlainText()
        for value in (cmd.full_name, "Inputs", "Outputs", "HP 48G Series Advanced User’s Reference Manual", cmd.examples[0].source, cmd.source, cmd.compatibility):
            self.assertIn(value, details)
        self.assertIn("Documented", details)
        expected = "Firmware tested on HP48GX revision R" if cmd.examples[0].tested else "Unverified example"
        self.assertIn(expected, details)
        self.assertFalse(browser.details.openExternalLinks())
        browser.details.anchorClicked.emit(QUrl("command:DUP"))
        self.assertEqual(browser.current.name, "DUP")

    def test_f1_on_ascii_and_native_symbols(self):
        for spelling in ("√", r"\v/", r"\131"):
            with self.subTest(spelling=spelling):
                self.w.activateWindow()
                self.source(HEADER + "\n« 9 " + spelling + " »", len(HEADER) + 6)
                self.help_key()
                self.assertTrue(self.w.reference_window.isVisible())
                self.assertEqual(self.w.reference_window.current.name, "√")
                self.w.reference_window.hide()

    def test_f1_preserves_literal_comment_quoted_and_partial_identifiers(self):
        for text, at in (('"SQ"', 2), ("'SQ'", 2), ("@ SQ", 4), ("DUPPER", 3), ("→ SQ2 « SQ2 »", 4)):
            with self.subTest(text=text):
                page = self.source(text, at)
                self.help_key()
                self.assertIsNone(self.w.reference_window)
                self.assertFalse(page.document().isModified())
                self.assertEqual(page.textCursor().position(), at)
                self.assertIn("No documented command", self.w.status_bar.currentMessage())

    def test_ctrl_space_and_enter_replace_only_prefix_with_one_undo(self):
        page = self.source("« 4 DU »", 6)
        popup = self.complete()
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.currentIndex().data(), "DUP")
        QTest.keyClick(popup, Qt.Key_Return)
        self.assertEqual(page.toPlainText(), "« 4 DUP »")
        self.assertTrue(page.document().isModified())
        page.undo()
        self.assertEqual(page.toPlainText(), "« 4 DU »")
        self.assertFalse(page.document().isModified())

    def test_completion_escape_and_ordinary_names_do_not_change_source(self):
        page = self.source("DU")
        popup = self.complete()
        self.assertTrue(popup.isVisible())
        QTest.keyClick(popup, Qt.Key_Escape)
        QTest.keyClicks(page, "PPER")
        self.assertEqual(page.toPlainText(), "DUPPER")
        self.assertFalse(self.complete().isVisible())
        self.assertEqual(page.toPlainText(), "DUPPER")

    def test_completion_refines_after_typing_then_tab_accepts(self):
        page = self.source("D")
        popup = self.complete()
        self.assertTrue(popup.isVisible())
        QTest.keyClicks(popup, "U")
        self.app.processEvents()
        self.assertEqual(page.toPlainText(), "DU")
        self.assertEqual(popup.currentIndex().data(), "DUP")
        QTest.keyClick(popup, Qt.Key_Tab)
        self.assertEqual(page.toPlainText(), "DUP")

    def test_completion_prevents_stale_cross_tab_and_caret_replacements(self):
        first = self.source("DU")
        self.complete()
        first.moveCursor(QTextCursor.Start)
        self.w.accept_completion("DUP")
        self.assertEqual(first.toPlainText(), "DU")
        first.moveCursor(QTextCursor.End)
        self.complete()
        self.w.new_document()
        second = self.source("otherName")
        self.assertFalse(self.w.completer.popup().isVisible())
        self.w.accept_completion("DUP")
        self.assertEqual((first.toPlainText(), second.toPlainText()), ("DU", "otherName"))

    def test_insert_command_targets_active_tab_and_preserves_neighbors(self):
        first = self.source("first")
        browser = self.w.open_reference("DUP")
        self.w.new_document()
        second = self.source("«old»", 1)
        cursor = second.textCursor()
        cursor.setPosition(4, QTextCursor.KeepAnchor)
        second.setTextCursor(cursor)
        browser.insert_command.click()
        self.assertEqual(second.toPlainText(), "« DUP »")
        self.assertEqual(first.toPlainText(), "first")
        second.undo()
        self.assertEqual(second.toPlainText(), "«old»")
        self.assertFalse(second.document().isModified())

    def test_insert_example_matches_active_tab_transfer_notation_and_encodes(self):
        page = self.source(HEADER + "\n" + r"\<< \>>" + "\n")
        browser = self.w.open_reference("√")
        expected = browser.current.examples[0].source
        browser.insert_example.click()
        self.assertTrue(page.toPlainText().isascii())
        self.assertIn(r"\v/", page.toPlainText())
        ascii_bytes = draft_bytes(page.toPlainText())
        page.undo()
        self.w.open_reference("√")
        browser.notation.setCurrentIndex(browser.notation.findData("native"))
        browser.insert_example.click()
        self.assertIn(expected, page.toPlainText())
        self.assertEqual(draft_bytes(page.toPlainText()), ascii_bytes)

    def test_insertion_refuses_incompatible_header_or_header_selection(self):
        page = self.source("%%HP: T(1)A(D)F(.);\n1 ")
        browser = self.w.open_reference("√")
        original = page.toPlainText()
        browser.insert_command.click()
        self.assertTrue(browser.isVisible())
        self.assertIn("compatible HP ASCII", browser.count.text())
        self.assertEqual(page.toPlainText(), original)
        browser.select_command("SQ")
        page.selectAll()
        browser.insert_command.click()
        self.assertEqual(page.toPlainText(), original)
        self.assertFalse(page.document().isModified())
        self.assertIn("program body", browser.count.text())

    def test_read_only_editor_and_literal_have_no_suggestions(self):
        page = self.source('"DU"', 3)
        self.assertFalse(self.complete().isVisible())
        page = self.source("→ DU « DUP »", 4)
        self.assertFalse(self.complete().isVisible())
        page = self.source("DU")
        page.setReadOnly(True)
        self.assertFalse(self.complete().isVisible())
        self.w.open_reference("SQ").insert_command.click()
        self.assertEqual(page.toPlainText(), "DU")

    def test_completion_under_t1_and_t2_preserves_encodable_source(self):
        for mode in (1, 2):
            with self.subTest(mode=mode):
                header = HEADER.replace("T(3)", f"T({mode})")
                page = self.source(header + "\nD")
                popup = self.complete()
                self.assertTrue(popup.isVisible())
                options = self.w.completion_model.stringList()
                self.assertNotIn("D→R", options)
                self.assertEqual(r"D\->R" in options, mode == 2)
                chosen = "DUP" if mode == 1 else r"D\->R"
                popup.setCurrentIndex(popup.model().index(options.index(chosen), 0))
                QTest.keyClick(popup, Qt.Key_Return)
                self.assertEqual(draft_bytes(page.toPlainText()), (header + "\n" + chosen + "\n").encode("ascii"))

    def test_reference_shortcuts_apply_only_when_editing_program_source(self):
        page = self.source("DU")
        self.w.name.setFocus()
        self.app.processEvents()
        QTest.keyClick(self.w.name, Qt.Key_Space, Qt.ControlModifier)
        QTest.keyClick(self.w.name, Qt.Key_F1)
        self.assertFalse(self.w.completer.popup().isVisible())
        self.assertIsNone(self.w.reference_window)
        self.assertEqual(page.toPlainText(), "DU")

    def test_context_with_highlighting_disabled_and_utf16_selections(self):
        from reference_context import cursor_token

        self.w.syntax_action.setChecked(False)
        source = '« "line one\nDUP" @ annotation 😀 @ \\141NUM »'
        page = self.source(source)
        cursor = page.textCursor()
        start = source.index(r"\141NUM")
        start = len(source[:start].encode("utf-16-le")) // 2
        cursor.setPosition(start + 7)
        cursor.setPosition(start, QTextCursor.KeepAnchor)
        token = cursor_token(cursor)
        self.assertEqual((token.start, token.end, lookup(token.spelling).name), (start, start + 7, "→NUM"))
        cursor.setPosition(start + 1, QTextCursor.KeepAnchor)
        self.assertIsNone(cursor_token(cursor))
        cursor.setPosition(source.index('DUP') + 1)
        self.assertIsNone(cursor_token(cursor))
        cursor = self.source("{<<}", 2).textCursor()
        self.assertIsNone(cursor_token(cursor))
