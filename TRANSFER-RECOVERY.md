# 48L-013 · Transfer integrity and recovery

48Link 0.2.0-dev was tested on Ubuntu 26.04.1 LTS with C-Kermit, the private
Saturnus v0.12.1 engine and a user-supplied HP48GX revision R ROM. Each live
trial created its own disposable profile. The emulator used its inherited
control socket pair and private serial PTY. The desktop trials used the actual Qt
controls. Physical calculator and Ubuntu 24.04 verification remain open.

## Review and changes

| Operation | Previous behavior | Behavior in this version |
| --- | --- | --- |
| Send | Checked for collisions, then looked for the new name after SEND. | Pins the destination directory. Optional read-back compares the returned object to the original in-memory snapshot. After an ambiguous SEND, the user can reconnect and check the current object without resending. |
| Receive | Classified the GET and saved it under a fresh filename. | Also checks the selected directory and object metadata before and after GET. A changed selection or cancellation prevents publication. |
| Backup | Read the current directory, hashed the objects, checked the final listing and ZIP CRC, then published under an unused filename. | Runs the full archive and manifest validator before publication. Existing destinations and archive filenames remain compatible. |
| Restore | Objects could be extracted and sent individually. | A verified preview shows the source, destination, timestamp, object types, sizes and blocked names. The user selects objects and confirms. Each upload is read back before the next begins. |
| Interrupted editor run | The error logged temporary names for manual inspection. | A private profile journal records intent, acknowledgments, directory metadata and the GX's actual read-back digests. Only a matching current object can be selected for cleanup. |

## Transfer and recovery evidence

| Test on revision R | Observation |
| --- | --- |
| ASCII read-back | The GX omitted a source comment, rewrote `2.00` as `2` and changed the line breaks. The User RPL tokens matched. |
| Binary read-back | The 269-byte fixture matched in length, SHA-256 and every byte. Its SHA-256 is `31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`. |
| Four distinct outcomes | A name-only check reported completed. Exact binary data reported verified. A same-length altered expectation reported failed. Reading an ASCII program in BIN reported unavailable. |
| Interrupted file data | A test relay withheld the second data acknowledgment and canceled C-Kermit. Reconnecting and inspecting the directory found no MIDPACK object. |
| Lost final acknowledgment | After the GX accepted five data packets, the relay withheld the end-of-transaction acknowledgment. The host reported an unknown outcome. Read-only inspection found ENDPACK complete and verified all 269 bytes. No resend occurred in either fault trial. |
| ZIP corruption | A valid emulator archive passed. Rebuilding the ZIP with modified object data produced a valid ZIP CRC but failed manifest verification before a restore preview could authorize writes. |
| Selected restore | In the same emulator profile the HOME backup was restored into `{ HOME WORK }`. The preview blocked the colliding MIDDEL and reserved IOPAR. Cancel left the destination unchanged. Approving only BYTECOPY restored all 269 bytes. DIRGO remained unselected. |
| Interrupted two-object restore | The GX accepted BYTECOPY, then its final acknowledgment was withheld. 48Link stopped after one send and reported MIDDEL as unattempted. On reconnection the only object was BYTECOPY. Read-only inspection matched the archive. |
| Unrelated object | Before and after restoration, WORK/MIDDEL contained the same 269-byte binary fixture. The archive's MIDDEL was a **different**, 26-byte program. The destination contained exactly MIDDEL and BYTECOPY afterward. |

## Calculator-side deletion checks

| Test on revision R | Observation |
| --- | --- |
| Approved object | After stopping an editor run between upload and execution, the scan identified its program and driver. Approving the program removed only that name. Its User RPL side effect never ran. |
| Replacement after approval | The GX returned **Object changed** and preserved the replacement value 123. An unrelated KEEP program and an unrelated LR-prefixed name retained their original bytes. |
| Wrong directory | A cleanup expecting `{ HOME CHILD }` ran against `{ HOME }` containing an identical object with the same name. The GX returned **Directory changed**. The home-directory object retained SHA-256 `b16107d1b270dad2346c9e67d02e1e2c4c09622650ad791b707d1424e9cbe00d`. |
| Desktop cleanup | Declining left all four objects in place. After approval and both live screen confirmations, the desktop workflow removed only the selected program. Its driver, the unrelated LRXXXXXX object and stack value 77 survived. |

The editor regression also ran Average, Double and Pythagoras on the firmware.
The LCD showed 3, 10 and 5 above the existing stack value 77. The invalid input
case reported **Bad Argument Type** and the editor retained its unsaved draft.
System-call traces from all six transfer, restore and cleanup trials recorded
zero calls to `bind` or `listen`.

## Cleanup and evidence limits

The profile journal can contain the original run source as well as fingerprints. It is stored under `.48link-run-recovery/` with owner-only directory and file permissions.

A recovery scan uses the connected private emulator's profile, directory,
journal, object type, length, calculator checksum and full read-back digest.
It also lists generated-looking names that lack unique journal evidence,
with their cleanup control disabled. Runs interrupted before a sufficient
acknowledgment and runs predating the journal can leave inspect-only objects.

