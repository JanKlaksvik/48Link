# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Portable User RPL test suites and comparisons of measured firmware outcomes."""
import csv
from dataclasses import asdict, dataclass, fields
from decimal import Context, Decimal, localcontext
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import tempfile

from core import Issue
from i18n import translate
from run_source import parse_inputs


SUITE_FORMAT = "48link-rpl-suite"
REPORT_FORMAT = "48link-rpl-report"
MAX_BYTES = 4 * 1024 * 1024
MAX_STACK = 256
MAX_CASES = 512
_MAX_LITERAL = 128
_MAX_EXPONENT = 999
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
# Enough digits for exact subtraction at both ends of our allowed exponent
# range, and for multiplying two full-precision reference numbers.
_EXACT_PRECISION = 2 * (_MAX_EXPONENT + _MAX_LITERAL) + 8


def _text(value, label, limit, required=True, multiline=False):
    if (not isinstance(value, str) or len(value) > limit or (required and not value.strip())
            or any(ord(char) < 32 and (not multiline or char not in "\r\n\t") for char in value)
            or any(0xD800 <= ord(char) <= 0xDFFF for char in value)):
        raise ValueError(translate("RplTests", "Invalid text for {field}.").format(field=label))
    return value


def _number(text):
    if not isinstance(text, str) or len(text) > _MAX_LITERAL or not _NUMBER.fullmatch(text):
        raise ValueError(translate("RplTests", "Enter a finite decimal string of at most 128 characters."))
    # Reject huge exponent spellings before constructing a Decimal.
    exponent = text.lower().partition("e")[2]
    if exponent and abs(int(exponent)) > _MAX_EXPONENT:
        raise ValueError(translate("RplTests", "Reference exponents must be between −999 and 999."))
    value = Decimal(text)
    if value and abs(value.adjusted()) > _MAX_EXPONENT:
        raise ValueError(translate("RplTests", "Reference exponents must be between −999 and 999."))
    return value


def _stack(items, calculator):
    if not isinstance(items, (list, tuple)) or len(items) > MAX_STACK:
        raise ValueError(translate("RplTests", "A stack must be a sequence of up to 256 decimal strings."))
    numbers = []
    for item in items:
        value = _number(item)
        if calculator:
            try:
                numbers.append(parse_inputs(item)[0])
            except Issue as exc:
                raise ValueError(str(exc)) from exc
        else:
            numbers.append(item if value else "0")
    return tuple(numbers)


@dataclass(frozen=True)
class Case:
    name: str
    description: str = ""
    inputs: tuple = ()
    expected: tuple = ()
    abs_tolerance: str = "0"
    rel_tolerance: str = "0"
    timeout: float = 30.0
    expected_error: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "name", _text(self.name, "name", 256).strip())
        _text(self.description, "description", 4096, required=False, multiline=True)
        object.__setattr__(self, "inputs", _stack(self.inputs, calculator=True))
        object.__setattr__(self, "expected", _stack(self.expected, calculator=False))
        for key in ("abs_tolerance", "rel_tolerance"):
            value = _number(getattr(self, key))
            if value < 0:
                raise ValueError(translate("RplTests", "Tolerances must be nonnegative."))
            if not value:
                object.__setattr__(self, key, "0")
        if type(self.timeout) not in (int, float) or not 0 < self.timeout <= 86400:
            raise ValueError(translate("RplTests", "Enter a timeout greater than zero and at most 86400 seconds."))
        object.__setattr__(self, "timeout", float(self.timeout))
        if self.expected_error is not None:
            _text(self.expected_error, "expected_error", 1024, multiline=True)
            if self.expected:
                raise ValueError(translate("RplTests", "Choose either expected stack outputs or a calculator error."))


@dataclass(frozen=True)
class Suite:
    name: str
    program: str
    cases: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "name", _text(self.name, "name", 256).strip())
        ref = _text(self.program, "program", 4096)
        if (PurePosixPath(ref).is_absolute() or "\\" in ref or PureWindowsPath(ref).drive
                or ref.startswith("~") or ref.split("/")[-1] in ("", ".", "..")):
            raise ValueError(translate("RplTests", "The program reference must be a relative file path with forward slashes."))
        if (not isinstance(self.cases, (list, tuple)) or len(self.cases) > MAX_CASES
                or any(not isinstance(case, Case) for case in self.cases)):
            raise ValueError(translate("RplTests", "A suite may contain up to 512 test cases."))
        if len({case.name for case in self.cases}) != len(self.cases):
            raise ValueError(translate("RplTests", "Test names must be unique within the suite."))
        object.__setattr__(self, "cases", tuple(self.cases))


@dataclass(frozen=True)
class Result:
    case: Case
    status: str
    actual: tuple | None
    calculator_error: str | None
    absolute_deviation: tuple
    relative_deviation: tuple
    duration: float
    detail: str
    receipt_sha256: str | None = None


def _duration(seconds):
    if (type(seconds) not in (int, float) or seconds < 0
            or seconds > 1e100 or not math.isfinite(seconds)):
        raise ValueError(translate("RplTests", "Invalid measured duration."))
    return float(seconds)


def incomplete(case, status, detail, duration=0.0):
    """Report a case without inventing stack values, including a cancelled case."""
    if status not in ("ERROR", "UNVERIFIED"):
        raise ValueError(translate("RplTests", "Missing evidence cannot produce a pass or fail verdict."))
    return Result(case, status, None, None, (), (), _duration(duration), detail)


