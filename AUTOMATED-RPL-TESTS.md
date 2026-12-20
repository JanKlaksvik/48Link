# Automated User RPL testing · 48L-017

48Link 0.2.0-dev tests the current editor draft on a cold HP48GX revision R using the verified private Saturnus v0.12.1 build. The host compares measured calculator outputs with the suite's expectations. A test can run while the user is working with a different emulator session.

## Running a suite

1. Open a program in the editor and select **Tests → Test Manager**. Each manager belongs to the tab that opened it.
2. Enter a suite name. Choose **Add case** to supply a name, description, initial stack, expected stack, tolerances, timeout and optional expected calculator error. List values from the deepest level to level 1. An empty stack field means zero objects.
3. Choose **Run selected** or **Run all tests**. The first run uses the private engine and ROM from Emulator Setup, if configured. **Test engine** lets you select just those two files for the manager.
4. Inspect the result row. Select it to see the case description and diagnostic detail. **Cancel execution** stops the independent run. Each unattempted case in that batch receives an UNVERIFIED result. Closing a running manager or its program tab offers to cancel and waits for cleanup.
5. Choose **Save suite** to save the case definitions. Choose **Export report** for the measured results of the latest run. A selected run reports the selected case. Edits to the program after a run leave its report tied to the original source hash.

[Results in Test Manager](docs/screenshots/rpl-test-manager.png) · [Case editor](docs/screenshots/rpl-test-case.png)

## Portable JSON

A suite's program path is relative to the suite file. Move both files together or preserve their relative layout. Load the suite from its associated program tab. Saving a suite associated with a renamed program asks for confirmation. Opening suite JSON alone never executes a program. Save an unsaved program draft as well if you want to run its suite on another machine.

~~~json
{
  "format": "48link-rpl-suite",
  "version": 1,
  "name": "Arithmetic mean",
  "program": "AVERAGE.rpl",
  "cases": [
    {
      "name": "Mean of two values",
      "description": "Place 2 and 4 on the stack and take their mean.",
      "inputs": ["2", "4"],
      "expected": ["3"],
      "abs_tolerance": "0",
      "rel_tolerance": "0",
      "timeout": 30,
      "expected_error": null
    }
  ]
}
~~~

Stack values and tolerances use decimal strings, so a JSON reader can preserve precision. Inputs must fit the GX real format with up to 12 significant digits and adjusted exponents from −499 through 499. Expected values may have higher precision. Reference literals and tolerances allow 128 characters and exponents through ±999. A version 1 suite supports 512 uniquely named cases, 256 values per stack and a 4 MiB JSON file. The timeout is a positive number of seconds up to 86400.

For an error test, set the exact firmware message in the expected_error field and leave the expected stack empty. For a test expecting the empty stack, leave expected_error null. Case definitions, program path and suite name are sufficient to transfer the suite to another machine with a verified test engine and a locally supplied ROM.

## Reading a result

For each level with expected value *e* and observed value *a*, the absolute deviation is **|a − e|**. A level passes when this is at most **max(absolute tolerance, relative tolerance × |e|)**. Every level and the complete stack depth must match. Decimal arithmetic determines the verdict. The displayed relative deviation is **|a − e| / |e|**, rounded to 30 significant digits for reporting. When the expected value is zero, an exact zero has relative deviation zero, and a nonzero deviation has an undefined relative value. The absolute tolerance alone sets the threshold at zero.

| Verdict | Meaning |
| --- | --- |
| PASS | Every measured numeric level met its expectation, or the firmware returned the exact expected calculator error. |
| FAIL | A measured result conflicts with the expected depth, value or error. This includes a normal return when an error was expected. |
| ERROR | An unexpected calculator error, expired execution deadline or infrastructure failure prevented the expected outcome. |
| UNVERIFIED | Evidence is absent, incomplete or unsupported, or execution was cancelled. A string containing digits is a string object and receives this verdict. |

