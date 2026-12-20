# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the initial strict package's runtime boundary without installing a Snap."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from core import Issue
from emulator import engine_unavailable, validate_config
from firmware_test import FirmwareFailure, run_case
from link48 import Window
from rpl_test_manager import TestManager


LAUNCH = Path(__file__).resolve().parent / "snap/local/launch"


class DesktopLauncherTests(unittest.TestCase):
    def test_code_snap_schema_paths_are_removed_and_host_overrides_survive(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        launcher = root / "48link"
        shutil.copy(LAUNCH.parents[2] / "48link", launcher)
        keys = ["GTK_PATH", "GTK_EXE_PREFIX", "GSETTINGS_SCHEMA_DIR", "XDG_DATA_DIRS", "QT_IM_MODULE"]
        (root / "link48.py").write_text(
            "import json, os\n"
            f"print(json.dumps([os.environ.get(k) for k in {keys!r}]))\n"
        )
        host_dirs = "/custom desktop/share:/usr/share"
        for values, expected in (
            (["/snap/code/282/gtk", "/snap/code/282/usr", "/home/test/snap/code/282/schemas",
              f"/snap/code/282/usr/share:{host_dirs}", "ibus"], [None, None, None, host_dirs, "ibus"]),
            (["/custom/gtk", "/custom/prefix", "/custom/schema", host_dirs, "ibus"],
             ["/custom/gtk", "/custom/prefix", "/custom/schema", host_dirs, "ibus"]),
        ):
            with self.subTest(paths=values):
                env = dict(zip(keys, values), PATH="/usr/bin:/bin", XDG_DATA_DIRS_VSCODE_SNAP_ORIG=host_dirs)
                self.assertEqual(json.loads(subprocess.check_output([launcher], env=env)), expected)


class SnapWaylandLauncherTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.image = self.root / "image"
        self.vendors = self.image / "usr/share/glvnd/egl_vendor.d"
        self.vendors.mkdir(parents=True)
        (self.vendors / "50_mesa.json").write_text("{}")
        self.keys = ("QT_QPA_PLATFORM", "__EGL_VENDOR_LIBRARY_DIRS", "__EGL_VENDOR_LIBRARY_FILENAMES",
                     "LIBGL_ALWAYS_SOFTWARE", "QT_WAYLAND_DISABLE_WINDOWDECORATION",
                     "IBUS_USE_PORTAL", "XLOCALEDIR")
        # Stand in for the staged interpreter at the normal launcher entry point.
        python = self.image / "usr/bin/python3"
        python.parent.mkdir(parents=True)
        args = " ".join('"${' + key + '-unset}"' for key in self.keys)
        python.write_text("#!/bin/sh\nprintf '%s\\n' " + args + "\n")
        python.chmod(0o755)

    def launch(self, **overrides):
        env = dict(PATH="/usr/bin:/bin", XDG_SESSION_TYPE="wayland", SNAP=str(self.image),
                   SNAP_USER_DATA=str(self.root / "data"), SNAP_USER_COMMON=str(self.root / "common"))
        env.update(overrides)
        fields = subprocess.check_output(["/bin/sh", str(LAUNCH)], env=env, text=True).splitlines()
        return dict(zip(self.keys, fields, strict=True))

    def test_default_native_wayland_discovers_packaged_egl(self):
        for options, expected_qpa in (({}, "wayland;xcb"), ({"QT_QPA_PLATFORM": "wayland"}, "wayland"),
                                      ({"QT_QPA_PLATFORM": "wayland-egl"}, "wayland-egl")):
            with self.subTest(options=options):
                values = self.launch(**options)
                self.assertEqual(values["QT_QPA_PLATFORM"], expected_qpa)
                self.assertEqual(values["__EGL_VENDOR_LIBRARY_DIRS"],
                                 f"{self.vendors}:/usr/share/glvnd/egl_vendor.d")
                self.assertEqual(values["__EGL_VENDOR_LIBRARY_FILENAMES"], "unset")
                self.assertEqual(values["LIBGL_ALWAYS_SOFTWARE"], "1")
                self.assertEqual(values["QT_WAYLAND_DISABLE_WINDOWDECORATION"], "unset")

    def test_wayland_keeps_explicit_vendor_rendering_and_decoration_preferences(self):
        for dirs, files in (("/caller/vendors", "unset"), ("unset", "/caller/vendor.json"),
                            ("", "unset"), ("unset", "")):
            with self.subTest(dirs=dirs, files=files):
                vendor_env = {"__EGL_VENDOR_LIBRARY_DIRS": dirs, "__EGL_VENDOR_LIBRARY_FILENAMES": files}
                values = self.launch(**{k: v for k, v in vendor_env.items() if v != "unset"})
                self.assertEqual(values["__EGL_VENDOR_LIBRARY_DIRS"], dirs)
                self.assertEqual(values["__EGL_VENDOR_LIBRARY_FILENAMES"], files)
                self.assertEqual(values["LIBGL_ALWAYS_SOFTWARE"], "unset")
        values = self.launch(LIBGL_ALWAYS_SOFTWARE="0", QT_WAYLAND_DISABLE_WINDOWDECORATION="1")
        self.assertEqual(values["LIBGL_ALWAYS_SOFTWARE"], "0")
        self.assertEqual(values["QT_WAYLAND_DISABLE_WINDOWDECORATION"], "1")

    def test_explicit_xcb_offscreen_and_other_desktops_keep_graphics_environment(self):
        for options, expected_qpa in (({"QT_QPA_PLATFORM": "xcb"}, "xcb"),
                                      ({"QT_QPA_PLATFORM": "offscreen"}, "offscreen"),
                                      ({"XDG_SESSION_TYPE": "x11"}, "unset")):
            with self.subTest(options=options):
                values = self.launch(**options)
                self.assertEqual(values.pop("QT_QPA_PLATFORM"), expected_qpa)
                expected_locale = "unset" if expected_qpa == "offscreen" else str(self.image / "usr/share/X11/locale")
                self.assertEqual(values.pop("XLOCALEDIR"), expected_locale)
                self.assertEqual(set(values.values()), {"unset"})

    def test_native_x11_and_xwayland_input_defaults_preserve_explicit_choices(self):
        for session in (dict(XDG_SESSION_TYPE="x11"), dict(QT_QPA_PLATFORM="xcb")):
            opts = dict(session, QT_IM_MODULE="ibus", DBUS_SESSION_BUS_ADDRESS="unix:path=/dummy")
            with self.subTest(session=session):
                self.assertEqual(self.launch(**opts)["IBUS_USE_PORTAL"], "1")
                for key in ("IBUS_ADDRESS", "IBUS_ADDRESS_FILE"):
                    self.assertEqual(self.launch(**opts, **{key: "/caller"})["IBUS_USE_PORTAL"], "unset")
                for portal, locale in (("", ""), ("0", "/caller/locale")):
                    result = self.launch(**opts, IBUS_USE_PORTAL=portal, XLOCALEDIR=locale)
                    self.assertEqual((result["IBUS_USE_PORTAL"], result["XLOCALEDIR"]), (portal, locale))
                self.assertEqual(self.launch(**(opts | {"QT_IM_MODULE": "compose"}))["IBUS_USE_PORTAL"], "unset")

    def test_selected_ibus_uses_desktop_portal_and_packaged_wayland_compose_tables(self):
        opts = dict(QT_IM_MODULE="ibus", DBUS_SESSION_BUS_ADDRESS="unix:path=/dummy")
        values = self.launch(**opts)
        self.assertEqual(values["IBUS_USE_PORTAL"], "1")
        self.assertEqual(values["XLOCALEDIR"], str(self.image / "usr/share/X11/locale"))
        for overrides in ({"QT_IM_MODULE": "compose"}, {"DBUS_SESSION_BUS_ADDRESS": ""},
                          {"QT_QPA_PLATFORM": "offscreen"},
                          {"IBUS_ADDRESS_FILE": "/caller/bus-file"}, {"IBUS_ADDRESS": "unix:path=/caller"}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.launch(**(opts | overrides))["IBUS_USE_PORTAL"], "unset")
        private_bus = self.root / "data/.config/ibus/bus"
        private_bus.mkdir(parents=True)
        self.assertEqual(self.launch(**opts)["IBUS_USE_PORTAL"], "unset")

    def test_wayland_keeps_explicit_input_method_settings(self):
        for portal, locale in (("", ""), ("0", "/caller/compose"), ("1", "/caller/compose")):
            with self.subTest(portal=portal, locale=locale):
                values = self.launch(QT_IM_MODULE="ibus", DBUS_SESSION_BUS_ADDRESS="unix:path=/dummy",
                                     IBUS_USE_PORTAL=portal, XLOCALEDIR=locale)
                self.assertEqual((values["IBUS_USE_PORTAL"], values["XLOCALEDIR"]), (portal, locale))


class SnapRuntimeTests(unittest.TestCase):
    def test_launcher_selects_staged_python_and_isolates_writes_across_revisions(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "image"
            common = root / "common"
            python = image / "usr/bin/python3"
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/sh\nprintf "%s\\n" "$PYTHONHOME" "$PYTHONPATH" "$LINK48_SNAP_RUNTIME" '
                              '"$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_DIRS" "$@"\n')
            python.chmod(0o755)
            for rev, flag, entry in (("x1", "--check", "diagnose.py"), ("x2", "--sjekk", "diagnose.py"),
                                     ("x2", None, "link48.py")):
                with self.subTest(revision=rev, flag=flag):
                    data = root / rev
                    env = dict(os.environ, SNAP=str(image), SNAP_USER_DATA=str(data),
                               SNAP_USER_COMMON=str(common), XDG_DATA_HOME=str(root / "old-data"))
                    args = ["/bin/sh", str(LAUNCH)] + ([flag] if flag else []) + ["file with spaces"]
                    lines = subprocess.check_output(args, env=env, text=True).splitlines()
                    self.assertEqual(lines, [str(image / "usr"), str(image / "usr/lib/python3/dist-packages"),
                                             "1", str(data / ".config"), str(common / ".local/share"),
                                             str(common / ".cache"), str(image / "usr/share"), "-B",
                                             str(image / "usr/share/48link" / entry), "file with spaces"])
                    self.assertTrue((data / ".config").is_dir())
            self.assertTrue((common / ".local/share").is_dir())
            self.assertFalse((root / "old-data").exists())

    def test_other_snap_environment_does_not_change_source_or_debian_emulator(self):
        with patch.dict(os.environ, {"SNAP_NAME": "code", "LINK48_SNAP_RUNTIME": ""}):
            self.assertEqual(engine_unavailable(), "")

    def test_unavailable_provider_blocks_interactive_and_firmware_processes(self):
        with patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "1"}), patch("subprocess.Popen") as popen:
            with self.assertRaisesRegex(Issue, "Saturnus engine provider"):
                validate_config(None)
            with self.assertRaisesRegex(FirmwareFailure, "Saturnus engine provider"):
                run_case(None, "", None, threading.Event())
            popen.assert_not_called()

    def test_unavailable_provider_reports_before_any_file_or_profile_selection(self):
        window = Mock()
        manager = Mock()
        manager.runner.busy = False
        with patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "1"}), patch("link48.alert") as alert:
            self.assertFalse(Window.setup_emulator(window))
            self.assertIn("Saturnus engine provider", alert.call_args.args[2])
            self.assertFalse(TestManager.choose_engine(manager))
            self.assertFalse(TestManager.start_cases(manager, ("case",)))
            self.assertIn("Saturnus engine provider", manager.feedback.setText.call_args.args[0])
            manager.ensure_association.assert_not_called()
            manager.runner.start.assert_not_called()
