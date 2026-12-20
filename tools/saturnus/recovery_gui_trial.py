# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise reviewed cleanup in a new private GX profile using the actual Qt controls."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dialogs import RunProgramDialog
from editor_run_trial import reference
from emulator_setup import EmulatorSetup
from gui_trial import GuiTrial, require
from link48 import Window, app_setup
from panel_trial import host
from private_control_trial import stack_area
from transfer_dialogs import ObjectSelection


class RecoveryTrial(GuiTrial):
    def __init__(self, window, output, expected):
        super().__init__(window, output)
        self.expected = expected
        self.approvals = []

    def answer_dialog(self):
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, RunProgramDialog):
            if not dialog.ready.isEnabled() or stack_area(dialog.lcd.rows) != self.expected:
                return
            try:
                require(self.approvals, "Unexpected calculator readiness prompt")
                dialog.ready.setChecked(True)
                if self.approvals.pop(0):
                    dialog.run_btn.click()
                else:
                    dialog.reject()
            except Exception as exc:
                self.error = exc
                dialog.reject()
            return
        super().answer_dialog()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--rom", type=Path, required=True)
    args.add_argument("--output-parent", type=Path, required=True)
    args.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    args.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    args = args.parse_args()
    out = Path(tempfile.mkdtemp(prefix="recovery-gui-", dir=args.output_parent.resolve()))
    print(out, flush=True)
    os.environ.update(XDG_CONFIG_HOME=str(out / "settings"), XDG_DATA_HOME=str(out / "data"), LINK48_LANGUAGE="en")
    expected = reference(args.stock, args.rom, out, [77])
    app = app_setup()
    win = Window()
    win.resize(1550, 880)
    win.show()
    ui = RecoveryTrial(win, out, expected)

    def setup(dialog):
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        dialog.executable.setText(str(args.engine.resolve()))
        dialog.rom.setText(str(args.rom.resolve()))
        dialog.profile.setText(str(out / "profile"))
        dialog.accept()

    selected = {}
    finished, failed = [], []
    win.program_runner.finished.connect(lambda: finished.append(True))
    win.program_runner.failed.connect(failed.append)
    def choose_program(dialog):
        found = False
        for row in range(dialog.table.rowCount()):
            name = dialog.table.item(row, 0)
            role = dialog.table.item(row, 1).text().lower()
            enabled = bool(name.flags() & Qt.ItemIsUserCheckable)
            if name.text() == "LRXXXXXX":
                require(not enabled, "An unrelated LR object was eligible")
                found = True
            elif role == "program":
                require(enabled, "The interrupted program is not eligible: " + dialog.table.item(row, 2).text())
                selected["program"] = name.text()
                name.setCheckState(Qt.Checked)
            elif role == "driver":
                selected["driver"] = name.text()
        require(found and set(selected) == {"program", "driver"}, "Incomplete preview: " + repr(selected))
        ui.capture(dialog, "cleanup-preview.png")
        dialog.review.click()

    try:
        win.port.setCurrentIndex(win.port.findData("emulator"))
        ui.responses.append((EmulatorSetup, setup))
        ui.click(win.setup_btn)
        ui.click(win.start_emulator_btn)
        ui.state("running")
        for key in (Qt.Key_7, Qt.Key_7, Qt.Key_Return):
            host(win.calculator_panel, key)
        ui.wait("77 on stack", lambda: stack_area(win.calculator_panel.lcd.rows or ()) == expected)
        ui.click(win.connect_btn)
        ui.state("connected")
        ui.send("MIDDEL.rpl", "LRXXXXXX")
        original = ui.receive("LRXXXXXX", win.folder / "LRXXXXXX.rpl")
        ui.click(win.connect_btn)
        ui.state("disconnected")
        ui.select(win.pc, "DOBBEL.rpl")
        ui.click(win.edit_btn)
        ui.approvals = [True, False]
        ui.message("Program run incomplete", "OK")
        ui.click(win.editor_window.run_btn)
        ui.wait("Editor execution declined after upload", lambda: len(failed) == 1)
        require(not finished, "Declined program ran")
        ui.click(win.connect_btn)
        ui.state("connected")
        before = sorted(row.name for row in win.listing.items)
        for decision in ("Cancel", "Continue"):
            ui.responses.append((ObjectSelection, choose_program))
            ui.message("Approve cleanup", decision)
            if decision == "Continue":
                ui.approvals = [True, True]
            win.recovery_action.trigger()
            if decision == "Cancel":
                ui.wait("Cleanup canceled", lambda: win.link and win.session.state == "connected")
                require(before == sorted(row.name for row in win.listing.items), "Declining changed the directory")
            else:
                ui.wait("Firmware cleanup", lambda: bool(finished), timeout=200)
        require(len(failed) == 1 and not ui.approvals, "Cleanup did not complete")
        ui.wait("Preserved stack", lambda: stack_area(win.calculator_panel.lcd.rows or ()) == expected)
        ui.click(win.connect_btn)
        ui.state("connected")
        after = sorted(row.name for row in win.listing.items)
        require(set(before) - set(after) == {selected["program"]} and not set(after) - set(before),
                "Cleanup changed unexpected objects")
        saved = ui.receive("LRXXXXXX", win.folder / "LRXXXXXX_1.rpl")
        require(original == saved, "Unrelated LR object changed")
        ui.click(win.connect_btn)
        ui.state("disconnected")
        ui.click(win.stop_emulator_btn)
        ui.state("stopped")
        result = {"result":"passed", "qt_platform":app.platformName(), "before":before, "after":after,
                  "selected":selected, "declined_cleanup_no_change":True, "stack_77_preserved":True,
                  "unrelated_ascii_sha256":sha256(saved).hexdigest()}
        (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result), flush=True)
    finally:
        (out / "activity.log").write_text(win.log.toPlainText())
        if win.session.active:
            from time import monotonic
            from PyQt5.QtTest import QTest
            win.session.stop()
            deadline = monotonic() + 15
            while win.session.active and monotonic() < deadline:
                QTest.qWait(40)


if __name__ == "__main__":
    main()
