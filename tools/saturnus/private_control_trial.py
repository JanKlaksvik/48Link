# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Real-ROM acceptance trial for Saturnus's inherited private control descriptor.

The calculator is operated with physical key-down/key-up events. Test-only key
sequences and the stock CLI's offline reference frames are independent of the
48Link application. Each invocation creates an entirely new disposable profile.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time


ROM_SHA = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33"
STOCK_SHA = "29d932785acfbed7388e8eb979619fe965658a1a0d050e76ccbc831260115ebb"
LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWX", (
    "a b c d e f mth prg cst var up nxt quote sto eval left down right "
    "sin cos tan sqrt power inv").split()))


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stack_area(rows):
    # GX stack levels occupy these rows. The status and soft-menu lines can
    # legitimately change after SERVER or when a new variable is created.
    return tuple(rows[15:55])


def lcd_rows(rows):
    require(len(rows) == 64 and all(isinstance(row, str) and len(row) == 131
                                    and not (set(row) - {"#", "."}) for row in rows),
            "Expected 131 × 64 monochrome LCD pixels")
    return rows


def write_frame(path, rows):
    path.write_text("\n".join(lcd_rows(rows)) + "\n", encoding="ascii")


def references(args, profile):
    # Obtain expected native stack pixels from the verified, unmodified CLI.
    # These batch runs end on their own and have no serial/control endpoints.
    result = {}
    for name, keys in (("empty", []), ("three", ["3", "enter"]), ("six", ["6", "enter"]),
                       ("nine", ["9", "enter"]), ("operands", ["2", "enter", "4", "enter"])):
        script = profile / f"reference-{name}.keys"
        screen = profile / f"reference-{name}.txt"
        script.write_text("\n".join(["wait-idle 60000", "f", *keys]) + "\n", encoding="ascii")
        subprocess.run([args.stock, "run", "--model", "48gx", "--rom", args.rom,
                        "--keys", script, "--screen", screen],
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30)
        result[name] = lcd_rows(screen.read_text(encoding="ascii").splitlines())
    require(len({stack_area(rows) for rows in result.values()}) == 5, "Reference stack images coincide")
    return result


class Calculator:
    def __init__(self, control, parent_socket, profile):
        self.control = control
        self.socket = parent_socket
        self.profile = profile

    def keys(self, *keys):
        for key in keys:
            self.control.key_down(key)
            time.sleep(0.075)
            self.control.key_up(key)
            time.sleep(0.100)

    def command(self, word):
        # Physical ALPHA-ALPHA selects the ROM's alphabetic entry mode.
        self.keys("alpha", "alpha", *(LETTERS[c] for c in word), "enter")

    def format(self, binary=False):
        self.keys("3", "enter")
        self.command("TRANSIO")
        self.keys("3", "5", "neg", "enter")
        self.command("SF" if binary else "CF")

    def match(self, label, expected):
        until = time.monotonic() + 7
        while True:
            rows = lcd_rows(self.control.screen())
            if stack_area(rows) == stack_area(expected):
                write_frame(self.profile / (label + ".txt"), rows)
                return rows
            if time.monotonic() >= until:
                write_frame(self.profile / (label + "-unexpected.txt"), rows)
                raise RuntimeError("Unexpected stack pixels: " + label)
            time.sleep(0.1)


@contextmanager
def session(args, profile, label, load=None):
    from private_control import PrivateControl
    from transport import EmulatorKermit, PrivatePTY

    state = profile / (label + ".state")
    log = profile / (label + ".log")
    with PrivatePTY() as endpoint, log.open("xb") as errors:
        parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            cmd = [args.engine, "run", "--model", "48gx", "--rom", args.rom, "--serial", "stdio",
                   "--control-fd", str(child.fileno()), "--save", state]
            if load:
                cmd.extend(["--load", load])
            else:
                startup = profile / (label + "-wait.keys")
                startup.write_text("wait-idle 60000\n", encoding="ascii")
                cmd.extend(["--keys", startup])
            proc = subprocess.Popen(cmd, stdin=endpoint.master, stdout=endpoint.master, stderr=errors,
                                    pass_fds=(child.fileno(),), close_fds=True)
        except BaseException:
            parent.close()
            raise
        finally:
            child.close()
        control = PrivateControl(parent, timeout=5.0)
        try:
            until = time.monotonic() + 20
            while "serial bridged on stdio" not in log.read_text(errors="replace"):
                if proc.poll() is not None or time.monotonic() >= until:
                    raise RuntimeError(f"{label}: {log.read_text(errors='replace')}")
                time.sleep(0.05)
            yield Calculator(control, parent, profile), EmulatorKermit(endpoint, profile), proc, state
        finally:
            control.close()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise RuntimeError(f"Unresponsive process reaped: {label}")


