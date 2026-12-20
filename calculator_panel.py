# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Dockable HP48GX LCD and physical-key input for the private Saturnus session."""
from PyQt5.QtCore import QEvent, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen
from PyQt5.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QDockWidget, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from i18n import translate


# Names, physical rows and functional legends checked against Saturnus v0.12.1:
# crates/saturnus-host/src/skins/hp48gx.rs and saturnus-core/src/io/keyboard.rs.
# The panel paints its own geometry, lettering and colours.
# Entries are (engine name, cap legend, left-shift legend, right-shift legend).
KEY_ROWS = (
    tuple((c.lower(), c, "", "") for c in "ABCDEF"),
    (("mth", "MTH", "RAD", "POLAR"), ("prg", "PRG", "", "CHARS"),
     ("cst", "CST", "", "MODES"), ("var", "VAR", "", "MEMORY"),
     ("up", "▲", "", "STACK"), ("nxt", "NXT", "PREV", "MENU")),
    (("quote", "′", "UP", "HOME"), ("sto", "STO", "DEF", "RCL"),
     ("eval", "EVAL", "→NUM", "UNDO"), ("left", "◀", "PICTURE", ""),
     ("down", "▼", "VIEW", ""), ("right", "▶", "SWAP", "")),
    (("sin", "SIN", "ASIN", "∂"), ("cos", "COS", "ACOS", "∫"),
     ("tan", "TAN", "ATAN", "Σ"), ("sqrt", "√x", "x²", "ˣ√y"),
     ("power", "yˣ", "10ˣ", "LOG"), ("inv", "1/x", "eˣ", "LN")),
    (("enter", "ENTER", "EQUATION", "MATRIX"), ("neg", "+/−", "EDIT", "CMD"),
     ("eex", "EEX", "PURG", "ARG"), ("del", "DEL", "CLEAR", ""),
     ("backspace", "⌫", "DROP", "")),
    (("alpha", "α", "USER", "ENTRY"), ("7", "7", "", "SOLVE"),
     ("8", "8", "", "PLOT"), ("9", "9", "", "SYMBOLIC"), ("divide", "÷", "( )", "#")),
    (("leftshift", "↰", "", ""), ("4", "4", "", "TIME"), ("5", "5", "", "STAT"),
     ("6", "6", "", "UNITS"), ("multiply", "×", "[ ]", "_")),
    (("rightshift", "↱", "", ""), ("1", "1", "", "I/O"), ("2", "2", "", "LIBRARY"),
     ("3", "3", "", "EQ LIB"), ("minus", "−", "« »", '″ ″')),
    (("on", "ON", "CONT", "OFF"), ("0", "0", "=", "→"), ("point", "·", ",", "↵"),
     ("space", "SPC", "π", "∡"), ("plus", "+", "{ }", "::")),
)
ALPHA_KEYS = "a b c d e f mth prg cst var up nxt quote sto eval left down right sin cos tan sqrt power inv neg eex".split()
ALPHA_LEGEND = {name: chr(65 + i) for i, name in enumerate(ALPHA_KEYS)}

HOST_KEYS = {
    Qt.Key_Return: "enter", Qt.Key_Enter: "enter", Qt.Key_Backspace: "backspace",
    Qt.Key_Delete: "del", Qt.Key_Escape: "on", Qt.Key_Up: "up", Qt.Key_Down: "down",
    Qt.Key_Left: "left", Qt.Key_Right: "right", Qt.Key_Space: "space",
    Qt.Key_Period: "point", Qt.Key_Comma: "point", Qt.Key_Plus: "plus",
    Qt.Key_Minus: "minus", Qt.Key_Asterisk: "multiply", Qt.Key_Slash: "divide",
    Qt.Key_AsciiCircum: "power", Qt.Key_Apostrophe: "quote", Qt.Key_F7: "alpha",
    Qt.Key_F8: "leftshift", Qt.Key_F9: "rightshift",
}
HOST_KEYS.update({Qt.Key_0 + i: str(i) for i in range(10)})
HOST_KEYS.update({Qt.Key_A + i: name for i, name in enumerate(ALPHA_KEYS)})
HOST_KEYS.update({Qt.Key_F1 + i: name for i, name in enumerate("abcdef")})

LCD_GREEN = QColor("#bacc9c")
LCD_INK = QColor("#283726")


