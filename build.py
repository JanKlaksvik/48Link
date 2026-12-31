# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Build local packages and install the shared, allowlisted application payload."""
import argparse
from html.parser import HTMLParser
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
from subprocess import run
import tempfile
import zipfile

from link48_version import VERSION
from bundled_engine import ENGINE_LOCATION, verified_gx_engine

BASE = Path(__file__).resolve().parent
SRC = f"48Link-{VERSION}-source.zip"
MODULES = ["link48_version.py", "bundled_engine.py", "core.py", "dialogs.py", "file_chooser.py", "i18n.py", "link48.py", "style.py", "transport.py", "serial_guard.py", "diagnose.py",
           "emulator.py", "emulator_setup.py", "private_session.py", "calculator_panel.py", "run_source.py", "program_runner.py",
           "integrity.py", "restoration.py", "recovery.py", "serial_diagnostics.py", "transfer_dialogs.py", "editor_workspace.py", "rpl_editor.py", "editor_templates.py",
           "rpl_commands.py", "rpl_charset.py", "rpl_highlighter.py", "reference_context.py",
           "rpl_test_manager.py", "rpl_test_runner.py", "rpl_test_suite.py", "firmware_test.py", "kermit_trace.py",
           "command_reference.py", "command_browser.py", "manual_viewer.py", "support.py", "tools/saturnus/private_control.py"]
REFERENCE = ["reference/operations.json", "reference/programming.json", "reference/firmware.json"]
SUITES = [f"examples/rpl-tests/{name}.{ext}"
          for name in ("ARITHMETIC", "AVERAGE", "PYTHAG", "LOCALVAR", "BRANCH", "FORLOOP")
          for ext in ("json", "rpl")]
DOCS = ["SNAP.md", "SUPPORT-DEVELOPMENT.md", "USER-MANUAL.md", "AUTOMATED-RPL-TESTS.md", "COMMAND-REFERENCE.md", "ASCII-READBACK-INVESTIGATION.md", "README.md", "PLAN.md", "CHANGELOG.md", "EMULATOR-INTEGRATION.md", "CALCULATOR-PANEL.md", "EDITOR-EXECUTION.md", "TRANSFER-RECOVERY.md", "USER-RPL-EDITOR.md", "RPL-HIGHLIGHTING.md"]
SCREENSHOTS = ["docs/screenshots/support-light.png", "docs/screenshots/support-dark.png",
               "docs/screenshots/user-manual-light.png", "docs/screenshots/user-manual-dark.png",
               "docs/screenshots/rpl-test-manager.png", "docs/screenshots/rpl-test-case.png",
               "docs/screenshots/command-browser.png", "docs/screenshots/command-completion.png",
               "docs/screenshots/emulator-setup.png", "docs/screenshots/emulator-connected.png",
               "docs/screenshots/calculator-light.png", "docs/screenshots/calculator-dark.png",
               "docs/screenshots/calculator-detached.png",
               "docs/screenshots/editor-draft.png", "docs/screenshots/editor-run-options.png",
               "docs/screenshots/rpl-editor-light.png", "docs/screenshots/rpl-editor-dark.png",
               "docs/screenshots/rpl-syntax-light.png", "docs/screenshots/rpl-syntax-dark.png"]
VERIFICATION = ["docs/verification/48l-017/receipts.json", "docs/verification/48l-017/results.json", "docs/verification/48l-017/average-report.csv",
                "docs/verification/48l-011b/panel-verification.json",
                  "docs/verification/48l-011c/editor-run.json",
                  "docs/verification/48l-013/results.json", "docs/verification/48l-014/templates.json",
                  "docs/verification/48l-014/workspace.json", "docs/verification/48l-015/firmware.json",
                  "docs/verification/48l-015/editor.json"]
PNG_ICONS = {size: f"packaging/icons/{size}/48link.png" for size in (32, 48, 64, 128, 256)}
PNG_ICONS[512] = "snap/gui/icon.png"
NOTICES = ["notices/saturnus/LICENSE", "notices/saturnus/AI_NOTICE",
           "notices/saturnus/48LINK-MODIFICATIONS.md"]
# Only these verified upstream Git blobs and their replay instructions ship as source.
PATCH_INPUTS = [Path("tools/saturnus/upstream-patch-inputs") / name for name in (
    "Cargo.lock", "README.md", "crates/saturnus-cli/Cargo.toml",
    "crates/saturnus-cli/src/control/mod.rs", "crates/saturnus-cli/src/main.rs",
    "LICENSE", "AI_NOTICE", "PROVENANCE.md", "SHA256SUMS", "PATCHED.sha256",
)]
LICENSE_DOCS = ["LICENSE", "COPYRIGHT.md", "THIRD-PARTY-NOTICES.md", "CORRESPONDING-SOURCE.md", "SBOM.spdx.json"]


class _ManualImages(HTMLParser):
    """Include the manual's illustrations without sweeping unrelated PNGs into a release."""
    def __init__(self):
        super().__init__()
        self.images = set()

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        src = dict(attrs).get("src", "")
        path = Path(src)
        if path.parent != Path("../assets") or path.suffix != ".png":
            raise ValueError(f"Unexpected manual illustration path: {src}")
        self.images.add(Path("manual/assets") / path.name)