def assess(case, actual, calculator_error, duration, receipt_sha256=None):
    """Compare the complete observed stack, deepest item first, or an exact ERRM."""
    duration = _duration(duration)
    if receipt_sha256 == "":
        receipt_sha256 = None
    if receipt_sha256 is not None and (not isinstance(receipt_sha256, str) or
                                       not re.fullmatch(r"[a-f0-9]{64}", receipt_sha256)):
        raise ValueError(translate("RplTests", "Invalid calculator receipt SHA-256."))
    if calculator_error is not None:
        if actual is not None or not isinstance(calculator_error, str) or not calculator_error:
            return incomplete(case, "UNVERIFIED", translate("RplTests", "Ambiguous calculator outcome."), duration)
        if case.expected_error is None:
            status, detail = "ERROR", translate("RplTests", "The calculator raised an unexpected error.")
        elif calculator_error == case.expected_error:
            status, detail = "PASS", translate("RplTests", "The calculator reported the expected error.")
        else:
            status, detail = "FAIL", translate("RplTests", "The calculator error differs from the expected error.")
        return Result(case, status, None, calculator_error, (), (), duration, detail, receipt_sha256)
    try:
        measured = _stack(actual, calculator=True)
    except ValueError:
        return incomplete(case, "UNVERIFIED", translate("RplTests", "A complete real-number stack was unavailable."), duration)
    if case.expected_error is not None:
        return Result(case, "FAIL", measured, None, (), (), duration,
                      translate("RplTests", "The calculator returned normally instead of raising the expected error."), receipt_sha256)
    if len(measured) != len(case.expected):
        return Result(case, "FAIL", measured, None, (), (), duration,
                      translate("RplTests", "The observed and expected stack depths differ."), receipt_sha256)
    passed = True
    absolute, relative = [], []
    with localcontext(Context(prec=_EXACT_PRECISION)):
        for observed, expected in zip(measured, case.expected):
            reference = Decimal(expected)
            deviation = abs(Decimal(observed) - reference)
            allowed = max(Decimal(case.abs_tolerance), Decimal(case.rel_tolerance) * abs(reference))
            if deviation > allowed:
                passed = False
            absolute.append(str(deviation) if deviation else "0")
            if reference:
                # The reported ratio may recur; rounding this column cannot affect the verdict.
                with localcontext(Context(prec=30)):
                    relative.append(str(deviation / reference.copy_abs()) if deviation else "0")
            else:
                relative.append(None if deviation else "0")
    detail = (translate("RplTests", "All stack levels are within tolerance.") if passed else
              translate("RplTests", "At least one stack level exceeds tolerance."))
    return Result(case, "PASS" if passed else "FAIL", measured, None, tuple(absolute), tuple(relative), duration, detail, receipt_sha256)


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(translate("RplTests", "Duplicate JSON field."))
        result[key] = value
    return result


def load_suite(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(translate("RplTests", "Select a regular suite file."))
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(translate("RplTests", "The suite exceeds the 4 MiB limit."))
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(translate("RplTests", "The file must contain valid UTF-8 suite JSON.")) from exc
    if (not isinstance(data, dict) or set(data) != {"format", "version", "name", "program", "cases"}
            or data["format"] != SUITE_FORMAT or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError(translate("RplTests", "Unsupported suite format, version or fields."))
    rows = data["cases"]
    if not isinstance(rows, list) or len(rows) > MAX_CASES:
        raise ValueError(translate("RplTests", "A suite may contain up to 512 test cases."))
    keys = {field.name for field in fields(Case)}
    cases = []
    for row in rows:
        if (not isinstance(row, dict) or "name" not in row or set(row) - keys
                or ("expected" not in row and row.get("expected_error") is None)):
            raise ValueError(translate("RplTests", "A case needs a name, an expectation and recognized fields."))
        cases.append(Case(**row))
    return Suite(data["name"], data["program"], tuple(cases))


def _write(path, write):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     newline="", delete=False) as handle:
        temp = Path(handle.name)
        try:
            write(handle)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save_suite(path, suite):
    data = {"format": SUITE_FORMAT, "version": 1, **asdict(suite)}
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError(translate("RplTests", "The suite exceeds the 4 MiB limit."))
    _write(path, lambda handle: handle.write(text))


def export_report(path, suite, results, source_sha256, fmt=None):
    """Export a snapshot of results and the exact transferred source's SHA-256."""
    fmt = (fmt or Path(path).suffix.lstrip(".")).lower()
    if fmt not in ("csv", "json"):
        raise ValueError(translate("RplTests", "Select a JSON or CSV report."))
    if not isinstance(source_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", source_sha256):
        raise ValueError(translate("RplTests", "A report requires the tested source SHA-256."))
    results = tuple(results)
    members = {case.name: case for case in suite.cases}
    if any(members.get(row.case.name) != row.case for row in results):
        raise ValueError(translate("RplTests", "The results belong to a different suite snapshot."))
    records = []
    for row in results:
        record = asdict(row)
        case = record.pop("case")
        records.append({**case, **record})
    metadata = dict(suite=suite.name, program=suite.program, source_sha256=source_sha256)
    if fmt == "json":
        report = {"format": REPORT_FORMAT, "version": 1, **metadata, "results": records}
        _write(path, lambda handle: handle.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"))
        return

    def write_csv(handle):
        fields_csv = [*metadata, *(field.name for field in fields(Case)),
                      *(field.name for field in fields(Result) if field.name != "case")]
        writer = csv.DictWriter(handle, fieldnames=fields_csv)
        writer.writeheader()
        for row in records:
            values = {**metadata, **row}
            for key in ("inputs", "expected", "actual", "absolute_deviation", "relative_deviation"):
                values[key] = json.dumps(values[key], ensure_ascii=False)
            # A spreadsheet may evaluate a text cell even when CSV-quoted.
            for key in ("suite", "program", "name", "description", "expected_error", "calculator_error", "detail"):
                value = values[key]
                if value and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
                    values[key] = "'" + value
            writer.writerow(values)
    _write(path, write_csv)
