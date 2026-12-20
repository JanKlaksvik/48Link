#!/usr/bin/env python3
"""Build the allowlisted Saturnus GX engine on Ubuntu amd64 without network access."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

sys.dont_write_bytecode = True
from registry_data import REGISTRY, prefix, read_index

HERE = Path(__file__).resolve().parent
SCRATCH = Path("/tmp/48link-saturnus-gx-build-v1")
RELEASE_SHA256 = "db0285ecef357ab1101746cef7f2b6fea3a6a1c22ae24aed4dd20a1e51058e6e"


def checksums(file):
    rows = (line.split(maxsplit=1) for line in file.read_text().splitlines())
    return {name.strip(): digest for digest, name in rows}


def verify(file, expected):
    if sha256(file.read_bytes()).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {file.name}")


def build(kit, output, private_registry):
    # A fixed cwd and fixed rustc flag spelling keep the crate identifiers
    # stable across invocations. Refuse an existing path, including a symlink.
    SCRATCH.mkdir(mode=0o700)
    try:
        source = SCRATCH / "source"
        for name, digest in checksums(HERE.parent / "saturnus-gx.sha256").items():
            file = HERE.parent / "saturnus-gx" / name
            verify(file, digest)
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        toolchain = SCRATCH / "sysroot"
        lock = tomllib.loads((source / "Cargo.lock").read_text())
        for name, digest in checksums(HERE / "TOOLCHAIN.sha256").items():
            archive = kit / "packages" / name
            verify(archive, digest)
            subprocess.run(["dpkg-deb", "-x", archive, toolchain], check=True)

        # Only the public crates.io index and locked, verified crate archives
        # are used. No caller Cargo configuration, credentials or binaries.
        registry = kit / "cargo" / "registry"
        cargo = SCRATCH / "cargo"
        index = cargo / "registry" / "index" / REGISTRY
        index.mkdir(parents=True)
        (index / "config.json").write_text('{"dl":"https://static.crates.io/crates"}\n')
        # Reconstruct the pinned Cargo 1.93 sparse cache from selected public
        # version/dependency/feature facts. It contains no account cache.
        if private_registry:
            records = json.loads((private_registry / "registry-index.json").read_text())
        else:
            records = read_index(lock, registry / "index" / REGISTRY)
        for name, versions in records.items():
            entry = index / ".cache" / prefix(name) / name
            entry.parent.mkdir(parents=True, exist_ok=True)
            data = bytearray(b"\x03\x02\0\0\0etag: local-locked\0")
            for record in versions:
                data.extend(record["vers"].encode() + b"\0")
                data.extend(json.dumps(record, separators=(",",":")).encode() + b"\0")
            entry.write_bytes(data)
        cache = cargo / "registry" / "cache" / REGISTRY
        cache.mkdir(parents=True)
        for package in lock["package"]:
            if "checksum" not in package:
                continue
            name = f'{package["name"]}-{package["version"]}.crate'
            archive = (private_registry / "crates" / name if private_registry
                       else registry / "cache" / REGISTRY / name)
            if archive.is_file():
                verify(archive, package["checksum"])
                shutil.copyfile(archive, cache / name)

        env = {
            "PATH": f"{toolchain}/usr/bin:/usr/bin:/bin",
            "LD_LIBRARY_PATH": str(toolchain / "usr/lib/x86_64-linux-gnu"),
            "CARGO_HOME": str(cargo),
            "CARGO_TARGET_DIR": str(SCRATCH / "target"),
            "HOME": str(SCRATCH / "empty-home"),
            "RUSTFLAGS": f"--remap-path-prefix={SCRATCH}=/build/saturnus-gx",
            "SOURCE_DATE_EPOCH": "0", "LC_ALL": "C", "TZ": "UTC", "CARGO_TERM_COLOR":"never",
        }
        (SCRATCH / "empty-home").mkdir()
        binary = SCRATCH / "target" / "release" / "saturnus"
        base = ["--offline", "--locked", "--release", "-p", "saturnus", "--bin", "saturnus"]
        with (output / "build.log").open("xb") as log:
            subprocess.run(["cargo", "rustc", *base, "--", "-C", "link-arg=-Wl,-Map,engine.map"],
                           check=True, env=env, cwd=source, stdout=log, stderr=subprocess.STDOUT)
            subprocess.run(["cargo", "test", *base], check=True, env=env, cwd=source,
                           stdout=log, stderr=subprocess.STDOUT)
        verify(binary, RELEASE_SHA256)
        shutil.copy2(binary, output / "saturnus")
        shutil.copyfile(source / "engine.map", output / "engine.map")
        print(sha256(binary.read_bytes()).hexdigest(), binary.stat().st_size)
    finally:
        shutil.rmtree(SCRATCH)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kit", type=Path, help="directory with packages/ and cargo/registry/")
    parser.add_argument("--registry", type=Path, help="private output of prepare_registry.py")
    parser.add_argument("output", type=Path, help="new directory for ELF, linker map and log")
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    build(args.kit.resolve(), args.output.resolve(), args.registry.resolve() if args.registry else None)
