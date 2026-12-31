# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Tab identity, safe local file operations, editor status and Linux shortcuts."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt5.QtCore import QSettings, Qt
from PyQt5.QtGui import QTextCursor
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget

from core import HEADER, Issue, rpl
from editor_templates import templates
from editor_workspace import Editor


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.parent = QWidget()
        self.parent.preferences = QSettings(str(self.folder / "settings.ini"), QSettings.IniFormat)
        self.w = Editor(self.parent, self.folder)
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.deleteLater)

    def test_wayland_editor_fits_a_tiled_parent_without_shrinking_other_windows(self):
        self.parent.resize(720, 800)
        self.parent.show()
        self.app.processEvents()
        for driver, width in (("wayland", 720), ("wayland", 1100), ("xcb", 720)):
            with self.subTest(driver=driver, width=width), patch.object(QApplication, "platformName", return_value=driver):
                self.parent.resize(width, 800)
                self.app.processEvents()
                window = Editor(self.parent, self.folder)
                self.addCleanup(window.deleteLater)
                window.show()
                window.show_find()
                self.app.processEvents()
                if driver == "wayland" and width < 900:
                    self.assertLessEqual(window.width(), self.parent.width())
                    self.assertTrue(window.query.isVisible())
                    self.assertGreater(window.query.width(), 0)
                    self.assertTrue(window.rect().contains(window.query.mapTo(window, window.query.rect().center())))
                else:
                    self.assertGreaterEqual(window.width(), 900)
                window.close()
        self.parent.close()

    def test_independent_files_drafts_and_reopen_focus(self):
        first = self.w.editor
        first.insertPlainText("1")
        path = self.folder / "MIDDEL.rpl"
        path.write_bytes(rpl(r"\<< + 2 / \>>"))
        opened = self.w.open_source(path)
        opened.insertPlainText("@ edited @")
        self.w.open_source(path)
        self.assertEqual(self.w.tabs.count(), 2)
        self.assertIs(self.w.editor, opened)
        self.w.tabs.setCurrentWidget(first)
        self.w.name.setText("DRAFT")
        self.assertTrue(self.w.save())
        self.assertEqual(self.w.source, self.folder / "DRAFT.rpl")
        self.assertTrue(opened.document().isModified())
        self.assertEqual(path.read_bytes(), rpl(r"\<< + 2 / \>>"))

    def test_save_dirty_and_undo_saved_state(self):
        self.w.name.setText("PROGRAM")
        self.w.editor.setPlainText(HEADER + "\n« 1 »")
        self.assertTrue(self.w.save())
        file = self.w.source
        self.w.editor.moveCursor(QTextCursor.End)
        self.w.editor.insertPlainText(" @ test @")
        self.assertEqual(self.w.save_status.text(), "Modified")
        self.w.editor.undo()
        self.assertEqual(self.w.save_status.text(), "Saved")
        self.w.editor.redo()
        self.assertTrue(self.w.save())
        self.assertEqual(file.read_bytes(), rpl(r"\<< 1 \>> @ test @"))
        self.assertEqual(self.w.tabs.count(), 1)

    def test_unchanged_crlf_file_is_preserved_by_save(self):
        file = self.folder / "ASIS.asc"
        raw = rpl(r"\<< 1 \>>").replace(b"\n", b"\r\n")
        file.write_bytes(raw)
        self.w.open_source(file)
        self.assertTrue(self.w.save())
        self.assertEqual(file.read_bytes(), raw)

    def test_external_file_change_is_preserved_and_save_as_recovers_draft(self):
        old, new = self.folder / "ORIG.rpl", self.folder / "FORK.rpl"
        old.write_bytes(rpl("0"))
        self.w.open_source(old)
        self.w.editor.insertPlainText("@ draft @")
        old.write_bytes(rpl("42"))
        with patch("dialogs.alert") as notice:
            self.assertFalse(self.w.save())
        self.assertIn("changed on disk", str(notice.call_args))
        self.assertTrue(self.w.editor.document().isModified())
        with patch("editor_workspace.FileChooser.getSaveFileName", return_value=(str(new), "")):
            self.assertTrue(self.w.save_as())
        self.assertEqual(self.w.source, new)
        self.assertTrue(new.is_file())
        self.assertEqual(old.read_bytes(), rpl("42"))

    def test_save_as_existing_requires_consent_and_rechecks_after_approval(self):
        dest = self.folder / "USED.asc"
        dest.write_bytes(rpl("5"))
        with patch("editor_workspace.FileChooser.getSaveFileName", return_value=(str(dest), "")):
            with patch("dialogs.alert", return_value=False):
                self.assertFalse(self.w.save_as())
            self.assertEqual(dest.read_bytes(), rpl("5"))
            def change(*args):
                dest.write_bytes(rpl("7"))
                return True
            with patch("dialogs.alert", side_effect=change):
                self.assertFalse(self.w.save_as())
            self.assertEqual(dest.read_bytes(), rpl("7"))
            with patch("dialogs.alert", return_value=True):
                self.assertTrue(self.w.save_as())
        self.assertEqual(dest.read_bytes(), self.w.transfer_bytes())

    def test_save_as_protects_other_open_tab_and_symbolic_links(self):
        dest = self.folder / "FIRST.rpl"
        dest.write_bytes(rpl("17"))
        link = self.folder / "ALIAS.rpl"
        link.symlink_to(dest)
        self.w.open_source(dest)
        self.w.tabs.setCurrentIndex(0)
        with patch("dialogs.alert", return_value=True):
            for path in (dest, link):
                with patch("editor_workspace.FileChooser.getSaveFileName", return_value=(str(path), "")):
                    self.assertFalse(self.w.save_as())
        self.assertIsNone(self.w.source)
        self.assertEqual(dest.read_bytes(), rpl("17"))

    def test_new_doc_save_folder_pinned_at_creation_and_creation_is_exclusive(self):
        first = self.w.editor
        second_folder = self.folder / "second"
        second_folder.mkdir()
        self.w.folder = second_folder
        second = self.w.new_document()
        self.w.name.setText("SAME")
        self.assertTrue(self.w.save())
        self.w.tabs.setCurrentWidget(first)
        self.w.name.setText("SAME")
        (self.folder / "SAME.rpl").write_bytes(rpl("KEEP"))
        with patch("dialogs.alert"):
            self.assertFalse(self.w.save())
        self.assertEqual((self.folder / "SAME.rpl").read_bytes(), rpl("KEEP"))
        self.assertEqual(second.source.parent, second_folder)

    def test_invalid_open_and_invalid_draft_keep_current_buffer(self):
        rejected = self.folder / "BAD.bin"
        rejected.write_bytes(b"HPHP48-Rabc")
        original = self.w.editor
        with self.assertRaises(Issue):
            self.w.open_source(rejected)
        self.assertIs(self.w.editor, original)
        original.setPlainText("« 😀 »")
        self.assertIn("Transfer size unavailable", self.w.metrics.text())
        with self.assertRaises(Issue):
            self.w.transfer_bytes()
        with patch("dialogs.alert"):
            self.assertFalse(self.w.save())
        self.assertIsNone(self.w.saved)

    def test_close_window_cancel_keeps_even_previously_discarded_tabs(self):
        first = self.w.editor
        first.insertPlainText("1")
        second = self.w.new_document()
        second.insertPlainText("2")
        with patch("dialogs.alert", side_effect=[QMessageBox.Discard, QMessageBox.Cancel]):
            self.w.reject()
        self.assertTrue(self.w.isVisible())
        self.assertEqual(self.w.tabs.count(), 2)
        self.assertTrue(first.document().isModified())
        self.assertTrue(second.document().isModified())

    def test_close_one_tab_saves_or_keeps_it_on_failure(self):
        first = self.w.editor
        first.insertPlainText("1")
        self.w.new_document()
        existing = self.folder / "MYPROG.rpl"
        existing.write_bytes(rpl("existing"))
        with patch("dialogs.alert", return_value=QMessageBox.Save):
            self.assertFalse(self.w.close_tab(0))
        self.assertIs(self.w.editor, first)
        self.assertEqual(existing.read_bytes(), rpl("existing"))
        self.w.name.setText("CLOSED")
        with patch("dialogs.alert", return_value=QMessageBox.Save):
            self.assertTrue(self.w.close_tab(0))
        self.assertEqual(self.w.tabs.count(), 1)
        self.assertIn(b"1", (self.folder / "CLOSED.rpl").read_bytes())

    def test_find_speaks_selection_before_escape_without_moving_focus(self):
        page = self.w.editor
        page.setPlainText("ALFA HP FIRST\nBETA HP SECOND")
        self.w.show_find()
        self.w.query.setText("HP")
        with patch.object(self.w, "_announce_find", create=True) as announce:
            for key, modifier, line in (
                (Qt.Key_Return, Qt.NoModifier, 1), (Qt.Key_Return, Qt.NoModifier, 2),
                (Qt.Key_F3, Qt.ShiftModifier, 1), (Qt.Key_F3, Qt.ShiftModifier, 2),
                (Qt.Key_F3, Qt.NoModifier, 1),
            ):
                QTest.keyClick(self.w.query, key, modifier)
                self.assertIs(self.app.focusWidget(), self.w.query)
                self.assertEqual(page.textCursor().selectedText(), "HP")
                text = page.toPlainText().splitlines()[line - 1]
                announce.assert_called_once_with(f"Match, line {line}, column 6. {text}")
                announce.reset_mock()
        QTest.keyClick(self.w.query, Qt.Key_Escape)
        self.assertIs(self.app.focusWidget(), page)
        self.assertEqual(page.textCursor().selectionStart(), 5)
        self.assertFalse(page.document().isModified())

    def test_find_miss_removes_stale_selection_and_reports_repeat(self):
        page = self.w.editor
        page.setPlainText("ALFA HP FIRST")
        page.selectAll()
        self.w.show_find()
        self.w.query.setText("QQQ")
        with patch.object(self.w, "_announce_find", create=True) as announce:
            for backwards in (False, True):
                self.assertFalse(self.w.find_next(backwards))
                self.assertFalse(page.textCursor().hasSelection())
                self.assertEqual(self.w.find_info.text(), "No matches")
                announce.assert_called_once_with("No matches")
                announce.reset_mock()
        QTest.keyClick(self.w.query, Qt.Key_Escape)
        QTest.keyClicks(page, "!")
        self.assertEqual(page.toPlainText(), "ALFA HP FIRST!")
        page.undo()
        self.assertEqual(page.toPlainText(), "ALFA HP FIRST")

    def test_find_distinguishes_columns_after_non_bmp_and_matches_actual_case(self):
        self.w.editor.setPlainText("😀 hp HP")
        self.w.show_find()
        self.w.query.setText("HP")
        self.w.match_case.setChecked(False)
        with patch.object(self.w, "_announce_find", create=True) as announce:
            for col, selected in ((3, "hp"), (6, "HP"), (3, "hp")):
                self.assertTrue(self.w.find_next())
                self.assertEqual(self.w.editor.textCursor().selectedText(), selected)
                announce.assert_called_once_with(f"Match, line 1, column {col}. 😀 hp HP")
                announce.reset_mock()

    def test_find_limits_context_and_does_not_speak_an_empty_query(self):
        self.w.editor.setPlainText("other\n" + "x" * 500 + " HP " + "y" * 500 + "\nother")
        self.w.show_find()
        with patch.object(self.w, "_announce_find", create=True) as announce:
            self.assertFalse(self.w.find_next())
            announce.assert_not_called()
            self.w.query.setText("HP")
            self.assertTrue(self.w.find_next(True))
            announce.assert_called_once()
            text = announce.call_args.args[0]
            self.assertTrue(text.startswith("Match, line 2, column 502. "))
            self.assertIn(" HP ", text)
            self.assertNotIn("other", text)
            self.assertLessEqual(len(text), 100)

    def test_find_relays_only_own_qt_description_once_and_restores_original(self):
        from PyQt5.QtDBus import QDBusMessage, QDBusVariant
        self.w.editor.setPlainText("HP")
        self.w.show_find()
        self.w.query.setAccessibleDescription("Hint")
        self.w.query.setText("HP")
        with patch("editor_workspace.QDBusConnection", create=True) as connection:
            bus = connection.return_value
            bus.baseService.return_value = ":1.25"
            self.assertTrue(self.w.find_next())
            bus.connect.assert_called_once()
            service, path, interface, member, args, signature, callback = bus.connect.call_args.args
            self.assertEqual((service, path, interface, member, args, signature),
                             (":1.25", "", "org.a11y.atspi.Event.Object", "PropertyChange",
                              ["accessible-description"], "siiv(so)"))
            path = "/org/a11y/atspi/accessible/123"
            event = QDBusMessage.createSignal(path, interface, member)
            with patch("editor_workspace.QTimer.singleShot") as later:
                callback(event)
                callback(event)
                bus.send.assert_called_once()
                later.assert_called_once()
                delay, clear = later.call_args.args
                self.assertGreater(delay, 0)
                clear()
            self.assertEqual(self.w.query.accessibleDescription(), "Hint")
            self.assertTrue(self.w.query.hasFocus())
            self.assertEqual(bus.send.call_count, 2)
            for call, text in zip(bus.send.call_args_list, ("Match, line 1, column 1. HP", "")):
                msg = call.args[0]
                self.assertEqual((msg.path(), msg.interface(), msg.member()), (path, interface, member))
                self.assertEqual(msg.arguments()[:3], ["accessible-description", 0, 0])
                payload = msg.arguments()[3]
                self.assertEqual(payload.variant() if isinstance(payload, QDBusVariant) else payload, text)

    def test_find_offline_and_late_feedback_keep_editor_usable(self):
        page = self.w.editor
        page.setPlainText("HP")
        self.w.show_find()
        self.w.query.setText("HP")
        with patch("editor_workspace.QDBusConnection", create=True) as connection:
            bus = connection.return_value
            bus.isConnected.return_value = False
            self.assertTrue(self.w.find_next())
            bus.connect.assert_not_called()
            bus.isConnected.return_value = True
            self.assertTrue(self.w.find_next())
            bus.connect.assert_called_once()
            self.w.hide_find()
            bus.connect.call_args.args[-1](None)
            bus.send.assert_not_called()
        self.assertTrue(page.hasFocus())
        self.assertEqual(page.textCursor().selectedText(), "HP")

    def test_find_wrap_case_reverse_and_replacement_is_one_undo_step(self):
        page = self.w.editor
        page.setPlainText("Cat cat\nCat")
        self.w.show_find(True)
        self.w.query.setText("Cat")
        self.assertTrue(self.w.find_next(True))
        self.assertEqual(page.textCursor().selectionStart(), 8)
        self.assertTrue(self.w.find_next())
        self.assertEqual(page.textCursor().selectionStart(), 0)
        self.w.replacement.setText("CatCat")
        self.w.replace_all()
        self.assertEqual(page.toPlainText(), "CatCat cat\nCatCat")
        page.undo()
        self.assertEqual(page.toPlainText(), "Cat cat\nCat")
        self.w.match_case.setChecked(False)
        self.w.replacement.clear()
        self.w.replace_all()
        self.assertEqual(page.toPlainText(), " \n")
        self.assertEqual(self.w.find_info.text(), "3 replacements")
        self.w.query.setText("none")
        self.assertFalse(self.w.find_next())
        self.assertEqual(self.w.find_info.text(), "No matches")

    def test_replace_one_respects_selection_and_active_tab(self):
        first = self.w.editor
        first.setPlainText("abc")
        second = self.w.new_document()
        second.setPlainText("abc abc")
        self.w.show_find(True)
        self.w.query.setText("abc")
        self.w.replacement.setText("new")
        self.w.replace_one()
        self.assertEqual(second.toPlainText(), "abc abc")
        self.w.replace_one()
        self.assertEqual(second.toPlainText(), "new abc")
        self.assertEqual(second.textCursor().selectedText(), "abc")
        self.assertEqual(first.toPlainText(), "abc")

    def test_status_matches_utf16_cursor_and_actual_encoded_file_size(self):
        page = self.w.editor
        page.setPlainText("«\n  √ »")
        page.moveCursor(QTextCursor.End)
        self.assertEqual(self.w.position.text(), "Ln 2, Col 6")
        data = self.w.transfer_bytes()
        self.assertEqual(self.w.metrics.text(), f"7 characters  ·  {len(data)} transfer bytes")
        self.assertTrue(self.w.save())
        self.assertEqual(self.w.saved.read_bytes(), data)
        page.setPlainText("😀x")
        page.moveCursor(QTextCursor.End)
        self.assertEqual(self.w.position.text(), "Ln 1, Col 3")
        self.assertIn("2 characters", self.w.metrics.text())

    def test_unicode_inside_literals_cannot_be_silently_replaced_by_qt(self):
        for symbol in ("\u00a0", "\u2028"):
            self.w.editor.setPlainText('« "a' + symbol + 'b" »')
            with self.assertRaises(Issue):
                self.w.transfer_bytes()
            with patch("dialogs.alert"):
                self.assertFalse(self.w.save())
            self.assertIn("Transfer size unavailable", self.w.metrics.text())
            self.assertEqual(self.w.editor.source_text(), '« "a' + symbol + 'b" »')

    def test_local_draft_keeps_trailing_string_spaces_and_blank_lines(self):
        draft = '«\n  "unfinished  '
        self.w.editor.setPlainText(draft)
        self.assertTrue(self.w.save())
        self.assertEqual(self.w.saved.read_bytes(), rpl('\\<<\n  "unfinished  '))
        draft += '\n\n\n'
        self.w.editor.setPlainText(draft)
        self.assertTrue(self.w.save())
        self.assertTrue(self.w.saved.read_bytes().endswith(b'  \n\n\n'))
        self.assertEqual(self.w.saved.read_bytes(), self.w.transfer_bytes())
        other = Editor(self.parent, self.folder, self.w.saved)
        self.addCleanup(other.deleteLater)
        self.assertEqual(other.editor.toPlainText(), HEADER + '\n' + draft.replace('«', r'\<<'))

    def test_plain_angles_in_complete_and_unfinished_drafts_preserve_literals(self):
        body = '<< " << >> " @ >> @ \'<<\' \\<< 1 \\>> >>'
        self.w.editor.setPlainText(body)
        expected = rpl('\\<< " << >> " @ >> @ \'<<\' \\<< 1 \\>> \\>>')
        self.assertEqual(self.w.transfer_bytes(), expected)
        self.assertIn(f"{len(expected)} transfer bytes", self.w.metrics.text())
        self.assertTrue(self.w.save())
        self.assertEqual(self.w.saved.read_bytes(), expected)
        self.w.editor.setPlainText('<< @ unfinished')
        self.assertTrue(self.w.save())
        self.assertEqual(self.w.saved.read_bytes(), rpl(r"\<< @ unfinished"))

    def test_incompatible_header_refuses_new_glyph_and_bare_angle_conversions(self):
        header = "%%HP: T(0)A(D)F(.);"
        for program in ("« 1 »", "<< 1 >>"):
            self.w.editor.setPlainText(header + "\n" + program)
            with self.assertRaisesRegex(Issue, "T\\(3\\)"):
                self.w.transfer_bytes()
            with patch("dialogs.alert"):
                self.assertFalse(self.w.save())
        self.w.editor.setPlainText(header + '\n" << >> "')
        self.assertEqual(self.w.transfer_bytes(), (header + '\n" << >> "\n').encode())

    def test_toolbar_insertion_undo_templates_and_font_preference(self):
        original = self.w.editor
        original.setPlainText("")
        self.w.symbol_bar.actions()[0].trigger()
        self.assertEqual(original.toPlainText(), "«")
        original.undo()
        self.assertEqual(original.toPlainText(), "")
        self.w.template_menu.actions()[2].trigger()
        self.assertEqual(self.w.editor.toPlainText(), templates()[2].source)
        self.assertTrue(self.w.editor.document().isModified())
        self.assertEqual(original.toPlainText(), "")
        self.w.font_control.setValue(18)
        self.assertEqual(original.font_size(), 18)
        self.assertEqual(self.w.editor.font_size(), 18)
        self.assertEqual(self.parent.preferences.value("editor/fontSize", type=int), 18)

    def test_linux_shortcuts_no_accidental_clipboard_edits_in_source(self):
        page = self.w.editor
        page.setPlainText("hello world")
        page.setFocus()
        QTest.keyClick(page, Qt.Key_F, Qt.ControlModifier)
        self.assertFalse(self.w.find_bar.isHidden())
        self.w.query.setText("find me")
        QTest.keyClick(self.w.query, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(self.w.query, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(self.app.clipboard().text(), "find me")
        QTest.keyClick(self.w.query, Qt.Key_Escape)
        self.assertTrue(self.w.find_bar.isHidden())
        self.w.name.setFocus()
        QTest.keyClick(self.w.name, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(self.w.name, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(self.w.name.text(), "find me")
        self.assertEqual(page.toPlainText(), "hello world")
        page.setFocus()
        QTest.keyClick(page, Qt.Key_N, Qt.ControlModifier)
        self.assertEqual(self.w.tabs.count(), 2)
        QTest.keyClick(self.w.editor, Qt.Key_W, Qt.ControlModifier)
        self.assertEqual(self.w.tabs.count(), 1)

    def test_linux_save_as_and_open_shortcuts(self):
        page = self.w.editor
        dest = self.folder / "SHORT.rpl"
        with patch("editor_workspace.FileChooser.getSaveFileName", return_value=(str(dest), "")):
            QTest.keyClick(page, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(self.w.source, dest)
        other = self.folder / "OTHER.rpl"
        other.write_bytes(rpl("8"))
        with patch("editor_workspace.FileChooser.getOpenFileNames", return_value=([str(other)], "")):
            QTest.keyClick(page, Qt.Key_O, Qt.ControlModifier)
        self.assertEqual(self.w.source, other)
        self.assertEqual(self.w.tabs.count(), 2)

    def test_run_and_send_emit_current_buffer_only(self):
        runs, sends = QSignalSpy(self.w.runRequested), QSignalSpy(self.w.sendRequested)
        self.w.new_document(templates()[1])
        draft = self.w.editor.toPlainText()
        self.w.send_btn.click()
        self.w.run_btn.click()
        self.assertEqual((len(runs), len(sends)), (1, 1))
        self.assertTrue(self.w.editor.document().isModified())
        self.assertEqual(self.w.editor.toPlainText(), draft)
        self.assertFalse(list(self.folder.glob("*.rpl")))
