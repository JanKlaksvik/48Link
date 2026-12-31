# 48Link · Calculator Development Studio

**1.0.0** is a local build for transferring HP 48GX objects
and editing User RPL on Ubuntu 24.04 LTS and Ubuntu 26.04 LTS. It starts in
Offline Demo with an English interface. The [test plan](PLAN.md) lists the
hardware checks, and the [changelog](CHANGELOG.md) records release history.

48Link is a private project owned by Jan Olsen. Contact [Jan](mailto:janklaksvik@proton.me) for help or missing sources. He distributes 48Link free
of charge and licenses the project contributions he controls under the GNU General Public
License, version 3 only (GPL-3.0-only). The source archive and Debian package
include the license, its scope, third-party notices and information about
corresponding source. 48Link is not affiliated with or endorsed by HP.
[License](LICENSE) · [Copyright and scope](COPYRIGHT.md) · [Third-party notices](THIRD-PARTY-NOTICES.md) · [Corresponding source](CORRESPONDING-SOURCE.md)

Open **Help → User Manual** for the [offline user manual](manual/en/index.html).
For a first session, start with [Getting started](manual/en/03-getting-started.html)
to send and receive a sample in Offline Demo. Use the reader’s search to find a
topic across all 20 chapters. Enter opens the first result. **Previous chapter**
and **Next chapter** follow the contents, and **Back** returns to the passage you
left. The reader follows the application appearance and has its own text-size control.
Choose **Settings → Appearance** for **Dark** (the default), **Light** or **System**.
48Link remembers the selection.
The [verification report](USER-MANUAL.md) lists the evidence for the worked examples.

## Run from the development workspace

The launcher starts `link48.py` with the system Python (`/usr/bin/python3`).
The demo requires Python 3.10 or later and PyQt5. Cable transfers and the
serial port diagnostic also require C-Kermit. The optional emulator target uses the
locally installed Saturnus v0.12.1 CLI and a user-supplied ROM.

```sh
cd ~/48Link
./48link
```

48Link creates its sample programs in `~/.local/share/48link/programs`, or in
`$XDG_DATA_HOME/48link/programs` when `XDG_DATA_HOME` is set. **Choose Directory**
changes the PC directory. 48Link remembers your choice in its own Qt settings.
You can open an existing directory without moving your files.

## Snap on Ubuntu amd64

