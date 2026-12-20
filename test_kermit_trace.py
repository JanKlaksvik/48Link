# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Metadata-only Kermit diagnostics. All ports and caller data here are synthetic."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
import termios
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core import Issue
from kermit_trace import DirectoryTrace
from link48 import Window
from transport import Kermit, _script


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.trace = DirectoryTrace("Refresh")

    def test_only_metadata_survives_including_error_packets(self):
        for data in (b"s-00-00-^A9 I~/ @-#Y3SECRET", b"r-00-00-^A# NSECRET",
                     b"S-00-01-^A9 I~/ @-#Y3SECRET", b"r-xx-01-<crunched:chk1>",
                     b"r-xx-08-<timeout>", b"r-02-09-^A8\"DSECRET", b"r-02-09-^A8\"DOTHER",
                     b"r-02-09-^A8\"ESECRET", b"r-xx-00-<SECRET>", b"SECRET", b"\xff" * 300):
            self.trace.packet(data + b"\n")
        view = "\n".join(self.trace.lines)
        for expected in ("initialization  TX I0 retransmit block-check=3", "RX N0 NAK",
                         "checksum rejection", "timeout", "RX D2 repeated", "error  RX E2"):
            self.assertIn(expected, view)
        for name in ("SECRET", "OTHER"):
            self.assertNotIn(name, view + str(self.trace.counts))
        ticks = [int(row.split()[0]) for row in self.trace.lines]
        self.assertEqual(ticks, sorted(ticks))
        self.assertEqual(self.trace.counts["unrecognized packet event"], 3)
        self.assertEqual(self.trace.counts["retransmit"], 1)

    def test_signal_observations_are_read_only_and_optional(self):
        def observe(fd, request, result):
            self.assertEqual(fd, 42)
            result[0] = {termios.TIOCMGET: termios.TIOCM_RTS, termios.FIONREAD: 7, termios.TIOCOUTQ: 1}[request]
        with patch("kermit_trace.fcntl.ioctl", side_effect=observe), \
                patch("kermit_trace.termios.tcgetattr", return_value=[0, 0, termios.HUPCL]):
            self.trace.serial("test", 42)
        self.assertIn("HUPCL=1 DTR=0 RTS=1  queued bytes RX=7 TX=1", self.trace.lines[-1])
        with patch("kermit_trace.fcntl.ioctl", side_effect=OSError), \
                patch("kermit_trace.termios.tcgetattr", side_effect=termios.error):
            self.trace.serial("test", 42)
        self.assertIn("HUPCL=? DTR/RTS unavailable  queued bytes RX=? TX=?", self.trace.lines[-1])

    def test_finish_acknowledgements_belong_to_distinct_phases(self):
        trace = DirectoryTrace("Disconnect")
        for data in (b"s-00-00-^A9 I", b"r-00-00-^A+ Y", b"s-00-00-^A$ G", b"r-00-00-^A# Y"):
            trace.packet(data)
        self.assertFalse(trace.counts)
        self.assertIn("command  RX Y0", trace.lines[-1])
        trace.packet(b"r-00-00-^A# Y")
        self.assertIn("RX Y0 repeated", trace.lines[-1])

    def test_negotiation_reconstruction_and_length_diagnostics(self):
        for data in (b"r-00-00-^A/ S", b"s-00-00-^A+ Y", b"r-00-00-^A/ S",
                     b"s-00-00-^A+ Y", b"#-00-00-<reconstructed>", b"r-xx-00-<crunched:chklen>"):
            self.trace.packet(data)
        self.assertIn("negotiation  RX S0 repeated", str(self.trace.lines))
        self.assertEqual(self.trace.counts["packet reconstructed"], 1)
        self.assertEqual(self.trace.counts["invalid check length"], 1)
        self.assertNotIn("unrecognized packet event", self.trace.counts)

    def test_private_fifo_drains_and_bounds_history(self):
        with TemporaryDirectory() as directory:
            pipe = Path(directory, "events.pipe")
            with self.trace.capture(pipe.parent) as enabled:
                self.assertTrue(enabled)
                self.assertTrue(stat.S_ISFIFO(pipe.stat().st_mode))
                self.assertFalse(pipe.stat().st_mode & 0o077)
                with pipe.open("wb") as output:
                    output.write(b"r-02-01-^A8\"DSECRET\n" * 4500 + b"r-04-01-^A8$BSECRET\n")
        self.assertEqual(len(self.trace.lines), 4096)
        self.assertIn("RX B4", self.trace.lines[-1])
        self.assertNotIn("SECRET", str(self.trace.lines))
        self.assertFalse(any(t.name == "48Link packet trace" for t in threading.enumerate()))

    def test_setup_failure_keeps_original_script_and_reports_gap(self):
        with patch("kermit_trace.os.mkfifo", side_effect=PermissionError("SECRET")):
            self.check_script("list", trace=True, enabled=False)
        self.assertIn("Packet trace unavailable", self.trace.counts)
        self.assertNotIn("SECRET", str(self.trace.lines))

    def check_script(self, action, trace, enabled):
        script = _script("8", action, "SECRET", "BIN")
        client = Kermit("synthetic")
        self.assertIsNone(client.trace)
        if trace:
            client.trace = self.trace
        def inspect(args, cwd, **options):
            candidate = (cwd / "job.ksc").read_text()
            directive = "log packets events.pipe\n"
            self.assertEqual(candidate.count(directive), int(enabled))
            self.assertEqual(candidate.replace(directive, ""), script)
            self.assertEqual((cwd / "events.pipe").exists(), enabled)
            raise OSError("synthetic startup failure")
        with patch("transport.subprocess.Popen", side_effect=inspect), self.assertRaisesRegex(OSError, "startup"):
            client._run("kermit", action, script, None)
        self.assertFalse(any(t.name == "48Link packet trace" for t in threading.enumerate()))

    def test_script_opt_in_is_limited_to_list_and_finish_and_reaps_on_failed_start(self):
        for action in ("list", "finish", "get", "send", "probe"):
            self.check_script(action, trace=False, enabled=False)
            self.check_script(action, trace=True, enabled=action in ("list", "finish"))
        self.assertEqual(self.trace.counts["No packet events captured"], 2)

    def test_cancel_reaps_child_and_reader_even_without_packet_events(self):
        client = Kermit("synthetic")
        client.trace = self.trace
        launched = threading.Event()
        children = []
        popen = subprocess.Popen
        def silent(args, **settings):
            proc = popen(["/bin/sleep", "20"], **settings)
            children.append(proc)
            launched.set()
            return proc
        with patch("transport.subprocess.Popen", side_effect=silent), ThreadPoolExecutor(1) as pool:
            pending = pool.submit(client._run, "kermit", "list", _script("8", "list", "", "BIN"), None)
            self.assertTrue(launched.wait(3))
            client.cancel_event.set()
            with self.assertRaisesRegex(Issue, "canceled"):
                pending.result(timeout=5)
        self.assertIsNotNone(children[0].returncode)
        self.assertFalse(any(t.name == "48Link packet trace" for t in threading.enumerate()))
        self.assertIn("host cancellation", str(self.trace.lines))


class TraceWindowTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.enterContext(patch("link48.alert", return_value=True))
        self.enterContext(patch("link48.ports", return_value=["/dev/ttyUSB127"]))
        self.window = Window(Path(self.enterContext(TemporaryDirectory())))
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.window.port.setCurrentIndex(self.window.port.findData("physical"))
        self.execute = self.enterContext(patch.object(Kermit, "_execute", autospec=True, side_effect=self.answer))

    def answer(self, client, action):
        client.list_stats = (0, 0, 0)
        if client.trace:
            client.trace.packet(b"r-xx-00-<crunched:chk1>")
        return b"{ HOME } 1000\r\nSECRET 16 Real Number 42\r\n"

    def click(self, button):
        button.click()
        deadline = time.monotonic() + 4
        while self.window.busy and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertFalse(self.window.busy)

    def test_untraced_counters_have_scope_and_sessions_start_disabled(self):
        w = self.window
        self.assertFalse(w.trace_action.isChecked())
        self.click(w.connect_btn)
        self.click(w.refresh_btn)
        self.assertFalse(w.show_trace_action.isEnabled())
        self.assertFalse(w.trace_history)
        self.assertIn("may omit initialization and negotiation errors", w.log.toPlainText())

    def test_view_is_per_operation_does_not_copy_directory_or_exception_and_can_stop(self):
        w = self.window
        w.trace_action.trigger()
        self.click(w.connect_btn)
        self.click(w.refresh_btn)
        self.assertIsNone(w.link.trace)
        self.assertIn("checksum rejection × 1", w.log.toPlainText())
        self.execute.side_effect = Issue("SECRET FAILURE")
        self.click(w.refresh_btn)
        self.assertIsNotNone(w.stale_source)
        self.execute.side_effect = self.answer
        self.click(w.connect_btn)
        self.assertEqual(len(w.trace_history), 4)
        self.assertEqual(w.trace_history.maxlen, 16)
        with patch("link48.explain") as show:
            w.show_trace_action.trigger()
        content = show.call_args.args[2]
        self.assertNotIn("SECRET", content)
        for marker in ("Connect", "Refresh", "job failed", "Disconnect"):
            self.assertIn(marker, content)
        w.trace_action.trigger()
        self.click(w.connect_btn)
        self.assertEqual(len(w.trace_history), 4)
