# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Selection and preview for backup restoration and emulator object recovery."""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView,
                             QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout)

from i18n import translate


class ObjectSelection(QDialog):
    def __init__(self, parent, title, description, rows, single=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 420)
        layout = QVBoxLayout(self)
        summary = QLabel(description)
        summary.setTextFormat(Qt.PlainText)
        summary.setWordWrap(True)
        layout.addWidget(summary)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([translate("Transfers", "Object"), translate("Transfers", "Type or role"),
                                              translate("Transfers", "Status")])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        for name, kind, state, allowed in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            for col, text in enumerate((name, kind, state)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if not col and allowed:
                    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Unchecked)
                else:
                    item.setFlags(Qt.ItemIsEnabled if allowed else Qt.NoItemFlags)
                self.table.setItem(row, col, item)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.review = buttons.button(QDialogButtonBox.Ok)
        self.review.setText(translate("Transfers", "Review selection…"))
        self.review.setEnabled(False)
        def changed(item):
            if single and item.checkState() == Qt.Checked:
                self.table.blockSignals(True)
                for row in range(self.table.rowCount()):
                    other = self.table.item(row, 0)
                    if row != item.row() and other.checkState() == Qt.Checked:
                        other.setCheckState(Qt.Unchecked)
                self.table.blockSignals(False)
            self.review.setEnabled(bool(self.selected_names()))

        self.table.itemChanged.connect(changed)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_names(self):
        return tuple(self.table.item(row, 0).text() for row in range(self.table.rowCount())
                     if self.table.item(row, 0).checkState() == Qt.Checked)
