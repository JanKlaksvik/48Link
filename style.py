# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Small, scalable line icons and the desktop theme."""
import os

from PyQt5.QtCore import QObject, Qt, QSize, pyqtSlot
from PyQt5.QtDBus import QDBusConnection, QDBusMessage, QDBusVariant
from PyQt5.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QPalette
from PyQt5.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QHBoxLayout, QVBoxLayout

THEME = """
QWidget { color: #132d40; font: 10.5pt 'Ubuntu', 'Inter', 'DejaVu Sans'; }
QWidget#canvas { background: #edf3f5; }
QWidget#calculatorBody { background: #edf3f5; }
QFrame#top { background: #102b3d; }
QLabel#brand { color:#f8fdff; font-size:19pt; font-weight:bold; }
QLabel#sub { color:#adc4d2; font-size:10pt; }
QLabel#pill { background:#23465a; color:#abebeb; padding:6px 12px; border-radius:6px; font-weight:bold; }
QLabel#pill[state="demo"] { color:#ffe2ab; background:#584637; }
QFrame#panel { background:white; border:1px solid #d3e1e8; border-radius:11px; }
QFrame#hint { background:#e2f2f1; border:1px solid #bfdfdf; border-radius:8px; }
QLabel#note {color:#1e5a5a; font-size:10pt; }
QLabel#heading { font-size:13pt; font-weight:bold; }
QLabel#count { color:#426073; background:#edf3f7; border-radius:5px; padding:3px 7px; }
QLabel#muted { color:#546f81; font-size:9.5pt; }
QLabel#strong { font-weight:bold; }
QPushButton, QComboBox, QLineEdit { background:#fff; border:1px solid #bfd0da;
    padding:7px 11px; border-radius:6px; min-height:18px; }
QPushButton { font-weight:500; }
QPushButton:hover { border-color:#36878a; background:#eaf7f6; }
QPushButton:pressed { background:#cae9e6; }
QPushButton#primary { color:white; background:#007568; border-color:#007568; font-weight:bold; }
QPushButton#primary:hover { background:#005c53; }
QPushButton#dark { color:white; background:#28495e; border-color:#48687a; }
QPushButton#dark:hover { background:#375e76; }
QPushButton#plain { background:#f2f7fa; border-color:#e2eaf0; }
QPushButton#plain:hover { background:#deebf1; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#plain:disabled {
    color:#738994; background:#f1f5f7; border-color:#e4ebef; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus {border:2px solid #378ad3; padding:6px 10px;}
QComboBox { min-width:145px; padding-right:23px; }
QComboBox::drop-down {width:21px; border:0;}
QTableWidget { color:#163a51; border:0; background:#fff; alternate-background-color:#f7fafb;
    selection-background-color:#d4f0eb; selection-color:#0b5149; font-size:10pt; outline:0; }
QTableWidget::item { padding:2px 6px; border:0; }
QTableWidget::item:selected { background:#d1efe9; color:#104d47; }
QHeaderView::section { text-align:left; padding:7px 10px; border:0;
    background:#eff4f7; color:#456076; font-size:9pt; font-weight:600; }
QPlainTextEdit { font:11pt 'DejaVu Sans Mono'; background:white; border:1px solid #cbd8e1; border-radius:6px; padding:8px; }
QPlainTextEdit#log {font-size:9pt; color:#385765; border:0; padding:0; }
QToolTip { color:white; background:#17384a; padding:4px; }
QMenu {background:white; border:1px solid #cedae3;}
QMenu::item {padding:7px 15px;}
QMenu::item:selected {background:#d1efe9;}
QProgressBar {background:#cce0e3; border:0; border-radius:2px; max-height:4px;}
QProgressBar::chunk {background:#007568;}
"""


