# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Qt catalogs are selected at startup. English is the built-in source language."""
import locale
import os
from pathlib import Path

from PyQt5.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator

translate = QCoreApplication.translate
CATALOG_DIR = Path(__file__).resolve().with_name("translations")


def configure_language(app, catalog_dir=CATALOG_DIR):
    # Qt does not take ownership of installed translators.
    for translator in getattr(app, "_link48_translators", ()):
        app.removeTranslator(translator)
    app._link48_translators = []
    # QApplication adopts the desktop's C library locale, including strerror().
    # Keep system error details readable alongside the English fallback messages.
    locale.setlocale(locale.LC_MESSAGES, "C")
    QLocale.setDefault(QLocale(QLocale.English))

    requested = QLocale(os.environ.get("LINK48_LANGUAGE") or "en")
    if requested.language() in (QLocale.English, QLocale.C):
        return

    catalog = QTranslator()
    if not catalog.load(requested, "48link", "_", str(catalog_dir)):
        return
    widgets = QTranslator()
    if widgets.load(requested, "qtbase", "_", QLibraryInfo.location(QLibraryInfo.TranslationsPath)):
        app._link48_translators.append(widgets)
    app._link48_translators.append(catalog)
    for translator in app._link48_translators:
        app.installTranslator(translator)
    QLocale.setDefault(requested)
