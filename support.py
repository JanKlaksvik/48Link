# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Voluntary development support through the desktop's external browser."""
import json
from pathlib import Path

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QApplication, QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from i18n import translate
from style import label


SUPPORT_CONFIG = Path(__file__).with_name("support.json")


def donation_url(config_path=None):
    """Read the maintainer's optional HTTPS link locally, without probing it."""
    path = SUPPORT_CONFIG if config_path is None else Path(config_path)
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    address = settings.get("donation_url") if isinstance(settings, dict) else None
    if not isinstance(address, str) or not address.isprintable() or any(c.isspace() for c in address):
        return None
    url = QUrl(address, QUrl.StrictMode)
    if not url.isValid() or url.scheme() != "https" or not url.host() or "@" in url.authority():
        return None
    return url


class SupportDialog(QDialog):
    def __init__(self, parent=None, config_path=None):
        super().__init__(parent)
        self.config_path = config_path
        self.setWindowTitle(translate("Support", "Support Development"))
        self.resize(490, 260)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        mark = label()
        mark.setPixmap(QApplication.windowIcon().pixmap(56, 56))
        header.addWidget(mark)
        name = QVBoxLayout()
        name.setSpacing(2)
        name.addWidget(label("48Link", "heading"))
        name.addWidget(label(translate("MainWindow", "Calculator Development Studio"), "muted"))
        header.addLayout(name, 1)
        layout.addLayout(header)

        free = label(translate("Support", "48Link is free to use. All features are available without payment."))
        free.setWordWrap(True)
        layout.addWidget(free)
        purpose = label(translate("Support", "Donations are entirely voluntary. They support continued "
                                  "development, maintenance, testing and documentation."))
        purpose.setWordWrap(True)
        layout.addWidget(purpose)
        self.status_label = label("", "muted")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        layout.addStretch()

        actions = QHBoxLayout()
        actions.addStretch()
        self.donate_button = QPushButton(translate("Support", "Open Donation Page"))
        self.donate_button.setAutoDefault(False)
        self.donate_button.clicked.connect(self.open_donation_page)
        actions.addWidget(self.donate_button)
        close = QPushButton(translate("Dialog", "Close"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        close.setFocus(Qt.OtherFocusReason)
        self.refresh_url()

    def refresh_url(self):
        self.url = donation_url(self.config_path)
        self.donate_button.setEnabled(self.url is not None)
        if self.url is None:
            self.status_label.setText(translate("Support", "A donation page has not been configured."))
        else:
            self.status_label.setText(translate("Support", "Opens {host} in your default web browser.").format(
                host=self.url.host()))

    def open_donation_page(self):
        if self.url is None:
            return
        if QDesktopServices.openUrl(self.url):
            self.status_label.setText(translate("Support", "Asked your web browser to open {host}.").format(
                host=self.url.host()))
        else:
            self.status_label.setText(translate("Support", "Could not open the donation page. "
                                                "Check your default web browser and try again."))
