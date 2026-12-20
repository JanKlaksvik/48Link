# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""48Link • HP 48 objects, storage and a volatile calculator for offline tests."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile

from i18n import translate
from rpl_charset import ENCODINGS
from link48_version import VERSION

LIMIT = 256 * 1024
HEADER = "%%HP: T(3)A(D)F(.);"
SAFE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,30}")
BINARY = re.compile(rb"HPHP48-[A-Za-z0-9]")
EXTENSIONS = {".hp", ".hp48", ".48", ".bin", ".lib", ".obj", ".rpl", ".asc", ".txt", ".prg"}
EXAMPLES = {
    "DOBBEL": r"\<< 2 * \>>",
    "MIDDEL": r"\<< + 2 / \>>",
    "PYTAG": r"\<< SQ SWAP SQ + \v/ \>>",
}

# These values are stored in existing backup manifests. Translate their labels at display time.
CURRENT_DIRECTORY = "Aktiv mappe"
DEMO_BINARY_TYPE = "Binærobjekt"


def display_path(path):
    if path == CURRENT_DIRECTORY:
        return translate("Storage", "Current directory")
    return path


def display_kind(kind):
    """Return the label for a demo object type."""
    if kind == DEMO_BINARY_TYPE:
        return translate("Storage", "Binary object")
    if kind == "Program":
        return translate("Storage", "Program")
    return kind


class Issue(Exception):
    """User-readable, non-fatal error."""


def rpl(body):
    return (HEADER + "\n" + body + "\n").encode("ascii")


HP_EDITOR_GLYPHS = str.maketrans({glyph: ENCODINGS[glyph] for glyph in "«»→√≤≥≠πΣΠ"})


def editor_ascii(text, *, preserve_spacing=False):
    """Encode supported editor glyphs with the calculator's T(3) transfer codes."""
    text = text.translate(HP_EDITOR_GLYPHS).replace("\r\n", "\n").replace("\r", "\n")
    if not preserve_spacing:
        text = text.rstrip(" \t\n")
    if not text.endswith("\n"):
        text += "\n"
    return text.encode("ascii")


def check_name(name):
    if not SAFE.fullmatch(name):
        raise Issue(translate("Storage", "Use 1–31 characters. Start with an ASCII letter (A–Z or a–z), "
                              "then use ASCII letters, digits, or underscores."))
    return name


def classify(data):
    if len(data) > LIMIT:
        raise Issue(translate("Storage", "The file exceeds the 256 KiB size limit."))
    if BINARY.match(data) and len(data) >= 11:
        return "BIN"
    if data.startswith(b"%%HP:") and len(data.splitlines()) >= 2:
        if not data.isascii() or b"\x00" in data:
            raise Issue(translate("Storage", "User RPL source must be ASCII. "
                                  "Use HP escape sequences for special characters."))
        if b";" in data.splitlines()[0] and b"\n" in data and data.split(b"\n", 1)[1].strip():
            return "ASC"
    if data.startswith(b"PK\x03\x04"):
        raise Issue(translate("Storage", "Extract the ZIP archive and select the HP 48 file "
                              "from the extracted directory."))
    if data.startswith(b"HPHP49"):
        raise Issue(translate("Storage", "This is an HP 49/50 object. Select the HP 48 version."))
    raise Issue(translate("Storage", "Unrecognized format. Select an HPHP48 binary object "
                          "or an ASCII file with a %%HP: header."))


def read_small(file):
    if file.is_symlink() or not stat.S_ISREG(file.stat().st_mode):
        raise Issue(translate("Storage", "Select a regular file. Symbolic links and devices are unsupported."))
    with file.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise Issue(translate("Storage", "The file exceeds the 256 KiB size limit."))
    return data


