# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the production Kermit runner against controlled faults in disposable guests."""
import os
from pathlib import Path
import select
import signal
import tempfile
import threading
import time
from unittest.mock import patch

from core import Issue


def verify_partial_get(link, name, reference):
    """Cancel after observing received bytes; stop the clone without saving afterward."""
    if len(reference) < 16384:
        raise ValueError("Use a known binary object of at least 16 KiB")
    with tempfile.TemporaryDirectory(prefix="48link-cancel-trial-") as scratch:
        private = Path(scratch)
        observed = []
        done = threading.Event()

        def watch():
            deadline = time.monotonic() + 60
            while not done.wait(0.01) and time.monotonic() < deadline:
                for path in private.glob("48link-*/result.dat"):
                    try:
                        size = path.stat().st_size
                        if not 64 <= size < len(reference) - 4096:
                            continue
                        with path.open("rb") as partial:
                            prefix = partial.read(64)
                    except FileNotFoundError:
                        continue
                    if prefix == reference[:64]:
                        observed.append(size)
                        link.cancel_event.set()
                        return
            # Release a blocked GET even if this client never exposed partial data.
            link.cancel_event.set()

        monitor = threading.Thread(target=watch)
        # The runner allocates its own job directory. Isolate it for this one
        # job so the monitor never reads another client’s temporary files.
        with patch.object(tempfile, "tempdir", scratch), patch.object(link, "observe_partial", True):
            monitor.start()
            try:
                link.get(name)
            except Issue as exc:
                if "operation was canceled" not in str(exc).lower():
                    raise
            else:
                raise AssertionError("Expected cancellation of a partially received object")
            finally:
                done.set()
                monitor.join()
                link.cancel_event.clear()
        if not observed:
            raise AssertionError("No partial destination was observed before cancellation")
        if any(private.iterdir()):
            raise AssertionError("A canceled job left partial files in the private spool")
        return {"partial_get_bytes_observed": observed[0], "complete_get_bytes": len(reference)}


def _drain(fd):
    """Discard bytes queued on one end while the disposable guest is stopped."""
    while select.select([fd], [], [], 0)[0]:
        os.read(fd, 8192)


def verify_interruptions(link, emulator, existing_name):
    """Cancel a pending GET, time out a LIST, resume the same guest, and re-list.

    Call with the disposable emulator in SERVER mode and no transfer in flight.
    Suspended guest execution makes the fault deterministic. The peer cannot
    consume a packet from either interrupted request.
    """
    before = link.listing()
    if before.unknown or existing_name not in {entry.name for entry in before.items}:
        raise RuntimeError("Select an existing variable in a fully readable directory")
    if emulator.poll() is not None:
        raise RuntimeError("The trial emulator exited before the fault tests")
    master, slave = link.endpoint.master, link.endpoint.slave
    emulator.send_signal(signal.SIGSTOP)
    try:
        _, status = os.waitpid(emulator.pid, os.WUNTRACED)
        if not os.WIFSTOPPED(status):
            raise RuntimeError("The emulator did not pause for the fault tests")
        _drain(master)
        _drain(slave)
        wire_seen = threading.Event()

        def cancel_on_first_packet():
            if select.select([master], [], [], 5)[0]:
                wire_seen.set()
            # Also release the GET if C-Kermit failed to write within 5 s.
            link.cancel_event.set()

        cancel = threading.Thread(target=cancel_on_first_packet)
        start = time.monotonic()
        cancel.start()
        try:
            link.get(existing_name)
        except Issue as exc:
            if "operation was canceled" not in str(exc).lower():
                raise
        else:
            raise AssertionError("The interrupted GET unexpectedly succeeded")
        finally:
            cancel.join()
            link.cancel_event.clear()
        cancel_seconds = time.monotonic() - start
        if not wire_seen.is_set():
            raise AssertionError("Cancellation was not observed during a live wire request")
        _drain(master)
        _drain(slave)
        start = time.monotonic()
        try:
            link.listing()
        except Issue as exc:
            if "operation timed out" not in str(exc).lower():
                raise
        else:
            raise AssertionError("The unresponsive LIST unexpectedly succeeded")
        timeout_seconds = time.monotonic() - start
        if timeout_seconds < 30 or not select.select([master], [], [], 0)[0]:
            raise AssertionError("LIST did not reach the normal transport timeout on the wire")
    finally:
        try:
            _drain(master)
            _drain(slave)
        finally:
            if emulator.poll() is None:
                emulator.send_signal(signal.SIGCONT)
    if emulator.poll() is not None or link.listing() != before:
        raise AssertionError("Directory or emulator session changed after the interrupted jobs")
    return {"cancelled_get_seconds": round(cancel_seconds, 3),
            "timed_out_list_seconds": round(timeout_seconds, 3)}