def directory(link, required):
    listing = link.listing()
    require(listing.path == "{ HOME }" and not listing.unknown, "Unsupported directory response")
    entries = {item.name: item.kind for item in listing.items}
    require(set(required) <= set(entries), f"Missing object in {entries}")
    return entries


def measure_transfer(payload, received):
    return {"sent_bytes": len(payload), "received_bytes": len(received),
            "sent_sha256": digest(payload), "received_sha256": digest(received)}


def test_main(args, profile):
    from core import classify, read_small
    from kermit_trial import middel_tokens
    from private_control import ControlError
    from private_control_isolation import verify_isolation

    ref = references(args, profile)
    sample = read_small(args.sample)
    tokens = [r"\<<", "+", "2", "/", r"\>>"]
    require(middel_tokens(sample) == tokens, "Select the original MIDDEL.rpl")
    measurements = {"model": "48gx", "rom_sha256": ROM_SHA, "stock_sha256": STOCK_SHA,
                    "modified_engine_sha256": digest(args.engine.read_bytes())}
    with session(args, profile, "first") as (gx, link, proc, checkpoint):
        measurements["first_pid"] = proc.pid
        status = gx.control.status()
        require(status.get("control") == "socketpair" and status.get("model") == "48gx",
                f"Unexpected private-control status: {status}")
        measurements["status"] = status
        measurements["isolation"] = verify_isolation(proc.pid, gx.socket)
        cold = lcd_rows(gx.control.screen())
        write_frame(profile / "cold-prompt.txt", cold)
        gx.keys("f")
        empty = gx.match("empty-stack", ref["empty"])
        require(cold != empty, "LCD did not change after the recovery prompt")
        gx.keys("2", "enter", "4", "plus")
        gx.match("arithmetic-6", ref["six"])
        gx.keys("backspace", "3", "enter", "leftshift", "sqrt")
        gx.match("leftshift-square-9", ref["nine"])
        gx.keys("2", "rightshift", "sqrt")
        gx.match("rightshift-root-3", ref["three"])
        gx.keys("backspace")
        gx.match("empty-after-shifts", ref["empty"])
        gx.format()
        gx.keys("2", "enter", "4", "enter")
        before = gx.match("operands-before-kermit", ref["operands"])
        gx.command("SERVER")
        print("Testing private PTY ASCII send/get", flush=True)
        time.sleep(0.5)
        directory(link, ())
        link.send("MIDDEL", sample)
        require(directory(link, ["MIDDEL"])["MIDDEL"] == "Program", "MIDDEL is not a GX program")
        received = link.get("MIDDEL")
        require(received.splitlines()[0] == sample.splitlines()[0] and middel_tokens(received) == tokens,
                "ASCII header or MIDDEL tokens changed")
        measurements["ascii"] = measure_transfer(sample, received)
        link.disconnect()
        after = gx.match("operands-after-finish", before)
        require(proc.poll() is None and stack_area(after) == stack_area(before), "FINISH lost calculator stack")
        gx.command("MIDDEL")
        gx.match("middel-result-3", ref["three"])
        gx.format(binary=True)
        gx.match("before-binary", ref["three"])
        gx.command("SERVER")
        print("Testing private PTY binary send/get", flush=True)
        time.sleep(0.5)
        binary = read_small(args.binary) if args.binary else link.get("MIDDEL")
        require(classify(binary) == "BIN", "Expected a valid HP binary transfer object")
        link.send("BYTECOPY", binary)
        entries = directory(link, ["MIDDEL", "BYTECOPY"])
        # Keep the keyboard idle while reading the LCD during the real GET.
        entered = threading.Event()
        def fetch():
            entered.set()
            return link.get("BYTECOPY")
        with ThreadPoolExecutor(max_workers=1) as worker:
            transfer = worker.submit(fetch)
            require(entered.wait(2), "Binary GET worker did not start")
            reads = 0
            while not transfer.done():
                lcd_rows(gx.control.screen())
                reads += 1
                time.sleep(0.15)
            returned = transfer.result()
        require(reads > 0, "No live LCD query overlapped the transfer")
        measurements["lcd_reads_during_binary_get"] = reads
        require(returned == binary, "Binary data changed")
        measurements["binary"] = measure_transfer(binary, returned)
        measurements["objects"] = entries
        link.disconnect()
        gx.match("after-binary", ref["three"])
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0 and checkpoint.stat().st_size > 0, "Orderly shutdown failed")
        measurements["saved_state_bytes"] = checkpoint.stat().st_size
    last_good = digest(checkpoint.read_bytes())

    with session(args, profile, "restart", checkpoint) as (gx, link, proc, recovered):
        measurements["restart_pid"] = proc.pid
        require(proc.pid != measurements["first_pid"], "Expected new process")
        gx.match("persisted-result-3", ref["three"])
        gx.command("SERVER")
        time.sleep(0.5)
        directory(link, ["MIDDEL", "BYTECOPY"])
        require(link.get("BYTECOPY") == binary, "GX memory did not persist")
        link.disconnect()
        gx.match("persisted-after-finish", ref["three"])
        gx.control.key_down("alpha")
        gx.control.close()  # Simulate an owner disappearing with one held key.
        require(proc.wait(timeout=12) == 0 and recovered.stat().st_size > 0,
                "Control EOF did not shut down and save")
        measurements["control_eof_exit"] = proc.returncode
    with session(args, profile, "signal", recovered) as (gx, link, proc, pending):
        gx.match("control-eof-restart", ref["three"])
        gx.control.status()
        proc.kill()
        require(proc.wait(timeout=5) == -signal.SIGKILL, "Unexpected termination test failed")
        try:
            gx.control.status()
        except ControlError as exc:
            measurements["terminated_client_error"] = type(exc).__name__
        else:
            raise RuntimeError("Client accepted status from a terminated engine")
        require(not pending.exists() and digest(checkpoint.read_bytes()) == last_good,
                "Unclean exit changed a previous checkpoint")
        measurements["unexpected_exit"] = proc.returncode
    measurements["expected_arithmetic_result"] = 6
    measurements["shift_results"] = {"left_square": 9, "right_nth_root": 3}
    measurements["middel_result"] = 3
    measurements["stack_preserved_on_finish"] = True
    measurements["stack_preserved_on_restart"] = True
    measurements["restored_binary_equal"] = True
    return measurements


