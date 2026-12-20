"""Look for identified upstream assets and private absolute paths in a candidate ELF."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import zlib

from verify_embedded import COMMIT, LEDGER, PRIVATE_ELF_SHA256


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    git = ["git", "-C", str(args.upstream)]
    tag = subprocess.check_output(git + ["rev-parse", "v0.12.1^{commit}"], text=True).strip()
    image = args.candidate.read_bytes()
    old = args.original.read_bytes()
    if tag != COMMIT or sha256(old).hexdigest() != PRIVATE_ELF_SHA256:
        raise SystemExit("Unexpected tag or original executable")
    with LEDGER.open(encoding="utf-8", newline="") as stream:
        known = list(csv.DictReader(stream, delimiter="\t"))
    if len(known) != 31 or len({row["tagged_source"] for row in known}) != 31:
        raise SystemExit("Unexpected ledger coverage")
    paths = subprocess.check_output(git + ["ls-tree", "-r", "--name-only", COMMIT], text=True).splitlines()
    goldens = [p for p in paths if "/tests/golden/" in p and p.endswith(".txt")]
    objects = [p for p in paths if p.startswith("crates/satx-core/fixtures/") and p.endswith(".hp")]
    if len(goldens) != 52 or len(objects) != 30:
        raise SystemExit("Unexpected fixture coverage")
    matches = []
    for row in known:
        start = int(row["private_elf_offset"])
        stored = old[start:start + int(row["stored_bytes"])]
        raw = zlib.decompress(stored, -15) if row["storage"] == "raw-DEFLATE" else stored
        tagged = subprocess.check_output(git + ["show", COMMIT + ":" + row["tagged_source"]])
        if (row["stored_sha256"] != sha256(stored).hexdigest()
                or row["source_sha256"] != sha256(raw).hexdigest() or raw != tagged):
            raise SystemExit("Ledger mismatch: " + row["tagged_source"])
        if stored in image or raw in image:
            matches.append(row["tagged_source"])
    for fixture in goldens + objects:
        if subprocess.check_output(git + ["show", COMMIT + ":" + fixture]) in image:
            matches.append(fixture)
    for name in ("/home/", "/tmp/48link-", str(Path.home()) + "/"):
        if name.encode() in image:
            matches.append("absolute account/build path")
    symbols = subprocess.check_output(["readelf", "--dyn-syms", "--wide", str(args.candidate)], text=True)
    imports = set()
    for line in symbols.splitlines():
        columns = line.split()
        if len(columns) >= 8 and columns[6] == "UND":
            imports.add(columns[7].split("@")[0])
    listeners = sorted(imports & {"bind", "listen", "connect", "accept", "accept4"})
    result = dict(sha256=sha256(image).hexdigest(), bytes=len(image), source_containers=len(known),
                  text_goldens=len(goldens), binary_object_fixtures=len(objects), matches=matches,
                  dynamic_listener_or_connect_symbols=listeners)
    print(json.dumps(result, indent=2))
    if matches or listeners:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
