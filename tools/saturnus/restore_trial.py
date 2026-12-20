# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise Send verification and controlled restoration on a disposable real GX."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from zipfile import ZipFile, ZIP_DEFLATED
from unittest.mock import patch

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QDialogButtonBox, QFileDialog, QInputDialog, QLineEdit, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core import rpl
from emulator_setup import EmulatorSetup
from gui_trial import GuiTrial, require
from link48 import Window, app_setup
from panel_trial import host, mouse
from transfer_dialogs import ObjectSelection
from integrity_trial import interrupt_ack
from transport import EmulatorKermit


def restore_with_interruption(window, ui, archive, choose_file, connect):
    """Drop the actual GX end-of-transaction acknowledgement for the first object."""
    sent = []
    errors = []
    send = EmulatorKermit.send
    def record_send(client, name, data, **kwargs):
        sent.append(name)
        return send(client, name, data, **kwargs)

    def two_objects(dialog):
        for row in range(dialog.table.rowCount()):
            item = dialog.table.item(row, 0)
            if item.text() in {"BYTECOPY", "MIDDEL"}:
                require(bool(item.flags() & Qt.ItemIsUserCheckable), "Test destination is already occupied")
                item.setCheckState(Qt.Checked)
        require(dialog.selected_names() == ("BYTECOPY", "MIDDEL"), "Unexpected restore order")
        ui.click(dialog.review)

    def incomplete(box):
        require("Operation Incomplete" in box.text(), "Missing interruption report")
        errors.append(box.informativeText())
        box.buttons()[0].click()

    with patch.object(EmulatorKermit, "send", record_send):
        real = window.link
        with interrupt_ack(real, real.emulator_profile, 0) as (relay, observation):
            # The real GUI restore uses the private test relay for this connection only.
            window.link = relay
            choose_file(archive)
            ui.responses.append((ObjectSelection, two_objects))
            ui.message("Confirm restoration", "Continue")
            ui.responses.append((QMessageBox, incomplete))
            window.restore_action.trigger()
            ui.state("uncertain")
        require(observation["fault"] == "B" and sent == ["BYTECOPY"], "Wrong interrupt or duplicate upload")
        require(len(errors) == 1 and all(word in errors[0] for word in
                ("stopped at BYTECOPY", "Verified: None", "after this object: MIDDEL")), repr(errors))
        ui.message("Return to the Calculator?", "Continue")
        ui.click(window.calculator_panel.return_button)
        ui.state("disconnected")
        connect("BIN")
        require({i.name for i in window.listing.items} == {"BYTECOPY"}, "Unexpected post-fault directory")
        require(window.pending_names() == ["BYTECOPY"], "Inspection was not bound to the first attempted object")
        def inspect(dialog):
            require(dialog.textValue() == "BYTECOPY", "Unexpected inspection selection")
            dialog.accept()
        ui.responses.append((QInputDialog, inspect))
        window.inspect_action.trigger()
        ui.wait("Read-only reconciliation", lambda: not window.pending_names())
        inspection_log = window.log.toPlainText().split("Operation incomplete:")[-1]
        with ZipFile(archive) as z:
            digest = hashlib.sha256(z.read("objects/BYTECOPY.hp")).hexdigest()
        require("The inspection was read-only." in inspection_log and digest in inspection_log,
                "Missing read-only verification of the archived bytes")
        require(sent == ["BYTECOPY"], "Inspection resent a file")
    return {"result": "passed", "selected": ["BYTECOPY", "MIDDEL"], "send_calls": sent,
            "verified_before_interruption": [], "affected": "BYTECOPY", "not_attempted": ["MIDDEL"],
            "directory_after_reconnect": sorted(i.name for i in window.listing.items),
            "read_only_reconciliation": "verified", "read_back_sha256": digest,
            "partial_restore_message": errors[0], "ack_observation": observation}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True, help="A genuine HP48GX binary object")
    parser.add_argument("--engine", type=Path, default=Path.home()/"48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--interrupt-restore", action="store_true",
                        help="Withhold the first final ACK of a two-object restore and inspect on reconnect")
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="restore-", dir=args.output_parent.resolve()))
    print("Trial directory:", out, flush=True)
    os.environ.update(XDG_CONFIG_HOME=str(out/"settings"), XDG_DATA_HOME=str(out/"data"), LINK48_LANGUAGE="en")
    app = app_setup()
    window = Window()
    window.resize(1480, 860)
    window.show()
    ui = GuiTrial(window, out)
    previews = []

    def setup(dialog):
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        dialog.executable.setText(str(args.engine.resolve()))
        dialog.rom.setText(str(args.rom.resolve()))
        dialog.profile.setText(str(out/"profile"))
        dialog.accept()

    def choose(path):
        def choose_file(dialog):
            filename = dialog.findChild(QLineEdit, "fileNameEdit")
            filename.setText(str(path))
            QTest.qWait(80)
            buttons = dialog.findChild(QDialogButtonBox)
            ui.click(buttons.button(QDialogButtonBox.Open))
        ui.responses.append((QFileDialog, choose_file))

    def connect(mode):
        if window.session.state == "connected":
            ui.click(window.connect_btn)
            ui.state("disconnected")
        window.mode_combo.setCurrentIndex(window.mode_combo.findData(mode))
        ui.click(window.connect_btn)
        ui.state("connected")

    def names():
        return {entry.name for entry in window.listing.items}

    def preview(dialog):
        offered = {}
        for index in range(dialog.table.rowCount()):
            item = dialog.table.item(index, 0)
            offered[item.text()] = bool(item.flags() & Qt.ItemIsUserCheckable)
            if item.text() == "BYTECOPY":
                item.setCheckState(Qt.Checked)
        require(offered == {"MIDDEL": False, "IOPAR": False, "BYTECOPY": True, "DIRGO": True},
                "Unexpected availability in preview: " + repr(offered))
        previews.append(offered)
        ui.click(dialog.review)

    def restore(decision):
        choose(archive)
        ui.responses.append((ObjectSelection, preview))
        ui.message("Confirm restoration", decision)
        window.restore_action.trigger()

    try:
        window.port.setCurrentIndex(window.port.findData("emulator"))
        ui.responses.append((EmulatorSetup, setup))
        ui.click(window.setup_btn)
        ui.click(window.start_emulator_btn)
        ui.state("running")
        window.verify_action.setChecked(True)
        pc = window.folder
        binary = args.binary.read_bytes()
        (pc/"REFERENCE.hp").write_bytes(binary)
        (pc/"DIRGO.rpl").write_bytes(rpl(r"\<< 'WORK' CRDIR WORK \>>"))
        window.load_local()
        connect("ASC")
        ui.send("MIDDEL.rpl", "MIDDEL")
        require("MIDDEL: Transfer verified" in window.log.toPlainText(), "No User RPL verification")
        # The helper is solely for preparing a subdirectory on this trial's profile.
        ui.send("DIRGO.rpl", "DIRGO")
        connect("BIN")
        ui.send("REFERENCE.hp", "BYTECOPY")
        require("BYTECOPY: Transfer verified" in window.log.toPlainText(), "No binary verification")
        ui.message("Back up the objects", "Continue")
        ui.message("Current Directory Backup", "OK")
        ui.click(window.backup_btn)
        ui.wait("Backup", lambda: any(pc.rglob("EMU_*.zip")))
        archive, = pc.rglob("EMU_*.zip")
        print("ASCII and binary uploads verified; backup created", flush=True)
        choose(archive)
        ui.message("Backup archive verified", "OK")
        window.check_archive_action.trigger()
        ui.wait("Verify archive", lambda: True)
        corrupt = out/"corrupt.zip"
        with ZipFile(archive) as src, ZipFile(corrupt, "w", ZIP_DEFLATED) as dest:
            for name in src.namelist():
                data = src.read(name)
                if name == "objects/BYTECOPY.hp":
                    data = data[:-1] + bytes([data[-1] ^ 1])
                dest.writestr(name, data)
        choose(corrupt)
        ui.message("Backup review incomplete", "OK")
        window.restore_action.trigger()
        ui.wait("Reject damaged object before selection", lambda: True)
        require("integrity check failed for BYTECOPY" in window.log.toPlainText(), "Damaged payload accepted")
        print("Archive verified; damaged payload rejected", flush=True)
        ui.click(window.connect_btn)
        ui.state("disconnected")
        dock = window.calculator_panel
        for key in ("alpha", "alpha"):
            mouse(dock.buttons[key])
        for letter in "DIRGO":
            host(dock, getattr(Qt, "Key_" + letter))
        host(dock, Qt.Key_Return)
        connect("BIN")
        require(window.listing.path == "{ HOME WORK }", "Wrong destination: " + window.listing.path)
        if args.interrupt_restore:
            result = restore_with_interruption(window, ui, archive, choose, connect)
        else:
            # Store different content under the archived program's name.
            ui.send("REFERENCE.hp", "MIDDEL")
            before = names()
            restore("Cancel")
            ui.wait("Decline restoration", lambda: True)
            ui.click(window.refresh_btn)
            ui.wait("Re-list after declined confirmation", lambda: True)
            require(before == names(), "Declined restore changed directory")
            restore("Continue")
            ui.wait("Verify selected restoration", lambda: "BYTECOPY" in names())
            require(names() == before | {"BYTECOPY"}, "An unselected object was written")
            returned = ui.receive("BYTECOPY", pc/"BYTECOPY.hp")
            collision = ui.receive("MIDDEL", pc/"MIDDEL.hp")
            require(returned == collision == binary, "Selected or colliding object differs")
            require("DIRGO" not in names(), "Unselected program was restored")
            result = {"result": "passed", "qt_platform": app.platformName(), "directory": window.listing.path,
                      "preview_available": previews[-1], "preview_count": len(previews),
                      "before_restore": sorted(before), "after_restore": sorted(names()),
                      "canceled_restore_preserved_directory": True, "corrupt_payload_rejected": True,
                      "binary_bytes": len(binary), "restored_sha256": hashlib.sha256(returned).hexdigest(),
                      "colliding_object_sha256": hashlib.sha256(collision).hexdigest(),
                      "upload_verified": ["MIDDEL (User RPL tokens)", "BYTECOPY (binary)"]}
        ui.click(window.connect_btn)
        ui.state("disconnected")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        (out/"results.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2), flush=True)
    finally:
        (out/"activity.log").write_text(window.log.toPlainText() + "\n")
        if window.session.active and not window.busy:
            window.session.stop()
        until = time.monotonic() + 15
        while window.session.active and time.monotonic() < until:
            QTest.qWait(40)


if __name__ == "__main__":
    main()
