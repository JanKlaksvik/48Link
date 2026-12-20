# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Repeat 48L-017 firmware and isolation checks using only disposable calculator profiles."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from firmware_test import (
    FirmwareConfig, FirmwareFailure, TestCancelled, TestTimeout, UnverifiedResult, run_case,
)
from rpl_test_suite import Case, Suite, assess, export_report, incomplete, load_suite
from run_source import encode_program

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/rpl-tests"


def observe(config, source, case, cancelled=None):
    try:
        observation = run_case(config, source, case, cancelled or threading.Event())
        return assess(case, observation.actual, observation.error, observation.duration,
                      observation.receipt_sha256)
    except (UnverifiedResult, TestCancelled) as exc:
        return incomplete(case, "UNVERIFIED", str(exc), exc.duration)
    except (FirmwareFailure, TestTimeout) as exc:
        return incomplete(case, "ERROR", str(exc), exc.duration)


def suite_run(config, suite, source, out):
    results = []
    for case in suite.cases:
        result = observe(config, source, case)
        print(case.name, result.status, result.actual, result.calculator_error, result.detail, flush=True)
        results.append(result)
    export_report(out, suite, results, sha256(encode_program(source)).hexdigest())
    return json.loads(out.read_text())


def examples(config, out, name):
    records = {}
    files = [EXAMPLES / (name + ".json")] if name else sorted(EXAMPLES.glob("*.json"))
    for path in files:
        suite = load_suite(path)
        source = (path.parent / suite.program).read_text(encoding="ascii")
        records[path.stem] = suite_run(config, suite, source, out / (path.stem + ".json"))
    return records


def edge_cases(config, out):
    variants = [
        ("FAIL", "« + 2 / »", Case("Intentional mismatch", inputs=("2", "4"), expected=("4",))),
        ("ERROR", "« + »", Case("Unexpected firmware error")),
        ("FAIL", "« + »", Case("Different expected error", expected_error="Bad Argument Type")),
        ("UNVERIFIED", '« "3" »', Case("String that looks numeric", expected=("3",))),
        ("PASS", "« DROP »", Case("Genuine empty result", inputs=("7",))),
        ("PASS", "« 0 FIX 1 3 / »", Case("Fixed display retains all digits", expected=("0.333333333333",))),
        ("PASS", "« 9 'SIDE' STO 1 SF 42 »", Case("Set a temporary flag and variable", expected=("42",))),
        ("PASS", "« VARS 'SIDE' POS 1 FC? »", Case("Next cold start", expected=("0", "1"))),
        ("ERROR", "« DO UNTIL 0 END »", Case("Execution deadline", timeout=2)),
    ]
    records = []
    for i, (expected, source, case) in enumerate(variants):
        report = suite_run(config, Suite(case.name, "PROBE.rpl", (case,)), source, out / f"edge-{i}.json")
        records.append(dict(required_status=expected, source=source, report=report))
    return records


def reproducibility(config, out):
    """Compare two complete cold boots with the reference sequence measured on revision R."""
    expected = ("0.731362440213", "0.77207218067", "0.989727311859")
    suite = Suite("Cold-start random sequence", "RANDCHECK.rpl",
                  (Case("First cold boot", expected=expected), Case("Second cold boot", expected=expected)))
    source = "« RAND RAND RAND »"
    report = suite_run(config, suite, source, out / "random-sequence.json")
    return {"source": source, "report": report}


