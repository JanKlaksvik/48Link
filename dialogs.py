# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""48Link • editor and on-device library installation guide."""
from time import monotonic

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
                             QMessageBox, QRadioButton, QCheckBox)

from calculator_panel import CalculatorLCD
from core import Issue
from editor_workspace import Editor
from i18n import translate
from style import label, button
from run_source import parse_inputs


def guide_text():
    return "\n\n".join((
        translate("Guide", "Serial connection and Kermit setup"),
        translate("Guide", "1. Select Physical Calculator and plug in the USB-to-RS-232 adapter. "
                  "Choose the port that appears, or click Scan to refresh the list. Connect the HP48 serial cable."),
        translate("Guide", "2. Open the target directory on the calculator. Press right shift, then 1 (I/O), "
                  "and select Transfer. Choose Wire, Kermit, 9600 baud, no parity, and checksum 3. "
                  "Leave OVRW off. Set FMT to BIN for libraries and backups or ASC for User RPL source. "
                  "Return to I/O and choose Start Server, or run SERVER."),
        translate("Guide", "3. Click Connect to read the calculator directory. Click Refresh after making changes "
                  "on the calculator. To change FMT, disconnect, change the setting, restart the Kermit server, "
                  "and reconnect."),
        translate("Guide", "4. Send MIDDEL.rpl in ASC mode. Disconnect and find MIDDEL under VAR. "
                  "On an empty stack, enter 2 ENTER 4 and run MIDDEL. The result should be 3. "
                  "If you see a string, check FMT."),
        translate("Guide", "If Connect fails, follow the instructions for the selected port. "
                  "In a strict Snap, check that its serial-port plug is connected to your adapter. "
                  "Copy Command places the displayed command on the clipboard for you to review in a terminal. "
                  "See Help → User Manual for physical connection troubleshooting."),
        translate("Guide", "A backup saves the objects reported by the Kermit server in the current directory. "
                  "It excludes hidden settings and port memory. The ZIP archive is saved in the selected "
                  "PC directory. If a transfer fails or is canceled, check the calculator before retrying."),
    ))


