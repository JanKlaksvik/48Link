# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Interrupted-run records require fresh profile, directory, ownership and content evidence."""
from dataclasses import replace
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from emulator import ROM_SHA256

from core import Entry, Issue, Listing, rpl
from program_runner import RunObjects, driver_source, ProgramRunner
from recovery import (RunJournal, approved_reference, cleanup_command, inspect_run_objects,
                      retire_absent_run)
from transport import EmulatorKermit

NAMES = RunObjects("LRAAAAAA", "LRBBBBBB", "LRCCCCCC", "ABCDEF0123456789ABCD")
TRICK = rpl(r"""\<< 99 'UNWANTED' STO \>>""")


class MemoryEmulator(EmulatorKermit):
    def __init__(self, profile):
        self.emulator_profile = profile
        self.snapshot = Listing((Entry(NAMES.program, 25, "Program", "4123"),), "{ HOME }")
        self.data = {NAMES.program: TRICK}
        self.reads = []

    def listing(self):
        return self.snapshot

    def get(self, name):
        self.reads.append(name)
        return self.data[name]


class RunRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.profile = self.base / "profile"
        self.profile.mkdir()
        self.link = MemoryEmulator(self.profile)
        self.entry = self.link.snapshot.items[0]
        self.journal = RunJournal(self.profile, "{ HOME }", NAMES, TRICK, rpl(r"\<< 2 \>>"), "Program")

    def approved(self):
        self.journal.acknowledge("program", self.entry, TRICK)
        item, = inspect_run_objects(self.link)
        self.assertTrue(item.cleanable)
        return item

    def test_uncertain_send_and_lookalike_cannot_be_deleted(self):
        other = Entry("LRXXXXXX", 25, "Program", "4123")
        self.link.snapshot = Listing((self.entry, other), "{ HOME }")
        items = inspect_run_objects(self.link)
        self.assertEqual([i.cleanable for i in items], [False, False])
        self.assertFalse(self.link.reads)
        self.assertEqual(self.journal.file.stat().st_mode & 0o777, 0o600)

    def test_original_reference_comes_from_private_journal(self):
        item = self.approved()
        self.assertEqual(approved_reference(self.link, item), (TRICK, "Program"))
        self.link.data[item.name] = rpl(r"\<< 100 'UNWANTED' STO \>>")
        with self.assertRaises(Issue):
            approved_reference(self.link, item)
        self.assertFalse(inspect_run_objects(self.link)[0].cleanable)

    def test_preview_does_not_authorize_changed_serialization(self):
        item = self.approved()
        self.link.data[item.name] = TRICK.replace(b"99", b"99.")
        self.assertFalse(inspect_run_objects(self.link)[0].cleanable)
        with self.assertRaises(Issue):
            approved_reference(self.link, item)

    def test_receipt_requires_captured_string_and_retains_string_type(self):
        receipt = Entry(NAMES.receipt, 28, "String", "2234")
        data = rpl('"' + NAMES.token + 'OK"')
        self.link.snapshot = Listing((receipt,), "{ HOME }")
        self.link.data[receipt.name] = data
        self.assertFalse(inspect_run_objects(self.link)[0].cleanable)
        self.journal.acknowledge("receipt", receipt, data)
        item, = inspect_run_objects(self.link)
        self.assertTrue(item.cleanable)
        self.assertEqual(approved_reference(self.link, item), (data, "String"))

    def test_profile_copy_and_directory_change_invalidate_approval(self):
        item = self.approved()
        self.link.snapshot = replace(self.link.snapshot, path="{ HOME OTHER }")
        with self.assertRaises(Issue):
            approved_reference(self.link, item)
        self.link.snapshot = replace(self.link.snapshot, path="{ HOME }")
        clone = self.base / "clone"
        shutil.copytree(self.profile, clone)
        self.link.emulator_profile = clone
        self.assertFalse(inspect_run_objects(self.link)[0].cleanable)
        with self.assertRaises(Issue):
            approved_reference(self.link, item)

    def test_ambiguous_listing_and_malformed_journal_fail_closed(self):
        self.approved()
        self.link.snapshot = replace(self.link.snapshot, unknown=("??",))
        with self.assertRaises(Issue):
            inspect_run_objects(self.link)
        self.link.snapshot = Listing((self.entry, replace(self.entry, name=self.entry.name.lower())), "{ HOME }")
        self.assertFalse(inspect_run_objects(self.link)[0].cleanable)
        self.journal.file.write_text("{}")
        with self.assertRaises(Issue):
            inspect_run_objects(self.link)

    def test_no_delete_authority_from_physical_or_demo_client(self):
        with self.assertRaises(Issue):
            inspect_run_objects(object())

    def test_firmware_guard_contains_no_recovered_code_and_preserves_stack(self):
        item = self.approved()
        source = driver_source(NAMES, (), item)
        self.assertNotIn(b"UNWANTED", source)
        self.assertNotIn(b"IFERR  " + NAMES.program.encode(), source)
        self.assertIn(b"IF PATH { HOME } SAME", source)
        self.assertIn(b"IF VARS 'LRAAAAAA' POS", source)
        self.assertIn(b"' RCL 1 \\->LIST ", source)
        self.assertIn(b'"Object changed" DOERR', source)
        with self.assertRaises(Issue):
            cleanup_command(replace(item, directory="{ HOME } CLEAR {"), "local")
        with self.assertRaises(Issue):
            cleanup_command(replace(item, name="' PURGE"), "local")

    def test_cleanup_waits_only_for_transient_io_on_the_approved_stack(self):
        flags = dict.fromkeys(("leftshift", "rightshift", "alpha", "suspended", "busy", "transmit"), False)
        rows = ("." * 130 + "#",) * 64
        status = {"running": True, "model": "48gx", "control": "socketpair", "romSha256": ROM_SHA256}
        def frame(**changes):
            return status, {"rows": list(rows), "displayOn": True, "annunciators": dict(flags, **changes)}
        worker = Mock()
        runner = SimpleNamespace(_check_cancel=lambda: None, _cancel=Event())
        worker.program_request.side_effect = [frame(transmit=True), frame()]
        self.assertEqual(ProgramRunner._check_gx(runner, worker, rows, after_cleanup_finish=True), list(rows))
        for changed, approved in ((dict(busy=True, alpha=True), rows), (dict(transmit=True), tuple(reversed(rows[:-1])))):
            worker.reset_mock()
            worker.program_request.side_effect = [frame(**changed)]
            with self.assertRaises(Issue):
                ProgramRunner._check_gx(runner, worker, approved, after_cleanup_finish=True)
            self.assertEqual(worker.program_request.call_count, 1)

    def test_recovery_requires_explicit_approval(self):
        item = self.approved()
        with self.assertRaises(Issue):
            ProgramRunner.start_cleanup(None, item, ("frame",))
        with self.assertRaises(Issue):
            ProgramRunner.start_cleanup(None, replace(item, cleanable=False), ("frame",), approved=True)

    def test_local_record_retired_only_when_all_three_names_absent(self):
        item = self.approved()
        retire_absent_run(self.profile, item, Listing((self.entry,), "{ HOME }"))
        self.assertTrue(self.journal.file.exists())
        retire_absent_run(self.profile, item, Listing((), "{ HOME }", ("bad row",)))
        self.assertTrue(self.journal.file.exists())
        retire_absent_run(self.profile, item, Listing((), "{ HOME }"))
        self.assertFalse(self.journal.file.exists())