def create_only(path, data):
    """Publish complete bytes atomically and never replace an existing path."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".48link-") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        os.link(f.name, path)
    return path


def save_fresh(folder, name, suffix, data):
    check_name(name)
    for i in range(10000):
        dest = folder / (name + (f"_{i}" if i else "") + suffix)
        try:
            return create_only(dest, data)
        except FileExistsError:
            continue
    raise Issue(translate("Storage", "Choose a different destination directory."))


def init_folder(folder):
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / ".48link-samples-v1"
    if not marker.exists():
        for name, body in EXAMPLES.items():
            try:
                create_only(folder / (name + ".rpl"), rpl(body))
            except FileExistsError:
                pass
        try:
            create_only(marker, b"1\n")
        except FileExistsError:
            pass


@dataclass(frozen=True)
class Entry:
    name: str
    size: float
    kind: str
    checksum: str = ""


@dataclass(frozen=True)
class Listing:
    items: tuple[Entry, ...]
    path: str = CURRENT_DIRECTORY
    unknown: tuple[str, ...] = ()


def new_name(listing, name):
    check_name(name)
    if name.upper() in {"HOME", "IOPAR", "PRTPAR", "PPAR", "CST", "STARTUP", "ALRMDAT", "VPAR", "EQ"}:
        raise Issue(translate("Storage", "This name is reserved by the calculator. Choose a different name."))
    if listing.unknown:
        raise Issue(translate("Storage", "Sending is disabled because some directory entries could not be read. "
                              "See Details."))
    if any(item.name.casefold() == name.casefold() for item in listing.items):
        raise Issue(translate("Storage", "An object named {name} already exists. Choose a different name. "
                              "The existing object was not overwritten.").format(name=name))
    return name


class Demo:
    """Simulated objects are held in RAM, never read from any serial port."""
    demo = True

    @property
    def title(self):
        return translate("Storage", "Demo calculator")

    def __init__(self):
        self.data = {
            "KVADRAT": rpl(r"\<< SQ \>>"),
            "REKT": rpl(r"\<< * \>>"),
            "PLUSSTO": rpl(r"\<< 2 + \>>"),
        }

    def listing(self):
        items = tuple(Entry(n, len(b), "Program" if classify(b) == "ASC" else DEMO_BINARY_TYPE)
                      for n, b in self.data.items())
        return Listing(items, "{ HOME DEMO }")

    def get(self, name):
        if check_name(name) not in self.data:
            raise Issue(translate("Storage", "The object is no longer available. Refresh the directory listing."))
        return self.data[name]

    def send(self, name, data):
        new_name(self.listing(), name)
        classify(data)
        self.data[name] = bytes(data)

    def disconnect(self):
        pass


def profile_backup_label(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:48] or "profile"


def backup_destination(link, directory):
    profile = getattr(link, "emulator_profile", None)
    if profile is None:
        return directory
    # Same-named profiles under different directories must have distinct archives.
    name = profile_backup_label(profile.name)
    identifier = hashlib.sha256(os.fsencode(profile)).hexdigest()[:16]
    return directory / "emulator-backups" / f"{name}-{identifier}"


def backup(link, directory, progress=lambda note: None, cancelled=lambda: False):
    """Back up ordinary variables from one listing. Publish only after all reads succeed."""
    snapshot = link.listing()
    if snapshot.unknown or any(not SAFE.fullmatch(i.name) for i in snapshot.items):
        raise Issue(translate("Storage", "The directory contains unreadable or unsupported names. "
                              "Receive individual objects."))
    if not snapshot.items:
        raise Issue(translate("Storage", "There are no objects to back up."))
    if len({o.name.casefold() for o in snapshot.items}) != len(snapshot.items):
        raise Issue(translate("Storage", "Some object names differ only in letter case. "
                              "Receive those objects individually."))
    timestamp = datetime.now().astimezone()
    info = {"format": "GXLink 1", "time": timestamp.isoformat(), "demo": link.demo,
            "scope": "Current HP directory objects only", "path": snapshot.path, "objects": []}
    prefix = "DEMO_" if link.demo else "GX_"
    profile = getattr(link, "emulator_profile", None)
    if profile is not None:
        directory = backup_destination(link, directory)
        for folder in (directory.parent, directory):
            if folder.is_symlink():
                raise Issue(translate("Storage", "Choose a location without symbolic links for emulator backups."))
            folder.mkdir(mode=0o700, exist_ok=True)
        info.update(target="emulator", engine="Saturnus", profile=profile.name, profile_id=directory.name)
        prefix = "EMU_"
    with tempfile.TemporaryDirectory(dir=directory, prefix=".48link-") as work:
        temp = Path(work) / "snapshot.zip"
        with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED) as z:
            for k, entry in enumerate(snapshot.items, 1):
                if cancelled():
                    raise Issue(translate("Storage", "Backup canceled."))
                progress(translate("Storage", "Receiving {name} ({current} of {total})").format(
                    name=entry.name, current=k, total=len(snapshot.items)))
                data = link.get(entry.name)
                mode = classify(data)
                if not link.demo and mode != "BIN":
                    raise Issue(translate("Storage", "Set FMT to BIN on the calculator before making a backup. "
                                          "No backup was saved."))
                filename = entry.name + (".hp" if mode == "BIN" else ".rpl")
                z.writestr("objects/" + filename, data)
                info["objects"].append({"name": entry.name, "file": "objects/" + filename,
                                        "type": entry.kind, "bytes": len(data),
                                        "hp_checksum": entry.checksum,
                                        "sha256": hashlib.sha256(data).hexdigest()})
            z.writestr("manifest.json", json.dumps(info, indent=2))
        if cancelled() or link.listing() != snapshot:
            raise Issue(translate("Storage", "The backup was canceled or the directory changed. "
                                  "No new backup was saved."))
        from restoration import read_backup
        read_backup(temp)
        if cancelled():
            raise Issue(translate("Storage", "Backup canceled."))
        key = prefix + timestamp.strftime("%Y%m%d_%H%M%S")
        for i in range(1000):
            dest = directory / (key + (f"_{i}" if i else "") + ".zip")
            try:
                os.link(temp, dest)
                return dest
            except FileExistsError:
                continue
        raise Issue(translate("Storage", "No unused filename is available for the backup."))
