# User RPL syntax highlighting · 48L-015

48Link 0.2.0-dev colors User RPL as you edit. **View → Syntax Highlighting**
controls the feature for all tabs. The default is on. The editor remembers
the setting between sessions.

## Syntax and sources

| Source form | Editor behavior |
| --- | --- |
| Program and control words | Program delimiters, conditionals and loops have distinct styles. A nested program retains its own delimiters. |
| Commands | Exact, case-sensitive spellings distinguish arithmetic, stack, flag, directory, I/O and object operations. A longer name containing a command stays in the normal text color. A leading numeric object can adjoin a command, as in `1DUP`. A named tag such as `:DUP:` has its own style. |
| Local declarations | The names following the local-variable arrow and the counter following FOR receive the declaration style. References to user variables retain the ordinary text color. |
| Numbers and operators | The lexer recognizes signed and scientific reals, GX based integers, rectangular complex literals and known operators. The transfer header’s fraction mark controls the decimal and complex separator conventions. |
| Quotes and comments | Strings and single-quoted objects retain their context across lines. Command names in strings and quoted identifiers remain literal. An at-sign starts a comment in program text, ending at the next at-sign or line break. |
| Transfer spellings | The highlighter reads the translation mode from the HP header. In T(3), native glyphs, valid mnemonic escapes and three-digit character codes can denote the same token. A dotted underline marks valid escapes outside comments. The display retains the original spelling. |

