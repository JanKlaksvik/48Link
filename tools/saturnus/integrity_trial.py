# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Verify read-back and recovery with real GX directory, data packets and ACKs on private PTYs."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import sys
import tempfile
from threading import Event, Thread
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import Issue, read_small, rpl
from integrity import UploadInterrupted, inspect_upload, send_object
from private_control_trial import references, session
from transport import EmulatorKermit, PrivatePTY


@contextmanager
def interrupt_ack(real_link, profile, threshold):
    """Withhold an actual GX ACK during SEND, then cancel that C-Kermit operation.

    A test-only relay sits between C-Kermit and the original private emulator
    PTY. Only frames inside the file upload are counted (REMOTE DIRECTORY
    also transfers D packets). No name, content or directory result is forged.
    """
    stop = Event()
    state = {"upload": False, "acks": 0, "fault": None}
    with PrivatePTY() as host:
        client = EmulatorKermit(host, profile)
        def relay():
            buffers = {host.master: bytearray(), real_link.endpoint.slave: bytearray()}
            peer = {host.master: real_link.endpoint.slave, real_link.endpoint.slave: host.master}
            packet = None
            while not stop.is_set():
                for fd in select.select(list(buffers), [], [], 0.05)[0]:
                    buf = buffers[fd]
                    buf.extend(os.read(fd, 4096))
                    while b"\r" in buf:
                        boundary = buf.index(13) + 1
                        frame = bytes(buf[:boundary])
                        del buf[:boundary]
                        start = frame.find(b"\x01")
                        kind = frame[start+3:start+4] if start >= 0 else b""
                        if fd == host.master:
                            if kind == b"F":
                                state["upload"] = True
                            packet = (kind, frame[start+2:start+3])
                        elif state["upload"] and kind == b"Y" and packet and frame[start+2:start+3] == packet[1]:
                            if packet[0] == b"D":
                                state["acks"] += 1
                            if ((threshold and packet[0] == b"D" and state["acks"] == threshold)
                                    or (not threshold and packet[0] == b"B")):
                                state["fault"] = packet[0].decode()
                                client.cancel_event.set()
                                return
                        os.write(peer[fd], frame)
        thread = Thread(target=relay, daemon=True)
        thread.start()
        try:
            yield client, state
        finally:
            stop.set()
            thread.join(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rom", required=True, type=Path)
    ap.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    ap.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    ap.add_argument("--binary", required=True, type=Path, help="Valid multi-packet binary GX object")
    ap.add_argument("--output-parent", required=True, type=Path)
    args = ap.parse_args()
    directory = Path(tempfile.mkdtemp(prefix="readback-", dir=args.output_parent.resolve()))
    print("Trial:", directory, flush=True)
    result = {}
    data = read_small(args.binary)
    if len(data) < 250:
        raise ValueError("Supply a multi-packet binary object")
    path = "{ HOME }"
    frames = references(args, directory)
    with session(args, directory, "readback") as (gx, link, proc, _):
        time.sleep(1)
        gx.keys("f")
        gx.match("idle", frames["empty"])
        gx.format()
        gx.match("formatted", frames["empty"])
        gx.command("SERVER")
        ascii_data = rpl(r"\<<  @ comment omitted by firmware @  + 2.00     / \>>")
        returned = send_object(link, "AVGTEST", ascii_data, path, True)
        print("ASCII:", returned.message, flush=True)
        assert returned.state == "verified", returned
        result["ascii"] = {"status": returned.state, "sent": ascii_data.decode(), "returned": link.get("AVGTEST").decode()}
        link.disconnect()
        gx.format(binary=True)
        gx.command("SERVER")
        completed = send_object(link, "KEEPME", data, path)
        assert completed.state == "completed"
        returned = inspect_upload(link, "KEEPME", data, path)
        print("Binary:", returned.message, flush=True)
        assert returned.state == "verified", returned
        result["binary"] = returned.message
        different = data[:-1] + bytes([data[-1] ^ 1])
        mismatch = inspect_upload(link, "KEEPME", different, path)
        wrong_mode = inspect_upload(link, "AVGTEST", ascii_data, path)
        assert mismatch.state == "failed" and wrong_mode.state == "unavailable"
        result["status_checks"] = {outcome.state: outcome.detail for outcome in
                                   (completed, returned, mismatch, wrong_mode)}
        for name, threshold in (("MIDPACK", 2), ("ENDPACK", 0)):
            with interrupt_ack(link, directory, threshold) as (relay, observation):
                try:
                    send_object(relay, name, data, path, True)
                except UploadInterrupted as error:
                    print("Withheld ACK:", observation, error, flush=True)
                    assert observation["fault"] == ("D" if threshold else "B"), observation
                else:
                    raise AssertionError("Incomplete upload claimed success")
            if threshold:
                # The receiver is still waiting for the remainder of the file.
                # Explicit operator ON in this isolated profile abandons that
                # transaction; observe an idle display before typing SERVER.
                gx.keys("on")
                time.sleep(0.6)
                flags = gx.control.screen_state()["annunciators"]
                if flags["busy"]:
                    gx.keys("on")
                    time.sleep(0.6)
                flags = gx.control.screen_state()["annunciators"]
                assert all(not flags[key] for key in ("busy","transmit","alpha","rightshift","leftshift")), flags
                gx.command("SERVER")
            recovered = inspect_upload(link, name, data, path)
            print("Inspection:", name, recovered.message, flush=True)
            expected_state = "failed" if threshold else "verified"
            assert recovered.state == expected_state, recovered
            assert link.get("KEEPME") == data
            result[name] = {**observation, "inspection": recovered.state, "detail": recovered.detail,
                            "preserved_existing_binary": True, "resends": 0}
        link.disconnect()
        gx.control.shutdown()
        assert proc.wait(timeout=12) == 0
    (directory / "report.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    main()