The monotonic timer starts immediately before the keypress that launches the program. It stops upon a successful post-execution Kermit directory response. This includes completion and communication latency. Cold startup, uploads and downloading the binary result are outside that interval. A short deadline can expire while waiting for Kermit. On interruption the reported elapsed time can include the time taken to stop a pending transport operation. A case cancelled before launch has zero execution duration.

JSON and CSV reports include the case definition, source hash, status, actual values or calculator error, per-level deviations, duration and detail. A measured binary result also carries its SHA-256. Missing evidence is represented by null, while a genuine empty stack is an empty array. CSV stores stack and deviation columns as JSON arrays and guards formula-like free text for spreadsheet readers. The transfer source hash identifies the exact T(3) payload of the editor snapshot.

## Firmware and result extraction

Each case starts a dedicated child with an empty private working directory, a newly allocated PTY for Kermit and an inherited Unix socket pair. The runner accepts only an engine path and ROM path. It supplies neither a load checkpoint nor a save checkpoint. The engine digest, version, ROM digest, model and private control/serial status are checked. The tested executable SHA-256 is f440f992370cb419a268ffd069f053fe5847f5ad026b5d926f87841a634294e9. The packed 524288-byte revision R image SHA-256 is de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33. A different engine build needs independent verification before it can be admitted to this feature. The source workspace includes the private engine provenance and build instructions in `SATURNUS-PRIVATE-CONTROL.md`.

The cold calculator starts with an empty user stack, default flags and HOME. The driver seeds RAND with 1 before entering the test inputs. IOPAR and the two harness programs are visible in HOME. The fixed names LTESTPROG, LTESTDO and LTESTOUT are reserved within this private calculator. A fresh token distinguishes each binary result. Programs that depend on the clock, external devices or inspection of the driver can observe run-specific information. [HP random seed command, p. 3-267](https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page=431).

