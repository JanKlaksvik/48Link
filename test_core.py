# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""No port, calculator or special privileges are needed."""
from contextlib import nullcontext
import hashlib
import os
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import (Demo, Entry, Issue, Listing, backup, classify, check_name, create_only,
                  init_folder, new_name, read_small, rpl, save_fresh)
from transport import Kermit, UploadInterrupted, job, parse_listing

OBJ = b"HPHP48-R" + bytes(range(256))  # Synthetic envelope, not a calculator program.
DIRECTORY = b"{ HOME CALC }\r\nName Length Type Checksum\r\nAB 24.5 Real Number 124\r\nZ 21,5 List 458\r\n"


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.link = Demo()

    def test_demo_roundtrip(self):
        self.link.send("PROG", OBJ)
        self.assertEqual(self.link.get("PROG"), OBJ)
        self.assertRaises(Issue, self.link.send, "prog", OBJ)
        self.assertNotIn("PROG", Demo().data)

    def test_forms(self):
        self.assertEqual(classify(OBJ), "BIN")
        self.assertEqual(classify(rpl(r"\<< 1 + \>>")), "ASC")
        for bad in (b"", b"HPHP49-RBIN", b"HPHP48-R", b"%%HP: T(3);", b"PK\x03\x04",
                    b"%%HP: T(3);\n\x00", b"x"*300000, b"random"):
            self.assertRaises(Issue, classify, bad)

    def test_no_clobber(self):
        first = create_only(self.folder/"TEST.hp", b"one")
        self.assertRaises(FileExistsError, create_only, first, b"two")
        second = save_fresh(self.folder, "TEST", ".hp", OBJ)
        self.assertEqual(second.name, "TEST_1.hp")
        self.assertEqual(first.read_bytes(), b"one")
        self.assertEqual(second.read_bytes(), OBJ)
        link = self.folder/"symlink"
        link.symlink_to(first)
        self.assertRaises(Issue, read_small, link)

    def test_example_init_only_once(self):
        init_folder(self.folder)
        init_folder(self.folder)
        self.assertEqual(len(list(self.folder.glob("*.rpl"))), 3)
        for path in self.folder.glob("*.rpl"):
            self.assertEqual(classify(read_small(path)), "ASC")

    def test_safe_inputs(self):
        for name in ("", "a/b", "A.\n", r"abc\%x", "GET FOO", "b,c", "..", "foo|dir", "A"*32,
                     "foo>out", "!x", "@", "*", "X\nexit"):
            self.assertRaises(Issue, check_name, name)
            self.assertRaises(Issue, job, "/dev/ttyUSB0", "get", name)
        for port in ("/dev/ttyUSB0,exit", "/dev/ttyUSB", "localhost", "/dev/null", "../tmp"):
            self.assertRaises(Issue, job, port, "list")

    def test_snapshot(self):
        self.link.send("BIN1", OBJ)
        out = backup(self.link, self.folder)
        self.assertNotEqual(out, backup(self.link, self.folder))
        with ZipFile(out) as z:
            info = json.loads(z.read("manifest.json"))
            self.assertTrue(info["demo"])
            self.assertEqual(len(info["objects"]), 4)
            for e in info["objects"]:
                payload = z.read(e["file"])
                self.assertEqual(payload, self.link.get(e["name"]))
                self.assertEqual(e["sha256"], hashlib.sha256(payload).hexdigest())

    def test_cancelled_backup(self):
        self.assertRaises(Issue, backup, self.link, self.folder, cancelled=lambda: True)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_interrupted_or_changed(self):
        def change(_):
            self.link.data["NY"] = OBJ
        self.assertRaises(Issue, backup, self.link, self.folder, change)
        self.assertEqual(list(self.folder.iterdir()), [])
        with patch.object(self.link, "get", side_effect=Issue("Connection interrupted")):
            self.assertRaises(Issue, backup, self.link, self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_binary_required_for_actual_snapshot(self):
        self.link.demo = False
        self.assertRaises(Issue, backup, self.link, self.folder)
        self.assertFalse(list(self.folder.iterdir()))

    def test_special_name(self):
        self.link.data["ABC.1"] = OBJ
        self.assertRaises(Issue, backup, self.link, self.folder)
        self.assertFalse(list(self.folder.iterdir()))


class Protocol(unittest.TestCase):
    def test_parse(self):
        result = parse_listing(DIRECTORY)
        self.assertEqual(result.path, "{ HOME CALC }")
        self.assertEqual(result.items, (Entry("AB",24.5,"Real Number","124"),
                                        Entry("Z",21.5,"List","458")))
        self.assertEqual(parse_listing(b"").items, ())

    def test_listing_incomplete(self):
        result = parse_listing(DIRECTORY + b"unknown row\r")
        self.assertRaises(Issue, new_name, result, "T")
        self.assertRaises(Issue, parse_listing, b"Communication error")

    def test_scripts(self):
        p = "/dev/ttyUSB1"
        self.assertIn("send payload.dat MIDDEL", job(p,"send","MIDDEL","ASC"))
        self.assertIn("set file type text", job(p,"send","MIDDEL","ASC"))
        self.assertIn("set file type binary", job(p,"get","LIB1"))
        self.assertIn("get LIB1 result.dat", job(p,"get","LIB1"))
        self.assertIn("remote directory > index.dat", job(p,"list"))
        self.assertNotIn("remote host", job(p,"finish"))

    def test_physical_binary_upload_settings_precede_single_send(self):
        script = job("/dev/ttyUSB1", "send", "NEWOBJ", "BIN").splitlines()
        self.assertEqual([line for line in script if line.startswith("send ")],
                         ["send payload.dat NEWOBJ"])
        send = script.index("send payload.dat NEWOBJ")
        setup = script[:send]
        for setting in ("set transfer mode manual", "set file type binary", "set prefixing all",
                        "set window-size 1", "set retry 3", "set send pause 100",
                        "set send packet-length 40"):
            with self.subTest(setting=setting):
                self.assertIn(setting, setup)
                self.assertLess(setup.index("set take error on"), setup.index(setting))
                self.assertLess(setup.index(setting), setup.index("set take error off"))
        self.assertTrue(script[send + 1].startswith("if fail "))
        reason = next(i for i, line in enumerate(script) if r"\v(xfermsg)" in line)
        self.assertLess(send, reason)
        self.assertLess(reason, script.index("statistics /brief"))

    def test_other_physical_operations_keep_existing_kermit_settings(self):
        tuning = ("set window-size ", "set retry ", "set send pause ", "set send packet-length ")
        for action, mode in (("send", "ASC"), ("list", "BIN"), ("get", "BIN"), ("finish", "BIN")):
            with self.subTest(action=action, mode=mode):
                script = job("/dev/ttyUSB1", action, "NEWOBJ", mode).splitlines()
                self.assertEqual([line for line in script if line.startswith(tuning)], [])
                self.assertNotIn("set take error off", script)
                self.assertNotIn("statistics /brief", script)

    def test_binary_send_failure_reports_reason_and_statistics_without_resending(self):
        client = Kermit("/dev/ttyUSB1")
        script = job(client.port, "send", "NEWOBJ")
        listing = parse_listing(DIRECTORY)
        self.enterContext(patch.object(client, "listing", return_value=listing))
        self.enterContext(patch("transport.shutil.which", return_value="/usr/bin/kermit"))
        # Supply the physical job independently of the presence or permissions of a device.
        script_for = self.enterContext(patch.object(client, "_job_script", return_value=nullcontext((script, ()))))
        spawn = self.enterContext(patch("transport.subprocess.Popen"))
        proc = spawn.return_value
        proc.poll.return_value = proc.returncode = 1
        # Keep the failure message even if the statistics extend beyond the log tail.
        proc.communicate.return_value = (
            b"48LINK_SEND_FAILED Too many retries\n\n status                 : FAILURE\n"
            + b" " * 750 + b"\n retransmissions        : 3\n",
            None,
        )
        with self.assertRaises(UploadInterrupted) as interrupted:
            client.send("NEWOBJ", OBJ, expected_path=listing.path)
        self.assertIn("outcome unknown", str(interrupted.exception))
        self.assertIn("Too many retries", str(interrupted.exception))
        self.assertIn("status                 : FAILURE", str(interrupted.exception))
        self.assertIn("retransmissions        : 3", str(interrupted.exception))
        script_for.assert_called_once_with("send", "NEWOBJ", "BIN")
        spawn.assert_called_once()

    def test_name_checked_again_before_send(self):
        k = Kermit("/dev/ttyUSB1")
        with patch.object(k, "_execute", return_value=DIRECTORY) as runner:
            self.assertRaises(Issue, k.send, "AB", OBJ)
            runner.assert_called_once_with("list")

    def test_dont_accept_false_success(self):
        k = Kermit("/dev/ttyUSB1")
        self.assertRaises(Issue, k._run, "/usr/bin/true", "send", job(k.port, "send", "X"), OBJ)
        self.assertRaises(Issue, k._run, "/usr/bin/false", "list", job(k.port, "list"), None)

    def test_external_boundary(self):
        # A substitute process tests argument passing, scratch files and completion markers.
        fake = Path(__file__).absolute().with_name("fake_peer.py")
        if not os.access(fake, os.X_OK):
            self.skipTest("The subprocess test requires execute permission on fake_peer.py.")
        k = Kermit("/dev/ttyUSB1")
        listing = k._run(str(fake), "list", job(k.port, "list"), None)
        self.assertEqual(parse_listing(listing).items[0].name, "Z")
        received = k._run(str(fake), "get", job(k.port, "get", "Z"), None)
        self.assertEqual(received, OBJ)
        k._run(str(fake), "send", job(k.port, "send", "TEST"), OBJ)
        k._run(str(fake), "finish", job(k.port, "finish"), None)


if __name__ == "__main__":
    unittest.main()
