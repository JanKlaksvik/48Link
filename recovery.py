# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Profile-scoped evidence for interrupted firmware runs. Inspection is read-only."""
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
from tempfile import NamedTemporaryFile

from core import LIMIT, Issue
from i18n import translate
from transport import EmulatorKermit


_NAME = re.compile(r"LR[A-X]{6}")
_TOKEN = re.compile(r"[0-9A-F]{20}")
# Only simple global identifiers can appear in a firmware PATH guard.
_PATH = re.compile(r"\{\s*HOME(?:\s+[A-Za-z][A-Za-z0-9_]{0,30})*\s*\}")
_ROLES = ("program", "driver", "receipt")


def _profile_id(profile):
    info = profile.stat()
    return [str(profile.resolve()), info.st_dev, info.st_ino]


def _sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _folder(profile, create=False):
    folder = profile / ".48link-run-recovery"
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
        _sync_directory(profile)
    if folder.is_symlink() or (folder.exists() and (
            not folder.is_dir() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077)):
        raise Issue(translate("Recovery", "The local run journal is not a private profile directory."))
    return folder


def _identity(entry):
    return [entry.name, entry.kind, entry.size, entry.checksum]


class RunJournal:
    """Record intent before sending, then record each acknowledged directory identity."""
    def __init__(self, profile, directory, names, source, driver, source_kind):
        self.profile = profile
        self.file = _folder(profile, create=True) / (secrets.token_hex(10).upper() + ".json")
        self.data = {"version": 1, "profile": _profile_id(profile), "directory": directory, "objects": {}}
        for role, data, kind in (("program", source, source_kind), ("driver", driver, "Program"),
                                 ("receipt", None, "String")):
            self.data["objects"][role] = {"name": getattr(names, role), "kind": kind, "identity": None, "digest": None,
                                          "source": None if data is None else data.decode("ascii")}
        self._save(first=True)

    def _save(self, first=False):
        with NamedTemporaryFile(dir=self.file.parent, prefix=".writing-", delete=False) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(json.dumps(self.data, ensure_ascii=True).encode("ascii"))
                tmp.flush()
                os.fsync(tmp.fileno())
                if first:
                    os.link(path, self.file)
                else:
                    os.replace(path, self.file)
                _sync_directory(self.file.parent)
            finally:
                path.unlink(missing_ok=True)

    def acknowledge(self, role, entry, readback):
        row = self.data["objects"][role]
        row["identity"] = _identity(entry)
        row["digest"] = sha256(readback).hexdigest()
        if role == "receipt":
            row["source"] = readback.decode("ascii")
        self._save()

    def close_completed(self):
        self.file.unlink(missing_ok=True)


@dataclass(frozen=True)
class RecoveryItem:
    name: str
    directory: str
    role: str
    status: str
    cleanable: bool = False
    profile: str = ""
    token: str = ""
    digest: str = ""
    kind: str = ""


def _records(profile):
    folder = _folder(profile)
    for file in sorted(folder.glob("*.json")):
        if not _TOKEN.fullmatch(file.stem):
            continue
        with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                    or info.st_size > LIMIT * 4):
                raise Issue(translate("Recovery", "A local run journal cannot be safely read."))
            raw = stream.read(LIMIT * 4 + 1)
        try:
            if len(raw) > LIMIT * 4:
                raise ValueError
            record = json.loads(raw)
            rows = record["objects"]
            owner = record["profile"]
            if (record["version"] != 1 or not isinstance(record["directory"], str)
                    or not isinstance(owner, list) or len(owner) != 3 or set(rows) != set(_ROLES)):
                raise ValueError
            for row in rows.values():
                source, identity, digest = row["source"], row["identity"], row["digest"]
                if not _NAME.fullmatch(row["name"]) or row["kind"] not in {"Program", "String"}:
                    raise ValueError
                if source is not None and (not isinstance(source, str) or not source.isascii() or len(source) > LIMIT):
                    raise ValueError
                if identity is not None and (not isinstance(identity, list) or len(identity) != 4):
                    raise ValueError
                if digest is not None and not re.fullmatch(r"[a-f0-9]{64}", digest):
                    raise ValueError
            if len({row["name"] for row in rows.values()}) != 3:
                raise ValueError
        except (ValueError, TypeError, AttributeError, KeyError, UnicodeError, RecursionError) as exc:
            raise Issue(translate("Recovery", "A local run journal has an unsupported format.")) from exc
        if owner == _profile_id(profile):
            yield file.stem, record


