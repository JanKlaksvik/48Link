# SPDX-License-Identifier: GPL-3.0-only
"""Exercise appearance through the real startup path, Settings menu and restarts."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def session(choices, open_views, initial_value):
    from PyQt5.QtCore import QSettings
    from PyQt5.QtGui import QPalette
    from PyQt5.QtWidgets import QFrame, QLabel
    from link48 import APP_NAME, Window, app_setup

    if initial_value is not None:
        seed = QSettings(APP_NAME, APP_NAME)
        seed.setValue("appearance", initial_value)
        seed.sync()
    app = app_setup()
    window = Window()
    assert Path(window.preferences.fileName()).is_relative_to(os.environ["XDG_CONFIG_HOME"])
    assert window.folder.is_relative_to(os.environ["XDG_DATA_HOME"])
    window.show()

    def submenu(menu, label):
        return next(a.menu() for a in menu.actions() if a.text().replace("&", "") == label)

    appearance = submenu(submenu(window.menuBar(), "Settings"), "Appearance")
    actions = {a.text().replace("&", ""): a for a in appearance.actions()}
    views = {}
    if open_views:
        window.port.setCurrentIndex(window.port.findData("emulator"))
        window.open_panel()
        editor = window.edit()
        page = editor.editor
        page.setPlainText("DUP 2 +")
        cursor = page.textCursor()
        cursor.setPosition(3)
        page.setTextCursor(cursor)
        ref = editor.open_reference("DUP")
        manual = window.open_manual()
        support = window.open_support()
        views = {
            "canvas": (window.centralWidget(), QPalette.Window, QPalette.WindowText),
            "PC list": (window.pc, QPalette.Base, QPalette.Text),
            "calculator list": (window.hp, QPalette.Base, QPalette.Text),
            "activity log": (window.log, QPalette.Base, QPalette.Text),
            "editor": (page, QPalette.Base, QPalette.Text),
            "emulator controls": (window.mode_combo, QPalette.Button, QPalette.ButtonText),
            "panel LCD scale": (window.calculator_panel.scale_combo, QPalette.Button, QPalette.ButtonText),
            "command list": (ref.names, QPalette.Base, QPalette.Text),
            "command details": (ref.details, QPalette.Base, QPalette.Text),
            "manual": (manual.browser, QPalette.Base, QPalette.Text),
            "support dialog": (support, QPalette.Window, QPalette.WindowText),
        }
    history = []
    for choice in [None, *choices]:
        if choice is not None:
            actions[choice].trigger()
        app.processEvents()
        state = {
            "checked": [name for name, action in actions.items() if action.isChecked()],
            "dark": app.palette().window().color().lightness() < 128,
            "background": app.palette().base().color().name(),
        }
        if open_views:
            state["views"] = {}
            for name, (widget, background, foreground) in views.items():
                palette = widget.palette()
                bg = palette.color(QPalette.Active, background)
                fg = palette.color(QPalette.Active, foreground)
                state["views"][name] = (bg.name(), fg.name(), bg.lightness() < 128)
            spans = page.document().firstBlock().layout().formats()
            state["command_color"] = next(
                span.format.foreground().color().name() for span in spans if span.start == 0)
            state["source"] = (page.toPlainText(), page.textCursor().position(), page.document().isModified())
            state["manual_style"] = manual.browser.document().defaultStyleSheet()
            state["reference"] = ref.current.name
            block = ref.details.document().begin()
            while block.isValid():
                cursor = block.begin()
                while not cursor.atEnd():
                    fmt = cursor.fragment().charFormat()
                    if fmt.isAnchor() and fmt.anchorHref():
                        state["reference_link"] = fmt.foreground().color().name()
                        break
                    cursor += 1
                if "reference_link" in state:
                    break
                block = block.next()
            state["icon"] = app.windowIcon().cacheKey()
            top = window.findChild(QFrame, "top")
            state["original_header"] = top.palette().window().color().name()
            state["brand"] = top.findChild(QLabel, "brand").text()
            state["logo_present"] = any(label.pixmap() and not label.pixmap().isNull()
                                        for label in top.findChildren(QLabel))
        history.append(state)
    window.preferences.sync()
    if open_views:
        page.document().setModified(False)
    window.close()
    app.processEvents()
    return dict(actions=list(actions), history=history, platform=app.platformName())


def portal_notifications():
    from unittest.mock import patch
    from PyQt5.QtDBus import QDBusMessage, QDBusVariant
    from PyQt5.QtWidgets import QApplication
    from style import apply_desktop_theme

    app = QApplication([])
    states = []
    with patch.dict(os.environ, GTK_THEME=""), patch("style.QDBusConnection") as service:
        bus = service.sessionBus.return_value
        bus.isConnected.return_value = True
        reply = bus.call.return_value
        reply.type.return_value = QDBusMessage.ReplyMessage
        reply.arguments.return_value = [QDBusVariant(QDBusVariant(1))]
        apply_desktop_theme(app, "system")
        states.append(app.palette().base().color().lightness() < 128)
        notify = bus.connect.call_args.args[-1]
        for namespace, setting, value in (("org.freedesktop.appearance", "color-scheme", 2),
                                          ("unrelated", "color-scheme", 1),
                                          ("org.freedesktop.appearance", "color-scheme", 1)):
            notify(namespace, setting, QDBusVariant(value))
            states.append(app.palette().base().color().lightness() < 128)
        apply_desktop_theme(app, "light")
        bus.disconnect.assert_called_once()
        notify("org.freedesktop.appearance", "color-scheme", QDBusVariant(1))
        states.append(app.palette().base().color().lightness() < 128)
    return states


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.profile = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="48link-appearance-")))
        self.app_dir = Path(importlib.util.find_spec("link48").origin).resolve().parent
        if os.environ.get("SNAP_NAME") in ("48link-d", "48link-e"):
            self.assertEqual(self.app_dir, Path(os.environ["SNAP"]) / "usr/share/48link")

    def launch(self, *choices, desktop="Adwaita", open_views=False, initial_value=None, portal=False):
        env = dict(os.environ, XDG_CONFIG_HOME=str(self.profile / "config"),
                   XDG_DATA_HOME=str(self.profile / "data"), XDG_CACHE_HOME=str(self.profile / "cache"),
                   LINK48_LANGUAGE="en", GTK_THEME=desktop, GSETTINGS_BACKEND="memory",
                   QT_QPA_PLATFORM=os.environ.get("LINK48_QA_QPA", "offscreen"),
                   PYTHONPATH=os.pathsep.join([str(self.app_dir), os.environ.get("PYTHONPATH", "")]))
        cmd = [sys.executable, "-B", "-P", str(Path(__file__).resolve()), "--session", *choices]
        if portal:
            cmd.append("--portal")
        if open_views:
            cmd.append("--open-views")
        if initial_value is not None:
            cmd += ["--initial-value", initial_value]
        run = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        if portal:
            return result
        self.assertEqual(result["platform"], env["QT_QPA_PLATFORM"])
        self.assertEqual(result["actions"], ["Dark", "Light", "System"])
        return result["history"]

    def test_missing_and_invalid_preferences_use_original_dark_on_light_desktop(self):
        for value in (None, "obsolete-theme"):
            with self.subTest(value=value):
                state, = self.launch(initial_value=value)
                self.assertEqual(state["checked"], ["Dark"])
                self.assertTrue(state["dark"])
                self.assertEqual(state["background"], "#20303b")

    def test_explicit_choices_persist_across_restarts_and_override_desktop(self):
        self.launch("Light")
        light, dark = self.launch("Dark", desktop="Adwaita:dark")
        self.assertEqual(light["checked"], ["Light"])
        self.assertFalse(light["dark"])
        self.assertEqual(dark["checked"], ["Dark"])
        restarted, = self.launch()
        self.assertTrue(restarted["dark"])
        self.assertEqual(restarted["checked"], ["Dark"])

    def test_system_follows_synthetic_desktop_across_restarts(self):
        dark, system = self.launch("System")
        self.assertTrue(dark["dark"])
        self.assertFalse(system["dark"])
        for theme, expected in (("Adwaita-dark", True), ("Adwaita", False)):
            with self.subTest(theme=theme):
                state, = self.launch(desktop=theme)
                self.assertEqual(state["checked"], ["System"])
                self.assertEqual(state["dark"], expected)

    def test_portal_changes_only_apply_to_system_and_the_appearance_setting(self):
        self.assertEqual(self.launch(portal=True), [True, False, False, True, False])

    def test_live_switches_recolor_open_views_and_preserve_work_and_branding(self):
        dark, light, restored = self.launch("Light", "Dark", open_views=True)
        for expected, state in ((True, dark), (False, light), (True, restored)):
            for view, (background, foreground, is_dark) in state["views"].items():
                with self.subTest(view=view, dark=expected):
                    self.assertEqual(is_dark, expected, (background, foreground))
                    self.assertNotEqual(background, foreground)
            self.assertIn(state["background"], state["manual_style"])
            self.assertEqual(state["reference"], "DUP")
            self.assertEqual(state["source"], dark["source"])
            self.assertEqual(state["brand"], "48Link")
            self.assertEqual(state["original_header"], "#102b3d")
            self.assertTrue(state["logo_present"])
            self.assertEqual(state["icon"], dark["icon"])
        self.assertNotEqual(dark["command_color"], light["command_color"])
        self.assertEqual(dark["command_color"], restored["command_color"])
        self.assertEqual(dark["reference_link"], "#85dcce")
        self.assertNotEqual(dark["reference_link"], light["reference_link"])
        self.assertEqual(dark["views"], restored["views"])


if __name__ == "__main__" and "--session" in sys.argv:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", nargs="*")
    parser.add_argument("--initial-value")
    parser.add_argument("--open-views", action="store_true")
    parser.add_argument("--portal", action="store_true")
    args = parser.parse_args()
    print(json.dumps(portal_notifications() if args.portal else
                     session(args.session, args.open_views, args.initial_value)))
elif __name__ == "__main__":
    unittest.main()
