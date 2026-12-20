# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Qt session integration over real unnamed socket pairs and a synthetic engine."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from emulator import CHECKPOINT_MODE, EmulatorConfig, EmulatorSession, SNAPSHOT


FAKE = """#!/usr/bin/python3
import hashlib, json, os, socket, sys, time
from pathlib import Path
if sys.argv[1:] == ['--version']:
    print('saturnus 0.12.1')
    sys.exit(0)
options = dict(zip(sys.argv[2::2],sys.argv[3::2]))
assert options['--serial'] == 'stdio' and os.isatty(0) and os.isatty(1)
root = Path(__file__).parent
checkpoint = Path(options['--save'])
records = root/'events'
def event(value):
    with records.open('a') as f:
        f.write(json.dumps(value) + '\\n')
event(['startup', '--keys' in options, '--load' in options])
peer = socket.socket(fileno=int(options['--control-fd']))
assert peer.family == socket.AF_UNIX and not peer.getpeername() and not peer.getsockname()
print('serial bridged on stdio', file=sys.stderr, flush=True)
for line in peer.makefile('rb'):
    request = json.loads(line)
    op = request['op']
    result = None
    event([op,request.get('key')])
    if op == 'status':
        result = {'control':'socketpair', 'model':'48gx', 'running':True,
                  'romSha256':hashlib.sha256(Path(options['--rom']).read_bytes()).hexdigest()}
        if (root/'bad-status').exists():
            result['control'] = 'http'
    elif op == 'screen':
        if (root/'break-wire').exists():
            checkpoint.write_bytes(b'uncommitted')
            peer.shutdown(socket.SHUT_RDWR)
            time.sleep(30)
            break
        time.sleep(.12)
        result = {'rows':['.'*131]*64}
    elif op == 'shutdown':
        checkpoint.write_bytes(b'saved GX state')
    peer.sendall(json.dumps({'ok':True, 'result':result}).encode()+b'\\n')
    if op == 'shutdown': break
"""


class PrivateSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        engine = self.root / "fake"
        engine.write_text(FAKE)
        engine.chmod(0o700)
        rom = self.root / "synthetic.rom"
        rom.write_bytes(b"S" * 524288)
        digest = patch("emulator.ROM_SHA256", hashlib.sha256(rom.read_bytes()).hexdigest())
        digest.start()
        self.addCleanup(digest.stop)
        self.cfg = EmulatorConfig(engine, rom, self.root / "profile", private=True)
        self.s = EmulatorSession()
        self.addCleanup(self.stop)

    def until(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition(), f"{self.s.state}: {self.s.last_error}")

    def start(self, expected="running"):
        self.s.start(self.cfg)
        self.until(lambda: self.s.state == expected)

    def stop(self):
        self.s.stop()
        self.until(lambda: not self.s.active)

    def records(self):
        return [json.loads(line) for line in (self.root / "events").read_text().splitlines()]

    def test_lcd_is_polled_off_thread_with_only_one_read_outstanding(self):
        self.start()
        frames, heartbeat = [], []
        self.s.screenChanged.connect(frames.append)
        for _ in range(30):
            self.s.request_screen()
        QTimer.singleShot(0, lambda: heartbeat.append(True))
        self.until(lambda: heartbeat)
        self.assertFalse(frames)
        self.until(lambda: frames)
        self.assertEqual(frames[0], ["." * 131] * 64)
        self.assertEqual(self.records().count(["screen", None]), 1)

    def test_same_process_transfer_gates_and_releases_held_keys(self):
        self.start()
        endpoint = self.s.endpoint
        self.s.key_down("alpha")
        self.s.key_down("alpha")
        # The live test covers the actual fixed GX transfer setup sequence.
        with patch("emulator._transfer_keys", return_value=["3"]):
            self.assertFalse(self.s.prepare_connection("BIN"))
        self.assertFalse(self.s.keyboard_enabled)
        self.s.key_down("on")
        self.until(lambda: self.s.state == "running")
        self.assertTrue(self.s.prepare_connection("BIN"))
        self.assertFalse(self.s.keyboard_enabled)
        self.s.set_connected()
        self.s.key_down("on")
        self.s.set_disconnected()  # Acknowledged FINISH only.
        self.assertIs(self.s.endpoint, endpoint)
        self.assertTrue(self.s.keyboard_enabled)
        self.s.key_down("a")
        self.s.key_up("a")
        self.stop()
        keys = [row for row in self.records() if row[0] in ("keyDown", "keyUp")]
        self.assertEqual(keys, [["keyDown","alpha"], ["keyUp","alpha"], ["keyDown","3"], ["keyUp","3"],
                                ["keyDown","a"], ["keyUp","a"]])
        self.assertEqual(sum(row[0] == "startup" for row in self.records()), 1)

    def test_uncertain_transfer_stays_locked_until_explicit_return(self):
        self.start()
        self.s.connection_failed()
        self.s.key_down("on")
        self.assertEqual(self.s.state, "uncertain")
        self.assertFalse(self.s.keyboard_enabled)
        self.s.return_to_calculator()
        self.until(lambda: self.s.state == "disconnected")
        self.assertTrue(self.s.keyboard_enabled)
        self.assertEqual(self.records().count(["keyDown", "on"]), 1)

    def test_checkpoint_restore_preserves_input_and_guards_old_or_mismatched_metadata(self):
        self.start()
        self.stop()
        self.start()
        self.assertTrue(self.s.keyboard_enabled)
        self.assertIn(["startup", False, True], self.records())
        self.assertFalse(any(r[0] == "keyDown" for r in self.records()))
        self.stop()
        state = self.cfg.profile / SNAPSHOT
        state.write_bytes(b"different GX state")
        self.start("uncertain")
        self.assertFalse(self.s.keyboard_enabled)
        self.stop()
        (self.cfg.profile / CHECKPOINT_MODE).unlink()
        self.start("uncertain")
        self.assertFalse(self.s.keyboard_enabled)

    def test_broken_channel_preserves_previous_commit_and_recovery_candidate(self):
        self.start()
        self.stop()
        old = (self.cfg.profile / SNAPSHOT).read_bytes()
        self.start()
        (self.root / "break-wire").touch()
        self.s.request_screen()
        self.until(lambda: self.s.state == "error")
        self.assertIn("Private calculator control failed", self.s.last_error)
        self.assertEqual((self.cfg.profile / SNAPSHOT).read_bytes(), old)
        self.assertTrue(list(self.cfg.profile.glob(".session-*/calculator.state")))

    def test_rejects_engine_without_verified_private_status(self):
        (self.root / "bad-status").touch()
        self.start("error")
        self.assertIn("private HP48GX control interface", self.s.last_error)
        self.assertFalse(self.s.active)


if __name__ == "__main__":
    unittest.main()
