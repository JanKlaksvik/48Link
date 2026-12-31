# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Tabbed Qt workspace for editing, saving and transferring User RPL source."""
import os
import re
from pathlib import Path

from PyQt5.QtCore import QEvent, QIODevice, QObject, QSaveFile, QStringListModel, QTimer, Qt, pyqtSignal, pyqtSlot
from PyQt5.QtDBus import QDBusConnection, QDBusMessage, QDBusVariant
from PyQt5.QtGui import QKeySequence, QTextCursor, QTextDocument
from PyQt5.QtWidgets import (
    QAction, QApplication, QCheckBox, QCompleter, QDialog, QFileDialog, QHBoxLayout,
    QLineEdit, QMenuBar, QMessageBox, QSpinBox,
    QStatusBar, QTabWidget, QToolBar, QVBoxLayout, QWidget,
)

from core import HEADER, LIMIT, Issue, check_name, classify, create_only, editor_ascii, read_small
from command_browser import CommandBrowser
from command_reference import completions, encode_spelling, lookup
from editor_templates import symbols, templates
from reference_context import cursor_token
from rpl_charset import decode_spelling
from file_chooser import FileChooser
from i18n import translate
from rpl_editor import RplEdit
from rpl_highlighter import RplHighlighter
from run_source import transfer_delimiters
from style import button, label, show_window


_CONTROL = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]")


def draft_bytes(text):
    """Encode an editable draft, including incomplete programs, as an HP text file."""
    if len(text) > LIMIT:
        raise Issue(translate("Storage", "The file exceeds the 256 KiB size limit."))
    if not text.startswith("%%HP:"):
        text = HEADER + "\n" + text
    try:
        data = editor_ascii(text, preserve_spacing=True)
    except UnicodeEncodeError as error:
        raise Issue(translate("Editor", "Use HP escape sequences for unsupported characters.")) from error
    header, _, body = data.decode("ascii").partition("\n")
    normalized = transfer_delimiters(body)
    if not re.match(r"%%HP:\s*T\(3\)", header) and (not text.isascii() or normalized != body):
        raise Issue(translate("Editor", "Use a T(3) header to encode editor symbols or plain program delimiters."))
    data = (header + "\n" + normalized).encode("ascii")
    if len(data) > LIMIT:
        raise Issue(translate("Storage", "The file exceeds the 256 KiB size limit."))
    if _CONTROL.search(data):
        raise Issue(translate("RunSource", "The source contains an unexpected control character."))
    return data


def _path(file):
    path = Path(file).absolute()
    return path.parent.resolve() / path.name


class CommandCompleter(QCompleter):
    """Claim explicit acceptance before the text editor processes Enter or Tab."""

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.KeyPress and self.popup().isVisible()
                and not (event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))):
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
                index = self.popup().currentIndex()
                if index.isValid():
                    self.activated[str].emit(index.data())
                return True
            if event.key() == Qt.Key_Escape:
                self.popup().hide()
                return True
        return super().eventFilter(watched, event)


