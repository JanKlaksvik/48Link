# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Encoding and live read-back regressions for the editor's shipped templates."""
import json
from pathlib import Path
import unittest

from core import HEADER, classify, editor_ascii
from editor_templates import symbols, templates
from editor_workspace import draft_bytes
from integrity import compare_payload
from run_source import encode_program


class EditorTemplateTests(unittest.TestCase):
    def test_templates_are_independent_single_ascii_transfer_programs(self):
        offered = templates()
        self.assertEqual(len(offered), 7)
        self.assertEqual(len({t.key for t in offered}), len(offered))
        for item in offered:
            with self.subTest(template=item.key):
                self.assertTrue(item.hint and item.title)
                self.assertTrue(item.source.startswith(HEADER + "\n"))
                payload = editor_ascii(item.source)
                self.assertEqual(payload, encode_program(item.source))
                self.assertEqual(payload, draft_bytes(item.source))
                self.assertEqual(classify(payload), "ASC")
                self.assertTrue(payload.isascii())

    def test_toolbar_symbols_encode_as_known_t3_sequences(self):
        actual = {symbol.label: editor_ascii(symbol.text).strip() for symbol in symbols()}
        self.assertEqual(actual, {
            "«": rb"\<<", "»": rb"\>>", "→": rb"\->", "√": rb"\v/",
            "≤": rb"\<=", "≥": rb"\>=", "≠": rb"\=/", "π": rb"\pi",
        })
        self.assertTrue(all(s.hint for s in symbols()))
        for spelling in actual.values():
            self.assertEqual(editor_ascii(spelling.decode("ascii")).strip(), spelling)

    def test_shipped_sources_match_live_revision_r_readbacks(self):
        data = json.loads((Path(__file__).parent / "docs/verification/48l-014/templates.json").read_text())
        for item in templates():
            with self.subTest(template=item.key):
                example = data["cases"][item.key]
                payload = encode_program(item.source)
                self.assertEqual(payload, example["uploaded_t3"].encode("ascii"))
                self.assertEqual(compare_payload(payload, example["readback_t3"].encode("ascii")).state,
                                 "verified")

        symbols_probe = data["cases"]["toolbar-symbols"]
        uploaded = symbols_probe["uploaded_t3"].encode("ascii")
        received = symbols_probe["readback_t3"].encode("ascii")
        self.assertEqual(compare_payload(uploaded, received).state, "verified")
        self.assertEqual(symbols_probe["executions"][0]["matched_stack"], [77, 4])

    def test_readback_distinguishes_similar_comparison_operators(self):
        less = encode_program("« 2 3 ≤ »")
        greater = encode_program("« 2 3 ≥ »")
        self.assertEqual(compare_payload(less, greater).state, "failed")
        self.assertEqual(compare_payload(less, encode_program(r"« 2 3 \<?> »")).state, "unavailable")
