# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Offline help coverage, transfer encodings, firmware evidence and read-back replay."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from command_reference import CATEGORIES, DATA, completions, encode_spelling, entries, lookup, search
from integrity import compare_payload
from rpl_commands import NATIVE_CATEGORIES, _GROUPS
from run_source import encode_program


class CommandReferenceTests(unittest.TestCase):
    def test_entries_cover_legacy_and_every_category_without_duplicates(self):
        names = [e.name for e in entries()]
        self.assertEqual(len(names), len(set(names)))
        legacy = {name for group in _GROUPS.values() for name in group.split()}
        self.assertEqual(len(legacy), 147)
        self.assertTrue(legacy < set(names))
        self.assertEqual(set(names), set(NATIVE_CATEGORIES))
        self.assertEqual({e.category for e in entries()}, set(CATEGORIES))

    def test_entries_have_sources_signatures_types_examples_and_resolving_links(self):
        for entry in entries():
            with self.subTest(entry=entry.name):
                self.assertTrue(entry.description and entry.full_name and entry.signatures and entry.examples)
                self.assertIn("AUR", entry.source)
                self.assertRegex(entry.source_url, r"#page=\d+$")
                for signature in entry.signatures:
                    self.assertTrue(all(isinstance(slot, str) and slot for slot in (*signature.inputs, *signature.outputs)))
                self.assertTrue(all(lookup(name) is not None for name in entry.related))
                for example in entry.examples:
                    self.assertTrue(example.source and example.note)
                    self.assertTrue(encode_spelling(example.source).isascii(), example.source)
        self.assertGreater(len(lookup("+").signatures), 1)

    def test_search_filters_terms_categories_symbols_and_encodings(self):
        self.assertEqual(search("dup")[0].name, "DUP")
        self.assertIn(lookup("DET"), search("determinant", "Arrays and matrices"))
        self.assertEqual(search("DET", "Flags"), ())
        self.assertIs(search(r"\141NUM")[0], lookup("→NUM"))
        self.assertEqual(search("nothere488"), ())
        self.assertEqual(search(), entries())

    def test_help_completion_and_transfer_encoding_agree(self):
        for entry in entries():
            for form in entry.spellings:
                with self.subTest(form=form):
                    self.assertIs(lookup(form), entry)
            self.assertIs(lookup(encode_spelling(entry.name)), entry)
        self.assertIn(r"\->NUM", completions(r"\->N"))
        self.assertIn(r"\141NUM", completions(r"\141N"))
        self.assertNotIn(r"\<<", completions("\\", 2))
        self.assertIsNone(lookup("<<", 1))
        self.assertIsNone(lookup("Dup"))
        self.assertFalse(completions("MYCUSTOM"))
        self.assertIs(lookup(r"\068\085\080"), lookup("DUP"))
        self.assertEqual(encode_program("« 49 √ »"), encode_program(r"\<< 49 \v/ \>>"))

    def test_badges_bind_to_exact_example_source_and_firmware_revision(self):
        report = json.loads((DATA / "firmware.json").read_text())
        self.assertEqual((report["model"], report["revision"], report["result"]), ("HP48GX", "R", "passed"))
        observed = {(row["command"], row["source"]) for row in report["examples"]}
        badged = {(entry.name, ex.source) for entry in entries() for ex in entry.examples if ex.tested}
        self.assertGreater(len(observed), 1)
        self.assertSetEqual(badged, observed)
        self.assertTrue(any(not ex.tested for entry in entries() for ex in entry.examples))
        for row in report["examples"]:
            self.assertEqual(sha256(row["source"].encode()).hexdigest(), row["source_sha256"])
            self.assertEqual(sha256(encode_program(row["source"])).hexdigest(), row["transfer_sha256"])
            verdict = compare_payload(encode_program(row["source"]), row["readback"].encode("ascii"))
            self.assertEqual(row["readback_verification"], verdict.state)
            self.assertRegex(row["lcd_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(row["stack"][0], 77)


class ReadbackInvestigationTests(unittest.TestCase):
    def test_replay_all_eight_recorded_uploads_and_downloads(self):
        path = Path(__file__).parent / "docs/verification/48l-015/firmware.json"
        records = json.loads(path.read_text())["programs"]
        unavailable = {"SFLAG", "SQUOTE", "SNUM", "SBOUND"}
        self.assertEqual(len(records), 8)
        for name, row in records.items():
            with self.subTest(name=name):
                upload = encode_program(row["source"])
                self.assertEqual(sha256(upload).hexdigest(), row["transfer_sha256"])
                result = compare_payload(upload, row["readback_t3"].encode("ascii"))
                self.assertEqual(result.state, "unavailable" if name in unavailable else "verified")

    def test_minimal_boundaries_keep_uncertain_returns_unverified(self):
        for token in ("FS?", "FC?", r'"A\\"', "# Ah", r"B\->R", "(3,4)", "1e2", ":DUP:123"):
            with self.subTest(token=token):
                upload = encode_program("« " + token + " »")
                self.assertEqual(compare_payload(upload, upload).state, "unavailable")
        for a, b, verdict in (("-1E1", "-10", "verified"), ('"DUP@IF"', '"DUP@IF"', "verified"),
                              ("DUP", "dup", "failed")):
            self.assertEqual(compare_payload(encode_program("« " + a + " »"),
                                             encode_program("« " + b + " »")).state, verdict)