def isolation(args, config, out):
    from private_control_trial import directory, require, session, stack_area
    from editor_templates_trial import reference

    sentinel = reference(args, out, [77])

    # A stand-in for an active user's calculator. Create its checkpoint here,
    # then keep the restored process running throughout a separate cancelled run.
    with session(args, out, "seed") as (gx, link, proc, checkpoint):
        gx.keys("f")
        gx.format()
        gx.command("SERVER")
        time.sleep(0.5)
        link.send("KEEP", encode_program("« 12 SQ »"), expected_path="{ HOME }")
        require(directory(link, ["KEEP"])["KEEP"] == "Program", "Missing sentinel program")
        program = link.readback("KEEP")
        link.disconnect()
        gx.keys("1", "2", "enter")
        gx.command("SF")
        gx.keys("7", "7", "enter")
        gx.match("seed-77", sentinel)
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0 and checkpoint.is_file(), "Checkpoint failed")
    checkpoint_hash = sha256(checkpoint.read_bytes()).hexdigest()
    with session(args, out, "active", load=checkpoint) as (gx, link, proc, _):
        pid = proc.pid
        before = stack_area(gx.match("active-77", sentinel))
        cancelled = threading.Event()
        timer = threading.Timer(3.0, cancelled.set)
        timer.start()
        try:
            case = Case("Interrupted independent case", expected=("1",))
            result = observe(config, "« 1 »", case, cancelled)
        finally:
            timer.cancel()
            timer.join()
        require(result.status == "UNVERIFIED" and cancelled.is_set(), "Cancellation was not observed")
        require(proc.poll() is None and proc.pid == pid, "Active process stopped")
        require(stack_area(gx.control.screen()) == before, "Active stack pixels changed")
        require(sha256(checkpoint.read_bytes()).hexdigest() == checkpoint_hash, "Active checkpoint changed")

        # Snapshot preserved stack and flag into a new variable inside the
        # disposable stand-in only, after the isolation assertion above.
        gx.command("SERVER")
        time.sleep(0.5)
        require(link.readback("KEEP") == program, "Active program changed")
        link.send("WITNESS", encode_program("« 12 FS? 2 →LIST 'PROOF' STO »"), expected_path="{ HOME }")
        link.disconnect()
        gx.command("WITNESS")
        gx.command("SERVER")
        time.sleep(0.5)
        require(directory(link, ["PROOF"])["PROOF"] == "List", "Missing witness")
        proof = link.readback("PROOF").decode("ascii").split("\n", 1)[1]
        tokens = proof.split()
        require(tokens in (["{", "77", "1", "}"], ["{", "77.", "1.", "}"]), "Unexpected stack or flag")
        link.disconnect()
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0, "Active process did not shut down cleanly")
    return dict(cancelled_status=result.status, detail=result.detail, active_pid_survived=True,
                unchanged_checkpoint_sha256=checkpoint_hash, unchanged_program_sha256=sha256(program).hexdigest(),
                active_stack_and_flag_12=proof.strip(), active_stack_pixels_intact=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--output-parent", type=Path, required=True)
    parser.add_argument("--group", choices=("examples", "edges", "isolation", "reproducibility"), default="examples")
    parser.add_argument("--suite", choices=sorted(path.stem for path in EXAMPLES.glob("*.json")))
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="rpl-" + args.group + "-", dir=args.output_parent))
    print(out, flush=True)
    config = FirmwareConfig(args.engine, args.rom)
    if args.group == "examples":
        result = examples(config, out, args.suite)
    elif args.group == "edges":
        result = edge_cases(config, out)
    elif args.group == "reproducibility":
        result = reproducibility(config, out)
    else:
        result = isolation(args, config, out)
    (out / "observations.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    if args.group == "examples":
        if any(row["status"] != "PASS" for report in result.values() for row in report["results"]):
            raise SystemExit("Unexpected example outcome. See observations.json.")
    elif args.group == "reproducibility":
        rows = result["report"]["results"]
        if any(row["status"] != "PASS" for row in rows) or rows[0]["receipt_sha256"] == rows[1]["receipt_sha256"]:
            raise SystemExit("The cold-start sequence or receipt identity check failed.")
    elif args.group == "edges":
        if any(item["report"]["results"][0]["status"] != item["required_status"] for item in result):
            raise SystemExit("Unexpected regression outcome. See observations.json.")


if __name__ == "__main__":
    main()
