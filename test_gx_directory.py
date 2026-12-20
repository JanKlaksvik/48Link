# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""HP 48GX directory parsing and transfer safeguards, using recorded Kermit replies."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch
from zipfile import ZipFile

from core import Entry, Issue, Listing, backup, new_name
from transport import Kermit, parse_listing


FIXTURES = Path(__file__).resolve().parent / "tests" / "fixtures" / "saturnus"
PAYLOAD = b"HPHP48-R\x00\x01\x02"  # Synthetic binary envelope for the mocked transfers.


class GXDirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = (FIXTURES / "48gx-dir.txt").read_bytes()
        cls.nested = (FIXTURES / "48gx-dir-sub.txt").read_bytes()

    def setUp(self):
        self.link = Kermit("/dev/ttyUSB0")

    def test_recorded_home(self):
        listing = parse_listing(self.home)
        self.assertEqual(listing.path, "{ HOME }")
        self.assertEqual(listing.unknown, ())
        self.assertEqual([item.name for item in listing.items],
                         ["D1", "G", "TG", "B", "C", "A", "P", "L", "S", "R", "IOPAR"])

    def test_recorded_subdirectory(self):
        self.assertEqual(parse_listing(self.nested),
                         Listing((Entry("Z", 16, "Real Number", "15971"),), "{ HOME D1 }"))

    def test_gx_half_byte_free_memory(self):
        raw = b"{ HOME } 127618.5\r\nA 219.5 Program 36100\r\nIOPAR 29.5 List 8861\r\n"
        self.assertEqual(parse_listing(raw), Listing((Entry("A", 219.5, "Program", "36100"),
                                                      Entry("IOPAR", 29.5, "List", "8861")), "{ HOME }"))

    def test_headers_without_memory_suffix(self):
        for path in ("{ HOME }", "{ HOME D1 }", "{ HOME Café Q.1 }"):
            with self.subTest(path=path):
                raw = path.encode("latin1") + b"\r\nZ 16 Real Number 15971\r\n"
                self.assertEqual(parse_listing(raw),
                                 Listing((Entry("Z", 16, "Real Number", "15971"),), path))

    def test_empty_directory_allows_send_but_has_nothing_to_back_up(self):
        for raw in (b"{ HOME EMPTY } 0\r\n", b"{ HOME EMPTY }\r\n"):
            with self.subTest(raw=raw):
                listing = parse_listing(raw)
                self.assertEqual(listing, Listing((), "{ HOME EMPTY }"))
                self.assertEqual(new_name(listing, "FIRST"), "FIRST")
                with TemporaryDirectory() as tmp, patch.object(self.link, "_execute", return_value=raw) as run:
                    with self.assertRaises(Issue):
                        backup(self.link, Path(tmp))
                    run.assert_called_once_with("list")
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_malformed_headers(self):
        for header in (b"{ HOME }126562", b"{ HOME } -1", b"{ HOME } 12x",
                       b"{ HOME } 12.25", b"{ HOME } 12.5x", b"{ HOME } .5",
                       b"{ HOME } 12 34", b"{ HOME } 12 invalid 7", b"{ 12 bad 456",
                       b"{ HOME D1 126549", b"{ HOME { D1 } }", b"{ }", b"{ HOMELY }"):
            with self.subTest(header=header):
                with self.assertRaises(Issue):
                    parse_listing(header)
                listing = parse_listing(self.nested + header + b"\r\n")
                self.assertEqual(listing.path, "{ HOME D1 }")
                self.assertEqual(listing.unknown, (header.decode("ascii"),))
                self.assertEqual([item.name for item in listing.items], ["Z"])

    def test_incomplete_listings_block_send_and_backup(self):
        for extra in (b"unknown row", b"{ 12 bad 456"):
            raw = self.nested + extra + b"\r\n"
            with self.subTest(extra=extra), TemporaryDirectory() as tmp:
                with patch.object(self.link, "_execute", return_value=raw) as run:
                    with self.assertRaises(Issue):
                        self.link.send("NEWOBJ", PAYLOAD)
                    with self.assertRaises(Issue):
                        backup(self.link, Path(tmp))
                    self.assertEqual(run.call_args_list, [call("list"), call("list")])
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_send_to_unused_name(self):
        with patch.object(self.link, "_execute", side_effect=[self.nested, None]) as run:
            self.link.send("NEWOBJ", PAYLOAD)
        self.assertEqual(run.call_args_list, [call("list"), call("send", "NEWOBJ", PAYLOAD)])

    def test_existing_name_blocks_send(self):
        with patch.object(self.link, "_execute", return_value=self.nested) as run:
            with self.assertRaises(Issue):
                self.link.send("z", PAYLOAD)
            run.assert_called_once_with("list")

    def test_backup_when_only_free_memory_changes(self):
        final_listing = self.nested.replace(b"126549", b"126540")
        with TemporaryDirectory() as tmp:
            with patch.object(self.link, "_execute", side_effect=[self.nested, PAYLOAD, final_listing]) as run:
                archive = backup(self.link, Path(tmp))
            self.assertEqual(run.call_args_list, [call("list"), call("get", "Z"), call("list")])
            with ZipFile(archive) as contents:
                manifest = json.loads(contents.read("manifest.json"))
                self.assertEqual(manifest["path"], "{ HOME D1 }")
                self.assertEqual([item["name"] for item in manifest["objects"]], ["Z"])
                self.assertEqual(contents.read("objects/Z.hp"), PAYLOAD)
