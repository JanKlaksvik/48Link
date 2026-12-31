# 48Link changelog

## 1.0.0 · Local build, 30 December 2026

- Announce the selected search result with its line, column and nearby text. Clear the selection when a search has no matches.
- Identify the two file tables by their headings and refresh their accessibility information when the row count changes.
- Explain when an acknowledged User RPL text upload returns a binary object. Check the object on the calculator before sending again.
- Retain the serial recovery changes from RC3. This local build has no Store revision.

## 1.0.0-rc.3 · Local release candidate, 29 December 2026

- Include the serial recovery changes tested in 48L-038. The application code is unchanged from that test build.
- An interrupted send can leave an empty or complete object on the receiver. Check the destination before deciding what to do next.

## 1.0.0-rc.2-port.1 · Local serial recovery tests, 29 December 2026

- Stop C-Kermit on loss of its owner. Restore and verify the serial line before releasing the lock.
- After an interrupted upload, reconnect and check the destination before taking any further action.

## 1.0.0-rc.2 · 29 December 2026 · Local testing only

- The Snap initializes the Qt 5.15.18 accessibility bridge on Wayland before the first export.
- The editor limits its initial width when opened from a narrow Wayland window.

## 1.0.0-rc.1 · 29 December 2026 · Local testing only

- The unpublished amd64 build uses core26, strict confinement and the stable build grade. The Store beta remains a separate release.

- Tab and Shift+Tab leave either file list in wide and compact layouts. The selected row remains selected on return. Arrow keys still move within a list.
- The manual explains which beta is in the Store, how to check a receive after interruption and what Orca could read on each desktop. The Wayland screen reader problem remains open.

## 0.2.0-beta.4 · 25 December 2026 · Snap Store beta, revision 2

The Snap requests `desktop-legacy` so Qt can use the accessibility bus on X11 and XWayland. The X11 launcher now also uses the packaged Compose tables and the IBus portal when appropriate. The default Wayland platform selection and transfer settings are unchanged.

## 0.2.0-beta.3 · 20 December 2026 · Ubuntu public beta candidate

48Link is Jan Olsen’s private project. The About dialog, manual and package metadata now reflect that ownership.

48Link lets you browse an HP 48GX from your PC, transfer files with Kermit,
edit User RPL programs and back up objects in the current calculator directory.

### First steps

1. Select **Offline Demo** to try the two file panes without a calculator.
2. Connect the HP 48GX serial cable and a compatible adapter. On the calculator,
   select **Wire**, **Kermit** and **9600 baud**, then choose **Start Server**.
3. In 48Link, choose **Physical Calculator**, select the adapter and click
   **Connect**. If the app requests serial access, check the adapter details
   before authorising the connection. Click **Connect** again when ready.
4. Check that the object list matches the directory you expected. Use
   **Disconnect** when you are finished.

The strict amd64 Snap includes C-Kermit, the offline manual and the Saturnus
GX engine. To use the emulator, supply your own lawfully obtained HP 48GX
revision R ROM. Restore a backup to its original target. For an emulator,
select the matching profile. A backup covers objects in the current listing.

### Known issue on the HP 48GX

Refresh may trigger a beep and **Bad Packet Block Check**. Wait for the
**Activity Log** to report the result. If it says **Directory refreshed
successfully** and the list looks correct, you can continue. If the read
fails, you cancel it or the list looks out of date, reconnect and refresh
before transferring files. For a warning during a transfer, backup or restore,
verify that operation separately. A directory read cannot verify file contents.
Check the destination before repeating a write.

### Reporting a problem

When reporting a problem, include the 48Link version, Ubuntu version, action
and result in the Activity Log. Remove personal information. Please leave out
calculator ROMs, program contents and backup files.

## 0.2.0-beta.2 · 16 December 2026

In compact windows, the emulator setup, start and stop buttons now stack vertically so they remain accessible with wider fonts.

Refresh reports its result and elapsed time in the Activity Log. A failed or cancelled read retains the previous directory with a stale warning. Transfer controls that depend on a current listing stay disabled until a fresh read succeeds. Optional Kermit tracing remains off by default.

## 0.2.0-dev · Development history

