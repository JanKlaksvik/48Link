# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the dock and real GX through visible 48Link controls on a local desktop."""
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
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAbstractButton, QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from calculator_panel import LCD_INK
from gui_trial import GuiTrial, require
from emulator_setup import EmulatorSetup
from link48 import Window, app_setup
from kermit_trial import middel_tokens
from private_control_trial import references, stack_area


def stack_digest(rows):
    return sha256("".join(stack_area(rows)).encode("ascii")).hexdigest()


def mouse(button):
    require(button.isVisible() and button.isEnabled(), "Unavailable control: " + button.text())
    QTest.mousePress(button, Qt.LeftButton)
    QTest.qWait(85)
    QTest.mouseRelease(button, Qt.LeftButton)
    QTest.qWait(140)


def host(dock, key):
    target = dock.lcd
    if not target.hasFocus():
        dock.window().activateWindow()
        QTest.mouseClick(target, Qt.LeftButton)
        QTest.qWait(60)
    QTest.keyPress(target, key)
    QTest.qWait(85)
    QTest.keyRelease(target, key)
    QTest.qWait(140)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--stock", type=Path, default=Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus")
    parser.add_argument("--engine", type=Path, default=Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus")
    parser.add_argument("--binary", type=Path, required=True, help="A known binary GX object to send under BYTECOPY")
    parser.add_argument("--theme", choices=["Yaru", "Yaru-dark"], required=True)
    parser.add_argument("--output-parent", type=Path, required=True)
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix="panel-", dir=args.output_parent.resolve()))
    print("Trial directory:", out, flush=True)
    os.environ.update(XDG_CONFIG_HOME=str(out / "settings"), XDG_DATA_HOME=str(out / "data"),
                      GTK_THEME=args.theme, LINK48_LANGUAGE="en")
    ref = references(args, out)
    dup = out / "reference-dup.keys"
    dup.write_text("wait-idle 60000\nf\n6\nenter\nenter\n")
    dup_screen = out / "reference-dup.txt"
    subprocess.run([args.stock, "run", "--model", "48gx", "--rom", args.rom,
                    "--keys", dup, "--screen", dup_screen], check=True, timeout=30,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ref["dup"] = dup_screen.read_text().splitlines()
    app = app_setup()
    window = Window()
    ui = GuiTrial(window, out)
    window.resize(1560, 900)
    window.show()
    dock = window.calculator_panel
    pc = window.folder
    hashes = {}

    def match(label, expected):
        rows = ref[expected]
        def matches():
            current = dock.lcd.rows
            return current and stack_area(current) == stack_area(rows)
        try:
            ui.wait(label, matches, timeout=12)
        except Exception:
            (out / (label + "-unexpected.txt")).write_text("\n".join(dock.lcd.rows or []))
            raise
        hashes[label] = stack_digest(dock.lcd.rows)

    def setup(dialog):
        dialog.engine_combo.setCurrentIndex(dialog.engine_combo.findData("private"))
        dialog.executable.setText(str(args.engine.resolve()))
        dialog.rom.setText(str(args.rom.resolve()))
        dialog.profile.setText(str(out / "profile"))
        dialog.accept()

    try:
        window.port.setCurrentIndex(window.port.findData("emulator"))
        ui.responses.append((EmulatorSetup, setup))
        ui.click(window.setup_btn)
        ui.click(window.start_emulator_btn)
        ui.state("running")
        if not dock.isVisible():
            ui.click(window.panel_btn)
        ui.wait("Calculator panel interactive", lambda: dock.isVisible() and dock.buttons["enter"].isEnabled())
        match("empty", "empty")
        dark = app.palette().window().color().lightness() < 128
        require(dark == (args.theme == "Yaru-dark"), "Qt palette does not match requested desktop theme")
        engine, = [Path("/proc", pid) for pid in Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()
                   if (Path("/proc", pid) / "exe").resolve() == args.engine.resolve()]
        descriptors = [os.readlink(fd) for fd in (engine / "fd").iterdir()]
        require(sum(item.startswith("socket:[") for item in descriptors) == 1, "Unexpected engine sockets")
        for key in [Qt.Key_2, Qt.Key_Return, Qt.Key_4, Qt.Key_Plus]:
            host(dock, key)
        match("arithmetic", "six")
        host(dock, Qt.Key_Return)
        match("duplicate", "dup")
        host(dock, Qt.Key_Backspace)
        match("drop", "six")
        for name in ["backspace", "3", "enter", "leftshift", "sqrt"]:
            mouse(dock.buttons[name])
        match("square", "nine")
        for name in ["2", "rightshift", "sqrt"]:
            mouse(dock.buttons[name])
        match("root", "three")
        for name in ["backspace", "2", "enter", "4", "enter"]:
            mouse(dock.buttons[name])
        match("before-finish", "operands")
        print("LCD, stack, physical keyboard and shifts passed", flush=True)
        ui.click(window.connect_btn)
        ui.state("connected")
        require(not dock.buttons["alpha"].isEnabled(), "Calculator keyboard active during SERVER")
        ui.send("MIDDEL.rpl", "MIDDEL")
        source = (pc / "MIDDEL.rpl").read_bytes()
        returned = ui.receive("MIDDEL", pc / "MIDDEL_1.rpl")
        require(source.splitlines()[0] == returned.splitlines()[0] and middel_tokens(source) == middel_tokens(returned),
                "User RPL changed")
        ui.capture(window, "kermit.png")
        ui.click(dock.return_button)
        ui.state("disconnected")
        match("after-finish", "operands")
        for name in ["alpha", "alpha"]:
            mouse(dock.buttons[name])
        for letter in "MIDDEL":
            host(dock, getattr(Qt, "Key_" + letter))
        host(dock, Qt.Key_Return)
        match("middel", "three")
        ui.capture(window, "docked.png")
        close_button = dock.findChild(QAbstractButton, "qt_dockwidget_closebutton")
        mouse(close_button)
        require(not dock.isVisible(), "Dock stayed visible after Close")
        ui.click(window.panel_btn)
        match("reopened", "three")
        float_button = dock.findChild(QAbstractButton, "qt_dockwidget_floatbutton")
        mouse(float_button)
        require(dock.isFloating(), "Dock did not detach")
        dock.resize(490, 765)
        QTest.qWait(300)
        match("floating", "three")
        scales = {}
        for choice in (2, 3, 4, 0):
            dock.scale_combo.setCurrentIndex(dock.scale_combo.findData(choice))
            QTest.qWait(180)
            frame = dock.lcd.rows
            pixmap = dock.lcd.grab()
            scale = dock.lcd.pixel_scale()
            if choice:
                require(scale == choice, "Incorrect LCD zoom")
            device_scale = int(scale * pixmap.devicePixelRatioF() + 1e-6)
            img = pixmap.toImage().convertToFormat(QImage.Format_RGB32)
            ink = LCD_INK.rgb().to_bytes(4, sys.byteorder)
            count = img.bits().asstring(img.sizeInBytes()).count(ink)
            require(count == sum(row.count("#") for row in frame) * device_scale ** 2,
                    "Rendered pixels do not match the native LCD at the chosen scale")
            scales[str(choice or "auto")] = scale
        dock.resize(490, 765)
        QTest.qWait(180)
        ui.capture(dock, "detached.png")
        mouse(float_button)
        require(not dock.isFloating(), "Dock did not reattach")
        match("redocked", "three")
        print("ASC, FINISH, MIDDEL, close/reopen and detach/redock passed", flush=True)
        window.mode_combo.setCurrentIndex(window.mode_combo.findData("BIN"))
        ui.click(window.connect_btn)
        ui.state("connected")
        binary = args.binary.read_bytes()
        (pc / "REFERENCE.hp").write_bytes(binary)
        window.load_local()
        ui.send("REFERENCE.hp", "BYTECOPY")
        received = ui.receive("BYTECOPY", pc / "BYTECOPY.hp")
        require(received == binary, "Binary bytes changed")
        ui.click(window.connect_btn)
        ui.state("disconnected")
        match("binary-finish", "three")
        require((engine / "exe").resolve() == args.engine.resolve(), "Emulator process changed during FINISH")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        ui.click(window.start_emulator_btn)
        ui.state("running")
        match("restart", "three")
        ui.click(window.stop_emulator_btn)
        ui.state("stopped")
        report = {"result": "passed", "theme": args.theme, "palette": app.palette().window().color().name(),
                  "qt_platform": app.platformName(), "keys": len(dock.buttons), "states": ui.states, "lcd_scales": scales,
                  "engine_sha256": sha256(args.engine.read_bytes()).hexdigest(), "same_pid_through_finish": True,
                  "stack_region_sha256": hashes, "ascii_bytes": [len(source), len(returned)],
                  "binary_bytes": len(received), "binary_sha256": sha256(received).hexdigest()}
        (out / "results.json").write_text(json.dumps(report, indent=2) + "\n")
        print("BIN round trip and restart passed", flush=True)
    finally:
        (out / "activity.log").write_text(window.log.toPlainText() + "\n")
        window.close()
        deadline = time.monotonic() + 20
        while (window.busy or window.session.active) and time.monotonic() < deadline:
            QTest.qWait(40)
        require(not window.busy and not window.session.active, "Shutdown did not finish")


if __name__ == "__main__":
    main()
