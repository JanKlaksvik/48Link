# 48L-011B · Embedded HP48GX calculator panel

48Link 0.2.0-dev · Ubuntu 26.04.1 LTS x86-64 · 13 December 2026

The panel ran the verified local Saturnus v0.12.1 build and the user-supplied revision R ROM. Two separate visible desktop trials used the Yaru and Yaru-dark themes on Qt’s xcb platform. Qt test events clicked the actual controls and pressed and released computer keys. Each trial started with fresh application settings, a new calculator profile and a separate PC directory.

The 48L-020A illustrations show the actual dock with the engine stopped. The firmware and Kermit results below come from the earlier live trials. [Docked, light theme](docs/screenshots/calculator-light.png) · [Docked, dark theme](docs/screenshots/calculator-dark.png) · [Detached panel](docs/screenshots/calculator-detached.png)

## Results

| Check | Observed result |
| --- | --- |
| Arithmetic, stack and shifts | 2 ENTER 4 + displayed 6. ENTER duplicated it and Backspace dropped the duplicate. Left-shift square produced 9 and right-shift root produced 3. |
| Alpha and User RPL | The application sent the existing MIDDEL program. After FINISH, two ALPHA presses, the physical letter positions for MIDDEL, and Enter produced 3 from the preserved 2 and 4 stack. |
| ASC and BIN | The 34-byte source came back as 37 bytes with the same HP ASCII header and tokens. The 269-byte all-byte GX binary came back byte-for-byte equal, with SHA-256 `31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`. |
| FINISH and persistence | Both transfer formats used the same running emulator. The displayed operand stack before SERVER and after FINISH had identical pixels. The result 3 remained on the stack after an orderly stop and restart. |
| Dock lifecycle | Closing and reopening the dock, detaching, resizing and redocking preserved the displayed result and the session. Narrow screens can open the calculator as a separate window. |
| LCD and themes | On both themes the visible panel rendered native 131 × 64 rows. The number of ink pixels matched the native data at 2×, 3×, 4× and automatic fit. A separate widget test checked uniform device pixels at 150% desktop scaling. |
| Control and transfer isolation | The emulator held one unnamed control socket and used its private PTY for Kermit. The server indicator and Return to calculator action were visible after connecting. Input was locked during server preparation, the active server session and Kermit jobs. |
| Stock fallback | A separate offscreen Qt trial selected the original upstream binary and verified ASC/BIN round trips, duplicate-name refusal, a profile-specific backup and persistence after restart. That emulator had zero socket descriptors. |
| Listener audit | `strace -f` traced the application and descendants, including Saturnus and C-Kermit. The light, dark and stock trials each recorded **zero bind and zero listen calls**. |
| Failure and recovery | A separate live check opened a copy of the disposable checkpoint without its mode metadata. Keys remained locked until the explicit, confirmed ON recovery. Killing the owned engine or interrupting its control socket showed an emulator error and preserved the committed checkpoint. After control loss, the next start identified the pending recovery snapshot and blocked reuse. |

The LCD comparisons used rows 15–54 of native GX output to cover the stack and exclude annunciators and changing soft-menu labels. Expected frames were generated separately using the original, unmodified Saturnus CLI. The dock rendered frames from the live private engine. The stored dark-theme screenshot shows the restored result after startup.

The listener counts above summarize the original light, dark and stock traces, retained privately with the development evidence. The screenshots illustrate panel layout. [Detailed measurements](docs/verification/48l-011b/panel-verification.json)

## Architecture and safeguards

- `calculator_panel.py` owns the Qt dock, custom keycaps, input mapping and monochrome LCD surface. The 49 physical keys and their positions were checked against the v0.12.1 GX layout and keyboard matrix. Its drawing uses native text and geometry. [GX layout](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-host/src/skins/hp48gx.rs) · [Keyboard matrix](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-core/src/io/keyboard.rs)
- `emulator.py` owns the child process, private descriptors, profile lock and checkpoints. The parent passes the PTY master as Saturnus stdin/stdout and passes the connected child socket using `--control-fd`. The controller confirms the engine’s private-control status, GX model and ROM identity. A setup choosing the stock executable uses the established transfer-only path.
- `private_session.py` serializes control requests on a worker thread. A visible dock requests up to eight LCD updates per second, with at most one pending read. Hiding the dock stops polling. Leaving calculator input releases held keys. FINISH travels through C-Kermit. No RPL execution endpoint was added.
- The checkpoint mode sidecar contains the snapshot SHA-256. Known calculator checkpoints resume without synthetic key events. Missing, inconsistent or ambiguous mode information keeps keys locked until the user inspects the screen and confirms recovery. Save and recovery rules from the earlier session controller still apply.

## Reproduce

From the workspace, run the Qt suite with the system Python interpreter. The live command needs the two local Saturnus executables, a compatible user-supplied ROM, the binary test object, C-Kermit and a local desktop display. Normal user access to the serial lock directory is sufficient. Each invocation allocates its own disposable profile. The two theme runs set the GTK theme for their own processes. Set `GX_ROM` to the path of your lawfully acquired firmware and `GX_BINARY` to a disposable binary test object before running the live trials.

```sh
cd ~/48Link
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
evidence=$(mktemp -d)
for theme in Yaru Yaru-dark; do
    env -u GTK_PATH GTK_THEME="$theme" QT_QPA_PLATFORM=xcb QT_QPA_PLATFORMTHEME=gtk3 \
        strace -f -qq -e trace=bind,listen -o "$evidence/$theme.trace" \
        /usr/bin/python3 -B tools/saturnus/panel_trial.py \
        --theme "$theme" --rom "$GX_ROM" \
        --binary "$GX_BINARY" \
        --output-parent "$evidence"
done
```

All **86** automated tests passed, with zero failures, errors or skips. The 18 additions cover eight widget tests, six private-session tests, and four main-window and setup tests. The new tests cover every physical key, keyboard focus and repeat, held-key cleanup, rendering, resizing, background polling, error handling and checkpoint recovery.

Before choosing Connect, finish any unfinished entry and return the calculator to the unshifted stack. The private control API cannot identify every GX editor or shift state. On a lost transfer, inspect the directory before retrying. Validation used Ubuntu 26.04.1 and GX revision R. Ubuntu 24.04 and physical calculator transfers still require separate testing. The earlier engine patch, build kit and license notices remain in place. The engine build report is included in the source workspace as `SATURNUS-PRIVATE-CONTROL.md`.
