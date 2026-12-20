# 48L-011A · Saturnus emulator integration

48Link 0.2.0-dev, Ubuntu 26.04.1 LTS x86-64, 13 December 2026. The desktop trial used the local X11 display through Qt’s xcb platform, Python 3.14.4, PyQt5 5.15.11, Saturnus CLI 0.12.1, C-Kermit and the verified user-supplied HP48GX revision R ROM.

## GUI acceptance results

| Operation through the application | Observed result |
| --- | --- |
| Select HP48GX Emulator, save Emulator Setup and start a new profile | The application reached Emulator running. Connect reached Kermit server connected after reading HOME. The GX created its IOPAR settings object. The running Saturnus process had zero socket descriptors. |
| Send MIDDEL.rpl, attempt a second send as middel, receive MIDDEL | The GX listed MIDDEL as a Program. The duplicate was refused. The 34-byte source and 37-byte retrieval had the same HP ASCII header and User RPL tokens. |
| Disconnect, select BIN and reconnect | FINISH returned the application to Kermit disconnected. A checkpoint and relaunch on a new private PTY re-entered SERVER and restored the directory. |
| Send a genuine GX string under the unused name BYTECOPY and receive it | Both files were 269 bytes and matched byte for byte. The object from the standalone trial contains all 256 possible payload byte values. Both SHA-256 digests were `31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`. |
| Create a BIN backup | The archive passed its ZIP checks. It contained the original BYTECOPY bytes and identified the emulator and profile in its manifest. It was written under the selected PC directory’s `emulator-backups` subdirectory. |
| Stop while connected, restart, reconnect and retrieve BYTECOPY again | HOME contained BYTECOPY, MIDDEL and IOPAR. The retrieved binary still matched the source. Disconnect and Stop then reached the stopped state. |

The setup illustration shows an unconfigured dialog captured for 48L-020A. The connection illustration records the historical backup trial using a disposable profile. [Emulator Setup](docs/screenshots/emulator-setup.png) · [Connected emulator after a backup](docs/screenshots/emulator-connected.png)

## Reproduce locally

Use an existing directory for `--output-parent`. The harness creates a fresh private subdirectory there for the profile, PC files, isolated application settings, screenshots, activity log and `results.json`. The run needs an active graphical session and normal C-Kermit access to the local lock directory. The optional `--binary` selects an existing test object. When omitted, the harness retrieves the GX-compiled MIDDEL program in BIN mode and uses it for the binary round trip. Set `GX_ROM` to the path of your lawfully acquired ROM before running the example.

```sh
cd ~/48Link
env -u GTK_PATH QT_QPA_PLATFORM=xcb /usr/bin/python3 -B tools/saturnus/gui_trial.py \
  --rom "$GX_ROM" \
  --output-parent /tmp
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
./48link --check
```

The run from the development workspace passed all 60 tests, with zero failures, errors or skips. This includes the 34 existing tests, 12 session tests, 8 transport and backup tests, and 6 GUI tests. The automated cases use a temporary synthetic ROM and substitute processes. The desktop trial used the real emulator and firmware. The diagnostic confirmed that C-Kermit accepted the virtual serial port settings. All 60 tests also passed from a freshly extracted source ZIP. The extracted Debian package started with all three targets present. The local package builds used an explicit file list that excludes firmware and emulator profiles.

## Implementation and recovery

