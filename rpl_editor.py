# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""User RPL source editing, line numbers and matching structural delimiters."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import re

from PyQt5.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PyQt5.QtGui import QFontDatabase, QPainter, QPalette, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from i18n import translate


INDENT = "  "
_LEX = re.compile(
    r'(?P<string>"(?:[^"\\]|\\.)*(?:"|\\?\Z)|\'[^\']*(?:\'|\Z))|'
    r'(?P<comment>@[^@\n]*@?)|\\<<|\\>>|\\171|\\187|\\[^\s]|[«»{}\[\]]|'
    r'[^\s«»{}\[\]"\'@\\]+',
    re.DOTALL,
)
_SPELLINGS = {r"\<<": "«", "<<": "«", r"\171": "«",
              r"\>>": "»", ">>": "»", r"\187": "»"}
# Admissible next structural marker for each opening or intermediate keyword.
_NEXT = {
    "«": {"»"}, "{": {"}"}, "[": {"]"},
    "IF": {"THEN"}, "IFERR": {"THEN"}, "THEN": {"ELSE", "END"}, "ELSE": {"END"},
    "DO": {"UNTIL"}, "UNTIL": {"END"}, "WHILE": {"REPEAT"}, "REPEAT": {"END"},
    "FOR": {"NEXT", "STEP"}, "START": {"NEXT", "STEP"},
}
_MIDDLE = {"THEN", "ELSE", "UNTIL", "REPEAT"}
_OPEN = _NEXT.keys() - _MIDDLE
_CLOSE = {"»", "}", "]", "END", "NEXT", "STEP"}


@dataclass(frozen=True)
class Marker:
    name: str
    start: int
    end: int


class StructureIndex:
    """Locations in QTextCursor's UTF-16 units. Strings, comments and quoted names are opaque."""

    def __init__(self, source):
        self.markers = []
        self.groups = {}
        self.owners = {}
        self.strings = []
        self.string_starts = []
        astral = [m.start() for m in re.finditer(r"[\U00010000-\U0010ffff]", source)]

        def offset(index):
            return index + bisect_left(astral, index)

        frames = []
        begin = 0
        if source.startswith("%%HP:"):
            header_end = source.find("\n")
            begin = len(source) if header_end == -1 else header_end + 1
        for match in _LEX.finditer(source, begin):
            token = match.group()
            if match.lastgroup == "string":
                end = offset(match.end())
                # At EOF an unterminated literal still owns the cursor after its final character.
                terminated = len(token) > 1 and token.endswith(token[0])
                if terminated and token[0] == '"':
                    backslashes = len(token[:-1]) - len(token[:-1].rstrip("\\"))
                    terminated = backslashes % 2 == 0
                self.string_starts.append(offset(match.start()))
                self.strings.append(end if terminated else end + 1)
                continue
            if match.lastgroup == "comment":
                continue
            if token in {"<<", ">>"} and (
                    (match.start() and not source[match.start() - 1].isspace()) or
                    (match.end() < len(source) and not source[match.end()].isspace())):
                continue
            name = _SPELLINGS.get(token, token)
            if name not in _NEXT and name not in _CLOSE and name != "CASE":
                continue
            marker = Marker(name, offset(match.start()), offset(match.end()))
            self.markers.append(marker)
            if name in _OPEN or name == "CASE":
                frames.append([marker])
            elif frames and frames[-1][0].name == "CASE" and name == "THEN":
                # CASE has its own END, and each THEN clause has a separate END.
                frames.append([marker])
            elif frames:
                frame = frames[-1]
                permitted = {"END"} if frame[-1].name == "CASE" else _NEXT[frame[-1].name]
                if name not in permitted:
                    frames.clear()
                    continue
                self.owners[marker.start] = frame[0]
                frame.append(marker)
                if name in _CLOSE:
                    group = tuple(frame)
                    self.groups.update((member.start, group) for member in group)
                    frames.pop()
        self.starts = [m.start for m in self.markers]

    def group_at(self, position):
        index = bisect_right(self.starts, position) - 1
        if index >= 0:
            token = self.markers[index]
            if position <= token.end:
                return self.groups.get(token.start, ())
        return ()

    def in_literal(self, position):
        index = bisect_left(self.string_starts, position) - 1
        return index >= 0 and position < self.strings[index]

    def within(self, start, end):
        return self.markers[bisect_left(self.starts, start):bisect_left(self.starts, end)]


class LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAccessibleName(translate("Editor", "Line numbers"))

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        editor = self.editor
        painter = QPainter(self)
        painter.setFont(editor.font())
        palette = editor.palette()
        painter.fillRect(event.rect(), palette.brush(QPalette.AlternateBase))
        block = editor.firstVisibleBlock()
        current = editor.textCursor().blockNumber()
        while block.isValid():
            top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
            if top > event.rect().bottom():
                break
            if block.isVisible() and top + editor.blockBoundingRect(block).height() >= event.rect().top():
                role = QPalette.Text if block.blockNumber() == current else QPalette.WindowText
                painter.setPen(palette.color(role))
                painter.drawText(0, top, self.width() - 7, editor.fontMetrics().height(),
                                 Qt.AlignRight | Qt.AlignVCenter, str(block.blockNumber() + 1))
            block = block.next()


