# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Qt interactions for firmware test suites. Runner signals are isolated UI fixtures."""
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

from file_chooser import FileChooser
from editor_workspace import Editor
from rpl_test_manager import CaseDialog
from rpl_test_suite import Case, Suite, assess, incomplete, load_suite, save_suite
from run_source import encode_program


class RunnerFixture(QObject):
    caseStarted = pyqtSignal(str)
    caseFinished = pyqtSignal(object)
    finished = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.busy = False
        self.cancelled = False
        self.calls = []

    def start(self, config, source, cases):
        self.busy = True
        self.calls.append((config, source, cases))
        self.caseStarted.emit(cases[0].name)

    def cancel(self):
        self.cancelled = True

    def stop(self):
        self.busy = False
        self.finished.emit()


class TestManagerEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        parent = QWidget()
        self.parent = parent
        parent.emulator_config = SimpleNamespace(executable=self.folder / "saturnus", rom=self.folder / "rom",
                                                 private=True, profile=self.folder / "active-profile")
        self.editor = Editor(parent, self.folder)
        self.editor.show()
        self.page = self.editor.editor
        self.page.setPlainText("« + »")
        scope = patch("rpl_test_manager.TestRunner", RunnerFixture)
        scope.start()
        self.addCleanup(scope.stop)
        self.editor.test_action.trigger()
        self.m = self.page.test_manager
        self.app.processEvents()
        self.case = Case("Sum", "Add two numbers", ("2", "3"), ("5",))

    def tearDown(self):
        self.parent.hide()
        self.parent.deleteLater()
        self.app.processEvents()

    def test_manager_stays_pinned_and_one_instance_per_program(self):
        first = self.m
        self.assertTrue(first.isVisible())
        self.assertIs(self.editor.open_test_manager(), first)
        other = self.editor.new_document()
        other.setPlainText("« DUP »")
        second = self.editor.open_test_manager()
        first.set_case(self.case)
        self.assertEqual(second.case_list, [])
        self.assertTrue(first.run_all())
        config, source, cases = first.runner.calls[0]
        self.assertEqual((source, cases), ("« + »", (self.case,)))
        self.assertEqual((config.executable, config.rom), (self.folder / "saturnus", self.folder / "rom"))
        self.assertFalse(hasattr(config, "profile"))
        self.assertFalse(self.parent.emulator_config.profile.exists())

    def test_dialog_validates_numbers_names_and_expected_errors(self):
        dlg = CaseDialog(self.m, other_names=["Duplicate"])
        dlg.name.setText("Duplicate")
        dlg.inputs.setText("3 4")
        dlg.expected.setText("5")
        dlg.accept()
        self.assertEqual(dlg.result(), QDialog.Rejected)
        self.assertIn("different name", dlg.feedback.text())
        dlg.name.setText("Case")
        dlg.absolute.setText("-1")
        dlg.accept()
        self.assertEqual(dlg.result(), QDialog.Rejected)
        dlg.absolute.setText("1E-8")
        dlg.error.setText("Too Few Arguments")
        dlg.accept()
        self.assertEqual(dlg.result(), QDialog.Rejected)
        dlg.expected.clear()
        dlg.description.setPlainText("First line\nSecond line")
        dlg.accept()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(dlg.case.inputs, ("3", "4"))
        self.assertEqual(dlg.case.description, "First line\nSecond line")
        self.assertEqual(dlg.case.expected_error, "Too Few Arguments")

    def test_add_edit_and_remove_case_with_confirmation(self):
        self.assertTrue(self.m.set_case(self.case))
        self.assertFalse(self.m.set_case(self.case))
        other = Case("Subtract", inputs=("3", "1"), expected=("2",))
        self.assertTrue(self.m.set_case(other, 0))
        self.assertEqual(self.m.table.item(0, 0).text(), "Subtract")
        with patch("rpl_test_manager.alert", return_value=False):
            self.m.remove_btn.click()
        self.assertEqual(self.m.case_list, [other])
        with patch("rpl_test_manager.alert", return_value=True):
            self.m.remove_btn.click()
        self.assertFalse(self.m.all_btn.isEnabled())

    def test_load_checks_program_identity_before_replacing_draft(self):
        path = self.folder / "other.json"
        save_suite(path, Suite("Other", "other.rpl", (self.case,)))
        self.m.set_case(self.case)
        with patch("rpl_test_manager.alert") as confirm:
            self.assertFalse(self.m.load_file(path))
            confirm.assert_not_called()
        self.assertEqual(self.m.case_list, [self.case])
        self.assertTrue(self.m.dirty)
        self.assertIn("other.rpl", self.m.feedback.text())

    def test_portable_suite_save_and_load_from_subdirectory(self):
        self.m.set_case(self.case)
        cases = self.folder / "tests"
        cases.mkdir()
        target = cases / "add.json"
        with patch.object(FileChooser, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(self.m.choose_save())
        self.assertFalse(self.m.dirty)
        self.assertEqual(load_suite(target).program, "../MYPROG.rpl")
        self.m.new_suite()
        self.assertFalse(self.m.case_list)
        self.assertTrue(self.m.load_file(target))
        self.assertEqual(self.m.case_list, [self.case])
        self.assertEqual(self.m.bound_program, self.folder / "MYPROG.rpl")

    def test_source_rename_requires_explicit_association(self):
        self.m.set_case(self.case)
        self.editor.name.setText("RENAMED")
        with patch("rpl_test_manager.alert", return_value=False):
            self.assertFalse(self.m.run_all())
        self.assertFalse(self.m.runner.calls)
        with patch("rpl_test_manager.alert", return_value=True):
            self.assertTrue(self.m.run_all())
        self.assertEqual(self.m.report_suite.program, "RENAMED.rpl")

    def test_selected_then_all_cases_have_independent_run_snapshots(self):
        other = Case("Second", inputs=("5", "2"), expected=("7",))
        self.m.set_case(self.case)
        self.m.set_case(other)
        self.m.selected_btn.click()
        self.assertEqual(self.m.runner.calls[-1][2], (other,))
        self.assertFalse(self.m.load_btn.isEnabled())
        self.assertFalse(self.m.all_btn.isEnabled())
        self.assertTrue(self.m.cancel_btn.isEnabled())
        self.m.cancel_btn.click()
        self.assertTrue(self.m.runner.cancelled)
        self.m.runner.caseFinished.emit(incomplete(other, "UNVERIFIED", "Cancelled"))
        self.m.runner.stop()
        self.assertEqual(self.m.table.item(1, 6).text(), "UNVERIFIED")
        self.assertTrue(self.m.all_btn.isEnabled())
        self.m.all_btn.click()
        self.assertEqual(self.m.runner.calls[-1][2], (self.case, other))
        self.assertFalse(self.m.results)

    def test_actual_deviations_duration_and_error_display(self):
        zero = Case("Zero", expected=("0",))
        err = Case("Error", expected_error="Too Few Arguments")
        self.m.set_case(zero)
        self.m.set_case(err)
        self.m.run_all()
        self.m.runner.caseFinished.emit(assess(zero, ("-2",), None, .25))
        self.m.runner.caseFinished.emit(assess(err, None, "Too Few Arguments", .5))
        self.m.runner.stop()
        cells = lambda row: [self.m.table.item(row, col).text() for col in range(7)]
        self.assertEqual(cells(0), ["Zero", "[ 0 ]", "[ -2 ]", "[ 2 ]", "[ undefined ]", "0.250 s", "FAIL"])
        self.assertEqual(cells(1)[1:3], ["Too Few Arguments", "Too Few Arguments"])
        self.assertEqual(cells(1)[6], "PASS")

    def test_exports_snapshot_after_draft_edit_and_protects_suite(self):
        self.m.set_case(self.case)
        suite_path = self.folder / "suite.json"
        with patch.object(FileChooser, "getSaveFileName", return_value=(str(suite_path), "")):
            self.assertTrue(self.m.choose_save())
        self.m.run_all()
        self.page.setPlainText("« DROP »")
        self.m.runner.caseFinished.emit(assess(self.case, ("5",), None, .1))
        self.m.runner.stop()
        self.assertIn("draft has changed", self.m.feedback.text())
        for extension in ("json", "csv"):
            target = self.folder / ("report." + extension)
            with patch.object(FileChooser, "getSaveFileName", return_value=(str(target), "")):
                self.assertTrue(self.m.choose_export())
            if extension == "json":
                data = json.loads(target.read_text())
                self.assertEqual(data["source_sha256"], sha256(encode_program("« + »")).hexdigest())
                self.assertEqual(data["results"][0]["actual"], ["5"])
            else:
                with target.open() as handle:
                    self.assertEqual(next(csv.DictReader(handle))["status"], "PASS")
        before = suite_path.read_bytes()
        with patch.object(FileChooser, "getSaveFileName", return_value=(str(suite_path), "")):
            self.assertFalse(self.m.choose_export())
        self.assertEqual(suite_path.read_bytes(), before)

    def test_dirty_suite_close_cancel_and_run_cleanup(self):
        self.m.set_case(self.case)
        with patch("rpl_test_manager.alert", return_value=QMessageBox.Cancel):
            self.m.reject()
            self.assertTrue(self.m.isVisible())
            self.assertFalse(self.editor.close_tab())
        self.m.run_all()
        with patch("rpl_test_manager.alert", return_value=False):
            self.m.reject()
            self.assertFalse(self.m.runner.cancelled)
        with patch("rpl_test_manager.alert", side_effect=[True, QMessageBox.Discard]):
            self.m.reject()
            self.assertTrue(self.m.isVisible())
            self.assertTrue(self.m.runner.cancelled)
            self.m.runner.stop()
            QTest.qWait(5)
        self.assertIsNone(self.page.test_manager)

    def test_tab_close_waits_for_runner_then_retires_only_the_original_tab(self):
        self.m.set_case(self.case)
        self.m.run_all()
        self.page.document().setModified(False)
        other = self.editor.new_document()
        with patch("rpl_test_manager.alert", side_effect=[True, QMessageBox.Discard]):
            self.assertFalse(self.editor.close_tab(0))
            self.assertEqual(self.editor.tabs.count(), 2)
            self.editor.tabs.tabBar().moveTab(0, 1)
            self.assertTrue(self.m.runner.cancelled)
            self.m.runner.stop()
            QTest.qWait(5)
        self.assertEqual(self.editor.tabs.count(), 1)
        self.assertIs(self.editor.editor, other)
