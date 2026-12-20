# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the physical-client transport on a disposable software terminal."""
from concurrent.futures import ThreadPoolExecutor
import errno
import fcntl
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import termios
import threading
import tty
import unittest
from unittest.mock import patch

from core import Issue, new_name
from transport import Kermit, TransferTimeout, UploadInterrupted, job


class SnapPhysicalTransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "1"}))
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.master, self.slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.addCleanup(os.close, self.slave)
        self.path = os.ttyname(self.slave)
        self.client = Kermit(self.path)
        self.enterContext(patch("transport.shutil.which", return_value=shutil.which("kermit") or "/usr/bin/kermit"))
        # Trust only this test's allocated node. All opens, termios and exclusive
        # ioctls still go through the normal Snap physical-client code.
        self.enterContext(patch("transport.PORT", re.compile(re.escape(self.path))))
        self.original = termios.tcgetattr(self.slave)

    def assert_released(self):
        self.assertEqual(termios.tcgetattr(self.slave), self.original)
        fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        terminal = os.fstat(self.slave)
        held = []
        for entry in os.listdir("/proc/self/fd"):
            try:
                st = os.fstat(int(entry))
            except OSError:
                continue  # listdir's own descriptor has closed.
            if os.path.samestat(st, terminal):
                held.append(int(entry))
        self.assertEqual(held, [self.slave])

    def test_serial_configuration_child_fd_and_restoration(self):
        attrs = termios.tcgetattr(self.slave)
        attrs[0] |= termios.IXON | termios.IXOFF
        attrs[1] |= termios.OPOST
        attrs[2] |= termios.CRTSCTS | termios.CSTOPB
        attrs[3] |= termios.ECHO | termios.ICANON
        attrs[4] = attrs[5] = termios.B19200
        termios.tcsetattr(self.slave, termios.TCSANOW, attrs)
        self.original = termios.tcgetattr(self.slave)

        for action, mode in (("list", "BIN"), ("get", "BIN"), ("send", "BIN"),
                             ("send", "ASC"), ("finish", "BIN")):
            with self.subTest(action=action, mode=mode):
                with patch("transport.os.open", wraps=os.open) as opening, \
                        self.client._job_script(action, "TESTOBJ", mode) as (script, descriptors):
                    flags = opening.call_args.args[1]
                    self.assertEqual(flags & os.O_ACCMODE, os.O_RDWR)
                    for flag in (os.O_CLOEXEC, os.O_NOCTTY, os.O_NONBLOCK, os.O_NOFOLLOW):
                        self.assertTrue(flags & flag)
                    fd, = descriptors
                    self.assertGreaterEqual(fd, 3)
                    self.assertNotEqual(fd, self.slave)
                    self.assertTrue(os.path.samestat(os.fstat(fd), os.fstat(self.slave)))
                    self.assertFalse(os.get_inheritable(fd))
                    self.assertTrue(os.get_blocking(fd))
                    actual = termios.tcgetattr(fd)
                    self.assertEqual(actual[4:6], [termios.B9600, termios.B9600])
                    self.assertEqual(actual[2] & termios.CSIZE, termios.CS8)
                    self.assertEqual(actual[2] & (termios.CLOCAL | termios.CREAD), termios.CLOCAL | termios.CREAD)
                    self.assertFalse(actual[2] & (termios.CSTOPB | termios.PARENB | termios.CRTSCTS))
                    self.assertFalse(actual[0] & (termios.IXON | termios.IXOFF | termios.IXANY | termios.ICRNL))
                    self.assertFalse(actual[1] & termios.OPOST)
                    self.assertFalse(actual[3] & (termios.ECHO | termios.ISIG | termios.ICANON))
                    self.assertEqual((actual[6][termios.VMIN], actual[6][termios.VTIME]), (1, 0))
                    expected = job(self.path, action, "TESTOBJ", mode).replace("set line " + self.path,
                                                                             f"set line {fd}")
                    self.assertEqual(script, expected)
                self.assert_released()

    @unittest.skipUnless(shutil.which("kermit"), "C-Kermit is required for the virtual serial round trip")
    def test_binary_upload_download_and_finish_with_two_kermit_processes(self):
        tty.setraw(self.slave)
        self.original = termios.tcgetattr(self.slave)
        commands = ["set exit warning off", "set modem type none", "set carrier-watch off",
                    f"set line {self.master}", "if fail exit 1", "set speed 9600", "set flow none",
                    "set parity none", "set block-check 3", "set prefixing all", "set receive pathnames off",
                    "set file names literal", "set transfer mode manual", "set file type binary",
                    "set send packet-length 80", "set window-size 1",
                    "server", "if fail exit 1", "exit 0"]
        server = subprocess.Popen(["kermit", "-Y", "-C", ",".join(commands)], cwd=self.scratch,
                                  pass_fds=(self.master,), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = threading.Timer(20, self.client.cancel_event.set)
        deadline.start()
        try:
            data = b"HPHP48-R" + bytes(range(256))
            execute = self.client._run
            def gx_peer(exe, action, script, payload, *, pass_fds):
                # C-Kermit's file server reports a host directory rather than a GX directory.
                if action == "list":
                    return b"{ HOME }\n"
                return execute(exe, action, script, payload, pass_fds=pass_fds)

            with patch.object(self.client, "_run", side_effect=gx_peer):
                self.client.send("TESTOBJ", data, expected_path="{ HOME }")
            self.assertEqual((self.scratch / "TESTOBJ").read_bytes(), data)
            self.assertEqual(self.client.get("TESTOBJ"), data)
            self.client.disconnect()
            output, _ = server.communicate(timeout=4)
            self.assertEqual(server.returncode, 0, output)
        finally:
            deadline.cancel()
            if server.poll() is None:
                server.kill()
            server.communicate()
        self.assert_released()

    def test_upload_keeps_exclusivity_between_overwrite_check_and_send(self):
        entered, resume = threading.Event(), threading.Event()
        jobs = []

        def run(exe, action, script, data, *, pass_fds):
            fd, = pass_fds
            self.assertTrue(os.path.samestat(os.fstat(fd), os.fstat(self.slave)))
            jobs.append(action)
            if action == "list":
                return b"{ HOME }\n"

        def pause_before_send(listing, name):
            result = new_name(listing, name)
            entered.set()
            self.assertTrue(resume.wait(3))
            return result

        other = Kermit(self.path)
        with patch.object(self.client, "_run", side_effect=run), patch("transport.new_name", pause_before_send), \
                ThreadPoolExecutor(max_workers=1) as pool:
            sending = pool.submit(self.client.send, "TESTOBJ", b"HPHP48-Rtest", expected_path="{ HOME }")
            try:
                self.assertTrue(entered.wait(3))
                with patch.object(other, "_run") as child, self.assertRaises(Issue):
                    other.listing()
                child.assert_not_called()
                with self.assertRaises(OSError) as busy:
                    with open(self.path, "rb", buffering=0):
                        self.fail("the physical job permitted a second open")
                self.assertEqual(busy.exception.errno, errno.EBUSY)
            finally:
                resume.set()
            sending.result(timeout=3)
        self.assertEqual(jobs, ["list", "send"])
        self.assert_released()

    def test_uucp_lock_before_or_during_open_blocks_child(self):
        lock = "LCK.." + Path(self.path).name
        for entries in (([lock],), ([], [lock])):
            with self.subTest(entries=entries), patch("transport.os.listdir", side_effect=entries), \
                    patch.object(self.client, "_run") as child, self.assertRaises(Issue):
                self.client.disconnect()
            child.assert_not_called()
            self.assert_released()

    def test_advisory_lock_holder_blocks_job_before_reconfiguration(self):
        fcntl.flock(self.slave, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with patch.object(self.client, "_run") as child, self.assertRaises(Issue):
                self.client._execute("list")
            child.assert_not_called()
            self.assertEqual(termios.tcgetattr(self.slave), self.original)
        finally:
            fcntl.flock(self.slave, fcntl.LOCK_UN)
        self.assert_released()

    def test_untrusted_path_symlink_regular_file_and_substituted_device_fail_closed(self):
        alias = self.scratch / "symlink"
        alias.symlink_to(self.path)
        regular = self.scratch / "ordinary"
        regular.touch()
        for target in (alias, regular):
            with self.subTest(target=target.name), patch("transport.PORT", re.compile(re.escape(str(target)))), \
                    patch("transport.subprocess.Popen") as spawn, self.assertRaises((Issue, OSError)):
                Kermit(str(target)).disconnect()
            spawn.assert_not_called()
        with patch("transport.os.open") as opening, self.assertRaises(Issue):
            Kermit("7").disconnect()
        opening.assert_not_called()

        other_master, other_slave = os.openpty()
        self.addCleanup(os.close, other_master)
        self.addCleanup(os.close, other_slave)
        replacement = os.dup(other_slave)
        with patch("transport.os.open", return_value=replacement), patch.object(self.client, "_run") as child, \
                self.assertRaises((Issue, OSError)):
            self.client.disconnect()
        child.assert_not_called()
        with self.assertRaises(OSError) as closed:
            os.fstat(replacement)
        self.assertEqual(closed.exception.errno, errno.EBADF)
        self.assert_released()

    def test_initialization_and_child_startup_failures_release_port(self):
        with patch("transport.termios.tcsetattr", side_effect=termios.error(errno.EIO, "test init failure")), \
                patch.object(self.client, "_run") as child, self.assertRaises((Issue, OSError, termios.error)):
            self.client.disconnect()
        child.assert_not_called()
        self.assert_released()
        with patch("transport.subprocess.Popen", side_effect=OSError("test child failure")), \
                self.assertRaisesRegex(OSError, "test child failure"):
            self.client.disconnect()
        self.assert_released()

    def test_restore_error_after_send_preserves_unknown_outcome_and_releases_lease(self):
        set_mode = termios.tcsetattr
        def fail_on_restore(fd, when, mode):
            if mode == self.original:
                raise termios.error(errno.EIO, "serial restore error")
            return set_mode(fd, when, mode)

        with patch("transport.termios.tcsetattr", side_effect=fail_on_restore), \
                patch.object(self.client, "_run", side_effect=[b"{ HOME }\n", None]) as run, \
                self.assertRaisesRegex(UploadInterrupted, "serial restore error"):
            self.client.send("TESTOBJ", b"HPHP48-Rtest", expected_path="{ HOME }")
        self.assertEqual([call.args[1] for call in run.call_args_list], ["list", "send"])
        set_mode(self.slave, termios.TCSANOW, self.original)
        self.assert_released()

    def test_cancellation_and_timeout_reap_child_and_release_port(self):
        popen = subprocess.Popen
        for cancel in (True, False):
            started = threading.Event()
            children = []
            def sleeper(args, **options):
                child = popen(["/bin/sleep", "20"], **options)
                children.append(child)
                started.set()
                return child

            with self.subTest(cancel=cancel), patch("transport.subprocess.Popen", side_effect=sleeper), \
                    patch("transport.time") as clock, ThreadPoolExecutor(max_workers=1) as pool:
                clock.monotonic.return_value = 0
                if not cancel:
                    clock.monotonic.side_effect = [0, 31]
                self.client.cancel_event.clear()
                task = pool.submit(self.client.listing)
                self.assertTrue(started.wait(3))
                if cancel:
                    self.client.cancel_event.set()
                with self.assertRaisesRegex(Issue if cancel else TransferTimeout, "canceled" if cancel else "timed out"):
                    task.result(timeout=4)
                self.assertIsNotNone(children[0].returncode)
                self.assert_released()

    def test_desktop_physical_client_keeps_pathname_and_original_terminal_settings(self):
        with patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "", "SNAP_NAME": "code"}):
            with Kermit(self.path)._job_script("list", "", "BIN") as (script, descriptors):
                self.assertEqual(descriptors, ())
                self.assertIn("set line " + self.path, script.splitlines())
                self.assertEqual(termios.tcgetattr(self.slave), self.original)
        self.assert_released()