class RplEdit(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("rplSource")
        self.setAccessibleName(translate("Editor", "User RPL source"))
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.numbers = LineNumbers(self)
        self._index = None
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(70)
        self._refresh.timeout.connect(self._highlight)
        self.blockCountChanged.connect(self._layout_gutter)
        self.updateRequest.connect(self._update_gutter)
        self.document().contentsChange.connect(self._source_changed)
        self.cursorPositionChanged.connect(self._cursor_changed)
        self.set_font_size(11)

    def set_font_size(self, points):
        self._points = min(32, max(8, int(points)))
        family = QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
        if not QFontDatabase().isFixedPitch(family):
            family = "monospace"
        self.setStyleSheet('QPlainTextEdit#rplSource {font-family: "%s"; font-size: %dpt; padding: 0;}' %
                           (family, self._points))
        self.ensurePolished()
        self._layout_gutter()

    def font_size(self):
        return self._points

    def gutter_width(self):
        return 14 + self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount()))

    def _layout_gutter(self):
        width = self.gutter_width()
        self.setViewportMargins(width, 0, 0, 0)
        area = self.contentsRect()
        self.numbers.setGeometry(QRect(area.left(), area.top(), width, area.height()))
        self.numbers.update()

    def _update_gutter(self, rect, dy):
        if dy:
            self.numbers.scroll(0, dy)
        else:
            self.numbers.update(0, rect.y(), self.numbers.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_gutter()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_refresh"):
            if event.type() == QEvent.FontChange:
                self._layout_gutter()
            elif event.type() == QEvent.PaletteChange:
                self.numbers.update()
                self._refresh.start()

    def _source_changed(self):
        self._index = None
        self._refresh.start()

    def _cursor_changed(self):
        self.numbers.update()
        if not self._refresh.isActive():
            self._highlight()

    def source_text(self):
        # Qt's plain-text export changes NBSP to space, even inside an RPL string.
        # Only document block separators represent the editor's normal newlines.
        return self.document().toRawText().replace("\u2029", "\n")

    def _structure(self):
        if self._index is None:
            self._index = StructureIndex(self.source_text())
        return self._index

    def _highlight(self):
        cursor = self.textCursor()
        group = self._structure().group_at(cursor.position()) if not cursor.hasSelection() else ()
        selections = []
        fmt = QTextCharFormat()
        fmt.setBackground(self.palette().brush(QPalette.Highlight))
        fmt.setForeground(self.palette().brush(QPalette.HighlightedText))
        for token in group:
            selection = QTextEdit.ExtraSelection()
            cursor.setPosition(token.start)
            cursor.setPosition(token.end, QTextCursor.KeepAnchor)
            selection.cursor = QTextCursor(cursor)
            selection.format = fmt
            selections.append(selection)
        self.setExtraSelections(selections)

    def keyPressEvent(self, event):
        if (not self.isReadOnly() and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
            self._new_line()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _opening_indent(self, index, owner):
        block = self.document().findBlock(owner.start)
        leading = re.match(r"[ \t]*", block.text()).group()
        preceding = index.within(block.position(), owner.start)
        depth = sum(1 for m in preceding if m.name in _OPEN or m.name == "CASE")
        depth -= sum(1 for m in preceding if m.name in _CLOSE)
        if preceding and preceding[0].name in _MIDDLE:
            depth += 1
        return leading + INDENT * max(0, depth)

    def _next_indent(self, index, block, prefix, position):
        start = block.position()
        leading = re.match(r"[ \t]*", prefix).group()
        indentation = leading
        markers = [m for m in index.within(start, position) if m.end <= position]
        depth = 0
        if markers and markers[0].start == start + len(leading):
            first = markers[0]
            owner = index.owners.get(first.start)
            if owner:
                indentation = self._opening_indent(index, owner)
                if indentation != leading:
                    before = QTextCursor(block)
                    before.setPosition(start + len(leading), QTextCursor.KeepAnchor)
                    before.insertText(indentation)
                if first.name in _MIDDLE:
                    depth = 1
                markers = markers[1:]
        for marker in markers:
            if marker.name in _OPEN or marker.name == "CASE":
                depth += 1
            elif marker.name in _CLOSE:
                depth -= 1
        for _ in range(-depth):
            indentation = indentation[:-1] if indentation.endswith("\t") else indentation[:-len(INDENT)]
        return indentation + INDENT * max(0, depth)

    def _new_line(self):
        cursor = self.textCursor()
        cursor.beginEditBlock()
        if cursor.hasSelection():
            cursor.removeSelectedText()
            self._index = None
        block = cursor.block()
        position = cursor.position()
        left = QTextCursor(cursor)
        left.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        prefix = left.selectedText()
        index = self._structure()
        if index.in_literal(position):
            cursor.insertText("\n")
        else:
            right = QTextCursor(cursor)
            right.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            space = re.match(r"[ \t]*", right.selectedText()).group()
            right_start = position + len(space)
            group = index.group_at(right_start)
            closer = next((m for m in group if m.start == right_start and m.name in _CLOSE), None)
            # Capture the original location before re-indenting a branch on this line.
            closer_indent = self._opening_indent(index, group[0]) if closer else None
            indentation = self._next_indent(index, block, prefix, position)
            if closer:
                cursor.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, len(space))
                if prefix.strip():
                    cursor.insertText("\n" + indentation)
                    inside = cursor.position()
                    cursor.insertText("\n" + closer_indent)
                    cursor.setPosition(inside)
                else:
                    cursor.insertText("\n" + closer_indent)
            else:
                cursor.insertText("\n" + indentation)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