The [Snap Store](https://snapcraft.io/48link) offered `0.2.0-beta.4` revision 2 in `latest/beta` on 29 December 2026. Check `snap info 48link` before installing and `snap list 48link` afterwards. The local 1.0.0 build includes the keyboard fix. In this copy, Tab and Shift+Tab leave either file list and keep the selection. In Store revision 2, make the window narrow enough to stack the lists if focus cycles in a wide list.

**Screen readers.** The file lists use the headings **This PC** and **HP 48GX** as their accessible names. Use Tab or Shift+Tab to enter a list and the arrow keys to check the selected row. In the editor, search with Ctrl+F and press Enter. Listen for the line, column and surrounding text or “No matches”. Stop before sending or restoring if you cannot confirm the target, directory and direction. See [known limitations](manual/en/19-limitations.html#accessibility).


See the [release notes](CHANGELOG.md) and [HP 48GX Refresh guidance](manual/en/05-physical-calculator.html#refresh-warning). The strict Snap has its own user data and includes Python, PyQt5, Qt and C-Kermit. Use the [local Snap guide](SNAP.md) for build, sideload and diagnostic commands. The amd64 Snap includes the GX build of Saturnus v0.12.1. Select your own revision R ROM in Emulator Setup to use its LCD, keyboard, transfers and program testing. Physical transfers require an authorized serial-port slot.

## Install the local Debian package

Install the locally built package from the directory that contains it.

```sh
sudo apt install ./48link_1.0.0_all.deb
48link
```

The package includes the application, icons, documentation and a desktop entry.
APT can obtain the Python 3, PyQt5 and C-Kermit dependencies from Ubuntu with
the Universe repository enabled. Launch 48Link from the applications menu or
terminal as your regular user. To remove the package, run `sudo apt remove 48link`.
Your programs and backups remain in your data directory.

## Try the offline demo

1. On first launch, the PC pane shows the three User RPL examples created in the default directory, `DOBBEL.rpl`, `MIDDEL.rpl` and `PYTAG.rpl`.
2. Select `MIDDEL.rpl` in the PC pane, check **Offline Demo** and `{ HOME DEMO }`, then click **Send to Calculator**. Even in the demo the title says **Send to HP 48GX**. Confirm that the message says no data will go through the serial port. Use `MIDDEL` if free, or choose a fresh name. The calculator pane should list it.
3. Select the new object in the calculator pane and click **Receive to PC**. With the original file still present, the new copy receives a numbered filename. Use **Edit** to open a User RPL source file and **File → Save As…** to save a separate copy.
4. Click **Backup** to create a `DEMO_…zip` archive in the selected PC directory. Use **Open PC Directory** to find it.
5. Closing 48Link resets the simulated calculator objects. Files and backups created on the PC persist. The demo models file transfers and cannot execute User RPL programs.

## Use the HP48GX emulator

1. Select **HP48GX Emulator** and open **Emulator Setup**. Choose your own lawfully obtained HP48GX revision R ROM and a profile directory. The amd64 Snap supplies the interactive GX engine. Workspace and Debian users must select their separately built Saturnus executable. The ROM must be 524,288 bytes with SHA-256 `de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33`.
2. Use a new directory or reopen a profile created by 48Link. The proposed location is `$XDG_DATA_HOME/48link/emulators/saturnus/profiles/default`, normally under `~/.local/share`. Only one session can write a profile at a time. **Start Emulator** opens the calculator panel.
3. Click the calculator keys, or click the LCD to give the panel keyboard focus. Digits, arithmetic operators, Enter, Backspace and arrows map to their calculator keys. Escape presses ON. F1–F6 press soft keys A–F. F7 presses ALPHA, and F8/F9 press the left/right shift keys. A–Z press the matching physical key positions, so use the GX’s ALPHA mode to enter letters.
4. Choose **Auto fit**, **2×**, **3×** or **4×** for the native 131 × 64 LCD. Use the dock title bar to detach, dock or close the panel. **Calculator Panel** reopens it. Closing the dock leaves the emulator and calculator memory active.
5. To transfer, finish the current entry and return to the normal unshifted stack first. Choose **ASCII (ASC)** for User RPL or **Binary (BIN)** for objects and backups, then **Connect**. The panel displays the live GX screen and locks keyboard input while 48Link prepares or uses the Kermit server. **Disconnect** or **Return to calculator** sends FINISH. On the private engine this returns to the same stack in the same process. Reconnect to change format.
6. **Stop Emulator** saves memory. If the session reports an uncertain mode, inspect the LCD before using **Return to calculator**. For an interrupted file transfer, check the directory before retrying. Emulator backups use `emulator-backups/<profile-name-and-id>/EMU_…zip` beneath the selected PC directory. Each manifest identifies the profile. Physical backups retain the `GX_…zip` layout.

The optional stock v0.12.1 executable at `~/.local/opt/48link/saturnus/0.12.1/saturnus` provides transfers only. Previously saved setups retain that selection. On the stock engine, reconnecting after FINISH checkpoints and relaunches the GX to re-enter SERVER. Both engines use the private Kermit PTY. The interactive engine uses a separate inherited Unix socket pair for the display and keys. Workspace and Debian users supply their engine separately. The Snap includes its own GX engine. All installations require a lawfully obtained revision R ROM.

A forcibly closed application may leave its Saturnus child holding the profile lock or an uncommitted checkpoint needing recovery. See the [recovery instructions](EMULATOR-INTEGRATION.md) and [calculator panel verification](CALCULATOR-PANEL.md). The source workspace also includes the reproducible patch, build instructions and notices described in `SATURNUS-PRIVATE-CONTROL.md`.

## Edit User RPL programs

If the beginning of the program or search field is off screen on Wayland, maximise the editor with Super+Up. The [editor guide](manual/en/11-editor.html#files) explains how to save letters such as `æøå` in HP transfer notation.

Choose **New User RPL** or select a PC file and choose **Edit**. Each program
opens in its own tab. Opening the same path again returns to its current
draft. A dot on a tab marks unsaved edits. **Save** writes the active file.
**Save As** chooses a different path. If the file changed on disk while it
was open, use **Save As** to keep both versions. Closing a modified tab or
quitting 48Link offers **Save**, **Discard** and **Cancel**.

**Templates** opens a new tab with an example and a short description of its
stack inputs. Start with **Arithmetic calculation** and try the inputs 2 and 4.
The other entries cover an empty program, local variables, a conditional, a
counted loop and both forms of conditional loop. **Send to Calculator** sends
the current tab to the connected target with the usual name and verification
checks. **Run in Emulator** uses the current tab and the two live readiness
prompts. Both actions can use unsaved edits.

| Action | Linux shortcut |
| --- | --- |
| New, open, save, save as, close tab | Ctrl+N, Ctrl+O, Ctrl+S, Ctrl+Shift+S, Ctrl+W |
| Undo, redo | Ctrl+Z, Ctrl+Shift+Z |
| Cut, copy, paste, select all | Ctrl+X, Ctrl+C, Ctrl+V, Ctrl+A |
| Find, replace | Ctrl+F, Ctrl+H |
| Next tab, previous tab | Ctrl+Page Down, Ctrl+Page Up |
| Reset font size | Ctrl+0 |

Enter follows the indentation of the current User RPL structure. Place the
caret on a delimiter or control keyword to see its matching group. Strings
and comments keep their literal text. The symbol toolbar inserts program
delimiters, a local-variable arrow, square root, comparison signs and pi.
The status bar reports the caret position, character count, HP ASCII transfer
size and save state. A glyph can occupy several bytes in a transfer file.

### Syntax highlighting

**View → Syntax Highlighting** switches coloring for all open and future tabs.
It starts enabled and remembers your preference. Put the caret on a structural
delimiter to see its matching group, even when syntax coloring is off.

The editor colors recognized GX commands by category and distinguishes numbers,
operators, strings, quotes, comments and local declarations. For example, in
`« 4 → dup « dup DUP SQ + » »`, lowercase `dup` names a local variable and
uppercase `DUP` is the stack command. Unknown names retain the ordinary text
color. In HP ASCII source a dotted underline identifies a transfer escape,
such as `\v/` for square root. Coloring leaves the file and transfer bytes
intact. The calculator checks the program when it compiles and executes it.
On a line longer than 16,384 characters, text beyond the formatting budget
uses the normal editor color. Following lines still receive the correct context.

[Syntax highlighting verification and screenshots](RPL-HIGHLIGHTING.md)

The [editor verification report](USER-RPL-EDITOR.md) gives firmware inputs
and results for each template and shows both desktop themes.

### Offline command reference

Choose **Reference → Command Browser** in the editor to search for a spelling, a full name or a descriptive term. Narrow the results by category. Each entry gives the HP manual page, argument and result types, related commands and a practical example. Read a stack row from left to right, ending at level 1.

Press **F1** on a command in the active tab to open its entry. Press **Ctrl+Space** at the end of a command prefix to request completions. Calculator names are case-sensitive. You can continue typing a user-defined name. The browser can insert either the command or its example into the current draft. Native glyphs and HP ASCII spellings are supported.

The badge on an example refers to execution of that exact source on HP48GX revision R. Other examples are labeled unverified. Reference lookup works offline, including with syntax coloring disabled. [Coverage, sources, screenshots and verification](COMMAND-REFERENCE.md) · [ASCII read-back findings](ASCII-READBACK-INVESTIGATION.md).

## Test a User RPL program

Open a program in the editor and choose **Tests → Test Manager**. Name the suite and add a case. Enter stack values from the deepest level to level 1. Leave a stack field blank for an empty stack. A case can expect either a complete numeric stack or an exact calculator error message.

Choose **Run selected** or **Run all**. Test Manager snapshots the tab, including unsaved edits, and cold-boots a separate revision R calculator for each case. Choose the verified private Saturnus executable and your own ROM in **Test engine** if the main window has no private engine configured. The active calculator can remain in another session.

**Save suite** writes portable JSON. To try the examples, open [AVERAGE.rpl](examples/rpl-tests/AVERAGE.rpl), then load [AVERAGE.json](examples/rpl-tests/AVERAGE.json) from its Test Manager. **Export report** saves observed values, deviations, timings and verdicts as JSON or CSV. In the Debian package the examples are under `/usr/share/doc/48link/examples/rpl-tests/`. [Suite format, firmware evidence and screenshots](AUTOMATED-RPL-TESTS.md).

## Run a User RPL draft

Start the interactive HP48GX from the **Emulator** menu. In the User RPL
editor choose **Run in Emulator**, or choose **Emulator → Run Program** for the
open draft. You can run edits before saving. The editor keeps the open file
and the draft separate. **Return to Editor** above the activity log reopens the same unsaved draft after the run.

Choose **Use existing stack** to supply the operands already on the GX, or
enter numeric operands in stack order. Entering 2 followed by 4 puts 4 at
level 1. The run adds these numbers above the current stack. Your program
then operates on that stack with its normal HP48 semantics.

The run uses the same GX ASCII settings as file transfers (`3 TRANSIO`,
`-35 CF`). This can update `IOPAR` and leaves ASCII selected on the calculator.

Inspect the live LCD at both readiness prompts, before transfer and again
before execution. Confirm only when the normal stack is visible, with no
unfinished entry, editor, menu dialog, ALPHA or shift mode active. If the LCD
shows something else, cancel and return the calculator to the stack yourself.

| Program | User RPL draft | Inputs in entry order | Result |
| --- | --- | --- | --- |
| Average | `<< + 2 / >>` | 2, 4 | 3 |
| Double | `<< 2 * >>` | 5 | 10 |
| Pythagoras | `« SQ SWAP SQ + √ »` | 3, 4 | 5 |

Use the GX square-root character **√** or its HP ASCII T(3) spelling
`\v/`. The word `sqrt` can name a user object. The integrated LCD displays
the result from the firmware. See the [editor execution report](EDITOR-EXECUTION.md)
for safeguards, recovery and verification.

## Check the serial port

Run `./48link --check` from the workspace, or `48link --check` after package
installation. The earlier `--sjekk` option remains available for scripts that use it.
The diagnostic checks whether C-Kermit accepts the settings on a virtual serial
port. A cable and a physical calculator are required to verify an actual transfer.
Record any error message.

Connect the HP four-pin serial cable through a USB-to-RS-232 adapter. The
following commands show the available USB serial devices and your account's groups.

```sh
ls -l /dev/ttyUSB* /dev/ttyACM*
id -nG
```

An adapter normally matches only one of these device patterns. If its serial
port belongs to the `dialout` group and your account lacks access, run
`sudo usermod -aG dialout "$USER"` on your PC, then log out completely and log
in again. Use group access for the serial port. Avoid changing permissions
across `/dev` or running 48Link as root.

For the strict Snap, the selected adapter must also have a matching serial-port
slot connected to the installed instance. The connection dialog can copy a
command for the host terminal. The manual explains how to match the selected
port to its slot and distinguish a busy port from a calculator timeout.
[Physical connection guide](manual/en/05-physical-calculator.html) ·
[Troubleshooting](manual/en/17-troubleshooting.html#serial)

## First transfer with an HP 48GX

Use a dedicated test directory, a calculator with adequate battery power and a
small disposable variable. Back up important data using a known method first.

1. On the calculator, press right shift + **1** (I/O) and open **Transfer**. Select **Wire**, **Kermit**, **9600**, parity **None** and checksum **3**. Turn **OVRW** off. Set **FMT** to **BIN** for binary objects and backups, or **ASC** for User RPL source. Return to I/O and select **Start Server** or execute `SERVER`.
2. Select **Physical Calculator** and plug the adapter into the PC. The list updates as devices appear or disappear. USB and ACM ports appear before legacy serial ports. Choose the adapter or type its full device path. **Scan** refreshes the list immediately. Click **Connect**. 48Link remembers the port after a successful directory listing. The first request is `REMOTE DIRECTORY`. Compare the listing with `VAR` on the calculator. Unrecognized rows block sending and backup.
3. Select a small object and click **Receive to PC**. In **BIN** mode, the file should begin with `HPHP48-`. 48Link rejects unrecognized formats. If a transfer fails, record the message and press **ON** on the calculator to stop the Kermit server before restarting it. To change **FMT**, disconnect, change the setting, restart the server and reconnect.
4. In **ASC** mode, send `MIDDEL.rpl` under the unused name `MIDDEL`. Disconnect. On an empty stack, enter **2 ENTER 4** and run `MIDDEL`. The result should be **3**. If you receive a string, check that **FMT** was set to **ASC**.
5. To transfer the FEM48 library, extract its archive on the PC, select `libs/HP48G/FEM48.lib` and send it in **BIN** mode. **Install Library…** opens instructions for installing in port 0 on the calculator. Follow the library manual for the installation itself. 48Link transfers files and leaves execution and library installation to the calculator. A physical ROM card requires a separate compatible program file for transfer. [FEM48 library archive](https://www.hpcalc.org/details/4515)

## Verify an upload or recover an interrupted transfer

After a cancelled receive, wait for the final **Activity Log** message. Check the exact filename, including any numeric suffix, in **This PC**. Open the new source or compare the binary with a trusted original. An older file with the requested name proves nothing about this attempt. Keep both copies until you have checked the result.


Enable **Transfers → Verify uploads by read-back** before sending. The default
is off. Each Send still checks for collisions and looks up the destination
name after the transfer. The activity log distinguishes four outcomes.

| Outcome | What 48Link established |
| --- | --- |
| Transfer completed | Kermit acknowledged the upload. Read-back was not requested. |
| Transfer verified | A separate GET matched the original binary bytes or equivalent User RPL tokens. |
| Verification failed | A complete listing lacked the exact destination name, or the returned data differed. |
| Completed send with a binary reply to an ASCII program | The calculator acknowledged the send. Check the object on the calculator before sending again. The binary reply cannot verify the original text. |
| Verification unavailable | The read-back could not be interpreted, the directory changed, or communication stopped before a comparison was possible. |

Binary verification compares length, SHA-256 and every byte. For supported
HP ASCII T(3) programs the comparison allows firmware line wrapping, comments
and numeric formatting such as `2` and `2.`. Text inside strings and the case
of identifiers matter. Use BIN for an exact copy of an object whose ASCII
representation cannot be compared reliably.

If the upload acknowledgment is lost, 48Link reports an **unknown upload
outcome**. Reconnect to the same calculator, directory and transfer mode, then
choose **Transfers → Inspect a previous upload**. This reads the object back
against the original snapshot held in this 48Link window. Leave the window
open while recovering. A serial port identifies the connection, so check that
the same physical calculator is attached. A missing object or a mismatch calls
for inspection before deciding whether to send under a new name.

## Verify and restore a backup

Choose **Transfers → Verify backup archive…** to check a ZIP without connecting
a calculator. **Transfers → Restore backup…** opens a preview for the connected
target and directory. On a calculator, use BIN. Existing objects, names
differing only by case, and reserved names cannot be selected. Check the
objects you want, review the source and destination, and confirm. Each restored
object must pass a read-back before the next upload begins. A failure stops
the restore and identifies verified and unattempted objects. The verified
objects stay in place.

Original GXLink 1 and 48Link archives are supported. Demo, physical and
emulator backups have separate restore targets. An emulator archive also
requires its recorded profile. The archive checks cover member names, ZIP
CRCs, manifest sizes, formats and SHA-256 digests. These digests detect
corruption. They do not authenticate the author of the archive.

## Recover temporary editor-run objects

Reconnect the private emulator in ASC mode, return to the affected directory
and choose **Transfers → Review temporary run objects**. The preview uses the
profile's recovery records. A name beginning with `LR` alone is insufficient
evidence of ownership. Select one matching object, confirm its name and
directory, and follow the two live calculator readiness prompts. The cleanup
compares the selected object again inside the GX before removal. Leave
changed, unrecognized and unverifiable objects for manual inspection. Runs from versions before the journal also require manual identification.

## Transfer and backup limits

- A physical HP 48GX binary round trip was verified with an FT232R adapter on Ubuntu. For your own connection, start by reading the directory. Keep the same calculator directory open during a transfer. After an interruption, check `VAR` before retrying because the calculator may already have received the object.
- Each operation opens its own serial port session. **Connected** means 48Link successfully read a directory listing. Click **Refresh** to read it again. **Disconnect** sends `FINISH` to the Kermit server. After an unexpected physical disconnection, press **ON** on the calculator. For the emulator, reconnect and inspect the directory before retrying a transfer.
- The PC pane lists supported program file extensions and files without an extension. ZIP archives can be viewed with **Open PC Directory**. File contents determine the transfer format.
- Each file may contain up to 256 KiB. 48Link checks for ASCII source with a `%%HP:` header or an HP 48 binary object header. These checks only identify the format. Use files from sources you trust. The User RPL editor encodes its toolbar symbols as HP ASCII T(3) escapes. Use the calculator’s T(3) notation for other special characters.
- Object names may contain 1–31 ASCII characters. Start with a letter, then use letters, digits or underscores. Choose an unused name and avoid system and command names.
- A backup from a physical calculator requires **BIN** mode. The unencrypted ZIP contains the objects in the current directory listing and a `manifest.json` with SHA-256 digests. It excludes the stack, memory cards and the contents of subdirectories. Use the restore preview to select and verify individual objects.

## Development and tests

In the extracted `48Link` directory, use the system Python 3 interpreter. Install the test dependencies, including C-Kermit, GNU patch and dpkg-deb. Use a private working directory, a standard build umask such as `022` and a system that permits local Unix socket pairs. The tests use temporary directories and virtual serial ports. If your ZIP utility discarded
executable permissions, run `chmod +x 48link fake_peer.py link48.py snap/local/launch` before testing.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest -v
out="$(mktemp -d)" && /usr/bin/python3 build.py --source-dir "$out"
```

The unittest command covers the application suite. Installed Snap checks run separately in a disposable test installation. The [Snap build guide](SNAP.md) explains how to prepare a local candidate and its source.

On GNOME Wayland with Qt 5.15.18 and IBus, a bare `QApplication` can print
`QSocketNotifier: Can only be used with threads started with QThread` during
startup. The IBus plugin creates a file watcher before Qt finishes installing
the main thread's event dispatcher. This happens before 48Link starts a worker.

The [transfer integrity and recovery report](TRANSFER-RECOVERY.md) records the 48L-013 trials.

The [emulator integration report](EMULATOR-INTEGRATION.md) records live GUI transfers, screenshots and the command for testing with a disposable profile.

The source-only command above places the ZIP in a new empty directory outside the tree. Use `echo "$out"` to see the location. A default `/usr/bin/python3 build.py` also creates the Debian package in the parent directory. Keep `link48_version.py`, the Snap recipe, Debian metadata and current release documentation in sync.

## Voluntary development support

48Link is free to use. Every feature is available without payment.
**Help → Support Development** explains how voluntary donations support
continued development, maintenance, testing and documentation. The dialog
works offline. **Open Donation Page** opens the configured destination in
the default browser when the user chooses it.

The publisher has yet to select a provider. The local build ships with an empty
`donation_url` in `support.json`, so the button is disabled. To enable it in a build, a maintainer sets that field to
the project's approved HTTPS donation page before packaging. For a future
Snap build, `/usr/bin/python3 build.py --snap-donation` prints the optional
metadata field when configured. See the [support verification report](SUPPORT-DEVELOPMENT.md).

## Interface translations

English is the default for the interface and the diagnostic, including on
desktops configured for another language. The source ZIP includes the English
message template at `translations/48link.ts`. The application uses compiled
Qt Linguist catalogs (`.qm`) for other languages. Keep calculator object names,
commands, file formats and placeholders such as `{name}` intact when translating.

For example, create or update a French catalog in the workspace with the Qt 6
Linguist tools. Use an `lupdate` version that supports Python source files.

```sh
lupdate -source-language en -target-language fr link48.py dialogs.py core.py transport.py diagnose.py emulator.py emulator_setup.py calculator_panel.py private_session.py run_source.py program_runner.py integrity.py recovery.py restoration.py transfer_dialogs.py rpl_editor.py editor_workspace.py editor_templates.py rpl_highlighter.py rpl_commands.py command_browser.py firmware_test.py rpl_test_manager.py rpl_test_runner.py rpl_test_suite.py manual_viewer.py support.py -ts translations/48link_fr.ts
```

After translating the messages in Qt Linguist, compile the catalog and start
48Link with French selected for that session.

```sh
lrelease translations/48link_fr.ts
LINK48_LANGUAGE=fr ./48link
```

The same selection applies to `./48link --check`. An unavailable catalog falls
back to English. The Debian build installs compiled `translations/48link_*.qm`
catalogs, and the source ZIP includes the translation sources.

## Technical references

- [Ubuntu C-Kermit package](https://packages.ubuntu.com/noble/ckermit)
- [Using C-Kermit with the HP 48](https://www.kermitproject.org/hp48filetransfer.html)
- [HP 48 Kermit commands](https://www.kermitproject.org/faq-c-h48.html)
- [HP 48G Series User’s Guide, chapter 27](https://www.hp.com/ctg/Manual/c00442262.pdf#page=376)
- [HP 48 Handbook, Kermit directory listing](https://literature.hpcalc.org/books/hp48-handbook-ed1.pdf#page=41)
- [Installing HP 48 libraries](https://www.hpcalc.org/install.php)