DARK_THEME = """
QWidget { color: #dfebed; }
QWidget#canvas { background: #18252e; }
QWidget#calculatorBody { background: #2a333b; }
QLabel#calculatorModel { color: #f3f5f6; }
QLabel#calculatorState, QLabel#scaleLabel { color: #cae0e0; }
QComboBox#lcdScale, QPushButton#calculatorReturn { color: #f3f5f6; background: #3b4751; border-color: #63747d; }
QFrame#panel { background: #24333e; border-color: #415561; }
QFrame#hint { background: #193c40; border-color: #37656a; }
QLabel#note { color: #a9dcd8; }
QLabel#count { color: #b4cecf; background: #33444d; }
QLabel#muted { color: #aec0c7; }
QPushButton, QComboBox, QLineEdit { background: #293b47; border-color: #536b7a; }
QPushButton:hover, QPushButton#plain:hover { background: #335057; }
QPushButton#primary { background: #087e71; color: white; }
QPushButton#plain { background: #2b4049; border-color: #435963; }
QPushButton:disabled, QPushButton#plain:disabled, QPushButton#primary:disabled {
    color: #8fa3ad; background: #26343f; border-color: #3c4c56; }
QTableWidget { color: #dee9ed; background: #22333d; alternate-background-color: #293b46;
    selection-background-color: #315955; selection-color: #e2fffa; }
QTableWidget::item:selected { background: #315955; color: #e2fffa; }
QHeaderView::section { color: #b8cdd7; background: #30424e; }
QPlainTextEdit { color: #e0ebed; background: #20303b; border-color: #475d69; }
QPlainTextEdit#log { color: #bed1d8; }
QMenu { background: #263640; border-color: #4a5f6b; }
QMenu::item:selected { background: #34575b; }
"""


def _prefers_dark(palette):
    # Qt 5's Fusion palette can stay light under a dark GNOME desktop.
    gtk = os.environ.get("GTK_THEME", "").lower()
    if gtk:
        return gtk.endswith(("-dark", ":dark"))
    if palette.window().color().lightness() < 128:
        return True
    if "gnome" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower():
        try:
            from gi.repository import Gio
            source = Gio.SettingsSchemaSource.get_default()
            schema = source.lookup("org.gnome.desktop.interface", True) if source else None
            if schema and schema.has_key("color-scheme"):
                return Gio.Settings.new_full(schema, None, None).get_string("color-scheme") == "prefer-dark"
        except ImportError:
            pass
    return False


class Appearance(QObject):
    """Keep the native preference separate from the palette drawn by 48Link."""
    portal = "org.freedesktop.portal.Desktop"
    path = "/org/freedesktop/portal/desktop"
    interface = "org.freedesktop.portal.Settings"
    namespace = "org.freedesktop.appearance"
    key = "color-scheme"

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.native_palette = app.palette()
        self.mode = "dark"
        self.bus = None
        app.setStyle("Fusion")

    def select(self, mode):
        self.mode = mode if mode in ("dark", "light", "system") else "dark"
        follow_portal = self.mode == "system" and not os.environ.get("GTK_THEME")
        if self.bus is not None and not follow_portal:
            self.bus.disconnect(self.portal, self.path, self.interface, "SettingChanged", self._changed)
            self.bus = None
        if follow_portal:
            if self.bus is None:
                self.bus = QDBusConnection.sessionBus()
                if self.bus.isConnected():
                    self.bus.connect(self.portal, self.path, self.interface, "SettingChanged", self._changed)
            if self.bus.isConnected():
                request = QDBusMessage.createMethodCall(self.portal, self.path, self.interface, "Read")
                request.setArguments([self.namespace, self.key])
                reply = self.bus.call(request, timeout=500)
                if reply.type() == QDBusMessage.ReplyMessage and reply.arguments():
                    self._system_palette(reply.arguments()[0])
                    return
        dark = _prefers_dark(self.native_palette) if self.mode == "system" else self.mode == "dark"
        _apply_palette(self.app, dark)

    @pyqtSlot(str, str, QDBusVariant)
    def _changed(self, namespace, key, value):
        if self.mode == "system" and namespace == self.namespace and key == self.key:
            self._system_palette(value)

    def _system_palette(self, value):
        # Settings.Read may wrap its uint32 result in two D-Bus variants.
        while isinstance(value, QDBusVariant):
            value = value.variant()
        dark = value == 1 if value in (1, 2) else _prefers_dark(self.native_palette)
        _apply_palette(self.app, dark)


