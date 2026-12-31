# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Drive transfer, archive selection and read-only recovery through the Qt window."""
import os
from pathlib import Path
import tempfile
from threading import get_ident
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import Qt, QThread
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QDialog
from core import Demo, Issue, Listing, backup, rpl
from dialogs import RunProgramDialog
from link48 import Window, app_setup
from transfer_dialogs import ObjectSelection


class TransferWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.w = Window(self.folder)
        self.w.show()
        self.addCleanup(self.w.close)
        self.alert = self.enterContext(patch("link48.alert", return_value=True))
        self.app.processEvents()

    def wait(self):
        for _ in range(150):
            QTest.qWait(10)
            if not self.w.busy:
                return
        self.fail(self.w.log.toPlainText())

    def send(self):
        self.w.pc.selectRow(1)
        with patch("link48.QInputDialog.getText", return_value=("TEST", True)):
            self.w.send_btn.click()
        self.wait()

    def test_transfer_progress_and_completion_run_on_gui_thread(self):
        gui_thread = get_ident()
        log_threads = []
        # Observe the thread that actually updates the widget.
        self.w.log.textChanged.connect(lambda: log_threads.append(get_ident()), Qt.DirectConnection)
        for fail in (False, True):
            with self.subTest(fail=fail):
                log_threads.clear()
                worker_threads, callbacks = [], []

                def work(progress):
                    worker_threads.append((get_ident(), QThread.currentThread().eventDispatcher() is not None))
                    progress("Transfer progress")
                    if fail:
                        raise Issue("Transfer failed")
                    return "Transfer completed"

                self.w.run_job("Starting transfer", work,
                               lambda result: callbacks.append(("success", result, get_ident())),
                               on_error=lambda error: callbacks.append(("error", error, get_ident())))
                self.wait()
                self.assertEqual(len(worker_threads), 1)
                worker_thread, has_dispatcher = worker_threads[0]
                self.assertNotEqual(worker_thread, gui_thread)
                self.assertTrue(has_dispatcher)
                self.assertIn("Transfer progress", self.w.log.toPlainText())
                self.assertEqual(log_threads, [gui_thread, gui_thread])
                expected = ("error", "Transfer failed") if fail else ("success", "Transfer completed")
                self.assertEqual(callbacks, [(*expected, gui_thread)])

    def test_optional_readback_and_verified_status(self):
        with patch.object(self.w.demo, "get", wraps=self.w.demo.get) as get:
            self.send()
            self.assertIn("Transfer completed", self.w.log.toPlainText())
            get.assert_not_called()
            self.w.demo.data.pop("TEST")
            self.w.show_list(self.w.demo.listing())
            self.w.verify_action.setChecked(True)
            self.send()
            get.assert_called_once_with("TEST")
        self.assertIn("Transfer verified", self.w.log.toPlainText())
        self.assertFalse(self.w.inspect_action.isEnabled())

    def test_acknowledged_program_with_binary_reply_explains_delivery_in_dialog_and_log(self):
        source = rpl(r"\<< 37 \>>")
        notice = ("TEST: Transfer completed. The calculator returned a binary object, so 48Link could not "
                  "verify the original User RPL text. Check the object on the calculator before sending again.")
        self.w.verify_action.setChecked(True)
        with patch.object(self.w.demo, "get", return_value=b"HPHP48-R\x01\x02\x03"), \
                patch.object(self.w.demo, "send", wraps=self.w.demo.send) as send, \
                patch("link48.QInputDialog.getText", return_value=("TEST", True)):
            self.w.send_snapshot(source, "test.rpl", "TEST", self.w)
            self.wait()
            send.assert_called_once_with("TEST", source)
        self.assertTrue(self.w.inspect_action.isEnabled())
        self.assertIn(source, self.w.pending_uploads.values())
        self.assertNotIn("Transfer verified", self.w.log.toPlainText())
        self.alert.assert_called_once_with(self.w, "Upload verification", notice)
        self.assertTrue(self.w.log.toPlainText().splitlines()[-1].endswith(notice))

    def test_binary_reply_during_inspection_does_not_confirm_a_lost_ack(self):
        original = self.w.demo.send

        def lose_ack(name, data):
            original(name, data)
            raise Issue("missing acknowledgment")

        with patch.object(self.w.demo, "send", side_effect=lose_ack) as send:
            self.send()
            self.assertIn("Upload outcome unknown", self.w.log.toPlainText())
            self.assertNotIn("Transfer completed", self.w.log.toPlainText())
            self.w.log.clear()
            self.alert.reset_mock()
            with patch.object(self.w.demo, "get", return_value=b"HPHP48-R\x01\x02\x03"), \
                    patch("link48.QInputDialog.getItem", return_value=("TEST", True)):
                self.w.inspect_previous()
                self.wait()
            send.assert_called_once()
        self.alert.assert_called_once()
        for text in (self.alert.call_args.args[2], self.w.log.toPlainText()):
            self.assertIn("Verification unavailable", text)
            self.assertNotIn("Transfer completed", text)
        self.assertTrue(self.w.inspect_action.isEnabled())

    def test_other_unavailable_checks_do_not_claim_binary_return_of_a_program(self):
        program = rpl(r"\<< 37 \>>")
        binary = b"HPHP48-R\x01\x02\x03"
        self.w.verify_action.setChecked(True)
        for index, (source, reply) in enumerate((
            (binary, program), (program, b"unknown"), (program, program.replace(b"A(D)", b"A(R)")),
            (rpl("37"), binary), (rpl(r"\<< 37"), binary), (program.replace(b"T(3)", b"T(1)"), binary),
        )):
            with self.subTest(index=index):
                self.w.log.clear()
                self.alert.reset_mock()
                name = f"OBJ{index}"
                with patch.object(self.w.demo, "get", return_value=reply), \
                        patch.object(self.w.demo, "send", wraps=self.w.demo.send) as send, \
                        patch("link48.QInputDialog.getText", return_value=(name, True)):
                    self.w.send_snapshot(source, "fixture", name, self.w)
                    self.wait()
                    send.assert_called_once_with(name, source)
                self.alert.assert_called_once()
                for text in (self.alert.call_args.args[2], self.w.log.toPlainText().splitlines()[-1]):
                    self.assertIn("Verification unavailable", text)
                    self.assertNotIn("Transfer completed", text)

    def test_ambiguous_ack_recovered_read_only_and_bound_to_target(self):
        original = self.w.demo.send
        def accept_then_interrupt(name, data):
            original(name, data)
            raise Issue("missing acknowledgment")
        with patch.object(self.w.demo, "send", side_effect=accept_then_interrupt) as send:
            self.send()
            self.assertTrue(self.w.inspect_action.isEnabled())
            self.w.port.setCurrentIndex(self.w.port.findData("physical"))
            self.assertFalse(self.w.inspect_action.isEnabled())
            self.w.port.setCurrentIndex(self.w.port.findData("demo"))
            with patch("link48.QInputDialog.getItem", return_value=("TEST", True)):
                self.w.inspect_action.trigger()
                self.wait()
            send.assert_called_once()
        self.assertIn("Transfer verified", self.w.log.toPlainText())
        self.assertFalse(self.w.inspect_action.isEnabled())

    def test_failed_and_unavailable_get_remain_inspectable(self):
        self.w.verify_action.setChecked(True)
        with patch.object(self.w.demo, "get", return_value=rpl(r"\<< DROP \>>")):
            self.send()
        self.assertIn("Verification failed", self.w.log.toPlainText())
        self.assertTrue(self.w.inspect_action.isEnabled())
        with patch("link48.QInputDialog.getItem", return_value=("TEST", True)), \
                patch.object(self.w.demo, "get", side_effect=Issue("GET interrupted")):
            self.w.inspect_previous()
            self.wait()
        self.assertIn("Verification unavailable", self.w.log.toPlainText())
        self.assertTrue(self.w.inspect_action.isEnabled())

    def test_compromised_or_changed_receive_never_publishes_local_file(self):
        self.w.hp.selectRow(0)
        self.w.demo.data.pop(self.w.hp.item(0, 0).text())
        before = set(self.folder.iterdir())
        self.w.get_btn.click()
        self.wait()
        self.assertEqual(set(self.folder.iterdir()), before)
        self.assertIn("selected object or directory changed", self.w.log.toPlainText())

    def test_restore_preview_refusal_then_selected_verified_restore(self):
        source = Demo()
        source.send("MISSING", rpl(r"\<< 1 \>>"))
        path = backup(source, self.folder)
        before = dict(self.w.demo.data)
        def select_one(dialog):
            self.assertFalse(dialog.review.isEnabled())
            for row in range(dialog.table.rowCount()):
                item = dialog.table.item(row, 0)
                if item.text() == "MISSING":
                    item.setCheckState(Qt.Checked)
                else:
                    self.assertFalse(item.flags() & Qt.ItemIsUserCheckable)
            self.assertTrue(dialog.review.isEnabled())
            return QDialog.Accepted
        with patch.object(self.w, "choose_archive", return_value=path), patch.object(ObjectSelection, "exec_", select_one):
            self.alert.return_value = False
            self.w.restore_action.trigger()
            self.wait()
            self.assertEqual(self.w.demo.data, before)
            self.alert.return_value = True
            self.w.restore_action.trigger()
            self.wait()
        self.assertEqual(self.w.demo.data, {**before, "MISSING": source.data["MISSING"]})
        self.assertIn("Restored and verified: MISSING", self.w.log.toPlainText())

    def test_invalid_archive_keeps_connection_and_refuses_preview(self):
        path = self.folder / "bad.zip"
        path.write_bytes(b"not an archive")
        before = dict(self.w.demo.data)
        with patch.object(self.w, "choose_archive", return_value=path), patch.object(ObjectSelection, "exec_") as preview:
            self.w.restore_action.trigger()
            self.wait()
            self.w.check_archive_action.trigger()
            self.wait()
            preview.assert_not_called()
        self.assertIs(self.w.link, self.w.demo)
        self.assertEqual(before, self.w.demo.data)
        self.assertIn("Cannot verify", self.w.log.toPlainText())

    def test_ambiguous_restore_can_be_inspected_without_a_second_send(self):
        source = Demo()
        source.send("EXTRA", rpl(r"\<< 7 \>>"))
        path = backup(source, self.folder)
        real_send = self.w.demo.send

        def accept_no_ack(name, data):
            real_send(name, data)
            raise Issue("lost last acknowledgment")

        def select_extra(dialog):
            for row in range(dialog.table.rowCount()):
                item = dialog.table.item(row, 0)
                if item.text() == "EXTRA":
                    item.setCheckState(Qt.Checked)
            return QDialog.Accepted

        with patch.object(self.w, "choose_archive", return_value=path), patch.object(ObjectSelection, "exec_", select_extra), \
                patch.object(self.w.demo, "send", side_effect=accept_no_ack) as send:
            self.w.restore_action.trigger()
            self.wait()
            self.assertTrue(self.w.inspect_action.isEnabled())
            with patch("link48.QInputDialog.getItem", return_value=("EXTRA", True)):
                self.w.inspect_action.trigger()
                self.wait()
            send.assert_called_once()
        self.assertFalse(self.w.inspect_action.isEnabled())
        self.assertEqual(self.w.demo.data["EXTRA"], source.data["EXTRA"])

    def test_cleanup_review_only_accepts_one_matching_object(self):
        rows = (("LRAAAAAA", "Program", "Matches", True), ("LRBBBBBB", "Driver", "Matches", True),
                ("LRXXXXXX", "", "No journal", False))
        dialog = ObjectSelection(self.w, "Review", "Profile", rows, single=True)
        self.assertFalse(dialog.review.isEnabled())
        for i in (0, 1):
            dialog.table.item(i, 0).setCheckState(Qt.Checked)
        self.assertEqual(dialog.selected_names(), ("LRBBBBBB",))
        self.assertFalse(dialog.table.item(2, 0).flags() & Qt.ItemIsUserCheckable)
        dialog.reject()

    def test_receive_accepts_a_known_row_but_refuses_ambiguous_directory_headers(self):
        original = self.w.demo.listing()
        name = original.items[0].name
        for problem, expected in (("{ HOME OTHER }", False), ("unrecognized row", True)):
            listing = Listing(original.items, original.path, (problem,))
            self.w.show_list(listing)
            self.w.hp.selectRow(0)
            with patch.object(self.w.demo, "listing", return_value=listing):
                self.w.get_btn.click()
                self.wait()
            self.assertEqual((self.folder / (name + ".rpl")).exists(), expected)

    def test_cleanup_confirmation_waits_for_stable_live_pixels(self):
        dialog = RunProgramDialog(self.w, cleanup=True)
        a = ["#" * 131] + ["." * 131] * 63
        b = a[::-1]
        with patch("dialogs.monotonic", side_effect=[1.0, 1.1, 2.0, 2.1, 2.9]):
            dialog.show_frame(a)
            dialog.show_frame(a)
            self.assertFalse(dialog.ready.isEnabled())
            dialog.show_frame(a)
            self.assertTrue(dialog.ready.isEnabled())
            dialog.ready.setChecked(True)
            dialog.show_frame(b)
            self.assertFalse(dialog.ready.isChecked() or dialog.ready.isEnabled())
            dialog.show_frame(b)
            self.assertTrue(dialog.ready.isEnabled())
        dialog.reject()
