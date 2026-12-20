# 48L-018 · Offline user manual verification

48Link · Calculator Development Studio · 0.2.0-beta.3

Choose **Help → User Manual** in the main window. The [English contents](manual/en/index.html) also open directly from disk in a browser. Start with [Getting started](manual/en/03-getting-started.html) for a round trip in Offline Demo or [Introduction to User RPL](manual/en/10-user-rpl.html) for a first stack calculation.

## Reader and contents

The 20 chapters cover the desktop workflow, the physical and emulated targets, recovery, editor, reference, automated testing, worked programs and support. The contents and each chapter are standalone UTF-8 HTML with a shared CSS file. Search in the Qt reader covers headings, descriptions, body text and image alternatives. Search terms may occur in different places in a chapter. Selecting a result opens the matching section when one section contains all terms. Clearing the search restores the full contents.

Back and Forward restore reading history. Previous and Next follow chapter order even during a search. Text size ranges from 9 to 28 points. The reader uses Qt’s rich-text subset, a palette-aware stylesheet and images fitted to the reading pane. The standalone CSS follows the browser’s colour preference. The reader accepts local chapter links, its bundled stylesheet and image assets. Reading the guide needs neither JavaScript nor an internet connection.

## Verification

| Check | Result |
| --- | --- |
| Existing baseline | 301 tests passed in the unchanged workspace before integration. |
| Final suite | 313 passed, 0 failed, 0 skipped. The 301 existing tests and 12 new tests also passed when run from the extracted source ZIP. |
| Manual regression coverage | Seven Qt reader and Help tests. Five content, evidence and packaging tests. |
| Navigation | 21 English pages, 131 internal hyperlink occurrences and seven fragment references. Every destination exists. The contents lists all 20 chapters, and each neighbouring pair is linked in both directions. |
| Resources | All 21 pages reference the shared stylesheet. All eight illustrated steps have descriptive image alternatives and decodable local PNG files. |
| Desktop | Opened the reader through the running application's Help action. Inspected full-size light and dark screenshots. Checked chapter rendering at window widths of 670 and 1,060 pixels, search, heading jumps, history, image scaling and text-size changes. |
| Firmware examples | The six bundled test suites match the documented code after HP ASCII encoding. All nine recorded cases passed on revision R. The seventh program has a separate LCD measurement and an unavailable ASCII read-back, as detailed below. |

### Screenshots

[Light theme · stack tutorial](docs/screenshots/user-manual-light.png) · [Dark theme · Test Manager search](docs/screenshots/user-manual-dark.png)

The reader, [Offline Demo](manual/assets/offline-demo.png), [editor](USER-RPL-EDITOR.md), [syntax highlighting](RPL-HIGHLIGHTING.md), [Command Browser](COMMAND-REFERENCE.md) and [Test Manager](AUTOMATED-RPL-TESTS.md) illustrations came from earlier desktop captures with disposable settings. For 48L-020A the [Setup dialog](manual/assets/emulator-setup.png), [calculator panel](CALCULATOR-PANEL.md) and [Run dialog](EDITOR-EXECUTION.md) were captured directly from 48Link with the emulator stopped. The panel and Run dialog show the application's empty LCD surface. Numerical results in this report come from the earlier firmware trials.

### Programming examples

Stack values are listed deepest first. The first six rows use measurements from the [48L-017 binary result records](docs/verification/48l-017/results.json). The flags row uses the [48L-016 independent display comparison](reference/firmware.json).

| Example | Input | Recorded result |
| --- | --- | --- |
| Division | 1, 3 / empty stack | 0.333333333333 / Too Few Arguments |
| Average | 2, 4 / −7, 7 | 3 / 0 |
| Pythagoras | −3, 4 | 5 |
| Local variables | 9, −3, 4 | 9, −12 |
| Conditional | −8 / 6 | 8 / 12 |
| FOR loop | Empty stack | 10 |
| Complementary flag tests | 77 already on the stack | 77, 1 on the LCD. Dropping the 1 restored the reference display. The ASCII comparator returned verification unavailable. |

48L-018 checked these examples against the recorded revision R evidence. It did not repeat the emulator or physical transfer trials. The [limitations chapter](manual/en/19-limitations.html) records the hardware and Ubuntu 24.04 verification gaps, testable stack types, manual readiness checks and the 197 reference examples awaiting a firmware trial.

## Packaging and reproduction

Run the following from the source workspace with the system interpreter. The test suite requires local Unix socket pair access. The build writes the local Debian package and companion source ZIP to the parent of the build workspace.

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B build.py
```

The Debian payload contains the reader and complete manual under `/usr/share/48link/`. The documentation entry at `/usr/share/doc/48link/manual/en/index.html` resolves to the same files. In the ZIP the entry is `48Link/manual/en/index.html`. The packaging regression builds both formats in a temporary directory, extracts them and compares every manual asset and the reader with the originals.

For future Snap staging, retain the Debian payload’s relative layout, including `usr/share/48link/manual_viewer.py` and the whole `usr/share/48link/manual/` tree. The reader resolves resources relative to its own module. The unpacked payload was exercised at a temporary prefix with its application and manual tree read-only. Help opened all 21 pages, found two chapters for “tolerance”, displayed the demo PNG and followed an anchor and a next-chapter action. Store publication, confinement, the launcher and host integration need their own Snap trial.

The 48L-018 build outputs are preserved as private historical artifacts. Use the current release candidate and its verification report when preparing a public package.

## Files changed

- Reader and entry point: `manual_viewer.py`, `link48.py` and `translations/48link.ts`.
- Manual: `manual/en/index.html`, the 20 numbered chapter files, `manual/manual.css` and eight PNGs under `manual/assets/`.
- Packaging and tests: `build.py`, `test_manual_ui.py` and `test_manual_resources.py`.
- Documentation and evidence: `README.md`, `PLAN.md`, `CHANGELOG.md`, this report and the two reader screenshots in `docs/screenshots/`.

## Adding a translation

1. Copy the complete `manual/en/` directory to a sibling locale directory, for example `manual/fr/` or `manual/fr_CA/`. Keep chapter filenames, order and fragment IDs stable.
2. Translate document titles, headings, prose, captions, alt text and navigation labels. Set each HTML document’s `lang` attribute. Preserve calculator commands, file contents, expected values and named menu actions for the corresponding interface language.
3. Reuse shared images as appropriate. For a translated capture, add a PNG with a distinct filename under `manual/assets/` and update its relative link in the translated chapter.
4. Translate the reader controls in a Qt catalog together with the application. The reader follows the active application locale, trying the full locale, the base language, then English. A partially supplied edition falls back as a whole. HTML files are independent of Qt’s message catalog.
5. Check every translated link and resource, build both local packages, and exercise the locale in the desktop reader. The build includes locale subdirectories automatically.

## Source and notices

The [acknowledgements chapter](manual/en/20-licenses.html) identifies the project and dependencies and gives paths to notices available offline. The component information was checked against local package copyright records and upstream notices. [Riverbank PyQt licensing](https://www.riverbankcomputing.com/software/pyqt/intro) · [C-Kermit license](https://www.kermitproject.org/ck90license.html) · [Saturnus v0.12.1 license](https://github.com/ractive/saturnus/blob/v0.12.1/LICENSE) · [Saturnus AI notice](https://github.com/ractive/saturnus/blob/v0.12.1/AI_NOTICE).
