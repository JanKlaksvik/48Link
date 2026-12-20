# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Portable suite interchange and evidence-based tests of numerical verdicts."""
import csv
from decimal import Decimal, Inexact, localcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rpl_test_suite import Case, Suite, assess, export_report, incomplete, load_suite, save_suite


class SuiteModelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "suites"
        self.directory.mkdir()
        self.path = self.directory / "suite.json"
        self.first = Case("Average", "Two measurements", ["2", "4"], ["3"])
        self.suite = Suite("Engineering", "../programs/MIDDEL.rpl", [self.first, Case("No outputs")])

    def test_roundtrip_is_utf8_portable_and_case_ordered(self):
        err = Case("Dénominateur", "Erreur attendue\navec zéro", inputs=["-0"], expected_error="Bad Argument Value")
        suite = Suite("Calculs", "../programs/MIDDEL.rpl", [self.first, err, Case("Empty")])
        save_suite(self.path, suite)
        raw = self.path.read_text(encoding="utf-8")
        self.assertIn("Dénominateur", raw)
        loaded = load_suite(self.path)
        self.assertEqual(loaded, suite)
        self.assertEqual(loaded.cases[1].inputs, ("0",))
        self.assertEqual(loaded.cases[1].expected_error, "Bad Argument Value")
        self.assertFalse((self.directory.parent / "programs/MIDDEL.rpl").exists())
        self.assertEqual(json.loads(raw)["format"], "48link-rpl-suite")

    def test_no_absolute_or_platform_specific_source_references(self):
        for ref in ("/opt/examples/p.rpl", "C:\\work\\p.rpl", "D:p.rpl", "x/y/", "//machine/share/p", "~/p", "..", ""):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                Suite("unit", ref)
        self.assertEqual(Suite("u", "p.rpl", ()).program, "p.rpl")

    def test_case_identity_is_unique_and_cases_are_immutable_snapshots(self):
        with self.assertRaises(ValueError):
            Suite("unit", "p.rpl", [Case("a"), Case(" a ")])
        mutable = ["5"]
        c = Case("Double", inputs=mutable, expected=["10"])
        mutable.append("2")
        self.assertEqual(c.inputs, ("5",))
        for name in ("", " ", "two\nlines"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                Case(name)

    def test_reject_ambiguous_expectations_and_bad_limits(self):
        for options in ({"expected": ["1"], "expected_error": "error"}, {"expected_error": ""},
                        {"timeout": float("nan")}, {"timeout": float("inf")}, {"timeout": True},
                        {"timeout": 0}, {"timeout": 86401}, {"inputs": ["1"] * 257},
                        {"abs_tolerance": "-.01"}, {"rel_tolerance": "nan"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                Case("case", **options)

    def test_input_literals_must_be_exact_gx_reals_without_commands(self):
        for item in ("1 2", "1 +", "DROP", "1E-500", "1E500", "1.234567890123", 5, True):
            with self.subTest(item=item), self.assertRaises(ValueError):
                Case("case", inputs=[item])
        self.assertEqual(Case("x", inputs=["1000.000", "-1e-499"]).inputs, ("1000", "-1E-499"))

    def test_expected_values_accept_higher_precision_than_firmware_inputs(self):
        reference = "1" * 123 + "e-100"
        suite = Suite("s", "p.rpl", (Case("x", expected=[reference], abs_tolerance="1e-777"),))
        save_suite(self.path, suite)
        self.assertEqual(load_suite(self.path), suite)
        for token in ("0x2", "Infinity", "1_2", "1e1000", "1e-1000", "9" * 129, "\u0661"):
            with self.subTest(token=token), self.assertRaises(ValueError):
                Case("x", expected=[token])

    def test_loader_rejects_duplicate_fields_schema_mismatch_and_missing_expectations(self):
        save_suite(self.path, self.suite)
        original = json.loads(self.path.read_text())
        for data in ({**original, "version": True}, {**original, "version": 2},
                     {**original, "format": "foreign"}, {**original, "cases": [{}]},
                     {**original, "cases": [{"name": "a", "expect": []}]},
                     {**original, "cases": [{"name": "a", "expected": [0.1]}]},
                     {**original, "cases": [], "unexpected": 3}):
            self.path.write_text(json.dumps(data))
            with self.subTest(data=data), self.assertRaises(ValueError):
                load_suite(self.path)
        self.path.write_text('{"name":"first", "name":"second"}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_suite(self.path)

    def test_atomic_save_preserves_previous_file_on_publication_failure(self):
        save_suite(self.path, self.suite)
        original = self.path.read_bytes()
        with patch("rpl_test_suite.os.replace", side_effect=OSError("cannot publish")), self.assertRaises(OSError):
            save_suite(self.path, Suite("Other", "demo.rpl"))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.directory.iterdir()), [self.path])


class NumericVerdictTests(unittest.TestCase):
    def test_order_and_depth_are_part_of_the_verdict(self):
        case = Case("stack", expected=("1", "2"))
        self.assertEqual(assess(case, ["1", "2"], None, .5).status, "PASS")
        self.assertEqual(assess(case, ["2", "1"], None, .5).status, "FAIL")
        partial = assess(case, ["2"], None, .5)
        self.assertEqual((partial.status, partial.actual, partial.absolute_deviation), ("FAIL", ("2",), ()))
        self.assertEqual(assess(Case("empty"), [], None, 1).status, "PASS")
        self.assertEqual(assess(Case("empty"), None, None, 1).status, "UNVERIFIED")

    def test_negative_references_and_zero_use_defined_tolerance_policy(self):
        case = Case("range", expected=["-50", "0", "0"], abs_tolerance=".1", rel_tolerance=".02")
        result = assess(case, ["-49", ".1", "0"], None, 1.25)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.absolute_deviation, ("1", "0.1", "0"))
        self.assertEqual(result.relative_deviation, ("0.02", None, "0"))
        self.assertEqual(result.duration, 1.25)
        self.assertEqual(assess(case, ["-49", ".10000000001", "0"], None, 0).status, "FAIL")

    def test_relative_tolerance_is_reference_based_and_not_added_to_absolute(self):
        case = Case("limit", expected=["100"], rel_tolerance=".01", abs_tolerance=".5")
        self.assertEqual(assess(case, ["101"], None, 0).status, "PASS")
        self.assertEqual(assess(case, ["101.005"], None, 0).status, "FAIL")
        self.assertEqual(assess(case, ["101.4"], None, 0).status, "FAIL")

    def test_exact_verdict_never_depends_on_local_decimal_context(self):
        with localcontext() as ctx:
            ctx.prec = 2
            ctx.traps[Inexact] = True
            case = Case("rounding", expected=["1.000000000000000000000000000001"],
                        abs_tolerance="9.99999999999999999999999999999e-31")
            result = assess(case, ["1"], None, 0)
            self.assertEqual(result.status, "FAIL")
            self.assertEqual(Decimal(result.absolute_deviation[0]), Decimal("1e-30"))
            boundary = Case("boundary", expected=case.expected, abs_tolerance="1e-30")
            self.assertEqual(assess(boundary, ["1"], None, 0).status, "PASS")
            wide = assess(Case("wide", expected=["1e999"], abs_tolerance="1e999"), ["-1e-499"], None, 0)
            self.assertEqual(wide.status, "FAIL")

    def test_machine_errors_and_ambiguous_observations(self):
        error = Case("error", expected_error="Bad Argument Type")
        match = assess(error, None, "Bad Argument Type", 0)
        self.assertEqual((match.status, match.actual, match.calculator_error), ("PASS", None, error.expected_error))
        self.assertEqual(assess(error, None, "Bad Argument Value", 0).status, "FAIL")
        self.assertEqual(assess(error, ["0"], None, 0).status, "FAIL")
        self.assertEqual(assess(Case("n"), None, "Bad Argument Type", 0).status, "ERROR")
        self.assertEqual(assess(error, [], error.expected_error, 0).status, "UNVERIFIED")
        for actual in (("bad",), (float("nan"),), "3", None):
            with self.subTest(actual=actual):
                self.assertEqual(assess(Case("n"), actual, None, 0).status, "UNVERIFIED")

    def test_timeout_and_cancellation_carry_no_manufactured_results(self):
        for status in ("UNVERIFIED", "ERROR"):
            result = incomplete(Case("x"), status, "Interrupted", .1)
            self.assertIsNone(result.actual)
            self.assertEqual(result.absolute_deviation, ())
            self.assertIsNone(result.calculator_error)
        with self.assertRaises(ValueError):
            incomplete(Case("x"), "PASS", "lost reply", 1)
        with self.assertRaises(ValueError):
            assess(Case("x"), [], None, float("nan"))


class ReportExportTests(unittest.TestCase):
    def test_json_and_csv_carry_comparable_evidence_and_missing_values(self):
        cases = (Case("round", inputs=["2"], expected=["0"], abs_tolerance=".1"),
                 Case("halt", expected_error="bad\ncase"), Case("cancel"))
        results = (assess(cases[0], [".1"], None, .01, receipt_sha256="b" * 64), assess(cases[1], None, "bad\ncase", .02),
                   incomplete(cases[2], "UNVERIFIED", "Cancelled", .03))
        suite = Suite("Scope, Ω", "sample.rpl", cases)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export_report(root / "test.json", suite, results, "c" * 64)
            export_report(root / "test.csv", suite, results, "c" * 64)
            doc = json.loads((root / "test.json").read_text())
            with (root / "test.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(doc["source_sha256"], "c" * 64)
            self.assertEqual(doc["results"][0]["receipt_sha256"], "b" * 64)
            self.assertEqual(rows[0]["receipt_sha256"], "b" * 64)
            self.assertIsNone(doc["results"][2]["receipt_sha256"])
            with self.assertRaises(ValueError):
                assess(cases[0], [".1"], None, .01, receipt_sha256="invalid")
            self.assertEqual([x["status"] for x in rows], ["PASS", "PASS", "UNVERIFIED"])
            for i, row in enumerate(rows):
                self.assertEqual(row["suite"], suite.name)
                want = doc["results"][i]
                for field in ("inputs", "expected", "actual", "absolute_deviation", "relative_deviation"):
                    self.assertEqual(json.loads(row[field]), want[field])
                self.assertEqual(float(row["duration"]), want["duration"])
            self.assertEqual(rows[1]["calculator_error"], "bad\ncase")
            self.assertEqual(doc["results"][0]["relative_deviation"], [None])
            self.assertIsNone(doc["results"][2]["actual"])

    def test_report_rejects_changed_suite_or_invalid_fingerprint(self):
        case = Case("same", expected=["5"])
        old = assess(case, ["5"], None, 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.csv"
            with self.assertRaises(ValueError):
                export_report(path, Suite("s", "p.rpl", (Case("same", expected=["6"]),)), [old], "1" * 64)
            with self.assertRaises(ValueError):
                export_report(path, Suite("s", "p.rpl", (case,)), [old], "missing")
            self.assertFalse(path.exists())

    def test_spreadsheet_formula_text_is_exported_as_text(self):
        case = Case("=SUM(1,2)", description="+open")
        suite = Suite("s", "p.rpl", (case,))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.csv"
            export_report(path, suite, [assess(case, [], None, 1)], "1" * 64)
            with path.open(newline="") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["name"], "'=SUM(1,2)")
            self.assertEqual(row["description"], "'+open")


class ExampleSuiteTests(unittest.TestCase):
    def test_examples_are_bound_to_their_recorded_firmware_observations(self):
        from hashlib import sha256
        from run_source import encode_program

        root = Path(__file__).parent
        examples = root / "examples/rpl-tests"
        evidence = json.loads((root / "docs/verification/48l-017/results.json").read_text())
        self.assertEqual(evidence["firmware_revision"], "R")
        self.assertEqual(set(evidence["example_suites"]), {p.stem for p in examples.glob("*.json")})
        self.assertEqual(len(evidence["example_suites"]), 6)
        for stem, report in evidence["example_suites"].items():
            suite = load_suite(examples / (stem + ".json"))
            payload = encode_program((examples / suite.program).read_text(encoding="ascii"))
            with self.subTest(suite=suite.name):
                self.assertEqual(report["source_sha256"], sha256(payload).hexdigest())
                self.assertEqual([row["name"] for row in report["results"]], [case.name for case in suite.cases])
                for row, case in zip(report["results"], suite.cases):
                    self.assertRegex(row["receipt_sha256"], r"^[0-9a-f]{64}$")
                    verdict = assess(case, row["actual"], row["calculator_error"], row["duration"])
                    self.assertEqual((row["status"], verdict.status), ("PASS", "PASS"))
