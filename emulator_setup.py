# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Select local Saturnus files and a persistent profile for the HP48GX target."""
from pathlib import Path

from PyQt5.QtCore import QSignalBlocker, QStandardPaths
from PyQt5.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QHBoxLayout, QLineEdit, QVBoxLayout)

from bundled_engine import bundled_engine_path, snap_runtime, verified_gx_engine
from core import Issue
from emulator import EmulatorConfig, PRIVATE_ENGINE, snap_common, validate_config
from file_chooser import FileChooser
from i18n import translate
from style import button, label


STOCK_ENGINE = Path.home() / ".local/opt/48link/saturnus/0.12.1/saturnus"


def load_config(settings):
    if settings is None:
        return None
    if snap_runtime():
        engine = bundled_engine_path()
        rom = settings.value("emulator/rom")
        if engine is None or not rom:
            return None
        profile = settings.value("emulator/profile")
        try:
            common = snap_common()
            if profile and common not in Path(profile).resolve().parents:
                return None
            return EmulatorConfig(engine, rom, profile or default_snap_profile(), private=True)
        except (Issue, OSError, RuntimeError):
            return None
    values = [settings.value("emulator/" + key) for key in ("executable", "rom", "profile")]
    if not all(values):
        return None
    private = settings.value("emulator/private", False, type=bool)
    return EmulatorConfig(*(Path(value) for value in values), private=private)


def default_snap_profile():
    return snap_common() / ".local/share/48link/emulators/saturnus/profiles/default"


def save_config(settings, config):
    if settings is None:
        return
    for key in ("rom", "profile"):
        settings.setValue("emulator/" + key, str(getattr(config, key)))
    if snap_runtime():
        # A mounted executable belongs to one Snap revision. Resolve it at launch.
        settings.remove("emulator/executable")
        settings.remove("emulator/private")
    else:
        settings.setValue("emulator/executable", str(config.executable))
        settings.setValue("emulator/private", config.private)



class EmulatorSetup(QDialog):
    def __init__(self, parent, config=None):
        super().__init__(parent)
        self.config = None
        self.setWindowTitle(translate("EmulatorSetup", "Emulator Setup"))
        self.resize(690, 260)
        layout = QVBoxLayout(self)
        intro = label(translate(
            "EmulatorSetup", "Choose Saturnus v0.12.1 and your own HP48GX revision R ROM. "
            "48Link checks the ROM against the verified firmware digest."
        ))
        if snap_runtime():
            intro.setText(translate("EmulatorSetup", "Select your own HP48GX revision R ROM. "
                                    "48Link verifies the ROM and uses the bundled Saturnus engine."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        layout.addLayout(form)
        data = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
        engine_label = translate("EmulatorSetup", "Engine")
        self.engine_combo = QComboBox()
        self.engine_combo.setAccessibleName(engine_label)
        self.engine_combo.addItem(translate("EmulatorSetup", "48Link engine · LCD, keyboard and transfers"), "private")
        if snap_runtime():
            self.engine_combo.setEnabled(False)
            binary = bundled_engine_path()
            profile = config.profile if config else default_snap_profile()
        else:
            self.engine_combo.addItem(translate("EmulatorSetup", "Upstream engine · transfers only"), "stock")
            private = config.private if config else PRIVATE_ENGINE.is_file()
            self.engine_combo.setCurrentIndex(self.engine_combo.findData("private" if private else "stock"))
            binary = config.executable if config else (PRIVATE_ENGINE if private else STOCK_ENGINE)
            profile = config.profile if config else data / "48link/emulators/saturnus/profiles/default"

        form.addRow(engine_label, self.engine_combo)
        self.executable = self.add_path(form, translate("EmulatorSetup", "Saturnus executable"), binary or "",
                                        fixed=snap_runtime())
        self.rom = self.add_path(form, translate("EmulatorSetup", "HP48GX ROM"), config.rom if config else "")
        self.profile = self.add_path(form, translate("EmulatorSetup", "Persistent profile directory"), profile,
                                     directory=True)
        if snap_runtime():
            hint = label(translate("EmulatorSetup", "The calculator profile is saved in your Snap user data."))
        else:
            self.engine_combo.currentIndexChanged.connect(self.change_engine)
            self.executable.textChanged.connect(self.identify_engine)
            hint = label(translate(
                "EmulatorSetup", "Use a new or empty directory for a new profile, or select a profile created by 48Link."
            ))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.problem = label()
        self.problem.setWordWrap(True)
        layout.addWidget(self.problem)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(translate("EmulatorSetup", "Save"))
        buttons.button(QDialogButtonBox.Cancel).setText(translate("Dialog", "Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def change_engine(self):
        # Retain a custom executable when its owner explicitly selects its capabilities.
        if Path(self.executable.text()) in (PRIVATE_ENGINE, STOCK_ENGINE):
            path = PRIVATE_ENGINE if self.engine_combo.currentData() == "private" else STOCK_ENGINE
            self.executable.setText(str(path))

    def identify_engine(self, value):
        # An arbitrary executable has no known private-control support. The user
        # can explicitly choose the 48Link engine mode for a custom patched build.
        path = Path(value).expanduser()
        mode = "private" if path == PRIVATE_ENGINE or verified_gx_engine(path) else "stock"
        with QSignalBlocker(self.engine_combo):
            self.engine_combo.setCurrentIndex(self.engine_combo.findData(mode))

    def add_path(self, form, title, value, directory=False, fixed=False):
        edit = QLineEdit(str(value))
        edit.setAccessibleName(title)
        if fixed:
            edit.setReadOnly(True)
            form.addRow(title, edit)
            return edit
        row = QHBoxLayout()
        row.addWidget(edit)

        def browse():
            if directory:
                path = FileChooser.getExistingDirectory(self, title, edit.text())
            else:
                path, _ = FileChooser.getOpenFileName(self, title, edit.text())
            if path:
                edit.setText(path)

        row.addWidget(button(translate("EmulatorSetup", "Browse…"), browse))
        form.addRow(title, row)
        return edit

    def accept(self):
        values = [field.text().strip() for field in (self.executable, self.rom, self.profile)]
        try:
            if snap_runtime() and not values[1]:
                raise Issue(translate("EmulatorSetup", "Select your HP48GX revision R ROM."))
            if not all(values):
                raise Issue(translate("EmulatorSetup", "Select an executable, a ROM and a profile directory."))
            config = EmulatorConfig(*(Path(value).expanduser().absolute() for value in values),
                                    private=self.engine_combo.currentData() == "private")
            validate_config(config)
        except (Issue, OSError, ValueError, RuntimeError) as exc:
            self.problem.setText(str(exc))
            return
        self.config = config
        super().accept()
