# SPDX-License-Identifier: GPL-3.0-only
"""Directory refresh regressions using a synthetic device inventory and isolated Qt window."""
from contextlib import nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core import Issue
from link48 import Window
from transport import Kermit, job


class DirectoryRefreshTests(unittest.TestCase):
    old = b"{ HOME } 120000\r\nOLD 16 Real Number 42\r\n"
    new = b"{ HOME SUB } 130000\r\nNEW 16 Real Number 17\r\n"

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.port = "/dev/ttyUSB127"
        self.inventory = self.enterContext(patch("link48.ports", return_value=[self.port]))
        self.enterContext(patch("link48.alert", return_value=True))
        self.execute = self.enterContext(patch.object(Kermit, "_execute", return_value=self.old))
        self.w = Window(self.folder)
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.close)
        self.w.show()
        self.w.port.setCurrentIndex(self.w.port.findData("physical"))
        self.w.connect_btn.click()
        self.until(lambda: not self.w.busy)
        self.client = self.w.link
        self.assertIsInstance(self.client, Kermit)
        self.assertEqual(self.w.hp.item(0, 0).text(), "OLD")
        self.w.log.clear()

    def until(self, condition):
        deadline = time.monotonic() + 4
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(condition())

    def refresh(self, raw):
        self.execute.return_value = raw
        self.w.refresh_btn.click()
        self.until(lambda: not self.w.busy)
        return self.w.log.toPlainText()

    def test_new_rows_and_confirmed_empty_have_one_terminal_result_each(self):
        self.assertIn("1 object found.", self.refresh(self.new))
        self.assertEqual(self.w.hp.item(0, 0).text(), "NEW")
        self.assertEqual(self.w.listing.path, "{ HOME SUB }")
        log = self.refresh(b"{ HOME EMPTY } 123.5\r\n")
        self.assertIn("0 objects found.", log)
        self.assertEqual(self.w.listing.path, "{ HOME EMPTY }")
        self.assertEqual(self.w.hp.rowCount(), 0)
        self.assertEqual(log.count("Refreshing the directory listing"), 2)
        self.assertEqual(log.count("Directory refreshed successfully."), 2)
        self.assertRegex(log, r"Elapsed [0-9]+\.[0-9]{3} s\. Application retries: 0\.")
        self.assertIn("Kermit packet counters unavailable.", log)

    def test_incomplete_and_ambiguous_responses_retain_previous_directory_until_recovery(self):
        previous = self.w.listing
        for raw in (b"", b"\r\n \t", b"----\r\nName Length Type Checksum\r\n",
                    b"NEW 16 Real Number 17\n", self.new + b"unreadable\n",
                    self.new + b"{ HOME OTHER }\n"):
            with self.subTest(raw=raw):
                self.w.log.clear()
                log = self.refresh(raw)
                self.assertEqual(log.count("Refresh failed. Previous directory retained."), 1)
                self.assertNotIn("refreshed successfully", log)
                self.assertIs(self.w.listing, previous)
                self.w.hp.selectRow(0)
                self.w.pc.selectRow(0)
                self.assertIn("stale", self.w.hp_path.toolTip())
                self.assertFalse(self.w.send_btn.isEnabled())
                self.assertFalse(self.w.get_btn.isEnabled())
                self.assertFalse(self.w.backup_btn.isEnabled())
                self.assertFalse(self.w.restore_action.isEnabled())
        self.refresh(self.new)
        self.assertEqual(self.w.hp.item(0, 0).text(), "NEW")
        self.assertIsNone(self.w.stale_source)
        self.assertTrue(self.w.backup_btn.isEnabled())

    def start_delayed(self):
        release = Event()
        started = Event()

        def delayed(action):
            self.assertEqual(action, "list")
            started.set()
            if not release.wait(3):
                raise RuntimeError("Test response not released")
            return self.new

        self.execute.side_effect = delayed
        self.w.refresh_btn.click()
        self.until(started.is_set)
        return release

    def test_cancel_racing_success_and_repeated_activation(self):
        release = self.start_delayed()
        try:
            self.assertFalse(self.w.refresh_btn.isEnabled())
            for _ in range(5):
                self.w.refresh_btn.click()
                self.w.refresh()
            self.w.stop_btn.click()
        finally:
            release.set()
        self.until(lambda: not self.w.busy)
        log = self.w.log.toPlainText()
        self.assertEqual(log.count("Refreshing the directory listing"), 1)
        self.assertEqual(log.count("Refresh cancelled."), 1)
        self.assertNotIn("refreshed successfully", log)
        self.assertEqual(self.execute.call_count, 2)  # Connect and one Refresh.
        self.assertEqual(self.w.listing.items[0].name, "OLD")
        self.execute.side_effect = None
        self.assertIn("refreshed successfully", self.refresh(self.new))

    def test_removed_port_keeps_inspectable_snapshot_and_discards_late_response(self):
        release = self.start_delayed()
        try:
            self.inventory.return_value = []
            self.w._refresh_serial_ports()
        finally:
            release.set()
        self.until(lambda: not self.w.busy)
        self.assertIsNone(self.w.link)
        self.assertEqual(self.w.hp.rowCount(), 0)
        self.assertEqual(self.w.listing.items[0].name, "OLD")
        self.assertTrue(self.w.details.isVisible())
        with patch("link48.explain") as show:
            self.w.details.click()
        self.assertIn("OLD", show.call_args.args[-1])
        self.assertIn(self.port, show.call_args.args[-1])
        self.assertIn("Refresh failed. Previous directory retained.", self.w.log.toPlainText())
        self.assertNotIn("refreshed successfully", self.w.log.toPlainText())

    def test_worker_exception_includes_original_communication_error(self):
        self.execute.side_effect = OSError("serial connection interrupted")
        log = self.refresh(self.new)
        self.assertIn("Refresh failed. Previous directory retained. serial connection interrupted", log)
        self.assertEqual(self.execute.call_count, 2)

    def test_inventory_removal_after_refresh_error_retains_snapshot(self):
        self.execute.side_effect = OSError("adapter unplugged")
        self.refresh(self.new)
        previous = self.w.listing
        self.inventory.return_value = []
        self.w._refresh_serial_ports()
        self.assertIsNone(self.w.link)
        self.assertIs(self.w.listing, previous)
        self.assertEqual(self.w.hp.rowCount(), 0)
        self.assertIn(self.port, self.w.hp_path.toolTip())
        self.assertTrue(self.w.details.isVisible())


