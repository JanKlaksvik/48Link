# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Run the standalone Saturnus GX/Kermit acceptance trial on Linux."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import Issue, classify, read_small, rpl
from private_kermit import PrivateKermit, PrivatePTY
from fault_checks import verify_interruptions, verify_partial_get


ROM_SHA = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33"
DRIVER = r"""\<< HOME 3 TRANSIO -35 CF
SERVER
2 4 MIDDEL 'GXRESULT' STO SERVER
-35 SF "" 0 255 FOR N N CHR + NEXT 'BYTESET' STO
BYTESET 1 6 START DUP + NEXT 'LONGDATA' STO SERVER
'SUBDIR' CRDIR SUBDIR 7 'SEVEN' STO SERVER
'EMPTY' CRDIR EMPTY SERVER
HOME SERVER
\>>"""
LAUNCH_DRIVER = "wait-idle 60000\nalpha\na\nenter\n"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def ascii_body(data):
    require(classify(data) == "ASC", "Expected a 48Link-readable ASCII object")
    return data.decode("ascii").splitlines()[1:]


def middel_tokens(data):
    # Only compare the tokens of this specific program. Whitespace inside a
    # quoted string would be significant in a general User RPL comparison.
    tokens = " ".join(ascii_body(data)).split()
    return ["2" if word == "2." else word for word in tokens]


@contextmanager
def emulator(args, profile, label, load=None, keys=None, autostart=False, save_state=True):
    save = profile / (label + ".state")
    log_path = profile / (label + ".log")
    command = [str(args.engine), "run", "--model", "48gx", "--rom", str(args.rom),
               "--serial", "stdio"]
    if save_state:
        command += ["--save", str(save)]
    if load:
        command += ["--load", str(load)]
    if keys:
        command += ["--keys", str(keys)]
    if args.wire_log:
        command += ["--serial-log", str(profile / (label + "-wire.log"))]
    if autostart:
        command += ["--autostart"]
    (profile / (label + "-command.json")).write_text(json.dumps(command, indent=2) + "\n")
    with PrivatePTY() as endpoint, log_path.open("xb") as log:
        proc = subprocess.Popen(command, stdin=endpoint.master, stdout=endpoint.master, stderr=log)
        try:
            until = time.monotonic() + 40
            while b"serial bridged on stdio" not in log_path.read_bytes():
                if proc.poll() is not None or time.monotonic() > until:
                    raise RuntimeError(f"Emulator did not start: {log_path}")
                time.sleep(0.05)
            print(f"{label}: PID {proc.pid}, private serial ready", flush=True)
            yield PrivateKermit(endpoint, profile / (label + "-jobs"), args.stock_packets), proc
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            try:
                rc = proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            require(rc == 0, f"Emulator exited with status {rc}: {log_path}")
    if save_state:
        require(save.stat().st_size > 0, f"Missing snapshot {save}")


def check_directory(link, path, required=(), empty=False):
    listing = link.listing()
    names = [entry.name for entry in listing.items]
    require(listing.path == path and not listing.unknown, f"Unexpected directory response: {listing}")
    require(set(required).issubset(names), f"Missing objects in {listing}")
    if empty:
        require(not names, f"Expected a genuinely empty directory: {listing}")
    print(path, names, flush=True)
    return listing


def finish(link, proc):
    link.disconnect()
    require(proc.poll() is None, "FINISH stopped the emulator")


