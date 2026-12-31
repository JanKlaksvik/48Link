#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""48Link for Linux. Run from the workspace with ./48link."""
from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
import re
import stat
import sys
from threading import Event
from time import monotonic

from PyQt5.QtCore import QEvent, Qt, QThread, pyqtSignal, QUrl, QSettings, QStandardPaths, QLocale, QTimer
from PyQt5.QtCore import QObject, QMetaObject, Q_ARG, pyqtSlot, qVersion, qWarning
from PyQt5.QtGui import QDesktopServices, QIcon, QPainter, QPalette
from PyQt5.QtWidgets import (QActionGroup, QApplication, QBoxLayout, QLabel, QMainWindow, QPushButton, QHBoxLayout, QVBoxLayout,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView, QInputDialog,
    QProgressBar, QPlainTextEdit, QComboBox, QFileDialog, QFrame, QScrollArea, QSizeGrip, QSizePolicy, QWidget, QMessageBox)

from core import (VERSION, EXTENSIONS, CURRENT_DIRECTORY, Demo, Issue, Listing, backup, backup_destination, init_folder,
                  classify, new_name, read_small, save_fresh, display_kind, display_path)
from transport import Kermit, EmulatorKermit, ports
from kermit_trace import DirectoryTrace
from serial_diagnostics import ConnectionProblem, physical_listing, show_connection_problem
from bundled_engine import snap_runtime
from emulator import EmulatorSession, engine_unavailable
from emulator_setup import EmulatorSetup, load_config, save_config
from calculator_panel import CalculatorDock
from dialogs import alert, explain, library_guide, Editor, RunProgramDialog, guide_text
from integrity import UploadInterrupted, inspect_upload, send_object
from restoration import preview_restore, read_backup, restore_selected
from transfer_dialogs import ObjectSelection
from program_runner import ProgramRunner
from run_source import encode_program
from file_chooser import FileChooser
from i18n import configure_language, translate
from style import icon, section, label, button, apply_desktop_theme, show_window

APP_NAME = "48Link"
USB_PORT_PREFIXES = ("/dev/ttyUSB", "/dev/ttyACM")


class WindowSizeGrip(QSizeGrip):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        self.setCursor(Qt.SizeFDiagCursor)
        self.setAccessibleName(translate("MainWindow", "Resize window"))
        self.setToolTip(self.accessibleName())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(self.palette().color(QPalette.WindowText))
        for start in (4, 9, 14):
            painter.drawLine(start, 17, 17, start)


class Task(QThread):
    progress = pyqtSignal(str)

    def __init__(self, parent, work):
        super().__init__(parent)
        self.work = work
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.work(self.progress.emit)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class FileTable(QTableWidget):
    def focusInEvent(self, event):
        # Qt initializes the cursor on first entry. An extra cell focus
        # event just before table focus can hide the side name from Orca.
        # Leave cursor placement to Qt, including its normal scroll rules.
        if not self.currentIndex().isValid() and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            from PyQt5.QtCore import QSignalBlocker
            with QSignalBlocker(self.selectionModel()):
                super().focusInEvent(event)
        else:
            super().focusInEvent(event)


def table():
    t = FileTable(0, 3)
    t.setHorizontalHeaderLabels([
        translate("MainWindow", "Name"),
        translate("MainWindow", "Type"),
        translate("MainWindow", "Size"),
    ])
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(38)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
    t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
    t.setColumnWidth(2, 104)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setTabKeyNavigation(False)
    t.setWordWrap(False)
    # Let the tables share the available height before scrolling the workspace.
    t.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
    return t


def size_str(n):
    locale = QLocale()
    if n < 1024:
        return translate("MainWindow", "{size} B").format(size=locale.toString(float(n), "g", 6))
    return translate("MainWindow", "{size} KiB").format(size=locale.toString(n / 1024, "f", 1))


def populate(t, records, select=None):
    t.clearSelection()
    t.setRowCount(0)
    file_icon = icon("file")
    for index, (name, category, size, item, tooltip) in enumerate(records):
        t.insertRow(index)
        for col, value in enumerate((name, category, size_str(size))):
            cell = QTableWidgetItem(value)
            cell.setToolTip(tooltip)
            if not col:
                cell.setData(Qt.UserRole, item)
                cell.setIcon(file_icon)
            elif col == 2:
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            t.setItem(index, col, cell)
        if select == name:
            t.selectRow(index)


def current(t):
    sel = t.selectionModel().selectedRows()
    return t.item(sel[0].row(), 0).data(Qt.UserRole) if sel else None


def pane(title, symbol):
    card, layout = section(margins=(14, 14, 14, 12))
    top = QHBoxLayout()
    pic = label()
    pic.setProperty("lineIcon", symbol)
    pic.setPixmap(icon(symbol).pixmap(25, 25))
    top.addWidget(pic)
    top.addWidget(label(title, "heading"))
    top.addStretch()
    count = label("0", "count")
    top.addWidget(count)
    layout.addLayout(top)
    location = label("", "muted")
    location.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    layout.addWidget(location)
    grid = table()
    grid.setAccessibleName(title)
    layout.addWidget(grid, 1)
    actions = QHBoxLayout()
    layout.addLayout(actions)
    return card, grid, location, count, actions


