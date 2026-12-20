#!/usr/bin/env python3
"""Prepare a private amd64 Cargo kit without placing third-party archives in the project."""
import argparse
import csv
from hashlib import sha256
import json
import sys
from pathlib import Path
import tomllib
from urllib.request import urlopen

sys.dont_write_bytecode = True
from registry_data import REGISTRY, read_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--from-kit", type=Path, help="copy from a private Cargo cache in KIT/cargo")
    mode.add_argument("--fetch", action="store_true", help="explicitly fetch the pinned official registry inputs")
    parser.add_argument("output", type=Path, help="new private directory to create")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    lock = tomllib.loads((here.parent / "saturnus-gx" / "Cargo.lock").read_text())
    registry = args.from_kit / "cargo" / "registry" if args.from_kit else None
    facts = read_index(lock, registry / "index" / REGISTRY if registry else None)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    (args.output / "registry-index.json").write_text(json.dumps(facts, sort_keys=True))
    cache = args.output / "crates"
    cache.mkdir()
    with (here / "CRATE-SOURCES.tsv").open(newline="", encoding="utf-8") as file:
        for record in csv.DictReader(file, delimiter="\t"):
            name = record["file"]
            if registry is not None:
                contents = (registry / "cache" / REGISTRY / name).read_bytes()
            else:
                with urlopen(record["url"], timeout=45) as response:
                    contents = response.read()
            if sha256(contents).hexdigest() != record["sha256"]:
                raise ValueError(f"Archive checksum mismatch for {name}")
            (cache / name).write_bytes(contents)


if __name__ == "__main__":
    main()
