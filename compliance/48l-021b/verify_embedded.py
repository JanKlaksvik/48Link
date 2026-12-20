"""Verify the identified reference resources in the unchanged private Saturnus executable."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import subprocess
import zlib

COMMIT = "ab218530aaea10bd4b25ecb3ca60e892d0dd9544"
PRIVATE_ELF_SHA256 = "f440f992370cb419a268ffd069f053fe5847f5ad026b5d926f87841a634294e9"
LEDGER = Path(__file__).with_name("EMBEDDED-DATA.tsv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="Local Git checkout containing the original tag")
    parser.add_argument("engine", type=Path, help="Private v0.12.1 executable to inspect without running")
    args = parser.parse_args()
    tag = subprocess.check_output(["git", "-C", str(args.upstream), "rev-parse", "v0.12.1^{commit}"],
                                  text=True).strip()
    image = args.engine.read_bytes()
    if tag != COMMIT or sha256(image).hexdigest() != PRIVATE_ELF_SHA256:
        raise SystemExit("Engine or tag differs from the assessed identities")
    with LEDGER.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if len(rows) != 31 or len({row["tagged_source"] for row in rows}) != 31:
        raise SystemExit("Unexpected resource inventory")
    for row in rows:
        file = row["tagged_source"]
        start, length = int(row["private_elf_offset"]), int(row["stored_bytes"])
        stored = image[start:start + length]
        if row["storage"] == "raw-DEFLATE":
            content = zlib.decompress(stored, -15)
        elif row["storage"] == "verbatim":
            content = stored
        else:
            raise SystemExit(f"Unknown storage type for {file}")
        source = subprocess.check_output(["git", "-C", str(args.upstream), "show", f"{COMMIT}:{file}"])
        if (len(stored) != length or sha256(stored).hexdigest() != row["stored_sha256"]
                or len(content) != int(row["source_bytes"])
                or sha256(content).hexdigest() != row["source_sha256"] or content != source):
            raise SystemExit(f"Resource mismatch: {file}")
    print(f"{len(rows)} embedded resources match complete tagged Git blobs.")


if __name__ == "__main__":
    main()