class Window(QMainWindow):
    def __init__(self, folder=None):
        super().__init__()
        subtitle = translate("MainWindow", "Calculator Development Studio")
        self.setWindowTitle(f"{APP_NAME} · {subtitle}")
        self.resize(1100, 720)
        self.setMinimumSize(520, 320)
        self.preferences = QSettings(APP_NAME, APP_NAME) if folder is None else None
        self.base = folder or (
            Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)) / "48link" / "programs"
        )
        init_folder(self.base)
        saved = (Path(str(self.preferences.value("folder", str(self.base))))
                 if self.preferences else self.base)
        self.folder = saved if saved.is_dir() else self.base
        self.demo = Demo()
        self.link = self.demo
        self.listing = Listing(())
        self.stale_source = None
        self.busy = False
        self.cancel = Event()
        self.worker = None
        self.session = EmulatorSession(self)
        self.program_runner = ProgramRunner(self.session, self)
        self.program_runner.progress.connect(self.note)
        self.program_runner.finished.connect(self.program_finished)
        self.program_runner.failed.connect(self.program_failed)
        self.program_runner.confirmationRequested.connect(self.confirm_execution)
        self.editor_window = None
        self.run_dialog = None
        self.cleanup_item = None
        self.emulator_config = load_config(self.preferences)
        self._connect_pending = False
        self._closing = False
        menu = self.menuBar().addMenu(translate("MainWindow", "Emulator"))
        self.start_action = menu.addAction(translate("MainWindow", "Start Emulator"), self.menu_start_emulator)
        self.stop_action = menu.addAction(translate("MainWindow", "Stop Emulator"), self.stop_emulator)
        self.show_calculator_action = menu.addAction(translate("MainWindow", "Show Calculator"), self.open_panel)
        self.run_program_action = menu.addAction(translate("MainWindow", "Run Program"), self.run_program)
        self.setup_action = menu.addAction(translate("MainWindow", "Emulator Setup"), self.setup_emulator)
        self.pending_uploads = {}
        transfers = self.menuBar().addMenu(translate("Transfers", "Transfers"))
        self.verify_action = transfers.addAction(translate("Transfers", "Verify uploads by read-back"))
        self.verify_action.setCheckable(True)
        if self.preferences is not None:
            self.verify_action.setChecked(self.preferences.value("verify_upload", False, type=bool))
            self.verify_action.toggled.connect(lambda value: self.preferences.setValue("verify_upload", value))
        self.inspect_action = transfers.addAction(translate("Transfers", "Inspect a previous upload…"), self.inspect_previous)
        transfers.addSeparator()
        self.check_archive_action = transfers.addAction(translate("Transfers", "Verify backup archive…"), self.verify_archive)
        self.restore_action = transfers.addAction(translate("Transfers", "Restore backup…"), self.restore_backup)
        self.recovery_action = transfers.addAction(translate("Transfers", "Review temporary run objects…"), self.review_run_objects)
        self.manual_window = None
        self.support_window = None
        settings_menu = self.menuBar().addMenu(translate("Appearance", "Settings"))
        appearance_menu = settings_menu.addMenu(translate("Appearance", "Appearance"))
        appearance_group = QActionGroup(self)
        app = QApplication.instance()
        if not hasattr(app, "appearance"):
            apply_desktop_theme(app, self.preferences.value("appearance", "dark") if self.preferences else "dark")
        for value, title in (("dark", translate("Appearance", "Dark")),
                             ("light", translate("Appearance", "Light")),
                             ("system", translate("Appearance", "System"))):
            action = appearance_menu.addAction(title)
            action.setCheckable(True)
            action.setData(value)
            appearance_group.addAction(action)
            action.setChecked(value == app.appearance.mode)
        appearance_group.triggered.connect(self.set_appearance)
        settings_menu.addSeparator()
        self.trace_history = deque(maxlen=16)
        self.trace_action = settings_menu.addAction(translate("MainWindow", "Trace Kermit directory exchanges"))
        self.trace_action.setCheckable(True)
        self.show_trace_action = settings_menu.addAction(translate("MainWindow", "View Kermit trace…"),
                                                          self.show_kermit_trace)
        help_menu = self.menuBar().addMenu(translate("MainWindow", "Help"))
        self.manual_action = help_menu.addAction(translate("MainWindow", "User Manual"), self.open_manual)
        self.support_action = help_menu.addAction(translate("Support", "Support Development"), self.open_support)
        help_menu.addSeparator()
        self.about_action = help_menu.addAction(translate("About", "About 48Link"), self.show_about)
        root = QWidget()
        root.setObjectName("canvas")
        self.workspace_scroll = QScrollArea()
        self.workspace_scroll.setFrameShape(QFrame.NoFrame)
        self.workspace_scroll.setWidgetResizable(True)
        self.workspace_scroll.setWidget(root)
        self.setCentralWidget(self.workspace_scroll)
        page = QVBoxLayout(root)
        page.setContentsMargins(0,0,0,0)
        page.setSpacing(0)
        top, header = section(False, (23, 13, 23, 13), 14, "top")
        branding = QHBoxLayout()
        branding.setSpacing(header.spacing())
        logo = label()
        logo.setPixmap(self.windowIcon().pixmap(40, 40))
        branding.addWidget(logo)
        branding.addWidget(label(APP_NAME, "brand"))
        description = label(f"{subtitle}   ·   HP 48GX   ·   {VERSION}", "sub")
        description.setWordWrap(True)
        branding.addWidget(description, 1)
        header.addLayout(branding, 1)
        header_actions = QHBoxLayout()
        header_actions.setSpacing(header.spacing())
        header_actions.addStretch()
        self.state = label(translate("MainWindow", "DEMO"), "pill")
        header_actions.addWidget(self.state)
        header_actions.addWidget(button(
            translate("MainWindow", "Help"),
            self.show_help, "dark",
        ))
        header.addLayout(header_actions)
        page.addWidget(top)
        main = QVBoxLayout()
        main.setContentsMargins(20,16,20,16)
        main.setSpacing(12)
        page.addLayout(main, 1)
        connection, row = section(False, (15, 11, 15, 11))
        target = QHBoxLayout()
        target.addWidget(label(translate("MainWindow", "Connection"), "strong"))
        self.port = QComboBox()
        self.port.setAccessibleName(translate("MainWindow", "Connection target"))
        self.port.addItem(translate("MainWindow", "Offline Demo"), "demo")
        self.port.addItem(translate("MainWindow", "Physical Calculator"), "physical")
        self.port.addItem(translate("MainWindow", "HP48GX Emulator"), "emulator")
        target.addWidget(self.port)
        row.addLayout(target)
        commands = QHBoxLayout()
        self.serial_port = QComboBox()
        self.serial_port.setAccessibleName(translate("MainWindow", "Serial port"))
        self.serial_port.setToolTip(translate("MainWindow", "Select a detected port or enter a device path such as /dev/ttyUSB0."))
        self.serial_port.setEditable(True)
        self.serial_port.setInsertPolicy(QComboBox.NoInsert)
        self.serial_port.setCompleter(None)
        self.serial_port.lineEdit().setPlaceholderText(translate("MainWindow", "Select serial port…"))
        self.serial_port.activated[str].connect(self._select_serial_port)
        self.serial_port.lineEdit().textEdited.connect(self._select_serial_port)
        self._detected_ports = None
        self._manual_serial_port = None
        self._removed_usb_port = None
        self._last_serial_port = self.preferences.value("last_serial_port", "", type=str) if self.preferences else ""
        self.port_timer = QTimer(self)
        self.port_timer.setInterval(1000)
        self.port_timer.timeout.connect(self._refresh_serial_ports)
        commands.addWidget(self.serial_port)
        self.scan_btn = button(translate("MainWindow", "Scan"), self.scan, "plain", "refresh")
        self.scan_btn.setToolTip(translate("MainWindow", "Scan for serial ports after connecting the adapter."))
        commands.addWidget(self.scan_btn)
        self.connect_btn = button(translate("MainWindow", "Connect"), self.connect, "primary")
        commands.addWidget(self.connect_btn)
        self.panel_btn = button(translate("MainWindow", "Calculator Panel"), self.toggle_panel, "", "calculator")
        self.panel_btn.setCheckable(True)
        commands.addWidget(self.panel_btn)
        row.addLayout(commands)
        status = QHBoxLayout()
        status.addStretch()
        self.speed = label("Kermit  ·  9600 bit/s  ·  8N1", "muted")
        status.addWidget(self.speed)
        self.refresh_btn = button(translate("MainWindow", "Refresh"), self.refresh, "", "refresh")
        status.addWidget(self.refresh_btn)
        row.addLayout(status)
        main.addWidget(connection)
        self.emulator_bar, controls = section(False, (15, 8, 15, 8))
        self.setup_btn = button(translate("MainWindow", "Emulator Setup"), self.setup_emulator)
        self.start_emulator_btn = button(translate("MainWindow", "Start Emulator"), self.start_emulator)
        self.stop_emulator_btn = button(translate("MainWindow", "Stop Emulator"), self.stop_emulator)
        # The outer row stacks in compact windows. Keep each command in that
        # row so wider font metrics cannot force a horizontal scrollbar.
        for control in (self.setup_btn, self.start_emulator_btn, self.stop_emulator_btn):
            controls.addWidget(control)
        mode = QHBoxLayout()
        mode.addStretch()
        mode_label = translate("MainWindow", "Transfer mode")
        mode.addWidget(label(mode_label))
        self.mode_combo = QComboBox()
        self.mode_combo.setAccessibleName(mode_label)
        self.mode_combo.addItem(translate("MainWindow", "ASCII (ASC)"), "ASC")
        self.mode_combo.addItem(translate("MainWindow", "Binary (BIN)"), "BIN")
        mode.addWidget(self.mode_combo)
        controls.addLayout(mode)
        main.addWidget(self.emulator_bar)
        self.notice_box, line = section(False, (13, 9, 13, 9), 12, "hint")
        self.notice = label("", "note")
        self.notice.setWordWrap(True)
        line.addWidget(self.notice, 1)
        self.details = button(translate("MainWindow", "Details"), self.show_details)
        line.addWidget(self.details)
        main.addWidget(self.notice_box)
        panels = QHBoxLayout()
        panels.setSpacing(12)
        main.addLayout(panels, 1)
        pc, self.pc, self.path, self.pc_count, buttons = pane(translate("MainWindow", "This PC"), "computer")
        self.open_btn = button(translate("MainWindow", "Choose Directory"), self.pick_folder, "plain", "folder")
        buttons.addWidget(self.open_btn)
        buttons.addStretch()
        self.new_btn = button(translate("MainWindow", "New User RPL"), self.edit, "", "add")
        self.edit_btn = button(translate("MainWindow", "Edit"), self.edit_selected)
        buttons.addWidget(self.new_btn)
        buttons.addWidget(self.edit_btn)
        panels.addWidget(pc, 1)
        middle = QVBoxLayout()
        middle.setSpacing(10)
        self.send_btn = button(translate("MainWindow", "Send to Calculator"), self.send, "primary", "right")
        self.send_btn.setLayoutDirection(Qt.RightToLeft)
        self.get_btn = button(translate("MainWindow", "Receive to PC"), self.receive, "", "left")
        middle.addStretch()
        middle.addWidget(self.send_btn)
        middle.addWidget(self.get_btn)
        middle.addStretch()
        panels.addLayout(middle)
        hp, self.hp, self.hp_path, self.hp_count, tools = pane("HP 48GX", "calculator")
        self.backup_btn = button(translate("MainWindow", "Backup"), self.snapshot, "plain", "archive")
        tools.addWidget(self.backup_btn)
        tools.addStretch()
        self.library_btn = button(translate("MainWindow", "Install Library…"), lambda: library_guide(self))
        tools.addWidget(self.library_btn)
        panels.addWidget(hp, 1)
        logbox, logs = section(margins=(15,11,15,10), gap=3)
        main.addWidget(logbox)
        logrow = QHBoxLayout()
        logrow.addWidget(label(translate("MainWindow", "Activity Log"), "strong"))
        logrow.addStretch()
        self.return_editor_btn = button(translate("Editor", "Return to Editor"), self.reopen_editor)
        self.return_editor_btn.hide()
        logrow.addWidget(self.return_editor_btn)
        self.stop_btn = button(translate("MainWindow", "Cancel"), self.stop)
        self.stop_btn.hide()
        logrow.addWidget(self.stop_btn)
        logrow.addWidget(button(translate("MainWindow", "Open PC Directory"), self.show_folder, "plain"))
        logs.addLayout(logrow)
        self.progress = QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        logs.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        self.log.setMaximumBlockCount(200)
        self.log.setFixedHeight(65)
        logs.addWidget(self.log)
        self._workspace_layout = main
        self._header = header
        self._control_rows = (row, controls)
        self._panels = panels
        self._transfer_actions = middle
        self.workspace_scroll.viewport().installEventFilter(self)
        top.installEventFilter(self)
        self.resize_grip = WindowSizeGrip(self)
        # Keep the grip outside the scrolling content and clear of either dock.
        self.setContentsMargins(0, 0, 0, self.resize_grip.height())
        self._place_grip()
        self._first_panel_open = True
        self.calculator_panel = CalculatorDock(self)
        self.addDockWidget(Qt.RightDockWidgetArea, self.calculator_panel)
        self.calculator_panel.hide()
        self.screen_timer = QTimer(self)
        self.screen_timer.setInterval(125)
        self.screen_timer.timeout.connect(self.session.request_screen)
        self.calculator_panel.keyDown.connect(self.panel_key_down)
        self.calculator_panel.keyUp.connect(self.session.key_up)
        self.calculator_panel.returnRequested.connect(self.return_to_calculator)
        self.calculator_panel.visibilityChanged.connect(self.panel_visibility_changed)
        self.session.screenChanged.connect(self.calculator_panel.set_frame)
        self.pc.itemSelectionChanged.connect(self.enable)
        self.hp.itemSelectionChanged.connect(self.enable)
        self.pc.itemDoubleClicked.connect(lambda _: self.edit_selected())
        self.port.currentIndexChanged.connect(self.choose)
        self.session.stateChanged.connect(self.session_changed)
        self.session.errorOccurred.connect(self.session_error)
        app.paletteChanged.connect(self._refresh_icons)
        self.choose()
        self.load_local()
        self.note(translate("MainWindow", "Ready. Select a PC file to send or a calculator object to receive."))
        self.enable()

    @staticmethod
    def _horizontal_width(layout):
        margins = layout.contentsMargins()
        return (sum(layout.itemAt(i).minimumSize().width() for i in range(layout.count()))
                + (layout.count() - 1) * layout.spacing() + margins.left() + margins.right())

    def _wide_workspace_width(self):
        # These are the horizontal minimums even when the layouts are stacked.
        pane_width = (self.pc.parentWidget().minimumSizeHint().width()
                      + self.hp.parentWidget().minimumSizeHint().width()
                      + max(self.send_btn.minimumSizeHint().width(), self.get_btn.minimumSizeHint().width())
                      + 2 * self._panels.spacing())
        widths = [pane_width]
        for row in self._control_rows:
            frame = row.parentWidget().contentsMargins()
            widths.append(self._horizontal_width(row) + frame.left() + frame.right())
        margins = self._workspace_layout.contentsMargins()
        return margins.left() + max(widths) + margins.right()

    def _fit_workspace(self):
        width = self.workspace_scroll.viewport().width()
        frame = self._header.parentWidget().contentsMargins()
        header_fits = self._horizontal_width(self._header) + frame.left() + frame.right() <= width
        self._header.setDirection(QBoxLayout.LeftToRight if header_fits else QBoxLayout.TopToBottom)
        compact = width < self._wide_workspace_width()
        direction = QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight
        for row in (*self._control_rows, self._panels):
            row.setDirection(direction)
        self._transfer_actions.setDirection(QBoxLayout.LeftToRight if compact else QBoxLayout.TopToBottom)
        for grid in (self.pc, self.hp):
            grid.setMinimumHeight(130 if compact else grid.minimumSizeHint().height())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize and watched is self.workspace_scroll.viewport():
            self._fit_workspace()
        elif event.type() == QEvent.LayoutRequest and watched is self._header.parentWidget():
            # Connection state text can change without resizing the window.
            self._fit_workspace()
        return super().eventFilter(watched, event)

    def _place_grip(self):
        self.resize_grip.move(self.width() - self.resize_grip.width(), self.height() - self.resize_grip.height())
        self.resize_grip.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "resize_grip"):
            self._place_grip()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, "resize_grip"):
            normal = not (self.isMaximized() or self.isFullScreen())
            self.resize_grip.setVisible(normal)
            self.setContentsMargins(0, 0, 0, self.resize_grip.height() if normal else 0)

    def set_appearance(self, action):
        mode = apply_desktop_theme(QApplication.instance(), action.data())
        if self.preferences is not None:
            self.preferences.setValue("appearance", mode)

    def _refresh_icons(self):
        for button in self.findChildren(QPushButton):
            symbol = button.property("lineIcon")
            if symbol:
                button.setIcon(icon(symbol, "#ffffff" if button.objectName() == "primary" else "#226769"))
        for pic in self.findChildren(QLabel):
            symbol = pic.property("lineIcon")
            if symbol:
                pic.setPixmap(icon(symbol).pixmap(25, 25))
        file_icon = icon("file")
        for table in (self.pc, self.hp):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if item is not None:
                    item.setIcon(file_icon)

    def note(self, text):
        now = datetime.now().strftime("%H:%M:%S")
        mode = translate("MainWindow", "DEMO") if self.link is self.demo else (
            "EMU" if self.is_emulator else "HP"
        )
        self.log.appendPlainText(f"{now}   {mode}   {text}")

    def open_manual(self):
        from manual_viewer import ManualViewer
        if self.manual_window is None:
            self.manual_window = ManualViewer(self)
        show_window(self.manual_window)
        return self.manual_window

    def open_support(self):
        from support import SupportDialog
        if self.support_window is None:
            self.support_window = SupportDialog(self)
        else:
            self.support_window.refresh_url()
        show_window(self.support_window)
        return self.support_window

    def show_about(self):
        QMessageBox.about(self, translate("About", "About 48Link"), translate(
            "About", "48Link · Calculator Development Studio\nVersion {version}\n\n"
            "48Link is a private project owned by Jan Olsen.\n\n"
            "You may copy, modify and redistribute the project material that "
            "Jan Olsen licenses under GPL-3.0-only. It comes without warranty "
            "to the extent permitted by law. See LICENSE and COPYRIGHT.md in the "
            "source archive or in /usr/share/doc/48link/.\n\n"
            "48Link is free to use. All features are available without payment. "
            "Learn about voluntary contributions under Help → Support Development.\n\n"
            "48Link is not affiliated with or endorsed by HP.").format(version=VERSION))

    def show_help(self):
        if self.is_emulator:
            title = translate("MainWindow", "Using the HP48GX Emulator")
            text = "\n\n".join((
                translate("MainWindow", "Choose Emulator Setup and select your HP48GX revision R ROM. "
                          "The Snap includes the engine and stores the profile in your Snap user data.") if snap_runtime() else
                translate("MainWindow", "Choose Emulator Setup. Select the Saturnus executable, your HP48GX revision R "
                          "ROM, and a persistent profile directory for this calculator."),
                translate("MainWindow", "Choose ASCII (ASC) for User RPL source or Binary (BIN) for binary objects "
                          "and backups. Start Emulator, then click Connect to read the current directory."),
                translate("MainWindow", "With the 48Link engine, use Calculator Panel for the live keyboard and LCD. "
                          "Finish any entry and return to the unshifted stack before connecting. "
                          "Return to Calculator sends FINISH and keeps the same calculator running."),
                translate("MainWindow", "Disconnect before changing transfer mode.") if snap_runtime() else
                translate("MainWindow", "Disconnect before changing transfer mode. Reconnecting the transfer-only "
                          "upstream engine saves and restarts it."),
                translate("MainWindow", "Stop Emulator saves the calculator state in the selected profile. Backups "
                          "of calculator objects are stored separately under emulator-backups in the PC directory."),
            ))
        else:
            title = translate("MainWindow", "Getting Started")
            text = guide_text()
        explain(self, title, text)

    def show_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def pick_folder(self):
        path = FileChooser.getExistingDirectory(
            self, translate("MainWindow", "Choose a Directory for HP Files"), str(self.folder),
            QFileDialog.ShowDirsOnly | QFileDialog.DontUseNativeDialog,
        )
        if path:
            self.folder = Path(path)
            if self.preferences:
                self.preferences.setValue("folder", path)
            self.load_local()

    def _populate_files(self, grid, records, select=None):
        # Qt 5 does not forward table model changes to AT-SPI. Orca can
        # otherwise query a removed row on re-entry, crashing Qt on an
        # empty list. Give a resized model a new accessible identity.
        from PyQt5.QtDBus import QDBusConnection

        if grid.rowCount() != len(records) and grid.isVisible() and QDBusConnection("a11y").isConnected():
            old = grid
            grid = table()
            grid.setAccessibleName(old.accessibleName())
            grid.setMinimumHeight(old.minimumHeight())
            grid.setEnabled(old.isEnabled())
            old.parentWidget().layout().replaceWidget(old, grid)
            if old is self.pc:
                self.pc = grid
                grid.itemDoubleClicked.connect(lambda _: self.edit_selected())
                QWidget.setTabOrder(self.refresh_btn, grid)
            else:
                self.hp = grid
                QWidget.setTabOrder(self.get_btn, grid)
            grid.itemSelectionChanged.connect(self.enable)
            populate(grid, records, select)
            grid.show()
            if old.hasFocus():
                grid.setFocus()
            old.hide()
            old.deleteLater()
        else:
            populate(grid, records, select)

    def load_local(self, select=None):
        try:
            display = "~/" + str(self.folder.relative_to(Path.home()))
        except ValueError:
            display = str(self.folder)
        self.path.setText(self.path.fontMetrics().elidedText(display, Qt.ElideMiddle, 340))
        self.path.setToolTip(str(self.folder))
        categories = {
            ".lib": translate("MainWindow", "Library"),
            ".rpl": translate("MainWindow", "User RPL"),
            ".asc": "ASCII",
            ".txt": translate("MainWindow", "Text"),
        }
        hp_file = translate("MainWindow", "HP file")
        records = []
        try:
            for f in sorted(self.folder.iterdir(), key=lambda p: p.name.lower()):
                suffix = f.suffix.lower()
                if f.name.startswith(".") or (suffix and suffix not in EXTENSIONS):
                    continue
                try:
                    entry = f.lstat()
                except FileNotFoundError:
                    continue  # The directory changed during this refresh.
                if stat.S_ISREG(entry.st_mode):
                    records.append((f.name, categories.get(suffix, hp_file), entry.st_size, f, str(f)))
        except OSError as exc:
            self.note(str(exc))
        self.pc_count.setText(translate("MainWindow", "Files: {count}").format(count=len(records)))
        self._populate_files(self.pc, records, select)
        if not records:
            self.note(translate(
                "MainWindow", "No program files found. Choose another directory or create a User RPL file."
            ))
        self.enable()

    @property
    def is_emulator(self):
        return self.port.currentData() == "emulator"

    def selected_serial_port(self):
        return self.serial_port.currentText().strip()

    def _select_serial_port(self, text):
        self._manual_serial_port = text
        self._removed_usb_port = None

    def scan(self):
        self._refresh_serial_ports()
        if not self._detected_ports:
            self.note(translate("MainWindow", "No serial ports found. Offline Demo is available."))

    def _refresh_serial_ports(self):
        devices = ports()
        if devices == self._detected_ports:
            return
        previous = self.selected_serial_port()
        known = self._detected_ports or ()
        removed = set(known) - set(devices)
        self._detected_ports = devices
        if previous in removed:
            self._manual_serial_port = None
            if previous.startswith(USB_PORT_PREFIXES):
                self._removed_usb_port = previous
            if self.worker and self.worker.physical_port == previous:
                self.worker.port_removed = True
                self.cancel.set()
                self.note(translate("MainWindow", "Operation interrupted on {port}. If an upload was in progress, "
                                    "reconnect the same calculator and inspect the object before retrying.").format(port=previous))
            if self.link and self.link is not self.demo:
                self.link = None
                if self.stale_source is None:
                    self.show_list(Listing(()))
                else:
                    self.show_list(self.listing, stale_source=self.stale_source, detached=True)
            self.note(translate("MainWindow", "Serial port removed: {port}.").format(port=previous))

        if previous and previous not in removed and (self.link or self.busy):
            selected = previous
        elif self._manual_serial_port is not None:
            selected = self._manual_serial_port
        elif self._removed_usb_port:
            # Leave the field blank until a known USB path returns or the user chooses a port.
            selected = ""
            for port in (self._last_serial_port, self._removed_usb_port):
                if port in devices and port not in known and port.startswith(USB_PORT_PREFIXES):
                    selected = port
                    self._removed_usb_port = None
                    break
        elif self._last_serial_port in devices:
            selected = self._last_serial_port
        else:
            selected = devices[0] if devices else ""
        editor = self.serial_port.lineEdit()
        keep_edit = selected == editor.text() and self._manual_serial_port is not None
        cursor, start, selection = editor.cursorPosition(), editor.selectionStart(), editor.selectedText()
        self.serial_port.clear()
        for device in devices:
            self.serial_port.addItem(device, device)
        index = self.serial_port.findData(selected)
        self.serial_port.setCurrentIndex(index)
        if index < 0:
            self.serial_port.setEditText(selected)
        if keep_edit:
            if selection:
                editor.setSelection(start, len(selection))
            else:
                editor.setCursorPosition(cursor)

    def choose(self):
        target = self.port.currentData()
        self.link = self.demo if target == "demo" else None
        self.serial_port.setVisible(target == "physical")
        self.scan_btn.setVisible(target == "physical")
        if target == "physical":
            self._refresh_serial_ports()
            self.port_timer.start()
        else:
            self.port_timer.stop()
        self.speed.setVisible(target == "physical")
        self.emulator_bar.setVisible(self.is_emulator)
        self.panel_btn.setVisible(self.is_emulator)
        if not self.is_emulator:
            self.calculator_panel.hide()
        self.library_btn.setVisible(not self.is_emulator)
        self._fit_workspace()
        self.show_list(self.demo.listing() if self.link else Listing(()))

    def setup_emulator(self):
        reason = engine_unavailable()
        if reason:
            alert(self, translate("MainWindow", "Emulator Setup"), reason)
            return False
        dialog = EmulatorSetup(self, self.emulator_config)
        if not dialog.exec_():
            return False
        self.emulator_config = dialog.config
        if not self.emulator_config.private:
            self.calculator_panel.hide()
        save_config(self.preferences, self.emulator_config)
        self.enable()
        return True

    def start_emulator(self):
        if self.emulator_config is None and not self.setup_emulator():
            return
        if self.emulator_config.private:
            self.open_panel()
        self.session.start(self.emulator_config, self.mode_combo.currentData())

    def menu_start_emulator(self):
        if self.port.isEnabled() and not self.is_emulator:
            self.port.setCurrentIndex(self.port.findData("emulator"))
        if self.is_emulator and self.start_emulator_btn.isEnabled():
            self.start_emulator()

    def open_panel(self):
        dock = self.calculator_panel
        if self._first_panel_open:
            self._first_panel_open = False
            screen = self.screen()
            needed = self._wide_workspace_width() + dock.minimumSizeHint().width() + 8
            if screen and needed > screen.availableGeometry().width():
                dock.setFloating(True)
        dock.show()
        dock.raise_()
        dock.body.setFocus(Qt.OtherFocusReason)

    def toggle_panel(self):
        if self.panel_btn.isChecked():
            self.open_panel()
        else:
            self.calculator_panel.hide()

    def panel_visibility_changed(self, visible):
        self.panel_btn.setChecked(visible)
        self.update_panel()

    def panel_key_down(self, name):
        if (self.is_emulator and self.calculator_panel.isVisible() and not self.busy and not self.run_dialog
                and not self._closing and self.session.keyboard_enabled):
            self.session.key_down(name)

    def return_to_calculator(self):
        if self.busy or self.run_dialog or self._closing or not self.session.interactive:
            return
        if self.link and self.session.state == "connected":
            self.calculator_panel.body.setFocus(Qt.OtherFocusReason)
            self.connect()  # The ordinary disconnect sends FINISH through the private PTY.
        elif self.session.state == "uncertain":
            if alert(self, translate("MainWindow", "Return to the Calculator?"), translate(
                    "MainWindow", "48Link cannot confirm the current calculator mode. Pressing ON on the emulator "
                    "can interrupt the current operation or discard an unfinished entry. Continue?"), True):
                self.calculator_panel.body.setFocus(Qt.OtherFocusReason)
                self.session.return_to_calculator()

    def update_panel(self):
        session = self.session
        available = self.is_emulator and bool(self.emulator_config and self.emulator_config.private)
        self.panel_btn.setEnabled(available)
        self.panel_btn.setToolTip(
            translate("MainWindow", "Show or hide the HP48GX keyboard and LCD.") if available else
            translate("MainWindow", "Select the 48Link engine in Emulator Setup to use the calculator panel.")
        )
        mode = session.state
        if not available:
            mode = "unavailable"
        elif (mode == "executing" or self.program_runner.active or self.run_dialog) and mode not in {"error", "stopped", "stopping"}:
            mode = "execution"
        elif mode == "connected":
            mode = "transfer" if self.busy else "server"
        elif mode in {"preparing", "running", "disconnected"}:
            mode = "calculator" if session.keyboard_enabled and not self.busy and not self._closing else "transfer"
        self.calculator_panel.set_mode(mode)
        polling = (available and session.interactive and (self.calculator_panel.isVisible() or self.run_dialog)
                   and session.state in {"running", "preparing", "executing", "uncertain", "connected", "disconnected"}
                   and not self._closing)
        if polling and not self.screen_timer.isActive():
            session.request_screen()
            self.screen_timer.start()
        elif not polling:
            self.screen_timer.stop()

    def stop_emulator(self):
        if self.program_runner.active or self.run_dialog:
            return
        self._connect_pending = False
        self.session.stop()

    def session_changed(self, state):
        if self.run_dialog and state in {"stopping", "stopped", "error", "uncertain"}:
            self.run_dialog.reject()
        if state == "error":
            # Keep the failure visible if a close request could not save the profile.
            self._closing = False
        if state in {"stopped", "error", "uncertain"}:
            self._connect_pending = False
        if state in {"stopping", "stopped", "error"} and self.is_emulator:
            if self.busy:
                self.cancel.set()
            self.link = None
            if self.stale_source is None:
                self.show_list(Listing(()))
            else:
                self.enable()
        else:
            self.enable()
        if self.is_emulator:
            self.note(self.emulator_state_text())
        if state == "running" and self._connect_pending:
            QTimer.singleShot(0, self.resume_connect)
        if self._closing and not self.busy and not self.session.active:
            QTimer.singleShot(0, self.close)

    def resume_connect(self):
        if self._connect_pending and self.session.state == "running" and not self._closing:
            self.connect()

    def session_error(self, message):
        self.note(message)
        self.enable()

    def emulator_state_text(self):
        states = {
            "stopped": translate("MainWindow", "Emulator stopped"),
            "starting": translate("MainWindow", "Emulator starting"),
            "running": translate("MainWindow", "Emulator running"),
            "preparing": translate("MainWindow", "Switching calculator mode"),
            "executing": translate("MainWindow", "Running editor program"),
            "uncertain": translate("MainWindow", "Calculator mode unknown"),
            "connected": translate("MainWindow", "Kermit server connected"),
            "disconnected": translate("MainWindow", "Kermit disconnected"),
            "stopping": translate("MainWindow", "Emulator stopping"),
            "error": translate("MainWindow", "Emulator error"),
        }
        return states[self.session.state]

    def show_list(self, listing, *, stale_source=None, detached=False):
        self.listing = listing
        self.stale_source = stale_source
        location = display_path(listing.path)
        if stale_source is not None:
            location = translate("MainWindow", "Possibly stale · {source} · {path}").format(source=stale_source, path=location)
        elif not self.link:
            location = translate("MainWindow", "Disconnected")
        self.hp_path.setText(self.hp_path.fontMetrics().elidedText(location, Qt.ElideMiddle, 320))
        self.hp_path.setToolTip(location)
        count_text = (translate("MainWindow", "Last known objects: {count}") if stale_source is not None
                      else translate("MainWindow", "Objects: {count}"))
        self.hp_count.setText(count_text.format(count=len(listing.items)))
        records = []
        for entry in (() if detached else listing.items):
            kind = display_kind(entry.kind) if self.link is self.demo else entry.kind
            records.append((entry.name, kind, entry.size, entry, f"{entry.name}   {kind}   {entry.checksum}"))
        self._populate_files(self.hp, records)
        self.enable()

    def enable(self):
        ready = not self.busy and not self._closing and self.run_dialog is None
        self.trace_action.setEnabled(ready)
        self.show_trace_action.setEnabled(ready and bool(self.trace_history))
        emu = self.is_emulator
        state = self.session.state
        demo = self.link is self.demo
        online = bool(self.link) and not demo
        usable = ready and self.link and self.stale_source is None
        local = current(self.pc)
        self.port.setEnabled(ready and not online and not self.session.active)
        self.serial_port.setEnabled(ready and not online)
        self.setup_btn.setEnabled(ready and not self.session.active)
        self.start_emulator_btn.setEnabled(ready and not self.session.active)
        self.stop_emulator_btn.setEnabled(ready and self.session.active and state != "stopping")
        self.setup_action.setEnabled(self.setup_btn.isEnabled() and not online)
        self.start_action.setEnabled(self.start_emulator_btn.isEnabled() and not online)
        self.stop_action.setEnabled(emu and self.stop_emulator_btn.isEnabled())
        self.show_calculator_action.setEnabled(bool(emu and self.emulator_config and self.emulator_config.private))
        runnable = ready and emu and not self._connect_pending and self.link is None and self.session.keyboard_enabled
        self.run_program_action.setEnabled(runnable)
        if self.editor_window:
            can_send = bool(usable and not self.listing.unknown and (not emu or self.session.mode == "ASC"))
            self.editor_window.send_btn.setEnabled(can_send)
            self.editor_window.send_btn.setToolTip(
                translate("Editor", "Send the active tab to the connected calculator or Offline Demo.") if can_send else
                translate("Editor", "Sending requires a connection with a readable directory and ASCII transfer mode.")
            )
            self.editor_window.run_btn.setEnabled(runnable)
            self.editor_window.run_btn.setToolTip(
                translate("Editor", "Transfer and execute the current editor contents.") if runnable else
                translate("Editor", "Start the private emulator and return to the calculator stack to run a program.")
            )
        self.mode_combo.setEnabled(ready and not self._connect_pending and state in {"stopped", "error", "running", "disconnected"})
        self.scan_btn.setEnabled(ready and not online)
        self.connect_btn.setEnabled(ready and not self._connect_pending and not demo and (not emu or state in {"running", "connected", "disconnected"}))
        self.connect_btn.setText(
            translate("MainWindow", "Disconnect") if online else translate("MainWindow", "Connect")
        )
        self.refresh_btn.setEnabled(ready and not self._connect_pending)
        self.send_btn.setEnabled(bool(usable and local and not self.listing.unknown))
        self.get_btn.setEnabled(bool(usable and current(self.hp)))
        self.edit_btn.setEnabled(bool(ready and local and local.suffix.lower() in {".rpl",".asc",".txt"}))
        backup_mode = not emu or self.session.mode == "BIN"
        self.backup_btn.setEnabled(bool(usable and self.listing.items and not self.listing.unknown and backup_mode))
        self.verify_action.setEnabled(ready)
        self.check_archive_action.setEnabled(ready)
        self.restore_action.setEnabled(bool(usable and backup_mode and not self.listing.unknown))
        self.recovery_action.setEnabled(bool(usable and online and emu and self.session.interactive
                                             and not self.listing.unknown))
        self.inspect_action.setEnabled(bool(usable and self.pending_names()))
        if not backup_mode and online:
            backup_tip = translate("MainWindow", "Disconnect and reconnect in Binary (BIN) mode to back up emulator objects.")
        else:
            backup_tip = translate(
                "MainWindow", "Back up the objects in the current calculator directory to a new ZIP file on this PC."
            )
        self.backup_btn.setToolTip(backup_tip)
        for w in (self.open_btn, self.new_btn, self.pc, self.hp):
            w.setEnabled(ready)
        self.stop_btn.setVisible(self.busy)
        self.return_editor_btn.setVisible(bool(self.editor_window and self.editor_window.isHidden()))
        self.return_editor_btn.setEnabled(ready)
        self.progress.setVisible(self.busy)
        if emu:
            state = self.emulator_state_text()
        elif demo:
            state = translate("MainWindow", "DEMO")
        elif online:
            state = translate("MainWindow", "CONNECTED")
        else:
            state = translate("MainWindow", "DISCONNECTED")
        self.state.setText(state)
        self.state.setProperty("state", "demo" if demo else "other")
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)
        self.details.setVisible(bool(self.listing.unknown) or self.stale_source is not None)
        if self.stale_source is not None and self.link:
            text = translate("MainWindow", "The previous directory may be stale. Refresh to read it again.")
        elif demo:
            text = translate(
                "MainWindow", "Offline demo. Calculator objects reset when you close 48Link. "
                "Files saved on this PC are kept."
            )
        elif emu and not self.link:
            if self.session.state == "error" and self.session.last_error:
                text = self.session.last_error
            elif self.session.state == "uncertain":
                text = translate("MainWindow", "Check the LCD and choose Return to Calculator in the panel to recover keyboard control.")
            elif self.session.state == "preparing":
                text = translate("MainWindow", "Switching calculator mode. Keyboard input is paused.")
            elif self.session.state == "executing":
                text = translate("RunProgram", "Watch the calculator LCD. Keyboard and file transfers are locked during the run.")
            elif self.session.state in {"running", "disconnected"}:
                if self.session.interactive:
                    text = translate("MainWindow", "Finish any current entry and return to the unshifted stack before choosing Connect.")
                else:
                    text = translate("MainWindow", "Choose a transfer mode and click Connect to read the emulator directory.")
            elif self.session.state in {"starting", "stopping"}:
                text = translate("MainWindow", "Please wait for the emulator session.")
            elif snap_runtime():
                text = translate("MainWindow", "Select your ROM in Emulator Setup, then start the emulator.")
            else:
                text = translate("MainWindow", "Choose an executable, ROM and profile in Emulator Setup, then start the emulator.")
        elif not self.link:
            text = translate(
                "MainWindow", "On the calculator, press right shift then 1 (I/O). Select Wire, Kermit, "
                "and 9600 baud, then Start Server. Click Connect on this PC."
            )
        elif self.listing.unknown:
            text = translate("MainWindow", "Some directory entries could not be read. Send and Backup are disabled.")
        elif emu:
            text = translate(
                "MainWindow", "Emulator profile: {profile} · Transfer mode: {mode}. Disconnect to change modes."
            ).format(profile=self.session.config.profile, mode=self.session.mode)
        else:
            text = translate(
                "MainWindow", "Current calculator directory. Use BIN for libraries and backups "
                "and ASC for User RPL source. Keep OVRW off."
            )
        self.notice.setText(text)
        self.update_panel()

    def show_details(self):
        if self.stale_source is not None:
            rows = [self.hp_path.toolTip(), self.hp_count.text()]
            rows.extend(f"{e.name}   {e.kind}   {e.size:g}   {e.checksum}" for e in self.listing.items)
            rows.extend(self.listing.unknown)
            explain(self, translate("MainWindow", "Previous directory (possibly stale)"), "\n".join(rows))
            return
        explain(self, translate("MainWindow", "Unrecognized Calculator Directory Entries"),
                "\n".join(self.listing.unknown))

    def edit_selected(self):
        if self.edit_btn.isEnabled():
            self.edit(current(self.pc))

    def edit(self, source=None):
        try:
            if self.editor_window is None:
                self.editor_window = Editor(self, self.folder, source)
                self.editor_window.runRequested.connect(self.run_program)
                self.editor_window.sendRequested.connect(self.send_editor)
                self.editor_window.fileSaved.connect(self.editor_saved)
                self.editor_window.finished.connect(self.editor_closed)
            else:
                self.editor_window.folder = self.folder
                if source is None:
                    self.editor_window.new_document()
                else:
                    self.editor_window.open_source(source)
            self.reopen_editor()
            return self.editor_window
        except (Issue, OSError) as exc:
            alert(self, translate("MainWindow", "Unable to Open File"), exc)

    def editor_saved(self, path):
        if path.parent == self.folder:
            self.load_local(path.name)
        self.note(translate("MainWindow", "Saved {file}.").format(file=path))

    def editor_closed(self):
        editor = self.editor_window
        self.editor_window = None
        editor.deleteLater()
        self.enable()

    def reopen_editor(self):
        if self.editor_window:
            show_window(self.editor_window)
            self.enable()

    def run_program(self):
        if not self.run_program_action.isEnabled():
            return
        if not self.program_runner.ready():
            alert(self, translate("RunProgram", "Calculator unavailable"),
                  translate("RunProgram", "Wait for emulator startup and release all calculator keys before trying again."))
            return
        editor = self.editor_window
        if editor is None:
            source = current(self.pc) if self.edit_btn.isEnabled() else None
            editor = self.edit(source)
            if not editor or not source:
                return
        try:
            program = encode_program(editor.editor.source_text())
        except Issue as error:
            alert(editor, translate("Editor", "Cannot run this program"), error)
            return

        self.confirm_program_transfer(program, editor=editor)

    def confirm_program_transfer(self, program=None, editor=None, cleanup=None):
        self.cleanup_item = cleanup

        def start(dialog, accepted):
            if not accepted or self._closing:
                self.cleanup_item = None
                if editor is not None:
                    editor.showNormal()
                return
            if not self.program_runner.ready():
                self.cleanup_item = None
                alert(self, translate("RunProgram", "Calculator unavailable"),
                      translate("RunProgram", "Check the emulator and return to the idle stack before trying again."))
                return
            self.busy = True
            self.stop_btn.setEnabled(True)
            self.enable()
            if editor is not None:
                editor.hide()
            self.open_panel()
            try:
                frame = tuple(dialog.lcd.rows)
                if cleanup is None:
                    self.program_runner.start(program, dialog.values, frame)
                else:
                    self.program_runner.start_cleanup(cleanup, frame, approved=True)
            except (Issue, OSError) as error:
                self.program_failed(str(error))

        self.open_run_dialog(RunProgramDialog(self, cleanup=cleanup is not None), start)

    def open_run_dialog(self, dialog, callback):
        self.calculator_panel.release_keys()
        self.session.release_keys()
        self.run_dialog = dialog
        self.session.screenChanged.connect(dialog.show_frame)

        def answered(result):
            self.session.screenChanged.disconnect(dialog.show_frame)
            self.run_dialog = None
            dialog.deleteLater()
            callback(dialog, bool(result))
            self.enable()

        dialog.finished.connect(answered)
        self.open_panel()
        self.enable()
        dialog.show()
        dialog.raise_()
        self.session.request_screen()

    def confirm_execution(self, prompt):
        if self._closing:
            self.program_runner.cancel()
            return
        if self.cleanup_item:
            prompt = translate("Transfers", "Approve the guarded removal of these recorded objects: {names}.").format(
                names=self.cleanup_item.name)
        self.open_run_dialog(RunProgramDialog(self, prompt, cleanup=self.cleanup_item is not None), self.answer_execution)

    def answer_execution(self, dialog, accepted):
        if self.program_runner.active:
            self.program_runner.confirm_execution(accepted, tuple(dialog.lcd.rows) if accepted else None)

    def end_program(self):
        if self.run_dialog:
            self.run_dialog.reject()
        self.busy = False
        self.enable()
        if self._closing:
            QTimer.singleShot(0, self.close)

    def program_finished(self):
        item, self.cleanup_item = self.cleanup_item, None
        self.end_program()
        if item:
            self.note(translate("Transfers", "Cleanup finished for {names}. Reconnect to inspect the directory.").format(
                names=item.name))
            return
        self.note(translate("RunProgram", "Program completed. Read the result on the calculator LCD."))

    def program_failed(self, message):
        self.cleanup_item = None
        self.end_program()
        self.note(message)
        if not self._closing:
            alert(self, translate("RunProgram", "Program run incomplete"), message)

    def stop(self):
        if self.program_runner.active:
            self.stop_btn.setEnabled(False)
            self.program_runner.cancel()
            return
        self.cancel.set()
        self.stop_btn.setEnabled(False)
        self.note(translate(
            "MainWindow", "Canceling… If you were sending a file, check its status on the calculator."
        ))

    def show_kermit_trace(self):
        heading = translate("MainWindow", "Monotonic timestamps in nanoseconds. Up to 16 recent exchanges. "
                            "Packet times reflect when the application read C-Kermit’s log.")
        explain(self, translate("MainWindow", "Kermit trace"), "\n\n".join([heading, *self.trace_history]))

    def run_job(self, text, job, callback, client=None, on_error=None, on_stale=None, on_discard=None,
                *, trace_operation=None):
        if self.busy or self.run_dialog or self._closing:
            return
        target = client or self.link
        trace = None
        if trace_operation and isinstance(target, Kermit) and self.trace_action.isChecked():
            trace = target.trace = DirectoryTrace(trace_operation)
        self.cancel = target.cancel_event if isinstance(target, Kermit) else Event()
        self.cancel.clear()
        self.busy = True
        self.note(text)
        self.stop_btn.setEnabled(True)
        self.enable()
        worker = self.worker = Task(self, job)
        endpoint = self.session.endpoint if self.is_emulator else None
        worker.physical_port = target.port if isinstance(target, Kermit) and not self.is_emulator else None
        worker.port_removed = False

        def finished():
            # Release this job before presenting a preview. An approved selection
            # can then start a new, separately cancellable job.
            self.worker = None
            self.busy = False
            worker.deleteLater()
            if trace:
                target.trace = None
                if self._closing or worker.port_removed or (endpoint is not None and endpoint is not self.session.endpoint):
                    trace.mark("result discarded")
                elif self.cancel.is_set():
                    trace.mark("cancellation requested")
                elif worker.error is not None or isinstance(worker.result, ConnectionProblem):
                    trace.mark("job failed")
                else:
                    trace.mark("job returned")
                self.trace_history.append("\n".join(trace.lines))
                if trace.counts:
                    self.note(translate("MainWindow", "Kermit trace events") + " · " +
                              ", ".join(f"{event} × {count}" for event, count in trace.counts.items()))
            self.enable()
            if self._closing:
                if on_discard:
                    on_discard(worker.error)
                QTimer.singleShot(0, self.close)
            elif worker.port_removed or (endpoint is not None and endpoint is not self.session.endpoint):
                if on_discard:
                    on_discard(worker.error)
                if on_stale is not None and worker.error is None:
                    on_stale(worker.result)
            else:
                if worker.error is not None:
                    (on_error or self.failed)(worker.error)
                else:
                    callback(worker.result)

        worker.progress.connect(self.note)
        worker.finished.connect(finished)
        worker.start()

    def failed(self, message):
        self.note(translate("MainWindow", "Operation incomplete: {error}").format(error=message.splitlines()[0]))
        if self.link is not self.demo:
            self.link = None
            if self.is_emulator:
                self.session.connection_failed()
            else:
                message = translate("MainWindow", "{error}\n\nCheck the calculator before trying again.").format(error=message)
            self.show_list(Listing(()))
        self.enable()
        alert(self, translate("MainWindow", "Operation Incomplete"), message)

    def connect(self):
        if self.busy or self.run_dialog or self._closing or self.link is self.demo:
            return
        if self.link:
            client = self.link

            def disconnected(_):
                self.link = None
                if self.is_emulator:
                    self.session.set_disconnected()
                self.show_list(Listing(()))
                self.note(translate("MainWindow", "Disconnected. The calculator’s Kermit server has stopped."))

            self.run_job(translate("MainWindow", "Disconnecting…"), lambda _: client.disconnect(), disconnected, client,
                         trace_operation="Disconnect")
            return

        if self.is_emulator:
            self.calculator_panel.release_keys()
            self._connect_pending = True
            try:
                if not self.session.prepare_connection(self.mode_combo.currentData()):
                    return
                self._connect_pending = False
                client = EmulatorKermit(self.session.endpoint, self.session.config.profile)
            except (Issue, OSError) as exc:
                self._connect_pending = False
                self.failed(str(exc))
                return
            request_listing = lambda _: client.listing()
        else:
            path = self.selected_serial_port()
            client = Kermit(path) if path else None
            request_listing = lambda _: physical_listing(client)

        def connected(listing):
            if isinstance(listing, ConnectionProblem):
                self.note(listing.title + (f" · {listing.port}" if listing.port else ""))
                show_connection_problem(self, listing)
                return
            self.link = client
            if self.is_emulator:
                self.session.set_connected()
            else:
                self._last_serial_port = client.port
                if self.preferences is not None:
                    self.preferences.setValue("last_serial_port", client.port)
            self.show_list(listing)
            self.note(translate("MainWindow", "Connected to {port}. Objects in this directory: {count}.").format(
                port=client.title, count=len(listing.items)))

        self.run_job(translate("MainWindow", "Reading the calculator directory…"),
                     request_listing, connected, client, trace_operation="Connect")

    def refresh(self):
        if self.busy or self.run_dialog or self._closing or self._connect_pending:
            return
        started = monotonic()
        self.load_local()
        client = self.link
        if not client:
            self.note(translate("MainWindow", "Calculator directory refresh skipped. No active connection."))
            return
        previous = self.listing

        def read_directory(_):
            listing = client.listing()
            if listing.path == CURRENT_DIRECTORY:
                raise Issue(translate("MainWindow", "The response has no calculator directory header."))
            if listing.unknown:
                raise Issue(translate("MainWindow", "Unrecognized directory entries: {details}").format(
                    details="\n".join(listing.unknown[:4])))
            return listing

        def finished(listing=None, error=None, discarded=False):
            detached = discarded or self.link is not client
            cancelled = self._closing or (self.cancel.is_set() and not detached)
            if error or detached or cancelled:
                if self.is_emulator and not detached and self.link is client:
                    self.link = None
                    self.session.connection_failed()
                self.show_list(previous, stale_source=client.title, detached=detached)
                if cancelled:
                    result = translate("MainWindow", "Refresh cancelled. Previous directory retained.")
                else:
                    result = translate("MainWindow", "Refresh failed. Previous directory retained.")
                if detached and not self._closing:
                    result += " " + translate("MainWindow", "The connection ended during refresh.")
                if error:
                    result += " " + error
            else:
                self.show_list(listing)
                if len(listing.items) == 1:
                    result = translate("MainWindow", "Directory refreshed successfully. 1 object found.")
                else:
                    result = translate("MainWindow", "Directory refreshed successfully. {count} objects found.").format(
                        count=len(listing.items))
            timing = translate("MainWindow", "Elapsed {seconds:.3f} s. Application retries: 0.").format(
                seconds=monotonic() - started)
            if isinstance(client, Kermit):
                if client.list_stats is None:
                    timing += " " + translate("MainWindow", "Kermit packet counters unavailable.")
                else:
                    retries, damaged, timeouts = client.list_stats
                    timing += " " + translate("MainWindow", "Final C-Kermit counters show {retries} retransmissions, "
                                               "{damaged} damaged packets, {timeouts} timeouts. "
                                               "These counters may omit initialization and negotiation errors.").format(
                        retries=retries, damaged=damaged, timeouts=timeouts)
            self.note(f"{result} {timing}")

        self.run_job(translate("MainWindow", "Refreshing the directory listing…"), read_directory, finished, client,
                     on_error=lambda error: finished(error=error),
                     on_discard=lambda error: finished(error=error, discarded=True), trace_operation="Refresh")

    def send(self):
        path = current(self.pc)
        if not path or not self.send_btn.isEnabled():
            return
        try:
            data = read_small(path)
        except (OSError, Issue) as exc:
            alert(self, translate("MainWindow", "File Not Sent"), exc)
            return
        self.send_snapshot(data, path.name, path.stem, self, library=path.suffix.lower() == ".lib")

    def send_editor(self):
        editor = self.editor_window
        if not editor or not editor.send_btn.isEnabled():
            return
        try:
            data = editor.transfer_bytes()
        except (Issue, OSError, UnicodeEncodeError) as exc:
            alert(editor, translate("MainWindow", "File Not Sent"), exc)
            return
        name = editor.name.text().strip()
        label = translate("Editor", "Editor tab · {name}").format(name=name)
        self.send_snapshot(data, label, name, editor)

    def send_snapshot(self, data, source_label, suggested_name, parent, library=False):
        client = self.link
        if not client or self.busy or self.run_dialog or self._closing or self.stale_source is not None:
            return
        expected_path = self.listing.path
        try:
            mode = classify(data)
            proposed = re.sub("[^a-zA-Z0-9_]", "", suggested_name)
            if not proposed or not proposed[0].isalpha():
                proposed = "GX" + proposed
            if self.is_emulator and self.session.mode != mode:
                raise Issue(translate(
                    "MainWindow", "This file requires {mode} mode. Disconnect, select {mode} and reconnect before sending."
                ).format(mode=mode))
            if self.is_emulator:
                hint = translate("MainWindow", "Send to the active emulator profile. Choose an unused object name.")
            elif client.demo:
                hint = translate("MainWindow", "Offline demo. No data will be sent through the serial port.")
            else:
                hint = translate(
                    "MainWindow", "On the calculator, set FMT to {mode}, turn OVRW off and start the Kermit server.\n"
                    "Only send objects from sources you trust."
                ).format(mode=mode)
            prompt = translate(
                "MainWindow", "File: {file}   ·   {mode}   ·   {size} B\n{hint}\n\nNew object name on the calculator:"
            ).format(file=source_label, mode=mode, size=len(data), hint=hint)
            prompt += ("\n" + translate("Transfers", "Read-back verification is enabled.") if self.verify_action.isChecked()
                       else "\n" + translate("Transfers", "Read-back verification is off."))
            name, ok = QInputDialog.getText(
                parent, translate("MainWindow", "Send to HP 48GX"), prompt, text=proposed[:31]
            )
            if not ok or self.link is not client or self.busy or self.run_dialog or self._closing or self.stale_source is not None:
                return
            if self.listing.path != expected_path:
                raise Issue(translate("Transfers", "The calculator directory changed. Review the destination and try again."))
            name = new_name(self.listing, name.strip())
        except (OSError, Issue) as exc:
            alert(parent, translate("MainWindow", "File Not Sent"), exc)
            return

        key = (self.target_identity(), expected_path, name)
        verify = self.verify_action.isChecked()
        previous = self.pending_uploads.get(key)
        self.pending_uploads[key] = data  # Keep the snapshot even if this emulator process disappears.

        def preflight_failed(message):
            if previous is None:
                self.pending_uploads.pop(key, None)
            else:
                self.pending_uploads[key] = previous
            self.failed(message)

        def send_checked(progress):
            try:
                return send_object(client, name, data, expected_path, verify, progress)
            except UploadInterrupted as exc:
                return exc

        def sent(result):
            if isinstance(result, UploadInterrupted):
                self.pending_uploads[key] = data
                self.failed(str(result))
                return
            # Only this callback has an acknowledged send. A later inspection does not.
            notice = None
            if result.asc_program_to_bin:
                notice = translate(
                    "Transfers", "{name}: Transfer completed. The calculator returned a binary object, so 48Link "
                    "could not verify the original User RPL text. Check the object on the calculator before sending again."
                ).format(name=name)
            self.record_upload(result, key, data, upload_notice=notice)
            if self.editor_window is parent:
                parent.status_bar.showMessage(notice or result.message, 10000)
            if result.state in {"verified", "completed"} and library and not client.demo and not self.is_emulator:
                self.note(translate(
                    "MainWindow", "Library transferred. Choose Install Library… for instructions "
                    "on installing it on the calculator."
                ))
        self.run_job(translate("MainWindow", "Sending {name} ({mode})…").format(name=name, mode=mode),
                     send_checked, sent, client, on_error=preflight_failed)

    def target_identity(self):
        if self.is_emulator and self.session.config:
            return ("emulator", self.session.config.profile.resolve())
        if self.link is self.demo:
            return ("demo",)
        return ("physical", self.selected_serial_port())

    def pending_names(self):
        scope = self.target_identity(), self.listing.path
        return sorted(name for target, path, name in self.pending_uploads if (target, path) == scope)

    def record_upload(self, result, key, data, *, upload_notice=None):
        if result.state in {"failed", "unavailable"}:
            self.pending_uploads[key] = data
        else:
            self.pending_uploads.pop(key, None)
        self.note(upload_notice or translate("Transfers", "{name}: {result}").format(name=key[2], result=result.message))
        if result.listing is None and self.link is not self.demo:
            self.failed(result.message)
            return
        if result.listing is not None:
            self.show_list(result.listing)
        self.enable()
        if result.state in {"failed", "unavailable"}:
            alert(self, translate("Transfers", "Upload verification"), upload_notice or result.message)

    def inspect_previous(self):
        client = self.link
        names = self.pending_names()
        if not client or not names or not self.inspect_action.isEnabled():
            return
        name, ok = QInputDialog.getItem(self, translate("Transfers", "Inspect previous upload"),
            translate("Transfers", "Read back an object from the current directory:"), names, 0, False)
        if not ok or self.link is not client:
            return
        key = (self.target_identity(), self.listing.path, name)
        data = self.pending_uploads.get(key)
        if data is None:
            return
        def inspected(result):
            self.record_upload(result, key, data)
            if result.state == "verified":
                self.note(translate("Transfers", "The current object matches the attempted upload. The inspection was read-only."))
        self.run_job(translate("Transfers", "Inspecting {name} without resending…").format(name=name),
                     lambda _: inspect_upload(client, name, data, key[1]), inspected, client)

    def receive(self):
        entry = current(self.hp)
        client = self.link
        if not client or not entry or not self.get_btn.isEnabled():
            return
        folder = self.folder

        remote_path = self.listing.path

        def fetch(progress):
            def check_selection():
                listing = client.listing()
                matches = [item for item in listing.items if item.name.casefold() == entry.name.casefold()]
                ambiguous_header = any(row.lstrip().startswith("{") for row in listing.unknown)
                if listing.path != remote_path or matches != [entry] or ambiguous_header:
                    raise Issue(translate("Transfers", "The selected object or directory changed. Refresh before receiving."))
            check_selection()
            data = client.get(entry.name)
            check_selection()
            if self.cancel.is_set():
                raise Issue(translate("MainWindow", "Canceled."))
            return save_fresh(folder, entry.name, ".hp" if classify(data) == "BIN" else ".rpl", data)

        def received(path):
            self.load_local(path.name)
            self.note(translate("MainWindow", "Received {name} as {file}.").format(name=entry.name, file=path.name))
        self.run_job(translate("MainWindow", "Receiving {name}…").format(name=entry.name), fetch, received, client)

    def review_run_objects(self):
        if not self.recovery_action.isEnabled():
            return
        client = self.link
        if self.session.mode != "ASC":
            alert(self, translate("Transfers", "Temporary run objects"), translate(
                "Transfers", "Disconnect and reconnect in ASCII (ASC) mode to inspect temporary run objects."))
            return
        from recovery import inspect_run_objects

        def review(items):
            if self.link is not client or self.cancel.is_set():
                return
            if not items:
                alert(self, translate("Transfers", "Temporary run objects"), translate(
                    "Transfers", "No recorded run objects were found in this profile and directory."))
                return
            profile = str(self.session.config.profile)
            summary = translate("Transfers", "Profile: {profile}\nDirectory: {directory}\n"
                                "Select one recorded object for cleanup.").format(profile=profile, directory=self.listing.path)
            roles = {"program": translate("Transfers", "Program"), "driver": translate("Transfers", "Driver"),
                     "receipt": translate("Transfers", "Receipt")}
            rows = [(item.name, roles.get(item.role, ""), item.status, item.cleanable) for item in items]
            dialog = ObjectSelection(self, translate("Transfers", "Review temporary run objects"), summary, rows, single=True)
            if not dialog.exec_() or self.link is not client:
                return
            selected = [item for item in items if item.cleanable and item.name in dialog.selected_names()]
            if len(selected) != 1:
                return
            item = selected[0]
            question = translate("Transfers", "Remove {name} ({role}) from {directory} in {profile}?\n\n"
                                 "48Link will leave Kermit, ask you to confirm calculator readiness and compare "
                                 "the object again on the GX before deletion.").format(
                                     name=item.name, role=roles[item.role], directory=item.directory, profile=profile)
            if not alert(self, translate("Transfers", "Approve cleanup"), question, True) or self.link is not client:
                return

            def disconnected(_):
                self.link = None
                self.session.set_disconnected()
                self.show_list(Listing(()))
                if self.program_runner.ready():
                    self.confirm_program_transfer(cleanup=item)
            self.run_job(translate("Transfers", "Returning to calculator for approved cleanup…"),
                         lambda _: client.disconnect(), disconnected, client)

        self.run_job(translate("Transfers", "Inspecting recorded run objects…"), lambda _: inspect_run_objects(client),
                     review, client)

    def choose_archive(self):
        start = backup_destination(self.link, self.folder) if self.link else self.folder
        path, _ = FileChooser.getOpenFileName(self, translate("Transfers", "Choose a backup archive"),
            str(start if start.is_dir() else self.folder), translate("Transfers", "Backup archives (*.zip)"),
            options=QFileDialog.DontUseNativeDialog)
        return Path(path) if path else None

    def archive_error(self, message):
        self.note(message)
        alert(self, translate("Transfers", "Backup review incomplete"), message)

    def archive_source(self, archive):
        if archive.target == "emulator":
            return translate("Transfers", "Emulator profile {profile}").format(profile=archive.profile_id)
        if archive.target == "demo":
            return translate("Transfers", "Offline Demo")
        return translate("Transfers", "Physical Calculator")

    def verify_archive(self):
        if not self.check_archive_action.isEnabled():
            return
        path = self.choose_archive()
        if not path:
            return

        def show(archive):
            if self.cancel.is_set():
                self.note(translate("Transfers", "Archive verification canceled."))
                return
            detail = translate("Transfers", "{file}\n{target} · {directory}\n{count} objects passed ZIP and manifest checks.").format(
                file=path, target=self.archive_source(archive), directory=archive.path, count=len(archive.objects))
            self.note(detail)
            alert(self, translate("Transfers", "Backup archive verified"), detail)
        self.run_job(translate("Transfers", "Verifying backup archive…"), lambda _: read_backup(path), show,
                     on_error=self.archive_error)

    def restore_backup(self):
        if not self.restore_action.isEnabled():
            return
        client = self.link
        path = self.choose_archive()
        if not path or self.link is not client:
            return

        def prepare(_):
            archive = read_backup(path)
            return archive, preview_restore(archive, client)

        def choose(result):
            if self.link is not client or self.cancel.is_set():
                return
            archive, preview = result
            summary = translate("Transfers", "Backup: {archive}\nCreated: {time}\nSource: {target} · {source}\n"
                                "Destination: {client} · {destination}\nSelect objects to restore.").format(
                archive=str(path), time=archive.time, target=self.archive_source(archive), source=archive.path,
                client=client.title, destination=preview.destination)
            rows = [(o.name, f"{o.kind} · {size_str(len(o.data))}", preview.blocked.get(o.name, translate("Transfers", "Available")),
                     o.name not in preview.blocked) for o in archive.objects]
            dialog = ObjectSelection(self, translate("Transfers", "Restore preview"), summary, rows)
            if not dialog.exec_() or self.link is not client:
                return
            selected = dialog.selected_names()
            if not selected:
                return
            message = translate("Transfers", "Restore these objects from {file} to {target} · {directory}?\n\n"
                                "{names}\n\nEach object will be read back and verified before continuing.").format(
                file=path.name, target=self.archive_source(archive), directory=preview.destination,
                names=", ".join(selected))
            if not client.demo and not self.is_emulator:
                message += "\n\n" + translate("Transfers", "Confirm FMT is BIN and OVRW is off on this calculator.")
            if not alert(self, translate("Transfers", "Confirm restoration"), message, True) or self.link is not client:
                return

            from restoration import RestoreInterrupted
            scope = self.target_identity()
            def restore(progress):
                try:
                    return restore_selected(archive, client, preview.destination, selected, progress, self.cancel.is_set)
                except RestoreInterrupted as exc:
                    return exc

            def remember_interruption(result):
                if isinstance(result, RestoreInterrupted):
                    self.pending_uploads[(scope, preview.destination, result.name)] = result.data

            def restored(names):
                if isinstance(names, RestoreInterrupted):
                    remember_interruption(names)
                    self.failed(str(names))
                    return
                self.note(translate("Transfers", "Restored and verified: {names}.").format(names=", ".join(names)))
                self.refresh()
            self.run_job(translate("Transfers", "Restoring selected objects…"), restore, restored, client,
                         on_stale=remember_interruption)
        self.run_job(translate("Transfers", "Checking archive and destination…"), prepare, choose, client,
                     on_error=self.archive_error)

    def snapshot(self):
        folder = self.folder
        client = self.link
        if not client or not self.backup_btn.isEnabled():
            return
        if self.is_emulator:
            if self.session.mode != "BIN":
                return
            hint = translate("MainWindow", "This backup contains emulator objects from the profile {profile}.").format(
                profile=self.session.config.profile)
        elif client.demo:
            hint = translate("MainWindow", "This backup contains demo objects.")
        else:
            hint = translate(
                "MainWindow", "Confirm that the calculator is in BIN mode. Creating a backup leaves calculator data unchanged."
            )
        message = translate(
            "MainWindow", "{hint}\n\nA new ZIP file will be saved in:\n{directory}\n\n"
            "Only the current directory is included. Port memory is excluded."
        ).format(hint=hint, directory=backup_destination(client, folder))
        if not alert(self, translate("MainWindow", "Back up the objects in the current directory?"), message, True):
            return
        if self.link is not client:
            return

        def done(path):
            self.note(translate("MainWindow", "Backup verified and saved as {file}.").format(file=path.name))
            alert(self, translate("MainWindow", "Current Directory Backup"), translate(
                "MainWindow", "Saved to:\n{path}\n\nChoose Open PC Directory to view the backup."
            ).format(path=path))
        self.run_job(translate("MainWindow", "Starting backup…"),
                     lambda p: backup(client, folder, p, self.cancel.is_set), done, client)

    def closeEvent(self, event):
        if self.run_dialog and not self.program_runner.active:
            self.run_dialog.reject()
        if self.editor_window:
            self.editor_window.reject()
            if self.editor_window:
                self.editor_window.showNormal()
                event.ignore()
                return
        if self.is_emulator and (self.busy or self.session.active):
            self._closing = True
            self._connect_pending = False
            event.ignore()
            if self.busy:
                self.stop()
            else:
                self.session.stop()
            self.enable()
            return
        if self.busy:
            self.stop()
            event.ignore()
            return
        if isinstance(self.link, Kermit):
            message = translate(
                "MainWindow", "Press ON on the calculator to stop the Kermit server, or select Cancel and then Disconnect."
            )
            if not alert(self, translate("MainWindow", "Close without sending FINISH?"), message, True):
                event.ignore()
                return
        event.accept()


