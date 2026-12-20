# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the packaged provider policy without depending on snapd or proprietary firmware."""
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import QApplication, QPushButton

import bundled_engine
from core import Issue
from emulator import EmulatorConfig, engine_unavailable, validate_config
from emulator_setup import EmulatorSetup, default_snap_profile, load_config, save_config
import firmware_test as firmware
from rpl_test_manager import TestManager


class BundledEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.common = self.root / "common"
        self.common.mkdir()
        self.enterContext(patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": "1",
                         "SNAP": str(self.root / "revision"), "SNAP_USER_COMMON": str(self.common)}))
        self.engine = bundled_engine.bundled_engine_path()
        self.engine.parent.mkdir(parents=True)
        self.engine.write_bytes(b"fixture engine identity")
        self.engine.chmod(0o755)
        self.enterContext(patch.object(bundled_engine, "GX_ENGINE_SIZE", self.engine.stat().st_size))
        self.enterContext(patch.object(bundled_engine, "GX_ENGINE_SHA256",
                                       hashlib.sha256(self.engine.read_bytes()).hexdigest()))
        self.profile = default_snap_profile()
        self.rom = self.root / "selected-file"
        self.rom.write_bytes(bytes(524288))
        self.enterContext(patch("emulator.ROM_SHA256", hashlib.sha256(self.rom.read_bytes()).hexdigest()))

    def test_exact_engine_and_private_default_reach_existing_rom_and_profile_validation(self):
        self.assertEqual(self.engine, self.root / "revision/usr/libexec/48link/saturnus")
        self.assertEqual(engine_unavailable(), "")
        validate_config(EmulatorConfig(self.engine, self.rom, self.profile, True))
        self.rom.write_bytes(b"invalid")
        with self.assertRaisesRegex(Issue, "ROM"):
            validate_config(EmulatorConfig(self.engine, self.rom, self.profile, True))
        self.assertFalse(self.profile.exists())

    def test_unrelated_engine_and_transfer_only_mode_cannot_launch(self):
        host = self.root / "other-saturnus"
        host.write_bytes(self.engine.read_bytes())
        host.chmod(0o755)
        for path, private in ((host, True), (self.engine, False)):
            with self.subTest(path=path, private=private), self.assertRaisesRegex(Issue, "bundled"):
                validate_config(EmulatorConfig(path, self.rom, self.profile, private))
        with patch("subprocess.run") as version, self.assertRaisesRegex(firmware.FirmwareFailure, "bundled"):
            firmware.run_case(firmware.FirmwareConfig(host, self.rom), "", None, threading.Event())
        version.assert_not_called()

    def test_mutated_or_symlinked_provider_is_rejected_before_launch(self):
        data = self.engine.read_bytes()
        self.engine.write_bytes(data[::-1])
        self.assertIn("integrity", engine_unavailable())
        self.engine.unlink()
        target = self.root / "outside-image"
        target.write_bytes(data)
        target.chmod(0o755)
        self.engine.symlink_to(target)
        self.assertIn("integrity", engine_unavailable())
        with patch("subprocess.Popen") as popen, self.assertRaisesRegex(Issue, "Saturnus engine provider"):
            validate_config(None)
        popen.assert_not_called()

    def test_profile_requires_snap_common_and_rejects_escape_through_parent(self):
        shortcut = self.common / "linked"
        shortcut.symlink_to(self.root, target_is_directory=True)
        for profile in (self.root / "outside", self.common, shortcut / "outside"):
            with self.subTest(profile=profile), self.assertRaisesRegex(Issue, "Snap user data"):
                validate_config(EmulatorConfig(self.engine, self.rom, profile, True))
        self.assertFalse((self.root / "outside").exists())
        with patch.dict(os.environ, {"SNAP_USER_COMMON": ""}):
            self.assertIn("Snap user data", engine_unavailable())

    def test_settings_follow_mounted_revision_and_keep_rom_and_profile(self):
        settings = QSettings(str(self.root / "test.ini"), QSettings.IniFormat)
        settings.setValue("emulator/executable", str(self.root / "obsolete-revision"))
        settings.setValue("emulator/private", False)
        settings.setValue("emulator/rom", str(self.rom))
        settings.setValue("emulator/profile", str(self.profile))
        config = load_config(settings)
        self.assertEqual(config, EmulatorConfig(self.engine, self.rom, self.profile, True))
        save_config(settings, config)
        self.assertFalse(settings.contains("emulator/executable"))
        self.assertFalse(settings.contains("emulator/private"))
        with patch.dict(os.environ, {"SNAP": str(self.root / "new-revision")}):
            self.assertEqual(load_config(settings), EmulatorConfig(bundled_engine.bundled_engine_path(),
                                                                  self.rom, self.profile, True))
        settings.setValue("emulator/profile", str(self.root / "host/profile"))
        self.assertIsNone(load_config(settings))

    def test_setup_accepts_rom_and_profile_but_pins_engine(self):
        dialog = EmulatorSetup(None)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.engine_combo.count(), 1)
        self.assertFalse(dialog.engine_combo.isEnabled())
        self.assertTrue(dialog.executable.isReadOnly())
        self.assertFalse(dialog.profile.isReadOnly())
        self.assertFalse(dialog.rom.isReadOnly())
        browse = [b for b in dialog.findChildren(QPushButton) if b.text() == "Browse…"]
        self.assertEqual(len(browse), 2)
        with patch("emulator_setup.FileChooser.getOpenFileName", return_value=(str(self.rom), "")):
            browse[0].click()
        with patch("emulator_setup.FileChooser.getExistingDirectory", return_value=str(self.common / "second-profile")):
            browse[1].click()
        dialog.accept()
        self.assertEqual(dialog.config, EmulatorConfig(self.engine, self.rom, self.common / "second-profile", True))

    def test_test_manager_only_asks_for_rom(self):
        manager = Mock()
        manager.runner.busy = False
        manager.engine_override = None
        manager.parentWidget.return_value.parentWidget.return_value.emulator_config = None
        with patch("rpl_test_manager.FileChooser.getOpenFileName", return_value=(str(self.rom), "")) as selector:
            self.assertTrue(TestManager.choose_engine(manager))
        selector.assert_called_once()
        self.assertIn("ROM", selector.call_args.args[1])
        self.assertEqual(manager.engine_override, firmware.FirmwareConfig(self.engine, self.rom))

    def test_reduced_engine_is_also_accepted_by_desktop_firmware_test(self):
        with (patch.dict(os.environ, {"LINK48_SNAP_RUNTIME": ""}),
              patch("firmware_test.subprocess.run", return_value=Mock(stdout=b"saturnus 0.12.1")) as version,
              patch("firmware_test._calculator") as calculator):
            # Reaching the separate firmware check proves the second engine was accepted.
            with self.assertRaisesRegex(firmware.FirmwareFailure, "HP48GX revision R ROM"):
                firmware.run_case(firmware.FirmwareConfig(self.engine, self.rom), "", None, threading.Event())
            version.assert_called_once()
            calculator.assert_not_called()