class CalculatorLCD(QWidget):
    """A 1-bit frame. Scaling preserves the source pixel grid."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName(translate("CalculatorPanel", "HP48GX LCD"))
        self.setFocusPolicy(Qt.ClickFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.scale = 0  # Automatic
        self.frame = None
        self._rows = None
        self.set_scale(0)

    def set_scale(self, value):
        if value not in (0, 2, 3, 4):
            raise ValueError("Unknown LCD scale")
        self.scale = value
        self.setMinimumWidth(131 * (value or 2) + 8)
        self._size_screen()

    @property
    def rows(self):
        return self._rows

    def pixel_scale(self):
        return self.scale or max(2, min(4, (self.width() - 8) // 131))

    def _size_screen(self):
        self.setFixedHeight(64 * self.pixel_scale() + 8)
        self.update()

    def resizeEvent(self, event):
        self._size_screen()
        super().resizeEvent(event)

    def set_frame(self, rows):
        if rows is None:
            self._rows = self.frame = None
        else:
            if len(rows) != 64:
                return False
            rows = tuple(rows)
            if rows == self._rows:
                return True
            # Mono images pad each 131-bit row to a multiple of four bytes.
            # Packing the frame costs one conversion per row, without painting
            # thousands of individual widgets or holding a socket on the UI thread.
            if any(not isinstance(row, str) or len(row) != 131 or row.strip(".#") for row in rows):
                return False
            bits = b"".join((int(row.replace(".", "0").replace("#", "1"), 2) << 29).to_bytes(20, "big")
                            for row in rows)
            frame = QImage(bits, 131, 64, 20, QImage.Format_Mono).copy()
            frame.setColorTable([LCD_GREEN.rgb(), LCD_INK.rgb()])
            self._rows, self.frame = rows, frame
        self.update()
        return True

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#192128"))
        inner = self.rect().adjusted(2, 2, -2, -2)
        painter.fillRect(inner, LCD_GREEN)
        if self.frame is not None:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
            # At fractional desktop scaling, a logical 3x frame might otherwise
            # alternate between four and five device pixels per column. Align
            # to the backing surface and use one integer size for every pixel.
            transform = painter.deviceTransform()
            factor = max(1, int(self.pixel_scale() * transform.m11() + 1e-6))
            width, height = 131 * factor, 64 * factor
            bounds = transform.mapRect(QRectF(self.rect()))
            device_target = QRectF(round(bounds.center().x() - width / 2),
                                   round(bounds.center().y() - height / 2), width, height)
            logical_target = transform.inverted()[0].mapRect(device_target)
            painter.drawImage(logical_target, self.frame)

    def pixel_rect(self):
        scale = self.pixel_scale()
        w, h = 131 * scale, 64 * scale
        return QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)


class CalculatorKey(QAbstractButton):
    """A physical key with independent paint and standard button accessibility."""
    def __init__(self, key, parent):
        super().__init__(parent)
        self.name, label, self.left, self.right = key
        self.setText(label)
        self.setObjectName("gxKey_" + self.name)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(30, 30)
        self.setMaximumHeight(68)
        self.alpha = ALPHA_LEGEND.get(self.name, "")
        names = {
            "leftshift": translate("CalculatorPanel", "Left shift (F8)"),
            "rightshift": translate("CalculatorPanel", "Right shift (F9)"),
            "alpha": translate("CalculatorPanel", "Alpha (F7)"),
            "on": translate("CalculatorPanel", "ON / Cancel (Escape)"),
            "backspace": translate("CalculatorPanel", "Backspace"),
        }
        self.setAccessibleName(names.get(self.name, self.name.upper()))
        tips = [self.accessibleName()]
        if self.alpha and self.alpha != label:
            tips.append(translate("CalculatorPanel", "Alpha: {letter}").format(letter=self.alpha))
        if self.left:
            tips.append(translate("CalculatorPanel", "Left shift: {function}").format(function=self.left))
        if self.right:
            tips.append(translate("CalculatorPanel", "Right shift: {function}").format(function=self.right))
        self.setToolTip("\n".join(tips))

    def sizeHint(self):
        return QSize(46, 41)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        # Secondary functions are printed on the body above each cap.
        top = 10 if self.left or self.right or self.name in ("leftshift", "rightshift") else 2
        tiny = QFont(self.font())
        tiny.setPixelSize(10 if w >= 58 else 9)
        painter.setFont(tiny)
        metrics = painter.fontMetrics()
        top = metrics.height() + 1 if top > 2 else 2
        left, right = self.left, self.right
        room = w - 6
        gap = 4 if left and right else 0
        if left and right:
            left_width = metrics.horizontalAdvance(left)
            right_width = metrics.horizontalAdvance(right)
            # Always keep a visible gap. When a pair cannot fit, preserve
            # the shorter legend and elide its partner; tooltips retain both.
            if left_width + gap + right_width > room and tiny.pixelSize() > 9:
                tiny.setPixelSize(9)
                painter.setFont(tiny)
                metrics = painter.fontMetrics()
                left_width, right_width = metrics.horizontalAdvance(left), metrics.horizontalAdvance(right)
            if left_width + gap + right_width > room:
                half = (room - gap) // 2
                left_room = max(half, room - gap - right_width) if left_width >= right_width else min(half, left_width)
                left = metrics.elidedText(left, Qt.ElideRight, left_room)
                right = metrics.elidedText(right, Qt.ElideRight, room - gap - left_room)
        else:
            left = metrics.elidedText(left, Qt.ElideRight, room)
            right = metrics.elidedText(right, Qt.ElideRight, room)
        left_width, right_width = metrics.horizontalAdvance(left), metrics.horizontalAdvance(right)
        start = (w - left_width - right_width - gap) // 2
        for text, width, colour in ((left, left_width, "#dbc6f1"), (right, right_width, "#b1e2d2")):
            if text:
                painter.setPen(QColor(colour))
                painter.drawText(QRect(start, 0, width, top), Qt.AlignCenter, text)
                start += width + gap

        fill = {"leftshift": "#a78dc8", "rightshift": "#80c4a6"}.get(self.name)
        if fill is None:
            fill = "#99a4aa" if self.name.isdigit() or self.name in ("point", "space") else "#65727b"
        ink = "#16262b" if fill != "#65727b" else "#ffffff"
        face = QColor(fill)
        down = self.isDown()
        if down:
            face = face.lighter(124)
        rect = QRectF(0.75, top + (2 if down else 0), w - 1.5, h - top - 3)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#131b20"))
        painter.drawRoundedRect(rect.translated(0, 2), 4.5, 4.5)
        painter.setBrush(face)
        border = "#9ee2d8" if self.hasFocus() else face.lighter(115).name()
        painter.setPen(QPen(QColor(border), 1.5 if self.hasFocus() else 0.8))
        painter.drawRoundedRect(rect, 4.5, 4.5)
        text_font = QFont(self.font())
        text_font.setPixelSize((18 if w >= 52 else 16) if self.name.isdigit() or len(self.text()) == 1 else 13)
        text_font.setBold(True)
        painter.setFont(text_font)
        painter.setPen(QColor(ink))
        face_rect = rect.toRect()
        if self.alpha and self.alpha != self.text():
            # Leave room for the alpha position at the right edge.
            painter.drawText(face_rect.adjusted(0, 0, -7, 0), Qt.AlignCenter, self.text())
            tiny.setPixelSize(9)
            painter.setFont(tiny)
            painter.drawText(face_rect.adjusted(0, 1, -2, 0), Qt.AlignRight | Qt.AlignTop, self.alpha)
        else:
            painter.drawText(face_rect, Qt.AlignCenter, self.text())


class CalculatorBody(QWidget):
    def sizeHint(self):
        size = super().sizeHint()
        # A fresh dock starts with enough room for the 3x GX display while
        # remaining user-resizable down to the 2x minimum.
        size.setWidth(max(size.width(), 430))
        return size


class CalculatorDock(QDockWidget):
    keyDown = pyqtSignal(str)
    keyUp = pyqtSignal(str)
    returnRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(translate("CalculatorPanel", "Calculator"), parent)
        self.setObjectName("calculatorDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(self.DockWidgetClosable | self.DockWidgetFloatable | self.DockWidgetMovable)
        self.setStyleSheet("""
            QDockWidget#calculatorDock::title { padding: 4px 7px; }
            QLabel#calculatorModel { font-size: 15px; font-weight: bold; }
            QLabel#calculatorState, QLabel#scaleLabel { font-size: 11px; }
            QComboBox#lcdScale, QPushButton#calculatorReturn {
                border-radius: 4px; padding: 3px 6px; font-size: 11px; }
            QComboBox#lcdScale::drop-down { border: none; width: 14px; }
            QComboBox#lcdScale { min-width: 54px; max-width: 85px; padding-right: 16px; }
        """)
        self.body = CalculatorBody()
        self.body.setObjectName("calculatorBody")
        self.body.setAttribute(Qt.WA_StyledBackground)
        self.body.setFocusPolicy(Qt.StrongFocus)
        self.setWidget(self.body)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(11, 9, 11, 9)
        layout.setSpacing(5)
        header = QHBoxLayout()
        model = QLabel("HP48GX")
        model.setObjectName("calculatorModel")
        header.addWidget(model)
        header.addStretch()
        scale_label = QLabel(translate("CalculatorPanel", "LCD scale"))
        scale_label.setObjectName("scaleLabel")
        header.addWidget(scale_label)
        self.scale_combo = QComboBox()
        self.scale_combo.setObjectName("lcdScale")
        self.scale_combo.setAccessibleName(scale_label.text())
        self.scale_combo.addItem(translate("CalculatorPanel", "Auto fit"), 0)
        for scale in (2, 3, 4):
            self.scale_combo.addItem(str(scale) + "×", scale)
        header.addWidget(self.scale_combo)
        layout.addLayout(header)

        self.lcd = CalculatorLCD(self.body)
        layout.addWidget(self.lcd)
        self.scale_combo.currentIndexChanged.connect(lambda _: self.lcd.set_scale(self.scale_combo.currentData()))
        self.buttons = {}
        self._held = {}
        self.mode = ""
        self._key_targets = {self.body, self.lcd}
        for keys in KEY_ROWS:
            row = QHBoxLayout()
            row.setSpacing(4)
            for key in keys:
                name = key[0]
                button = CalculatorKey(key, self.body)
                button.pressed.connect(lambda n=name: self._hold(("cap", n), n))
                button.released.connect(lambda n=name: self._release(("cap", n)))
                self.buttons[name] = button
                self._key_targets.add(button)
                row.addWidget(button, 2 if name == "enter" else 1)
            layout.addLayout(row, 1)
        for widget in self._key_targets:
            widget.installEventFilter(self)
        footer = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("calculatorState")
        footer.addWidget(self.status)
        footer.addStretch()
        self.return_button = QPushButton(translate("CalculatorPanel", "Return to calculator"))
        self.return_button.setObjectName("calculatorReturn")
        self.return_button.clicked.connect(self.returnRequested)
        footer.addWidget(self.return_button)
        layout.addLayout(footer)
        self.set_mode("stopped")
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def set_frame(self, rows):
        return self.lcd.set_frame(rows)

    def set_mode(self, mode):
        statuses = {
            "calculator": translate("CalculatorPanel", "Calculator ready"),
            "server": translate("CalculatorPanel", "Kermit server active"),
            "transfer": translate("CalculatorPanel", "Kermit busy · keyboard locked"),
            "execution": translate("CalculatorPanel", "Program run · keyboard locked"),
            "uncertain": translate("CalculatorPanel", "Calculator mode unknown"),
            "stopped": translate("CalculatorPanel", "Emulator stopped"),
            "starting": translate("CalculatorPanel", "Emulator starting"),
            "stopping": translate("CalculatorPanel", "Emulator stopping"),
            "unavailable": translate("CalculatorPanel", "Live control unavailable"),
            "error": translate("CalculatorPanel", "Emulator error"),
        }
        if mode == self.mode:
            return
        if mode not in statuses:
            raise ValueError("Unknown calculator panel mode")
        if mode != "calculator":
            self.release_keys()
        self.mode = mode
        self.status.setText(statuses[mode])
        self.return_button.setVisible(mode in ("server", "uncertain"))
        for cap in self.buttons.values():
            cap.setEnabled(mode == "calculator")
        if mode in ("starting", "stopped", "unavailable", "error"):
            self.set_frame(None)

    def _focus_changed(self, old, new):
        if old in self._key_targets and new not in self._key_targets:
            self.release_keys()

    def _hold(self, source, name):
        if self.mode != "calculator" or source in self._held:
            return
        first = name not in self._held.values()
        self._held[source] = name
        self.buttons[name].setDown(True)
        if first:
            self.keyDown.emit(name)

    def _release(self, source):
        name = self._held.pop(source, None)
        if name:
            held = name in self._held.values()
            self.buttons[name].setDown(held)
            if not held:
                self.keyUp.emit(name)

    def release_keys(self):
        for source in tuple(self._held):
            self._release(source)

    def hideEvent(self, event):
        self.release_keys()
        super().hideEvent(event)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.WindowDeactivate:
            self.release_keys()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride):
            return super().eventFilter(widget, event)
        source = ("host", event.nativeScanCode() or event.key())
        name = HOST_KEYS.get(event.key())
        if kind == QEvent.KeyRelease and source in self._held:
            if not event.isAutoRepeat():
                self._release(source)
            return True
        if (not name or self.mode != "calculator"
                or event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
            return False
        if kind == QEvent.ShortcutOverride:
            event.accept()
        elif kind == QEvent.KeyPress and not event.isAutoRepeat():
            self._hold(source, name)
        return True
