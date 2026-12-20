# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""HP 48 character spellings for the ASCII transfer modes."""
# HP bytes 128..159 replace the ISO control-code block with calculator glyphs.
_HIGH_CHARS = (
    "∠", "x̄", "∇", "√", "∫", "Σ", "▶", "π", "∂", "≤", "≥", "≠", "α", "→", "←", "↓",
    "↑", "γ", "δ", "ε", "η", "θ", "λ", "ρ", "σ", "τ", "ω", "Δ", "Π", "Ω", "■", "∞",
)
_HIGH_ESCAPES = (r"\<) \x- \.V \v/ \.S \GS \|> \pi \.d \<= \>= \=/ \Ga \-> \<- \|v "
                 r"\|^ \Gg \Gd \Ge \Gn \Gh \Gl \Gr \Gs \Gt \Gw \GD \PI \GW \[] \oo")
_MNEMONICS = {escape: number for number, escape in enumerate(_HIGH_ESCAPES.split(), 128)}
_MNEMONICS.update({r"\<<": 171, r"\^o": 176, r"\Gm": 181, r"\>>": 187,
                   r"\.x": 215, r"\O/": 216, r"\Gb": 223, r"\:-": 247})


def escape_character(spelling, mode=3):
    """Decode one complete HP transfer sequence; unknown sequences return None."""
    if mode not in (2, 3) or not spelling.startswith("\\"):
        return None
    if spelling == r"\\":
        return "\\"
    code = _MNEMONICS.get(spelling)
    if code is None:
        if len(spelling) != 4 or not spelling[1:].isascii() or not spelling[1:].isdigit():
            return None
        code = int(spelling[1:])
    if code > (159 if mode == 2 else 255):
        return None
    return _HIGH_CHARS[code - 128] if 128 <= code <= 159 else chr(code)


def decode_spelling(text, mode=3):
    """Decode a whole token. Unknown or invalid transfer escapes have no spelling."""
    if "\\" not in text:
        return text
    result = []
    pos = 0
    while pos < len(text):
        if text[pos] != "\\":
            result.append(text[pos])
            pos += 1
            continue
        for width in (4, 3, 2):
            part = text[pos:pos + width]
            char = escape_character(part, mode) if len(part) == width else None
            if char is not None:
                result.append(char)
                pos += width
                break
        else:
            return None
    return "".join(result)


ENCODINGS = {escape_character(escape): escape for escape in _MNEMONICS}


def encode_spelling(text, numeric=False):
    """Encode HP glyphs and preserve existing transfer sequences and ASCII."""
    if text.isascii():
        return text
    for glyph, escape in ENCODINGS.items():
        if glyph in text:
            replacement = f"\\{_MNEMONICS[escape]:03}" if numeric else escape
            text = text.replace(glyph, replacement)
    return text