class ProgramTab(RplEdit):
    """A buffer owns its save target, on-disk snapshot and transfer name."""

    def __init__(self, folder, name, source, original, text, font_size, syntax_enabled):
        super().__init__()
        self.folder = Path(folder).resolve()
        self.object_name = name
        self.source = source
        self.original = original
        self.test_manager = None
        self.highlighter = RplHighlighter(self.document(), self.palette(), enabled=syntax_enabled)
        self.setPlainText(text)
        self.set_font_size(font_size)
        self.document().setModified(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange and hasattr(self, "highlighter"):
            self.highlighter.set_palette(self.palette())


class Editor(QDialog):
    runRequested = pyqtSignal()
    sendRequested = pyqtSignal()
    fileSaved = pyqtSignal(object)

    def __init__(self, parent, folder, source=None):
        super().__init__(parent)
        self.folder = Path(folder).resolve()
        self.saved = None
        self.serial = 0
        self.reference_window = None
        self.completion_context = None
        self.completion_model = QStringListModel(self)
        self.completer = CommandCompleter(self.completion_model, self)
        self.completer.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self.completer.setMaxVisibleItems(8)
        self.completer.activated[str].connect(self.accept_completion)
        self.preferences = getattr(parent, "preferences", None)
        self.setWindowTitle(translate("Editor", "48Link · User RPL Editor"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        # Wayland can center a transient over a tiled parent, clipping the
        # side that touches the screen edge. Limit only the initial width.
        width = 900
        if QApplication.platformName() == "wayland" and parent is not None and parent.isVisible():
            width = min(width, parent.width())
        self.resize(width, 610)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 8)
        layout.setSpacing(6)
        self.menu = QMenuBar(self)
        self.menu.setNativeMenuBar(False)
        layout.addWidget(self.menu)
        self._build_menus()
        self.symbol_bar = QToolBar(translate("Editor", "RPL symbols"), self)
        self.symbol_bar.setAccessibleName(self.symbol_bar.windowTitle())
        self.symbol_bar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        layout.addWidget(self.symbol_bar)
        for symbol in symbols():
            action = self.symbol_bar.addAction(symbol.label)
            action.setToolTip(symbol.hint)
            key = self.symbol_bar.widgetForAction(action)
            key.setMinimumSize(32, 28)
            key.setStyleSheet("QToolButton {font: 14pt monospace;}")
            action.triggered.connect(lambda checked=False, s=symbol: self.insert_symbol(s.text))
        self.symbol_bar.addSeparator()
        self.symbol_bar.addWidget(label(translate("Editor", "Font size")))
        self.font_control = QSpinBox()
        self.font_control.setAccessibleName(translate("Editor", "Editor font size"))
        self.font_control.setRange(8, 32)
        self.font_control.setSuffix(translate("Editor", " pt"))
        setting = self.preferences.value("editor/fontSize", 12) if self.preferences is not None else 12
        try:
            size = int(setting)
        except (ValueError, TypeError):
            size = 12
        self.font_control.setValue(size)
        self.font_control.valueChanged.connect(self._change_font)
        self.symbol_bar.addWidget(self.font_control)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setAccessibleName(translate("Editor", "Open programs"))
        layout.addWidget(self.tabs, 1)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)

        self._build_find_bar(layout)
        row = QHBoxLayout()
        layout.addLayout(row)
        caption = label(translate("Editor", "Object name"))
        self.name = QLineEdit()
        self.name.setAccessibleName(caption.text())
        self.name.setPlaceholderText(translate("Editor", "Filename without .rpl"))
        self.name.setMaxLength(31)
        self.name.setMaximumWidth(210)
        self.name.setToolTip(translate("Editor", "Suggested calculator name and first filename for a new program."))
        self.name.textChanged.connect(self._name_changed)
        row.addWidget(caption)
        row.addWidget(self.name)
        row.addStretch()
        self.send_btn = button(translate("Editor", "Send to Calculator"), self.sendRequested.emit)
        self.run_btn = button(translate("Editor", "Run in Emulator"), self.runRequested.emit, "primary")
        for control in (self.send_btn, self.run_btn):
            control.setAutoDefault(False)
            row.addWidget(control)
        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(True)
        self.position = label("")
        self.metrics = label("")
        self.metrics.setContentsMargins(12, 0, 0, 0)
        self.save_status = label("")
        self.status_bar.addWidget(self.position)
        self.status_bar.addWidget(self.metrics, 1)
        self.status_bar.addPermanentWidget(self.save_status)
        layout.addWidget(self.status_bar)
        if source is None:
            self.new_document()
        else:
            self.open_source(source)

    @property
    def editor(self):
        return self.tabs.currentWidget()

    @property
    def source(self):
        return self.editor.source if self.editor else None

    def _add_action(self, menu, title, shortcut, callback):
        action = QAction(title, self)
        if shortcut:
            if isinstance(shortcut, QKeySequence.StandardKey):
                action.setShortcuts(shortcut)
            else:
                action.setShortcut(shortcut)
        action.triggered.connect(lambda checked=False: callback())
        menu.addAction(action)
        return action

    def _build_menus(self):
        file = self.menu.addMenu(translate("Editor", "&File"))
        self._add_action(file, translate("Editor", "&New"), QKeySequence.New, self.new_document)
        self._add_action(file, translate("Editor", "&Open…"), QKeySequence.Open, self.choose_file)
        self._add_action(file, translate("Editor", "&Save"), QKeySequence.Save, self.save)
        self._add_action(file, translate("Editor", "Save &As…"), "Ctrl+Shift+S", self.save_as)
        file.addSeparator()
        self._add_action(file, translate("Editor", "&Close Tab"), QKeySequence.Close, self.close_tab)
        edit = self.menu.addMenu(translate("Editor", "&Edit"))
        self.edit_actions = {}
        for title, shortcut, command in (
            (translate("Editor", "&Undo"), QKeySequence.Undo, "undo"),
            (translate("Editor", "&Redo"), QKeySequence.Redo, "redo"),
            (translate("Editor", "Cu&t"), QKeySequence.Cut, "cut"),
            (translate("Editor", "&Copy"), QKeySequence.Copy, "copy"),
            (translate("Editor", "&Paste"), QKeySequence.Paste, "paste"),
            (translate("Editor", "Select &All"), QKeySequence.SelectAll, "selectAll"),
        ):
            if command == "cut":
                edit.addSeparator()
            self.edit_actions[command] = self._add_action(edit, title, shortcut, lambda cmd=command: self._edit(cmd))
        edit.addSeparator()
        self._add_action(edit, translate("Editor", "&Find…"), QKeySequence.Find, self.show_find)
        self._add_action(edit, translate("Editor", "Find &Next"), QKeySequence.FindNext, self.find_next)
        self._add_action(edit, translate("Editor", "Find &Previous"), QKeySequence.FindPrevious,
                         lambda: self.find_next(True))
        self._add_action(edit, translate("Editor", "&Replace…"), QKeySequence.Replace, lambda: self.show_find(True))
        self.template_menu = self.menu.addMenu(translate("Editor", "&Templates"))
        self.template_menu.setToolTipsVisible(True)
        for template in templates():
            action = self._add_action(self.template_menu, template.title, None, lambda t=template: self.new_document(t))
            action.setToolTip(template.hint)
        view = self.menu.addMenu(translate("Editor", "&View"))
        self.syntax_action = view.addAction(translate("Editor", "Syntax Highlighting"))
        self.syntax_action.setCheckable(True)
        enabled = (self.preferences.value("editor/syntaxHighlighting", True, type=bool)
                   if self.preferences is not None else True)
        self.syntax_action.setChecked(enabled)
        self.syntax_action.toggled.connect(self._set_syntax_enabled)
        view.addSeparator()
        self._add_action(view, translate("Editor", "Increase Font Size"), QKeySequence.ZoomIn,
                         lambda: self.font_control.stepUp())
        self._add_action(view, translate("Editor", "Decrease Font Size"), QKeySequence.ZoomOut,
                         lambda: self.font_control.stepDown())
        self._add_action(view, translate("Editor", "Reset Font Size"), "Ctrl+0", lambda: self.font_control.setValue(12))
        self._add_action(view, translate("Editor", "Next Tab"), "Ctrl+PgDown", lambda: self._step_tab(1))
        self._add_action(view, translate("Editor", "Previous Tab"), "Ctrl+PgUp", lambda: self._step_tab(-1))
        tests = self.menu.addMenu(translate("Editor", "&Tests"))
        self.test_action = self._add_action(tests, translate("Editor", "Test Manager…"), None, self.open_test_manager)
        reference = self.menu.addMenu(translate("Editor", "&Reference"))
        self.browser_action = self._add_action(reference, translate("Editor", "Command Browser…"), None, self.open_reference)
        self.help_action = self._add_action(reference, translate("Editor", "Help for Command at Cursor"), "F1", self.context_help)
        self.completion_action = self._add_action(reference, translate("Editor", "Complete Command"), "Ctrl+Space", self.complete_command)
        for action in (self.help_action, self.completion_action):
            action.setShortcutContext(Qt.WidgetShortcut)

    def _edit(self, command):
        focus = QApplication.focusWidget()
        target = focus if isinstance(focus, QLineEdit) and self.isAncestorOf(focus) else self.editor
        getattr(target, command)()

    def _step_tab(self, delta):
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + delta) % self.tabs.count())

    def _build_find_bar(self, layout):
        self.find_bar = QWidget()
        rows = QVBoxLayout(self.find_bar)
        rows.setContentsMargins(0, 0, 0, 0)
        search = QHBoxLayout()
        rows.addLayout(search)
        self.query = QLineEdit()
        self.query.setAccessibleName(translate("Editor", "Find text"))
        self.query.setPlaceholderText(self.query.accessibleName())
        self.query.returnPressed.connect(self.find_next)
        self.query.textChanged.connect(lambda: self.find_info.clear())
        search.addWidget(self.query, 1)
        for caption, slot in ((translate("Editor", "Previous"), lambda: self.find_next(True)),
                              (translate("Editor", "Next"), self.find_next)):
            control = button(caption, slot)
            control.setAutoDefault(False)
            search.addWidget(control)
        self.match_case = QCheckBox(translate("Editor", "Match case"))
        self.match_case.setChecked(True)
        search.addWidget(self.match_case)
        dismiss = button(translate("Dialog", "Close"), self.hide_find)
        dismiss.setAutoDefault(False)
        search.addWidget(dismiss)
        self.replace_row = QWidget()
        replace = QHBoxLayout(self.replace_row)
        replace.setContentsMargins(0, 0, 0, 0)
        self.replacement = QLineEdit()
        self.replacement.setAccessibleName(translate("Editor", "Replacement text"))
        self.replacement.setPlaceholderText(self.replacement.accessibleName())
        self.replacement.returnPressed.connect(self.replace_one)
        replace.addWidget(self.replacement, 1)
        for caption, slot in ((translate("Editor", "Replace"), self.replace_one),
                              (translate("Editor", "Replace All"), self.replace_all)):
            control = button(caption, slot)
            control.setAutoDefault(False)
            replace.addWidget(control)
        rows.addWidget(self.replace_row)
        self.find_info = label("", "muted")
        search.addWidget(self.find_info)
        layout.addWidget(self.find_bar)
        self.find_bar.hide()

    def show_find(self, replace=False):
        selection = self.editor.textCursor().selectedText()
        if selection and "\u2029" not in selection:
            self.query.setText(selection)
        self.find_bar.show()
        self.replace_row.setVisible(replace)
        self.find_info.clear()
        self.query.setFocus()
        self.query.selectAll()

    def hide_find(self):
        self.find_bar.hide()
        self.editor.setFocus()

    def _flags(self):
        return QTextDocument.FindFlags(QTextDocument.FindCaseSensitively if self.match_case.isChecked() else 0)

    def _announce_find(self, text):
        target = QApplication.focusWidget()
        bus = QDBusConnection("a11y")
        if bus.isConnected() and target is not None and self.isAncestorOf(target):
            _FindNotice(bus, target, text)

    def find_next(self, backwards=False):
        if not self.query.text():
            self.show_find(self.replace_row.isVisible())
            return False
        flags = self._flags()
        if backwards:
            flags |= QTextDocument.FindBackward
        doc = self.editor.document()
        cursor = doc.find(self.query.text(), self.editor.textCursor(), flags)
        if cursor.isNull():
            start = doc.characterCount() - 1 if backwards else 0
            cursor = doc.find(self.query.text(), start, flags)
        if cursor.isNull():
            cursor = self.editor.textCursor()
            cursor.clearSelection()
            self.editor.setTextCursor(cursor)
            message = translate("Editor", "No matches")
            self.find_info.setText(message)
            self._announce_find(message)
            return False
        self.editor.setTextCursor(cursor)
        self.editor.ensureCursorVisible()
        self.find_info.clear()
        cursor.setPosition(cursor.selectionStart())
        column = self._column(cursor)
        line = cursor.block().text()
        start = column - 1
        context = line[max(0, start - 20):start + 40]
        self._announce_find(translate("Editor", "Match, line {line}, column {column}. {context}").format(
            line=cursor.blockNumber() + 1, column=column, context=" ".join(context.split())))
        return True

    def replace_one(self):
        cursor = self.editor.textCursor()
        query = self.query.text()
        if not query:
            return
        # Use Qt's own find semantics to validate the selection, including case.
        found = self.editor.document().find(query, cursor.selectionStart(), self._flags())
        if not (cursor.hasSelection() and not found.isNull() and
                (cursor.selectionStart(), cursor.selectionEnd()) == (found.selectionStart(), found.selectionEnd())):
            self.find_next()
            return
        cursor.insertText(self.replacement.text())
        self.editor.setTextCursor(cursor)
        self.find_next()

    def replace_all(self):
        query = self.query.text()
        if not query:
            return
        doc = self.editor.document()
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        count = 0
        while True:
            match = doc.find(query, edit, self._flags())
            if match.isNull():
                break
            edit.setPosition(match.selectionStart())
            edit.setPosition(match.selectionEnd(), QTextCursor.KeepAnchor)
            edit.insertText(self.replacement.text())
            count += 1
        edit.endEditBlock()
        self.find_info.setText(translate("Editor", "{count} replacements").format(count=count))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and not self.find_bar.isHidden():
            self.hide_find()
            event.accept()
        else:
            super().keyPressEvent(event)

    def open_test_manager(self):
        from rpl_test_manager import TestManager
        page = self.editor
        if page.test_manager is None:
            manager = TestManager(self, page)
            page.test_manager = manager

            def closed():
                page.test_manager = None
                manager.deleteLater()

            manager.finished.connect(closed)
        manager = page.test_manager
        show_window(manager)
        return manager

    def open_reference(self, name=None):
        if self.reference_window is None:
            self.reference_window = CommandBrowser(self)
            self.reference_window.insertRequested.connect(self.insert_reference)
        browser = self.reference_window
        if name is not None:
            browser.select_command(name)
        show_window(browser)
        if name is None:
            browser.query.setFocus()
        else:
            browser.details.setFocus()
        return browser

    def context_help(self):
        token = cursor_token(self.editor.textCursor())
        command = lookup(token.spelling, token.mode) if token is not None else None
        if command is not None:
            self.open_reference(command.name)
        else:
            self.status_bar.showMessage(translate("Editor", "No documented command at the cursor."), 4500)

    def complete_command(self):
        page = self.editor
        if page.isReadOnly():
            return
        ctx = cursor_token(page.textCursor(), completion=True)
        choices = completions(ctx.spelling, ctx.mode) if ctx else ()
        if not choices:
            self.completion_context = None
            self.completer.popup().hide()
            self.status_bar.showMessage(translate("Editor", "No matching command at the cursor."), 4500)
            return
        self.completer.setWidget(page)
        self.completion_context = (page, ctx, page.document().revision())
        self.completion_model.setStringList(list(choices))
        self.completer.setCompletionPrefix("")
        self.completer.setCurrentRow(0)
        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.currentIndex())
        rect = page.cursorRect()
        rect.setWidth(max(155, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 16))
        self.completer.complete(rect)

    def _refine_completion(self):
        if self.completion_context and self.completer.popup().isVisible():
            self.complete_command()

    def accept_completion(self, spelling):
        target = self.completion_context
        self.completion_context = None
        self.completer.popup().hide()
        if not target:
            return
        page, token, revision = target
        if (page is not self.editor or page.isReadOnly() or page.document().revision() != revision
                or cursor_token(page.textCursor(), completion=True) != token
                or spelling not in self.completion_model.stringList()):
            return
        cursor = page.textCursor()
        cursor.setPosition(token.start)
        cursor.setPosition(token.end, QTextCursor.KeepAnchor)
        cursor.insertText(spelling)
        page.setTextCursor(cursor)
        page.setFocus()

    def insert_reference(self, source, notation="auto"):
        page = self.editor
        if page is None or page.isReadOnly():
            return
        text = page.source_text()
        header = text.partition("\n")[0]
        cursor = page.textCursor()
        if header.startswith("%%HP:"):
            if cursor.selectionStart() < len(header.encode("utf-16-le")) // 2 + 1:
                self._insertion_feedback(translate("Editor", "Place the cursor in the program body to insert reference text."))
                return
            match = re.search(r"T\(([0-3])\)", header)
            mode = int(match[1]) if match else 0
        else:
            mode = 3
        # The notation selector applies to the active tab at insertion time.
        encoded = encode_spelling(source)
        ascii_form = notation == "ascii" or (notation == "auto" and (
            mode != 3 or (text.isascii() and ("\\<<" in text or "\\171" in text))))
        insertion = encoded if ascii_form else source
        if mode != 3 and (not insertion.isascii() or decode_spelling(insertion, mode) is None):
            self._insertion_feedback(translate("Editor", "This spelling requires a compatible HP ASCII header."))
            return
        doc = page.document()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        if start and not doc.characterAt(start - 1).isspace():
            insertion = " " + insertion
        if end < doc.characterCount() - 1 and not doc.characterAt(end).isspace():
            insertion += " "
        cursor.insertText(insertion)
        page.setTextCursor(cursor)
        if self.reference_window:
            self.reference_window.hide()
        show_window(self)
        page.setFocus()

    def _insertion_feedback(self, message):
        self.status_bar.showMessage(message, 6000)
        if self.reference_window:
            self.reference_window.show_feedback(message)

    def insert_symbol(self, text):
        self.editor.insertPlainText(text)
        self.editor.setFocus()

    def _set_syntax_enabled(self, enabled):
        if self.preferences is not None:
            self.preferences.setValue("editor/syntaxHighlighting", enabled)
        for index in range(self.tabs.count()):
            self.tabs.widget(index).highlighter.set_enabled(enabled)

    def _change_font(self, size):
        if self.preferences is not None:
            self.preferences.setValue("editor/fontSize", size)
        for index in range(self.tabs.count()):
            self.tabs.widget(index).set_font_size(size)

    def _name_changed(self, value):
        if self.editor:
            self.editor.object_name = value
            self._update_title(self.editor)

    def _add_tab(self, name, path, original, text, dirty=False):
        page = ProgramTab(self.folder, name, path, original, text, self.font_control.value(),
                          self.syntax_action.isChecked())
        page.addActions([self.help_action, self.completion_action])
        page.document().modificationChanged.connect(lambda: self._update_title(page))
        page.cursorPositionChanged.connect(lambda: self._cursor_moved(page))
        # Layout-only recoloring also emits textChanged. Recount bytes only after content edits.
        page.document().contentsChange.connect(lambda: self._text_changed(page))
        index = self.tabs.addTab(page, "")
        self.tabs.setCurrentIndex(index)
        page.document().setModified(dirty)
        self._update_title(page)
        page.setFocus()
        return page

    def new_document(self, template=None):
        self.serial += 1
        name = "MYPROG" if self.serial == 1 else f"MYPROG{self.serial}"
        chosen = template or templates()[0]
        page = self._add_tab(name, None, None, chosen.source, dirty=template is not None)
        cursor = page.textCursor()
        cursor.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, 2)
        cursor.movePosition(QTextCursor.StartOfBlock)
        line = cursor.block().text()
        cursor.setPosition(cursor.position() + len(line) - len(line.lstrip(" ")))
        page.setTextCursor(cursor)
        if template is not None:
            self.status_bar.showMessage(template.hint, 10000)
        return page

    def open_source(self, file):
        path = _path(file)
        for index in range(self.tabs.count()):
            if self.tabs.widget(index).source == path:
                self.tabs.setCurrentIndex(index)
                self.editor.setFocus()
                return self.editor
        data = read_small(path)
        if not data.isascii() or _CONTROL.search(data.replace(b"\r", b"\n")) or data.startswith(b"HPHP"):
            raise Issue(translate("Editor", "The editor accepts ASCII User RPL source files only."))
        return self._add_tab(path.stem, path, data, data.decode("ascii"))

    def choose_file(self):
        files, _ = FileChooser.getOpenFileNames(
            self, translate("Editor", "Open programs"), str(self.source.parent if self.source else self.editor.folder),
            translate("Editor", "User RPL files (*.rpl *.asc *.txt *.prg);;All files (*)"))
        for file in files:
            try:
                self.open_source(file)
            except (Issue, OSError) as error:
                self._error(translate("Editor", "Cannot open file"), error)

    def _tab_changed(self, index):
        self.completion_context = None
        self.completer.popup().hide()
        if index < 0:
            return
        page = self.editor
        self.name.setText(page.object_name)
        self.find_info.clear()
        self.status_bar.clearMessage()
        self._cursor_moved(page)
        self._text_changed(page)
        self._update_title(page)

    @staticmethod
    def _column(cursor):
        # Qt character offsets are UTF-16, while the status reports user text.
        line = cursor.block().text().encode("utf-16-le")
        return len(line[:2 * cursor.positionInBlock()].decode("utf-16-le", "ignore")) + 1

    def _cursor_moved(self, page):
        if page is self.editor:
            cursor = page.textCursor()
            self.position.setText(translate("Editor", "Ln {line}, Col {column}").format(
                line=cursor.blockNumber() + 1, column=self._column(cursor)))

    def _text_changed(self, page):
        if page is self.editor:
            if self.completion_context and self.completer.popup().isVisible():
                QTimer.singleShot(0, self._refine_completion)
            text = page.source_text()
            try:
                size = translate("Editor", "{size} transfer bytes").format(size=len(draft_bytes(text)))
            except Issue:
                size = translate("Editor", "Transfer size unavailable")
            self.metrics.setText(translate("Editor", "{count} characters  ·  {size}").format(count=len(text), size=size))

    def _update_title(self, page):
        index = self.tabs.indexOf(page)
        if index < 0:
            return
        title = page.source.name if page.source else page.object_name or translate("Editor", "Untitled")
        dirty = page.document().isModified()
        self.tabs.setTabText(index, ("• " if dirty else "") + title.replace("&", "&&"))
        self.tabs.setTabToolTip(index, str(page.source) if page.source else title)
        if page is self.editor:
            state = translate("Editor", "Modified") if dirty else (
                translate("Editor", "Saved") if page.source else translate("Editor", "New"))
            self.save_status.setText(state)

    def transfer_bytes(self):
        data = draft_bytes(self.editor.source_text())
        if classify(data) != "ASC":
            raise Issue(translate("Editor", "The editor accepts ASCII User RPL source files only."))
        return data

    def _error(self, title, error):
        from dialogs import alert
        alert(self, title, error)

    def _write(self, path, expected):
        page = self.editor
        data = draft_bytes(page.source_text())
        if any(self.tabs.widget(i) is not page and self.tabs.widget(i).source == path for i in range(self.tabs.count())):
            raise Issue(translate("Editor", "This file is open in another tab. Choose a different destination."))
        if expected is None:
            create_only(path, data)
        else:
            # Preserve the last complete file if validation, writing or commit fails.
            output = QSaveFile(str(path))
            output.setDirectWriteFallback(False)
            if not output.open(QIODevice.WriteOnly):
                raise OSError(output.errorString())
            try:
                if output.write(data) != len(data):
                    raise OSError(output.errorString())
                if read_small(path) != expected:
                    raise Issue(translate("Editor", "The file changed on disk. Use Save As to keep both versions."))
                if not output.commit():
                    raise OSError(output.errorString())
            finally:
                if output.isOpen():
                    output.cancelWriting()
        page.source, page.original = path, data
        self.saved = path
        page.document().setModified(False)
        self._update_title(page)
        self.fileSaved.emit(path)
        return True

    def save(self):
        try:
            page = self.editor
            if page.source:
                original = page.original.decode("ascii").replace("\r\n", "\n").replace("\r", "\n")
                if page.source_text() == original:
                    if read_small(page.source) != page.original:
                        raise Issue(translate("Editor", "The file changed on disk. Use Save As to keep both versions."))
                    page.document().setModified(False)
                    self.saved = page.source
                    return True
                return self._write(page.source, page.original)
            return self._write(page.folder / (check_name(self.name.text().strip()) + ".rpl"), None)
        except FileExistsError:
            self._error(translate("Editor", "Filename already exists"),
                        translate("Editor", "Use Save As to choose another filename."))
        except (Issue, OSError) as error:
            self._error(translate("Editor", "Cannot save file"), error)
        return False

    def save_as(self):
        page = self.editor
        suggestion = page.source or page.folder / ((self.name.text().strip() or "MYPROG") + ".rpl")
        file, _ = FileChooser.getSaveFileName(
            self, translate("Editor", "Save program as"), str(suggestion),
            translate("Editor", "User RPL files (*.rpl *.asc *.txt *.prg);;All files (*)"),
            options=QFileDialog.DontConfirmOverwrite)
        if not file:
            return False
        path = _path(file)
        if not path.suffix:
            path = path.with_suffix(".rpl")
        if path == page.source:
            return self.save()
        try:
            # A new name must remain unused; an existing destination requires a separate decision.
            expected = None
            if os.path.lexists(path):
                from dialogs import alert
                expected = read_small(path)
                if not alert(self, translate("Editor", "Replace existing file?"),
                             translate("Editor", "Save this draft over {file}?").format(file=path), True):
                    return False
            if self._write(path, expected):
                self.name.setText(path.stem)
                return True
        except (Issue, OSError) as error:
            self._error(translate("Editor", "Cannot save file"), error)
        return False

    def _can_close(self, index, retry):
        page = self.tabs.widget(index)
        if page.test_manager is not None and not page.test_manager.allow_close(retry):
            return False
        if not page.document().isModified():
            return True
        self.tabs.setCurrentIndex(index)
        from dialogs import alert
        result = alert(self, translate("Editor", "Save changes before closing?"),
                       translate("Editor", "The program {name} has unsaved changes.").format(
                           name=page.source or page.object_name), confirm="save_discard")
        if result == QMessageBox.Save:
            return self.save()
        return result is True or result == QMessageBox.Discard

    def close_tab(self, index=None):
        index = self.tabs.currentIndex() if index is None else index
        page = self.tabs.widget(index)
        if page is None:
            return False
        def retry():
            current = self.tabs.indexOf(page)
            if current >= 0:
                self.close_tab(current)
        if not self._can_close(index, retry):
            return False
        if page.test_manager:
            # The suite-close decision has already been made for this page.
            page.test_manager.done(QDialog.Rejected)
        if self.tabs.count() == 1:
            super().reject()
        else:
            self.tabs.removeTab(index)
            page.deleteLater()
            self.editor.setFocus()
        return True

    def reject(self):
        # Keep every tab in place if a later decision cancels closing the window.
        for index in range(self.tabs.count()):
            if not self._can_close(index, self.reject):
                return
        for index in range(self.tabs.count()):
            manager = self.tabs.widget(index).test_manager
            if manager:
                manager.done(QDialog.Rejected)
        super().reject()


