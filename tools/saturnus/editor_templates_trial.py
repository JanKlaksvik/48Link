# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Transfer the editor's templates to a disposable revision R GX and compare native stack pixels."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from editor_templates import templates
from integrity import compare_payload
from private_control_trial import (
    ROM_SHA, STOCK_SHA, digest, directory, lcd_rows, require, session, stack_area,
)
from run_source import encode_program

# The independent stock-engine reference keys in expected numbers directly.
CASES = {
    "empty": ("TAEMP", [((), None)]),
    "arithmetic": ("TAARITH", [((2, 4), 3)]),
    "locals": ("TALOC", [((3, 4), 12)]),
    "if": ("TAIF", [((7,), 1), ((-1,), 0)]),
    "for": ("TAFOR", [((), 15)]),
    "while": ("TAWHILE", [((), 3)]),
    "do": ("TADO", [((), 6)]),
}
SYMBOL_PROBE = "« 4 √ 2 ≤ 4 3 ≥ 2 1 ≠ π →NUM 3 > + + + »"


def reference(args, profile, stack):
    label = "-".join(str(n) for n in stack)
    screen = profile / ("reference-" + label + ".txt")
    if not screen.exists():
        keys = ["wait-idle 60000", "f"]
        for number in stack:
            keys.extend((*str(number), "enter"))
        script = screen.with_suffix(".keys")
        script.write_text("\n".join(keys) + "\n", encoding="ascii")
        subprocess.run([args.stock, "run", "--model", "48gx", "--rom", args.rom,
                        "--keys", script, "--screen", screen], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30)
    return lcd_rows(screen.read_text(encoding="ascii").splitlines())


def verify(args, profile):
    offered = {item.key: item for item in templates()}
    require(offered.keys() == CASES.keys(), "Every editor template needs a firmware case")
    programs = [(key, offered[key].source, *case) for key, case in CASES.items()]
    programs.append(("toolbar-symbols", SYMBOL_PROBE, "TAICONS", [((), 4)]))
    result = {"rom": "HP48GX revision R", "rom_sha256": ROM_SHA,
              "saturnus": "v0.12.1", "engine_sha256": digest(args.engine.read_bytes()),
              "stock_reference_sha256": STOCK_SHA, "stack_sentinel": 77, "cases": {}}
    with session(args, profile, "templates") as (gx, link, proc, checkpoint):
        require(gx.control.status().get("control") == "socketpair", "Private control unavailable")
        gx.keys("f")
        gx.match("startup", reference(args, profile, []))
        gx.format()
        gx.keys("7", "7", "enter")
        sentinel = reference(args, profile, [77])
        gx.match("sentinel", sentinel)
        gx.command("SERVER")
        time.sleep(0.5)
        for key, source, name, cases in programs:
            print("Uploading", key, flush=True)
            payload = encode_program(source)
            link.send(name, payload, expected_path="{ HOME }")
            require(directory(link, [name])[name] == "Program", f"{name} did not compile as a GX program")
            readback = link.readback(name)
            (profile / (name + ".readback")).write_bytes(readback)
            verified = compare_payload(payload, readback)
            require(verified.state == "verified", f"{name}: {verified.message}; read-back {readback!r}")
            result["cases"][key] = {
                "remote_name": name, "readback_verification": verified.state,
                "uploaded_t3": payload.decode("ascii"),
                "readback_t3": readback.decode("ascii"), "executions": [],
            }
        link.disconnect()
        gx.match("after-finish", sentinel)
        for key, source, name, cases in programs:
            for i, (inputs, expected) in enumerate(cases):
                print("Executing", key, inputs, flush=True)
                for value in inputs:
                    gx.keys(*str(abs(value)), *(("neg",) if value < 0 else ()), "enter")
                gx.command(name)
                stack = [77] if expected is None else [77, expected]
                rows = gx.match(f"{key}-{i}", reference(args, profile, stack))
                result["cases"][key]["executions"].append({
                    "inputs": inputs, "matched_stack": stack,
                    "native_stack_sha256": digest("".join(stack_area(rows)).encode("ascii")),
                })
                if expected is not None:
                    gx.keys("backspace")
                    gx.match(f"{key}-{i}-after-drop", sentinel)
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0 and checkpoint.stat().st_size, "Orderly shutdown failed")
    result["result"] = "passed"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    require(digest(args.rom.read_bytes()) == ROM_SHA, "Select a compatible HP48GX revision R ROM")
    require(digest(args.stock.read_bytes()) == STOCK_SHA, "Select the verified stock v0.12.1 reference")
    os.umask(0o077)
    profile = Path(mkdtemp(prefix="templates-", dir=args.output_parent.resolve()))
    print("Disposable profile:", profile, flush=True)
    evidence = verify(args, profile)
    (profile / "templates.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print("PASS", profile / "templates.json", flush=True)


if __name__ == "__main__":
    main()
