# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Render ranges on real Qt text blocks and verify lexical boundaries and propagation."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest

from PyQt5.QtGui import QPalette, QTextCursor
from PyQt5.QtWidgets import QApplication, QPlainTextEdit

from rpl_commands import NATIVE_CATEGORIES
from rpl_highlighter import CATEGORY_PROPERTY, ESCAPE_PROPERTY, RplHighlighter


class HighlighterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = QPlainTextEdit()
        self.doc = self.editor.document()
        self.syntax = RplHighlighter(self.doc, self.editor.palette())

    def render(self, source):
        self.editor.setPlainText(source)
        self.syntax.rehighlight()

    def ranges(self, line=0):
        block = self.doc.findBlockByNumber(line)
        raw = block.text().encode("utf-16-le")
        return [(raw[r.start * 2:(r.start + r.length) * 2].decode("utf-16-le"),
                 r.format.property(CATEGORY_PROPERTY), bool(r.format.property(ESCAPE_PROPERTY)))
                for r in block.layout().formats()]

    def words(self, line=0):
        return [(text, group) for text, group, _ in self.ranges(line)]

    def test_all_registry_categories_have_display_formats(self):
        for spelling, category in NATIVE_CATEGORIES.items():
            self.assertIn(category, self.syntax.formats, spelling)
        self.render("SIZE TYPE GET PUT")
        self.assertEqual(self.words(), [(s, "object") for s in ("SIZE", "TYPE", "GET", "PUT")])

    def test_dense_line_bounds_format_ranges_but_propagates_its_trailing_quote(self):
        self.render("DUP " * 12000 + '"text\nSWAP END')
        self.assertLessEqual(len(self.ranges()), 1024)
        self.assertEqual(self.words(1), [("SWAP END", "string")])
        self.render("long" * 10000 + " DUP")
        self.assertEqual(self.words(), [("DUP", "stack")])

    def test_exact_case_punctuation_and_command_families(self):
        self.render("IF WHILE SIN DUP FS? CRDIR XMIT + FS?C DuP DUPPER DUP2X SIN_1 dup dUp XMIT? name")
        self.assertEqual(self.words(), [("IF","control"), ("WHILE","loop"), ("SIN","math"),
                          ("DUP","stack"), ("FS?","flag"), ("CRDIR","directory"),
                          ("XMIT","io"), ("+","operator"), ("FS?C","flag")])

    def test_nested_programs_do_not_leak_declaration_or_mask_inner_groups(self):
        self.render("« IF 2 THEN « 1 4 FOR index DUP NEXT » ELSE « » END »")
        self.assertEqual(self.words(), [("«","program"), ("IF","control"), ("2","number"),
            ("THEN","control"), ("«","program"), ("1","number"), ("4","number"), ("FOR","loop"),
            ("index","local"), ("DUP","stack"), ("NEXT","loop"), ("»","program"),
            ("ELSE","control"), ("«","program"), ("»","program"), ("END","control"), ("»","program")])

    def test_quotes_multiline_and_line_or_paired_comments(self):
        self.render('« "DUP @ IF\nELSE" \'DUP\' @ DUP @ DUP @ SIN\nEND \'SWAP\nIF\' »')
        self.assertEqual(self.words(0), [("«","program"), ('"DUP @ IF',"string")])
        self.assertEqual(self.words(1), [('ELSE"',"string"), ("'DUP'","quoted"),
            ("@ DUP @","comment"), ("DUP","stack"), ("@ SIN","comment")])
        self.assertEqual(self.words(2), [("END","control"), ("'SWAP","quoted")])
        self.assertEqual(self.words(3), [("IF'","quoted"), ("»","program")])

    def test_local_declarations_carry_across_comments_and_stop_at_body(self):
        self.render(r"\141 x @ a declaration" + "\n  y « x y * »\nFOR\n counter counter NEXT")
        self.assertEqual(self.ranges(), [(r"\141","local",True), ("x","local",False),
                                         ("@ a declaration","comment",False)])
        self.assertEqual(self.words(1), [("y","local"), ("«","program"), ("*","operator"), ("»","program")])
        self.assertEqual(self.words(3), [("counter","local"), ("NEXT","loop")])

    def test_escaped_commands_numbers_and_unknown_embedded_escapes(self):
        self.render(r"\171 \->NUM \131 D\->R \<= \083IN abc\piName \187 X\999 3.2E-4")
        self.assertEqual(self.ranges(), [(r"\171","program",True), (r"\->","math",True),
            ("NUM","math",False), (r"\131","math",True), ("D","math",False), (r"\->","math",True),
            ("R","math",False), (r"\<=","operator",True), (r"\083","math",True), ("IN","math",False),
            (r"\pi","escape",True), (r"\187","program",True), ("3.2E-4","number",False)])

    def test_translation_modes_and_literal_backslash_decode_at_most_once(self):
        for mode in (0, 1, 2, 3):
            with self.subTest(mode=mode):
                self.render(f"%%HP: T({mode})A(D)F(.);\n" + r"\<< \141 \\<<")
                self.assertEqual(self.words(0), [(f"%%HP: T({mode})A(D)F(.);","header")])
                expected = [] if mode < 2 else [(r"\141","local"), (r"\\","escape")]
                if mode == 3:
                    expected.insert(0,(r"\<<","program"))
                self.assertEqual(self.words(1), expected)

    def test_encoded_comment_quote_newline_and_firmware_escape_byte(self):
        self.render(r'\064 IF\010DUP \034A\027\034 DUP "A\\" SIZE')
        self.assertEqual(self.ranges(), [(r"\064 IF","comment",False), (r"\010","escape",True),
            ("DUP","stack",False), (r"\034","string",True), ("A","string",False),
            (r"\027\034","string",True), ("DUP","stack",False), ('"A',"string",False),
            (r"\\","string",True), ('"',"string",False), ("SIZE","object",False)])

    def test_numbers_obey_fraction_mark_and_atom_boundaries(self):
        self.render("-.5E+3 5. # 182d #FFh # 101b # 8o (3,-4.5) 1E2X NaN 12x")
        self.assertEqual(self.words(), [(s,"number") for s in ("-.5E+3","5.","# 182d","#FFh","# 101b","(3,-4.5)","1E2","12")])
        self.render("%%HP: T(3)A(D)F(,);\n-2,5 (,5;10) 1.5")
        self.assertEqual(self.words(1), [("-2,5","number"), ("(,5;10)","number")])

    def test_compact_real_and_identifier_tokens_follow_gx_readback(self):
        self.render("1DUP 1E2X 12x 1e2 DUP2x 1DUPPER 3_kg")
        self.assertEqual(self.words(), [("1", "number"), ("DUP", "stack"), ("1E2", "number"),
                                        ("12", "number"), ("1", "number"), ("1", "number")])

    def test_tag_text_is_data_and_the_following_object_retains_its_category(self):
        self.render(':DUP:123 :label:"SIN" :0:DUP :DUP plainDUP')
        self.assertEqual(self.words(), [(":DUP:", "tag"), ("123", "number"), (":label:", "tag"),
                                        ('"SIN"', "string")])

    def test_native_escape_spellings_and_utf16_alignment(self):
        self.render('"😀" « √ ≤ ≥ ≠ π »')
        self.assertEqual(self.words(), [('"😀"',"string"), ("«","program"), ("√","math"),
                                        ("≤","operator"), ("≥","operator"), ("≠","operator"),
                                        ("π","math"), ("»","program")])
        self.render(r'\x- DUP')
        self.assertEqual(self.words(), [(r'\x-',"escape"), ("DUP","stack")])
        self.render('<< X >> <<{ y }>>')
        self.assertEqual(self.words(), [("<<","program"), (">>","program")])
        self.render(r"\060\060 DUP \062\062")
        self.assertEqual(self.words(), [(r"\060\060","escape"), ("DUP","stack"),
                                        (r"\062\062","escape")])
        self.render("%%HP: T(1)A(D)F(.);\n<< >>")
        self.assertEqual(self.words(1), [])

    def test_changed_opening_quote_rehighlights_dependent_blocks(self):
        self.render('"one\nDUP\nSIN')
        self.assertEqual(self.words(2), [("SIN","string")])
        cur = QTextCursor(self.doc)
        cur.deleteChar()
        self.app.processEvents()
        self.assertEqual(self.words(1), [("DUP","stack")])
        self.assertEqual(self.words(2), [("SIN","math")])
        self.doc.undo()
        self.app.processEvents()
        self.assertEqual(self.words(2), [("SIN","string")])

    def test_an_ordinary_edit_rehighlights_only_its_block_in_a_large_document(self):
        class Counted(RplHighlighter):
            def highlightBlock(self, text):
                self.calls += 1
                super().highlightBlock(text)

        self.syntax.setDocument(None)
        syntax = Counted(self.doc, self.editor.palette())
        syntax.calls = 0
        self.editor.setPlainText(("DUP SWAP SIN\n" * 15000).rstrip())
        syntax.rehighlight()
        syntax.calls = 0
        cur = QTextCursor(self.doc.findBlockByNumber(7500))
        cur.insertText("1 ")
        self.app.processEvents()
        self.assertLessEqual(syntax.calls, 2)
        self.assertGreaterEqual(syntax.calls, 1)


if __name__ == "__main__":
    unittest.main()
