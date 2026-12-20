# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Read a complete GXLink 1 backup before offering any calculator writes."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from core import LIMIT, Issue, backup_destination, check_name, classify, new_name, profile_backup_label
from i18n import translate
from transport import DIRECTORY_HEADER, UploadInterrupted

# The preview owns the exact bytes it verified. Bound both the archive on disk
# and its expanded contents before retaining those bytes for user confirmation.
MAX_TOTAL = 16 * 1024 * 1024
MAX_OBJECTS = 4096
MAX_MANIFEST = 1024 * 1024
MAX_ARCHIVE = MAX_TOTAL + MAX_MANIFEST + 2 * 1024 * 1024


@dataclass(frozen=True)
class ArchivedObject:
    name: str
    kind: str
    data: bytes
    sha256: str


@dataclass(frozen=True)
class Archive:
    target: str
    profile_id: str
    path: str
    time: str
    objects: tuple[ArchivedObject, ...]


@dataclass(frozen=True)
class RestorePreview:
    destination: str
    blocked: dict[str, str]


class RestoreInterrupted(Issue):
    """An attempted write needs read-only inspection before any further action."""

    def __init__(self, message, obj, verified, pending):
        super().__init__(message)
        self.name = obj.name
        self.data = obj.data
        self.verified = tuple(verified)
        self.pending = tuple(pending)


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(translate("BackupRestore", "Repeated JSON field in the backup manifest."))
        result[key] = value
    return result


def _text(value):
    return isinstance(value, str) and bool(value) and value.isprintable()


def _archive_target(manifest):
    if type(manifest.get("demo")) is not bool:
        raise Issue(translate("BackupRestore", "The backup does not identify a valid target."))
    emulator_fields = {"target", "engine", "profile", "profile_id"}
    if not emulator_fields.intersection(manifest):
        return ("demo" if manifest["demo"] else "physical"), ""
    profile, identifier = manifest.get("profile"), manifest.get("profile_id")
    if (manifest["demo"] or manifest.get("target") != "emulator" or manifest.get("engine") != "Saturnus"
            or not _text(profile) or not _text(identifier)):
        raise Issue(translate("BackupRestore", "The emulator backup has incomplete or conflicting target information."))
    label = profile_backup_label(profile)
    if not re.fullmatch(re.escape(label) + r"-[a-f0-9]{16}", identifier):
        raise Issue(translate("BackupRestore", "The emulator profile identifier is invalid."))
    return "emulator", identifier


def _read_member(z, member):
    # Bound the decompressor's output too, even if a ZIP understates its size.
    with z.open(member) as stream:
        data = stream.read(member.file_size + 1)
    if len(data) != member.file_size:
        raise Issue(translate("BackupRestore", "A ZIP member has an inconsistent length."))
    return data


def _contents(z):
    entries = z.infolist()
    if not 2 <= len(entries) <= MAX_OBJECTS + 1:
        raise Issue(translate("BackupRestore", "Unsupported number of files in the backup ZIP."))
    members = {entry.filename: entry for entry in entries}
    if len(members) != len(entries) or "manifest.json" not in members:
        raise Issue(translate("BackupRestore", "The ZIP must contain one manifest and one file per object."))
    for member in entries:
        if (member.orig_filename != member.filename or member.flag_bits & 1
                or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or member.is_dir() or member.external_attr & 0x10 or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)):
            raise Issue(translate("BackupRestore", "The backup contains an unsupported ZIP member."))
    if members["manifest.json"].file_size > MAX_MANIFEST:
        raise Issue(translate("BackupRestore", "The backup manifest is too large."))
    manifest = json.loads(_read_member(z, members["manifest.json"]).decode("utf-8"), object_pairs_hook=_unique_keys)
    if (not isinstance(manifest, dict) or manifest.get("format") != "GXLink 1"
            or manifest.get("scope") != "Current HP directory objects only"
            or not isinstance(manifest.get("path"), str) or not _text(manifest["path"].replace("\t", " "))
            or not _text(manifest.get("time"))):
        raise Issue(translate("BackupRestore", "Invalid or unsupported calculator backup manifest."))
    datetime.fromisoformat(manifest["time"])
    target, profile_id = _archive_target(manifest)
    rows = manifest.get("objects")
    if not isinstance(rows, list) or len(rows) != len(entries) - 1:
        raise Issue(translate("BackupRestore", "The ZIP contents do not match the manifest object list."))

    seen = set()
    objects = []
    total = 0
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get("name")):
            raise Issue(translate("BackupRestore", "The backup contains an invalid object entry."))
        name = check_name(row["name"])
        if name.casefold() in seen:
            raise Issue(translate("BackupRestore", "The backup contains duplicate calculator object names."))
        seen.add(name.casefold())
        filename = row.get("file")
        paths = ("objects/" + name + ".hp", "objects/" + name + ".rpl")
        if filename not in paths or filename not in members:
            raise Issue(translate("BackupRestore", "Invalid or missing archive file for {name}.").format(name=name))
        member = members[filename]
        size = row.get("bytes")
        if type(size) is not int or not 0 < size <= LIMIT or size != member.file_size:
            raise Issue(translate("BackupRestore", "The stored byte count is invalid for {name}.").format(name=name))
        total += size
        if total > MAX_TOTAL:
            raise Issue(translate("BackupRestore", "The expanded backup exceeds 16 MiB."))
        digest = row.get("sha256")
        if (not _text(row.get("type")) or not isinstance(row.get("hp_checksum"), str)
                or not re.fullmatch(r"(?:[0-9]+[.,]?)?", row["hp_checksum"]) or not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest)):
            raise Issue(translate("BackupRestore", "The object metadata is invalid for {name}.").format(name=name))
        data = _read_member(z, member)  # Also checks the member CRC and local filename.
        if hashlib.sha256(data).hexdigest() != digest.lower():
            raise Issue(translate("BackupRestore", "Backup integrity check failed for {name}.").format(name=name))
        mode = classify(data)
        if (filename.endswith(".hp") != (mode == "BIN")) or (target != "demo" and mode != "BIN"):
            raise Issue(translate("BackupRestore", "Invalid transfer format for {name}.").format(name=name))
        objects.append(ArchivedObject(name, row["type"], data, digest.lower()))
    return Archive(target, profile_id, manifest["path"], manifest["time"], tuple(objects))


