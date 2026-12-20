# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the actual 48Link Qt controls using an isolated Saturnus profile."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import zipfile

from PyQt5.QtCore import QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from emulator_setup import EmulatorSetup
from link48 import Window, app_setup
from kermit_trial import middel_tokens


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class GuiTrial:
    def __init__(self, window, output):
        self.window = window
        self.output = output
        self.responses = deque()
        self.error = None
        self.states = []
        window.session.stateChanged.connect(self.states.append)
        self.timer = QTimer(window)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.answer_dialog)
        self.timer.start()

    def answer_dialog(self):
        dialog = QApplication.activeModalWidget()
        if dialog is None:
            return
        try:
            detail = dialog.text() + " " + dialog.informativeText() if isinstance(dialog, QMessageBox) else dialog.windowTitle()
            require(self.responses, "Unexpected dialog: " + detail)
            kind, callback = self.responses.popleft()
            require(isinstance(dialog, kind), "Unexpected dialog: " + detail)
            callback(dialog)
        except Exception as exc:
            self.error = exc
            dialog.reject()

    def wait(self, description, condition, timeout=110):
        deadline = time.monotonic() + timeout
        while True:
            QTest.qWait(30)
            if self.error:
                raise self.error
            if self.window.session.state == "error":
                raise RuntimeError(self.window.log.toPlainText())
            if condition() and not self.responses and not self.window.busy:
                return
            if time.monotonic() > deadline:
                raise RuntimeError(description + "\n" + self.window.log.toPlainText())

    def click(self, button):
        require(button.isEnabled(), "Disabled control: " + button.text())
        button.click()
        if self.error:
            raise self.error

    def state(self, state):
        self.wait("Waiting for " + state, lambda: self.window.session.state == state)

    def select(self, table, name):
        for row in range(table.rowCount()):
            if table.item(row, 0).text() == name:
                table.selectRow(row)
                return
        raise RuntimeError("Missing table row: " + name)

    def send(self, filename, name):
        def enter_name(dialog):
            dialog.setTextValue(name)
            dialog.accept()
        self.select(self.window.pc, filename)
        self.responses.append((QInputDialog, enter_name))
        self.click(self.window.send_btn)
        self.wait("Sending " + name, lambda: name in {item.name for item in self.window.listing.items})

    def receive(self, name, dest):
        self.select(self.window.hp, name)
        self.click(self.window.get_btn)
        self.wait("Receiving " + name, dest.is_file)
        return dest.read_bytes()

    def capture(self, widget, filename):
        require(widget.grab().save(str(self.output / filename)), "Cannot save " + filename)

    def message(self, title, button):
        def respond(dialog):
            require(title in dialog.text(), dialog.text() + " " + dialog.informativeText())
            for candidate in dialog.buttons():
                if candidate.text() == button:
                    candidate.click()
                    return
            raise RuntimeError("Missing button: " + button)
        self.responses.append((QMessageBox, respond))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--binary", type=Path, help="Optional known GX binary object. Otherwise use the GX-compiled MIDDEL.")
    parser.add_argument("--output-parent", type=Path, required=True, help="An existing local directory for fresh runs")
    args = parser.parse_args()
    output = Path(tempfile.mkdtemp(prefix="gui-011a-", dir=args.output_parent.resolve()))
    print(f"Trial directory: {output}", flush=True)
    os.environ["XDG_CONFIG_HOME"] = str(output / "settings")
    os.environ["XDG_DATA_HOME"] = str(output / "data")
    os.environ["LINK48_LANGUAGE"] = "en"
    pc = output / "data" / "48link" / "programs"
    profile = output / "profile"
    profile.mkdir(mode=0o700)
    app = app_setup()
    window = Window()
    ui = GuiTrial(window, output)
    window.show()
    try:
        window.port.setCurrentIndex(window.port.findData("emulator"))

        def setup(dialog):
            dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("stock"))
            dialog.executable.setText(str(args.engine.resolve()))
            dialog.rom.setText(str(args.rom.resolve()))
            dialog.profile.setText(str(profile))
            ui.capture(dialog, "setup.png")
            dialog.accept()

        ui.responses.append((EmulatorSetup, setup))
        ui.click(window.setup_btn)
        window.mode_combo.setCurrentIndex(window.mode_combo.findData("ASC"))
        ui.click(window.start_emulator_btn)
        ui.state("running")
        ui.click(window.connect_btn)
        ui.state("connected")
        # Inspect the real child on Linux while the Kermit connection is active.
        children = Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()
        child, = [Path("/proc", pid) for pid in children
                  if (Path("/proc", pid) / "exe").resolve() == args.engine.resolve()]
        descriptors = [os.readlink(fd) for fd in (child / "fd").iterdir()]
        require(not any(fd.startswith("socket:[") for fd in descriptors), "Unexpected Saturnus socket")
        initial_names = {item.name for item in window.listing.items}
        require(not window.listing.unknown and initial_names.isdisjoint({"MIDDEL", "BYTECOPY"}), "Unexpected initial directory")
        ui.send("MIDDEL.rpl", "MIDDEL")
        ui.select(window.pc, "MIDDEL.rpl")
        def duplicate(dialog):
            dialog.setTextValue("middel")
            dialog.accept()
        ui.responses.append((QInputDialog, duplicate))
        ui.message("File Not Sent", "OK")
        ui.click(window.send_btn)
        ui.wait("Refusing duplicate MIDDEL", lambda: True)
        original = (pc / "MIDDEL.rpl").read_bytes()
        received = ui.receive("MIDDEL", pc / "MIDDEL_1.rpl")
        require(original.splitlines()[0] == received.splitlines()[0] and
                middel_tokens(original) == middel_tokens(received), "User RPL header or tokens changed")
        ui.click(window.connect_btn)
        ui.state("disconnected")
        window.mode_combo.setCurrentIndex(window.mode_combo.findData("BIN"))
        ui.click(window.connect_btn)
        ui.state("connected")
        if args.binary:
            binary = args.binary.read_bytes()
            source = pc / "REFERENCE.hp"
            source.write_bytes(binary)
            window.load_local()
        else:
            source = pc / "MIDDEL.hp"
            binary = ui.receive("MIDDEL", source)
        ui.send(source.name, "BYTECOPY")
        returned = ui.receive("BYTECOPY", pc / "BYTECOPY.hp")
        require(binary == returned, "Binary round trip changed bytes")
        ui.message("Back up the objects", "Continue")
        ui.message("Current Directory Backup", "OK")
        ui.click(window.backup_btn)
        ui.wait("Verifying backup", lambda: any(pc.rglob("EMU_*.zip")))
        archive, = pc.rglob("EMU_*.zip")
        require(archive.parent.parent == pc / "emulator-backups", "Incorrect backup destination")
        with zipfile.ZipFile(archive) as z:
            manifest = json.loads(z.read("manifest.json"))
            require(manifest["target"] == "emulator" and manifest["profile"] == profile.name, "Incorrect backup manifest")
            require(z.read("objects/BYTECOPY.hp") == binary and z.testzip() is None, "Invalid backup payload")
        ui.capture(window, "connected.png")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        ui.click(window.start_emulator_btn)
        ui.state("running")
        ui.click(window.connect_btn)
        ui.state("connected")
        require({item.name for item in window.listing.items} == initial_names | {"MIDDEL", "BYTECOPY"}, "Variables missing after restart")
        recovered = ui.receive("BYTECOPY", pc / "BYTECOPY_1.hp")
        require(recovered == binary, "Persistent binary changed")
        restart_objects = sorted(item.name for item in window.listing.items)
        ui.click(window.connect_btn)
        ui.state("disconnected")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        evidence = {"result": "passed", "qt_platform": app.platformName(), "ascii_bytes": [len(original), len(received)],
                    "binary_bytes": len(binary), "binary_sha256": hashlib.sha256(binary).hexdigest(),
                    "backup": str(archive.relative_to(output)), "restart_objects": restart_objects,
                    "saturnus_socket_descriptors": 0, "states": ui.states}
        (output / "results.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(evidence, indent=2))
    finally:
        (output / "activity.log").write_text(window.log.toPlainText() + "\n", encoding="utf-8")
        window.close()
        deadline = time.monotonic() + 20
        while (window.busy or window.session.active) and time.monotonic() < deadline:
            QTest.qWait(40)
        require(not window.busy and not window.session.active, "Trial shutdown did not finish")


if __name__ == "__main__":
    main()
