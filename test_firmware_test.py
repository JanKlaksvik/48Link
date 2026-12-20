# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Binary GX result decoding, firmware identity, private cold cases and failure paths."""
from decimal import localcontext
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import firmware_test as fw
from core import Entry, Issue, Listing
from program_runner import RunObjects
from rpl_test_suite import Case


def word(value, width=5):
    return [value >> (4 * n) & 15 for n in range(width)]


def string(text):
    return word(fw._STRING) + word(5 + 2 * len(text)) + [
        nibble for char in text for nibble in word(ord(char), 2)
    ]


def packet(nibbles):
    padded = [*nibbles, 0] if len(nibbles) % 2 else nibbles
    return b"HPHP48-R" + bytes(low | (high << 4) for low, high in zip(padded[::2], padded[1::2]))


def success(stack):
    return packet(word(fw._LIST) + string("CAFEOK") + word(fw._LIST) + stack + word(fw._END) * 2)


class ReceiptTests(unittest.TestCase):
    def test_replay_measured_revision_r_numeric_and_error_receipts(self):
        path = Path(__file__).parent / "docs/verification/48l-017/receipts.json"
        records = json.loads(path.read_text())["receipts"]
        # The observed numeric list stores its zero as a ROM pointer. Supply
        # only a synthetic zero object at that address for this offline test.
        zero = packet(word(fw._REAL) + [0] * 16)[8:]
        fixture_rom = bytes(0x2A2B4 // 2) + zero
        for record in records.values():
            payload = bytes.fromhex(record["hex"])
            self.assertEqual(hashlib.sha256(payload).hexdigest(), record["sha256"])
            observed, error = fw.decode_receipt(payload, record["token"], fixture_rom)
            self.assertEqual(list(observed) if observed is not None else None, record["actual"])
            self.assertEqual(error, record["error"])

    def test_empty_stack_is_verified_and_different_from_missing_receipt(self):
        self.assertEqual(fw.decode_receipt(success([]), "CAFE", b""), ((), None))
        with self.assertRaises(fw.UnverifiedResult):
            fw.decode_receipt(b"", "CAFE", b"")

    def test_bcd_is_exact_even_in_a_three_digit_decimal_context(self):
        # Mantissa 987654321012, exponent -12, negative sign.
        real = word(fw._REAL) + [8, 8, 9] + list(map(int, "210123456789")) + [9]
        with localcontext() as ctx:
            ctx.prec = 3
            self.assertEqual(fw.decode_receipt(success(real), "CAFE", b""), (("-9.87654321012E-12",), None))

    def test_rejects_malformed_bcd_sign_exponent_and_zero(self):
        for body in ([0] * 15 + [4], [0, 0, 5] + [0] * 11 + [1, 0],
                     [0] * 6 + [10] + [0] * 9, [1] + [0] * 15):
            with self.subTest(body=body), self.assertRaises(fw.UnverifiedResult):
                fw.decode_receipt(success(word(fw._REAL) + body), "CAFE", b"")

    def test_composite_or_unresolved_pointer_does_not_become_a_number(self):
        for unknown in (word(fw._LIST) + word(fw._END), word(0x80000), word(0x10000), string("1")):
            with self.subTest(unknown=unknown), self.assertRaises(fw.UnverifiedResult):
                fw.decode_receipt(success(unknown), "CAFE", bytes(64))

    def test_checks_header_nonce_padding_truncation_and_trailing_bytes(self):
        data = success([])
        for bad in (b"HPHP48-S" + data[8:], data[:-1], data + b"\x00", data[:-1] + b"\xff"):
            with self.subTest(bad=bad), self.assertRaises(fw.UnverifiedResult):
                fw.decode_receipt(bad, "CAFE", b"")
        with self.assertRaises(fw.UnverifiedResult):
            fw.decode_receipt(data, "BEEF", b"")

    def test_error_has_no_invented_stack_and_preserves_case_and_spaces(self):
        message = "Too Few Arguments"
        data = packet(word(fw._LIST) + string("CAFEERR") + string(message) + word(fw._END))
        self.assertEqual(fw.decode_receipt(data, "CAFE", b""), (None, message))

    def test_result_stack_bound_is_checked_before_appending(self):
        zero = word(fw._REAL) + [0] * 16
        self.assertEqual(len(fw.decode_receipt(success(zero * 256), "CAFE", b"")[0]), 256)
        with self.assertRaises(fw.UnverifiedResult):
            fw.decode_receipt(success(zero * 257), "CAFE", b"")


class FirmwareProcessTests(unittest.TestCase):
    def test_unverified_executable_is_rejected_before_it_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "saturnus"
            executable.write_bytes(b"not the verified private binary")
            executable.chmod(0o700)
            config = fw.FirmwareConfig(executable, Path(tmp) / "rom")
            with patch.object(fw.subprocess, "run") as version, self.assertRaises(fw.FirmwareFailure):
                fw.run_case(config, "« »", Case("sample"), threading.Event())
            version.assert_not_called()

    def test_missing_or_different_rom_prevents_private_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "rom"
            exe = Path(tmp) / "exe"
            exe.write_bytes(b"test executable")
            config = fw.FirmwareConfig(exe, rom)
            digest = fw.hashlib.sha256(exe.read_bytes()).hexdigest()
            with (patch.object(fw, "ENGINE_SIZE", exe.stat().st_size),
                  patch.object(fw, "ENGINE_SHA256", digest),
                  patch.object(fw.subprocess, "run", return_value=Mock(stdout=b"saturnus 0.12.1")),
                  patch.object(fw, "_calculator") as start):
                for invalid in (None, b"wrong size", bytes(524288)):
                    if invalid is not None:
                        rom.write_bytes(invalid)
                    with self.assertRaises(fw.FirmwareFailure):
                        fw.run_case(config, "« »", Case("sample"), threading.Event())
                start.assert_not_called()

    def test_cancellation_precedes_launch_and_timeout_is_distinct_from_cancellation(self):
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(fw.subprocess, "run") as proc, self.assertRaises(fw.TestCancelled):
            fw.run_case(fw.FirmwareConfig("foo", "bar"), "« »", Case("sample"), cancelled)
        proc.assert_not_called()
        cancelled.clear()
        clock = fw._Deadline(cancelled)
        with patch.object(fw.time, "monotonic", return_value=100):
            clock.start(1)
        with patch.object(fw.time, "monotonic", return_value=101.2):
            self.assertTrue(clock.is_set())
            with self.assertRaises(fw.TestTimeout):
                clock.check()
            cancelled.set()
            with self.assertRaises(fw.TestCancelled):
                clock.check()

    def test_runner_uses_only_a_private_work_directory_and_reaps_its_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = fw.FirmwareConfig(root / "engine", root / "rom")
            child = Mock()
            child.poll.return_value = None
            client = Mock()
            client.status.return_value = {"running": True, "control": "socketpair", "model": "48gx",
                                          "serial": "stdio", "romSha256": fw.ROM_SHA256}
            wrapped = Mock()
            wrapped.__enter__ = Mock(return_value=client)
            wrapped.__exit__ = Mock(return_value=False)

            def launch(cmd, **kwargs):
                self.assertEqual(kwargs["cwd"], root)
                self.assertEqual(kwargs["stdin"], kwargs["stdout"])
                self.assertTrue(kwargs["close_fds"])
                self.assertEqual(len(kwargs["pass_fds"]), 1)
                self.assertIn("--control-fd", cmd)
                self.assertIn("--keys", cmd)
                for forbidden in ("--save", "--load", "--serve", "--control"):
                    self.assertNotIn(forbidden, cmd)
                self.assertIn("wait-idle", (root / "cold.keys").read_text())
                kwargs["stderr"].write(fw.READY)
                kwargs["stderr"].flush()
                return child

            with (patch.object(fw.subprocess, "Popen", side_effect=launch),
                  patch.object(fw, "PrivateControl", return_value=wrapped),
                  self.assertRaises(fw.TestCancelled)):
                with fw._calculator(config, root, fw._Deadline(threading.Event())):
                    raise fw.TestCancelled("User cancelled")
            child.kill.assert_called_once()
            child.wait.assert_called_once()

    def test_harness_uses_reproducible_names_binds_a_fresh_nonce_and_refuses_collisions(self):
        empty = Listing((), "{ HOME }")
        first, second = fw._objects(empty), fw._objects(empty)
        self.assertEqual((first.program, first.driver, first.receipt), ("LTESTPROG", "LTESTDO", "LTESTOUT"))
        self.assertEqual((second.program, second.driver, second.receipt), (first.program, first.driver, first.receipt))
        self.assertNotEqual(first.token, second.token)
        for reserved in (first.program, first.driver, first.receipt):
            with self.assertRaises(Issue):
                fw._objects(Listing((Entry(reserved.lower(), 5, "Real"),), "{ HOME }"))

    def test_driver_collects_the_full_stack_before_adding_private_metadata(self):
        names = RunObjects("PRGONE", "DRVONE", "RESULTONE", "CAFE")
        data = fw._driver(names, ("2", "4")).decode("ascii")
        self.assertIn("IFERR 2 4 PRGONE", data)
        self.assertLess(data.index("1 RDZ"), data.index("IFERR 2 4 PRGONE"))
        self.assertIn('THEN "CAFEERR" ERRM', data)
        self.assertIn(r'ELSE DEPTH \->LIST "CAFEOK" SWAP', data)
        self.assertIn("HOME IF 'RESULTONE' VTYPE -1 SAME", data)
        self.assertNotIn("CLEAR", data)
        self.assertLess(data.index("VTYPE"), data.index("STD -51 CF"))
        self.assertLess(data.index("STD -51 CF"), data.index("SERVER"))

    def test_clock_detects_an_unexpected_engine_exit(self):
        clock = fw._Deadline(threading.Event())
        clock.process = Mock()
        clock.process.poll.return_value = 19
        self.assertTrue(clock.is_set())
        with self.assertRaises(fw.FirmwareFailure) as caught:
            clock.check()
        self.assertIs(type(caught.exception), fw.FirmwareFailure)
