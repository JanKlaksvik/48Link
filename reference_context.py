# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Map a Qt cursor to a complete calculator token, including ASCII transfer spellings."""
from dataclasses import dataclass

from rpl_charset import decode_spelling
from rpl_highlighter import _MODE_SHIFT, lex_block


@dataclass(frozen=True)
class Context:
    start: int
    end: int
    spelling: str
    mode: int


def cursor_token(cursor, completion=False):
    block = cursor.block()
    if cursor.selectionStart() < block.position() or cursor.selectionEnd() >= block.position() + block.length():
        return None
    # Disabled highlighting leaves no cached states. Replay only the necessary
    # preceding blocks to recover the translation mode and multiline literals.
    pending = []
    previous = block.previous()
    while previous.isValid() and previous.userState() < 0:
        pending.append(previous)
        previous = previous.previous()
    state = previous.userState() if previous.isValid() else -1
    for prior in reversed(pending):
        _, state, _, _ = lex_block(prior.text(), state, prior.blockNumber() == 0)
    text = block.text()
    spans, state, offsets, _ = lex_block(text, state, block.blockNumber() == 0, include_names=True)
    mode = state >> _MODE_SHIFT
    # Qt cursor positions count UTF-16 code units, even on an astral character.
    positions = [block.position()]
    for ch in text:
        positions.append(positions[-1] + (2 if ord(ch) > 0xffff else 1))
    at = cursor.position()
    fallback = None
    for start, end, category in spans:
        left, right = (offsets[start], offsets[end]) if offsets is not None else (start, end)
        a, b = positions[left], positions[right]
        if a > at:
            break
        token = text[left:right]
        allowed = category not in ("header", "string", "quoted", "tag", "comment", "number")
        if token in ("<<", ">>") and category != "program":
            allowed = False
        if category == "local":
            allowed = decode_spelling(token, mode) == "→"
        context = Context(a, b, token, mode) if allowed else None
        if cursor.hasSelection():
            if (a, b) == (cursor.selectionStart(), cursor.selectionEnd()):
                return context if not completion else None
        elif completion:
            if at == b:
                return context
        elif a <= at < b:
            return context
        elif at == b:
            fallback = context
    return fallback
