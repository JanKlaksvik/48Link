# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Incremental, display-only highlighting of HP48GX User RPL and T(3) source."""
from bisect import bisect_left
import re

from PyQt5.QtGui import QColor, QFont, QPalette, QSyntaxHighlighter, QTextCharFormat, QTextFormat

from rpl_commands import NATIVE_CATEGORIES, escape_character


CATEGORY_PROPERTY = QTextFormat.UserProperty + 1
ESCAPE_PROPERTY = QTextFormat.UserProperty + 2

# QTextLayout creates a separate shaping run for each style change. A heavily
# packed, single-line source file can otherwise stall every edit in Qt 5.
_DENSE_BLOCK_LENGTH = 16 * 1024
_DENSE_FORMAT_LIMIT = 1024

# Block state encodes everything that can change the lexing of the next line.
_STRING, _QUOTED, _QUOTED_STRING = 1, 2, 3
_LITERAL = 3
_LOCALS, _COUNTER = 4, 8
_DECLARATION = _LOCALS | _COUNTER
_COMMA = 16
_MODE_SHIFT = 5
_DEFAULT = 3 << _MODE_SHIFT  # Headerless editor drafts transfer as T(3)F(.).
_HEADER_MODE = re.compile(r"T\(([0-3])\)")
_ATOM = re.compile(r"""[^\s@"'«»{}\[\]()]+""")
_SPACE = re.compile(r"\s+")
_STRING_SPECIAL = re.compile('\"')
_QUOTE_SPECIAL = re.compile("""['"@]""")
_COMMENT_END = re.compile("[@\n]")
_ASTRAL = re.compile(r"[\U00010000-\U0010ffff]")
_LOCAL_NAME = re.compile(r"""[^\d\s\x00-\x1f#\[\]"'{}()«»:;_.,@+*/^=<>≤≥≠√∂∫!\-][^\s\x00-\x1f#\[\]"'{}()«»:;_.,@+*/^=<>≤≥≠√∂∫!\-]{0,126}""")
# Common name tags are delimited objects. Leave numeric port designators and
# other ambiguous colon expressions to the firmware.
_NAME_TAG = re.compile(r":[A-Za-z][A-Za-z0-9]*:")
_END_ATOM = r"""(?=$|[\s"'@«»{}\[\]()])"""
_BASED_CANDIDATE = re.compile(r"#[ \t]*[0-9A-Za-z]+" + _END_ATOM)
_INTEGER = re.compile(r"\#[ \t]*(?:[01]+b|[0-7]+o|[0-9]+d|[A-F0-9]+h?)" + _END_ATOM)


def _real(mark):
    return rf"[+-]?(?:[0-9]+(?:{mark}[0-9]*)?|{mark}[0-9]+)(?:E[+-]?[0-9]+)?"


_REALS = tuple(re.compile(_real(mark)) for mark in (r"\.", ","))
_COMPLEX = tuple(re.compile(r"\([ \t]*" + real.pattern + r"[ \t]*" + separator + r"[ \t]*" +
                            real.pattern + r"[ \t]*\)") for real, separator in zip(_REALS, (",", ";")))


def _decode(text, mode):
    """Project transfer spellings onto calculator characters, retaining source offsets."""
    slash = text.find("\\") if mode >= 2 else -1
    parts, ends, escapes = [], [0], []
    start = 0
    while slash >= 0:
        translated = None
        for width in (4, 3, 2):
            spelling = text[slash:slash + width]
            if len(spelling) == width:
                translated = escape_character(spelling, mode)
                if translated is not None:
                    break
        if translated is None:
            slash = text.find("\\", slash + 1)
            continue
        parts.extend((text[start:slash], translated))
        ends.extend(range(start + 1, slash + 1))
        logical = len(ends) - 1
        # A rare HP glyph needs two Unicode code points (x with a combining bar).
        ends.extend([slash] * (len(translated) - 1))
        start = slash + width
        ends.append(start)
        escapes.append((logical, slash, start))
        slash = text.find("\\", start)
    if not escapes:
        return text, None, ()
    parts.append(text[start:])
    ends.extend(range(start + 1, len(text) + 1))
    return "".join(parts), ends, escapes


def _comment_end(text, start):
    end = _COMMENT_END.search(text, start + 1)
    if end is None:
        return len(text)
    return end.end() if end.group() == "@" else end.start()