def trial(args, profile):
    sample = read_small(args.sample)
    expected = [r"\<<", "+", "2", "/", r"\>>"]
    require(middel_tokens(sample) == expected, "Select the original MIDDEL sample")
    driver_file = profile / "A.rpl"
    driver_file.write_bytes(rpl(DRIVER))
    key_file = profile / "start-A.keys"
    key_file.write_text(LAUNCH_DRIVER)
    results = {"profile": str(profile), "rom_sha256": ROM_SHA, "sample": str(args.sample)}

    # Prepare only the guest-side test driver. The measured ASCII send,
    # execution and get then run in one uninterrupted emulator process.
    with emulator(args, profile, "bootstrap", autostart=True) as (link, proc):
        check_directory(link, "{ HOME }")
        link.send("A", driver_file.read_bytes())
        check_directory(link, "{ HOME }", ["A"])
        finish(link, proc)
        time.sleep(2)  # Give the ROM time to return to the stack after FINISH.

    with emulator(args, profile, "transfers", profile / "bootstrap.state", key_file) as (link, proc):
        results["transfer_pid"] = proc.pid
        check_directory(link, "{ HOME }", ["A"])
        link.send("MIDDEL", sample)
        listing = check_directory(link, "{ HOME }", ["MIDDEL"])
        require(any(row.name == "MIDDEL" and row.kind == "Program" for row in listing.items),
                "The guest did not store MIDDEL as a program")
        before_duplicate = link.job_count
        try:
            link.send("middel", rpl(r"\<< 99 \>>"))
        except Issue as exc:
            require("already exists" in str(exc), f"Unexpected duplicate error: {exc}")
            results["overwrite"] = str(exc)
        else:
            raise RuntimeError("A duplicate name was accepted")
        require(link.job_count == before_duplicate + 1, "Duplicate check did more than list the directory")
        finish(link, proc)

        # The guest has executed 2 4 MIDDEL between its two SERVER calls.
        check_directory(link, "{ HOME }", ["MIDDEL", "GXRESULT"])
        result = link.get("GXRESULT")
        (profile / "GXRESULT.asc").write_bytes(result)
        require(" ".join(ascii_body(result)).strip() in ("3", "3."), f"Expected real 3: {result!r}")
        received = link.get("MIDDEL")
        (profile / "MIDDEL-received.rpl").write_bytes(received)
        require(middel_tokens(received) == expected, f"Unexpected MIDDEL tokens: {received!r}")
        results["ascii"] = {"stack_result": 3, "sent_size": len(sample), "sent_sha256": digest(sample),
                            "received_size": len(received), "received_sha256": digest(received),
                            "equivalent_tokens": expected}
        print("ASCII", results["ascii"], flush=True)
        finish(link, proc)

        # BYTESET was built on this GX by concatenating CHR values 0 through 255.
        check_directory(link, "{ HOME }", ["BYTESET"])
        source = link.get("BYTESET")
        require(classify(source) == "BIN" and bytes(range(256)) in source,
                "Expected the packed GX string containing the full byte range")
        (profile / "BYTESET.hp").write_bytes(source)
        link.send("BYTECOPY", source)
        check_directory(link, "{ HOME }", ["BYTESET", "BYTECOPY"])
        returned = link.get("BYTECOPY")
        (profile / "BYTECOPY.hp").write_bytes(returned)
        results["binary"] = {"sent_size": len(source), "sent_sha256": digest(source),
                             "received_size": len(returned), "received_sha256": digest(returned),
                             "byte_equal": returned == source}
        require(returned == source, "Binary round trip differs")
        print("Binary", results["binary"], flush=True)
        finish(link, proc)
        check_directory(link, "{ HOME SUBDIR }", ["SEVEN"])
        finish(link, proc)
        check_directory(link, "{ HOME SUBDIR EMPTY }", empty=True)
        finish(link, proc)
        check_directory(link, "{ HOME }", ["SUBDIR", "GXRESULT", "MIDDEL", "BYTECOPY"])
        results["interruptions"] = verify_interruptions(link, proc, "BYTECOPY")
        print("Interruptions", results["interruptions"], flush=True)
        long_object = link.get("LONGDATA")
        require(bytes(range(256)) * 64 in long_object, "Expected a complete GX-generated 16 KiB string")
        (profile / "LONGDATA.hp").write_bytes(long_object)
        results["long_object"] = {"size": len(long_object), "sha256": digest(long_object)}
        finish(link, proc)
        time.sleep(2)
    with emulator(args, profile, "partial-get", profile / "transfers.state", autostart=True,
                  save_state=False) as (link, proc):
        results["interruptions"].update(verify_partial_get(link, "LONGDATA", long_object))
        print("Partial GET cancellation", results["interruptions"], flush=True)
    with emulator(args, profile, "restart", profile / "transfers.state", autostart=True) as (link, proc):
        check_directory(link, "{ HOME }", ["GXRESULT", "MIDDEL", "BYTECOPY", "SUBDIR"])
        require(link.get("BYTECOPY") == source, "Persisted BYTECOPY differs after restart")
        require(link.get("LONGDATA") == long_object, "A clean GET after cancellation differed")
        results["restart_pid"] = proc.pid
        finish(link, proc)
    return results


def main():
    base = Path.home()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True, help="Local raw GX revision R ROM")
    parser.add_argument("--engine", type=Path, default=base / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--sample", type=Path, default=base / ".local/share/48link/programs/MIDDEL.rpl")
    parser.add_argument("--stock-packets", action="store_true",
                        help="Reproduce the unmodified C-Kermit SEND packet negotiation")
    parser.add_argument("--wire-log", action="store_true",
                        help="Record the raw serial traffic in the disposable profile for diagnosis")
    parser.add_argument("--profiles-dir", type=Path,
                        default=base / ".local/share/48link/emulators/saturnus/profiles")
    args = parser.parse_args()
    os.umask(0o077)
    require(args.rom.stat().st_size == 524288 and digest(args.rom.read_bytes()) == ROM_SHA,
            "Expected the raw HP48GX revision R ROM")
    require(subprocess.check_output([args.engine, "--version"], text=True).strip() == "saturnus 0.12.1",
            "Expected Saturnus 0.12.1")
    args.profiles_dir.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(dir=args.profiles_dir.resolve(), prefix="kermit-010-"))
    print("Trial profile:", profile, flush=True)
    results = trial(args, profile)
    (profile / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print("PASS", profile / "results.json", flush=True)


if __name__ == "__main__":
    main()
