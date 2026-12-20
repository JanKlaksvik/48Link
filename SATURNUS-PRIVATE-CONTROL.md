# 48L-011B1 · Private Saturnus control

48Link 0.2.0-dev · Ubuntu 26.04.1 LTS, Linux x86-64 · 13 December 2026

The local engine supports the native GX display and individual physical key events while C-Kermit uses its own PTY. Both channels address the same running calculator. This engine trial used a command-line client. The subsequent [calculator panel trial](CALCULATOR-PANEL.md) exercised these channels through the 48Link desktop application.

## Source, build and notices

| Artifact | Location or identity |
| --- | --- |
| Development directory | `~/48Link/engine-dev/saturnus-0.12.1-private/` |
| Pristine source | `upstream/` inside that directory, tag `v0.12.1`, commit `ab218530aaea10bd4b25ecb3ca60e892d0dd9544`, tree `688850e89d510caf46fe8654087fdc7db2e7d9f1` |
| Modified source and tested executable | `engine/` and `bin/saturnus` inside that directory |
| Tested local binary SHA-256 | `f440f992370cb419a268ffd069f053fe5847f5ad026b5d926f87841a634294e9` |
| Original binary SHA-256 | `29d932785acfbed7388e8eb979619fe965658a1a0d050e76ccbc831260115ebb` at `~/.local/opt/48link/saturnus/0.12.1/saturnus` |
| Patch SHA-256 | `77ef60415b0dd6ade8c6833699b5200a5904f29dc6961fdea4be52ef940194a6` |
| Tested firmware | User-supplied packed HP48GX revision R, 524,288 bytes, SHA-256 `de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33` |