- `emulator.py` validates the ROM length and SHA-256 and checks the CLI version before boot. It wires the same raw PTY master to Saturnus stdin and stdout using `subprocess.Popen`. A Qt timer drains nonblocking diagnostics, monitors exits and deadlines, and emits state signals. This lets the child inherit the existing PTY and profile-lock descriptors and keeps Kermit binary data separate from messages.
- `transport.py` validates the numerical slave device against its open descriptor, ownership and mode 0600. The emulator transport shares the physical backend’s command generation, C-Kermit runner, timeouts, cancellation, directory parser and overwrite checks. Only emulator SEND uses the trial’s packet-length setting of 80. The GX uses `3 TRANSIO` with flag −35 clear for ASC or set for BIN.
- Emulator and C-Kermit lifecycles are separate. Start brings up the serial bridge. Connect verifies the Kermit server with REMOTE DIRECTORY. FINISH ends the guest server. A subsequent Connect saves and restarts the guest because the serial-only CLI has no separate keyboard-control channel. Neither a network control port nor an embedded calculator display is enabled.
- The session locks the profile directory, and Saturnus inherits the lock. Each orderly stop writes a private candidate checkpoint, then atomically promotes it to `calculator.state`. Existing standalone trial directories are left alone. A forced GUI exit can leave its Saturnus child running with the lock. Identify that specific process and give it an orderly SIGTERM before reusing the profile. If an uncommitted snapshot survives, the next start reports its directory and stops. Preserve a copy and move the affected session directory aside or select another profile. The most recent **committed** checkpoint is the normal restart point. Work since that checkpoint can be lost after an abrupt exit.
- Recovery following a partially acknowledged upload still requires checking the current directory before retrying. Live tests covered this particular CLI, ROM and Ubuntu 26.04.1 host. Ubuntu 24.04 and physical cable transfers need independent validation. The executable and firmware are supplied separately from the 48Link packages.

## 48L-011B embedded panel feasibility

**Finding for the stock engine.** The follow-up [calculator panel report](CALCULATOR-PANEL.md) covers the local modified engine. The upstream Saturnus v0.12.1 CLI exposes its live screen and keyboard through HTTP on a listening IPv4 loopback socket. The no-network-listener requirement also excludes loopback. This assessment inspected the installed binary’s help and its matching release manual. It did not start a control server.

| Check | Result |
| --- | --- |
| Live GX display and keys | The documented API provides 131 × 64 screen rows or PNG and supports explicit key-down and key-up events. The `ctl` client accesses this API over TCP. |
| Listener-free control in this release | `run --control` accepts a port or a loopback address and port. The CLI documents no pipe, inherited descriptor or Unix-domain transport for its control API. |
| Existing private Kermit PTY | `--serial stdio` carries calculator serial bytes. The startup key script completes before serial service begins. The final-screen option writes when the process stops. Neither provides simultaneous interactive control of the running calculator. |
| 48Link regression suite | All 60 existing tests passed on Ubuntu 26.04.1 LTS, with zero failures, errors or skips. |
| Interactive acceptance | Pending a live control channel. LCD scaling, key mapping, shifts, alpha, arithmetic, stack manipulation, MIDDEL returning 3, mode switching, dock behavior, and light/dark screenshots were not tested for an embedded panel. |

The upstream manual documents the transport options and the screen and key commands. It also explains that keyboard scripts pause serial service. [Saturnus v0.12.1 control API](https://github.com/ractive/saturnus/blob/v0.12.1/README.md#control-api-and-saturnus-ctl) · [Serial port and Kermit](https://github.com/ractive/saturnus/blob/v0.12.1/README.md#serial-port-and-kermit)

To reproduce the checks from the development workspace:

```sh
"$HOME/.local/opt/48link/saturnus/0.12.1/saturnus" --version
"$HOME/.local/opt/48link/saturnus/0.12.1/saturnus" run --help
"$HOME/.local/opt/48link/saturnus/0.12.1/saturnus" ctl --help
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -q
```

**Proposed next decision.** Assess adding a dedicated inherited Unix socket pair for control in a local Saturnus build. The parent would create the connected pair before launch, with no bind or listen call. The existing private PTY would remain dedicated to Kermit. Before building the dock, a prototype would need to demonstrate a live LCD read and key-down/key-up on the same calculator instance, then a Kermit transfer and a return to the same stack and profile. This proposal requires approval and a modified engine.