def alert(parent, title, text, confirm=False):
    box = QMessageBox(parent)
    box.setWindowTitle("48Link")
    box.setIcon(QMessageBox.Question if confirm else QMessageBox.Information)
    box.setTextFormat(Qt.PlainText)
    box.setText(title)
    box.setInformativeText(str(text))
    if confirm == "save_discard":
        box.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        box.setEscapeButton(QMessageBox.Cancel)
        return box.exec_()
    if confirm:
        yes = box.addButton(translate("Dialog", "Continue"), QMessageBox.AcceptRole)
        no = box.addButton(translate("Dialog", "Cancel"), QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.exec_()
        return box.clickedButton() == yes
    box.addButton(translate("Dialog", "OK"), QMessageBox.AcceptRole)
    box.exec_()


def explain(parent, title, content):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.resize(645, 480)
    layout = QVBoxLayout(d)
    layout.addWidget(label(title, "heading"))
    body = QPlainTextEdit(content)
    body.setReadOnly(True)
    body.setStyleSheet("font: 11pt 'DejaVu Sans'; padding:12px;")
    layout.addWidget(body)
    layout.addWidget(button(translate("Dialog", "Close"), d.accept, "primary"), alignment=Qt.AlignRight)
    d.exec_()


def library_guide(parent, name="FEM48"):
    content = "\n\n".join((
        translate("LibraryGuide", "48Link transfers the library file. Install it on the physical calculator "
                  "after the transfer."),
        translate("LibraryGuide", "1. Back up important data. Extract the archive on your PC. For FEM48, "
                  "select libs/HP48G/FEM48.lib and consult the supplied manual for add-on modules. "
                  "Select the HP 48 version of the library."),
        translate("LibraryGuide", "2. Set FMT to BIN and start the Kermit server. Send the library under an "
                  "unused variable name, such as {name}. Disconnect after confirming the transfer.").format(name=name),
        translate("LibraryGuide", "3. Open VAR. Recall the variable to the stack with '{name}' RCL, using the "
                  "name you chose. Verify that stack level 1 shows a Library object and the expected library "
                  "number (1605 for FEM48 5.3). Stop if the object is a string or another type. "
                  "If that library number is already installed, stop before overwriting it.").format(name=name),
        translate("LibraryGuide", "4. With the library at stack level 1, enter 0 and press STO to store it in "
                  "internal memory. Check that sufficient memory is available. Turn the calculator off and on, "
                  "then press right shift and 2 (LIBRARY) to check the installation. Follow the library manual "
                  "if it gives different instructions."),
        translate("LibraryGuide", "You run the stack commands on the calculator. 48Link leaves existing variables "
                  "in place. A physical ROM card requires a separate compatible library file for transfer."),
    ))
    explain(parent, translate("LibraryGuide", "Install a Library on the HP 48GX"), content)


class RunProgramDialog(QDialog):
    """Confirm the calculator state against a fresh LCD frame at each handoff."""

    def __init__(self, parent, execution_prompt=None, cleanup=False):
        super().__init__(parent)
        self.cleanup = cleanup
        self.frame_since = None
        self.setWindowTitle(translate("RunProgram", "Run in Emulator"))
        self.setWindowModality(Qt.ApplicationModal)
        layout = QVBoxLayout(self)
        title = (translate("RunProgram", "Execute the transferred program") if execution_prompt else
                 translate("RunProgram", "Run the current editor contents"))
        if cleanup:
            title = (translate("Transfers", "Execute approved cleanup") if execution_prompt else
                     translate("Transfers", "Prepare approved cleanup"))
            self.setWindowTitle(translate("Transfers", "Clean up temporary objects"))
        layout.addWidget(label(title, "heading"))
        self.inputs = None
        if execution_prompt:
            message = label(execution_prompt)
            message.setWordWrap(True)
            layout.addWidget(message)
            if cleanup:
                effects = label(translate("Transfers", "The GX will compare the selected object to the recorded copy. "
                                          "After cleanup it removes the temporary helper objects."))
            else:
                effects = label(translate(
                    "RunProgram", "The draft runs with normal HP48GX firmware permissions. Its commands can "
                    "change or clear the stack and can modify or delete stored objects."
                ))
            effects.setWordWrap(True)
            layout.addWidget(effects)
        elif cleanup:
            message = label(translate("Transfers", "Confirm the live stack before transferring the cleanup program."))
            message.setWordWrap(True)
            layout.addWidget(message)
        else:
            io_help = label(translate("RunProgram", "The transfer sets GX I/O to ASCII with translation mode 3."))
            io_help.setWordWrap(True)
            layout.addWidget(io_help)
            self.existing = QRadioButton(translate("RunProgram", "Use the existing calculator stack"))
            self.with_inputs = QRadioButton(translate("RunProgram", "Push numeric inputs onto the existing stack"))
            self.existing.setChecked(True)
            layout.addWidget(self.existing)
            layout.addWidget(self.with_inputs)
            self.inputs = QPlainTextEdit()
            self.inputs.setAccessibleName(translate("RunProgram", "Numeric stack inputs"))
            self.inputs.setPlaceholderText(translate("RunProgram", "One number per line, first input first"))
            self.inputs.setFixedHeight(64)
            self.inputs.setEnabled(False)
            self.with_inputs.toggled.connect(self.inputs.setEnabled)
            layout.addWidget(self.inputs)
        self.lcd = CalculatorLCD(self)
        self.lcd.set_scale(3)
        layout.addWidget(self.lcd)
        if cleanup and execution_prompt:
            confirmation = translate("Transfers", "I approve removing the selected object and cleanup helpers.")
        elif execution_prompt:
            confirmation = translate(
                "RunProgram", "I approve execution and removal of unchanged run objects."
            )
        else:
            confirmation = translate("RunProgram", "I confirm the idle stack and standard keys.")
        self.ready = QCheckBox(confirmation)
        self.ready.setEnabled(False)
        layout.addWidget(self.ready)
        help_text = label(translate(
            "RunProgram", "Check for an unfinished entry, menu prompt, dialog or error. Confirm that USER mode "
            "is off and alpha uses the standard uppercase keys. 48Link checks shift, alpha and busy indicators "
            "before sending keys. Cancel if the calculator needs attention."
        ), "muted")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button(translate("Dialog", "Cancel"), self.reject))
        action = (translate("RunProgram", "Execute Program") if execution_prompt else
                  translate("RunProgram", "Transfer Program"))
        if cleanup:
            action = translate("Transfers", "Execute cleanup") if execution_prompt else translate("Transfers", "Prepare cleanup")
        self.run_btn = button(action, self.accept, "primary")
        self.run_btn.setEnabled(False)
        self.ready.toggled.connect(self.run_btn.setEnabled)
        row.addWidget(self.run_btn)
        layout.addLayout(row)
        self.values = ()
        # Wrapped text needs more height than Qt's default minimum-size hint.
        # Keep the fixed-height LCD clear of the consent and action controls.
        width = max(490, layout.minimumSize().width())
        self.setMinimumSize(width, layout.totalHeightForWidth(width))
        self.resize(self.minimumSize())

    def show_frame(self, rows):
        previous = self.lcd.rows
        valid = self.lcd.set_frame(rows) and self.lcd.rows and any("#" in row for row in self.lcd.rows)
        if not valid:
            self.lcd.set_frame(None)
        now = monotonic()
        if not valid or self.lcd.rows != previous:
            self.ready.setChecked(False)
            self.frame_since = now if valid else None
        # FINISH can briefly show the stack under a still-changing soft menu.
        # Require repeat frames before approval; the worker separately checks
        # all pixels and native annunciators immediately before typing.
        stable = self.frame_since is not None and now - self.frame_since >= 0.6
        self.ready.setEnabled(bool(valid and (not self.cleanup or stable)))

    def accept(self):
        if not self.ready.isEnabled() or not self.ready.isChecked():
            return
        if self.inputs is not None and self.with_inputs.isChecked():
            try:
                self.values = parse_inputs(self.inputs.toPlainText())
                if not self.values:
                    raise Issue(translate("RunProgram", "Enter at least one numeric input or select the existing stack."))
            except Issue as error:
                alert(self, translate("RunProgram", "Invalid stack inputs"), error)
                return
        super().accept()
