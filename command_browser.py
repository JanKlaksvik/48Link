# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Offline User RPL command index and stack diagrams in a modeless Qt window."""
from html import escape
from urllib.parse import quote, unquote

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QTextCursor
from PyQt5.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLineEdit,
                             QListWidget, QSplitter, QTextBrowser,
                             QVBoxLayout)

from command_reference import entries, lookup, search
from i18n import translate
from style import button, label


def _stack(items):
    if not items:
        return escape(translate("CommandBrowser", "None"))
    return " &nbsp;·&nbsp; ".join(escape(item) for item in items)


class CommandBrowser(QDialog):
    insertRequested = pyqtSignal(str, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(translate("CommandBrowser", "48Link · Command Browser"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.resize(930, 640)
        self.current = None
        layout = QVBoxLayout(self)
        layout.addWidget(label(translate("CommandBrowser", "User RPL Command Browser"), "heading"))
        filters = QHBoxLayout()
        layout.addLayout(filters)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText(translate("CommandBrowser", "Search commands"))
        self.query.setAccessibleName(self.query.placeholderText())
        filters.addWidget(self.query, 1)
        self.category = QComboBox()
        self.category.setAccessibleName(translate("CommandBrowser", "Command category"))
        self.category.addItem(translate("CommandBrowser", "All categories"), "")
        for group in sorted({c.category for c in entries()}):
            self.category.addItem(group, group)
        filters.addWidget(self.category)

        split = QSplitter(Qt.Horizontal)
        layout.addWidget(split, 1)
        self.names = QListWidget()
        self.names.setAccessibleName(translate("CommandBrowser", "Matching commands"))
        self.names.setMinimumWidth(125)
        split.addWidget(self.names)
        self.details = QTextBrowser()
        self.details.setAccessibleName(translate("CommandBrowser", "Command details"))
        self.details.setOpenLinks(False)
        self.details.setOpenExternalLinks(False)
        self.details.anchorClicked.connect(self._related)
        split.addWidget(self.details)
        split.setStretchFactor(1, 1)
        split.setSizes([210, 680])

        options = QHBoxLayout()
        layout.addLayout(options)
        self.count = label("", "muted")
        self.count.setWordWrap(True)
        options.addWidget(self.count)
        options.addStretch()
        self.examples = QComboBox()
        self.examples.setAccessibleName(translate("CommandBrowser", "Example selection"))
        options.addWidget(self.examples)
        self.notation = QComboBox()
        self.notation.setAccessibleName(translate("CommandBrowser", "Insertion notation"))
        self.notation.addItem(translate("CommandBrowser", "Match editor notation"), "auto")
        self.notation.addItem(translate("CommandBrowser", "Native symbols"), "native")
        self.notation.addItem(translate("CommandBrowser", "HP ASCII notation"), "ascii")
        options.addWidget(self.notation)
        self.insert_command = button(translate("CommandBrowser", "Insert command"), self._insert_command)
        self.insert_example = button(translate("CommandBrowser", "Insert example"), self._insert_example)
        for control in (self.insert_command, self.insert_example):
            control.setAutoDefault(False)
            options.addWidget(control)

        self.names.currentRowChanged.connect(self._select)
        self.examples.currentIndexChanged.connect(self._render)
        self.query.textChanged.connect(self.refresh)
        self.category.currentIndexChanged.connect(self.refresh)
        QApplication.instance().paletteChanged.connect(self._recolor)
        self.refresh()

    def refresh(self):
        items = search(self.query.text(), self.category.currentData())
        self.names.blockSignals(True)
        self.names.clear()
        self.names.addItems([c.name for c in items])
        self.names.blockSignals(False)
        self.count.setText(translate("CommandBrowser", "{count} commands").format(count=len(items)))
        if items:
            self.names.setCurrentRow(0)
        else:
            self._select(-1)

    def select_command(self, name):
        cmd = lookup(name)
        if cmd is None:
            return False
        self.category.setCurrentIndex(0)
        self.query.clear()
        items = self.names.findItems(cmd.name, Qt.MatchExactly | Qt.MatchCaseSensitive)
        if not items:
            return False
        self.names.setCurrentItem(items[0])
        self.names.scrollToItem(items[0])
        return True

    def _related(self, url):
        if url.scheme() == "command":
            self.select_command(unquote(bytes(url.toEncoded()).decode("ascii").partition(":")[2]))

    def _select(self, row):
        self.current = lookup(self.names.item(row).text()) if row >= 0 else None
        examples = self.current.examples if self.current else ()
        self.examples.blockSignals(True)
        self.examples.clear()
        for i in range(len(examples)):
            self.examples.addItem(translate("CommandBrowser", "Example {number}").format(number=i + 1))
        self.examples.blockSignals(False)
        self.examples.setVisible(len(examples) > 1)
        self.insert_command.setEnabled(self.current is not None)
        self.insert_example.setEnabled(bool(examples))
        self._render()

    def _render(self):
        cmd = self.current
        if not cmd:
            self.details.setPlainText(translate("CommandBrowser", "No matching commands"))
            return
        command_status = (translate("CommandBrowser", "Documented · Firmware tested")
                          if cmd.firmware_tested else translate("CommandBrowser", "Documented"))
        chunks = [
            "<h1>" + escape(cmd.name) + "</h1><h3>" + escape(cmd.full_name) + "</h3>",
            "<p>" + " &nbsp;·&nbsp; ".join(escape(s) for s in (cmd.category, cmd.compatibility, command_status)) + "</p>",
            "<p>" + escape(cmd.description) + "</p>",
        ]
        if any(form != cmd.name for form in cmd.spellings):
            chunks.append("<p><b>" + escape(translate("CommandBrowser", "Other spellings")) +
                          "</b> &nbsp;" + " &nbsp; ".join("<code>" + escape(v) + "</code>" for v in cmd.spellings if v != cmd.name) + "</p>")
        chunks.append("<h3>" + escape(translate("CommandBrowser", "Stack effect")) + "</h3><p>" +
                      escape(translate("CommandBrowser", "Operands are listed from deepest to level 1.")) + "</p>")
        left = escape(translate("CommandBrowser", "Inputs"))
        right = escape(translate("CommandBrowser", "Outputs"))
        chunks.append(f'<table cellspacing="3" cellpadding="4"><tr><th align="left">{left}</th><th></th><th align="left">{right}</th></tr>')
        for sig in cmd.signatures:
            chunks.append("<tr><td>" + _stack(sig.inputs) + "</td><td> → </td><td>" + _stack(sig.outputs) + "</td></tr>")
            if sig.note:
                chunks.append('<tr><td colspan="3"><i>' + escape(sig.note) + "</i></td></tr>")
        chunks.append("</table>")
        index = self.examples.currentIndex()
        if index >= 0:
            ex = cmd.examples[index]
            tested = (translate("CommandBrowser", "Firmware tested on HP48GX revision R") if ex.tested
                      else translate("CommandBrowser", "Unverified example"))
            chunks.extend(("<h3>" + escape(translate("CommandBrowser", "Example")) + "</h3>",
                           "<pre>" + escape(ex.source) + "</pre>", "<p>" + escape(ex.note) + "</p>",
                           "<p><i>" + escape(tested) + "</i></p>"))
        if cmd.related:
            links = ['<a href="command:' + quote(n, safe="") + '">' + escape(n) + "</a>" for n in cmd.related]
            chunks.append("<p><b>" + escape(translate("CommandBrowser", "Related commands")) + "</b> &nbsp;" +
                          " &nbsp; ".join(links) + "</p>")
        chunks.append("<p><b>" + escape(translate("CommandBrowser", "Documentation")) + "</b> &nbsp;" +
                      escape(translate("CommandBrowser", "HP 48G Series Advanced User’s Reference Manual")) +
                      " · " + escape(cmd.source) + "</p>")
        self.details.setHtml("".join(chunks))

    def _recolor(self):
        # QTextDocument resolves link colours when it imports HTML.
        scroll = self.details.verticalScrollBar().value()
        cursor = self.details.textCursor()
        anchor, position = cursor.anchor(), cursor.position()
        self._render()
        cursor.setPosition(anchor)
        cursor.setPosition(position, QTextCursor.KeepAnchor)
        self.details.setTextCursor(cursor)
        self.details.verticalScrollBar().setValue(scroll)

    def show_feedback(self, message):
        self.count.setText(message)

    def _insert_command(self):
        if self.current:
            self.insertRequested.emit(self.current.name, self.notation.currentData())

    def _insert_example(self):
        index = self.examples.currentIndex()
        if self.current and index >= 0:
            self.insertRequested.emit(self.current.examples[index].source, self.notation.currentData())