The 48L-015 catalog in `rpl_commands.py` contained 147 documented spellings. The [48L-016 command reference](COMMAND-REFERENCE.md) extends that vocabulary and supplies the current editor lookup.
It exposes immutable command records and an exact native lookup. Every spelling
was also found in the pinned Saturnus GX command table. Library commands and
other identifiers outside this catalog retain the ordinary text color. The
firmware determines whether a program compiles and what its commands do.
[HP variable-name rules, p. 5-5](https://www.hp.com/ctg/Manual/c00442262.pdf#page=63) ·
[HP operation index, appendix G](https://www.hp.com/ctg/Manual/c00442262.pdf#page=481) ·
[Saturnus v0.12.1 GX command table](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-cli/data/commands/48gx.json)

The lexical rules for comments and local declarations follow HP’s programming
reference. The character lookup follows the G-series ASCII translation table.
A headerless editor draft uses the existing T(3) transfer default. Quoted
algebraic expressions are presented as quoted regions. Detailed expression
analysis and the user-facing command reference remain outside this task.
[HP Advanced User’s Reference, chapter 1](https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page=34) ·
[HP transfer translation table, p. 27-16](https://www.hp.com/ctg/Manual/c00442262.pdf#page=384)

## Desktop and performance checks

Each program tab owns a Qt QSyntaxHighlighter on its QTextDocument. It applies
text layout formats and carries the current literal, declaration and transfer
modes to the next text block. Ordinary edits recolor the changed block. An edit
that opens or closes a multiline string also updates the affected following
blocks. Structural matching, the gutter and the transfer encoder continue to
use the original editor text.

- Turning highlighting off and back on preserved the source, encoded bytes,
  cursor, selection, undo and redo history, and modified status. Tests exercised
  existing and newly opened tabs, independent multiline states, and a persisted
  disabled preference.
- Switching the app palette on open tabs updated the syntax colors. Across all
  18 foreground styles, the minimum measured contrast ratio was 6.21:1 on the
  light editor background and 6.67:1 on the dark background.
- A 262,115-byte fixture contained 7,947 Qt text blocks. Five single-line edits
  each recolored one block. Their median processing and event-dispatch time was
  7.5 ms on this machine. A stress fixture with the same byte count and a single
  dense program-body line took 205.4 ms per edit at the median.
- For a physical line longer than 16,384 characters, rendering stops at the
  first 1,024 semantic spans or 1,024 escape spans when either budget is
  exhausted. The remainder uses the normal text color. The scanner still reads
  the whole line, so literal and declaration state is correct on the next line.
  A long, sparsely formatted line can be colored in full.

[Light desktop screenshot](docs/screenshots/rpl-syntax-light.png) ·
[Dark desktop screenshot](docs/screenshots/rpl-syntax-dark.png) ·
[Per-category contrast, timings and test counts](docs/verification/48l-015/editor.json)

## Revision R firmware

The trial opened eight independent editor drafts, compared transfer bytes
before and after toggling coloring, then sent those bytes through Kermit to a
disposable Saturnus v0.12.1 HP48GX revision R profile. The calculator reported
a **Program** object for each one. The trial retrieved each program, ran it, and
compared the native LCD stack pixels to a separate stock Saturnus session keyed
with the expected values. A pre-existing stack value of 77 remained beneath
every result.

| Program | Distinction exercised | Observed level 1 |
| --- | --- | ---: |
| SLOC | Nested program, local declaration, IF/THEN/ELSE/END and SQ | 9 |
| SLOOP | FOR counter, paired keywords in a string, comment, quoted DUPPER and DROP | 16 |
| SFLAG | TRANSIO, flag queries, PATH and SIZE | 2 |
| SESC | Decimal-escaped program delimiters and square root, mnemonic greater-than-or-equal | 1 |
| SCASE | Lowercase local variable dup alongside the built-in DUP | 20 |
| SQUOTE | Doubled transfer backslash before a closing quote, and an at-sign inside a string | 8 |
| SNUM | Hexadecimal integer, B→R, complex number and scientific real | 5 |
| SBOUND | Number adjacent to a local name and a numeric object tagged DUP | 133 |

All source, read-back text, actual color categories, stack digests and
comparison outcomes are recorded in the measurements. The existing conservative
read-back comparer can report **verification unavailable** for token types it
does not compare. Firmware compilation and the independent LCD check established
the execution result in those cases. The trial used the private PTY and inherited
control socket pair. The scoped process trace recorded zero calls to `bind`
or `listen`. [Firmware measurements](docs/verification/48l-015/firmware.json)

## Regression suite and reproduction

On Ubuntu 26.04.1 LTS, the 207 baseline tests passed before implementation.
All 231 tests passed with local socket access after implementation, with zero
failures, errors or skips. The 24 new tests cover four catalog and escape
cases, 15 lexer and Qt-rendering cases and five editor integration cases.
Physical hardware and Ubuntu 24.04 were outside the verification environment.

The local build includes both new modules, the regression tests, screenshots
and the firmware harness in the source ZIP. Opening the extracted Debian
editor exercised the syntax toggle and the installed module imports.

Run from the development workspace with a lawfully obtained revision R ROM,
the existing private Saturnus build, and the stock v0.12.1 reference binary.
Set TRIAL_DIR to an existing directory where the harness can create a
disposable profile.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B tools/saturnus/syntax_trial.py --rom "$GX_ROM" --engine "$GX_ENGINE" --stock "$GX_STOCK" --output-parent "$TRIAL_DIR"
/usr/bin/python3 -B build.py
```


## Changed files

| Area | Files |
| --- | --- |
| Editor | `rpl_commands.py`, `rpl_highlighter.py`, `rpl_editor.py`, `editor_workspace.py` |
| Tests and live trial | `test_rpl_commands.py`, `test_rpl_highlighter.py`, `test_syntax_ui.py`, `tools/saturnus/syntax_trial.py` |
| Packaging and translations | `build.py`, `translations/48link.ts` |
| Documentation | `README.md`, `PLAN.md`, `CHANGELOG.md`, `USER-RPL-EDITOR.md`, `RPL-HIGHLIGHTING.md` |
| Evidence | `docs/screenshots/rpl-syntax-light.png`, `docs/screenshots/rpl-syntax-dark.png`, `docs/verification/48l-015/editor.json`, `docs/verification/48l-015/firmware.json` |
