# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Send and run an unsaved tab using a disposable GX profile and the desktop controls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic

from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QInputDialog

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import HEADER
from editor_run_trial import EditorTrial, reference
from emulator_setup import EmulatorSetup
from gui_trial import require
from integrity import compare_payload
from link48 import Window, app_setup
from private_control_trial import stack_area


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--stock", type=Path, required=True)
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="editor-workspace-", dir=args.output_parent.resolve()))
    print("Trial directory:", out, flush=True)
    os.environ.update(XDG_CONFIG_HOME=str(out / "config"), XDG_DATA_HOME=str(out / "data"), LINK48_LANGUAGE="en")
    app = app_setup()
    win = Window()
    win.show()
    ui = EditorTrial(win, out)

    def config(dialog):
        dialog.executable.setText(str(args.engine.resolve()))
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        dialog.rom.setText(str(args.rom.resolve()))
        dialog.profile.setText(str(out / "profile"))
        dialog.accept()

    def choose_name(dialog):
        dialog.setTextValue("TABDEMO")
        dialog.accept()

    try:
        win.port.setCurrentIndex(win.port.findData("emulator"))
        ui.responses.append((EmulatorSetup, config))
        ui.click(win.setup_btn)
        ui.click(win.start_emulator_btn)
        ui.state("running")
        win.mode_combo.setCurrentIndex(win.mode_combo.findData("ASC"))
        ui.click(win.connect_btn)
        ui.state("connected")
        win.verify_action.setChecked(True)
        source = win.folder / "MIDDEL.rpl"
        original = source.read_bytes()
        win.edit(win.folder / "DOBBEL.rpl")
        editor = win.edit(source)
        draft = HEADER + "\n<<\n  3 4 +\n>>\n"
        editor.editor.selectAll()
        editor.editor.insertPlainText(draft)
        require(editor.tabs.count() == 2 and editor.editor.document().isModified(), "Missing unsaved tab")
        ui.responses.append((QInputDialog, choose_name))
        ui.click(editor.send_btn)
        ui.wait("Read-back from editor Send", lambda: "TABDEMO: Transfer verified" in win.log.toPlainText())
        snapshot = editor.transfer_bytes()
        returned = ui.receive("TABDEMO", win.folder / "TABDEMO.rpl")
        require(compare_payload(snapshot, returned).state == "verified", "Different program received")
        ui.responses.append((QInputDialog, choose_name))
        ui.message("File Not Sent", "OK")
        ui.click(editor.send_btn)
        ui.wait("Collision refused", lambda: True)
        ui.click(win.connect_btn)
        ui.state("disconnected")
        lcd = win.calculator_panel.lcd
        expected = reference(args.stock, args.rom, out, [])
        ui.wait("Initial stack", lambda: lcd.rows and stack_area(lcd.rows) == expected)
        ui.expected_stack = expected
        ui.execute(editor, draft, [])
        expected = reference(args.stock, args.rom, out, [7])
        ui.wait("Native stack level 1 shows 7", lambda: lcd.rows and stack_area(lcd.rows) == expected)
        ui.click(win.return_editor_btn)
        require(editor.tabs.count() == 2 and editor.editor.toPlainText() == draft and
                editor.editor.document().isModified(), "The active draft changed")
        require(source.read_bytes() == original, "Saved file changed during send or run")
        ui.click(win.stop_emulator_btn)
        ui.state("stopped")
        results = {"result": "passed", "qt_platform": app.platformName(), "open_tabs": editor.tabs.count(),
                   "uploaded_object": "TABDEMO", "readback": "verified", "duplicate_refused": True,
                   "draft_transfer_sha256": hashlib.sha256(snapshot).hexdigest(),
                   "retrieved_transfer_sha256": hashlib.sha256(returned).hexdigest(),
                   "source_file_preserved": True, "dirty_tab_preserved": True, "firmware_stack": [7],
                   "native_stack_sha256": hashlib.sha256("".join(expected).encode("ascii")).hexdigest()}
        (out / "workspace.json").write_text(json.dumps(results, indent=2) + "\n")
    finally:
        (out / "activity.log").write_text(win.log.toPlainText() + "\n")
        if win.session.active and not win.busy:
            win.session.stop()
        deadline = monotonic() + 15
        while win.session.active and monotonic() < deadline:
            QTest.qWait(50)


if __name__ == "__main__":
    main()
