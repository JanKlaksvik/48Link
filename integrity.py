# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Read-only evidence for a transfer. A missing acknowledgment never triggers a resend."""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import re

from core import Issue, Listing, check_name, classify, new_name
from i18n import translate
from transport import DIRECTORY_HEADER, Kermit, UploadInterrupted


@dataclass(frozen=True)
class Verification:
    state: str
    detail: str
    asc_program_to_bin: bool = field(default=False, kw_only=True)

    @property
    def message(self):
        labels = {
            "completed": translate("Integrity", "Transfer completed"),
            "verified": translate("Integrity", "Transfer verified"),
            "failed": translate("Integrity", "Verification failed"),
            "unavailable": translate("Integrity", "Verification unavailable"),
        }
        return f"{labels[self.state]}. {self.detail}"


@dataclass(frozen=True)
class TransferResult(Verification):
    listing: Listing | None


_HEADER = re.compile(rb"%%HP:[ \t]*T\(3\)A\(([DRG])\)F\(([.,])\);[ \t]*")
_TOKEN = re.compile(rb"""[ \t\r\n]+|@[^@\r\n]*@?|"[^"]*"|'[^'"]*'|[^ \t\r\n@"']+""")
_REAL = re.compile(rb"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:E[+-]?[0-9]+)?")
_OPEN = {rb"\<<", rb"\171"}
_CLOSE = {rb"\>>", rb"\187"}
_WORD = re.compile(rb"[A-Za-z][A-Za-z_0-9]*")
_LITERAL_TOKENS = {
    b"+", b"-", b"*", b"/", b"^", b"<", b">", b"=", b"{", b"}", b"[", b"]",
    rb"\<=", rb"\>=", rb"\=/", rb"\pi", rb"\->NUM",
}
_HP_SYMBOLS = {
    rb"\131": rb"\v/", rb"\v/": rb"\v/",
    rb"\141": rb"\->", rb"\->": rb"\->",
    rb"\141LIST": rb"\->LIST", rb"\->LIST": rb"\->LIST",
}


class UnsupportedProgram(ValueError):
    pass


def _program_tokens(data):
    """Compare T(3) transfer source, never execute it or fold HP identifiers.

    Keep quoted text literal. Unsupported ambiguous constructs need a BIN read.
    The 48GX may drop comments, wrap lines, or append a decimal point to 2.
    """
    header, _, body = data.partition(b"\n")
    settings = _HEADER.fullmatch(header.rstrip(b"\r"))
    if not settings or re.search(rb"[^\x20-\x7e\t\r\n]", body):
        raise UnsupportedProgram
    depth = offset = 0
    tokens = []
    for match in _TOKEN.finditer(body):
        if match.start() != offset:
            raise UnsupportedProgram
        offset = match.end()
        word = match.group()
        if not word.isspace() and match.start() and not body[match.start()-1:match.start()].isspace():
            raise UnsupportedProgram
        if word.isspace() or word.startswith(b"@"):
            continue
        if word in _OPEN:
            if not depth and tokens:
                raise UnsupportedProgram
            depth += 1
            word = rb"\<<"
        elif not depth:
            raise UnsupportedProgram
        elif word in _CLOSE:
            depth -= 1
            word = rb"\>>"
        elif word.startswith(b'"'):
            # A backslash before a quote or an encoded ASCII control/quote can
            # change where a literal ends. Do not guess its transfer semantics.
            if word.endswith(b'\\"') or re.search(rb"\\(?:0[0-9]{2}|1[01][0-9]|12[0-7])", word):
                raise UnsupportedProgram
        elif word.startswith(b"'"):
            if not re.fullmatch(rb"'[A-Za-z][A-Za-z_0-9]*'", word):
                raise UnsupportedProgram
        else:
            # Only standalone delimiters and simple lexical tokens are normalized.
            number = word.replace(b",", b".") if settings[2] == b"," and b"." not in word else word
            if settings[2] == b"," and b"." in word:
                number = b""
            if _REAL.fullmatch(number):
                if len(number) > 64:
                    raise UnsupportedProgram
                try:
                    word = Decimal(number.decode("ascii"))
                except InvalidOperation as error:
                    raise UnsupportedProgram from error
            elif word in _HP_SYMBOLS:
                word = _HP_SYMBOLS[word]
            elif not (_WORD.fullmatch(word) or word in _LITERAL_TOKENS):
                raise UnsupportedProgram
        tokens.append(word)
    if not tokens or depth or offset != len(body) or tokens[-1] != rb"\>>":
        raise UnsupportedProgram
    return settings.groups(), tokens


def _is_user_rpl_program(data):
    try:
        _program_tokens(data)
    except UnsupportedProgram:
        return False
    return True