- Tested the installed 48L-021B Snap under strict confinement on Ubuntu 26.04.1. Added five live confinement regressions. Wayland startup and icon, offline tools, LCD and keyboard, private transport primitives, profile restart and Offline Demo ZIP restoration passed. AppArmor denied C-Kermit's serial lock, blocking emulator transfer workflows. Forced XCB startup also aborted. The internal test record is 48L-021C.
- Bundled the GX-specific Saturnus v0.12.1 engine in the local strict amd64 Snap. The calculator, transfers and firmware tests select a digest-verified executable and use Snap-owned profiles. The matching editable engine source, dependency notices, reconstruction instructions and patch accompany the local build.
- Recorded the direct MIT grant for the original Saturnus private-control changes. Added the exact upstream patch inputs to the application source kit and reviewed the existing binary’s embedded data and build paths for Snap redistribution.
- Prepared the first strict local amd64 Snap with its own data directories, Python/Qt runtime, offline manual and C-Kermit. Its package excludes emulator binaries and firmware. See the [local Snap guide](SNAP.md).
- Documented GPL-3.0-only for project contributions and preserved the separate licences of third-party components. The About dialog and packages identify the owner and where to find the notices. Distribution is free of charge and donations are voluntary.
- Prepared the local release candidate for licensing review. Replaced the legacy backup fixture with independently generated format tests, revised reference wording and documentation screenshots, and packaged the original Saturnus notices.
- Added **Help → Support Development** and **Help → About 48Link**. All features are free. The donation button opens a maintainer-configured page in the default browser and is disabled in this build.
- Added **Help → User Manual**, a searchable offline English guide with 20 chapters, application screenshots and revision R programming examples. The reader supports chapter links, reading history, text sizing, desktop themes and localized editions. The source archive and Debian package include the guide.
- Added a User RPL Test Manager with named JSON suites, per-case cold starts on revision R, numeric tolerances, expected errors, execution deadlines and cancellation. The editor displays measured stack results and exports JSON and CSV reports. Six example suites exercise arithmetic, the mean, Pythagoras, local variables, branches and loops.
- Added the offline HP48GX User RPL Command Browser, F1 help and command completion. Entries include stack diagrams, manual page references and examples that can be inserted into the active tab. Firmware-tested examples carry an individual revision R badge.
- Added optional light and dark syntax highlighting to every User RPL editor tab. It distinguishes GX commands, control structures, local declarations and data, including native glyphs and HP ASCII transfer spellings.
- Added a tabbed User RPL editor with line numbers, structural indentation and delimiter matching, Find and Replace, a symbol toolbar, adjustable type size and HP ASCII byte counts. Save updates the active file and Save As creates a separate copy. Send and Run work on the active draft. Seven starter programs cover arithmetic, variables and control structures.
- Added optional binary and User RPL read-back verification, read-only inspection after interrupted uploads, and approved cleanup of recorded emulator run objects. Backups now undergo manifest and payload verification before publication. A restore preview supports selection, collision checks, target isolation and per-object verification.
- Added **Run in Emulator** to the User RPL editor and an **Emulator** menu. Unsaved drafts run on HP48GX firmware using the existing stack or additional numeric operands, with live readiness checks before transfer and execution.
- Integrated the private Saturnus engine with a dockable HP48GX calculator. The panel provides live integer-scaled LCD frames, all 49 keys, computer-keyboard input, and a return to the same calculator stack after Kermit FINISH. Existing setups can continue using the stock transfer-only engine.
- Added a separate Linux Saturnus trial build, reproducible patch and test client for private LCD reads, physical key events and status over an inherited Unix socket pair alongside the existing Kermit PTY.
- Documented the Saturnus v0.12.1 control transport limitation for the proposed embedded calculator panel.
- Added HP48GX Emulator alongside Offline Demo and Physical Calculator. The
  new setup and session controls validate a user-supplied revision R ROM,
  manage a private Saturnus v0.12.1 process and save calculator memory in a
  locked profile on orderly shutdown. The existing Kermit workflows support
  ASC and BIN transfers. Emulator backups have a separate location and manifest
  identification.
- Recognize half-byte free-memory counts in GX directory replies. Added a
  standalone Saturnus transfer harness for private PTYs and documented the
  calculator translation mode and C-Kermit packet setting used in the trial.
- Fixed parsing of HP 48GX Kermit directory headers that include a trailing
  free-memory count. Send and Backup can use these listings while still
  rejecting unknown rows. Added regression coverage using recorded GX listings.
- Made English the default for the interface, User RPL editor, guides, activity
  log and diagnostic. Added Qt translation catalog support and tests for
  language selection. The diagnostic now accepts `--check` and retains
  `--sjekk` for existing scripts.
- Translated the README, test plan and desktop description into English.
- Added the official calculator-and-transfer icon to the desktop launcher and
  application window. The Debian package includes scalable artwork and six PNG
  sizes from 32 to 512 pixels. The 512-pixel PNG is also ready for Snap Store use.
- Renamed GXLink to **48Link** with the subtitle **Calculator Development Studio**.
  The package and executable are named `48link`. The Debian prerelease version is
  `0.2.0~dev`.
- Created the development workspace at `~/48Link` from the verified GXLink 0.1.0
  source archive. The new launcher, desktop entry, icon and Qt settings have their
  own names so both applications can coexist.
- 48Link seeds its own sample programs in `$XDG_DATA_HOME/48link/programs`,
  defaulting to `~/.local/share/48link/programs`. Existing files in `~/GXLink`
  and the original installation and release artifacts are preserved.
- Kept the original User RPL samples and transfer workflows.
  The ZIP manifest retains its `GXLink 1` format identifier for compatibility.
- Targets are Ubuntu 24.04 LTS and 26.04 LTS. Snap Store distribution is
  planned. 48Link is free to use.

## 0.1.0 — GXLink (13 December 2026)

- First local Ubuntu release with two file panes, an offline transfer demo, an
  RPL editor and three sample programs. C-Kermit jobs list, send and receive HP 48
  objects. ZIP backups cover the active calculator directory and include a
  SHA-256 manifest.
- Baseline verification on Ubuntu 26.04.1 LTS passed all 20 automated tests and
  the C-Kermit virtual-port diagnostic. End-to-end transfers with a physical
  HP 48GX remain to be verified.
- The original source ZIP and Debian package were verified against the installed
  application. The source ZIP has SHA-256 digest
  `7f66c5431046cad868c038bfdf6a64ff2eceddb2b4b7af68755c34cfcf53feb4`.
