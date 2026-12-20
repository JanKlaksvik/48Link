# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Verify editor runs against native GX stack pixels, using a disposable desktop session."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dialogs import RunProgramDialog
from emulator_setup import EmulatorSetup
from gui_trial import GuiTrial, require
from link48 import Window, app_setup
from panel_trial import host
from private_control_trial import lcd_rows, stack_area


def reference(stock, rom, out, levels):
    """Independent reference: key the expected numbers into an unmodified GX."""
    keys = ["wait-idle 60000", "f"]
    for value in levels:
        keys.extend([*str(value), "enter"])
    script = out / "reference.keys"
    screen = out / "reference.txt"
    script.write_text("\n".join(keys) + "\n", encoding="ascii")
    subprocess.run([stock, "run", "--model", "48gx", "--rom", rom, "--keys", script, "--screen", screen],
                   check=True, timeout=30, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    return stack_area(lcd_rows(screen.read_text(encoding="ascii").splitlines()))


class EditorTrial(GuiTrial):
    def __init__(self, window, out):
        super().__init__(window, out)
        self.run_answers = []
        self.capture_options = False
        self.decline = False
        self.expected_stack = None
        self.errors = []
        self.success = []
        window.program_runner.failed.connect(self.errors.append)
        window.program_runner.finished.connect(lambda: self.success.append(True))

    def answer_dialog(self):
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, RunProgramDialog):
            try:
                require(self.run_answers, "Unexpected readiness prompt")
                values = self.run_answers[0]
                if values is not None:
                    if values:
                        dialog.with_inputs.setChecked(True)
                        dialog.inputs.setPlainText("\n".join(values))
                    else:
                        dialog.existing.setChecked(True)
                if not dialog.ready.isEnabled() or stack_area(dialog.lcd.rows) != self.expected_stack:
                    return
                dialog.ready.setChecked(True)
                if not dialog.run_btn.isEnabled():
                    return
                if self.capture_options and values is not None:
                    self.capture(dialog, "editor-run-options.png")
                    self.capture_options = False
                self.run_answers.pop(0)
                if self.decline:
                    dialog.reject()
                else:
                    dialog.run_btn.click()
            except Exception as error:
                self.error = error
                dialog.reject()
            return
        super().answer_dialog()

    def execute(self, editor, text, inputs, use_menu=False, expected_error=None):
        editor.editor.selectAll()
        editor.editor.insertPlainText(text)
        require(editor.editor.document().isModified(), "The draft is not marked as edited")
        self.run_answers = [inputs, None]
        count = len(self.success)
        error_count = len(self.errors)
        if expected_error:
            self.message("Program run incomplete", "OK")
        if use_menu:
            self.window.run_program_action.trigger()
        else:
            self.click(editor.run_btn)
        self.wait("Awaiting firmware completion", lambda: len(self.errors) > error_count or len(self.success) > count, timeout=210)
        if expected_error:
            require(len(self.success) == count and self.errors[error_count:] == [expected_error], str(self.errors))
        else:
            require(len(self.errors) == error_count, str(self.errors))
        require(not self.run_answers, "Missing readiness prompt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--binary", type=Path, help="Known GX binary object for a preservation check")
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--readiness-only", action="store_true", help="Check canceled and invalid drafts without transfer")
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    if not args.readiness_only and args.binary is None:
        parser.error("the full transfer trial requires --binary")
    out = Path(tempfile.mkdtemp(prefix="editor-", dir=args.output_parent.resolve()))
    print("Trial directory:", out, flush=True)
    os.environ.update(XDG_CONFIG_HOME=str(out / "settings"), XDG_DATA_HOME=str(out / "data"), LINK48_LANGUAGE="en")
    app = app_setup()
    window = Window()
    window.resize(1500, 875)
    window.show()
    ui = EditorTrial(window, out)
    dock = window.calculator_panel
    checks = {}

    def setup(dialog):
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        dialog.executable.setText(str(args.engine.resolve()))
        dialog.rom.setText(str(args.rom.resolve()))
        dialog.profile.setText(str(out / "profile"))
        dialog.accept()

    def match(label, levels):
        expected = reference(args.stock, args.rom, out, levels)
        try:
            ui.wait(label, lambda: dock.lcd.rows and stack_area(dock.lcd.rows) == expected, timeout=20)
        except Exception:
            if dock.lcd.rows:
                (out / (label + "-unexpected.txt")).write_text("\n".join(dock.lcd.rows))
            raise
        ui.expected_stack = expected
        checks[label] = {"stack_in_entry_order": levels,
                         "native_stack_sha256": sha256("".join(expected).encode("ascii")).hexdigest()}
        print(label, levels, flush=True)

    try:
        window.port.setCurrentIndex(window.port.findData("emulator"))
        ui.responses.append((EmulatorSetup, setup))
        ui.click(window.setup_btn)
        ui.click(window.start_emulator_btn)
        ui.state("running")
        ui.wait("Live calculator panel", lambda: dock.isVisible() and dock.buttons["enter"].isEnabled())
        match("cold-start", [])
        for key in (Qt.Key_7, Qt.Key_7, Qt.Key_Return):
            host(dock, key)
        match("unrelated-stack-value", [77])
        if args.readiness_only:
            source = window.folder / "DOBBEL.rpl"
            original = source.read_bytes()
            ui.select(window.pc, source.name)
            ui.click(window.edit_btn)
            editor = window.editor_window
            editor.editor.selectAll()
            editor.editor.insertPlainText("<< + 2 / >>")
            ui.capture(editor, "editor-draft.png")
            ui.run_answers = [["2", "4"]]
            ui.capture_options = ui.decline = True
            ui.click(editor.run_btn)
            ui.wait("Cancel before sending", lambda: not ui.run_answers and window.run_dialog is None)
            require(not ui.success and not ui.errors and not window.program_runner.active, "Unexpected run")
            match("after-declining", [77])
            editor.editor.selectAll()
            editor.editor.insertPlainText("<< 2")
            ui.message("Cannot run this program", "OK")
            ui.click(editor.run_btn)
            require(not window.run_dialog and not window.program_runner.active, "Incomplete source accepted")
            match("after-invalid-source", [77])
            require(source.read_bytes() == original, "Draft validation changed the saved program")
            ui.click(window.stop_emulator_btn)
            ui.state("stopped")
            print("Canceled readiness and invalid source preserved the stack and saved file", flush=True)
            return
        binary = args.binary.read_bytes()
        (window.folder / "REFERENCE.hp").write_bytes(binary)
        window.load_local()
        window.mode_combo.setCurrentIndex(window.mode_combo.findData("BIN"))
        ui.click(window.connect_btn)
        ui.state("connected")
        ui.send("REFERENCE.hp", "KEEPDATA")
        ui.click(window.connect_btn)
        ui.state("disconnected")
        source = window.folder / "DOBBEL.rpl"
        original = source.read_bytes()
        ui.select(window.pc, source.name)
        ui.click(window.edit_btn)
        editor = window.editor_window
        ui.capture_options = True
        cases = (("average", "<< + 2 / >>", ["2", "4"], [77, 3]),
                 ("double", "« 2 * »", [], [77, 3, 10]),
                 ("pythagoras", "« SQ SWAP SQ + √ »", ["3", "4"], [77, 3, 10, 5]))
        for label, text, inputs, levels in cases:
            if label == "double":
                host(dock, Qt.Key_5)
                host(dock, Qt.Key_Return)
                match("existing-input", [77, 3, 5])
            if editor.isHidden():
                ui.click(window.return_editor_btn)
            require(editor.isVisible() and editor.run_btn.isVisible(), "The draft did not reopen in the editor")
            ui.execute(editor, text, inputs, use_menu=label == "double")
            match(label, levels)
            require(editor.editor.toPlainText() == text, "The unsaved draft changed")
            require(source.read_bytes() == original, "The original editor file changed")
            if label in ("average", "pythagoras"):
                ui.capture(window, "editor-" + label + ".png")
        window.mode_combo.setCurrentIndex(window.mode_combo.findData("BIN"))
        ui.click(window.connect_btn)
        ui.state("connected")
        final_objects = sorted(item.name for item in window.listing.items)
        require(final_objects == ["IOPAR", "KEEPDATA"], "Unexpected directory contents after runs: " + repr(final_objects))
        retrieved = ui.receive("KEEPDATA", window.folder / "KEEPDATA.hp")
        require(retrieved == binary, "Unrelated object changed")
        ui.click(window.connect_btn)
        ui.state("disconnected")
        match("after-final-finish", [77, 3, 10, 5])
        ui.click(window.return_editor_btn)
        ui.execute(editor, '<< "ABC" 1 - >>', [], expected_error="Calculator error: Bad Argument Type")
        require(source.read_bytes() == original, "Firmware error changed the saved editor file")
        ui.click(window.connect_btn)
        ui.state("connected")
        require(sorted(item.name for item in window.listing.items) == final_objects,
                "Temporary objects survived the firmware error")
        ui.click(window.connect_btn)
        ui.state("disconnected")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        result = {"result": "passed", "qt_platform": app.platformName(), "program_runs": len(ui.success), "firmware_errors": ui.errors,
                  "engine_sha256": sha256(args.engine.read_bytes()).hexdigest(), "native_lcd_matches": checks,
                  "unrelated_binary_bytes": len(binary), "unrelated_binary_sha256": sha256(binary).hexdigest(),
                  "original_editor_file_sha256": sha256(original).hexdigest(), "unsaved_draft_preserved": True,
                  "final_directory_objects": final_objects}
        (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    finally:
        (out / "activity.log").write_text(window.log.toPlainText() + "\n")
        if window.session.active and not window.busy:
            window.session.stop()
        deadline = time.monotonic() + 15
        while window.session.active and time.monotonic() < deadline:
            QTest.qWait(50)


if __name__ == "__main__":
    main()