class _WaylandAccessibility(QObject):
    """Order Qt 5.15.18's own AT-SPI connection before its first export."""

    @classmethod
    def install(cls, app):
        if not snap_runtime() or app.platformName() != "wayland" or qVersion() != "5.15.18":
            return
        from PyQt5.QtDBus import QDBusConnection, QDBusMessage
        # Ask the desktop for its existing local bus. Do not change desktop
        # settings, start a reader or enable accessibility via the environment.
        msg = QDBusMessage.createMethodCall("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress")
        msg.setAutoStartService(False)
        reply = QDBusConnection.sessionBus().call(msg, timeout=1000)
        if reply.type() != QDBusMessage.ReplyMessage:
            qWarning("AT-SPI address unavailable: " + reply.errorName())
            return
        args = reply.arguments()
        if len(args) != 1 or not isinstance(args[0], str) or not args[0].startswith("unix:"):
            qWarning("Unexpected AT-SPI bus address")
            return
        cls(app, args[0])

    def __init__(self, app, address):
        super().__init__(app)
        self.address = address
        self.helper = None
        app.installEventFilter(self)
        QTimer.singleShot(0, self._stop)

    def _stop(self):
        self.parent().removeEventFilter(self)
        if self.helper is None:
            self.deleteLater()

    def eventFilter(self, obj, event):
        if event.type() != QEvent.ChildAdded:
            return False
        meta = obj.metaObject()
        # Private Qt slots, specific to the packaged Qt version. Never
        # invoke them on a different class or while it is being constructed.
        if (meta.className() == "DBusConnection"
                and meta.indexOfSlot("connectA11yBus(QString)") >= 0
                and meta.indexOfSignal("enabledChanged(bool)") >= 0):
            self.parent().removeEventFilter(self)
            self.helper = obj
            QMetaObject.invokeMethod(obj, "connectA11yBus", Qt.QueuedConnection, Q_ARG(str, self.address))
            QMetaObject.invokeMethod(self, "_activate", Qt.QueuedConnection)
        return False

    @pyqtSlot()
    def _activate(self):
        from PyQt5.QtDBus import QDBusConnection
        try:
            bus = QDBusConnection("a11y")
            if not bus.isConnected():
                qWarning("AT-SPI connection unavailable")
            elif bus.objectRegisteredAt("/org/a11y/atspi/cache") is None:
                # Only this application's bridge. Qt manages listener changes.
                QMetaObject.invokeMethod(self.helper, "enabledChanged", Qt.DirectConnection, Q_ARG(bool, True))
        except RuntimeError as exc:
            qWarning("AT-SPI bridge unavailable: " + str(exc))
        finally:
            self.deleteLater()


def app_setup():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    app = QApplication(sys.argv)
    _WaylandAccessibility.install(app)
    configure_language(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setDesktopFileName("48link")
    app_dir = Path(__file__).resolve().parent
    icon_path = app_dir / "snap/gui/icon.png"
    if not icon_path.is_file():
        icon_path = app_dir.parent / "icons/hicolor/512x512/apps/48link.png"
    app.setWindowIcon(QIcon(str(icon_path)))
    apply_desktop_theme(app, QSettings(APP_NAME, APP_NAME).value("appearance", "dark"))
    return app


if __name__ == "__main__":
    app = app_setup()
    try:
        window = Window()
    except OSError as exc:
        alert(None, translate("MainWindow", "Unable to Create the 48Link Directory"), exc)
        sys.exit(1)
    window.show()
    sys.exit(app.exec_())