The runner uploads the editor snapshot and a User RPL driver under fresh names in HOME. Kermit must confirm the remote Program objects. A definite read-back mismatch stops the case. The GX executes the program with its numeric inputs. On a normal return, DEPTH and →LIST collect the entire resulting stack. IFERR and ERRM capture an error. The driver tags the result with a per-case token, stores it under an unused name and enters the Kermit server in binary mode. The expected outputs are supplied only to the host comparison. [HP stack capture example](https://www.transnull.com/files/hp48/hp48gaur.pdf#page=195) · [HP error handling](https://literature.hpcalc.org/community/hp48g-aur-en.pdf#page=76).

The receiver checks the HOME directory listing, result type, HPHP48-R header, token, nested object boundaries, list terminators and padding. It decodes real-number signs, twelve BCD mantissa digits and three BCD exponent digits directly from the binary object. Embedded constants such as zero can refer to real objects in the verified low ROM. The driver restores standard decimal-point formatting after capturing the result. This lets Kermit report a directory header that the existing strict parser recognizes, including after a program chooses FIX or SCI. Number-looking strings, complex objects, arbitrary lists on the stack and malformed or unrecognized receipts receive UNVERIFIED. Interactive programs can exceed their deadline. [HP 48 real-number layout](https://literature.hpcalc.org/community/hp48-ml.pdf#page=129) · [Saturnus object definitions](https://github.com/ractive/saturnus/blob/v0.12.1/crates/saturnus-objects/src/prolog.rs).

## Verification

The baseline passed all 253 existing automated tests. The completed suite passed **301 tests** with zero failures, errors or skips, including 48 new regressions. Fifteen cover the binary decoder and firmware process, 18 cover suites, comparison, exports and recorded examples, four cover batch scheduling and 11 cover the editor and Test Manager. The same suite passed from the extracted source ZIP. The extracted Debian application opened the Test Manager and loaded the bundled Average suite.

The local firmware trial used Ubuntu 26.04.1 LTS, the private Saturnus engine, a user-supplied revision R ROM and C-Kermit. The programs in the six [example suites](examples/rpl-tests/) ran on the firmware. Numerical observations below use deepest-to-top order.

| Suite | Inputs | Measured firmware result |
| --- | --- | --- |
| Arithmetic | 1, 3 | 0.333333333333, within the relative tolerance of the higher-precision reference |
| Arithmetic | Empty | The firmware returned the expected error Too Few Arguments |
| Average | 2, 4 and −7, 7 | 3 and 0 respectively |
| Pythagoras | −3, 4 | 5 |
| Local variables | 9, −3, 4 | 9, −12, including the original deeper value |
| Conditional structures | −8 and 6 | 8 and 12 respectively |
| Counted loop | Empty | 10 |

The GUI trial ran the two Average cases and an intentional mismatch. With an expectation of 4 and measured value 3, Test Manager reported FAIL, absolute deviation 1 and relative deviation 0.25. It exported the observed results through both report formats. [Machine-readable observations](docs/verification/48l-017/results.json) · [CSV export from Test Manager](docs/verification/48l-017/average-report.csv).

Nine additional firmware checks produced their expected verdicts, including four PASS, two intentional FAIL, two ERROR and one UNVERIFIED. They covered a wrong numeric expectation, a missing or different expected error, a string resembling a number, a genuinely empty stack, a display-format change, flag and variable isolation, and an infinite loop with a deadline. An OS trace of this process tree recorded zero bind and zero listen calls.

The isolation trial saved a disposable stand-in calculator with 77 on the stack, flag 12 set and a stored program. It restored that checkpoint and kept the process alive while cancelling another test. Its PID survived, its checkpoint hash and stored program were identical, and a firmware witness returned the list containing 77 and 1. The test also matched the active stack pixels before and after the interruption. The actual user profile was outside both processes.

Two independent cold boots each produced 0.731362440213, 0.77207218067 and 0.989727311859 for three successive RAND calls. Their result tokens and binary hashes differed. An infinite loop hit its deadline, and a separate infinite loop was cancelled during execution. A 35-second WAIT with an 80-second limit returned 42. A program that stored its own LTESTOUT value produced UNVERIFIED. Fixed-point, engineering and scientific display modes retained the measured numeric precision. [Binary receipts and additional firmware probes](docs/verification/48l-017/receipts.json).

## Implementation

- `editor_workspace.py` opens a per-tab manager. `rpl_test_manager.py` owns suite editing, file association, case selection and report export.
- `rpl_test_runner.py` schedules a batch on a Qt worker thread. `firmware_test.py` owns the cold calculator, private transports, deadlines and binary result decoding.
- `rpl_test_suite.py` defines the portable schema, decimal comparison and file formats. `transport.py` identifies an existing C-Kermit timeout with a specific exception so the runner can distinguish it from cancellation in every UI language.
- `build.py` includes the examples, reports, screenshots, runtime modules and regression tests in the local package or companion source archive as appropriate. The English message catalog, README, plan and changelog describe the new workflow.

## Reproducing the checks

Set GX_ROM to your own verified ROM and ENGINE to the verified private executable. Supply an existing directory for trial output. Each command creates a new disposable subdirectory. The isolation trial also uses the original stock Saturnus build to produce an independent reference display for its stand-in calculator.

~~~sh
env -u GTK_PATH QT_QPA_PLATFORM=offscreen /usr/bin/python3 -B -m unittest -v
/usr/bin/python3 -B tools/saturnus/automated_rpl_trial.py --engine "$ENGINE" --rom "$GX_ROM" --output-parent "$TRIAL_DIR" --group examples
/usr/bin/python3 -B tools/saturnus/automated_rpl_trial.py --engine "$ENGINE" --rom "$GX_ROM" --output-parent "$TRIAL_DIR" --group edges
/usr/bin/python3 -B tools/saturnus/automated_rpl_trial.py --engine "$ENGINE" --rom "$GX_ROM" --output-parent "$TRIAL_DIR" --group isolation
/usr/bin/python3 -B tools/saturnus/automated_rpl_trial.py --engine "$ENGINE" --rom "$GX_ROM" --output-parent "$TRIAL_DIR" --group reproducibility
~~~

The source archive contains the example programs, suite definitions, machine-readable observations and tests. The ROM and emulator executables are obtained separately.
