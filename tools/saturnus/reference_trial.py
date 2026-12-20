# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Measure selected offline reference examples on a disposable revision R calculator."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from editor_templates_trial import reference
from private_control_trial import ROM_SHA, STOCK_SHA, digest, directory, require, session, stack_area
from integrity import compare_payload
from run_source import encode_program

# Bind each assertion to its exact example. Editing an example requires new evidence.
CASES = (
    ("ABS", "« -17 ABS »", 17), ("DUP", "« 13 DUP + »", 26),
    ("DET", "« [[ 2 0 ] [ 0 3 ]] DET »", 6), ("DOT", "« [ 1 2 ] [ 3 4 ] DOT »", 11),
    ("GET", "« { 3 8 13 } 2 GET »", 8), ("NUM", '« "A" NUM »', 65),
    ("UVAL", "« 12_m UVAL »", 12), ("√", "« 49 √ »", 7),
    ("IF", "« IF 3 2 > THEN 9 ELSE 4 END »", 9),
    ("FOR", "« 0 1 4 FOR k k + NEXT »", 10),
    ("→", "« 7 → width « width 2 * » »", 14),
    ("PATH", "« PATH SIZE »", 1), ("FS?", "« 1 FS? 1 FC? + »", 1),
    ("TRANSIO", "« 3 TRANSIO 12 »", 12), ("MEM", "« MEM 0 > »", 1),
)


def measure(args, out):
    require(digest(args.rom.read_bytes()) == ROM_SHA and digest(args.stock.read_bytes()) == STOCK_SHA,
            "Select the revision R ROM and verified stock reference engine")
    rows = []
    with session(args, out, "reference") as (gx, link, proc, checkpoint):
        require(gx.control.status().get("control") == "socketpair", "Missing private control channel")
        gx.keys("f")
        gx.match("cold", reference(args, out, []))
        gx.format()
        gx.keys("7", "7", "enter")
        sentinel = reference(args, out, [77])
        gx.match("before", sentinel)
        gx.command("SERVER")
        time.sleep(0.5)
        for i, (name, source, _) in enumerate(CASES):
            remote = "REF" + chr(ord("A") + i)
            payload = encode_program(source)
            link.send(remote, payload, expected_path="{ HOME }")
            require(directory(link, [remote])[remote] == "Program", f"GX could not compile {name}")
            returned = link.readback(remote)
            rows.append(dict(command=name, source=source, source_sha256=sha256(source.encode()).hexdigest(),
                             remote=remote, transfer_sha256=digest(payload), readback=returned.decode("ascii"),
                             readback_verification=compare_payload(payload, returned).state))
            print(name, "compiled", flush=True)
        link.disconnect()
        gx.match("finish", sentinel)
        for row, (_, _, expected) in zip(rows, CASES):
            gx.command(row["remote"])
            lcd = gx.match(row["remote"], reference(args, out, [77, expected]))
            row.update(stack=[77, expected], lcd_sha256=digest("".join(stack_area(lcd)).encode("ascii")))
            print(row["command"], row["stack"], flush=True)
            gx.keys("backspace")
            gx.match(row["remote"] + "-drop", sentinel)
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0 and checkpoint.stat().st_size, "Orderly shutdown failed")
    return {"model": "HP48GX", "revision": "R", "rom_sha256": ROM_SHA, "engine": "Saturnus v0.12.1",
            "engine_sha256": digest(args.engine.read_bytes()), "stock_reference_sha256": STOCK_SHA,
            "result": "passed", "examples": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    from command_reference import lookup
    for name, source, _ in CASES:
        require(any(example.source == source for example in lookup(name).examples), name + ": example changed")
    out = Path(tempfile.mkdtemp(prefix="reference-", dir=args.output_parent.resolve()))
    print(out, flush=True)
    result = measure(args, out)
    (out / "firmware.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
