# HP48GX User RPL command reference · 48L-016

48Link 0.2.0-dev includes an offline reference for **212 documented commands and syntax elements**. It covers all 147 spellings recognized in 48L-015 and adds 65. The catalog contains 337 representative stack signatures and 212 original examples. Ninety-eight entries have multiple signatures. Fifteen examples were executed on HP48GX revision R. The other 197 carry the **Unverified example** label.

## Using the reference

Choose **Reference → Command Browser** from the editor. Search by full name, description, glyph or HP ASCII spelling, and filter by category. The stack diagrams list operands from the deepest affected level to level 1. Each row describes an argument form. For example, DET accepts real and complex square matrices. The entry links to INV and TRACE and gives the printed manual locator.

**F1** on a command or a whole-token selection opens its entry. Strings, comments, quoted objects, tags and local declarations retain their lexical meaning. **Ctrl+Space** asks for completions at the end of a prefix. Type to narrow the list, press Enter or Tab to accept, or Escape to dismiss. Matching respects case, the active tab and the HP ASCII translation mode.

**Insert command** and **Insert example** edit the active draft. Choose native or transfer notation explicitly, or let the browser follow the draft. One undo reverses an insertion. Operation-specific notes describe prerequisites such as angle mode, a statistics matrix, a scratch directory or a Kermit peer. Run, Send and read-back retain their separate confirmation and verification workflows.

[Command Browser, showing a firmware-tested determinant](docs/screenshots/command-browser.png) · [Keyboard completion in the dark editor](docs/screenshots/command-completion.png)

## Coverage

| Category | Entries | Category | Entries |
| --- | ---: | --- | ---: |
| Arithmetic | 22 | Directories | 8 |
| Mathematics | 13 | Lists | 10 |
| Trigonometry | 14 | Arrays and matrices | 10 |
| Stack manipulation | 14 | Strings | 7 |
| Programming | 11 | Statistics | 7 |
| Conditional structures | 19 | Units | 4 |
| Loops | 8 | Input/output | 26 |
| Flags | 8 | Graphics | 12 |
| Variables | 7 | System commands | 12 |

The catalog counts each canonical spelling once, including structural elements such as THEN and the closing program delimiter. The same record supplies native and encoded spellings to the editor. All 212 names also occur in the pinned Saturnus GX name table. HP’s published User RPL reference determines inclusion. Commands supplied by user libraries and the rest of the documented command set remain outside this edition. Individual stack rows describe selected documented argument combinations.

## Sources and licensing

The primary reference is Hewlett-Packard's *HP 48G Series Advanced User’s Reference Manual*, fourth edition, December 1994, part 00048-90136. Each JSON record cites the printed chapter and page. Chapter 1 covers programming structures. Chapter 3 supplies command names, argument types, stack order and operational conditions. The cited 766-page scan has printed page 1-1 at PDF page 25 and page 3-1 at PDF page 165. [Bibliographic record](https://literature.hpcalc.org/items/370) · [Chapter 3](https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page=165).

The HP 48G Series User’s Guide gives the operation index and character-to-ASCII translation table. These identify native characters and calculator transfer spellings, including the distinction between translation modes. [Operation index](https://www.hp.com/ctg/Manual/c00442262.pdf#page=481) · [Transfer character table](https://www.hp.com/ctg/Manual/c00442262.pdf#page=384).

The Saturnus v0.12.1 table provided an independent spelling check. The shipped JSON contains original English explanations, newly written examples, factual command names, typed stack descriptions and page locators. The live trial generated the separate firmware evidence. No manual pages, scanned images, HP ROM or Saturnus command table are included. HP’s manual carries its 1993 copyright notice. Jan Olsen licenses the project contributions he controls under GPL-3.0-only. See the [copyright and license scope](COPYRIGHT.md). [Manual notice](https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page=4) · [Saturnus spelling table](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-cli/data/commands/48gx.json) · [Saturnus license](https://github.com/ractive/saturnus/blob/v0.12.1/LICENSE) · [48Link development plan](PLAN.md).

### 48L-020A wording and provenance review

The review checked all 212 cards against their printed page locators and the
tagged Saturnus GX spelling list. Twenty-six descriptions and two example
notes were reworded. All 337 stack signatures, 212 User RPL example programs,
and 15 recorded firmware evidence identities were preserved. The six-token
text screen found a single shared sequence in the final cards: six numerical
coordinates in the CROSS example. The local release dossier contains the
per-command ledger at `compliance/48l-020a/COMMAND-CARDS.tsv`.

## Verification

| Check | Result |
| --- | --- |
| Original suite | All 231 baseline tests passed with local socket access. |
| Final suite | All 253 automated tests passed, including the 231 baseline tests and 22 new regressions. Zero failures, errors or skips. The extracted source archive also passed the full suite. |
| Packaging | The local Debian build and source ZIP include the reference data, examples, reports and screenshots. Verified the 137 source archive members against workspace bytes and launched the extracted Debian application to open the tested DET entry. |
| Database | All 212 canonical spellings are unique, their categories cover all 18 requested groups, and every related-command link resolves. The application’s existing T(3) encoder accepts all 212 examples. |
| Actual firmware | All 15 selected examples compiled to Program objects, were read back, and produced the expected LCD stack on a disposable Saturnus v0.12.1 profile with the revision R ROM. |
| New example read-backs | The strict transfer comparator verified 12. It reported unavailable for DET (matrix syntax), UVAL (unit literal) and FS? (flag predicates). All three still passed their independent LCD execution checks. |
| Isolation | The trial used the private PTY and inherited control socket pair. The system-call trace across the process tree recorded zero bind and zero listen calls. |
| Desktop | The XCB editor displayed the light command browser and the dark completion popup. Accepting DUP by keyboard replaced the prefix in the active tab. |
| ASCII read-back investigation | Replayed all eight earlier observations. Four verified. Four retained their unavailable verdict. [Separate findings](ASCII-READBACK-INVESTIGATION.md). |

The trial kept 77 beneath each result. A separate stock-engine session keyed in 77 and the expected value to generate the reference stack pixels. After each calculation the private engine’s stack display matched the reference, and dropping the result restored the original sentinel display. The firmware badge is keyed to the canonical spelling and SHA-256 of that exact example’s source. A source change drops the badge until a fresh run supplies evidence.

| Tested entry | Result at level 1 | Tested entry | Result at level 1 |
| --- | ---: | --- | ---: |
| ABS | 17 | IF | 9 |
| DUP | 26 | FOR | 10 |
| DET | 6 | → | 14 |
| DOT | 11 | PATH | 1 |
| GET | 8 | FS? | 1 |
| NUM | 65 | TRANSIO | 12 |
| UVAL | 12 | MEM | 1 |
| √ | 7 | | |

See the [exact sources, transfer hashes, Kermit returns and LCD hashes](reference/firmware.json). A match records one execution and its observed stack. For example, the TRANSIO probe selected translation mode 3 and left 12 on the stack. The badge does not certify every mode, flag or argument combination. Physical hardware was outside this trial.

Run the suite from the workspace with local Unix socket access. To repeat the firmware trial, select the verified local revision R ROM and an existing directory for disposable profiles.

~~~sh
env -u GTK_PATH QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B tools/saturnus/reference_trial.py --rom "$GX_ROM" --output-parent "$TRIAL_DIR"
~~~

The trial checks the ROM and stock-engine hashes before starting. Its default engine paths match the 48L-011B1 installation. The printed output directory contains the fresh observations and private profile. The production database and source archive contain only the compact evidence.
