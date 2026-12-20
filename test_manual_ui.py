# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Modeless Help integration, offline navigation and display in the Qt reader."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QColor, QImage, QPalette, QTextDocument
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from link48 import Window, app_setup
from manual_viewer import ManualViewer


class ManualUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or app_setup()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "manual"
        english = self.root / "en"
        english.mkdir(parents=True)
        (self.root / "assets").mkdir()
        self.add_page(english, "index.html", "Contents", '<a href="01-basics.html">Read Basics</a>')
        self.add_page(english, "01-basics.html", "Getting started",
                      '<p>Body sample. <code>DROP</code></p><img src="../assets/wide.png" alt="Example">'
                      + "<p>Other text.</p>" * 80 + '<h2 id="recovery">Restore</h2>'
                      + '<p>Review the saved checksum.</p><a href="02-editor.html">Editor</a>')
        self.add_page(english, "02-editor.html", "Editor", '<p>Use the active tab.</p>')
        (self.root / "manual.css").write_text(
            "body {color: #132d40} @media print {body {color: black}}", encoding="utf-8")
        img = QImage(900, 300, QImage.Format_RGB32)
        img.fill(Qt.green)
        self.assertTrue(img.save(str(self.root / "assets" / "wide.png")))
        self.viewer = self.new_viewer()
        self.viewer.show()
        self.app.processEvents()

    def add_page(self, folder, name, title, body):
        (folder / name).write_text(
            '<!doctype html><html><head><link rel="stylesheet" href="../manual.css"></head>'
            f'<body><nav>Repeated navigation</nav><main><h1>{title}</h1>{body}</main></body></html>',
            encoding="utf-8")

    def new_viewer(self, locale="en"):
        viewer = ManualViewer(root=self.root, locale=locale)
        self.addCleanup(viewer.close)
        self.addCleanup(viewer.deleteLater)
        return viewer

    def test_search_heading_and_body_keyboard_navigation(self):
        v = self.viewer
        self.assertEqual(v.contents.count(), 3)
        v.search.setText("REVIEW checksum")
        self.assertEqual(v.contents.count(), 1)
        self.assertIn("Restore", v.contents.item(0).text())
        v.search.setFocus()
        QTest.keyClick(v.search, Qt.Key_Return)
        self.assertEqual(v.current_page, "01-basics.html")
        self.assertGreater(v.browser.verticalScrollBar().value(), 0)
        v.search.setText("repeated navigation")
        self.assertEqual(v.contents.count(), 0)
        self.assertTrue(v.empty.isVisible())
        v.search.clear()
        self.assertEqual(v.contents.count(), 3)
        self.assertEqual(v.contents.currentRow(), 1)

    def test_chapter_links_history_and_boundaries(self):
        v = self.viewer
        self.assertFalse(v.previous_button.isEnabled())
        self.assertFalse(v.back_button.isEnabled())
        link = v.browser.document().find("Read Basics")
        link.setPosition(link.selectionStart() + 1)
        position = v.browser.cursorRect(link).center()
        self.assertEqual(v.browser.anchorAt(position), "01-basics.html")
        QTest.mouseClick(v.browser.viewport(), Qt.LeftButton, pos=position)
        v.browser.anchorClicked.emit(QUrl("#recovery"))
        anchor_position = v.browser.verticalScrollBar().value()
        self.assertGreater(anchor_position, 0)
        v.next_button.click()
        self.assertEqual(v.current_page, "02-editor.html")
        self.assertFalse(v.next_button.isEnabled())
        v.back_button.click()
        self.assertEqual(v.current_page, "01-basics.html")
        self.assertEqual(v.browser.verticalScrollBar().value(), anchor_position)
        v.forward_button.click()
        self.assertEqual(v.current_page, "02-editor.html")
        v.previous_button.click()
        self.assertFalse(v.forward_button.isEnabled())
        self.assertEqual(v.browser.verticalScrollBar().value(), 0)

    def test_only_bundled_pages_images_and_stylesheet_can_be_opened(self):
        v = self.viewer
        doc = v.browser.document()
        real_image = self.root / "assets" / "wide.png"
        external = self.root.parent / "outside.png"
        external.write_bytes(real_image.read_bytes())
        escaped = self.root / "assets" / "symlink.png"
        escaped.symlink_to(external)
        for link in ("https://example.invalid/", "/etc/passwd", "../assets/wide.png",
                     "file://unrelated/01-basics.html", "01-basics.html?source=other"):
            with self.subTest(link=link):
                v.browser.anchorClicked.emit(QUrl(link))
                self.assertEqual(v.current_page, "index.html")
        for path in (external, escaped):
            image = doc.resource(QTextDocument.ImageResource, QUrl.fromLocalFile(str(path)))
            self.assertTrue(image.isNull())
        self.assertEqual(doc.loadResource(QTextDocument.ImageResource, QUrl("../assets/wide.png")).width(), 900)
        self.assertIn(b"monospace", bytes(doc.loadResource(QTextDocument.StyleSheetResource, QUrl("../manual.css"))))
        self.assertFalse(v.browser.openExternalLinks())

    def test_text_size_and_theme_apply_to_body_heading_and_code(self):
        v = self.viewer
        v.open_page("01-basics.html")
        doc = v.browser.document()

        def fmt(word):
            cursor = doc.find(word)
            self.assertFalse(cursor.isNull())
            return cursor.charFormat()

        sizes = [fmt(word).fontPointSize() for word in ("Body sample", "Getting started", "DROP")]
        v.text_size.setValue(v.text_size.value() + 3)
        for word, before in zip(("Body sample", "Getting started", "DROP"), sizes):
            self.assertGreater(fmt(word).fontPointSize(), before)
        original = self.app.palette()
        self.addCleanup(self.app.setPalette, original)
        for bg, fg in (("#202020", "#f0f0f0"), ("#ffffff", "#101010")):
            palette = QPalette(original)
            palette.setColor(QPalette.Base, QColor(bg))
            palette.setColor(QPalette.Text, QColor(fg))
            self.app.setPalette(palette)
            self.app.processEvents()
            self.assertEqual(fmt("Getting started").foreground().color(), QColor(fg))
            self.assertEqual(fmt("DROP").foreground().color(), QColor(fg))
        self.assertEqual(v.current_page, "01-basics.html")

    def test_wide_screenshot_fits_on_resize(self):
        v = self.viewer
        v.open_page("01-basics.html")

        def image_size():
            block = v.browser.document().begin()
            while block.isValid():
                it = block.begin()
                while not it.atEnd():
                    fmt = it.fragment().charFormat()
                    if fmt.isImageFormat():
                        return fmt.toImageFormat().width(), fmt.toImageFormat().height()
                    it += 1
                block = block.next()
            self.fail("Bundled screenshot was not rendered")

        wide, _ = image_size()
        v.resize(670, 500)
        QTest.qWait(20)
        narrow, height = image_size()
        self.assertLess(narrow, wide)
        self.assertLessEqual(narrow, v.browser.viewport().width())
        self.assertAlmostEqual(narrow / 3, height, delta=1)

    def test_manual_language_fallback_requires_the_same_chapters(self):
        fr = self.root / "fr"
        fr.mkdir()
        self.add_page(fr, "index.html", "Sommaire", "")
        self.assertIn("Contents", self.new_viewer("fr_CA").browser.toPlainText())
        self.add_page(fr, "01-basics.html", "Introduction", "")
        self.add_page(fr, "02-editor.html", "Éditeur", "")
        self.assertIn("Sommaire", self.new_viewer("fr_CA").browser.toPlainText())
        self.assertIn("Contents", self.new_viewer("../fr").browser.toPlainText())

    def test_help_menu_opens_one_modeless_reader_and_reopens_current_chapter(self):
        folder = self.root.parent / "programs"
        w = Window(folder)
        self.addCleanup(w.close)
        help_menu = next(action.menu() for action in w.menuBar().actions() if action.text() == "Help")
        self.assertIn(w.manual_action, help_menu.actions())
        self.assertEqual(w.manual_action.text(), "User Manual")
        with patch("manual_viewer.MANUAL_ROOT", self.root):
            w.manual_action.trigger()
            window = w.manual_window
            self.assertTrue(window.isVisible())
            self.assertFalse(window.isModal())
            window.next_button.click()
            window.close()
            w.manual_action.trigger()
            self.assertIs(w.manual_window, window)
            self.assertTrue(window.isVisible())
            self.assertEqual(window.current_page, "01-basics.html")
