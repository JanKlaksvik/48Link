# SPDX-License-Identifier: GPL-3.0-only
"""Main-window resize target and workspace layout on a disposable profile."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSize, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAction, QApplication, QLabel, QPushButton, QSizeGrip

from link48 import Window, current


class WindowResizingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix="48link-resizing-")))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(root), "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_DATA_HOME": str(root / "data"), "XDG_CACHE_HOME": str(root / "cache"),
            "GTK_THEME": "Adwaita:dark",
        }))
        self.enterContext(patch("link48.ports", return_value=[]))
        self.app = QApplication.instance() or QApplication([])
        self.window = Window(root / "programs")
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.addCleanup(self.app.appearance.select, self.app.appearance.mode)
        self.window.show()
        self.app.processEvents()

    def resize_to(self, width, height):
        size = QSize(width, height)
        self.window.resize(size)
        QTest.qWait(10)
        self.assertEqual(self.window.size(), size)

    def grip(self):
        grips = self.window.findChildren(QSizeGrip)
        self.assertEqual(len(grips), 1)
        return grips[0]

    def test_whole_corner_target_is_hit_testable_after_resizing(self):
        grip = self.grip()
        for width, height in ((1100, 720), (640, 480), (1000, 640)):
            with self.subTest(size=(width, height)):
                self.resize_to(width, height)
                self.assertTrue(grip.isVisible())
                self.assertEqual(grip.size(), QSize(20, 20))
                self.assertEqual(grip.cursor().shape(), Qt.SizeFDiagCursor)
                corner = grip.mapTo(self.window, grip.rect().bottomRight())
                self.assertLessEqual((self.window.rect().bottomRight() - corner).manhattanLength(), 4)
                for point in (grip.rect().center(), grip.rect().topLeft(), grip.rect().topRight(),
                              grip.rect().bottomLeft(), grip.rect().bottomRight()):
                    self.assertIs(self.window.childAt(grip.mapTo(self.window, point)), grip)

    def test_maximized_and_fullscreen_hide_the_grip_and_restore_brings_it_back(self):
        grip = self.grip()
        for change, visible in ((self.window.showMaximized, False), (self.window.showNormal, True),
                                (self.window.showFullScreen, False), (self.window.showMaximized, False),
                                (self.window.showNormal, True)):
            with self.subTest(state=change.__name__):
                change()
                self.app.processEvents()
                self.assertEqual(grip.isVisible(), visible)

    def test_right_docked_calculator_leaves_resize_target_clear(self):
        w = self.window
        self.resize_to(1100, 720)
        w.port.setCurrentIndex(w.port.findData("emulator"))
        w.open_panel()
        dock = w.calculator_panel
        dock.setFloating(False)
        self.app.processEvents()
        self.assertTrue(dock.isVisible())
        self.assertEqual(w.dockWidgetArea(dock), Qt.RightDockWidgetArea)
        grip = self.grip()
        self.assertLess(dock.mapTo(w, dock.rect().bottomRight()).y(),
                        grip.mapTo(w, grip.rect().topLeft()).y())
        self.assertIs(w.childAt(grip.mapTo(w, grip.rect().bottomRight())), grip)

    def test_grip_mark_remains_visible_as_appearance_changes(self):
        grip = self.grip()
        for mode in ("light", "dark", "system"):
            with self.subTest(mode=mode):
                next(a for a in self.window.findChildren(QAction) if a.data() == mode).trigger()
                self.app.processEvents()
                image = grip.grab().toImage()
                # Sample inside the target so a contrasting outer border alone cannot pass.
                levels = [image.pixelColor(x, y).lightness()
                          for y in range(2, image.height() - 2) for x in range(2, image.width() - 2)]
                self.assertGreater(max(levels) - min(levels), 40)

    def test_compact_workspace_reaches_controls_in_all_connection_modes(self):
        w = self.window
        controls = (w.connect_btn, w.refresh_btn, w.pc, w.open_btn, w.new_btn, w.edit_btn,
                    w.hp, w.send_btn, w.get_btn, w.backup_btn, w.log)
        self.resize_to(520, 320)
        for mode, extra in (("demo", (w.library_btn,)), ("physical", (w.serial_port, w.scan_btn)),
                            ("emulator", (w.setup_btn, w.start_emulator_btn, w.stop_emulator_btn,
                                          w.panel_btn, w.mode_combo))):
            with self.subTest(mode=mode):
                w.port.setCurrentIndex(w.port.findData(mode))
                QTest.qWait(10)
                self.assertEqual(w.size(), QSize(520, 320))
                scroll = w.workspace_scroll
                self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
                for control in controls + extra:
                    with self.subTest(widget=control):
                        if control is w.log:
                            # ensureWidgetVisible scrolls a text edit to its caret.
                            scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                        elif control is w.serial_port:
                            # Editable combos also scroll to their caret. Use Qt's normal focus margins.
                            scroll.ensureWidgetVisible(control)
                        else:
                            scroll.ensureWidgetVisible(control, 0, 0)
                        self.app.processEvents()
                        self.assertTrue(control.isVisible())
                        origin = scroll.viewport().mapFromGlobal(control.mapToGlobal(QPoint()))
                        rect = QRect(origin, control.size())
                        self.assertTrue(scroll.viewport().rect().contains(rect), rect)
                        hit = w.childAt(control.mapTo(w, control.rect().center()))
                        self.assertTrue(hit is control or (hit is not None and control.isAncestorOf(hit)))

    def test_wide_emulator_buttons_stack_and_return_to_a_row(self):
        w = self.window
        buttons = (w.setup_btn, w.start_emulator_btn, w.stop_emulator_btn)
        w.port.setCurrentIndex(w.port.findData("emulator"))
        # Minimum widths measured in the strict Ubuntu 24.04 guest.
        for button, width in zip(buttons, (155, 148, 145)):
            button.setMinimumWidth(width)
        self.resize_to(520, 320)
        # Switching target and resizing together queues a second layout request
        # for the scroll area after the button geometry has already changed.
        self.app.processEvents()
        self.assertEqual(w.workspace_scroll.horizontalScrollBar().maximum(), 0)
        for first, second in zip(buttons, buttons[1:]):
            self.assertLess(first.geometry().bottom(), second.y())
        self.resize_to(1100, 720)
        for first, second in zip(buttons, buttons[1:]):
            self.assertLess(first.geometry().right(), second.x())

    def test_tab_traversal_scrolls_to_lower_controls_in_compact_layout(self):
        w = self.window
        self.resize_to(520, 320)
        w.port.setFocus(Qt.TabFocusReason)
        self.app.processEvents()
        self.assertIs(w.focusWidget(), w.port)
        scroll = w.workspace_scroll
        initial_scroll = scroll.verticalScrollBar().value()
        for _ in range(32):
            focus = w.focusWidget()
            if focus is w.backup_btn:
                break
            self.assertIsNotNone(focus)
            QTest.keyClick(focus, Qt.Key_Tab)
            self.app.processEvents()
        self.assertIs(w.focusWidget(), w.backup_btn)
        self.assertGreater(scroll.verticalScrollBar().value(), initial_scroll)
        center = w.backup_btn.mapToGlobal(w.backup_btn.rect().center())
        self.assertTrue(scroll.viewport().rect().contains(scroll.viewport().mapFromGlobal(center)))

    def test_status_change_at_fixed_width_reflows_the_banner_and_widening_restores_it(self):
        w = self.window
        banner = w.state.parentWidget()
        brand = banner.findChild(QLabel, "brand")
        help_button = banner.findChild(QPushButton)
        self.resize_to(520, 320)
        w.state.setText("Switching calculator mode")
        QTest.qWait(10)
        self.assertEqual(w.size(), QSize(520, 320))
        self.assertEqual(w.workspace_scroll.horizontalScrollBar().maximum(), 0)
        self.assertLess(brand.geometry().bottom(), w.state.y())
        self.assertGreaterEqual(w.state.width(), w.state.sizeHint().width())
        self.assertLess(w.state.geometry().right(), help_button.x())
        viewport = w.workspace_scroll.viewport()
        for control in (brand, w.state, help_button):
            bounds = QRect(viewport.mapFromGlobal(control.mapToGlobal(QPoint())), control.size())
            self.assertTrue(viewport.rect().contains(bounds), bounds)
        self.resize_to(1100, 720)
        self.assertLess(brand.geometry().right(), w.state.x())
        self.assertLess(w.state.y(), brand.geometry().bottom())
        self.assertLess(brand.y(), w.state.geometry().bottom())

    def test_narrow_then_wide_preserves_selection_and_original_side_by_side_panes(self):
        w = self.window
        self.resize_to(1100, 720)
        w.pc.selectRow(1)
        chosen = current(w.pc)
        self.assertIsNotNone(chosen)
        self.resize_to(640, 480)
        self.assertLess(w.pc.mapTo(w, w.pc.rect().bottomLeft()).y(), w.hp.mapTo(w, QPoint()).y())
        self.resize_to(1100, 720)
        self.assertLess(w.pc.mapTo(w, w.pc.rect().topRight()).x(), w.hp.mapTo(w, QPoint()).x())
        self.assertEqual(current(w.pc), chosen)
        self.assertEqual(w.workspace_scroll.verticalScrollBar().maximum(), 0)


if __name__ == "__main__":
    unittest.main()
