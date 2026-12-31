# SPDX-License-Identifier: GPL-3.0-only
"""Linux regression using only a private PTY. No hardware or package tools."""
from contextlib import ExitStack
import errno
import fcntl
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

import transport


def worker(node, program):
    assert os.isatty(0) and os.ttyname(0) == node and node.startswith("/dev/pts/")
    os.close(0)
    with patch.dict(os.environ, LINK48_SNAP_RUNTIME="1"), \
            patch.object(transport, "PORT", re.compile(re.escape(node))), \
            patch.object(transport.shutil, "which", return_value=program):
        transport.Kermit(node).disconnect()


class GuardTests(unittest.TestCase):
    def test_failed_readback_is_an_error(self):
        from serial_guard import restore
        with patch("termios.tcsetattr"), patch("termios.tcgetattr", return_value=[1]):
            with self.assertRaisesRegex(OSError, "read back"):
                restore(42, [2])

    def test_parent_death_with_full_output(self):
        self.check_death(True)

    def test_parent_death_while_sender_waits_without_further_input(self):
        self.check_death(False)

    def check_death(self, flood):
        with ExitStack() as stack:
            master, slave = os.openpty()
            stack.callback(os.close, master)
            stack.callback(os.close, slave)
            node = os.ttyname(slave)
            settings = termios.tcgetattr(slave)
            settings[4] = settings[5] = termios.B19200
            termios.tcsetattr(slave, termios.TCSANOW, settings)
            original = termios.tcgetattr(slave)
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            fake = root / "waiter"
            fake.write_text(
                "#!" + sys.executable + "\n"
                "import os, time\n"
                "fd = int(next(row.split()[-1] for row in open('job.ksc') if row.startswith('set line ')))\n"
                "os.write(fd, str(os.getpid()).encode() + b'!')\n"
                "if os.environ['FLOOD'] == '1':\n"
                "    for i in range(1024): os.write(1, b'x'*4096)\n"
                "time.sleep(6)\n"
                "os.write(fd, b'late')\n"
            )
            fake.chmod(0o700)
            owner = stack.enter_context(subprocess.Popen(
                [sys.executable, "-B", __file__, node, str(fake)], stdin=slave,
                env={**os.environ, "TMPDIR": str(root), "FLOOD": str(int(flood))}))
            try:
                self.assertTrue(select.select([master], [], [], 4)[0])
                message = os.read(master, 80)
                self.assertRegex(message, rb"^\d+!$")
                child = os.pidfd_open(int(message[:-1]))
                stack.callback(os.close, child)
                flags = os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK
                try:
                    with self.assertRaises(OSError) as err:
                        os.close(os.open(node, flags))
                    self.assertEqual(err.exception.errno, errno.EBUSY)
                    if flood:
                        # Stop just this owner, so the sender fills its output pipe.
                        owner.send_signal(signal.SIGSTOP)
                        time.sleep(.08)
                    owner.kill()
                    self.assertEqual(owner.wait(2), -signal.SIGKILL)
                    self.assertTrue(select.select([child], [], [], 1)[0], "sender still active")
                    end = time.monotonic() + 1
                    while True:
                        try:
                            fd = os.open(node, flags)
                            try:
                                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            except OSError:
                                os.close(fd)
                                raise
                        except OSError as error:
                            if error.errno not in (errno.EBUSY, errno.EAGAIN) or time.monotonic() >= end:
                                raise
                            time.sleep(.01)
                        else:
                            stack.callback(os.close, fd)
                            break
                    self.assertEqual(termios.tcgetattr(fd), original)
                    self.assertFalse(list(root.glob("48link-*")))
                finally:
                    if not select.select([child], [], [], 0)[0]:
                        signal.pidfd_send_signal(child, signal.SIGKILL)
                        select.select([child], [], [], 2)
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(2)


if __name__ == "__main__":
    worker(*sys.argv[1:])