def _literal_end(text, start, quoted):
    special = _QUOTE_SPECIAL if quoted else _STRING_SPECIAL
    return special.search(text, start)


def _scan(text, state, source, offsets, include_names=False):
    spans = []
    pos = 0
    comma = bool(state & _COMMA)
    literal = state & _LITERAL
    declaration = state & _DECLARATION
    while pos < len(text):
        start = pos
        char = text[pos]
        if literal or char in "\"'":
            if not literal:
                literal = _QUOTED if char == "'" else _STRING
                declaration = 0
                pos += 1
            quoted = literal == _QUOTED
            end = _literal_end(text, pos, quoted)
            pos = end.end() if end else len(text)
            if quoted and end and end.group() != "'":
                if start < end.start():
                    spans.append((start, end.start(), "quoted"))
                if end.group() == "@":
                    pos = _comment_end(text, end.start())
                    spans.append((end.start(), pos, "comment"))
                else:
                    # An algebraic object can contain a string.
                    literal = _QUOTED_STRING
                    spans.append((end.start(), pos, "string"))
                continue
            spans.append((start, pos, "quoted" if quoted else "string"))
            if end:
                literal = _QUOTED if literal == _QUOTED_STRING else 0
            continue
        if char == "@":
            pos = _comment_end(text, pos)
            spans.append((start, pos, "comment"))
            continue
        if char.isspace():
            pos = _SPACE.match(text, pos).end()
            continue
        if char == ":":
            tag = _NAME_TAG.match(text, pos)
            if tag:
                pos = tag.end()
                declaration = 0
                spans.append((start, pos, "tag"))
                continue
        numeric = _INTEGER.match(text, pos) if char == "#" else None
        if char == "#" and numeric is None:
            candidate = _BASED_CANDIDATE.match(text, pos)
            if candidate:
                # A mistyped base/suffix still belongs to the # object.
                pos = candidate.end()
                declaration = 0
                continue
        if char == "(":
            numeric = _COMPLEX[comma].match(text, pos)
        if numeric:
            pos = numeric.end()
            declaration = 0
            spans.append((start, pos, "number"))
            continue

        word = _ATOM.match(text, pos)
        pos = word.end() if word else pos + 1
        token = text[start:pos]
        if char in "+-0123456789.,":
            number = _REALS[comma].match(token)
            # GX reads 1E2X as 100 then X, and 1e2 as 1 then the name e2.
            # Only split before a complete identifier; leave units and other
            # compound spellings outside this lexical subset alone.
            if number and (number.end() == len(token) or _LOCAL_NAME.fullmatch(token, number.end())):
                pos = start + number.end()
                spans.append((start, pos, "number"))
                declaration = 0
                continue
        category = NATIVE_CATEGORIES.get(token)
        if token in ("<<", ">>"):
            # Only literal standalone editor aliases get converted by draft_bytes.
            # Two escaped less-than characters still denote two GX characters.
            left, right = (offsets[start], offsets[pos]) if offsets is not None else (start, pos)
            if (state >> _MODE_SHIFT == 3 and source[left:right] == token
                    and (left == 0 or source[left - 1].isspace())
                    and (right == len(source) or source[right].isspace())):
                category = "program"
        if category == "local":
            declaration = _LOCALS
        elif token == "FOR":
            declaration = _COUNTER
        elif declaration and category is None and _LOCAL_NAME.fullmatch(token):
            category = "local"
            if declaration == _COUNTER:
                declaration = 0
        else:
            declaration = 0
        if category or (include_names and word):
            spans.append((start, pos, category or "identifier"))
    return spans, (state & ~(_LITERAL | _DECLARATION)) | literal | declaration


def lex_block(text, previous, first, include_names=False):
    """Scan once using the same lexical rules for assistance and highlighting."""
    state = _DEFAULT if previous < 0 else previous
    if first and text.startswith("%%HP:"):
        match = _HEADER_MODE.search(text)
        state = (int(match[1]) if match else 0) << _MODE_SHIFT
        if "F(,)" in text:
            state |= _COMMA
        return [(0, len(text), "header")], state, None, ()
    projected, offsets, escapes = _decode(text, state >> _MODE_SHIFT)
    spans, state = _scan(projected, state, text, offsets, include_names)
    return spans, state, offsets, escapes


