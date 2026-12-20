# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Edit portable User RPL test suites and review observations from a disposable GX."""
from hashlib import sha256
import os
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, 
                             QFormLayout, QHBoxLayout, QHeaderView, QLineEdit, QMessageBox, QPlainTextEdit,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from bundled_engine import bundled_engine_path, snap_runtime
from core import Issue, SAFE
from dialogs import alert
from emulator import engine_unavailable
from file_chooser import FileChooser
from i18n import translate
from rpl_test_runner import TestConfig, TestRunner
from rpl_test_suite import MAX_CASES, Case, Suite, export_report, load_suite, save_suite
from run_source import encode_program
from style import button, label


def _stack(values):
    return "[ " + "   ".join(str(value) for value in values) + " ]" if values else "[ ]"


def _errors(values):
    return _stack([value if value is not None else translate("TestManager", "undefined") for value in values])


class CaseDialog(QDialog):
    def __init__(self, parent, case=None, other_names=()):
        super().__init__(parent)
        self.case = None
        self.other_names = set(other_names)
        self.setWindowTitle(translate("TestManager", "Edit Test Case") if case else
                            translate("TestManager", "Add Test Case"))
        self.setMinimumWidth(470)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        def field(caption, value):
            edit = QLineEdit(str(value))
            edit.setAccessibleName(caption)
            form.addRow(caption, edit)
            return edit

        self.name = field(translate("TestManager", "Test name"), case.name if case else "")
        self.description = QPlainTextEdit(case.description if case else "")
        self.description.setTabChangesFocus(True)
        self.description.setFixedHeight(65)
        self.description.setAccessibleName(translate("TestManager", "Description"))
        form.addRow(self.description.accessibleName(), self.description)
        self.inputs = field(translate("TestManager", "Initial stack"), " ".join(case.inputs) if case else "")
        self.expected = field(translate("TestManager", "Expected stack"), " ".join(case.expected) if case else "")
        hint = label(translate("TestManager", "Enter real numbers separated by spaces, deepest first. Leave a stack blank for an empty stack."), "muted")
        hint.setWordWrap(True)
        form.addRow("", hint)
        self.absolute = field(translate("TestManager", "Absolute tolerance"), case.abs_tolerance if case else "0")
        self.relative = field(translate("TestManager", "Relative tolerance"), case.rel_tolerance if case else "0")
        self.timeout = field(translate("TestManager", "Execution timeout (s)"), case.timeout if case else "30")
        tolerance_hint = translate("TestManager", "A level passes when the absolute deviation is at most the larger of the absolute tolerance and the relative tolerance times the magnitude of the expected value.")
        self.absolute.setToolTip(tolerance_hint)
        self.relative.setToolTip(tolerance_hint)
        self.timeout.setToolTip(translate("TestManager", "Measured from launching the program to Kermit confirmation. Cold startup, uploads and result download are outside this interval."))
        self.error = field(translate("TestManager", "Expected calculator error"), (case.expected_error or "") if case else "")
        self.error.setPlaceholderText(translate("TestManager", "Optional exact calculator error message"))
        self.feedback = label("", "note")
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        controls = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)

    def accept(self):
        try:
            self.case = Case(self.name.text().strip(), self.description.toPlainText(),
                             tuple(self.inputs.text().split()), tuple(self.expected.text().split()),
                             self.absolute.text().strip(), self.relative.text().strip(),
                             float(self.timeout.text()), self.error.text() or None)
            if self.case.name in self.other_names:
                raise ValueError(translate("TestManager", "Each case in this suite needs a different name."))
        except (ValueError, OverflowError) as error:
            self.feedback.setText(str(error))
            return
        super().accept()