The user approves one specific object, then confirms the live calculator
screen before transfer and execution. The GX receives a separate reference
copy and a generated helper. The helper checks the current path, local
directory membership and full GX object equality immediately before removal.
It keeps the reference program as data throughout the comparison. A receipt
and a directory read establish the outcome. A partial cleanup can itself
leave recorded helper objects. The journal retires once all three names from
its run are absent following approved cleanup.

A lost acknowledgment or changed screen can leave the calculator mode uncertain. Cleanup waits for a stable preview after FINISH, then compares the approved pixels and native indicators before typing.

The GX supplies no persistent creation ID. Recreating a byte-identical object
under the same name in the same directory cannot be distinguished by read-back.
Approval therefore applies to the currently displayed, matching object. Physical
Kermit has no atomic create-only transaction. Use one operator and leave
OVRW off. A physical serial port alone cannot identify a particular calculator.

## Formats and limits

- Original GXLink 0.1.0 and 48Link use the `GXLink 1` manifest. The compatibility
  check in 48L-013 used an archive generated by the installed original GXLink. Its
  SHA-256 was `3376c4565f7f62850d8ab8176dda3e7bad7a1b00600770ea3318ef210fe118f0`.
  Since 48L-020A, the distributed regression test generates an independent legacy-format
  archive in a temporary directory. It uses three new programs and a fixed timestamp.
- The validator checks unique names and members, expected paths, CRC, declared
  sizes, object formats and SHA-256 without extracting files. It permits up to
  256 KiB per object, 4,096 objects, 16 MiB of payloads, a 1 MiB manifest and a
  19 MiB input ZIP. The preview retains the exact validated bytes until approval.
  Manifest hashes check internal consistency. An independent trusted source is needed to authenticate an archive.
- Demo and physical archives restore only within their corresponding target
  type. Emulator archives also bind to their original profile identifier.
  Calculator mode and directory are rechecked in the workflow. An interrupted
  restore reports its verified prefix, affected object and remaining names.
- The optional upload check defaults off. Read-only reconciliation retains the
  attempted payload in memory for the current application session. Recovery
  records for emulator runs persist separately in the locked profile.
- ASCII verification is conservative. It preserves string contents and identifier
  case, and recognizes simple GX numeric and token formatting. Unsupported
  syntax or a different transfer representation yields verification unavailable.

## Automated tests

All **117 baseline tests** passed before the changes. All **164 tests** passed
afterward, with zero failures, errors or skips. The 47 additions comprise
12 transfer integrity tests, 14 archive/restore tests, 11 run-recovery tests
and 10 Qt workflow tests. The original runner fixture now uses an actual
temporary directory so its journal can be written and checked in isolation.

The same test suite passed from the extracted source archive, and the
application opened from the extracted Debian package without installing it.

## Reproduction

Run from the development workspace. Use an existing output directory for local
trial files, set `GX_ROM` to the local ROM and `GX_BINARY` to a known GX binary
object of at least 250 bytes. The ROM, profiles and calculator checkpoints are
excluded from the package and source archive.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B tools/saturnus/integrity_trial.py --rom "$GX_ROM" --binary "$GX_BINARY" --output-parent "$TRIAL_DIR"
env -u GTK_PATH /usr/bin/python3 -B tools/saturnus/restore_trial.py --rom "$GX_ROM" --binary "$GX_BINARY" --output-parent "$TRIAL_DIR"
/usr/bin/python3 -B tools/saturnus/run_recovery_trial.py --rom "$GX_ROM" --output-parent "$TRIAL_DIR"
env -u GTK_PATH /usr/bin/python3 -B tools/saturnus/recovery_gui_trial.py --rom "$GX_ROM" --output-parent "$TRIAL_DIR"
```

[Recorded measurements](docs/verification/48l-013/results.json)

Repeat the desktop restore command with `--interrupt-restore` to withhold the
final acknowledgment during a selected restore. The `--directory-only` option
on `run_recovery_trial.py` exercises the separate wrong-directory guard.

## Changed files

| Area | Files |
| --- | --- |
| Application | `core.py`, `transport.py`, `integrity.py`, `restoration.py`, `recovery.py`, `program_runner.py`, `link48.py`, `dialogs.py`, `transfer_dialogs.py` |
| Tests | `test_integrity.py`, `test_restoration.py`, `test_run_recovery.py`, `test_transfer_ui.py`, `test_program_runner.py` |
| Reproducible trials | `tools/saturnus/integrity_trial.py`, `tools/saturnus/restore_trial.py`, `tools/saturnus/run_recovery_trial.py`, `tools/saturnus/recovery_gui_trial.py` |
| Packaging, catalog and report | `build.py`, `translations/48link.ts`, `README.md`, `PLAN.md`, `CHANGELOG.md`, `TRANSFER-RECOVERY.md`, `docs/verification/48l-013/results.json` |