def main():
    home = Path.home()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True, help="Modified local Saturnus executable")
    parser.add_argument("--stock", type=Path, default=home / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--sample", type=Path, default=home / ".local/share/48link/programs/MIDDEL.rpl")
    parser.add_argument("--binary", type=Path, help="Known binary object (default: the GX-compiled MIDDEL)")
    parser.add_argument("--output-parent", type=Path, required=True, help="Existing directory for fresh private runs")
    parser.add_argument("--workspace", type=Path, default=home / "48Link")
    args = parser.parse_args()
    sys.path.insert(0, str(args.workspace.resolve()))
    sys.path.insert(0, str(args.workspace.resolve() / "tools/saturnus"))
    os.umask(0o077)
    require(args.rom.stat().st_size == 524288 and digest(args.rom.read_bytes()) == ROM_SHA, "Invalid GX ROM")
    require(digest(args.stock.read_bytes()) == STOCK_SHA, "Unexpected stock reference binary")
    help_text = subprocess.check_output([args.engine, "run", "--help"], text=True)
    require("--control-fd" in help_text, "Choose the local private-control build")
    profile = Path(tempfile.mkdtemp(prefix="private-control-", dir=args.output_parent.resolve()))
    print("Disposable trial directory:", profile, flush=True)
    try:
        result = test_main(args, profile)
    except Exception as exc:
        (profile / "failure.txt").write_text(str(exc) + "\n", encoding="utf-8")
        raise
    (profile / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("PASS", profile / "results.json")


if __name__ == "__main__":
    main()
