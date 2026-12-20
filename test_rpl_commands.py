# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""HP48GX command vocabulary and ASCII-transfer representations."""
import unittest
from rpl_commands import COMMANDS, NATIVE_CATEGORIES, command_category, escape_character


class CommandCatalogTests(unittest.TestCase):
    def test_exact_native_spellings_and_categories(self):
        for word, category in (("«", "program"), ("IFERR", "control"), ("DO", "loop"),
                               ("SIN", "math"), ("DUP", "stack"), ("FS?C", "flag"),
                               ("UPDIR", "directory"), ("KGET", "io"), ("≠", "operator"),
                               ("→", "local"), ("SIZE", "object"), ("DTAG", "object"), ("RAND", "math")):
            with self.subTest(word=word):
                self.assertEqual(command_category(word), category)
        self.assertEqual(len(COMMANDS), len(NATIVE_CATEGORIES))
        self.assertEqual({entry.spelling: entry.category for entry in COMMANDS}, NATIVE_CATEGORIES)
        with self.assertRaises(TypeError):
            NATIVE_CATEGORIES["EXAMPLE"] = "control"

    def test_prefixes_suffixes_and_name_case_are_preserved(self):
        for word in ("dup", "Dup", "DUPmore", "XIF", "X_SQ", "LAST.DUP", "DUP#", "NEXT?", "πUSER",
                     r"\->NUMX", r"\060\060", r"\092v/", "MYVARIABLE", ""):
            with self.subTest(word=word):
                self.assertIsNone(command_category(word))

    def test_native_mnemonic_and_numeric_spellings_are_equivalent(self):
        for native, trigraph, numeric in (
                ("«", r"\<<", r"\171"), ("√", r"\v/", r"\131"),
                ("π", r"\pi", r"\135"), ("≠", r"\=/", r"\139"),
                ("→NUM", r"\->NUM", r"\141NUM"), ("D→R", r"D\->R", r"D\141R"),
                ("B→R", r"B\->R", r"B\141R"), ("LIST→", r"LIST\->", r"LIST\141"), ("»", r"\>>", r"\187")):
            with self.subTest(word=native):
                self.assertEqual(command_category(native), command_category(trigraph))
                self.assertEqual(command_category(native), command_category(numeric))
        self.assertEqual(command_category(r"\068\085\080"), "stack")
        self.assertIsNone(command_category(r"\\->NUM"))

    def test_translation_modes_and_decimal_bounds(self):
        for n in range(256):
            esc = "\\" + f"{n:03}"
            with self.subTest(number=n):
                self.assertIsNotNone(escape_character(esc))
                self.assertEqual(escape_character(esc, 2), escape_character(esc) if n < 160 else None)
        for mode in (0, 1):
            self.assertIsNone(escape_character(r"\\", mode))
            self.assertIsNone(escape_character(r"\v/", mode))
        for bad in (r"\256", r"\999", r"\1", r"\99", r"\٢٣٦", r"\١٢٣", r"\12A", r"\pI", r"\0000"):
            self.assertIsNone(escape_character(bad))
        self.assertEqual(escape_character(r"\034"), '"')
        self.assertEqual(escape_character(r"\064"), "@")
        self.assertEqual(escape_character(r"\092"), "\\")
        self.assertEqual(escape_character(r"\\"), "\\")
        self.assertEqual(escape_character(r"\x-"), "x̄")
        self.assertEqual(escape_character(r"\:-"), "÷")
        self.assertIsNone(escape_character(r"\<<", 2))


if __name__ == "__main__":
    unittest.main()
