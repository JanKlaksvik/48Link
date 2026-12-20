# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise emulator PTY identity, Kermit safeguards and backup separation."""
from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
from pathlib import Path
import select
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
import termios
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import Demo, Issue, Listing, backup, backup_destination, new_name, rpl
from transport import EmulatorKermit, Kermit, PrivatePTY, TransferTimeout, job


FIXTURE = Path(__file__).parent / "tests" / "fixtures" / "saturnus" / "48gx-dir-sub.txt"
BINARY = b"HPHP48-R\x00\x01\x02"


class EmulatorTransportTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = PrivatePTY()
        self.addCleanup(self.endpoint.close)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.client = EmulatorKermit(self.endpoint, self.root / "profiles" / "default")
        self.listing = FIXTURE.read_bytes()

    def test_endpoint_is_private_raw_and_bidirectional(self):
        path = self.endpoint.device_path()
        node = os.lstat(path)
        self.assertEqual(node.st_uid, os.getuid())
        self.assertEqual(stat.S_IMODE(node.st_mode), 0o600)
        self.assertTrue(stat.S_ISCHR(node.st_mode))
        self.assertFalse(termios.tcgetattr(self.endpoint.slave)[3] & (termios.ICANON | termios.ECHO))
        for writer, reader in ((self.endpoint.master, self.endpoint.slave),
                               (self.endpoint.slave, self.endpoint.master)):
            wire = b"\x00\x03\n\r\xff"
            os.write(writer, wire)
            self.assertTrue(select.select([reader], [], [], 1)[0])
            self.assertEqual(os.read(reader, len(wire)), wire)
        with self.assertRaises(Issue):
            job(path, "list")

    def test_endpoint_rejects_changed_permissions_and_foreign_nodes(self):
        os.fchmod(self.endpoint.slave, 0o620)
        with self.assertRaises(Issue):
            self.endpoint.device_path()
        os.fchmod(self.endpoint.slave, 0o600)
        with PrivatePTY() as other:
            with patch("transport.os.ttyname", return_value=other.device_path()):
                with self.assertRaises(Issue):
                    self.endpoint.device_path()

    def test_ending_session_cancels_and_never_reuses_an_inflight_port(self):
        with self.endpoint.job_port() as path:
            self.endpoint.close()
            self.endpoint.close()
            self.assertTrue(self.client.cancel_event.is_set())
            with PrivatePTY() as replacement:
                self.assertNotEqual(path, replacement.device_path())
        self.client.cancel_event.clear()  # A stale worker still cannot use the released PTY.
        with patch("transport.shutil.which", return_value="/usr/bin/kermit"):
            with patch.object(self.client, "_run") as run:
                with self.assertRaises(Issue):
                    self.client.listing()
                run.assert_not_called()

    def test_session_loss_cancels_and_reaps_inflight_kermit(self):
        sleeper = self.root / "silent-kermit"
        sleeper.write_text("#!/bin/sh\nexec /usr/bin/sleep 60\n", encoding="ascii")
        sleeper.chmod(0o700)
        started = threading.Event()
        children = []
        popen = subprocess.Popen

        def launch(*args, **kwargs):
            proc = popen(*args, **kwargs)
            children.append(proc)
            started.set()
            return proc

        with patch("transport.shutil.which", return_value=str(sleeper)):
            with patch("transport.subprocess.Popen", side_effect=launch), ThreadPoolExecutor(max_workers=1) as pool:
                operation = pool.submit(self.client.listing)
                self.assertTrue(started.wait(3))
                self.endpoint.close()
                with self.assertRaisesRegex(Issue, "operation was canceled"):
                    operation.result(timeout=3)
        self.assertIsNotNone(children[0].returncode)

    def test_packet_cap_for_emulator_send_only_and_existing_kermit_settings(self):
        with patch("transport.shutil.which", return_value="/usr/bin/kermit"):
            for payload, kind in ((BINARY, "binary"), (rpl("42"), "text")):
                with self.subTest(kind=kind), patch.object(self.client, "_run",
                                                          side_effect=[self.listing, None, payload, None]) as run:
                    self.client.send("NEWOBJ", payload)
                    self.assertEqual(self.client.get("NEWOBJ"), payload)
                    self.client.disconnect()
                    scripts = {entry.args[1]: entry.args[2].splitlines() for entry in run.call_args_list}
                    for action, script in scripts.items():
                        self.assertIn("set line " + self.endpoint.device_path(), script)
                        self.assertIn("set speed 9600", script)
                        self.assertIn("set block-check 3", script)
                        self.assertIn("set prefixing all", script)
                        tuning = ("set window-size ", "set retry ", "set send pause ", "set send packet-length ")
                        self.assertEqual([line for line in script if line.startswith(tuning)],
                                         ["set send packet-length 80"] if action == "send" else [])
                        self.assertNotIn("set take error off", script)
                        self.assertNotIn("statistics /brief", script)
                    self.assertIn("set file type " + kind, scripts["send"])
                    self.assertIn("set file type binary", scripts["get"])
                    self.assertIn("finish", scripts["finish"])

    def test_emulator_send_refuses_existing_reserved_and_ambiguous_names(self):
        with patch("transport.shutil.which", return_value="/usr/bin/kermit"):
            for name, directory in (("z", self.listing), ("HOME", self.listing),
                                    ("NEWOBJ", self.listing + b"unknown row\r\n")):
                with self.subTest(name=name), patch.object(self.client, "_run", return_value=directory) as run:
                    with self.assertRaises(Issue):
                        self.client.send(name, BINARY)
                    self.assertEqual([c.args[1] for c in run.call_args_list], ["list"])

    def test_backup_paths_and_manifests_identify_target_and_profile(self):
        other = EmulatorKermit(self.endpoint, self.root / "other" / "default")
        emulator_archives = []
        for client in (self.client, other):
            with patch.object(client, "_execute", side_effect=[self.listing, BINARY, self.listing]):
                archive = backup(client, self.root)
            self.assertEqual(archive.parent, backup_destination(client, self.root))
            self.assertEqual(archive.parent.parent, self.root / "emulator-backups")
            self.assertTrue(archive.name.startswith("EMU_"))
            with ZipFile(archive) as content:
                manifest = json.loads(content.read("manifest.json"))
                self.assertEqual(manifest["target"], "emulator")
                self.assertEqual(manifest["engine"], "Saturnus")
                self.assertEqual(manifest["profile"], "default")
                self.assertEqual(manifest["profile_id"], archive.parent.name)
                self.assertEqual(content.read("objects/Z.hp"), BINARY)
            emulator_archives.append(archive)
        self.assertNotEqual(emulator_archives[0].parent, emulator_archives[1].parent)
        physical = Kermit("/dev/ttyUSB0")
        with patch.object(physical, "_execute", side_effect=[self.listing, BINARY, self.listing]):
            physical_archive = backup(physical, self.root)
        for archive, prefix in ((physical_archive, "GX_"), (backup(Demo(), self.root), "DEMO_")):
            self.assertEqual(archive.parent, self.root)
            self.assertTrue(archive.name.startswith(prefix))
            with ZipFile(archive) as content:
                manifest = json.loads(content.read("manifest.json"))
                self.assertEqual(manifest["format"], "GXLink 1")
                self.assertNotIn("target", manifest)
                self.assertNotIn("profile_id", manifest)

    def test_emulator_backup_refuses_symlink_destination_and_ascii_snapshots(self):
        (self.root / "emulator-backups").symlink_to(self.root, target_is_directory=True)
        with patch.object(self.client, "_execute", side_effect=[self.listing]):
            with self.assertRaises(Issue):
                backup(self.client, self.root)
        (self.root / "emulator-backups").unlink()
        with patch.object(self.client, "_execute", side_effect=[self.listing, rpl("42")]):
            with self.assertRaises(Issue):
                backup(self.client, self.root)
        self.assertEqual(list(self.root.rglob("*.zip")), [])


class SnapEmulatorTransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "1"}))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.endpoint = self.enterContext(PrivatePTY())
        self.client = EmulatorKermit(self.endpoint, self.root)
        self.slave_stat = os.fstat(self.endpoint.slave)
        self.loaned_fds = []
        self.children = []
        self.popen = subprocess.Popen

    def check_inherited_line(self, options):
        fd, = options["pass_fds"]
        self.assertGreaterEqual(fd, 3)
        self.assertNotIn(fd, (self.endpoint.slave, self.endpoint.master))
        self.assertFalse(os.get_inheritable(fd))
        self.assertTrue(os.path.samestat(os.fstat(fd), os.fstat(self.endpoint.slave)))
        script = (Path(options["cwd"]) / "job.ksc").read_text().splitlines()
        self.assertEqual([line for line in script if line.startswith("set line ")], [f"set line {fd}"])
        self.loaned_fds.append(fd)

    def track_launch(self, args, **options):
        self.check_inherited_line(options)
        child = self.popen(args, **options)
        self.children.append(child)
        return child

    def check_release(self):
        self.assertTrue(self.loaned_fds)
        for fd in self.loaned_fds:
            with self.assertRaises(OSError) as error:
                os.fstat(fd)
            self.assertEqual(error.exception.errno, errno.EBADF)
        for child in self.children:
            self.assertIsNotNone(child.returncode)
        live_slaves = []
        for fd in os.listdir("/proc/self/fd"):
            try:
                held = os.fstat(int(fd))
            except OSError:
                continue  # listdir's own descriptor has already closed.
            if os.path.samestat(held, self.slave_stat):
                live_slaves.append(int(fd))
        self.assertEqual(live_slaves, [] if self.endpoint.slave < 0 else [self.endpoint.slave])

    @unittest.skipUnless(shutil.which("kermit"), "C-Kermit is required for the private PTY round trip")
    def test_real_kermit_binary_round_trip_and_disconnect(self):
        # The master hosts a C-Kermit file server in an empty temporary directory.
        # Only its directory reply differs from a GX, so supply that preflight fixture.
        master = self.endpoint.master
        commands = ["set exit warning off", "set modem type none", "set carrier-watch off",
                    f"set line {master}", "if fail exit 1", "set speed 9600", "set flow none",
                    "set parity none", "set block-check 3", "set prefixing all",
                    "set receive pathnames off", "set file names literal", "set transfer mode manual",
                    "set file type binary", "server", "if fail exit 1", "exit 0"]
        data = b"HPHP48-R" + (bytes(range(256)) * 4)[:1016]
        server = self.popen(["kermit", "-Y", "-C", ",".join(commands)], pass_fds=(master,), cwd=self.root,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = threading.Timer(15, self.client.cancel_event.set)
        deadline.start()
        try:
            with patch("transport.subprocess.Popen", side_effect=self.track_launch), \
                    patch.object(self.client, "listing", return_value=Listing((), "{ HOME }")):
                self.client.send("TESTOBJ", data, expected_path="{ HOME }")
                self.assertEqual((self.root / "TESTOBJ").read_bytes(), data)
                self.assertEqual(self.client.get("TESTOBJ"), data)
                self.client.disconnect()
            log, _ = server.communicate(timeout=3)
            self.assertEqual(server.returncode, 0, log)
        finally:
            deadline.cancel()
            if server.poll() is None:
                server.kill()
            server.communicate()
        self.assertEqual(len(self.children), 3)
        self.check_release()

    def test_competing_client_cannot_enter_between_preflight_and_send(self):
        other = EmulatorKermit(self.endpoint, self.root)
        checked, proceed = threading.Event(), threading.Event()

        def check_name(listing, name):
            result = new_name(listing, name)
            checked.set()
            self.assertTrue(proceed.wait(3))
            return result

        with ThreadPoolExecutor(max_workers=1) as pool, \
                patch.object(self.client, "listing", return_value=Listing((), "{ HOME }")), \
                patch("transport.new_name", side_effect=check_name), \
                patch("transport.shutil.which", return_value="/usr/bin/kermit"), \
                patch.object(self.client, "_run") as send, patch.object(other, "_run") as finish:
            upload = pool.submit(self.client.send, "TESTOBJ", BINARY)
            try:
                self.assertTrue(checked.wait(3))
                with self.assertRaises(Issue):
                    other.disconnect()
                finish.assert_not_called()
            finally:
                proceed.set()
            upload.result(timeout=3)
            send.assert_called_once()
            other.disconnect()
            finish.assert_called_once()

    def test_nested_job_on_same_thread_cannot_borrow_second_descriptor(self):
        with self.endpoint.job_port() as first, patch("transport.shutil.which", return_value="/usr/bin/kermit"), \
                patch("transport.subprocess.Popen") as launch:
            self.loaned_fds.append(first)
            with self.assertRaises(Issue):
                self.client.disconnect()
            launch.assert_not_called()
            self.assertTrue(os.path.samestat(os.fstat(first), self.slave_stat))
        self.check_release()

    def silent_kermit(self):
        sleeper = self.root / "silent-kermit"
        sleeper.write_text("#!/bin/sh\ntrap '' TERM\nexec /usr/bin/sleep 12\n")
        sleeper.chmod(0o700)
        self.enterContext(patch("transport.shutil.which", return_value=str(sleeper)))

    def test_session_close_cancels_inflight_child_and_closes_its_descriptor(self):
        self.silent_kermit()
        competitor = EmulatorKermit(self.endpoint, self.root)
        started = threading.Event()

        def launch(*args, **options):
            child = self.track_launch(*args, **options)
            started.set()
            return child

        with patch("transport.subprocess.Popen", side_effect=launch), ThreadPoolExecutor(max_workers=1) as pool:
            listing = pool.submit(self.client.listing)
            try:
                self.assertTrue(started.wait(3))
                with patch.object(competitor, "_run") as run, self.assertRaises(Issue):
                    competitor.disconnect()
                run.assert_not_called()
                with PrivatePTY() as separate:
                    independent = EmulatorKermit(separate, self.root / "another-profile")
                    with patch.object(independent, "_run") as run:
                        independent.disconnect()
                        run.assert_called_once()
            finally:
                self.endpoint.close()
            with self.assertRaisesRegex(Issue, "canceled"):
                listing.result(timeout=4)
        self.check_release()
        self.client.cancel_event.clear()
        with patch("transport.subprocess.Popen") as launch:
            with self.assertRaises(Issue):
                self.client.disconnect()
            launch.assert_not_called()

    def test_timeout_reaps_child_and_releases_session_for_next_job(self):
        self.silent_kermit()
        with patch("transport.subprocess.Popen", side_effect=self.track_launch), patch("transport.time") as clock:
            clock.monotonic.side_effect = [100, 131]
            with self.assertRaises(TransferTimeout):
                self.client.listing()
        self.check_release()
        with patch.object(self.client, "_run") as run:
            self.client.disconnect()
            run.assert_called_once()

    def test_startup_failure_releases_descriptor_and_session(self):
        def fail_launch(args, **options):
            self.check_inherited_line(options)
            raise OSError("could not start child")

        with patch("transport.shutil.which", return_value="/usr/bin/kermit"), \
                patch("transport.subprocess.Popen", side_effect=fail_launch):
            for _ in range(3):
                with self.assertRaisesRegex(OSError, "could not start child"):
                    self.client.disconnect()
                self.check_release()
        self.assertEqual(len(self.loaned_fds), 3)

    def test_snap_physical_client_rejects_emulator_device_and_numeric_line(self):
        with patch("transport.shutil.which", return_value="/usr/bin/kermit"), \
                patch("transport.subprocess.Popen") as launch:
            for target in (self.endpoint.device_path(), str(self.endpoint.slave)):
                with self.subTest(target=target), self.assertRaises(Issue):
                    Kermit(target).disconnect()
            launch.assert_not_called()

    def test_snap_slave_rejects_independent_pathname_open(self):
        with self.assertRaises(OSError) as error:
            with open(self.endpoint.device_path(), "rb", buffering=0):
                self.fail("the exclusive emulator slave accepted a second open")
        self.assertEqual(error.exception.errno, errno.EBUSY)

    def test_other_snap_environment_keeps_emulator_pathname_transport(self):
        with patch.dict(os.environ, {"SNAP_NAME": "code", "LINK48_SNAP_RUNTIME": ""}):
            with PrivatePTY() as desktop_endpoint:
                client = EmulatorKermit(desktop_endpoint, self.root)

                def check_path(args, **options):
                    script = (Path(options["cwd"]) / "job.ksc").read_text().splitlines()
                    self.assertIn("set line " + desktop_endpoint.device_path(), script)
                    self.assertFalse(options.get("pass_fds"))
                    raise OSError("test launch")

                self.enterContext(patch("transport.shutil.which", return_value="/usr/bin/kermit"))
                self.enterContext(patch("transport.subprocess.Popen", side_effect=check_path))
                with self.assertRaisesRegex(OSError, "test launch"):
                    client.disconnect()
