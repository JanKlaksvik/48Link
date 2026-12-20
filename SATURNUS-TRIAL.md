# 48L-009 · Standalone HP 48GX trial

48Link 0.2.0-dev · Ubuntu 26.04 LTS · Linux x86-64 · 13 December 2026

## Local installation

| Item | Location |
| --- | --- |
| Saturnus CLI | `~/.local/opt/48link/saturnus/0.12.1/saturnus` |
| Upstream README, LICENSE, AI_NOTICE and checksum manifest | Alongside the executable |
| Optional location for a user-supplied ROM | `~/.local/share/48link/emulators/saturnus/roms/` |
| Disposable profile for this trial | A fresh directory under the trial profiles directory |
| ROM used for validation | A user-supplied revision R image, read in place |
| Validation evidence | A private session subdirectory inside the disposable profile |

The official release is `ractive/saturnus` v0.12.1, published on 16 November 2026.
The x86-64 musl archive contains the statically linked CLI, README and license.
The installed executable reports `saturnus 0.12.1`. Its SHA-256 is
`29d932785acfbed7388e8eb979619fe965658a1a0d050e76ccbc831260115ebb`.
[Release and assets](https://github.com/ractive/saturnus/releases/tag/v0.12.1) · [Upstream installation instructions](https://github.com/ractive/saturnus/blob/v0.12.1/README.md#install)

The archive matched the published SHA-256 manifest and the digest in GitHub's release metadata.
The archive SHA-256 is `4724209ada9d008fbba382eece512ec103ce344aebadfc71ad3c0cd4074179a1`.
The manifest SHA-256 is `e813fa8777166e0ab6efe920aed94f058a816f1553a54d7ca29c9dbe18af6255`.
[Release metadata](https://api.github.com/repos/ractive/saturnus/releases/tags/v0.12.1)

The signed GitHub build attestation was also verified with a temporary checksum-verified GitHub CLI 2.107.0. It binds the downloaded archive to the release workflow and tag commit `ab218530aaea10bd4b25ecb3ca60e892d0dd9544`. The bundle, trust roots used and verification result are saved in the installed `provenance/` directory. With the original archive in the current directory, the verification can be repeated offline:

```sh
evidence="$HOME/.local/opt/48link/saturnus/0.12.1/provenance"
gh attestation verify saturnus-v0.12.1-x86_64-unknown-linux-musl.tar.gz \
  --repo ractive/saturnus --source-ref refs/tags/v0.12.1 \
  --source-digest ab218530aaea10bd4b25ecb3ca60e892d0dd9544 \
  --signer-workflow ractive/release-workflows/.github/workflows/release.yml \
  --bundle "$evidence/saturnus-attestation.jsonl" --custom-trusted-root "$evidence/trusted-root.jsonl"
```

This establishes build provenance for the emulator archive. Firmware identity is checked separately against the tagged ROM digest. [Attested release run](https://github.com/ractive/saturnus/actions/runs/43824151108/attempts/1)

### Reproduce the installation

Run the following in a fresh staging directory on x86-64 Linux. The `mktemp` command creates a fresh profile for each trial.

```sh
set -eu
asset=saturnus-v0.12.1-x86_64-unknown-linux-musl.tar.gz
release=https://github.com/ractive/saturnus/releases/download/v0.12.1
tag=https://raw.githubusercontent.com/ractive/saturnus/v0.12.1
prefix="$HOME/.local/opt/48link/saturnus/0.12.1"
data="$HOME/.local/share/48link/emulators/saturnus"

curl -fLsSO "$release/$asset"
curl -fLsSO "$release/saturnus-SHA256SUMS"
curl -fLsSO "$tag/AI_NOTICE"
awk -v file="$asset" '$2 == file' saturnus-SHA256SUMS | sha256sum --check --strict -
mkdir payload
tar -xzf "$asset" --no-same-owner -C payload ./saturnus ./README.md ./LICENSE
install -d "$prefix"
install -m 0755 payload/saturnus "$prefix/"
install -m 0644 payload/README.md payload/LICENSE AI_NOTICE saturnus-SHA256SUMS "$prefix/"
install -d -m 0700 "$data" "$data/roms" "$data/profiles"
profile=$(mktemp -d "$data/profiles/gx-r-trial.XXXXXXXX")
"$prefix/saturnus" --version
```

Saturnus is MIT-licensed, copyright © 2026 James Bergamin. Retain the copyright and permission notices with copies. The installation also preserves the upstream AI notice. HP firmware is separate and user-supplied. [Tagged LICENSE](https://github.com/ractive/saturnus/blob/v0.12.1/LICENSE) · [AI_NOTICE](https://github.com/ractive/saturnus/blob/v0.12.1/AI_NOTICE)

## Select a compatible ROM

Choose a lawfully obtained local copy of the **raw, packed** HP 48GX revision R image, conventionally named `gxrom-r`. Select the extracted file if it came in a ZIP. Its exact size is **524,288 bytes** and its SHA-256 is **`de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33`**. Other calculator images can have the same size. Supply the local path and keep the image outside the 48Link source, packages, test fixtures and calculator backups. [Tagged ROM identifier](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-host/src/romid.rs#L57-L65) · [HP Calculator Archive catalog entry](https://www.hpcalc.org/details/4368)

```sh
rom='/absolute/path/to/gxrom-r'
stat -c '%s bytes' -- "$rom"
sha256sum -- "$rom"
```

## Endpoints and future private Kermit connection

| Tagged CLI option | Interface |
| --- | --- |
| `--serve --no-serial --control 127.0.0.1:PORT --token-file FILE` | Local authenticated HTTP control for LCD, keys, stack and state. The default control port is 4840. Use a token inside the private trial profile. |
| `--serial tcp:PORT` | Raw calculator serial on loopback. The default with `--serve` is 4841. One client can connect at a time. Other local users can reach this unauthenticated serial service. |
| `--serial stdio` alone | Calculator serial bytes on stdin/stdout and diagnostics on stderr. This mode requires no network listener. |

The standalone C-Kermit trial gave Saturnus the master side of a raw PTY for stdin and stdout and kept stderr separate. A mode-0600 slave remained open across two C-Kermit processes. The emulator loaded the verified snapshot and started the GX Kermit server with `--serial stdio --autostart`. Neither a serial nor a control TCP listener was enabled for this trial. A temporary harness generated the existing 48Link jobs and substituted the private slave for the physical device in the test scripts.

The first C-Kermit process issued `REMOTE DIRECTORY`. The GX returned `{ HOME } 127746`, `IOPAR` and `GXTEST`. The 48Link parser recognized both objects without unknown rows. The second process reopened the slave and issued `FINISH`. Both processes reported the success marker and exited with status 0. The emulator also exited with status 0. An earlier byte-echo test preserved all 256 byte values. Live ASCII and binary object transfers over this connection remain to be tested. [Serial interface](https://github.com/ractive/saturnus/blob/v0.12.1/README.md#serial-port-and-kermit) · [Control protocol](https://github.com/ractive/saturnus/blob/v0.12.1/web/protocol.md)

## Verification record

| Check | Result |
| --- | --- |
| Release archive checksum, signed build attestation and installed CLI version | Passed |
| Installed CLI `run --help` and `ctl --help` | Passed |
| Private profile and ROM directories | Created with mode 0700 |
| Private stdio/PTY with the GX Kermit server | C-Kermit directory listing and FINISH passed in separate processes |
| 48Link automated suite | 33 passed, 0 failed, 0 skipped |
| GX firmware boot and LCD | ROM digest matched; the running emulator identified `48GX R`. Captured the boot prompt and a 131 × 64 LCD showing the stack. |
| Keyboard and stack | Pressed soft key F on the first-boot prompt. The empty stack then accepted `2 ENTER 4 ENTER`. Level 1 contained 4 and level 2 contained 2. |
| User RPL | Typed `« + 2 / »` through emulated keys, confirmed a program object on the stack, and pressed EVAL. The resulting stack held the single real number 3. |
| Persistent memory | Stored the result in `HOME/GXTEST` and confirmed an empty stack. A fresh process loaded the snapshot, found the variable and recalled 3 onto the empty stack. |
| Shutdown and restart | Both control sessions exited with status 0 after SIGTERM. Each wrote a 131,477-byte snapshot. The result and recall LCD images were byte-identical. |

The cold boot and restored session used authenticated control on loopback with serial disabled. Each used a temporary loopback port. Each process was stopped after its checks. The first snapshot, `gx.state`, has SHA-256 `92ab27cdc68bb931c2144439005e325cb8a61435acb5c4ecd93c88d1a7ed166f`. The evidence directory also contains `boot-prompt.png`, `boot-stack.png`, `rpl-result.png`, `recalled.png`, `gx-after-recall.state` and the raw `kermit-directory.txt` reply.

The decisive guest operations, issued through `saturnus ctl`, were:

```text
keys "wait-idle 60000" f
keys "2 ENTER 4 ENTER"
type "« + 2 / »" --run
keys eval
stack --json
type "'GXTEST' STO" --run
```

The first process used `--save gx.state`. After it exited, the second used the same ROM, `--load gx.state` and a new save destination. On restart, `tree --json` showed `GXTEST` and `stack --json` returned an empty list. After `type "'GXTEST' RCL" --run`, the stack held `[{"text":"3","type":"real","value":3.0}]`. [Tagged GX boot scenario](https://github.com/ractive/saturnus/blob/v0.12.1/scripts/scenarios/gx-boot/keys.txt) · [Control commands](https://github.com/ractive/saturnus/blob/v0.12.1/README.md#control-api-and-saturnus-ctl)
