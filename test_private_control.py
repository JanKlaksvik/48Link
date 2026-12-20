# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Listener-free host protocol tests use only socket pairs and synthetic frames."""
import json
import os
import socket
import subprocess
import sys
import threading
import unittest

from tools.saturnus.private_control import ControlError, MAX_REPLY, PrivateControl


class PrivateControlTests(unittest.TestCase):
    def setUp(self):
        parent, self.child = socket.socketpair()
        self.client = PrivateControl(parent)
        self.addCleanup(self.child.close)
        self.addCleanup(self.client.close)
        self.requests = []

    def responses(self, frames):
        def reply():
            with self.child.makefile("rb") as stream:
                for frame in frames:
                    self.requests.append(json.loads(stream.readline()))
                    self.child.sendall(frame)
        worker = threading.Thread(target=reply)
        worker.start()
        def finish():
            worker.join(2)
            self.assertFalse(worker.is_alive())
        self.addCleanup(finish)

    def test_state_lcd_physical_keys_and_shutdown(self):
        rows = ["." * 130 + "#"] * 64
        values = [{"running": True}, {"rows": rows}, None, None, None]
        self.responses([(json.dumps({"ok": True, "result": value}) + "\n").encode()
                        for value in values])
        self.assertTrue(self.client.status()["running"])
        self.assertEqual(self.client.screen(), rows)
        self.client.key_down("rightshift")
        self.client.key_up("rightshift")
        self.client.shutdown()
        self.assertEqual(self.requests, [{"op": "status"}, {"op": "screen"},
                                         {"op": "keyDown", "key": "rightshift"},
                                         {"op": "keyUp", "key": "rightshift"}, {"op": "shutdown"}])
        self.assertEqual(self.child.recv(1), b"")

    def test_rejected_command_keeps_session_usable(self):
        self.responses([b'{"ok":false,"error":"Unknown key"}\n', b'{"ok":true,"result":{"running":true}}\n'])
        with self.assertRaisesRegex(ControlError, "Unknown key"):
            self.client.key_down("unknown")
        self.assertTrue(self.client.status()["running"])

    def test_invalid_display_fails_closed(self):
        self.responses([b'{"ok":true,"result":{"rows":["x"]}}\n'])
        with self.assertRaisesRegex(ControlError, "131 x 64"):
            self.client.screen()
        self.assertEqual(self.child.recv(1), b"")

    def test_oversized_reply_fails_closed(self):
        self.responses([b"A" * MAX_REPLY])
        with self.assertRaisesRegex(ControlError, "Oversized"):
            self.client.status()
        self.assertEqual(self.child.recv(1), b"")

    def test_timeout_does_not_replay_keystroke(self):
        parent, child = socket.socketpair()
        with child, PrivateControl(parent, timeout=0.05) as client:
            with self.assertRaises(ControlError):
                client.key_down("enter")
            with child.makefile("rb") as stream:
                self.assertEqual(json.loads(stream.readline()), {"op": "keyDown", "key": "enter"})
                self.assertEqual(stream.read(), b"")

    def test_unexpected_eof_during_partial_reply(self):
        self.child.sendall(b'{"ok":')
        self.child.shutdown(socket.SHUT_WR)
        with self.assertRaisesRegex(ControlError, "closed"):
            self.client.status()

    def test_invalid_socket_and_incomplete_or_ambiguous_frames(self):
        first, second = socket.socketpair(type=socket.SOCK_DGRAM)
        with first, second:
            with self.assertRaises(ValueError):
                PrivateControl(first)
        for data in (b'{}\n', b'{"ok":true}\n', b'{"ok":true,"result":{}}\n{}\n'):
            with self.subTest(data=data):
                parent, child = socket.socketpair()
                with child, PrivateControl(parent) as client:
                    child.sendall(data)
                    with self.assertRaises(ControlError):
                        client.status()

    def test_sibling_with_no_passed_fds_has_no_endpoint(self):
        # This child is given both inode labels and descriptor numbers. It has
        # no inherited open descriptor, and procfs cannot reopen a socket.
        parent, child = socket.socketpair()
        with parent, child:
            endpoints = [fd.fileno() for fd in (parent, child)]
            self.assertTrue(all(not os.get_inheritable(fd) for fd in endpoints))
            self.assertTrue(all(not sock.getsockname() and not sock.getpeername() for sock in (parent, child)))
            probe = """
import os, sys
fds = sys.argv[1:]
holder = os.getppid()
labels = sys.argv[3:]
fds = fds[:2]
inherited = []
for name in os.listdir("/proc/self/fd"):
    try:
        inherited.append(os.readlink("/proc/self/fd/" + name))
    except FileNotFoundError:
        pass
assert set(labels).isdisjoint(inherited)
for fd in fds:
    try:
        duplicate = os.open(f"/proc/{holder}/fd/{fd}", os.O_RDWR)
    except OSError:
        continue
    os.close(duplicate)
    sys.exit("Unexpected socket reopen")
"""
            subprocess.run([sys.executable, "-B", "-c", probe, *map(str, endpoints),
                            *(os.readlink(f"/proc/self/fd/{fd}") for fd in endpoints)], check=True,
                           close_fds=False, timeout=3)


if __name__ == "__main__":
    unittest.main()
