# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Backup-format compatibility, archive checks, and guarded selective restoration."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZipInfo

from core import Demo, Issue, Listing, backup, rpl
from restoration import RestoreInterrupted, preview_restore, read_backup, restore_selected

BIN = b"HPHP48-R" + bytes(range(64))


def write_legacy_fixture(path):
    """Build the public test vector directly from the documented GXLink 1 layout."""
    programs = {"OFFSET9": "9 +", "FACTOR6": "6 *", "REDUCE3": "3 -"}
    manifest = {
        "format": "GXLink 1", "demo": True, "path": "{ HOME DEMO }",
        "scope": "Current HP directory objects only", "time": "2000-01-01T00:00:00",
        "objects": [],
    }
    members = {}
    for name, body in programs.items():
        member = f"objects/{name}.rpl"
        payload = ("%%HP: T(3)A(D)F(.);\n" + r"\<< " + body + r" \>>" + "\n").encode("ascii")
        manifest["objects"].append({
            "name": name, "file": member, "type": "Program", "hp_checksum": "",
            "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
        })
        members[member] = payload
    members["manifest.json"] = json.dumps(manifest, indent=2).encode("ascii")
    with ZipFile(path, "w") as archive:
        for name, payload in members.items():
            entry = ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, payload)


class BackupRestoration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "destination"
        self.root.mkdir()
        self.legacy = Path(tmp.name) / "example.zip"
        write_legacy_fixture(self.legacy)
        self.archive = read_backup(self.legacy)
        self.link = Demo()
        self.link.data.clear()
        with ZipFile(self.legacy) as z:
            self.members = {name: z.read(name) for name in z.namelist()}
        self.original_manifest = self.members["manifest.json"]
        self.manifest = json.loads(self.original_manifest)

    def repack(self, changes=lambda manifest: None, edit=lambda members: None):
        changes(self.manifest)
        self.members["manifest.json"] = json.dumps(self.manifest).encode()
        edit(self.members)
        path = self.root / "modified.zip"
        with ZipFile(path, "w") as z:
            for key, data in self.members.items():
                z.writestr(key, data)
        return path

    def test_legacy_manifest_fixture_and_selective_restore(self):
        self.assertEqual(hashlib.sha256(self.legacy.read_bytes()).hexdigest(),
                         "6045628a8d12fa127e7505c36d35b12496bd323bb3e58e9f4003ca6569b86133")
        self.assertEqual(self.archive.target, "demo")
        self.assertEqual(self.archive.path, "{ HOME DEMO }")
        self.assertEqual({x.name for x in self.archive.objects}, {"OFFSET9", "FACTOR6", "REDUCE3"})
        self.link.data["factor6"] = rpl(r"\<< 8 \>>")
        plan = preview_restore(self.archive, self.link)
        self.assertEqual(set(plan.blocked), {"FACTOR6"})
        restored = restore_selected(self.archive, self.link, plan.destination, ["REDUCE3"])
        self.assertEqual(restored, ("REDUCE3",))
        self.assertEqual(self.link.data, {"factor6": rpl(r"\<< 8 \>>"), "REDUCE3": self.members["objects/REDUCE3.rpl"]})

    def test_validated_snapshot_is_independent_of_replaced_zip(self):
        file = self.repack()
        snap = read_backup(file)
        file.write_bytes(b"replaced")
        restore_selected(snap, self.link, self.archive.path, ["FACTOR6"])
        self.assertEqual(self.link.data, {"FACTOR6": self.members["objects/FACTOR6.rpl"]})

    def test_member_crc_and_payload_digest_are_both_checked(self):
        path = self.repack()
        before = self.members["objects/FACTOR6.rpl"]
        after = before.replace(b"*", b"+")
        path.write_bytes(path.read_bytes().replace(before, after, 1))
        with self.assertRaisesRegex(Issue, "CRC"):
            read_backup(path)
        with self.assertRaisesRegex(Issue, "integrity"):
            read_backup(self.repack(edit=lambda files: files.update({"objects/FACTOR6.rpl": after})))

    def test_manifest_field_mismatches(self):
        for change in ({"bytes": True}, {"bytes": 9}, {"sha256": "f"*64}, {"file": "../FACTOR6.rpl"},
                       {"type": []}, {"hp_checksum": "\ninvalid"}, {"name": "A/B"}, {"file": "objects/other.rpl"}):
            with self.subTest(change=change):
                self.manifest = json.loads(self.original_manifest)
                with self.assertRaises(Issue):
                    read_backup(self.repack(lambda m: m["objects"][0].update(change)))

    def test_membership_duplicate_and_ambiguous_json(self):
        path = self.repack()
        with ZipFile(path, "a") as archive, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            archive.writestr("objects/FACTOR6.rpl", self.members["objects/FACTOR6.rpl"])
        with self.assertRaises(Issue):
            read_backup(path)
        with self.assertRaises(Issue):
            read_backup(self.repack(edit=lambda d: d.update({"extra": b"x"})))
        self.members.pop("extra")
        with self.assertRaises(Issue):
            read_backup(self.repack(edit=lambda d: d.update({"manifest.json": d["manifest.json"].replace(
                b'"demo": true', b'"demo": false, "demo": true')})))

    def test_nonregular_files_size_budget_and_symlink_zip_member(self):
        path = self.repack()
        alias = self.root / "link.zip"
        alias.symlink_to(path)
        with self.assertRaises(Issue):
            read_backup(alias)
        with patch("restoration.MAX_TOTAL", 80), self.assertRaises(Issue):
            read_backup(path)
        payload = self.members.pop("objects/FACTOR6.rpl")
        path = self.repack()
        entry = ZipInfo("objects/FACTOR6.rpl")
        entry.create_system = 3
        entry.external_attr = 0o120777 << 16
        with ZipFile(path, "a") as z:
            z.writestr(entry, payload)
        with self.assertRaises(Issue):
            read_backup(path)

    def test_manifest_target_isolation_and_legacy_binary_restore(self):
        binary = Demo()
        binary.data = {"UNUSED": BIN}
        binary.demo = False
        physical = read_backup(backup(binary, self.root))
        self.assertEqual(physical.target, "physical")
        with self.assertRaises(Issue):
            preview_restore(physical, self.link)
        with self.assertRaises(Issue):
            preview_restore(self.archive, binary)
        binary.data.clear()
        restore_selected(physical, binary, self.archive.path, ["UNUSED"])
        self.assertEqual(binary.data, {"UNUSED": BIN})
        binary.emulator_profile = self.root / "original"
        emu = read_backup(backup(binary, self.root))
        self.assertEqual(emu.target, "emulator")
        self.assertIn("UNUSED", preview_restore(emu, binary).blocked)
        with self.assertRaises(Issue):
            preview_restore(physical, binary)
        binary.emulator_profile = self.root / "sibling" / "original"
        with self.assertRaises(Issue):
            preview_restore(emu, binary)
        for change in ({"target": "demo"}, {"profile_id": "stray"}, {"demo": 1},
                       {"target": "emulator", "demo": True}, {"demo": False}):
            with self.subTest(change=change):
                self.manifest = json.loads(self.original_manifest)
                with self.assertRaises(Issue):
                    read_backup(self.repack(lambda m: m.update(change)))

    def test_preflight_checks_all_selected_names_before_writing(self):
        self.link.data["FACTOR6"] = BIN
        for names in ((), ["OFFSET9", "FACTOR6"], ["FACTOR6", "unknown"], ["REDUCE3", "REDUCE3"]):
            with self.subTest(names=names), self.assertRaises(Issue):
                restore_selected(self.archive, self.link, self.archive.path, names)
        self.assertEqual(self.link.data, {"FACTOR6": BIN})
        with patch.object(self.link, "listing", return_value=Listing((), "{ HOME }", ("?",))):
            with self.assertRaises(Issue):
                restore_selected(self.archive, self.link, self.archive.path, ["REDUCE3"])
        with self.assertRaises(Issue):
            restore_selected(self.archive, self.link, "{ HOME OTHER }", ["REDUCE3"])

    def test_reserved_names_are_archivable_but_blocked_for_restore(self):
        self.link.data = {"IOPAR": BIN, "UNUSED": BIN}
        arc = read_backup(backup(self.link, self.root))
        self.link.data.clear()
        plan = preview_restore(arc, self.link)
        self.assertEqual(set(plan.blocked), {"IOPAR"})
        with self.assertRaises(Issue):
            restore_selected(arc, self.link, plan.destination, ["UNUSED", "IOPAR"])
        self.assertFalse(self.link.data)

    def test_collision_after_preview_preserves_the_new_object(self):
        plan = preview_restore(self.archive, self.link)
        self.assertFalse(plan.blocked)
        original_send = self.link.send
        def race(name, data):
            self.link.data[name] = BIN
            original_send(name, data)
        with patch.object(self.link, "send", side_effect=race), self.assertRaisesRegex(Issue, "FACTOR6"):
            restore_selected(self.archive, self.link, plan.destination, ["FACTOR6", "REDUCE3"])
        self.assertEqual(self.link.data, {"FACTOR6": BIN})

    def test_partial_restore_stops_at_verification_failure(self):
        original_get = self.link.get
        def altered(name):
            return rpl(r"\<< DROP \>>") if name == "FACTOR6" else original_get(name)
        with patch.object(self.link, "get", side_effect=altered), self.assertRaises(RestoreInterrupted) as error:
            restore_selected(self.archive, self.link, self.archive.path, ["OFFSET9", "FACTOR6", "REDUCE3"])
        self.assertEqual((error.exception.name, error.exception.data), ("FACTOR6", self.members["objects/FACTOR6.rpl"]))
        self.assertEqual(error.exception.verified, ("OFFSET9",))
        self.assertEqual(error.exception.pending, ("REDUCE3",))
        for detail in ("stopped at FACTOR6", "Verification failed", "Verified: OFFSET9", "after this object: REDUCE3"):
            self.assertIn(detail, str(error.exception))
        self.assertEqual(set(self.link.data), {"OFFSET9", "FACTOR6"})

    def test_lost_acknowledgment_keeps_exact_bytes_for_inspection(self):
        def accept_then_fail(name, data):
            self.link.data[name] = data
            raise OSError("last acknowledgement lost")
        with patch.object(self.link, "send", side_effect=accept_then_fail) as send:
            with self.assertRaises(RestoreInterrupted) as error:
                restore_selected(self.archive, self.link, self.archive.path, ["FACTOR6", "REDUCE3"])
        self.assertEqual(send.call_count, 1)
        self.assertEqual((error.exception.name, error.exception.data), ("FACTOR6", self.link.data["FACTOR6"]))
        self.assertEqual(error.exception.pending, ("REDUCE3",))
        self.assertFalse(error.exception.verified)

    def test_cancellation_between_objects_reports_verified_progress(self):
        with self.assertRaises(Issue) as error:
            restore_selected(self.archive, self.link, self.archive.path, ["OFFSET9", "REDUCE3"],
                             cancelled=lambda: "OFFSET9" in self.link.data)
        self.assertIn("Verified: OFFSET9", str(error.exception))
        self.assertIn("canceled before sending", str(error.exception))
        self.assertNotIsInstance(error.exception, RestoreInterrupted)
        self.assertEqual(set(self.link.data), {"OFFSET9"})

    def test_backup_does_not_publish_when_full_manifest_check_fails(self):
        with patch("restoration.read_backup", side_effect=Issue("broken manifest")), self.assertRaises(Issue):
            backup(Demo(), self.root)
        self.assertFalse(list(self.root.iterdir()))
