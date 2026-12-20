"""Look for qualifying exact substrings of an operator-supplied GX R ROM.

No firmware bytes are printed or written. Distinguish shared constants from
firmware content if matches are reported. This complements source review.
"""
import argparse
import hashlib
from pathlib import Path

ROM_SHA = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33"
WINDOW = 32
STRIDE = 16


def firmware_windows(packed):
    swapped = bytes(((value & 15) << 4) + (value >> 4) for value in packed)
    for name, data in [("packed", packed), ("packed-swapped", swapped)]:
        yield name, data
        nibbles = bytearray(len(data) * 2)
        nibbles[::2] = bytes(value & 15 for value in data)
        nibbles[1::2] = bytes(value >> 4 for value in data)
        yield name + "-nibbles", bytes(nibbles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("engine", type=Path)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    packed = args.rom.read_bytes()
    if hashlib.sha256(packed).hexdigest() != ROM_SHA:
        parser.error("this audit expects the packed HP48GX revision R ROM")
    windows = {}
    for kind, data in firmware_windows(packed):
        for offset in range(0, len(data) - WINDOW + 1, STRIDE):
            seq = data[offset:offset + WINDOW]
            if len(set(seq)) >= 8:
                windows.setdefault(seq, (kind, offset))
    sources = sorted(path for path in args.source.rglob("*") if path.is_file())
    artifacts = [(args.engine, "engine")] + [
        (path, path.relative_to(args.source).as_posix()) for path in sources
    ]
    total = sum(path.stat().st_size for path in sources)
    print(f"reference_sha256={ROM_SHA} unique_windows={len(windows)}")
    digest = hashlib.sha256(args.engine.read_bytes()).hexdigest()
    print(f"engine_sha256={digest} source_files={len(sources)} source_bytes={total}")
    matches = 0
    for path, label in artifacts:
        data = path.read_bytes()
        for index in range(len(data) - WINDOW + 1):
            match = windows.get(data[index:index + WINDOW])
            if match:
                matches += 1
                kind, offset = match
                print(f"{label} offset={index} reference={kind} reference_offset={offset}")
    print(f"matches={matches}")
    return int(bool(matches))


if __name__ == "__main__":
    raise SystemExit(main())
