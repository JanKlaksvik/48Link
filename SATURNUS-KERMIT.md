# 48L-010 · Standalone GX Kermit transfer trial

48Link 0.2.0-dev · Ubuntu 26.04.1 LTS, x86-64 · 13 December 2026

## Reproduce the trial

Use the local Saturnus 0.12.1 CLI, Ubuntu's C-Kermit 10.0.416 Beta.12, and a user-supplied packed HP48GX revision R ROM. The harness checks the version and the ROM's SHA-256 before starting. The executable, ROM and sample may be selected explicitly with `--engine`, `--rom` and `--sample`. Run as the ordinary user with permission to create the normal C-Kermit lock in `/var/lock`.

```sh
cd ~/48Link
/usr/bin/python3 -B tools/saturnus/kermit_trial.py --rom "${GX_ROM:?Set GX_ROM to your authorized revision R image}"
QT_QPA_PLATFORM=offscreen PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -B -m unittest -v
```

Each invocation creates a new mode-0700 directory under `~/.local/share/48link/emulators/saturnus/profiles/`. Use `--profiles-dir DIR` to choose a different parent. The final acceptance run used a disposable profile. It contains the guest program and key script, exact Saturnus command lines (*-command.json), every C-Kermit command file (*-jobs/*.ksc), raw directory replies, retrieved objects, state files and the result summary. A successful run exits with status 0 and prints the path to `results.json`. The workspace source archive includes the harness and this report through an explicit file list. Profiles, ROMs and Kermit lock files stay outside it.

The harness launches Saturnus with `run --model 48gx --rom FILE --serial stdio`. Its PTY master carries stdin/stdout, stderr goes to a separate log, and a retained slave descriptor keeps the endpoint alive across client closes. Each C-Kermit operation runs `kermit -Y -C 'take job.ksc,exit 1'` in its own scratch directory. There are no TCP listeners. See the [trial sequence](tools/saturnus/kermit_trial.py), [private PTY adapter](tools/saturnus/private_kermit.py) and [fault tests](tools/saturnus/fault_checks.py).

## What ran on the GX

1. On a fresh GX, 48Link's host code uploaded the ASCII test driver `A`, sent FINISH and saved a disposable snapshot. A new process restored that snapshot and invoked `A` with calculator keys. This setup made it possible to issue guest commands between Kermit sessions without a network control API.
2. The driver ran `HOME 3 TRANSIO -35 CF SERVER`. In this first measured session, the host sent the installed `MIDDEL.rpl`. The GX listed `MIDDEL` as a Program. A second send under `middel` with different contents was refused by the case-insensitive overwrite check. The job log records only the preflight listing for that attempt.
3. On FINISH, guest execution continued with `2 4 MIDDEL 'GXRESULT' STO SERVER`. A Kermit GET returned `GXRESULT` as the real number 3. A second GET returned the program as seven-bit HP ASCII. The two SERVER sessions and the intervening calculation ran within the same emulator PID.
4. The driver set flag −35 for BIN mode. The GX constructed `BYTESET` by concatenating character codes 0 through 255. The host retrieved this real GX string as a binary transfer file, sent it under the unused name `BYTECOPY`, retrieved the copy and compared the complete byte streams. The driver also built `LONGDATA` from 64 copies of the same string for the cancellation test.
5. Further FINISH commands advanced the guest through `{ HOME SUBDIR }`, which contained `SEVEN`, and `{ HOME SUBDIR EMPTY }`, which contained zero entries. The latter response consisted solely of the header `{ HOME SUBDIR EMPTY } 110495.5`. Both paths and the empty listing were checked by the 48Link parser. The next FINISH returned the guest to HOME. These changes in guest state demonstrate that FINISH left server mode and that the emulator remained alive.
6. The trial exercised cancellation and the normal timeout, gracefully stopped the emulator, and loaded the saved state into separate processes for the interrupted download and clean restart. The restart checked that MIDDEL, GXRESULT, BYTECOPY and SUBDIR were present and that the stored binary objects could be retrieved again.

## Transfer measurements

| Transfer | Bytes sent | Bytes retrieved | SHA-256 of sent and retrieved objects |
| --- | ---: | ---: | --- |
| `MIDDEL` in ASC mode | 34 | 37 | Sent `97af40030ef06d5cfdeeee1e413c7f37ca8f22025a6bd289d80a6c21ba18fead`. Retrieved `4ac0a462acfa6f46b819a5266f085d482f8a74a15894f693f1695eb8241f6595`. |
| `BYTESET` sent as `BYTECOPY` in BIN mode | 269 | 269 | Both `31dfc46feb66696cde4e47b3a6eeef7516af4cfaf9a98199de7b817b9f747d06`. Full byte comparison passed. |

The retrieved program retained its `%%HP: T(3)A(D)F(.);` header. The GX emitted CRLF line endings and placed the closing program delimiter on a separate line. The five User RPL tokens were identical and the guest executed the program successfully. The 269-byte binary includes its HP object envelope and all 256 possible payload byte values.

## Interoperability findings

- **Directory headers.** The GX returned `{ HOME } 127618.5` after an upload. The previous integer-only parser marked the row unknown and blocked further sends. The parser now accepts a trailing half byte in addition to whole bytes. The count stays out of the directory path and object names. A regression test covers the observed reply and malformed suffixes. Duplicate-name, unknown-row and backup checks still run.
- **ASCII character translation.** With the GX default `T(1)`, retrieval succeeded at the Kermit layer but returned raw bytes `AB` and `BB` (hex) for the two program delimiters. The existing 48Link ASCII validator correctly rejected the result. Setting `3 TRANSIO` on the guest produces the seven-bit escapes accepted by the unchanged validator. The local host GET retained its normal binary receiver setting for both formats.
- **Outgoing packets.** A short 34-byte program uploaded with stock settings. For a larger multiline ASCII upload, the GX advertised MAXL 94. The stock sender retried a data packet with LEN 95 without receiving an ACK. In a matched test the only protocol setting changed was `set send packet-length 80`. The GX acknowledged data packets with LEN 85, 85, 85 and 10, then acknowledged end-of-file and end-of-transaction. The harness sets this limit only on SEND. The command argument and the encoded LEN field measure different parts of a packet.

To reproduce the stock-packet diagnostic, add `--stock-packets --wire-log` to the trial command. To capture a successful run with the trial setting, use `--wire-log` alone. The earlier profile’s private packet-comparison directory preserves the matched probes' 218-byte payload, both `.ksc` scripts and C-Kermit packet logs. The GX command reference is available locally with `saturnus ref --model 48gx TRANSIO`.

## Fault handling and regression results

The harness suspended the active emulator to make it stop acknowledging packets. It set the production cancellation event after observing the first GET request on the wire. C-Kermit was reaped and 48Link reported cancellation in 0.667 seconds. A separate LIST reached the production 30-second timeout in 30.575 seconds. The harness discarded the deliberately withheld packets before resuming the same emulator. A new client read the same directory. This exercises the 30-second LIST deadline; SEND and GET have a separate 600-second deadline.

For a mid-payload test, a separate emulator loaded the saved state and began downloading `LONGDATA`. The complete reference was 16,397 bytes with SHA-256 `56b764085b21388a64407081785dcb3722ae8c551be3077540ca5277a9d08b83`. C-Kermit's default disk buffering kept the partial file at zero bytes during an initial observation attempt. For the measured cancellation only, the harness used `set file output unbuffered 512`. It observed 512 bytes on disk, checked the first 64 bytes against the reference, and canceled the live GET. The runner reported cancellation and removed the incomplete file and job directory. The interrupted clone exited without saving. A fresh process loaded the clean checkpoint and retrieved the complete object with the same bytes. Recovery after a partially accepted SEND was not exercised.

During the final run, the transfer-stage process (PID 98739) handled 28 separate C-Kermit launches, including the fault probes and the last FINISH. The clean restart used PID 99983. Every launcher waited for its own emulator to exit.

The original 33 automated tests passed before the trial. The final suite passed all 34 tests, including the new half-byte header regression, with zero failures and zero skips. An isolated local build produced a source ZIP containing the three harness modules and this report. The 34 tests also passed from the extracted ZIP. Inspection found no ROM image or emulator snapshot in the archive.

## Integration implications

Keep physical port discovery and validation in place. A future emulator target should hand the transport an **owned live PTY** and validate the numeric slave path, character-device identity, current user and mode 0600 against the retained descriptor. It should invalidate the endpoint on child exit and serialize jobs. The trial adapter substitutes the validated slave only in the generated `set line` command. It reuses 48Link's name checks, job generator, staging, subprocess runner, timeouts, success marker, listing parser and public transfer methods. Move endpoint selection into the production adapter before connecting the GUI.

Use the verified outgoing packet cap for this engine/version combination and make seven-bit GX translation explicit in the setup for ASC mode. Physical calculators, other ROM revisions, and other C-Kermit versions still need separate trials. Cancellation of an upload can leave the guest with a file even if the host missed its acknowledgment. Inspect the directory before retrying an interrupted send.