def apply_desktop_theme(app, mode="system"):
    if not hasattr(app, "appearance"):
        app.appearance = Appearance(app)
    app.appearance.select(mode)
    return app.appearance.mode


def _apply_palette(app, dark):
    palette = app.style().standardPalette()
    if dark:
        for role, color in ((QPalette.Window, "#24333e"), (QPalette.WindowText, "#dfebed"),
                            (QPalette.Base, "#20303b"), (QPalette.AlternateBase, "#293b46"),
                            (QPalette.Text, "#dfebed"), (QPalette.Button, "#293b47"),
                            (QPalette.ButtonText, "#dfebed"), (QPalette.HighlightedText, "#ffffff"),
                            (QPalette.Link, "#85dcce"), (QPalette.LinkVisited, "#b4cecf")):
            palette.setColor(role, QColor(color))
    palette.setColor(QPalette.Highlight, QColor("#007568"))
    app.setPalette(palette)
    app.setStyleSheet(THEME + (DARK_THEME if dark else ""))


def show_window(window):
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
    window.show()
    # Qt 5's Wayland plugin leaves top-level stacking and activation to the compositor.
    if not QApplication.platformName().startswith("wayland"):
        window.raise_()
        window.activateWindow()


def icon(kind, color="#156c69"):
    if color in ("#156c69", "#226769") and QApplication.palette().window().color().lightness() < 128:
        color = "#84cfc6"
    img = QPixmap(64, 64)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2.66667, 2.66667)
    p.setPen(QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if kind == "computer":
        p.drawRoundedRect(2, 3, 20, 14, 2, 2)
        p.drawLine(12, 17, 12, 21)
        p.drawLine(7, 21, 17, 21)
    elif kind == "calculator":
        p.drawRoundedRect(5, 1, 14, 22, 2, 2)
        p.drawRect(8, 4, 8, 4)
        for x in (8, 12, 16):
            for y in (12, 16, 20):
                p.drawPoint(x, y)
    elif kind == "folder":
        for a,b in zip([(2,6),(2,20),(22,20),(22,7),(11,7),(9,4),(2,4)],
                       [(2,20),(22,20),(22,7),(11,7),(9,4),(2,4),(2,6)]):
            p.drawLine(*a, *b)
        p.drawLine(3, 10, 21, 10)
    elif kind in ("left", "right"):
        if kind == "left":
            p.translate(24, 0)
            p.scale(-1, 1)
        p.drawLine(3,12,21,12)
        p.drawLine(14,5,21,12)
        p.drawLine(14,19,21,12)
    elif kind == "add":
        p.drawLine(4,12,20,12)
        p.drawLine(12,4,12,20)
    elif kind == "file":
        p.drawRoundedRect(5, 2, 14, 20, 2, 2)
        for y in (7, 11, 15):
            p.drawLine(9, y, 15 if y < 15 else 12, y)
    elif kind == "archive":
        p.drawRect(2, 4, 20, 5)
        p.drawRect(4, 9, 16, 12)
        p.drawLine(10, 13, 14, 13)
    elif kind == "refresh":
        p.drawArc(4,4,16,16,45*16,285*16)
        p.drawLine(18,2,18,7)
        p.drawLine(13,7,18,7)
    p.end()
    return QIcon(img)


def label(title="", part=""):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(title)
    w.setObjectName(part)
    return w


def button(title, slot, part="", symbol=None):
    b = QPushButton(title)
    b.setObjectName(part)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False: slot())
    if symbol:
        b.setProperty("lineIcon", symbol)
        b.setIcon(icon(symbol, "#ffffff" if part == "primary" else "#226769"))
        b.setIconSize(QSize(17, 17))
    return b


def section(vertical=True, margins=(16, 13, 16, 13), gap=10, part="panel"):
    widget = QFrame()
    widget.setObjectName(part)
    layout = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return widget, layout
