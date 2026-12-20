# Building the private-control GX engine

48Link uses the six source crates in the sibling `saturnus-gx/` directory. The private command channel uses an inherited unnamed Unix stream socket. The emulated serial interface uses standard I/O connected to 48Link's private pseudo-terminal. The only firmware accepted is a separately selected revision R image. Building needs no firmware.

## Reproduce the local amd64 build

The reference host uses Ubuntu 26.04 amd64, Python 3.14.4, dpkg-deb, GCC 15.2.0-16ubuntu1 and GNU ld 2.46. Rust and Cargo are the seven pinned Ubuntu packages in `TOOLCHAIN.sha256`. The pinned Rust version is 1.93.1. Use the same host linker, startup object inputs and build tools to reproduce the exact bytes. See the [toolchain and linked runtime record](../../compliance/48l-021b/GX-TOOLCHAIN-INPUTS.json).

From the project directory, set `KIT` to the private build kit containing the pinned Ubuntu files in `packages/`. The existing development kit also has the Cargo archives under `cargo/registry/cache/index.crates.io-1949cf8c6b5b557f/`. The builder can read those private inputs directly. Alternatively prepare a dedicated input directory from the official registry using the explicit fetch command below. It contains third-party source archives and selected registry records and stays in the user's build area. The release recipe distributes only the source coordinates and verified digests. The 35 registry inputs actually compiled for Linux amd64 are enumerated in [CRATE-SOURCES.tsv](CRATE-SOURCES.tsv).

```sh
KIT="$HOME/48Link/engine-dev/saturnus-0.12.1-private/build-kit"
python3 engine/saturnus-gx-build/build.py "$KIT" ./gx-engine-build
sha256sum ./gx-engine-build/saturnus
```

For a fresh build machine, first provision the seven exact Ubuntu archives in `$KIT/packages/` through Ubuntu's signed package indexes. Check every SHA-256 in `TOOLCHAIN.sha256`. Then run the explicit registry preparation and offline build. To exercise registry preparation entirely offline using the development kit, replace `--fetch` with `--from-kit "$KIT"`.

```sh
python3 engine/saturnus-gx-build/prepare_registry.py --fetch ./private-gx-registry
python3 engine/saturnus-gx-build/build.py --registry ./private-gx-registry "$KIT" ./gx-engine-build
```

Preparation uses 56 package versions recorded in Cargo.lock to reconstruct the necessary dependency and feature records. The helper validates package name, version and checksum. Only the 35 Linux build crate archives are obtained and each digest is checked. Other targets need only dependency metadata for this build. The separate compilation step runs Cargo with `--offline --locked` and performs no downloads or system installation. [Cargo registry index format](https://doc.rust-lang.org/cargo/reference/registry-index.html)

The output directory must be new. A successful build writes `saturnus`, `engine.map` and `build.log`. The linker map identifies linked objects. Linker-generated temporary object names may vary between maps. Two private control tests run before the ELF is accepted. The expected executable is **3,016,024 bytes**, SHA-256 `db0285ecef357ab1101746cef7f2b6fea3a6a1c22ae24aed4dd20a1e51058e6e`. Hitting the expected digest is required before the builder copies the ELF to the requested output. Development target directories, test executables and maps belong outside the Snap payload.

The build creates a new owner-only work directory at `/tmp/48link-saturnus-gx-build-v1` and cleans it up on exit. A pre-existing path makes the build stop. This prevents collisions and keeps Rust's build flags and working paths stable. The compiler remaps the scratch root to `/build/saturnus-gx`. Source files, Cargo packages and compiler binaries are read from paths beneath that root. The host user's Cargo profile, home path, registry credentials and vendor cache paths do not enter the build.

## Verify derivation

The upstream v0.12.1 commit is `ab218530aaea10bd4b25ecb3ca60e892d0dd9544`. Its complete pristine Git tree remains a private development input. Start with a separate copy at that commit, apply the preserved 48L-011B1 private-control patch and run the transformation on the patched tree. The existing `engine-dev/saturnus-0.12.1-private/engine` is suitable as the previously patched input. [Private-control patch and replay validation](../../compliance/48l-021b/PATCH-LICENSE.md)

```sh
python3 engine/saturnus-gx-build/derive.py ./patched-saturnus ./gx-source-replay
(cd ./gx-source-replay && sha256sum -c ../engine/saturnus-gx.sha256)
```

Both checks read the 118-file allowlist. `DERIVATION.tsv` records tagged input digest, private-patched input digest, reduced-source digest and whether the file changed during reduction. The engine includes 44 files verbatim from the patched inputs and 74 transformed files, including the minimized Cargo workspace and lock. The corresponding source includes the reduced files themselves, all six upstream component notices, the upstream AI notice and the private changes' notice. Derivation does not reproduce omitted assets in deletion patches. [Project changes notice](../../notices/saturnus/48LINK-MODIFICATIONS.md) · [Embedded resource and private-control analysis](../../compliance/48l-021b/REDUCED-ENGINE.md)
