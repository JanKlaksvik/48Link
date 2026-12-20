# 48L-016 · Four unavailable ASCII read-backs

The revision R trial in 48L-015 uploaded and executed eight programs. Replaying all eight original uploads and their recorded Kermit returns through the production comparator reproduced **four verified and four unavailable**. All eight re-encoded upload hashes match the recorded SHA-256 values. The observed stack result and the transfer verification verdict answer different questions.

| Program | Observed firmware behavior | Why the comparator stops |
| --- | --- | --- |
| SFLAG | The return still contains both flag tests. The result above the sentinel was 2. | The word grammar excludes the question mark in FS? and FC?. Neither spelling is among the comparator's explicitly recognized tokens. Line wrapping is supported. |
| SQUOTE | The calculator returned the string ending in a literal backslash and the string containing DUP@IF. The result was 8. | The first T(3) string ends with an encoded backslash immediately before the closing double quote. The guard deliberately rejects that boundary. The @ inside the other string is literal text. |
| SNUM | The calculator rendered hexadecimal ten as decimal ten, kept the complex pair and returned −10 for the exponent literal. The result was 5. | The leading # introduces an unsupported based integer. The compound B→R spelling and the complex pair also exceed the comparator's grammar. Decimal exponent normalization alone works. |
| SBOUND | The return separates 1 and the local name e2. It also separates the tag :DUP: and its value 123. The result was 133. | The upload contains 1e2 and :DUP:123 as contiguous source text. The comparator cannot establish their object boundaries. Treating lowercase e as an exponent here would change program meaning. |

The controls were SLOC, SLOOP, SESC and SCASE. They verified with the production rules. The recorded objects, transfer hashes, returned ASCII and LCD evidence are in [the 48L-015 observations](docs/verification/48l-015/firmware.json).

Run the offline replay from the workspace with the system Python.

~~~sh
/usr/bin/python3 -B -m unittest -v test_command_reference.ReadbackInvestigationTests
~~~

An unavailable result supplies no proof of equal payloads. The editor's command database and lexical highlighting serve as reading aids. Transfer verification still uses its own stricter token comparator. Any future extension should pair a positive equivalence case with examples that differ in flags, literal bytes, base, complex components, casing or tag boundaries.
