# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Saturnus session regression tests using a local CLI double and synthetic ROM."""
import dataclasses
import hashlib
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core import Issue
from emulator import EmulatorConfig, EmulatorSession, MARKER, SNAPSHOT, validate_config


# The fake executable checks the wire contract and persists only a test counter.
FAKE_CLI = """#!/usr/bin/python3
import os, signal, sys
from pathlib import Path
import time
base = Path(__file__).parent
if sys.argv[1:] == ["--version"]:
    print((base / "version").read_text() if (base / "version").exists() else "saturnus 0.12.1")
    sys.exit(0)
args = iter(sys.argv[2:])
options = dict(zip(args, args))
assert sys.argv[1] == "run" and set(options) <= {"--model","--rom","--serial","--keys","--save","--load"}
assert options["--model"] == "48gx" and options["--serial"] == "stdio"
assert os.isatty(0) and os.ttyname(0) == os.ttyname(1)
keys = Path(options["--keys"]).read_text()
restored = "--load" in options
assert keys.splitlines()[1] == ("on" if restored else "f")
counter = int(Path(options["--load"]).read_text()) if restored else 0
def stop(*args):
    if not (base / "skip-save").exists():
        Path(options["--save"]).write_text(str(counter + 1))
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
if (base / "fail-before-ready").exists():
    sys.exit(7)
if not (base / "hang-starting").exists():
    print("serial bridged on stdio", file=sys.stderr, flush=True)
while True:
    signal.pause()
"""


class EmulatorLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cli = self.root / "saturnus"
        cli.write_text(FAKE_CLI)
        cli.chmod(0o700)
        rom = self.root / "synthetic-test.rom"
        content = b"_" * 524288
        rom.write_bytes(content)
        digest = patch("emulator.ROM_SHA256", hashlib.sha256(content).hexdigest())
        digest.start()
        self.addCleanup(digest.stop)
        self.config = EmulatorConfig(cli, rom, self.root / "profiles" / "test")
        self.session = self.new_session()

    def new_session(self):
        session = EmulatorSession()
        def cleanup():
            session.stop()
            self.wait_for(lambda: not session.active)
        self.addCleanup(cleanup)
        return session

    def wait_for(self, condition, timeout=4):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(15)
        self.assertTrue(condition(), f"Session state: {self.session.state}, {self.session.last_error}")

    def running(self):
        self.session.start(self.config)
        self.wait_for(lambda: self.session.state == "running")

    def stopped(self):
        self.session.stop()
        self.wait_for(lambda: self.session.state == "stopped")

    def test_start_connect_disconnect_reconnect_in_binary(self):
        states = []
        self.session.stateChanged.connect(states.append)
        self.running()
        self.assertTrue(self.session.prepare_connection("ASC"))
        self.session.set_connected()
        self.session.set_disconnected()
        old = self.session.endpoint
        self.assertFalse(self.session.prepare_connection("BIN"))
        self.wait_for(lambda: self.session.state == "running")
        self.assertEqual(self.session.mode, "BIN")
        self.assertIsNot(self.session.endpoint, old)
        self.assertEqual(old.master, -1)
        self.assertTrue(self.session.prepare_connection("BIN"))
        self.stopped()
        self.assertEqual(states, ["starting", "running", "connected", "disconnected",
                                  "stopping", "starting", "running", "stopping", "stopped"])
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "2")

    def test_orderly_shutdown_and_restore(self):
        self.running()
        self.stopped()
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "1")
        self.running()
        self.stopped()
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "2")
        self.assertFalse(any(self.config.profile.glob(".session-*")))

    def test_missing_and_wrong_executable(self):
        with self.assertRaises(Issue):
            validate_config(dataclasses.replace(self.config, executable=self.root / "missing"))
        (self.root / "version").write_text("saturnus 0.12.0")
        self.session.start(self.config)
        self.wait_for(lambda: self.session.state == "error")
        self.assertIn("0.12.1", self.session.last_error)
        self.assertFalse(self.session.active)
        self.assertIsNone(self.session.endpoint)

    def test_rom_missing_wrong_size_or_wrong_digest(self):
        self.config.rom.unlink()
        with self.assertRaises(Issue):
            validate_config(self.config)
        for data in (b"wrong size", b"x" * 524288):
            self.config.rom.write_bytes(data)
            with self.subTest(length=len(data)), self.assertRaises(Issue):
                validate_config(self.config)
        self.assertFalse(self.config.profile.exists())

    def test_profile_lock_excludes_second_writer(self):
        second = self.new_session()
        self.running()
        second.start(self.config)
        self.assertEqual(second.state, "error")
        self.assertIn("already in use", second.last_error)
        self.stopped()
        second.start(self.config)
        self.wait_for(lambda: second.state == "running")

    def test_existing_unmanaged_profile_is_preserved(self):
        self.config.profile.mkdir(parents=True)
        previous = self.config.profile / SNAPSHOT
        previous.write_bytes(b"pre-existing standalone state")
        self.session.start(self.config)
        self.assertEqual(self.session.state, "error")
        self.assertEqual(previous.read_bytes(), b"pre-existing standalone state")
        self.assertFalse((self.config.profile / MARKER).exists())

    def test_unexpected_exit_preserves_last_saved_state(self):
        self.running()
        self.stopped()
        self.running()
        os.kill(self.session._proc.pid, signal.SIGKILL)
        self.wait_for(lambda: self.session.state == "error")
        self.assertIn("unexpectedly", self.session.last_error)
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "1")
        self.assertFalse(self.session.active)
        self.running()
        self.stopped()
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "2")

    def test_missing_checkpoint_preserves_last_saved_state(self):
        self.running()
        self.stopped()
        self.running()
        (self.root / "skip-save").touch()
        self.session.stop()
        self.wait_for(lambda: self.session.state == "error")
        self.assertIn("did not save", self.session.last_error)
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "1")

    def test_residual_checkpoint_after_owner_crash_requires_recovery(self):
        self.running()
        self.stopped()
        profile = self.config.profile
        previous = profile / ".session-interrupted"
        previous.mkdir()
        (previous / SNAPSHOT).write_bytes(b"possible newer calculator memory")
        self.session.start(self.config)
        self.assertEqual(self.session.state, "error")
        self.assertIn(str(previous), self.session.last_error)
        self.assertEqual((previous / SNAPSHOT).read_bytes(), b"possible newer calculator memory")
        self.assertEqual((profile / SNAPSHOT).read_text(), "1")
        previous.rename(self.root / "recovery-copy")
        (profile / ".session-empty").mkdir()
        self.running()

    def test_checkpoint_promotion_failure_preserves_both_states(self):
        self.running()
        self.stopped()
        self.running()
        with patch("emulator.os.replace", side_effect=OSError("test write failure")):
            self.session.stop()
            self.wait_for(lambda: self.session.state == "error")
        self.assertEqual((self.config.profile / SNAPSHOT).read_text(), "1")
        pending, = self.config.profile.glob(".session-*/" + SNAPSHOT)
        self.assertEqual(pending.read_text(), "2")
        self.assertIn(str(pending.parent), self.session.last_error)

    def test_stop_during_startup(self):
        (self.root / "hang-starting").touch()
        self.session.start(self.config)
        self.wait_for(lambda: self.session.endpoint is not None)
        self.stopped()
        self.assertFalse((self.config.profile / SNAPSHOT).exists())
        self.assertFalse(self.session.active)

    def test_engine_exit_before_readiness(self):
        (self.root / "fail-before-ready").touch()
        self.session.start(self.config)
        self.wait_for(lambda: self.session.state == "error")
        self.assertIn("status 7", self.session.last_error)
        self.assertIsNone(self.session.endpoint)
        self.assertFalse(self.session.active)