def compare_payload(expected, received):
    try:
        mode = classify(expected)
    except Issue as error:
        return Verification("unavailable", str(error))
    try:
        received_mode = classify(received)
    except Issue as error:
        if mode != "BIN":
            return Verification("unavailable", str(error))
        received_mode = "damaged"
    if received_mode in {"BIN", "ASC"} and received_mode != mode:
        return Verification("unavailable", translate(
            "Integrity", "Read-back used a different transfer format. Check the calculator FMT setting."),
            asc_program_to_bin=mode == "ASC" and received_mode == "BIN" and _is_user_rpl_program(expected))
    if mode == "BIN":
        source_hash, actual_hash = sha256(expected).hexdigest(), sha256(received).hexdigest()
        equal_bytes = expected == received
        if len(expected) == len(received) and source_hash == actual_hash and equal_bytes:
            return Verification("verified", translate(
                "Integrity", "{size} bytes match byte-for-byte. SHA-256 {digest}.").format(
                    size=len(expected), digest=source_hash))
        return Verification("failed", translate(
            "Integrity", "Expected {size} bytes, SHA-256 {digest}. Read back {actual} bytes, SHA-256 {other}.").format(
                size=len(expected), digest=source_hash, actual=len(received), other=actual_hash))
    try:
        settings, tokens = _program_tokens(expected)
        observed_settings, observed_tokens = _program_tokens(received)
    except UnsupportedProgram:
        return Verification("unavailable", translate(
            "Integrity", "The source uses an unsupported HP ASCII format or program construct."))
    if settings != observed_settings:
        return Verification("unavailable", translate("Integrity", "HP ASCII angle or decimal settings differ."))
    if tokens != observed_tokens:
        return Verification("failed", translate("Integrity", "The User RPL token sequences differ."))
    return Verification("verified", translate("Integrity", "The User RPL program tokens match."))


def _directory(client, expected_path):
    if not DIRECTORY_HEADER.fullmatch(expected_path):
        raise Issue(translate("Integrity", "The calculator did not identify the current directory."))
    listing = client.listing()
    if listing.unknown or listing.path != expected_path:
        raise Issue(translate("Integrity", "The calculator directory changed or contains unreadable rows."))
    return listing


def _entry(listing, name):
    matches = [item for item in listing.items if item.name.casefold() == name.casefold()]
    if len(matches) > 1:
        raise Issue(translate("Integrity", "The calculator returned ambiguous object names."))
    if matches and matches[0].name == name:
        return matches[0]
    return None


def _inspect(client, name, expected, path, readback):
    listing = None
    try:
        listing = _directory(client, path)
        entry = _entry(listing, name)
        if entry is None:
            return TransferResult("failed", translate(
                "Integrity", "{name} was not found under its exact name in {path}.").format(name=name, path=path), listing)
        if not readback:
            return TransferResult("completed", translate(
                "Integrity", "{name} appears in {path}. Read-back was not requested.").format(name=name, path=path), listing)
        received = client.readback(name) if isinstance(client, Kermit) else client.get(name)
        listing = _directory(client, path)
        if _entry(listing, name) != entry:
            return TransferResult("unavailable", translate(
                "Integrity", "The object changed during read-back."), listing)
        if classify(expected) == "ASC" and entry.kind.casefold() != "program":
            if not _is_user_rpl_program(expected):
                return TransferResult("unavailable", translate(
                    "Integrity", "Token verification is available for User RPL programs only."), listing)
            return TransferResult("failed", translate(
                "Integrity", "Expected a User RPL program. The calculator reported {kind}.").format(kind=entry.kind), listing)
        result = compare_payload(expected, received)
        return TransferResult(result.state, result.detail, listing, asc_program_to_bin=result.asc_program_to_bin)
    except (Issue, OSError) as error:
        return TransferResult("unavailable", str(error), None)


def inspect_upload(client, name, data, expected_path):
    """Inspect a previously attempted upload on the caller's matched target; never write."""
    check_name(name)
    classify(data)
    return _inspect(client, name, data, expected_path, True)


def send_object(client, name, data, expected_path, verify=False, progress=lambda text: None):
    """Check the destination immediately before sending and distinguish ambiguous delivery."""
    classify(data)
    new_name(_directory(client, expected_path), name)
    if isinstance(client, Kermit):
        client.send(name, data, expected_path=expected_path)
    else:
        try:
            client.send(name, data)
        except (Issue, OSError) as error:
            raise UploadInterrupted(translate(
                "Integrity", "Upload outcome unknown for {name}. Inspect the destination before retrying.\n{reason}"
            ).format(name=name, reason=error)) from error
    progress(translate("Integrity", "Transfer completed. Checking the destination."))
    return _inspect(client, name, data, expected_path, verify)