class DirectoryProcessTests(unittest.TestCase):
    def test_no_content_blocks_connect_and_both_upload_preflights(self):
        client = Kermit("/dev/ttyUSB127")
        execute = self.enterContext(patch.object(client, "_execute", return_value=b"------\r\n"))
        with self.assertRaisesRegex(Issue, "no directory header or object entries"):
            client.listing()
        for fd in (None, 11):
            with self.subTest(fd=fd), patch.object(client, "_upload_port", return_value=nullcontext(fd)):
                execute.reset_mock()
                with self.assertRaisesRegex(Issue, "no directory header or object entries"):
                    client.send("NEW", b"HPHP48-R\x00\x01")
                self.assertEqual([c.args[0] for c in execute.call_args_list], ["list"])

    def test_stats_missing_marker_index_and_failed_exit(self):
        client = Kermit("/dev/ttyUSB127")
        make_script = lambda *args: nullcontext((job(client.port, "list"), ()))
        self.enterContext(patch.object(client, "_job_script", side_effect=make_script))
        self.enterContext(patch("transport.shutil.which", return_value="/test/kermit"))

        def attempt(output, status, index=None):
            def spawn(args, *, cwd, **kwargs):
                if index:
                    (cwd / "index.dat").write_bytes(index)
                child = Mock(returncode=status)
                child.poll.return_value = status
                child.communicate.return_value = (output, None)
                return child
            with patch("transport.subprocess.Popen", side_effect=spawn):
                return client.listing()

        success = b"48LINK_JOB_COMPLETE\n"
        stats = b"48LINK_LIST_STATS 3 1 2\n"
        self.assertEqual(attempt(success + stats, 0, DirectoryRefreshTests.old).items[0].name, "OLD")
        self.assertEqual(client.list_stats, (3, 1, 2))
        with self.assertRaisesRegex(Issue, "received file is missing"):
            attempt(success, 0)
        self.assertIsNone(client.list_stats)
        with self.assertRaisesRegex(Issue, "did not complete"):
            attempt(stats, 0, DirectoryRefreshTests.new)
        with self.assertRaisesRegex(Issue, "did not complete"):
            attempt(success + stats, 1, DirectoryRefreshTests.new)
        self.assertEqual(client.list_stats, (3, 1, 2))
        client.cancel_event.set()
        with self.assertRaises(Issue):
            client.listing()
        self.assertIsNone(client.list_stats)
