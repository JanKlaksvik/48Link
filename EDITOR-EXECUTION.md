# 48L-011C · Run an editor draft on the HP48GX

48Link 0.2.0-dev runs the open User RPL draft on the user's revision R firmware.
Use **Run in Emulator** in the editor or **Emulator → Run Program**. Start the
interactive engine first. The stock Saturnus engine supports file transfers
only. Offline Demo and the physical calculator cannot be selected for editor runs.

## Stack and source

The current draft is the source for the run, including changes made after its
last save. **Use the existing calculator stack** starts the program with the
operands already on the GX. The other option pushes numeric inputs in entry
order above the existing stack. A draft runs with the calculator's usual
permissions. For example, a draft containing `CLEAR` can clear the stack and
one containing `PURGE` can delete a stored object. Use a disposable emulator
profile for programs whose behavior you have not checked.

A run accepts one program enclosed in `« »`, HP ASCII delimiters or the
standalone editing notation `<< >>`. Numbers accept decimal or scientific
notation with a point and up to 12 significant digits. 48Link checks source
delimiters, transfer encoding and size. The GX compiles the program. A Unicode
square root `√` becomes the T(3) ASCII sequence `\v/`. Spelling and case of
identifiers are significant. In particular, `sqrt` can refer to a user variable.

## Execution and recovery

1. 48Link checks the live ROM identity, display power and GX annunciators. It compares the exact LCD pixels approved by the user again before sending either automatic key sequence. Confirm the live calculator is at the normal idle stack, with the standard
   keyboard, USER mode off, and no editor or unfinished command line.
2. 48Link snapshots the draft into a private temporary file, starts Kermit via
   the private control socket pair and transfers over the dedicated private PTY.
   It checks the directory, allocates unused calculator names and verifies
   that the firmware imported the draft and its run helper as Programs.
3. After FINISH, inspect the displayed stack again and approve execution.
   48Link types the helper name with physical GX key events. Keyboard input
   and other transfer jobs are locked for the run. The helper runs your draft
   inside the firmware's error handler.
4. The firmware records success or the error text in a per-run receipt and
   enters SERVER. 48Link checks the directory, receipt type and token. A final
   FINISH returns to the stack and allows the helper to remove its unchanged
   temporary objects from their original directory. Read the result on the LCD.

The run uses the same GX ASCII settings as file transfers (`3 TRANSIO`,
`-35 CF`). This can update `IOPAR` and leaves ASCII selected on the calculator.

If execution is declined after upload, interrupted or times out, check the
activity log for temporary names and inspect the LCD before recovery. A running
GX program can request input, change directories or enter a loop. Stopping the
host's run does not undo a program's changes. The Kermit directory request waiting for the completion receipt has a 30-second transport deadline. A longer calculation can therefore time out on the PC while the GX continues running. 48Link does not replay keys or
retry execution automatically. If the calculator mode is uncertain, use
**Return to calculator** after inspecting the display. Delete leftover
temporary objects only after identifying them in the directory.

## Reproduce the desktop trial

Run the automated tests from the workspace with the system Python.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
```

The desktop trial creates a new directory for its settings, sample programs,
calculator profile, screenshots and results. Supply a lawfully obtained ROM
and a known HP48 binary fixture. The emulator executables default to their
48Link trial locations. Run with a local desktop session and C-Kermit available.

```sh
env -u GTK_PATH QT_QPA_PLATFORM=xcb /usr/bin/python3 -B \
  tools/saturnus/editor_run_trial.py --rom "$GX_ROM" --binary "$GX_BINARY" \
  --output-parent "$TRIAL_DIRECTORY"
```

For the shorter canceled-draft and malformed-source checks, add
`--readiness-only`. That run also captures the editor and the readiness dialog,
and accepts just the ROM and output directory.

## Verification on Ubuntu 26.04.1 LTS

The desktop trial drove the shipped PyQt5 controls on X11/XWayland using a
fresh profile, the local private Saturnus v0.12.1 engine and a user-supplied
HP48GX revision R ROM. Every run used an unsaved edit to a disposable copy
of DOBBEL. The expected stack pixels came from a separate, unmodified
Saturnus process running the same ROM. The reference process received just
the expected numbers via calculator keys.

| Editable source | Stack before adding inputs, level 1 last | Inputs added | Verified stack after execution |
| --- | --- | --- | --- |
| `<< + 2 / >>` | 77 | 2, 4 | 77, **3** |
| `« 2 * »` | 77, 3, 5 | Existing stack | 77, 3, **10** |
| `« SQ SWAP SQ + √ »` | 77, 3, 10 | 3, 4 | 77, 3, 10, **5** |

The last number in each stack column is level 1. The entire stack region of
the live LCD matched the reference in each case. The full desktop trial and its child processes made zero `bind` or `listen` system calls under `strace`. The original editor file remained byte-identical. An unrelated 269-byte binary object, KEEPDATA,
survived all three runs and was retrieved byte-for-byte with SHA-256
`31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`.

| Additional check | Observed behavior |
| --- | --- |
| Cancel the first readiness prompt | The GX retained 77 on the stack. The draft and original file remained available. |
| Incomplete draft `<< 2` | The editor rejected the missing delimiter before opening transfer mode. Stack and saved file were unchanged. |
| Runtime error `<< "ABC" 1 - >>` | The editor displayed the firmware message **Bad Argument Type**. After FINISH, the directory contained just KEEPDATA and IOPAR, as before the run. |
| Left shift active on the GX | Even after the first confirmation the runner refused to type. The shift indicator, stack value 77 and unrelated stored program were preserved. |
| Enclosed but invalid `<< IF 1 THEN >>` | The GX rejected the upload. Execution was never offered. The mode was reported as uncertain. A subsequent directory inspection found no temporary objects. |
| Nonterminating draft `<< DO UNTIL 0 END >>` | After 64.4 seconds including upload, the normal Kermit timeout emitted one failure and zero completions. The same emulator process stayed alive, with mode marked uncertain and temporary names reported. An explicit Stop closed the disposable session. |

All 86 original automated tests passed before changes. All 117 tests
passed in the development workspace afterward, with zero failures, errors or
skips. The 31 additions comprise nine source/input tests, thirteen execution
controller tests and nine Qt editor/dialog tests.

The [historical editor draft](docs/screenshots/editor-draft.png) shows the original input. The [stack-input dialog](docs/screenshots/editor-run-options.png) was captured in 48L-020A with the engine stopped and its readiness control disabled. The recorded firmware measurements document the average and Pythagoras results. [Recorded measurements](docs/verification/48l-011c/editor-run.json)

These desktop trials cover GX revision R on Ubuntu 26.04.1 LTS. A repeat on
Ubuntu 24.04 LTS remains on the development plan.

## Changed files

| Area | Files |
| --- | --- |
| Editor and calculator UI | `dialogs.py`, `link48.py`, `calculator_panel.py` |
| Source, firmware execution and control | `core.py`, `run_source.py`, `program_runner.py`, `emulator.py`, `private_session.py`, `tools/saturnus/private_control.py` |
| Automated and desktop verification | `test_run_source.py`, `test_program_runner.py`, `test_execution_ui.py`, `tools/saturnus/editor_run_trial.py` |
| Packaging, translation and documentation | `build.py`, `translations/48link.ts`, `README.md`, `PLAN.md`, `CHANGELOG.md`, `EDITOR-EXECUTION.md` |
| Evidence | `docs/verification/48l-011c/editor-run.json` and the historical editor-draft illustration |