def read_backup(path):
    """Validate every ZIP member and manifest record, without extracting files."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ARCHIVE:
                raise Issue(translate("BackupRestore", "Select a regular backup ZIP of at most 19 MiB."))
            with ZipFile(stream) as z:
                return _contents(z)
    except (OSError, BadZipFile, EOFError, ValueError, RuntimeError, OverflowError, zlib.error) as exc:
        raise Issue(translate("BackupRestore", "Cannot verify the backup ZIP: {error}").format(error=exc)) from exc


def preview_restore(archive, link):
    profile = getattr(link, "emulator_profile", None)
    target = "emulator" if profile is not None else ("demo" if link.demo else "physical")
    if target != archive.target:
        raise Issue(translate("BackupRestore", "The backup belongs to a different calculator target."))
    if target == "emulator" and backup_destination(link, Path(".")).name != archive.profile_id:
        raise Issue(translate("BackupRestore", "Select the emulator profile recorded in this backup."))
    listing = link.listing()
    if listing.unknown or not DIRECTORY_HEADER.fullmatch(listing.path):
        raise Issue(translate("BackupRestore", "Restore requires a complete listing with a confirmed destination directory."))
    blocked = {}
    for entry in archive.objects:
        try:
            new_name(listing, entry.name)
        except Issue as exc:
            blocked[entry.name] = str(exc)
    return RestorePreview(listing.path, blocked)


def restore_selected(archive, link, destination, names, progress=lambda note: None, cancelled=lambda: False):
    """Call after approval of the preview. Stop on the first ambiguous outcome."""
    from integrity import send_object

    names = tuple(names)
    objects = {obj.name: obj for obj in archive.objects}
    if not names or len(set(names)) != len(names) or any(name not in objects for name in names):
        raise Issue(translate("BackupRestore", "Select one or more distinct objects from the verified backup."))
    plan = preview_restore(archive, link)
    if plan.destination != destination:
        raise Issue(translate("BackupRestore", "The destination directory changed after the preview."))
    for name in names:
        if name in plan.blocked:
            raise Issue(translate("BackupRestore", "Restore stopped before sending {name}: {reason}")
                        .format(name=name, reason=plan.blocked[name]))
    verified = []
    for index, name in enumerate(names):
        result = None
        try:
            if cancelled():
                raise Issue(translate("BackupRestore", "Restore canceled before sending this object."))
            progress(translate("BackupRestore", "Restoring and verifying {name} ({index} of {total})…")
                     .format(name=name, index=index + 1, total=len(names)))
            result = send_object(link, name, objects[name].data, destination, verify=True)
            if result.state != "verified":
                raise Issue(result.message)
            verified.append(name)
        except (Issue, OSError) as exc:
            none = translate("BackupRestore", "None")
            pending = names[index + 1:]
            message = translate("BackupRestore", "Restore stopped at {name}: {reason}\nVerified: {verified}\n"
                                "Not attempted after this object: {pending}. Inspect the directory before retrying.").format(
                                    name=name, reason=exc, verified=", ".join(verified) or none,
                                    pending=", ".join(pending) or none)
            if isinstance(exc, UploadInterrupted) or result is not None:
                raise RestoreInterrupted(message, objects[name], verified, pending) from exc
            raise Issue(message) from exc
    return tuple(verified)