# Colors are foregrounds on the editor's light and dark Base backgrounds.
_COLORS = {
    "program":   ("#70408e", "#d9acf4"),
    "control":   ("#773984", "#ebacf2"),
    "loop":      ("#824618", "#ffd09a"),
    "math":      ("#174e9d", "#93c7ff"),
    "stack":     ("#00616d", "#8cdfdf"),
    "flag":      ("#7b4159", "#f7b7cb"),
    "directory": ("#38558a", "#b3c9ff"),
    "io":        ("#884217", "#ffba97"),
    "number":    ("#925017", "#fbc487"),
    "string":    ("#326229", "#b0dc98"),
    "operator":  ("#714388", "#d8b7ef"),
    "object":    ("#4d5e22", "#c5d99f"),
    "tag":       ("#75532d", "#e7c89f"),
    "local":     ("#195e5e", "#83e1c4"),
    "quoted":    ("#785022", "#e7c89f"),
    "comment":   ("#4e626c", "#a9b8c2"),
    "escape":    ("#664b90", "#cdbbf8"),
    "header":    ("#526174", "#b8c3d6"),
}


class RplHighlighter(QSyntaxHighlighter):
    def __init__(self, document, palette, enabled=True):
        super().__init__(document)
        self.enabled = bool(enabled)
        self._dark = None
        self.formats = {}
        self._escaped = {}
        self.set_palette(palette)

    def set_palette(self, palette):
        dark = palette.color(QPalette.Base).lightness() < 128
        if self._dark == dark:
            return
        self._dark = dark
        for category, colors in _COLORS.items():
            fmt = QTextCharFormat()
            fmt.setProperty(CATEGORY_PROPERTY, category)
            fmt.setForeground(QColor(colors[dark]))
            if category in {"program", "control", "loop"}:
                fmt.setFontWeight(QFont.Bold)
            if category == "comment":
                fmt.setFontItalic(True)
            self.formats[category] = fmt
            marked = QTextCharFormat(fmt)
            marked.setProperty(ESCAPE_PROPERTY, True)
            marked.setUnderlineStyle(QTextCharFormat.DotLine)
            self._escaped[category] = marked
        if self.enabled and not self.document().isEmpty():
            self.rehighlight()

    def set_enabled(self, enabled):
        if self.enabled != bool(enabled):
            self.enabled = bool(enabled)
            self.rehighlight()

    def highlightBlock(self, text):
        if not self.enabled:
            self.setCurrentBlockState(-1)
            return
        previous = self.previousBlockState()
        spans, state, offsets, escapes = lex_block(text, previous, self.currentBlock().blockNumber() == 0)
        self.setCurrentBlockState(state)
        astral = [m.start() for m in _ASTRAL.finditer(text)]

        def apply(start, end, fmt):
            if astral:
                start += bisect_left(astral, start)
                end += bisect_left(astral, end)
            self.setFormat(start, end - start, fmt)

        # Leave the remainder in the normal text color once a very long line
        # exhausts its format budget. Scanning above covered the entire block,
        # so even a quote/declaration at its end propagates to the next line.
        dense = len(text) > _DENSE_BLOCK_LENGTH
        cutoff = len(text)
        if dense and len(spans) > _DENSE_FORMAT_LIMIT:
            logical_cutoff = spans[_DENSE_FORMAT_LIMIT][0]
            cutoff = offsets[logical_cutoff] if offsets is not None else logical_cutoff
            spans = spans[:_DENSE_FORMAT_LIMIT]
        if dense and len(escapes) > _DENSE_FORMAT_LIMIT:
            cutoff = min(cutoff, escapes[_DENSE_FORMAT_LIMIT][1])
        for start, end, category in spans:
            if offsets is not None:
                start, end = offsets[start], offsets[end]
            if start >= cutoff:
                break
            apply(start, min(end, cutoff), self.formats[category])
        owner = 0
        for index, start, end in escapes:
            if start >= cutoff:
                break
            while owner < len(spans) and spans[owner][1] <= index:
                owner += 1
            category = spans[owner][2] if owner < len(spans) and spans[owner][0] <= index else "escape"
            if category != "comment":
                apply(start, end, self._escaped[category])
