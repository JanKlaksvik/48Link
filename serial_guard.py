# SPDX-License-Identifier: GPL-3.0-only
"""Linux Snap serial lease. The Qt worker remains the direct Kermit parent.

Only the GUI owns the write end of the guardian's stdin. A second, private
channel registers each child before exec. It is never a source of commands
or of signals to numeric PIDs.
"""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import errno
import fcntl
import os
from pathlib import Path
import secrets
import select
import shutil
import signal
import struct
from subprocess import PIPE, Popen, TimeoutExpired
import sys
import tempfile
import termios

_current = ContextVar("serial_job", default=None)
_python = [sys.executable, "-P", "-S", "-B", str(Path(__file__).resolve())]
_PID = struct.Struct("=I")


def restore(fd, saved):
    termios.tcsetattr(fd, termios.TCSANOW, saved)
    if termios.tcgetattr(fd) != saved:
        raise OSError(errno.EIO, "Serial line settings did not read back correctly")


def _ready(fd, timeout=None):
    poll = select.poll()
    poll.register(fd, select.POLLIN)
    return bool(poll.poll(timeout))


def _exec(parent, request, reply, command):
    # This is a new, single-threaded interpreter, never a Qt preexec_fn.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "Cannot arm parent death notification")
    if os.getppid() != parent:
        return 1
    token = _PID.pack(os.getpid())
    os.write(request, token)
    if not _ready(reply, 3000) or os.read(reply, _PID.size) != token:
        return 1
    os.close(request)
    os.close(reply)
    if os.getppid() != parent:
        return 1
    os.execv(command[0], command)


def _watch(fd, request, reply, directory):
    saved = termios.tcgetattr(fd)
    poll = select.poll()
    poll.register(0, select.POLLIN)
    poll.register(request, select.POLLIN)
    child = None
    clean = None
    directory.mkdir(mode=0o700)
    try:
        os.write(1, b"R")
        while True:
            events = dict(poll.poll())
            if 0 in events:
                clean = os.read(0, 1) == b"D"
                break
            token = os.read(request, _PID.size)
            if not token:
                clean = os.read(0, 1) == b"D"
                break
            if child is not None:
                if not _ready(child, 0):
                    raise OSError(errno.EBUSY, "Previous client still active")
                os.close(child)
                child = None
            try:
                child = os.pidfd_open(_PID.unpack(token)[0])
            except ProcessLookupError:
                # Exited before registration, so there can have been no exec.
                continue
            if _ready(0, 0):
                clean = os.read(0, 1) == b"D"
                break
            try:
                os.write(reply, token)
            except BrokenPipeError:
                # Both the GUI and the launcher closed their reply descriptors.
                clean = os.read(0, 1) == b"D"
                break
    finally:
        # Parent death sends SIGKILL in the kernel. Wait for actual exit,
        # including when a client was blocked writing its output.
        if child is not None:
            _ready(child)
            os.close(child)
        try:
            if clean is False:
                restore(fd, saved)
        finally:
            try:
                shutil.rmtree(directory)
            finally:
                try:
                    if clean is False:
                        fcntl.ioctl(fd, termios.TIOCNXCL)
                finally:
                    os.close(fd)
    return 0


class Lease:
    def __init__(self, fd):
        self.fd = fd
        self.directory = Path(tempfile.gettempdir()) / ("48link-" + secrets.token_hex(16))
        self.restored = False

    def check(self):
        if self.guard.poll() is not None:
            raise OSError(errno.EIO, "Serial line supervisor stopped")

    def restore(self, saved):
        restore(self.fd, saved)
        self.restored = True

    def command(self, argv):
        self.check()
        return [*_python, "exec", str(os.getpid()), str(self.request), str(self.reply), *argv]


def current(descriptors):
    lease = _current.get()
    return lease if lease and descriptors == (lease.fd,) else None


def _pipe(readers, writers):
    # Avoid collisions with stdio in a desktop process launched without it.
    with ExitStack() as originals:
        r, w = os.pipe()
        originals.callback(os.close, r)
        originals.callback(os.close, w)
        read_end = fcntl.fcntl(r, fcntl.F_DUPFD_CLOEXEC, 3)
        readers.callback(os.close, read_end)
        write_end = fcntl.fcntl(w, fcntl.F_DUPFD_CLOEXEC, 3)
        writers.callback(os.close, write_end)
        return read_end, write_end


@contextmanager
def supervise(fd):
    lease = Lease(fd)
    with ExitStack() as stack:
        with ExitStack() as inherited:
            reader, lease.request = _pipe(inherited, stack)
            lease.reply, writer = _pipe(stack, inherited)
            proc = lease.guard = Popen(
                [*_python, "watch", str(fd), str(reader), str(writer), str(lease.directory)],
                pass_fds=(fd, reader, writer), stdin=PIPE, stdout=PIPE, bufsize=0,
            )
        started = False
        try:
            if not _ready(proc.stdout, 3000) or proc.stdout.read(1) != b"R":
                raise OSError(errno.EIO, "Could not start serial line supervisor")
            started = True
            token = _current.set(lease)
            try:
                yield lease
            finally:
                _current.reset(token)
        finally:
            try:
                if lease.restored:
                    proc.stdin.write(b"D")
            finally:
                proc.stdin.close()
                proc.stdout.close()
                try:
                    proc.wait(timeout=2)
                except TimeoutExpired:
                    # No active client remains on a normal unwind.
                    proc.kill()
                    proc.wait()
                if proc.returncode:
                    if (started or proc.returncode < 0) and lease.directory.exists():
                        shutil.rmtree(lease.directory)
                    raise OSError(errno.EIO, "Serial line supervisor failed")


if __name__ == "__main__":
    if sys.argv[1] == "watch":
        sys.exit(_watch(*map(int, sys.argv[2:5]), Path(sys.argv[5])))
    if sys.argv[1] == "exec":
        sys.exit(_exec(*map(int, sys.argv[2:5]), sys.argv[5:]))
    sys.exit(2)