class _FindNotice(QObject):
    """Give Orca the text of a transient description on the focused control."""

    interface = "org.a11y.atspi.Event.Object"

    def __init__(self, bus, target, text):
        super().__init__(target)
        self.bus = bus
        self.text = text
        # Qt 5 sends an object reference for DescriptionChanged. Listen only
        # for our own legacy signal to obtain the control's AT-SPI path.
        QTimer.singleShot(500, self.deleteLater)
        if bus.connect(bus.baseService(), "", self.interface, "PropertyChange",
                       ["accessible-description"], "siiv(so)", self._send):
            previous = target.accessibleDescription()
            target.setAccessibleDescription(text)
            target.setAccessibleDescription(previous)

    @pyqtSlot(QDBusMessage)
    def _send(self, event):
        text, self.text = self.text, None
        if not text or not self.parent().hasFocus():
            return
        self.path = event.path()
        self._change(text)
        # Orca 50 coalesces adjacent property events and filters similar
        # descriptions. End the notice separately so repeats are audible.
        QTimer.singleShot(175, self._clear)

    def _clear(self):
        self._change("")
        self.deleteLater()

    def _change(self, value):
        signal = QDBusMessage.createSignal(self.path, self.interface, "PropertyChange")
        signal.setArguments(["accessible-description", 0, 0, QDBusVariant(value), {}])
        self.bus.send(signal)
