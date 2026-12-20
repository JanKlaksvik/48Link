# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Structure, indentation and rendering regressions for the User RPL text component."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontInfo, QPalette, QTextCursor
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from rpl_editor import RplEdit, StructureIndex
from style import apply_desktop_theme


class StructureTests(unittest.TestCase):
    def test_keyword_groups_nest_with_independent_terminators(self):
        source = "« IF 1 THEN WHILE 1 REPEAT DO 2 UNTIL 3 END END ELSE 1 3 FOR I I NEXT END »"
        index = StructureIndex(source)
        for keyword, expected in [
            ("IF", ["IF", "THEN", "ELSE", "END"]),
            ("WHILE", ["WHILE", "REPEAT", "END"]),
            ("DO", ["DO", "UNTIL", "END"]), ("FOR", ["FOR", "NEXT"]),
            ("NEXT", ["FOR", "NEXT"]), ("»", ["«", "»"]),
        ]:
            with self.subTest(keyword=keyword):
                self.assertEqual([m.name for m in index.group_at(source.index(keyword))], expected)

    def test_headers_literals_identifiers_and_comments_do_not_create_structure(self):
        source = ('%%HP: T(3)A(D)F(.);\n'
                  '« "double\\" quote » IF\nEND" \'IF*END\' @ » IF @ XIF if ENDING FOR1\n'
                  '@ FOR\n2 »')
        index = StructureIndex(source)
        self.assertEqual([m.name for m in index.markers], ["«", "»"])
        self.assertEqual([m.name for m in index.group_at(len(source))], ["«", "»"])
        self.assertTrue(index.in_literal(source.index("END")))
        self.assertFalse(index.in_literal(source.index("XIF")))

    def test_hp_escape_spellings_and_ordinary_selection_boundary(self):
        source = r"\171 { [ 1 ] } \<< 2 \>> \187"
        index = StructureIndex(source)
        self.assertEqual([source[m.start:m.end] for m in index.group_at(4)], [r"\171", r"\187"])
        self.assertEqual([m.name for m in index.group_at(source.index("]"))], ["[", "]"])
        self.assertEqual([m.name for m in index.group_at(source.index("}"))], ["{", "}"])
        self.assertEqual([m.name for m in StructureIndex("<< 5 >>").group_at(0)], ["«", "»"])
        self.assertEqual(StructureIndex(r"\\<< NAME>>").markers, [])

    def test_malformed_nesting_does_not_highlight_a_false_match(self):
        for source in ("« IF 2 END »", "« [ 4 } »", "IF 1 THEN 3 ELSE 4 ELSE 5 END", "DO 1"):
            with self.subTest(source=source):
                self.assertEqual(StructureIndex(source).group_at(0), ())

    def test_unmatched_algebraic_or_string_owns_end_of_draft(self):
        self.assertTrue(StructureIndex('"IF').in_literal(3))
        self.assertTrue(StructureIndex("'IF").in_literal(3))
        self.assertFalse(StructureIndex('"IF"').in_literal(4))
        self.assertTrue(StructureIndex('"IF\\"').in_literal(5))


class RplEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.edit = RplEdit()
        self.edit.resize(440, 220)
        self.edit.show()
        self.addCleanup(self.edit.close)
        self.app.processEvents()

    def enter_at_end(self, source):
        self.edit.setPlainText(source)
        self.edit.moveCursor(QTextCursor.End)
        QTest.keyClick(self.edit, Qt.Key_Return)
        return self.edit.toPlainText()

    def test_structural_indentation_and_undo_include_realigning_a_branch(self):
        self.assertEqual(self.enter_at_end("« IF 2 THEN"), "« IF 2 THEN\n    ")
        source = "«\n  IF\n    42\n    THEN"
        self.assertEqual(self.enter_at_end(source), "«\n  IF\n    42\n  THEN\n    ")
        self.edit.undo()
        self.assertEqual(self.edit.toPlainText(), source)
        self.assertEqual(self.enter_at_end("«\n  FOR I\n    I\n    NEXT"), "«\n  FOR I\n    I\n  NEXT\n  ")

    def test_splitting_before_a_closer_leaves_room_for_the_body_and_aligns_the_closer(self):
        for original, expected in [
            ("«|»", "«\n  |\n»"),
            ("« «|» »", "« «\n    |\n  » »"),
            ("« « »| »", "« « »\n  |\n»"),
            (r"\<<|\>>", "\\<<\n  |\n\\>>"),
            ("  IF 1 THEN |  END", "  IF 1 THEN \n    |\n  END"),
            ("«\n  1 +|  »", "«\n  1 +\n  |\n»"),
            ("«\n|  »", "«\n\n|»"),
        ]:
            with self.subTest(original=original):
                self.edit.setPlainText(original.replace("|", ""))
                cursor = self.edit.textCursor()
                cursor.setPosition(original.index("|"))
                self.edit.setTextCursor(cursor)
                QTest.keyClick(self.edit, Qt.Key_Return)
                self.assertEqual(self.edit.toPlainText(), expected.replace("|", ""))
                self.assertEqual(self.edit.textCursor().position(), expected.index("|"))
                self.edit.undo()
                self.assertEqual(self.edit.toPlainText(), original.replace("|", ""))

    def test_preserves_manual_indentation_and_multiline_string_content(self):
        self.assertEqual(self.enter_at_end("\t2 *"), "\t2 *\n\t")
        self.assertEqual(self.enter_at_end('  "one'), '  "one\n')
        self.assertEqual(self.enter_at_end("  @ IF « "), "  @ IF « \n  ")
        self.assertEqual(self.enter_at_end("  « 2 »"), "  « 2 »\n  ")

    def test_qt_matching_uses_native_utf16_positions_and_keeps_source_clean(self):
        self.edit.setPlainText('"🧮" « IF 1 THEN 3 ELSE 4 END »')
        cursor = self.edit.textCursor()
        cursor.setPosition(8)  # inside IF, after a non-BMP character
        self.edit.setTextCursor(cursor)
        QTest.qWait(120)
        self.assertEqual([s.cursor.selectedText() for s in self.edit.extraSelections()],
                         ["IF", "THEN", "ELSE", "END"])
        self.assertFalse(self.edit.document().isModified())
        cursor.select(QTextCursor.Document)
        self.edit.setTextCursor(cursor)
        self.assertEqual(self.edit.extraSelections(), [])

    def test_source_export_keeps_nonbreaking_spaces_and_soft_breaks_inside_literals(self):
        from core import Issue
        from run_source import encode_program
        for text in ('«\n  "A\u00a0B"\n»', '«\n  "A\u2028B"\n»'):
            with self.subTest(text=text):
                self.edit.setPlainText(text)
                self.assertEqual(self.edit.source_text(), text)
                with self.assertRaises(Issue):
                    encode_program(self.edit.source_text())
        self.edit.setPlainText('«\n  "A B"\n»')
        self.assertIn(b'"A B"\n', encode_program(self.edit.source_text()))

    def test_gutter_grows_with_digits_and_keeps_current_scroll_position(self):
        initial = self.edit.gutter_width()
        self.edit.setPlainText("\n".join(str(i) for i in range(120)))
        self.edit.moveCursor(QTextCursor.End)
        self.app.processEvents()
        self.assertGreater(self.edit.gutter_width(), initial)
        self.assertEqual(self.edit.numbers.width(), self.edit.gutter_width())
        self.assertEqual(self.edit.viewportMargins().left(), self.edit.gutter_width())
        self.assertGreater(self.edit.firstVisibleBlock().blockNumber(), 0)
        self.assertFalse(self.edit.numbers.grab().isNull())

    def test_font_and_highlights_remain_legible_in_both_application_themes(self):
        original_sheet, original_palette = self.app.styleSheet(), self.app.palette()
        self.addCleanup(self.app.setPalette, original_palette)
        self.addCleanup(self.app.setStyleSheet, original_sheet)
        self.edit.setPlainText("« »")
        for theme in ("Adwaita", "Adwaita-dark"):
            with self.subTest(theme=theme), patch.dict(os.environ, GTK_THEME=theme):
                apply_desktop_theme(self.app)
                self.edit.set_font_size(18)
                self.app.processEvents()
                QTest.qWait(120)
                self.assertTrue(QFontInfo(self.edit.font()).fixedPitch())
                self.assertEqual(self.edit.font().pointSize(), 18)
                selection = self.edit.extraSelections()[0].format
                self.assertEqual(selection.background().color(), self.edit.palette().color(QPalette.Highlight))
                self.assertNotEqual(selection.background().color(), selection.foreground().color())
                self.assertEqual(self.edit.palette().color(QPalette.Base).lightness() < 128, theme.endswith("dark"))


if __name__ == "__main__":
    unittest.main()
