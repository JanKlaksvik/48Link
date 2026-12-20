# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Proof and uncertainty are distinct outcomes; recovery must never resend."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from core import Demo, Issue, Listing, rpl
from integrity import UploadInterrupted, compare_payload, inspect_upload, send_object
from transport import Kermit, parse_listing


BIN = b"HPHP48-R\x00\x01\xff\xfe"
NAME = "OBJECT"
HOME = "{ HOME }"
SUB = "{ HOME LAB }"


class VerificationTests(unittest.TestCase):
    def test_binary_reports_length_digest_and_exact_bytes(self):
        result = compare_payload(BIN, BIN)
        self.assertEqual(result.state, "verified")
        self.assertIn("12 bytes", result.detail)
        self.assertIn("SHA-256", result.detail)
        self.assertEqual(compare_payload(BIN, BIN[:-1]).state, "failed")
        self.assertEqual(compare_payload(BIN, b"broken header").state, "failed")
        self.assertEqual(compare_payload(BIN, BIN[:-1] + b"X").state, "failed")
        # Equality must still fail if the digests and lengths appear identical.
        with patch("integrity.sha256") as digest:
            digest.return_value.hexdigest.return_value = "same"
            self.assertEqual(compare_payload(BIN, BIN[:-1] + b"X").state, "failed")

    def test_rpl_real_tokens_comments_line_wrap_nested_and_literals(self):
        source = rpl(r'''\<< @ first @ 2.00 10E-1 "a   @  b" 'Name' \<< SQ \>> EVAL \>>''')
        received = b'%%HP: T(3)A(D)F(.);\r\n' + rb'\171 2 1. "a   @  b" ' + b"'Name'\r\n" + rb'\<< SQ \>> EVAL \187'
        self.assertEqual(compare_payload(source, received).state, "verified")
        for changed in (source.replace(b"a   @", b"a @"), source.replace(b"Name", b"NAME"),
                        source.replace(b"10E-1", b"10"), source.replace(b"SQ", b"sqrt")):
            self.assertEqual(compare_payload(source, changed).state, "failed")
        comma = rpl(rb"\<< 2,50 \>>".decode()).replace(b"F(.)", b"F(,)")
        self.assertEqual(compare_payload(comma, comma.replace(b"2,50", b"2,5")).state, "verified")

    def test_trigraph_aliases_and_ambiguous_punctuation(self):
        src = rpl(r"\<< SQ \131 \>>")
        self.assertEqual(compare_payload(src, src.replace(rb"\131", rb"\v/")).state, "verified")
        driver = rpl(r"\<< 1 \->LIST \>>")
        self.assertEqual(compare_payload(driver, driver.replace(rb"\->LIST", rb"\141LIST")).state, "verified")
        for body in (r'\<< WORD@comment@ 2 \>>', r'\<< X"a" \>>', r'\<< :tag:3 \>>'):
            self.assertEqual(compare_payload(rpl(body), rpl(body)).state, "unavailable")

    def test_nonprogram_invalid_and_ambiguous_input_remain_unavailable(self):
        for body in (b"", b"'foo'", rb'\<< "unterminated \>>', rb"\<< 'X + 2' \>>",
                     rb"\<< SQ", rb"\<< SQ \>> \<< DROP \>>"):
            payload = rpl(body.decode())
            self.assertEqual(compare_payload(payload, payload).state, "unavailable", body)
        prog = rpl(r"\<< SQ \>>")
        self.assertEqual(compare_payload(prog, prog.replace(b"A(D)", b"A(R)")).state, "unavailable")
        self.assertEqual(compare_payload(BIN, prog).state, "unavailable")
        self.assertEqual(compare_payload(prog, prog.replace(b"T(3)", b"T(0)")).state, "unavailable")


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.link = Demo()
        self.path = self.link.listing().path

    def test_optional_reads_and_four_translated_outcomes(self):
        with patch.object(self.link, "get", wraps=self.link.get) as get:
            completed = send_object(self.link, NAME, BIN, self.path)
            get.assert_not_called()
            verified = inspect_upload(self.link, NAME, BIN, self.path)
            failed = inspect_upload(self.link, NAME, BIN + b"X", self.path)
            get.side_effect = Issue("Disconnected")
            unavailable = inspect_upload(self.link, NAME, BIN, self.path)
        for result, state in ((completed, "completed"), (verified, "verified"),
                              (failed, "failed"), (unavailable, "unavailable")):
            self.assertEqual(result.state, state)
            self.assertIn(state, result.message)
        self.assertEqual(self.link.get(NAME), BIN)
        wrong_type = inspect_upload(self.link, NAME, rpl(r"\<< SQ \>>"), self.path)
        self.assertEqual(wrong_type.state, "failed")

    def test_damaged_binary_header_is_evidence_but_cannot_be_saved_as_a_received_object(self):
        real = Kermit("/dev/ttyUSB0")
        directory = b"{ HOME } 123\nOBJECT 12 String 99\n"
        with patch.object(real, "_execute", side_effect=[directory, b"broken header", directory]):
            result = inspect_upload(real, NAME, BIN, HOME)
        self.assertEqual(result.state, "failed")
        self.assertIn("SHA-256", result.detail)
        with patch.object(real, "_execute", return_value=b"broken header"), self.assertRaises(Issue):
            real.get(NAME)

    def test_directory_and_exact_name_stable_across_get(self):
        self.link.send(NAME, BIN)
        before = self.link.listing()
        changed_item = replace(before.items[-1], checksum="321")
        changed = replace(before, items=before.items[:-1] + (changed_item,))
        for after in (changed, replace(before, path=SUB), replace(before, unknown=("?",))):
            with patch.object(self.link, "listing", side_effect=[before, after]):
                self.assertEqual(inspect_upload(self.link, NAME, BIN, self.path).state, "unavailable")
        with patch.object(self.link, "get") as get:
            for directory in (SUB, "unknown"):
                result = inspect_upload(self.link, NAME, BIN, directory)
                self.assertEqual(result.state, "unavailable")
            result = inspect_upload(self.link, NAME.lower(), BIN, self.path)
            self.assertEqual(result.state, "failed")
            get.assert_not_called()

    def test_duplicate_or_misplaced_directory_headers_block_send_and_recovery(self):
        raw = b"{ HOME } 1200\nA 14 Real 42\n"
        for second in (b"{ HOME } 1199\n", b"{ HOME SUB }\n"):
            merged = parse_listing(raw + second + b"B 14 Real 49\n")
            self.assertTrue(merged.unknown)
            with patch.object(self.link, "listing", return_value=merged), patch.object(self.link, "send") as send:
                with self.assertRaises(Issue):
                    send_object(self.link, "NEW", BIN, HOME)
                self.assertEqual(inspect_upload(self.link, "A", BIN, HOME).state, "unavailable")
                send.assert_not_called()
        self.assertTrue(parse_listing(b"A 14 Real 42\n{ HOME }\n").unknown)

    def test_collision_and_directory_checks_before_any_send(self):
        self.link.send(NAME.lower(), BIN)
        with patch.object(self.link, "send") as send:
            with self.assertRaises(Issue):
                send_object(self.link, NAME, BIN, self.path, True)
            with self.assertRaises(Issue):
                send_object(self.link, "NEW", BIN, SUB, True)
            send.assert_not_called()
        real = Kermit("/dev/ttyUSB0")
        self.enterContext(patch.object(real, "listing", side_effect=[Listing((), HOME), Listing((), SUB)]))
        execute = self.enterContext(patch.object(real, "_execute"))
        with self.assertRaisesRegex(Issue, "directory changed"):
            send_object(real, NAME, BIN, HOME, True)
        execute.assert_not_called()

    def test_ambiguous_ack_is_never_retried_inspection_can_recover_accepted_object(self):
        old = self.link.data["REKT"]
        def lost_ack(name, data):
            self.link.data[name] = data
            raise Issue("lost acknowledgment")
        with patch.object(self.link, "send", side_effect=lost_ack) as send:
            with self.assertRaisesRegex(UploadInterrupted, "outcome unknown"):
                send_object(self.link, NAME, BIN, self.path, True)
            result = inspect_upload(self.link, NAME, BIN, self.path)
            send.assert_called_once()
        self.assertEqual(result.state, "verified")
        self.assertEqual(self.link.get("REKT"), old)
        with self.assertRaises(Issue):
            send_object(self.link, NAME, BIN, self.path)

    def test_unacknowledged_prefix_corruption_is_untouched(self):
        def partial(name, data):
            self.link.data[name] = data[:-1]
            raise Issue("canceled")
        with patch.object(self.link, "send", side_effect=partial) as send:
            with self.assertRaises(UploadInterrupted):
                send_object(self.link, NAME, BIN, self.path, True)
            self.assertEqual(inspect_upload(self.link, NAME, BIN, self.path).state, "failed")
            self.assertEqual(self.link.data[NAME], BIN[:-1])
            send.assert_called_once()

    def test_unacknowledged_absence_is_untouched(self):
        with patch.object(self.link, "send",side_effect=Issue("timeout")) as send:
            with self.assertRaises(UploadInterrupted):
                send_object(self.link, NAME, BIN, self.path)
            self.assertEqual(inspect_upload(self.link, NAME, BIN, self.path).state, "failed")
            send.assert_called_once()
        self.assertNotIn(NAME, self.link.data)


if __name__ == "__main__":
    unittest.main()
