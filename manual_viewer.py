# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Read the bundled HTML manual in Qt, with local navigation and full-text chapter search."""
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import re
import unicodedata

from PyQt5.QtCore import QByteArray, QLocale, Qt, QTimer, QUrl
from PyQt5.QtGui import QFont, QImage, QKeySequence, QPalette, QTextCursor, QTextDocument
from PyQt5.QtWidgets import (QAction, QApplication, QDialog, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSpinBox,
                             QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from i18n import translate


MANUAL_ROOT = Path(__file__).with_name("manual")
DEFAULT_POINTS = 12


def _fold(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


class _IndexText(HTMLParser):
    """Index visible prose by section, excluding the repeated navigation and CSS."""
    def __init__(self):
        super().__init__()
        self.title = []
        self.sections = [("", [], [])]
        self._ignored = []
        self._heading = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "style", "script", "nav", "footer"):
            self._ignored.append(tag)
        if self._ignored:
            return
        if tag in ("h1", "h2", "h3"):
            self._heading = tag
            if tag != "h1":
                self.sections.append((dict(attrs).get("id", ""), [], []))
        elif tag == "img":
            self.sections[-1][2].append(dict(attrs).get("alt", ""))

    def handle_endtag(self, tag):
        if self._ignored and self._ignored[-1] == tag:
            self._ignored.pop()
        if self._heading == tag:
            self._heading = ""

    def handle_data(self, data):
        if self._ignored:
            return
        self.sections[-1][2].append(data)
        if self._heading == "h1":
            self.title.append(data)
        elif self._heading:
            self.sections[-1][1].append(data)


@dataclass
class _Page:
    path: Path
    html: str
    title: str
    sections: tuple
    searchable: str


def _qt_html(html):
    # Qt 5 treats HTML5 figure/caption tags as inline content.
    html = re.sub(r"<figure\b[^>]*>", "<div>", html, flags=re.I)
    html = re.sub(r"</figure>", "</div>", html, flags=re.I)
    html = re.sub(r"<figcaption\b[^>]*>", '<p class="caption">', html, flags=re.I)
    return re.sub(r"</figcaption>", "</p>", html, flags=re.I)


def _pages(root, locale):
    english = root / "en"
    chapters = sorted(p.name for p in english.glob("[0-9][0-9]-*.html"))
    names = ["index.html", *chapters]
    for language in dict.fromkeys((locale, locale.partition("_")[0], "en")):
        if not re.fullmatch(r"[A-Za-z0-9_]+", language):
            continue
        folder = (root / language).resolve()
        if folder.parent != root:
            continue
        if not all((folder / n).resolve().parent == folder and (folder / n).is_file() for n in names):
            continue
        result = {}
        for name in names:
            path = folder / name
            parser = _IndexText()
            html = path.read_text(encoding="utf-8")
            parser.feed(html)
            parser.close()
            title = " ".join("".join(parser.title).split()) or path.stem
            sections = tuple((anchor, " ".join("".join(heading).split()), _fold(" ".join(body)))
                             for anchor, heading, body in parser.sections)
            searchable = _fold(" ".join((name[:2] if name != "index.html" else "", title,
                                         *(body for _, _, body in sections))))
            result[name] = _Page(path, _qt_html(html), title, sections, searchable)
        return result
    return {}


class _LocalDocument(QTextDocument):
    """Serve the manual's one stylesheet and its PNG assets from the bundle."""
    def __init__(self, browser, root):
        super().__init__(browser)
        self.root = root
        self.reader_css = ""

    def loadResource(self, kind, url):
        url = self.baseUrl().resolved(url)
        if url.isLocalFile() and not url.host() and not url.hasQuery():
            path = Path(url.toLocalFile()).resolve()
            if kind == QTextDocument.ImageResource and path.suffix.lower() == ".png":
                if path.is_relative_to(self.root / "assets") and path.is_file():
                    return QImage(str(path))
            if kind == QTextDocument.StyleSheetResource and path == self.root / "manual.css":
                return QByteArray(self.reader_css.encode("utf-8"))
        # A valid, empty resource also prevents QTextDocument fallback loading.
        return QImage() if kind == QTextDocument.ImageResource else QByteArray()


class _Reader(QTextBrowser):
    def __init__(self, root):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setAcceptDrops(False)
        self.setDocument(_LocalDocument(self, root))
        self.document().setDocumentMargin(18)
        self._resize = QTimer(self)
        self._resize.setSingleShot(True)
        self._resize.timeout.connect(self.fit_images)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize"):
            self._resize.start(0)

    def fit_images(self):
        doc = self.document()
        available = max(1, int(self.viewport().width() - 2 * doc.documentMargin() - 6))
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                it += 1
                if not fragment.isValid() or not fragment.charFormat().isImageFormat():
                    continue
                fmt = fragment.charFormat().toImageFormat()
                url = doc.baseUrl().resolved(QUrl(fmt.name()))
                image = doc.resource(QTextDocument.ImageResource, url)
                if not isinstance(image, QImage) or image.isNull():
                    continue
                width = min(available, image.width())
                height = round(image.height() * width / image.width())
                if (fmt.width(), fmt.height()) != (width, height):
                    fmt.setWidth(width)
                    fmt.setHeight(height)
                    cursor = QTextCursor(doc)
                    cursor.setPosition(fragment.position())
                    cursor.setPosition(fragment.position() + fragment.length(), QTextCursor.KeepAnchor)
                    cursor.setCharFormat(fmt)
            block = block.next()


class ManualViewer(QDialog):
    def __init__(self, parent=None, *, root=None, locale=None):
        super().__init__(parent)
        self.setWindowTitle(translate("UserManual", "48Link · User Manual"))
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.resize(1060, 690)
        self.root = Path(root or MANUAL_ROOT).resolve()
        self.pages = _pages(self.root, locale or QLocale().name())
        self.current_page = ""
        self._history = []
        self._position = -1
        self._anchor = ""

        splitter = QSplitter(Qt.Horizontal)
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        side = QWidget()
        left = QVBoxLayout(side)
        left.setContentsMargins(0, 0, 4, 0)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(translate("UserManual", "Search the manual"))
        self.search.setAccessibleName(self.search.placeholderText())
        left.addWidget(self.search)
        self.contents = QListWidget()
        self.contents.setWordWrap(True)
        self.contents.setStyleSheet("QListWidget::item { padding: 3px 6px; }")
        self.contents.setAccessibleName(translate("UserManual", "Chapter contents and search results"))
        left.addWidget(self.contents, 1)
        self.empty = QLabel(translate("UserManual", "No matching chapters"))
        left.addWidget(self.empty)
        splitter.addWidget(side)

        pane = QWidget()
        right = QVBoxLayout(pane)
        right.setContentsMargins(4, 0, 0, 0)
        toolbar = QHBoxLayout()
        right.addLayout(toolbar)
        self.back_button = QPushButton(translate("UserManual", "Back"))
        self.forward_button = QPushButton(translate("UserManual", "Forward"))
        for button in (self.back_button, self.forward_button):
            toolbar.addWidget(button)
        toolbar.addStretch()
        size_label = QLabel(translate("UserManual", "Text size"))
        toolbar.addWidget(size_label)
        self.text_size = QSpinBox()
        self.text_size.setRange(9, 28)
        self.text_size.setValue(DEFAULT_POINTS)
        self.text_size.setSuffix(translate("UserManual", " pt"))
        self.text_size.setAccessibleName(size_label.text())
        size_label.setBuddy(self.text_size)
        toolbar.addWidget(self.text_size)
        self.browser = _Reader(self.root)
        self.browser.setAccessibleName(translate("UserManual", "Chapter text"))
        right.addWidget(self.browser, 1)
        footer = QHBoxLayout()
        right.addLayout(footer)
        self.previous_button = QPushButton(translate("UserManual", "Previous chapter"))
        self.next_button = QPushButton(translate("UserManual", "Next chapter"))
        footer.addWidget(self.previous_button)
        footer.addStretch()
        footer.addWidget(self.next_button)
        splitter.addWidget(pane)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([255, 750])
        for button in (self.back_button, self.forward_button, self.previous_button, self.next_button):
            button.setAutoDefault(False)

        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._first_match)
        self.contents.itemClicked.connect(self._choose)
        self.contents.itemActivated.connect(self._choose)
        self.browser.anchorClicked.connect(self.follow_link)
        self.back_button.clicked.connect(lambda: self._history_move(-1))
        self.forward_button.clicked.connect(lambda: self._history_move(1))
        self.previous_button.clicked.connect(lambda: self._adjacent(-1))
        self.next_button.clicked.connect(lambda: self._adjacent(1))
        self.text_size.valueChanged.connect(self._refresh)
        QApplication.instance().paletteChanged.connect(self._refresh)
        for sequence, slot in ((QKeySequence.Find, self._find), (QKeySequence.Back, self.back_button.click),
                               (QKeySequence.Forward, self.forward_button.click),
                               (QKeySequence.ZoomIn, self.text_size.stepUp),
                               (QKeySequence.ZoomOut, self.text_size.stepDown),
                               ("Ctrl+0", lambda: self.text_size.setValue(DEFAULT_POINTS))):
            action = QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.triggered.connect(slot)
            self.addAction(action)

        self._filter()
        if self.pages:
            self.open_page("index.html")
        else:
            self.browser.setPlainText(translate("UserManual", "The local manual could not be opened."))
            self._buttons()

    def _find(self):
        self.search.setFocus()
        self.search.selectAll()

    def _filter(self):
        phrase = _fold(self.search.text())
        terms = phrase.split()
        self.contents.clear()
        matches = [(name, page) for name, page in self.pages.items()
                   if all(term in page.searchable for term in terms)]
        if terms:
            matches.sort(key=lambda result: (
                not all(term in _fold(result[1].title) for term in terms),
                result[0] == "index.html",
                -result[1].searchable.count(phrase),
            ))
        for name, page in matches:
            title = page.title
            if name != "index.html" and not title.startswith(name[:2]):
                title = name[:2] + "  " + title
            anchor = ""
            if terms and not all(term in _fold(page.title) for term in terms):
                for section, heading, body in page.sections:
                    if section and all(term in body for term in terms):
                        anchor = section
                        title += "\n" + heading
                        break
            item = QListWidgetItem(title, self.contents)
            item.setData(Qt.UserRole, (name, anchor))
        self.empty.setVisible(self.contents.count() == 0)
        self._mark_current()

    def _mark_current(self):
        for i in range(self.contents.count()):
            if self.contents.item(i).data(Qt.UserRole)[0] == self.current_page:
                self.contents.setCurrentRow(i)
                return
        self.contents.setCurrentRow(-1)

    def _first_match(self):
        if self.contents.count():
            self._choose(self.contents.item(0))
            self.browser.setFocus()

    def _choose(self, item):
        self.open_page(*item.data(Qt.UserRole))

    def _adjacent(self, delta):
        if self.current_page:
            names = list(self.pages)
            index = names.index(self.current_page) + delta
            if 0 <= index < len(names):
                self.open_page(names[index])

    def _buttons(self):
        self.back_button.setEnabled(self._position > 0)
        self.forward_button.setEnabled(0 <= self._position < len(self._history) - 1)
        names = list(self.pages)
        i = names.index(self.current_page) if self.current_page else -1
        self.previous_button.setEnabled(i > 0)
        self.next_button.setEnabled(0 <= i < len(names) - 1)

    def follow_link(self, url):
        if not self.current_page:
            return
        base = QUrl.fromLocalFile(str(self.pages[self.current_page].path))
        target = base.resolved(url)
        if not target.isLocalFile() or target.host() or target.hasQuery():
            return
        path = Path(target.toLocalFile()).resolve()
        if path.name in self.pages and path == self.pages[path.name].path:
            self.open_page(path.name, target.fragment())

    def open_page(self, name, anchor=""):
        if name not in self.pages:
            return
        if (name, anchor) != (self.current_page, self._anchor):
            if self._position >= 0:
                self._history[self._position] = (self.current_page, self._anchor, self.browser.verticalScrollBar().value())
            self._position += 1
            self._history[self._position:] = [(name, anchor, None)]
        self._display(name, anchor, None)

    def _history_move(self, delta):
        dest = self._position + delta
        if not 0 <= dest < len(self._history):
            return
        self._history[self._position] = (self.current_page, self._anchor, self.browser.verticalScrollBar().value())
        self._position = dest
        self._display(*self._history[dest])

    def _refresh(self):
        if self.current_page:
            self._display(self.current_page, self._anchor, self.browser.verticalScrollBar().value())

    def _display(self, name, anchor, scroll):
        page = self.pages[name]
        self.current_page, self._anchor = name, anchor
        palette = QApplication.palette()
        dark = palette.color(QPalette.Base).lightness() < 128
        foreground = palette.color(QPalette.Text).name()
        link = "#85dcce" if dark else "#006b61"
        muted = "#b3c9ce" if dark else "#465e67"
        background = palette.color(QPalette.Base).name()
        surface = "#2c414b" if dark else "#edf4f3"
        points = self.text_size.value()
        # Use Qt's supported CSS subset. Its HTML importer may discard rules
        # following the browser edition's responsive @media and print blocks.
        doc = self.browser.document()
        doc.reader_css = f"""
            body, main, article, header, footer, nav {{ color: {foreground}; background-color: {background}; }}
            body, p, li, td, th, pre, code, kbd, a {{ font-size: {points}pt; }}
            h1 {{ font-size: {points * 1.65}pt; color: {foreground}; margin-top: 0; }}
            h2 {{ font-size: {points * 1.35}pt; color: {foreground}; }}
            h3 {{ font-size: {points * 1.13}pt; color: {foreground}; }}
            a, a:link, a:visited {{ color: {link}; }}
            pre, code, kbd {{ font-family: monospace; }}
            code, pre, kbd, th {{ color: {foreground}; background-color: {surface}; }}
            pre {{ white-space: pre-wrap; }}
            th, td {{ padding: 4px; border: 1px solid {muted}; }}
            p.caption, caption {{ color: {muted}; font-size: {points}pt; }}
        """
        doc.setDefaultStyleSheet(doc.reader_css)
        doc.setBaseUrl(QUrl.fromLocalFile(str(page.path)))
        font = QFont(QApplication.font())
        font.setPointSize(points)
        doc.setDefaultFont(font)
        self.browser.setHtml(page.html)
        self.browser.fit_images()
        if scroll is not None:
            self.browser.verticalScrollBar().setValue(scroll)
        elif anchor:
            self.browser.scrollToAnchor(anchor)
        else:
            self.browser.verticalScrollBar().setValue(0)
        self._mark_current()
        self._buttons()