def install_payload(pkg):
    """Install first-party resources into a Debian or Snap staging directory."""
    translations = BASE / "translations"
    manual = [Path("manual/manual.css")]
    images = set()
    for chapter in sorted(BASE.glob("manual/*/*.html")):
        manual.append(chapter.relative_to(BASE))
        page = _ManualImages()
        page.feed(chapter.read_text(encoding="utf-8"))
        page.close()
        images.update(page.images)
    manual.extend(sorted(images))
    catalogs = [p.relative_to(BASE) for p in sorted(translations.glob("48link_*.qm"))]

    def install(src, dest, executable=False):
        target = pkg / dest
        target.parent.mkdir(exist_ok=True, parents=True)
        copyfile(BASE / src, target)
        target.chmod(0o755 if executable else 0o644)

    install("48link", "usr/bin/48link", True)
    install("packaging/48link.desktop", "usr/share/applications/48link.desktop")
    install("packaging/48link.svg", "usr/share/icons/hicolor/scalable/apps/48link.svg")
    for size, source in PNG_ICONS.items():
        install(source, f"usr/share/icons/hicolor/{size}x{size}/apps/48link.png")
    for f in MODULES + REFERENCE:
        install(f, "usr/share/48link/" + f)
    install("support.json", "usr/share/48link/support.json")
    for resource in manual:
        install(resource, Path("usr/share/48link") / resource)
    for catalog in catalogs:
        install(catalog, Path("usr/share/48link") / catalog)
    for f in DOCS + LICENSE_DOCS:
        install(f, "usr/share/doc/48link/" + f)
    install("packaging/copyright", "usr/share/doc/48link/copyright")
    for notice in NOTICES:
        install(notice, Path("usr/share/doc/48link") / notice)
    # Markdown evidence links resolve in both the checkout and installed documentation.
    (pkg / "usr/share/doc/48link/reference").symlink_to("../../48link/reference")
    (pkg / "usr/share/doc/48link/manual").symlink_to("../../48link/manual")
    for evidence in SCREENSHOTS + VERIFICATION + SUITES:
        install(evidence, Path("usr/share/doc/48link") / evidence)
    return manual, catalogs


