# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Prepare a single editor program and literal numeric inputs for an HP 48GX run."""
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

from core import HEADER, LIMIT, Issue, classify, create_only, editor_ascii, new_name, read_small
from i18n import translate


_HEADER = re.compile(r"%%HP:\s*T\(3\)A\([DRG]\)F\([.,]\);")
# Delimiters inside strings, algebraics, comments and escaped backslashes are data.
# HP source comments end at the next @ or newline. Plain << and >> are accepted
# only as standalone tokens. All other tokens retain their spelling and case.
_TOKENS = re.compile(
    r'(?P<space>\s+)|(?P<comment>@[^@\n]*@?)|'
    r'(?P<literal>"(?:[^"\\]|\\.)*(?:"|\Z)|\'[^\']*(?:\'|\Z)|\\\\)|'
    r'(?P<open>\\<<|\\171|(?<!\S)<<(?!\S))|'
    r'(?P<close>\\>>|\\187|(?<!\S)>>(?!\S))|.',
    re.DOTALL,
)
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")


_PLAIN_ANGLE = re.compile(r"(?<!\S)(?:<<|>>)(?!\S)")


def transfer_delimiters(text):
    """Encode standalone editor angle tokens, including in an unfinished draft."""
    if not _PLAIN_ANGLE.search(text):
        return text
    return "".join("\\" + token.group() if token.lastgroup in ("open", "close")
                   and token.group() in ("<<", ">>") else token.group() for token in _TOKENS.finditer(text))


def encode_program(text):
    """Snapshot the editor as T(3) ASCII. The firmware validates User RPL syntax."""
    if len(text) > LIMIT:
        raise Issue(translate("RunSource", "The program exceeds the 256 KiB transfer limit."))
    try:
        encoded = editor_ascii(text).decode("ascii")
    except UnicodeEncodeError as exc:
        raise Issue(translate("RunSource", "Use HP ASCII transfer codes for unsupported characters.")) from exc
    if re.search(r"[^\t\n\x20-\x7e]", encoded):
        raise Issue(translate("RunSource", "The source contains an unexpected control character."))
    header = HEADER
    if encoded.startswith("%%HP:"):
        header, _, encoded = encoded.partition("\n")
        if not _HEADER.fullmatch(header):
            raise Issue(translate("RunSource", "Run requires an HP ASCII T(3) header such as %%HP: T(3)A(D)F(.);"))

    depth = 0
    complete = False
    parts = []
    for match in _TOKENS.finditer(encoded):
        kind, token = match.lastgroup, match.group()
        if kind == "open" and not complete:
            depth += 1
            if token == "<<":
                token = r"\<<"
        elif kind == "close" and depth:
            depth -= 1
            complete = depth == 0
            if token == ">>":
                token = r"\>>"
        elif not depth and kind not in ("space", "comment"):
            raise Issue(translate("RunSource", "Enter exactly one User RPL program enclosed in « and »."))
        parts.append(token)
    if not complete:
        raise Issue(translate("RunSource", "The program is missing a matching « or » delimiter."))
    data = (header + "\n" + "".join(parts)).encode("ascii")
    classify(data)
    return data


def parse_inputs(text):
    """Return ordinary decimal or scientific literals suitable for calculator keys."""
    values = []
    for token in text.split():
        if len(token) > 1024 or not _NUMBER.fullmatch(token):
            raise Issue(translate("RunSource", "Enter decimal numbers separated by whitespace. Use a point for decimals."))
        try:
            value = Decimal(token)
        except InvalidOperation as exc:
            raise Issue(translate("RunSource", "The numeric input exceeds the calculator's range.")) from exc
        if value.is_zero():
            values.append("0")
            continue
        if not -499 <= value.adjusted() <= 499:
            raise Issue(translate("RunSource", "The numeric input exceeds the calculator's range."))
        sign, coefficient, _ = value.as_tuple()
        digits = "".join(str(n) for n in coefficient).rstrip("0")
        if len(digits) > 12:
            raise Issue(translate("RunSource", "The HP 48GX accepts up to 12 significant digits per real number."))
        # Construct the exact coefficient without rounding in the host's Decimal context.
        canonical = Decimal((sign, coefficient[:len(digits)], value.adjusted() - len(digits) + 1))
        if -6 <= value.adjusted() < 12:
            values.append(format(canonical, "f"))
        else:
            values.append(format(canonical, "E").replace("E+", "E"))
    return tuple(values)


@contextmanager
def temporary_program(data):
    """Keep a verified snapshot private for the duration of the transfer."""
    try:
        checked = encode_program(data.decode("ascii"))
    except UnicodeDecodeError as exc:
        raise Issue(translate("RunSource", "The transfer file must contain HP ASCII source.")) from exc
    with TemporaryDirectory(prefix="48link-run-") as directory:
        path = create_only(Path(directory) / "program.rpl", checked)
        if read_small(path) != checked:
            raise Issue(translate("RunSource", "The temporary program failed verification."))
        yield path


def unused_name(listing):
    """Choose a fresh calculator identifier that can be typed with the GX alpha keys."""
    occupied = {item.name.casefold() for item in listing.items}
    for _ in range(32):
        name = "LR" + "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWX") for _ in range(6))
        if name.casefold() not in occupied:
            return new_name(listing, name)
    raise Issue(translate("RunSource", "Could not allocate an unused program name in the calculator directory."))
