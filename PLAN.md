# 48Link · Calculator Development Studio

Development plan for **0.2.0-beta.4**, 20 December 2026.

This is a historical checklist. For current beta availability and remaining desktop limitations, see the [Snap guide](SNAP.md) and [known limitations](manual/en/19-limitations.html).

## Desktop checks

- [ ] 01 · Test the local package on Ubuntu 24.04 LTS and 26.04 LTS. Launch 48Link from the applications menu, run `48link --check` and record any error message.
- [ ] 02 · In Offline Demo, send `MIDDEL` to the calculator, receive it back on the PC and open the backup ZIP. Compare the received object with the original. Create and edit a new User RPL program.

- [x] 48L-021C · Test the installed 021B Snap on Ubuntu 26.04.1 under snapd. Verified strict enforcement, interface state, hidden-file isolation, Wayland startup and icon, the offline tools, private transports, LCD, keyboard, saved stack and Offline Demo ZIP restoration. Recorded the transfer failures, socket observations and audit evidence. The internal test record is 48L-021C.
- [x] 48L-021C1 · Verified inherited emulator PTY descriptors, transfers, automated RPL, restoration and shutdown under strict confinement.
- [ ] Investigate the forced XCB startup abort on the Wayland host. Verify a dedicated X11 login, Ubuntu 24.04, settings and profiles across a Snap refresh, desktop file selection and a real serial-slot connection. [Snap guide](SNAP.md)

## Physical HP 48GX and cable

- [ ] 48L-021N · Keep the intermittent HP 48GX “Bad Packet Block Check” warning open. Investigation is paused. Follow the [Refresh guidance](manual/en/05-physical-calculator.html#refresh-warning) and check each transfer result independently.

- [ ] 03 · Connect the adapter, identify the `/dev/ttyUSB…` device and check access to the serial port. On the calculator, select Wire, 9600 baud and Kermit. Turn OVRW off.
- [ ] 04 · Read the current directory without writing to it. Compare names and sizes with `VAR`. Record any unrecognized listing format and redact private variable names. Disconnect with `FINISH`.
- [ ] 05 · Receive a small, known object in BIN mode from a dedicated test directory. Create a backup and compare the archived object with the separately received file. Verify restoration before relying on the backup.
- [ ] 06 · Send `MIDDEL.rpl` in ASC mode to the test directory. With 2 and 4 on the stack, running `MIDDEL` should return 3. Confirm that resending to the same name is rejected.
- [ ] 07 · Send the binary object from step 05 under a fresh name. Check its type and contents on the calculator, then receive it again. Test cable interruptions with disposable data.
- [ ] 08 · Test a library. Back up valuable data separately, check available memory, select the build for `libs/HP48G` and follow the library manual. Verify its library number, startup and a known example. Obtain FEM48 separately for this test.

## Later work

- [x] 09 · Validate ZIP manifests, preview a selected restore, block collisions and verify each restored object by read-back.
- [ ] 10 · Extend character set and object name support using directory listings from additional physical calculators.
- [ ] 11 · After the hardware tests, evaluate other transfer methods and a possible User RPL library for engineering calculations.

## Emulator target

48Link supports the local Saturnus v0.12.1 CLI as its HP48GX Emulator target.
saturnng remains a fallback candidate.
Users supply their own lawfully obtained ROM locally. Exclude HP ROM images from
packages and test fixtures.

- [ ] 12 · Run the standalone trial and the integrated GUI transfer test on Ubuntu 24.04 LTS. The Ubuntu 26.04.1 LTS run verified directory listing, ASCII and binary round trips, and reconnecting after `FINISH`. See `SATURNUS-KERMIT.md` for the standalone trial and `EMULATOR-INTEGRATION.md` for the desktop run and screenshots.
- [ ] 13 · Review input permissions for third-party contributions and artwork. The local amd64 Snap bundles the GX engine. Users supply their ROM separately. Prepare matching source, notices and download directions for each future Snap revision and architecture.
- [x] 14 · Verified live LCD reads, physical key events and Kermit over separate inherited descriptors in the local Saturnus trial build. See `SATURNUS-PRIVATE-CONTROL.md` in the source workspace.
- [x] 15 · Integrated the private engine with a dockable 49-key HP48GX panel, a native monochrome LCD and keyboard interlocks during Kermit transfers. See the [GUI verification](CALCULATOR-PANEL.md).

- [x] 16 · Run editor drafts on the integrated HP48GX with explicit stack inputs and readiness checks. See the [editor execution report](EDITOR-EXECUTION.md).
- [ ] 17 · Repeat the editor-to-emulator verification on Ubuntu 24.04 LTS.

- [x] 18 · Add optional read-back, read-only inspection of interrupted uploads and profile-scoped cleanup of interrupted emulator runs. See the [verification report](TRANSFER-RECOVERY.md).
- [ ] 19 · Repeat the integrity and restore trials with a physical calculator and on Ubuntu 24.04 LTS.

## User RPL development

- [x] 48L-018 · Ship the English offline [user manual](manual/en/index.html) with the application, searchable contents, keyboard navigation and a translation-ready chapter layout. See the [verification report](USER-MANUAL.md).
- [x] 48L-014 · Deliver the tabbed editor, structural editing, ASCII transfer status and seven revision R program templates. See the [editor verification report](USER-RPL-EDITOR.md).
- [x] 48L-015 · Highlight User RPL with per-document lexical state, an exact-spelling command catalog and light/dark palettes. See the [firmware and desktop verification](RPL-HIGHLIGHTING.md).
- [x] 48L-016 · Add a searchable offline GX command reference, F1 help, completion and insertion in the editor. See the [coverage and firmware results](COMMAND-REFERENCE.md) and [ASCII read-back investigation](ASCII-READBACK-INVESTIGATION.md).
- [x] 48L-017 · Run per-program test suites on disposable revision R calculators, compare binary stack results, and export JSON and CSV reports. See the [firmware and isolation checks](AUTOMATED-RPL-TESTS.md).
- [ ] Repeat the editor desktop checks on Ubuntu 24.04 LTS and the editor Send workflow on a physical calculator.

48Link is free to use. English is the default interface language. The Snap Store beta reached revision 2 on 25 December 2026.

## Completed locally

- [x] 48L-020B · 48Link is a private project owned by Jan Olsen. The project uses GPL-3.0-only and preserves component-specific licences and notices.
- [x] 48L-019 · Add **Help → Support Development** for voluntary donations. The local build leaves the donation address empty. A maintainer can configure the external page for a future release. See the [support verification report](SUPPORT-DEVELOPMENT.md).
- [x] PC and calculator file panes, serial port selection, an activity log and an offline transfer demo.
- [x] User RPL editing and saving to a new local file. Examples include `DOBBEL`, `MIDDEL` and `PYTAG`.
- [x] C-Kermit jobs for directory listing, sending, receiving and disconnecting. Automated tests use a substitute process. The diagnostic runs C-Kermit on a virtual serial port.
- [x] ZIP backup of the objects in the current directory, including a manifest and SHA-256 digests. The backup is published only after its integrity checks succeed.
- [x] Application logic and GUI tests, plus a local build script for the Ubuntu package and source archive.
- [x] Emulator setup, a locked persistent GX profile, private PTY Kermit, ASC and BIN transfers, and separate emulator ZIP backups. The stock controller checkpoints and restarts Saturnus when reconnecting after FINISH. The private engine re-enters SERVER in the same process.
- [x] English interface, diagnostic, desktop metadata and documentation, with Qt translation support for future languages.

Move a task to the completed list after verifying its checkpoint. End-to-end
transfers with a physical HP 48GX still require verification.