class TestManager(QDialog):
    def __init__(self, editor, page):
        super().__init__(editor)
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.resize(990, 550)
        self.page = page
        self.runner = TestRunner(self)
        self.case_list = []
        self.path = None
        self.bound_program = self.program_path()
        self.engine_override = None
        self.dirty = False
        self.results = {}
        self.report_suite = None
        self.source_hash = None
        self._after_stop = None
        self._active_name = None
        self._source_changed = False
        self._cancel_requested = False

        layout = QVBoxLayout(self)
        layout.addWidget(label(translate("TestManager", "User RPL Test Manager"), "heading"))
        self.program = label("", "muted")
        self.program.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.program)
        suite_row = QHBoxLayout()
        layout.addLayout(suite_row)
        suite_row.addWidget(label(translate("TestManager", "Suite name")))
        self.suite_name = QLineEdit(self.default_name())
        self.suite_name.setAccessibleName(translate("TestManager", "Suite name"))
        suite_row.addWidget(self.suite_name, 1)
        self.new_btn = button(translate("TestManager", "New suite"), self.new_suite)
        self.load_btn = button(translate("TestManager", "Load suite…"), self.choose_suite)
        self.save_btn = button(translate("TestManager", "Save suite…"), self.choose_save)
        for widget in (self.new_btn, self.load_btn, self.save_btn):
            suite_row.addWidget(widget)

        self.table = QTableWidget(0, 7)
        self.table.setAccessibleName(translate("TestManager", "Test cases and latest results"))
        self.table.setHorizontalHeaderLabels([
            translate("TestManager", "Test case"), translate("TestManager", "Expected"),
            translate("TestManager", "Actual"), translate("TestManager", "Abs. deviation"),
            translate("TestManager", "Rel. deviation"), translate("TestManager", "Duration"),
            translate("TestManager", "Status")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in enumerate((130, 130, 115, 115, 85, 110), 1):
            self.table.setColumnWidth(col, width)
        layout.addWidget(self.table, 1)
        edit_row = QHBoxLayout()
        layout.addLayout(edit_row)
        self.add_btn = button(translate("TestManager", "Add case…"), self.add_case)
        self.edit_btn = button(translate("TestManager", "Edit case…"), self.edit_case)
        self.remove_btn = button(translate("TestManager", "Remove case"), self.remove_case)
        for widget in (self.add_btn, self.edit_btn, self.remove_btn):
            edit_row.addWidget(widget)
        edit_row.addStretch()
        engine_label = translate("TestManager", "Test ROM…") if snap_runtime() else translate("TestManager", "Test engine…")
        self.engine_btn = button(engine_label, self.choose_engine)
        edit_row.addWidget(self.engine_btn)

        self.detail = label("", "muted")
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.detail)
        self.feedback = label("", "note")
        self.feedback.setWordWrap(True)
        self.feedback.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.feedback)
        run_row = QHBoxLayout()
        layout.addLayout(run_row)
        self.selected_btn = button(translate("TestManager", "Run selected"), self.run_selected)
        self.all_btn = button(translate("TestManager", "Run all tests"), self.run_all, "primary")
        self.cancel_btn = button(translate("TestManager", "Cancel execution"), self.cancel)
        self.export_btn = button(translate("TestManager", "Export report…"), self.choose_export)
        for widget in (self.selected_btn, self.all_btn, self.cancel_btn):
            run_row.addWidget(widget)
        run_row.addStretch()
        run_row.addWidget(self.export_btn)
        for widget in (self.new_btn, self.load_btn, self.save_btn, self.add_btn, self.edit_btn,
                       self.remove_btn, self.selected_btn, self.all_btn, self.cancel_btn,
                       self.export_btn, self.engine_btn):
            widget.setAutoDefault(False)

        self.page.document().contentsChange.connect(self.draft_changed)
        editor.fileSaved.connect(self.update_program)
        self.suite_name.textEdited.connect(self.mark_edited)
        self.table.itemSelectionChanged.connect(self.update_controls)
        self.table.itemDoubleClicked.connect(lambda _item: self.edit_case())
        self.runner.caseStarted.connect(self.case_started)
        self.runner.caseFinished.connect(self.case_finished)
        self.runner.finished.connect(self.finished_run)
        self.update_program()
        self.refresh()

    def program_path(self):
        if self.page.source:
            return Path(self.page.source).resolve()
        name = self.page.object_name
        if name and SAFE.fullmatch(name):
            return self.page.folder / (name + ".rpl")
        return None

    def default_name(self):
        name = self.program_path()
        return translate("TestManager", "{program} tests").format(
            program=name.stem if name else translate("TestManager", "Draft"))

    def update_program(self, _path=None):
        path = self.program_path()
        if self.page.source:
            self.program.setText(translate("TestManager", "Program · {file}").format(file=path))
        else:
            self.program.setText(translate("TestManager", "Editor draft · {name}").format(name=self.page.object_name))
        self.program.setToolTip(translate("TestManager", "Each run snapshots this editor tab and starts each case on a fresh HP48GX."))

    def draft_changed(self, _, removed, added):
        if self.report_suite and (removed or added):
            self._source_changed = True
            if not self.runner.busy:
                self.show_summary()

    def show_summary(self):
        message = translate("TestManager", "{count} results  ·  Transfer SHA-256 {digest}").format(
            count=len(self.results), digest=self.source_hash)
        if self._source_changed:
            message = translate("TestManager", "The draft has changed since this run.") + "  " + message
        self.feedback.setText(message)

    def showEvent(self, event):
        self.update_program()
        super().showEvent(event)

    def ensure_association(self):
        current = self.program_path()
        if current is None:
            self.feedback.setText(translate("TestManager", "Give the editor draft a valid object name or save it as an RPL program."))
            return False
        if self.bound_program and current != self.bound_program:
            if not alert(self, translate("TestManager", "Associate the suite with the renamed program?"),
                         translate("TestManager", "The program changed from {old} to {new}.").format(
                             old=self.bound_program, new=current), True):
                return False
            self.path = None
            self.mark_edited()
        self.bound_program = current
        self.update_program()
        return True

    def suite(self, directory=None):
        program = self.bound_program
        reference = os.path.relpath(program, directory) if directory else program.name
        return Suite(self.suite_name.text().strip(), reference, tuple(self.case_list))

    def mark_edited(self):
        self.dirty = True
        self.clear_results()
        self.refresh(self.table.currentRow())

    def clear_results(self):
        self.results = {}
        self.report_suite = None
        self.source_hash = None
        self.feedback.clear()

    def refresh(self, selected=0):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.case_list))
        for row, case in enumerate(self.case_list):
            self.update_row(row, case)
        if self.case_list:
            self.table.selectRow(max(0, min(selected, len(self.case_list) - 1)))
        self.table.blockSignals(False)
        self.setWindowTitle(translate("TestManager", "48Link · Test Manager") + (" *" if self.dirty else ""))
        self.update_controls()

    def update_row(self, row, case):
        obs = self.results.get(case.name)
        expected = case.expected_error if case.expected_error is not None else _stack(case.expected)
        fields = [case.name, expected, "", "", "", "", ""]
        if obs:
            actual = obs.calculator_error
            if actual is None and obs.actual is not None:
                actual = _stack(obs.actual)
            fields[2:] = [actual or "—", _errors(obs.absolute_deviation) if obs.absolute_deviation else "—",
                          _errors(obs.relative_deviation) if obs.relative_deviation else "—",
                          translate("TestManager", "{time} s").format(time=f"{obs.duration:.3f}"), obs.status]
        elif case.name == self._active_name:
            fields[-1] = translate("TestManager", "Running")
        for col, text in enumerate(fields):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            self.table.setItem(row, col, item)

    def current_case(self):
        row = self.table.currentRow()
        return self.case_list[row] if 0 <= row < len(self.case_list) else None

    def update_controls(self):
        busy = self.runner.busy
        case = self.current_case()
        for widget in (self.new_btn, self.load_btn, self.save_btn, self.add_btn, self.suite_name, self.engine_btn):
            widget.setEnabled(not busy)
        for widget in (self.selected_btn, self.edit_btn, self.remove_btn):
            widget.setEnabled(not busy and case is not None)
        self.all_btn.setEnabled(bool(self.case_list) and not busy)
        self.cancel_btn.setEnabled(busy and not self._cancel_requested)
        self.add_btn.setEnabled(not busy and len(self.case_list) < MAX_CASES)
        self.export_btn.setEnabled(bool(self.results) and not busy)
        if case is None:
            self.detail.setText(translate("TestManager", "Add a test case or load a suite for this program."))
            return
        settings = translate("TestManager", "Initial stack {stack}  ·  Absolute tolerance {absolute}  ·  Relative tolerance {relative}  ·  Timeout {seconds} s").format(
            stack=_stack(case.inputs), absolute=case.abs_tolerance, relative=case.rel_tolerance, seconds=case.timeout)
        result = self.results.get(case.name)
        self.detail.setText("\n".join(filter(None, (case.description, settings, result.detail if result else ""))))

    def set_case(self, case, row=None):
        if self.runner.busy:
            return False
        if any(other.name == case.name for i, other in enumerate(self.case_list) if i != row):
            self.feedback.setText(translate("TestManager", "Each case in this suite needs a different name."))
            return False
        if row is None:
            if len(self.case_list) >= MAX_CASES:
                self.feedback.setText(translate("TestManager", "The suite has reached its case limit."))
                return False
            row = len(self.case_list)
            self.case_list.append(case)
        else:
            self.case_list[row] = case
        self.dirty = True
        self.clear_results()
        self.refresh(row)
        return True

    def add_case(self):
        if not self.runner.busy:
            dialog = CaseDialog(self, other_names=(case.name for case in self.case_list))
            if dialog.exec_():
                self.set_case(dialog.case)

    def edit_case(self):
        case = self.current_case()
        if case and not self.runner.busy:
            row = self.table.currentRow()
            dialog = CaseDialog(self, case, (other.name for i, other in enumerate(self.case_list) if i != row))
            if dialog.exec_():
                self.set_case(dialog.case, row)

    def remove_case(self):
        case = self.current_case()
        if case and not self.runner.busy and alert(self, translate("TestManager", "Remove test case?"), case.name, True):
            self.case_list.pop(self.table.currentRow())
            self.mark_edited()

    def can_discard(self):
        if not self.dirty:
            return True
        choice = alert(self, translate("TestManager", "Save changes to the test suite?"),
                       self.suite_name.text(), confirm="save_discard")
        if choice == QMessageBox.Save:
            return self.choose_save()
        return choice == QMessageBox.Discard

    def new_suite(self):
        if self.runner.busy or not self.can_discard():
            return
        self.bound_program = self.program_path()
        self.path = None
        self.case_list = []
        self.suite_name.setText(self.default_name())
        self.dirty = False
        self.clear_results()
        self.refresh()

    def choose_suite(self):
        filename, _ = FileChooser.getOpenFileName(self, translate("TestManager", "Load test suite"),
                                                str((self.program_path() or self.page.folder / "draft.rpl").parent),
                                                translate("TestManager", "Test suites (*.json)"))
        if filename:
            return self.load_file(Path(filename))
        return False

    def load_file(self, path):
        if self.runner.busy:
            return False
        try:
            path = Path(path).resolve()
            suite = load_suite(path)
            if (path.parent / suite.program).resolve() != self.program_path():
                self.feedback.setText(translate("TestManager", "This suite belongs to {program}. Open that program in the editor and load the suite from its tab.").format(program=suite.program))
                return False
            if not self.can_discard():
                return False
            self.path = path
            self.bound_program = self.program_path()
            self.case_list = list(suite.cases)
            self.suite_name.setText(suite.name)
            self.dirty = False
            self.clear_results()
            self.refresh()
            return True
        except (OSError, ValueError) as error:
            self.feedback.setText(str(error))
            return False

    def choose_save(self):
        if self.runner.busy or not self.ensure_association():
            return False
        default = self.path or self.bound_program.with_suffix(".tests.json")
        filename, _ = FileChooser.getSaveFileName(self, translate("TestManager", "Save test suite"),
                                                 str(default), translate("TestManager", "Test suites (*.json)"))
        if not filename:
            return False
        try:
            path = Path(filename).absolute()
            if path.suffix.lower() != ".json" or path.resolve() == self.program_path():
                raise ValueError(translate("TestManager", "Choose a separate .json file for the suite."))
            suite = self.suite(path.parent)
            save_suite(path, suite)
            self.path = path.resolve()
            self.dirty = False
            self.refresh(self.table.currentRow())
            self.feedback.setText(translate("TestManager", "Saved {file}").format(file=path))
            return True
        except (ValueError, OSError) as error:
            self.feedback.setText(str(error))
            return False

    def choose_engine(self):
        if self.runner.busy:
            return False
        reason = engine_unavailable()
        if reason:
            self.feedback.setText(reason)
            return False
        config = self.engine_override or getattr(self.parentWidget().parentWidget(), "emulator_config", None)
        if snap_runtime():
            exe = bundled_engine_path()
        else:
            default = config.executable if config else Path.home() / "48Link/engine-dev/saturnus-0.12.1-private/bin/saturnus"
            exe, _ = FileChooser.getOpenFileName(self, translate("TestManager", "Select private Saturnus executable"), str(default))
        if not exe:
            return False
        rom, _ = FileChooser.getOpenFileName(self, translate("TestManager", "Select HP48GX revision R ROM"),
                                            str(config.rom if config else Path.home()))
        if not rom:
            return False
        self.engine_override = TestConfig(Path(exe), Path(rom))
        self.feedback.setText(translate("TestManager", "Selected ROM for the bundled test engine.") if snap_runtime()
                              else translate("TestManager", "Selected test engine and ROM for this manager."))
        return True

    def run_selected(self):
        case = self.current_case()
        if case:
            return self.start_cases((case,))

    def run_all(self):
        return self.start_cases(tuple(self.case_list))

    def start_cases(self, cases):
        if self.runner.busy or not cases:
            return False
        reason = engine_unavailable()
        if reason:
            self.feedback.setText(reason)
            return False
        if not self.ensure_association():
            return False
        try:
            suite = self.suite(self.path.parent if self.path else None)
            source = self.page.source_text()
            fingerprint = sha256(encode_program(source)).hexdigest()
            config = self.engine_override
            if config is None:
                saved = getattr(self.parentWidget().parentWidget(), "emulator_config", None)
                if saved and saved.private:
                    config = TestConfig(saved.executable, saved.rom)
                elif self.choose_engine():
                    config = self.engine_override
                else:
                    return False
            self.results = {}
            self.report_suite = suite
            self.source_hash = fingerprint
            self._source_changed = False
            self._cancel_requested = False
            self.feedback.setText(translate("TestManager", "Starting disposable HP48GX…"))
            self.runner.start(config, source, cases)
            self.refresh(self.table.currentRow())
            return True
        except (Issue, OSError, ValueError) as error:
            self.feedback.setText(str(error))
            self.update_controls()
            return False

    def case_started(self, name):
        self._active_name = name
        self.feedback.setText(translate("TestManager", "Running {case} on a fresh HP48GX…").format(case=name))
        self.update_case_result(name)

    def update_case_result(self, name):
        for row, case in enumerate(self.case_list):
            if case.name == name:
                self.update_row(row, case)
                break
        self.update_controls()

    def case_finished(self, result):
        self.results[result.case.name] = result
        self._active_name = None
        self.update_case_result(result.case.name)

    def finished_run(self):
        self._active_name = None
        self.show_summary()
        self.refresh(self.table.currentRow())
        callback, self._after_stop = self._after_stop, None
        if callback is not None:
            QTimer.singleShot(0, callback)

    def cancel(self):
        if self.runner.busy:
            self._cancel_requested = True
            self.runner.cancel()
            self.cancel_btn.setEnabled(False)
            self.feedback.setText(translate("TestManager", "Canceling and closing the disposable calculator…"))

    def choose_export(self):
        if self.runner.busy or not self.results or not self.report_suite:
            return False
        default = (self.path or self.bound_program).with_suffix(".report.json")
        filename, selected = FileChooser.getSaveFileName(self, translate("TestManager", "Export test report"),
            str(default), translate("TestManager", "JSON report (*.json);;CSV report (*.csv)"))
        if not filename:
            return False
        try:
            path = Path(filename).absolute()
            suffix = ".csv" if "*.csv" in selected else ".json"
            if not path.suffix or (suffix == ".csv" and path.suffix.lower() == ".json"):
                path = path.with_suffix(suffix)
                if path.exists() and not alert(self, translate("TestManager", "Replace existing report?"), str(path), True):
                    return False
            if path.suffix.lower() not in (".json", ".csv") or path.resolve() in (self.path, self.program_path()):
                raise ValueError(translate("TestManager", "Choose a separate .json or .csv file for the report."))
            export_report(path, self.report_suite, tuple(self.results.values()), self.source_hash)
            self.feedback.setText(translate("TestManager", "Exported {file}").format(file=path))
            return True
        except (ValueError, OSError) as error:
            self.feedback.setText(str(error))
            return False

    def allow_close(self, retry):
        if self.runner.busy:
            if self._after_stop is None and alert(self, translate("TestManager", "Cancel the test run and close?"),
                    translate("TestManager", "The disposable calculator will shut down before the window closes."), True):
                self._after_stop = retry
                self.cancel()
            return False
        return self.can_discard()

    def reject(self):
        if self.allow_close(self.reject):
            super().reject()
