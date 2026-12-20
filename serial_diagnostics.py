# SPDX-License-Identifier: GPL-3.0-only
"""Physical connection diagnostics and user-controlled Snap command copying."""
from dataclasses import dataclass
import errno
import math
import os
import re
import subprocess

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QTextOption
from PyQt5.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFrame, QLabel,
                             QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget)

from bundled_engine import snap_runtime
from i18n import translate
from transport import KermitFailure, PORT, SerialPortError, TransferTimeout


DISCOVER_SLOTS = "LC_ALL=C snap interface --attrs serial-port"
NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
INSTANCE = re.compile(rf"{NAME}(?:_[a-z0-9]{{1,10}})?")
SLOT = re.compile(rf"(?P<provider>{NAME})?(?::(?P<slot>{NAME}))?(?: \([^\n]*\))?:")


@dataclass(frozen=True)
class ConnectionProblem:
    title: str
    advice: str
    details: str
    port: str
    command: str = ""
    instance: str = ""


def serial_plug_connected():
    """None means snapd could not establish the state of this instance's plug."""
    try:
        proc = subprocess.run(["/usr/bin/snapctl", "is-connected", "serial-port"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0:
        return True
    if proc.returncode == 1 and not proc.stdout.strip():
        return False
    return None


def matching_slot(details, port):
    """Match the exact path in an English snap interface --attrs serial-port listing."""
    if not PORT.fullmatch(port) or len(details) > 128 * 1024:
        return None
    details = details.replace("\r\n", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", details):
        return None
    if re.findall(r"^name:[ \t]+(\S+)[ \t]*$", details, re.MULTILINE) != ["serial-port"]:
        return None
    sections = re.split(r"^slots:[ \t]*\n", details, flags=re.MULTILINE)
    if len(sections) != 2:
        return None
    slots = re.split(r"^\S", sections[1], maxsplit=1, flags=re.MULTILINE)[0]
    matches = []
    seen = set()
    for record in re.split(r"^  - ", slots, flags=re.MULTILINE)[1:]:
        header, _, attrs = record.partition("\n")
        paths = re.findall(r"^      path:[ \t]+(\S+)[ \t]*$", attrs, re.MULTILINE)
        endpoint = SLOT.fullmatch(header)
        if not endpoint:
            if port in paths:
                return None
            continue
        provider, slot = endpoint["provider"] or "", endpoint["slot"]
        if not provider and not slot:
            return None
        # snap hides the endpoint name if it is identical to the interface.
        identity = f"{provider}:{slot or 'serial-port'}"
        if identity in seen or len(paths) > 1:
            return None
        seen.add(identity)
        if paths == [port]:
            matches.append(identity)
    return matches[0] if len(matches) == 1 else None


def _category(error):
    if isinstance(error, TransferTimeout):
        return "timeout"
    if isinstance(error, SerialPortError):
        if error.errno in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
            return "missing"
        if error.errno in (errno.EBUSY, errno.EAGAIN):
            return "busy"
        if error.errno in (errno.EACCES, errno.EPERM):
            return "denied"
    if isinstance(error, KermitFailure):
        # C-Kermit owns the desktop tty. Its diagnostics are emitted with LC_ALL=C.
        log = error.details.lower()
        if ("access to lock denied" in log or "lockfile directory denied" in log
                or re.search(r"/(?:var|run)/lock[^\n]*permission denied", log)):
            return "lock_permission"
        if re.search(r"device or resource busy|(?:device is|already|line) in use|is locked|locked by", log):
            return "busy"
        if "permission denied" in log or "operation not permitted" in log:
            return "denied"
        if "no such device" in log or ("no such file or directory" in log and "/dev/tty" in log):
            return "missing"
        if re.search(r"timed? ?out|too many retries", log):
            return "timeout"
    return None


def physical_listing(client):
    """Run the initial directory request in the existing cancellable worker."""
    port = client.port if client else ""
    detail = ""
    if client:
        try:
            return client.listing()
        except (SerialPortError, TransferTimeout, KermitFailure) as exc:
            kind = _category(exc)
            if not kind:
                raise
            detail = exc.details if isinstance(exc, KermitFailure) else str(exc)
    else:
        kind = "missing"

    if kind == "busy":
        return ConnectionProblem(translate("Serial", "Serial port busy"),
                                 translate("Serial", "Close or disconnect the terminal, transfer tool or other 48Link session using {port}. Then select Connect again.").format(port=port),
                                 detail, port)
    if kind == "timeout":
        return ConnectionProblem(translate("Serial", "Calculator communication timed out"),
                                 translate("Serial", "Check the cable and selected adapter. On the HP48GX, select Wire at 9600 baud, start the Kermit server, then select Connect again."),
                                 detail, port)
    if kind == "lock_permission":
        return ConnectionProblem(translate("Serial", "Serial lock permission denied"),
                                 translate("Serial", "Ask your administrator to check C-Kermit's access to the system serial lock directory. Keep existing locks in place."),
                                 detail, port)
    if kind == "missing":
        title = translate("Serial", "Serial device unavailable") if port else translate("Serial", "Select a serial port")
        advice = translate("Serial", "Plug in the serial adapter. Select its device path in the port list or enter it manually, then select Connect.")
    else:
        title = translate("Serial", "Serial port permission denied")
        advice = translate("Serial", "Check the device owner, group and access rights. Ask your administrator for access to its serial group (usually dialout on Ubuntu). After a group change, sign out and sign back in.")
    command = f"ls -l -- {port}" if kind == "denied" and PORT.fullmatch(port) else ""
    instance = ""
    if snap_runtime():
        instance = os.environ.get("SNAP_INSTANCE_NAME", os.environ.get("SNAP_NAME", ""))
        state = serial_plug_connected()
        if state is False:
            status = translate("Serial", "The serial-port plug for this Snap is disconnected.")
            if kind == "denied":
                advice = translate("Serial", "Connect the plug to the slot for your adapter, then try Connect again.")
        elif state is True:
            status = translate("Serial", "The Snap's serial-port plug is connected. Check that the connected slot belongs to your selected adapter.")
        else:
            status = translate("Serial", "48Link could not determine the Snap's serial-port connection status.")
        snap_name = instance.partition("_")[0]
        if not INSTANCE.fullmatch(instance) or len(snap_name) > 40 or not re.search("[a-z]", snap_name):
            instance = ""
        elif state is not False:
            status += " " + translate("Serial", "Run snap connections {instance} in a host terminal to see the plug and its connected slot.").format(instance=instance)
        advice = status + "\n\n" + advice
        command = DISCOVER_SLOTS
    return ConnectionProblem(title, advice, detail, port, command, instance)


def show_connection_problem(parent, problem):
    dialog = QDialog(parent)
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.setWindowTitle(problem.title)
    layout = QVBoxLayout(dialog)
    messages = QWidget()
    paragraphs = QVBoxLayout(messages)
    paragraphs.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(messages)
    layout.addWidget(scroll)

    def fit_height():
        # Give wrapped instructions their natural height while the monitor has room.
        # On short screens or after a vertical resize, only the paragraphs scroll.
        margins = layout.contentsMargins()
        width = dialog.width() - margins.left() - margins.right()
        controls = layout.sizeHint().height() - scroll.sizeHint().height()
        decoration = dialog.frameGeometry().height() - dialog.height()
        available = dialog.screen().availableGeometry().height() - decoration
        desired = controls + messages.heightForWidth(width)
        dialog.resize(dialog.width(), min(available, max(dialog.height(), desired)))

    def paragraph(text):
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        paragraphs.addWidget(label)
        return label

    paragraph(problem.advice)
    if problem.details:
        paragraph(problem.details)
    if problem.command:
        if problem.command == DISCOVER_SLOTS:
            discovery_help = translate("Serial", "Run this command in a host terminal. Copy its output and choose Paste Adapter Details to match a slot to the selected device.")
            instructions = paragraph(discovery_help)
        command = QTextEdit()
        command.setReadOnly(True)
        command.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        command.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        command.setAccessibleName(translate("Serial", "Terminal command"))

        def fit_command(size):
            height = math.ceil(size.height()) + 2 * command.frameWidth()
            command.setFixedHeight(min(height, dialog.screen().availableGeometry().height() // 2))
            if dialog.isVisible():
                fit_height()

        command.document().documentLayout().documentSizeChanged.connect(fit_command)
        command.setPlainText(problem.command)
        command.document().adjustSize()
        layout.addWidget(command)
        copy = QPushButton(translate("Serial", "Copy Command"))
        copy.clicked.connect(lambda: QApplication.clipboard().setText(command.toPlainText()))
        layout.addWidget(copy, alignment=Qt.AlignLeft)
        if problem.command == DISCOVER_SLOTS:
            paste = QPushButton(translate("Serial", "Paste Adapter Details"))
            layout.addWidget(paste, alignment=Qt.AlignLeft)
            status = paragraph("")
            status.hide()

            def match():
                slot = matching_slot(QApplication.clipboard().text(), problem.port)
                if not problem.port:
                    message = translate("Serial", "First select or enter the adapter's path from the terminal output in 48Link, then select Connect.")
                elif not slot or not problem.instance:
                    message = translate("Serial", "A unique slot for this port could not be identified. Reconnect the adapter and check the path under slots in the terminal output.")
                else:
                    instructions.setText(translate("Serial", "Adapter {port} matched. Choose Copy Command, paste the command into a host terminal and run it to authorize the adapter. Then return to 48Link and select Connect.").format(port=problem.port))
                    command.setPlainText(f"sudo snap connect {problem.instance}:serial-port {slot}")
                    status.hide()
                    fit_height()
                    scroll.ensureWidgetVisible(instructions)
                    return
                instructions.setText(discovery_help)
                command.setPlainText(DISCOVER_SLOTS)
                status.setText(message)
                status.show()
                fit_height()
                scroll.ensureWidgetVisible(status)

            paste.clicked.connect(match)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    width = min(530, dialog.screen().availableGeometry().width())
    if parent is not None:
        width = min(width, parent.width())
    dialog.resize(width, 1)
    fit_height()
    dialog.exec_()