The upstream checkout passed `git fsck --full`. Its tag resolves to the source commit named in the verified GitHub release attestation. The offline verification used the original release archive, saved attestation and trust roots from 48L-009. This links the checked-out commit to the official release build. The patched executable is a local build. Its CLI continues to report Saturnus 0.12.1. [Pinned source](https://github.com/ractive/saturnus/tree/ab218530aaea10bd4b25ecb3ca60e892d0dd9544) · [Official release](https://github.com/ractive/saturnus/releases/tag/v0.12.1) · [Attestation verification command](SATURNUS-TRIAL.md)

The working checkout retains the upstream MIT license, copyright © 2026 James Bergamin, AI-generated code notice and crate notices. Copies of `LICENSE` and `AI_NOTICE` accompany the executable. `bin/third-party-notices/` records 44 external build and runtime crates and their license texts. The local patch enables features in the existing locked `nix` 0.26.4 dependency and adds the locked transitive dependency `memoffset` 0.7.1. The 48Link source archive contains the patch, verification tools and compact results. Firmware, state files, the build kit and executables stay outside the archive. [Upstream MIT license](https://github.com/ractive/saturnus/blob/v0.12.1/LICENSE) · [AI notice](https://github.com/ractive/saturnus/blob/v0.12.1/AI_NOTICE)

### Rebuild from the preserved source

These commands create a separate build tree. The local Ubuntu build kit includes the eight APT archives verified against their package-index SHA-256 records, the Cargo index and cached crate archives. It does not require a system-wide Rust installation. This host also supplies its C linker and system libraries. The build used Rust/Cargo 1.93.1 and a locked dependency graph. A fresh copy of the pristine tree also built successfully offline from this kit using the saved patch.

```sh
dev="$HOME/48Link/engine-dev/saturnus-0.12.1-private"
work=$(mktemp -d)
(cd "$dev/build-kit/packages" && sha256sum -c PACKAGES.sha256)
mkdir -p "$work/toolchain"
for pkg in "$dev"/build-kit/packages/*.deb; do
    dpkg-deb -x "$pkg" "$work/toolchain" || exit 1
done
cp -a "$dev/build-kit/cargo" "$work/cargo"
cp -a "$dev/upstream" "$work/source"
cd "$work/source"
test "$(git rev-parse HEAD)" = ab218530aaea10bd4b25ecb3ca60e892d0dd9544
git apply --check "$HOME/48Link/tools/saturnus/saturnus-v0.12.1-private-control.patch"
git apply "$HOME/48Link/tools/saturnus/saturnus-v0.12.1-private-control.patch"
export PATH="$work/toolchain/usr/bin:$PATH"
export LD_LIBRARY_PATH="$work/toolchain/usr/lib/x86_64-linux-gnu"
export CARGO_HOME="$work/cargo"
export CARGO_TARGET_DIR="$work/target"
cargo build --release --locked --offline -p saturnus
cargo test --release --locked --offline -p saturnus --bin saturnus control::private
cargo test --release --locked --offline -p saturnus --test private_control --test help --test reference
```

To reproduce the inputs on a different build host, clone the official tag, check its commit above, apply the patch, and use `cargo fetch --locked --target x86_64-unknown-linux-gnu` before building offline. Upstream's stock HTTP test suite opens TCP listeners and was excluded from this verification. Other build locations or toolchains may produce a different executable digest.

## Interface

The patch adds Linux `run --control-fd FD`, an adapter in `crates/saturnus-cli/src/control/private.rs`, CLI validation, a regression test and a README subsection. It reuses the upstream machine thread, display renderer, physical keyboard implementation and shutdown/writeback path. A blocking worker sleeps waiting for a request. It forwards commands to the bounded machine queue. LCD refresh is pull-based.

The launcher creates an unnamed `AF_UNIX/SOCK_STREAM` pair, passes only the child endpoint to Saturnus, and closes its own copy of that endpoint. The engine validates the descriptor, both addresses, stream type and peer UID, then marks the descriptor close-on-exec. Use `--serial stdio` with the PTY master attached to stdin/stdout. Diagnostics go to stderr. Private control rejects TCP serial and HTTP serving options. No token, filesystem socket or port is allocated.

The wire format is one UTF-8 JSON object plus LF in each direction. Requests are at most 1,024 bytes including LF. Use one request and reply at a time. The supported operations are:

| Request | Successful result |
| --- | --- |
| `{"op":"screen"}` | Native screen object. On the GX, `rows` has 64 strings of 131 pixels. The Python client returns these rows. |
| `{"op":"keyDown","key":"enter"}` | Press the physical key using the upstream key name. |
| `{"op":"keyUp","key":"enter"}` | Release the same physical key. |
| `{"op":"status"}` | Upstream status including model, ROM identity, running state, serial mode and `control: "socketpair"`. |
| `{"op":"shutdown"}` | Acknowledges the request. Wait for process exit and check its status and checkpoint. |

Replies use `{"ok":true,"result":...}` or `{"ok":false,"error":"..."}`. Unknown operations and fields are rejected. Truncated or oversized framing closes the session. The host client closes after a timeout or malformed reply to avoid replaying an uncertain keystroke. Control EOF triggers orderly shutdown. Held keys are released before checkpoint serialization. A force-killed process cannot promise a new checkpoint.

Treat possession of a connected descriptor as access to the controller. The live test found one unnamed connected Unix socket in the emulator and a separate PTY. An ordinary same-UID sibling was given the descriptor numbers and inode labels. It inherited neither endpoint and could reopen neither socket via procfs. This check covers unrelated ordinary processes. Root, a debugger with process-inspection privileges, or an owner deliberately passing a descriptor are outside that boundary.

## Real GX verification

The test used a fresh profile and a user-supplied revision R ROM read in place. It drove the real physical keys over the private channel and compared the live stack pixels with expected native LCD frames rendered separately by the original verified CLI. The comparison used rows 15–54 to exclude annunciators, status text and changing soft menus.

| Check | Result |
| --- | --- |
| Live display and keyboard | Boot prompt changed to the stack after key F. Individual down/up events produced 6 from 2 + 4. Left-shift square produced 9 and right-shift root returned 3. |
| ASCII and User RPL | The production Kermit transport sent the 34-byte MIDDEL source. The 37-byte retrieval had equivalent tokens and the same header. With 2 and 4 on the stack, entering MIDDEL with the physical ALPHA keys displayed 3. |
| Kermit and stack continuity | REMOTE DIRECTORY, SEND, GET and FINISH ran on the separate PTY. The same emulator PID retained identical stack pixels before entering SERVER and after FINISH. Eighteen live LCD reads completed during binary GET while keyboard input remained idle. |
| Binary | The 269-byte all-byte GX string returned byte-for-byte equal, SHA-256 `31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`. |
| Persistence and faults | Orderly shutdown wrote a 131,477-byte checkpoint. Restart restored the stack result and the binary object. Control EOF with ALPHA held produced a loadable checkpoint. SIGKILL surfaced as a client error and preserved the prior checkpoint. |
| Automated verification | All 68 48Link tests passed (60 baseline, 8 new host tests). Three new Rust tests and nine listener-free upstream CLI tests passed. Sixteen real subprocess checks covered the inherited descriptor, conflicting options, LCD/status, orderly shutdown and held-key recovery. |

[GX trial results](docs/verification/48l-011b1/live-results.json) · [Descriptor and listener checks](docs/verification/48l-011b1/descriptor-checks.json) · [Trace and LCD comparison](docs/verification/48l-011b1/trace-and-lcd.json). The raw host process trace is retained privately. The distributed JSON records the listener counts and omits host process identifiers.

### Repeat the real-engine checks

The trial creates a fresh directory under an existing `--output-parent`. The optional `--binary` argument selects the all-byte fixture from 48L-010. Without it, the trial obtains a genuine binary object from the emulated GX. The accepted live run recorded zero bind and zero listen calls. The descriptor audit uses `strace` to deny and count attempted `bind` and `listen` syscalls. The live trace records actual calls across the engine and child tools. C-Kermit needs its normal local lock access.

```sh
cd ~/48Link
engine="$PWD/engine-dev/saturnus-0.12.1-private/bin/saturnus"
rom="${GX_ROM:?Set GX_ROM to your authorized revision R image}"
evidence=$(mktemp -d)
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B tools/saturnus/private_engine_checks.py \
    --engine "$engine" --rom "$rom" --evidence-parent "$evidence"
strace -f -qq -e trace=bind,listen -o "$evidence/syscalls.log" \
    /usr/bin/python3 -B tools/saturnus/private_control_trial.py \
    --engine "$engine" --rom "$rom" --output-parent "$evidence"
```

The private mode was validated on Linux x86-64 with GX revision R. The engine trial required separate GUI validation for keyboard interlocks, profile locking, checkpoint handling and Qt responsiveness. The [calculator panel report](CALCULATOR-PANEL.md) records that follow-up. Ubuntu 24.04 requires separate validation.
