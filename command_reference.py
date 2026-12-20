# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Offline HP 48G/GX reference. Reference lookup never evaluates calculator code."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from rpl_charset import decode_spelling, encode_spelling

DATA = Path(__file__).with_name("reference")
CATEGORIES = ("Arithmetic", "Mathematics", "Trigonometry", "Stack manipulation",
              "Programming", "Conditional structures", "Loops", "Flags", "Variables",
              "Directories", "Lists", "Arrays and matrices", "Strings", "Statistics",
              "Units", "Input/output", "Graphics", "System commands")


@dataclass(frozen=True)
class Signature:
    inputs: tuple
    outputs: tuple
    note: str


@dataclass(frozen=True)
class Example:
    source: str
    note: str
    tested: bool


@dataclass(frozen=True)
class Command:
    name: str
    full_name: str
    category: str
    description: str
    signatures: tuple
    examples: tuple
    related: tuple
    source: str
    spellings: tuple

    @property
    def source_url(self):
        chapter, printed = re.search(r"\b([13])[-–](\d+)", self.source).groups()
        page = {"1": 24, "3": 164}[chapter] + int(printed)
        return f"https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page={page}"

    @property
    def compatibility(self):
        return "HP 48G / 48GX"

    @property
    def firmware_tested(self):
        return any(example.tested for example in self.examples)


@lru_cache(maxsize=1)
def entries():
    evidence = json.loads((DATA / "firmware.json").read_text(encoding="utf-8"))
    tested = set()
    if (evidence["model"], evidence["revision"], evidence["result"]) == ("HP48GX", "R", "passed"):
        tested = {(row["command"], row["source_sha256"]) for row in evidence["examples"]}
    result = []
    for filename in ("operations.json", "programming.json"):
        for record in json.loads((DATA / filename).read_text(encoding="utf-8")):
            name = record["name"]
            forms = [name, encode_spelling(name), encode_spelling(name, numeric=True)]
            if name in ("«", "»"):
                forms.append("<<" if name == "«" else ">>")
            signatures = tuple(Signature(tuple(sig["inputs"]), tuple(sig["outputs"]), sig.get("note", ""))
                               for sig in record["signatures"])
            examples = []
            for item in record["examples"]:
                digest = hashlib.sha256(item["source"].encode("utf-8")).hexdigest()
                examples.append(Example(item["source"], item["note"], (name, digest) in tested))
            result.append(Command(name, record["full_name"], record["category"], record["description"],
                                  signatures, tuple(examples), tuple(record["related"]), record["source"],
                                  tuple(dict.fromkeys(forms))))
    return tuple(sorted(result, key=lambda command: command.name))


@lru_cache(maxsize=1)
def _by_name():
    return {entry.name: entry for entry in entries()}


def lookup(token, mode=3):
    if mode == 3 and token in ("<<", ">>"):
        token = "«" if token == "<<" else "»"
    return _by_name().get(decode_spelling(token, mode))


def search(query="", category=""):
    folded = query.strip().casefold()
    words = folded.split()
    exact = lookup(query.strip())
    ranked = []
    for entry in entries():
        if category and entry.category != category:
            continue
        forms = tuple(form.casefold() for form in entry.spellings)
        haystack = " ".join((*forms, entry.full_name, entry.category, entry.description)).casefold()
        if entry is exact or folded in forms:
            rank = 0
        elif not all(word in haystack for word in words):
            continue
        else:
            rank = 1 if any(form.startswith(folded) for form in forms) else 2
        ranked.append((rank, entry.name, entry))
    return tuple(entry for _, _, entry in sorted(ranked))


def completions(prefix, mode=3):
    if not prefix:
        return ()
    return tuple(sorted({form for entry in entries() for form in entry.spellings
                         if form.startswith(prefix) and (mode == 3 or form.isascii())
                         and lookup(form, mode) is entry}))