def verified_files(directory, manifest):
    """Read only explicitly named, digest-verified members of a source or notice set."""
    for line in (BASE / manifest).read_text(encoding="utf-8").splitlines():
        digest, member = line.split(maxsplit=1)
        name = Path(member)
        if name.is_absolute() or ".." in name.parts:
            raise ValueError(f"Invalid manifest entry in {manifest}")
        source = directory / name
        if not (BASE / source).resolve().is_relative_to((BASE / directory).resolve()):
            raise ValueError(f"Source escapes {directory}: {name}")
        if sha256((BASE / source).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Digest mismatch: {source}")
        yield source


def install_snap_engine(root):
    binary = BASE / "engine/prebuilt/amd64/saturnus"
    if not verified_gx_engine(binary):
        raise ValueError("Build the reviewed Saturnus GX engine as described in SNAP.md.")
    target = root / ENGINE_LOCATION
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(binary, target)
    target.chmod(0o755)
    for notice in engine_notices():
        target = root / "usr/share/doc/48link" / notice
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(BASE / notice, target)
        target.chmod(0o644)


def engine_notices():
    directory = Path("notices/saturnus-gx")
    manifest = directory / "SHA256SUMS"
    return [manifest, *verified_files(directory, manifest)]


def build(source_dir=None):
    sources = [p.relative_to(BASE) for p in sorted((BASE / "translations").glob("48link*.ts"))]
    with tempfile.TemporaryDirectory(prefix="build-48link-") as tmp:
        pkg = Path(tmp) / "root"
        manual, catalogs = install_payload(pkg)
        if source_dir is None:
            control = pkg / "DEBIAN/control"
            control.parent.mkdir()
            copyfile(BASE / "packaging/control", control)
            control.chmod(0o644)
            run(["dpkg-deb", "--root-owner-group", "--build", str(pkg), str(BASE.parent)], check=True)
    more = ["48link", "fake_peer.py", "test_ui.py", "test_core.py", "test_gx_directory.py", "build.py",
            "test_serial_guard.py", "test_physical_transport.py", "test_serial_diagnostics.py", "test_serial_selection.py",
            "test_directory_refresh.py", "test_kermit_trace.py",
            "test_file_chooser.py", "test_appearance.py", "test_window_resizing.py",
            "test_emulator.py", "test_emulator_ui.py", "test_emulator_transport.py", "test_private_control.py",
            "test_calculator_panel.py", "test_calculator_window.py", "test_private_session.py",
            "test_program_runner.py", "test_run_source.py", "test_execution_ui.py", "test_integrity.py", "test_restoration.py",
            "test_run_recovery.py", "test_transfer_ui.py", "test_editor_integration.py", "test_editor_workspace.py",
            "test_rpl_editor.py", "test_editor_templates.py", "test_rpl_commands.py", "test_rpl_highlighter.py",
            "test_syntax_ui.py", "test_command_reference.py", "test_reference_ui.py", "test_firmware_test.py",
            "test_rpl_test_suite.py", "test_rpl_test_runner.py", "test_rpl_test_manager.py",
            "test_manual_ui.py", "test_manual_resources.py", "support.json", "test_support.py",
            "test_support_packaging.py"]
    trial = ["tools/saturnus/automated_rpl_trial.py", "tools/saturnus/reference_trial.py", "tools/saturnus/syntax_trial.py", "tools/saturnus/editor_templates_trial.py", "tools/saturnus/editor_workspace_trial.py",
             "tools/saturnus/integrity_trial.py", "tools/saturnus/restore_trial.py",
             "tools/saturnus/recovery_gui_trial.py", "tools/saturnus/run_recovery_trial.py", "SATURNUS-TRIAL.md", "SATURNUS-KERMIT.md", "tools/saturnus/gui_trial.py", "tools/saturnus/kermit_trial.py",
             "tools/saturnus/private_kermit.py", "tools/saturnus/fault_checks.py"]
    private_control = ["SATURNUS-PRIVATE-CONTROL.md", "tools/saturnus/panel_trial.py", "tools/saturnus/editor_run_trial.py",
                       "tools/saturnus/private_control_trial.py", "tools/saturnus/private_control_isolation.py",
                       "tools/saturnus/private_engine_checks.py", "tools/saturnus/saturnus-v0.12.1-private-control.patch",
                       "docs/verification/48l-011b1/descriptor-checks.json",
                       "docs/verification/48l-011b1/live-results.json", "docs/verification/48l-011b1/trace-and-lcd.json"]
    fixtures = ["tests/fixtures/PROVENANCE.md", "tests/fixtures/48link_fr.ts", "tests/fixtures/48link_fr.qm",
                "tests/fixtures/saturnus/48gx-dir.txt", "tests/fixtures/saturnus/48gx-dir-sub.txt",
                "tests/fixtures/saturnus/PROVENANCE.md"]
    snap_sources = ["snap/snapcraft.yaml", "snap/local/launch", "snap/local/fonts.conf",
                    "snap/gui/48link.desktop", "test_snap_runtime.py", "test_snap_bundled.py", "test_saturnus_packaging.py",
                    "tests/installed_snap_x11.py"]
    engine_sources = [Path("engine/saturnus-gx.sha256"),
                      *verified_files(Path("engine/saturnus-gx"), "engine/saturnus-gx.sha256"),
                      Path("engine/saturnus-gx-build/SHA256SUMS"),
                      *verified_files(Path("engine/saturnus-gx-build"), "engine/saturnus-gx-build/SHA256SUMS"),
                      *engine_notices()]
    engine_sources += [Path("compliance/48l-021b") / name for name in (
        "GX-TOOLCHAIN-INPUTS.json","GX-CARGO-INPUTS.tsv","PATCH-LICENSE.md","RUST-RUNTIME.md",
        "SOURCE-CONSTANTS.md","GX-ROM-SCAN.txt","GX-ENGINE-SCAN.json","REDUCED-ENGINE.md",
        "EMBEDDED-DATA.md","EMBEDDED-DATA.tsv","verify_embedded.py","verify_reduced.py","check_rom_windows.py",
    )]
    packaging = ["packaging/control", "packaging/48link.desktop", "packaging/48link.svg", "packaging/copyright", *NOTICES, *LICENSE_DOCS]
    output = source_dir or BASE.parent
    output.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(output / SRC, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in MODULES + REFERENCE + SUITES + DOCS + SCREENSHOTS + VERIFICATION + more + trial + private_control + PATCH_INPUTS + fixtures + packaging + snap_sources + engine_sources + list(PNG_ICONS.values()) + sources + catalogs + manual:
            archive.write(BASE / rel, Path("48Link") / rel)
    print(SRC)


def snap_donation_field(config_path):
    """Return a YAML field suitable for a future snapcraft.yaml, or omit it."""
    from support import donation_url
    url = donation_url(config_path)
    if url is None:
        return ""
    # A JSON-quoted string is also a YAML double-quoted scalar.
    return "donation: " + json.dumps(bytes(url.toEncoded()).decode("ascii"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group()
    command.add_argument("--source-dir", metavar="DIR", type=Path,
                         help="write only the matching allowlisted source ZIP into DIR")
    command.add_argument("--snap-payload", metavar="DIR", type=Path,
                         help="stage application files in a Snap part installation directory")
    command.add_argument("--snap-engine", metavar="DIR", type=Path,
                         help="stage the digest-verified GX binary and its license notices")
    command.add_argument("--snap-donation", action="store_true",
                        help="print the configured Snapcraft donation field and exit")
    args = parser.parse_args()
    if args.snap_payload is not None:
        install_payload(args.snap_payload)
    elif args.snap_engine is not None:
        install_snap_engine(args.snap_engine)
    elif args.snap_donation:
        field = snap_donation_field(BASE / "support.json")
        if field:
            print(field)
    else:
        build(args.source_dir)
