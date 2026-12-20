# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Regression tests for Run in Emulator source and input handling."""
import os
import stat
from decimal import localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core import EXAMPLES, HEADER, LIMIT, Entry, Issue, Listing, init_folder, rpl
from run_source import encode_program, parse_inputs, temporary_program, unused_name


class RunSourceTests(unittest.TestCase):
    def test_examples_in_verified_transfer_notation(self):
        cases = (
            ("<< + 2 / >>", EXAMPLES["MIDDEL"]),
            ("« 2 * »", EXAMPLES["DOBBEL"]),
            ("« SQ SWAP SQ + √ »", r"\<< SQ SWAP SQ + \v/ \>>"),
        )
        for source, body in cases:
            with self.subTest(source=source):
                self.assertEqual(encode_program(source), rpl(body))
                self.assertEqual(encode_program(rpl(body).decode("ascii")), rpl(body))
        self.assertEqual(EXAMPLES["PYTAG"], cases[-1][1])

    def test_source_literals_comments_and_names_keep_their_meaning(self):
        body = '''<< "sqrt << >>" 'sqrt' sqrt my<<name @ << >> @
        << + >> EVAL @ >>
        >>'''
        expected = body.replace("<< ", r"\<< ", 1).replace(
            "<< + >> EVAL", r"\<< + \>> EVAL").removesuffix(">>") + r"\>>"
        self.assertEqual(encode_program(body), rpl(expected))
        numeric = r"\171 'sqrt' \187"
        self.assertEqual(encode_program(numeric), rpl(numeric))

    def test_header_and_newline_compatibility(self):
        header = "%%HP: T(3)A(R)F(,);"
        self.assertEqual(encode_program(header + "\r\n« 2,5 »\r\n"),
                         (header + "\n" + r"\<< 2,5 \>>" + "\n").encode("ascii"))

    def test_reject_incomplete_multiple_nonprogram_or_invalid_sources(self):
        for source in ("", "5", "<< 2", ">>", "1 << >>", "<< >> 1", "<< >> << >>",
                       "<< << >>", '<< "unterminated >>', "<< 2 @ >>", "<< \x00 >>",
                       "%%HP: T(0)A(D)F(.);\n<< >>", "<< ☃ >>", "<< >>\u00a0", "X" * (LIMIT + 1)):
            with self.subTest(source=source[:30]), self.assertRaises(Issue):
                encode_program(source)

    def test_numeric_inputs_keep_order_and_exact_values(self):
        self.assertEqual(parse_inputs(""), ())
        self.assertEqual(parse_inputs("2\n4\t-.5 +0005.00\n1e+499 -1.2e-499 10 -0"),
                         ("2", "4", "-0.5", "5", "1E499", "-1.2E-499", "10", "0"))
        self.assertEqual(parse_inputs("10000000000000000000000"), ("1E22",))
        with localcontext() as context:
            context.prec = 2
            self.assertEqual(parse_inputs("123.456"), ("123.456",))

    def test_numeric_inputs_reject_calculator_commands_and_rounding(self):
        for source in ("NAN", "1 0 /", "'USER'", "2,4", "2;CLEAR", "٣",
                       "1e-500", "1e500", "1.234567890123"):
            with self.subTest(source=source), self.assertRaises(Issue):
                parse_inputs(source)

    def test_temporary_transfer_validated_private_and_cleaned_on_error(self):
        with self.assertRaisesRegex(RuntimeError, "cancel"):
            with temporary_program(encode_program("« 2 * »")) as path:
                self.assertEqual(path.read_bytes(), rpl(EXAMPLES["DOBBEL"]))
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(os.stat(path.parent).st_mode), 0o700)
                raise RuntimeError("cancel")
        self.assertFalse(path.parent.exists())
        for bad in (b"unvalidated", b"\xff", b"HPHP48-R\x00\x00"):
            with self.subTest(bad=bad), self.assertRaises(Issue), temporary_program(bad):
                self.fail("invalid source reached the worker")

    def test_unused_name_retries_collision_and_respects_uncertain_directory(self):
        entry = Entry("lraaaaaa", 8, "Program")
        with patch("run_source.secrets.choice", side_effect=iter("AAAAAABBBBBB")):
            self.assertEqual(unused_name(Listing((entry,))), "LRBBBBBB")
        with self.assertRaises(Issue):
            unused_name(Listing((), unknown=("unrecognized row",)))

    def test_existing_sample_is_preserved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            program = path / "PYTAG.rpl"
            program.write_bytes(rpl(r"\<< SQ SWAP SQ + .5 ^ \>>"))
            initial = program.read_bytes()
            init_folder(path)
            self.assertEqual(program.read_bytes(), initial)
