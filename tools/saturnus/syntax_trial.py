# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Check highlighted editor snapshots and native HP48GX results in a disposable profile."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import HEADER
from editor_templates_trial import reference
from integrity import compare_payload
from link48 import Window, app_setup
from private_control_trial import ROM_SHA, STOCK_SHA, digest, directory, require, session, stack_area
from rpl_highlighter import CATEGORY_PROPERTY, ESCAPE_PROPERTY

# Only disposable calculator names and self-contained programs belong in this trial.
PROGRAMS = (
    ("SLOC", """«
  @ Test the square of a local value @
  3 → edge
  «
    IF edge SQ 8 > THEN
      edge SQ
    ELSE
      0
    END
  »
»""", 9),
    ("SLOOP", """«
  0  1 4 FOR i
    i +   @ Add the next value
  NEXT
  "DUP IF" SIZE +
  'DUPPER' DROP
»""", 16),
    ("SFLAG", "« 3 TRANSIO 1 FS? 1 FC? + PATH SIZE + »", 2),
    ("SESC", r"\<< \171 9 \131 \187 EVAL 3 \>= \>>", 1),
    ("SCASE", "« 4 → dup « dup DUP SQ + » »", 20),
    ("SQUOTE", r'\<< "A\\" SIZE "DUP@IF" SIZE + \>>', 8),
    ("SNUM", r"\<< # Ah B\->R (3,4) ABS + -1E1 + \>>", 5),
    ("SBOUND", "« 9 → e2 « 1e2 + » :DUP:123 DTAG + »", 133),
)


def visible_styles(page):
    categories = set()
    escaped = False
    block = page.document().firstBlock()
    while block.isValid():
        for span in block.layout().formats():
            category = span.format.property(CATEGORY_PROPERTY)
            if category:
                categories.add(category)
            escaped |= bool(span.format.property(ESCAPE_PROPERTY))
        block = block.next()
    return categories, escaped


def run_trial(args, out):
    app = app_setup()
    win = Window(out / "programs")
    editor = win.edit()
    payloads = {}
    measurements = {}
    seen = set()
    escaped = False
    for name, body, expected in PROGRAMS:
        page = editor.new_document()
        source = HEADER + "\n" + body + "\n"
        page.selectAll()
        page.insertPlainText(source)
        app.processEvents()
        before = editor.transfer_bytes()
        editor.syntax_action.setChecked(False)
        require(not visible_styles(page)[0], "Formatting remained after disabling highlighting")
        editor.syntax_action.setChecked(True)
        app.processEvents()
        categories, has_escape = visible_styles(page)
        require(categories and page.source_text() == source, name + ": editor text changed")
        require(before == editor.transfer_bytes() and page.document().isModified(), name + ": snapshot changed")
        payloads[name] = before
        measurements[name] = {"categories": sorted(categories), "formatted_transfer_escapes": has_escape,
                              "source": source, "transfer_sha256": digest(before)}
        seen |= categories
        escaped |= has_escape
    required = {"program", "control", "loop", "math", "object", "stack", "flag", "directory", "io", "number",
                "string", "operator", "local", "quoted", "comment", "tag"}
    require(required <= seen and escaped, "Missing syntax formats: " + repr(required - seen))
    with session(args, out, "syntax") as (gx, link, proc, checkpoint):
        require(gx.control.status().get("control") == "socketpair", "Missing private control")
        gx.keys("f")
        gx.match("cold", reference(args, out, []))
        gx.format()
        gx.keys("7", "7", "enter")
        sentinel = reference(args, out, [77])
        gx.match("sentinel", sentinel)
        gx.command("SERVER")
        time.sleep(0.5)
        for name, payload in payloads.items():
            link.send(name, payload, expected_path="{ HOME }")
            require(directory(link, [name])[name] == "Program", name + ": GX did not compile a program")
            returned = link.readback(name)
            measurements[name]["readback_t3"] = returned.decode("ascii")
            measurements[name]["readback_comparison"] = compare_payload(payload, returned).state
            print(name, "compiled", flush=True)
        link.disconnect()
        gx.match("after-finish", sentinel)
        for name, _, expected in PROGRAMS:
            gx.command(name)
            rows = gx.match(name, reference(args, out, [77, expected]))
            measurements[name]["matched_stack"] = [77, expected]
            measurements[name]["stack_sha256"] = digest("".join(stack_area(rows)).encode("ascii"))
            print(name, [77, expected], flush=True)
            gx.keys("backspace")
            gx.match(name + "-after-drop", sentinel)
        gx.control.shutdown()
        require(proc.wait(timeout=12) == 0 and checkpoint.stat().st_size, "Orderly shutdown failed")
    return {"result": "passed", "engine": "Saturnus v0.12.1 private control", "engine_sha256": digest(args.engine.read_bytes()),
            "stock_reference_sha256": STOCK_SHA, "rom": "HP48GX revision R", "rom_sha256": ROM_SHA,
            "qt_platform": app.platformName(), "programs": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    require(digest(args.rom.read_bytes()) == ROM_SHA and digest(args.stock.read_bytes()) == STOCK_SHA,
            "Select the verified revision R ROM and stock reference engine")
    out = Path(tempfile.mkdtemp(prefix="highlighted-", dir=args.output_parent.resolve()))
    os.environ.update(XDG_CONFIG_HOME=str(out / "settings"), XDG_DATA_HOME=str(out / "data"), LINK48_LANGUAGE="en")
    print(out, flush=True)
    result = run_trial(args, out)
    (out / "firmware.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
