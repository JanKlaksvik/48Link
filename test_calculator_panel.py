# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Real Qt dock, display-pixel and keyboard-boundary checks (no emulator)."""
import itertools
import unittest

from PyQt5.QtCore import QEvent, Qt
from PyQt5.QtGui import QImage, QKeyEvent
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QLineEdit, QMainWindow

from calculator_panel import CalculatorDock, CalculatorLCD, LCD_GREEN, LCD_INK


# Independent plain-text reference from v0.12.1 hp48gx.rs SkinKey names.
GX_ROWS = (
    "a b c d e f", "mth prg cst var up nxt", "quote sto eval left down right",
    "sin cos tan sqrt power inv", "enter neg eex del backspace", "alpha 7 8 9 divide",
    "leftshift 4 5 6 multiply", "rightshift 1 2 3 minus", "on 0 point space plus",
)


class CalculatorPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QMainWindow()
        self.window.resize(820, 685)
        self.edit = QLineEdit()
        self.window.setCentralWidget(self.edit)
        self.panel = CalculatorDock(self.window)
        self.window.addDockWidget(Qt.RightDockWidgetArea, self.panel)
        self.panel.set_mode("calculator")
        self.window.show()
        self.app.processEvents()
        self.down = QSignalSpy(self.panel.keyDown)
        self.up = QSignalSpy(self.panel.keyUp)

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_all_49_physical_buttons_have_separate_press_release(self):
        names = " ".join(GX_ROWS).split()
        self.assertEqual(list(self.panel.buttons), names)
        for name in names:
            cap = self.panel.buttons[name]
            self.assertTrue(cap.accessibleName())
            QTest.mousePress(cap, Qt.LeftButton)
            self.assertTrue(cap.isDown())
            QTest.mouseRelease(cap, Qt.LeftButton)
            self.assertFalse(cap.isDown())
        self.assertEqual([item[0] for item in self.down], names)
        self.assertEqual([item[0] for item in self.up], names)

    def test_keyboard_operators_alpha_and_arrows_gated_by_focus(self):
        self.panel.lcd.setFocus()
        pairs = ((Qt.Key_2, "2"), (Qt.Key_Plus, "plus"), (Qt.Key_Minus, "minus"),
                 (Qt.Key_Slash, "divide"), (Qt.Key_Asterisk, "multiply"), (Qt.Key_Return, "enter"),
                 (Qt.Key_Backspace, "backspace"), (Qt.Key_Left, "left"), (Qt.Key_Up, "up"),
                 (Qt.Key_Right, "right"), (Qt.Key_Down, "down"), (Qt.Key_Escape, "on"),
                 (Qt.Key_F7, "alpha"), (Qt.Key_M, "quote"), (Qt.Key_Z, "eex"),
                 (Qt.Key_F8, "leftshift"), (Qt.Key_F9, "rightshift"), (Qt.Key_F6, "f"))
        for code, name in pairs:
            QTest.keyPress(self.panel.lcd, code)
            self.assertEqual(self.down[-1], [name])
            QTest.keyRelease(self.panel.lcd, code)
            self.assertEqual(self.up[-1], [name])
        self.edit.setFocus()
        QTest.keyClicks(self.edit, "456")
        self.assertEqual(self.edit.text(), "456")
        self.assertEqual(len(self.down), len(pairs))

    def test_key_autorepeat_and_modified_desktop_shortcuts(self):
        self.panel.body.setFocus()
        QTest.keyPress(self.panel.body, Qt.Key_2)
        for kind in (QEvent.KeyRelease, QEvent.KeyPress):
            self.app.sendEvent(self.panel.body, QKeyEvent(kind, Qt.Key_2, Qt.NoModifier, "2", True))
        QTest.keyRelease(self.panel.body, Qt.Key_2)
        QTest.keyClick(self.panel.body, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(list(self.down), [["2"]])
        self.assertEqual(list(self.up), [["2"]])

    def test_focus_loss_hide_and_active_transfer_release_held_keys(self):
        self.panel.body.setFocus()
        QTest.keyPress(self.panel.body, Qt.Key_F8)
        self.edit.setFocus()
        self.assertEqual(list(self.up), [["leftshift"]])
        self.panel.body.setFocus()
        QTest.keyPress(self.panel.body, Qt.Key_F7)
        self.panel.hide()
        self.assertEqual(self.up[-1], ["alpha"])
        self.panel.show()
        self.panel.body.setFocus()
        QTest.keyPress(self.panel.body, Qt.Key_5)
        self.panel.set_mode("transfer")
        self.assertEqual(self.up[-1], ["5"])
        QTest.keyClick(self.panel.body, Qt.Key_8)
        QTest.mouseClick(self.panel.buttons["1"], Qt.LeftButton)
        self.assertEqual(list(self.down), [["leftshift"], ["alpha"], ["5"]])

    def test_server_return_and_uncertain_modes(self):
        returned = QSignalSpy(self.panel.returnRequested)
        for mode in ("server", "uncertain"):
            self.panel.set_mode(mode)
            self.assertTrue(self.panel.return_button.isVisible())
            self.assertFalse(any(cap.isEnabled() for cap in self.panel.buttons.values()))
            QTest.mouseClick(self.panel.return_button, Qt.LeftButton)
        self.assertEqual(len(returned), 2)
        for mode in ("transfer", "unavailable", "starting", "stopping", "stopped", "error"):
            self.panel.set_mode(mode)
            self.assertFalse(self.panel.return_button.isVisible())
            self.assertFalse(self.panel.buttons["on"].isEnabled())

    def test_native_frame_letterboxing_and_crisp_integer_scales(self):
        lcd = CalculatorLCD()
        rows = ["#" + "." * 129 + "#"] + ["." * 131] * 62 + ["." * 130 + "#"]
        self.assertTrue(lcd.set_frame(rows))
        self.assertFalse(lcd.set_frame(["!" * 131] * 64))
        self.assertEqual(lcd.rows, tuple(rows))
        for scale in (2, 3, 4):
            lcd.set_scale(scale)
            lcd.resize(131 * scale + 24, lcd.height())
            lcd.show()
            self.app.processEvents()
            self.assertEqual(lcd.pixel_scale(), scale)
            pixels = lcd.grab().toImage()
            rect = lcd.pixel_rect()
            self.assertEqual(rect.size().width(), 131 * scale)
            self.assertEqual(rect.size().height(), 64 * scale)
            for y in range(rect.y(), rect.y() + scale):
                for x in range(rect.x(), rect.x() + scale):
                    self.assertEqual(pixels.pixelColor(x, y), LCD_INK)
                self.assertEqual(pixels.pixelColor(rect.x() + scale, y), LCD_GREEN)
                self.assertEqual(pixels.pixelColor(rect.right(), y), LCD_INK)
            self.assertEqual(pixels.pixelColor(rect.x(), rect.y() + scale), LCD_GREEN)
            self.assertEqual(pixels.pixelColor(rect.right(), rect.bottom()), LCD_INK)
            self.assertEqual(pixels.pixelColor(rect.x() - 1, rect.y()), LCD_GREEN)
        lcd.close()

    def test_fractional_desktop_scaling_uses_uniform_device_pixels(self):
        lcd = CalculatorLCD()
        lcd.set_scale(3)
        lcd.resize(410, lcd.height())
        lcd.set_frame(["#." * 65 + "#"] * 64)
        # A 150% backing surface would otherwise alternate four- and
        # five-device-pixel columns when displaying a 3x logical zoom.
        image = QImage(round(lcd.width() * 1.5), round(lcd.height() * 1.5), QImage.Format_RGB32)
        image.setDevicePixelRatio(1.5)
        lcd.render(image)
        colors = [image.pixelColor(x, image.height() // 2).rgb() for x in range(image.width())]
        ink_runs = [len(tuple(group)) for color, group in itertools.groupby(colors) if color == LCD_INK.rgb()]
        self.assertEqual(ink_runs, [4] * 66)
        lcd.close()

    def test_auto_fit_resizes_and_docking_preserves_display(self):
        lcd = self.panel.lcd
        frame = ["#." * 65 + "#"] * 64
        self.panel.set_frame(frame)
        self.panel.setFloating(True)
        for factor in (2, 3, 4):
            self.panel.resize(131 * factor + 43, 720)
            self.app.processEvents()
            self.assertEqual(lcd.pixel_scale(), factor)
        self.panel.hide()
        self.panel.show()
        self.panel.setFloating(False)
        self.app.processEvents()
        self.assertFalse(self.panel.isFloating())
        self.assertEqual(lcd.rows, tuple(frame))
        self.panel.set_mode("stopped")
        self.assertIsNone(lcd.rows)


if __name__ == "__main__":
    unittest.main()