def _scan(link, selection=None):
    if not isinstance(link, EmulatorKermit):
        raise Issue(translate("Recovery", "Run recovery requires the emulator's private Kermit connection."))
    directory = link.listing()
    if directory.unknown or not _PATH.fullmatch(directory.path):
        raise Issue(translate("Recovery", "Cannot verify the current GX directory for cleanup."))
    profile = link.emulator_profile
    expected = {}
    for token, record in _records(profile):
        if record["directory"] == directory.path:
            for role, row in record["objects"].items():
                expected.setdefault(row["name"], []).append((token, role, row))
    for entry in directory.items:
        if not _NAME.fullmatch(entry.name) or (selection and selection.name != entry.name):
            continue
        matches = expected.get(entry.name, [])
        item = RecoveryItem(entry.name, directory.path, "", translate("Recovery", "No unique run journal"),
                            profile=str(profile))
        if len(matches) != 1:
            yield item, None
            continue
        token, role, row = matches[0]
        item = replace(item, token=token, role=role, kind=row["kind"], status=translate("Recovery", "Changed or unconfirmed"))
        if ((selection and selection.token != token) or _identity(entry) != row["identity"]
                or row["source"] is None or not row.get("digest") or entry.kind != row["kind"] or
                sum(x.name.casefold() == entry.name.casefold() for x in directory.items) != 1):
            yield item, None
            continue
        original = row["source"].encode("ascii")
        current = link.get(entry.name)
        if sha256(current).hexdigest() == row["digest"]:
            item = replace(item, status=translate("Recovery", "Matched recorded object"), cleanable=True,
                           digest=sha256(current).hexdigest())
        yield item, original


def inspect_run_objects(link):
    return tuple(item for item, _ in _scan(link))


def approved_reference(link, selection):
    """Return trusted journal bytes only after re-checking the exact approved read-back."""
    for item, original in _scan(link, selection):
        if (item.cleanable and item.name == selection.name and item.directory == selection.directory
                and item.profile == selection.profile and item.token == selection.token
                and item.role == selection.role and item.digest == selection.digest):
            return original, item.kind
    raise Issue(translate("Recovery", "The approved object changed, disappeared, or belongs to another profile."))


def cleanup_command(item, original):
    """Only validated identifiers enter command text. The reference object lives in a local list."""
    if not _NAME.fullmatch(item.name) or not _PATH.fullmatch(item.directory):
        raise Issue(translate("Recovery", "Cannot safely express this GX directory or object name."))
    directory = "{ " + " ".join(item.directory[1:-1].split()) + " }"
    return (f'IF PATH {directory} SAME THEN IF VARS \'{item.name}\' POS THEN '
            f'IF \'{item.name}\' RCL 1 \\->LIST {original} SAME THEN \'{item.name}\' PURGE '
            'ELSE "Object changed" DOERR END ELSE "Object missing" DOERR END '
            'ELSE "Directory changed" DOERR END')


def retire_absent_run(profile, selection, listing):
    """After confirmed cleanup, release its old local record if all three names are gone."""
    if listing.unknown or listing.path != selection.directory:
        return
    names = {entry.name.casefold() for entry in listing.items}
    for token, record in _records(profile):
        if token == selection.token and record["directory"] == selection.directory:
            if all(row["name"].casefold() not in names for row in record["objects"].values()):
                (_folder(profile) / (token + ".json")).unlink(missing_ok=True)
            return
