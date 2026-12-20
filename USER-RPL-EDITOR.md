# User RPL editor verification · 48L-014

**48Link 0.2.0-dev** was exercised on Ubuntu 26.04.1 LTS, with Python 3.14.4, PyQt5 5.15.11, Qt 5.15.18 and a
local Saturnus v0.12.1 running a user-supplied HP48GX revision R ROM. The
desktop trials and firmware trials used disposable directories and profiles.

## Editing and file safety

| Area | Behavior checked |
| --- | --- |
| Documents | Each tab has its own text, file path, undo history, cursor and modified flag. Opening a file already in the workspace selects its tab. A template creates a separate draft. |
| Local files | A first save creates a new file. Save on an existing document checks the last known file contents and uses atomic replacement. Save As checks for open-tab conflicts and confirms replacement of an existing destination. A failed save keeps the draft open. |
| Closing | Each modified tab offers Save, Discard and Cancel. Canceling a multi-tab close leaves the tabs available, including tabs previously marked for discard during that close. The same check applies when quitting 48Link with the editor hidden. |
| Source editing | The QPlainTextEdit gutter follows scrolling and font size. Enter indents structural blocks by two spaces. Placing the caret on a complete structural delimiter highlights its group, including intermediate keywords. Quoted text and comments are excluded from matching. |
| Navigation and revision | Literal Find and Replace works within the active tab, supports matching case, searches in either direction and wraps. Replace All is a single undoable edit. The standard Linux file, clipboard and undo shortcuts work alongside tab navigation and font controls. |
| Encoding and status | The status bar counts characters and encoded HP ASCII transfer bytes, including the header and trailing newline. Unsupported input shows that the transfer size is unavailable. Line and column start at one. |
| Transfer | Editor Send snapshots the current tab, asks for a destination name and uses the existing collision, directory and read-back checks. Run takes the active tab through the existing two live calculator readiness checks. Neither operation saves the draft to its local file. |

## Revision R template results

The harness took the sources from the template menu definitions, sent them by
Kermit and checked that the GX created **Program** objects. It read back each
program, executed it on the calculator and compared the native LCD stack
region against a separate stock Saturnus session in which the expected
numbers had been entered by key. Stack level 1 is shown below. A previously
entered 77 remained beneath each nonempty result.

| Template | Initial operands in entry order | Observed result |
| --- | --- | --- |
| Empty program | Existing 77 | Stack remained at 77 |
| Arithmetic calculation | 2, 4 | 3 |
| Local variables | 3, 4 | 12 |
| IF THEN ELSE END | 7, then a separate run with −1 | 1 and 0 respectively |
| FOR NEXT | None | 15 |
| WHILE REPEAT END | None | 3 |
| DO UNTIL END | None | 6 |

A separate program combined square root, comparison operators and pi and
returned 4. The trials used the inherited control socket pair and Kermit PTY.
The evidence includes the exact uploaded and returned T(3) bytes and the
expected stack for each execution. [Firmware measurements](docs/verification/48l-014/templates.json)

## Desktop Send and Run

With two program tabs open, the Qt desktop encoded the unsaved plain-angle draft
`<< 3 4 + >>` as HP ASCII T(3) and sent it as TABDEMO. GX read-back verified equivalent tokens after firmware
reformatting. A second send to that name was refused. After FINISH, **Run in
Emulator** executed the same draft through both live confirmations. The stack
region matched an independently keyed 7. Returning to the editor restored the
modified tab, and the original local file was byte-for-byte intact. The desktop
and template processes recorded zero calls to `bind` or `listen` in the scoped
Linux system-call traces. [Desktop measurements](docs/verification/48l-014/workspace.json)

## Screenshots

[Light theme with a matched DO, UNTIL and END group](docs/screenshots/rpl-editor-light.png) ·
[Dark theme with Find and Replace](docs/screenshots/rpl-editor-dark.png)

The screenshots are captures of the Qt editor on the local X11 desktop.
The light view shows a changed draft. The dark view shows an opened T(3)
transfer file with a matching identifier selected.

## Automated and packaging checks

The unchanged baseline passed all 164 tests before implementation. The full
suite passed all **207 tests**, with zero failures, errors or skips. The 43
new tests cover 21 tab, file and editing workflows, 12 text component and
structure cases, six desktop integration paths and four template and symbol
encoding cases.

The complete suite also passed from the extracted source archive. The
extracted Debian package started the editor in Offline Demo and exposed all
seven templates. The checks used temporary build artifacts and an isolated
Qt configuration. An additional run inside the restricted command sandbox
reported six failures and eight errors in the pre-existing private-controller
and session tests because socket operations were denied. Running the same
extracted suite with private socket and PTY access passed all 207 tests.

## Reproduce locally

Run the following commands in the development workspace with the system
Python. Set GX_ROM to your own revision R image, GX_ENGINE to the private
engine, GX_STOCK to the unmodified v0.12.1 executable and TRIAL_DIR to an
existing directory for disposable test data.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B tools/saturnus/editor_templates_trial.py --rom "$GX_ROM" --engine "$GX_ENGINE" --stock "$GX_STOCK" --output-parent "$TRIAL_DIR"
env -u GTK_PATH QT_QPA_PLATFORM=xcb /usr/bin/python3 -B tools/saturnus/editor_workspace_trial.py --rom "$GX_ROM" --engine "$GX_ENGINE" --stock "$GX_STOCK" --output-parent "$TRIAL_DIR"
/usr/bin/python3 -B build.py
```

## Scope and limitations

Delimiter matching and indentation assist with structure. The HP48GX firmware
checks program semantics. Text search is literal and applies to one tab at a
time. The existing 256 KiB transfer limit applies. Unsaved changes are
protected during normal tab and application closure. Physical serial hardware
and the Ubuntu 24.04 desktop remain to be verified. Later editor coloring and firmware checks are documented in the
[48L-015 verification report](RPL-HIGHLIGHTING.md).
