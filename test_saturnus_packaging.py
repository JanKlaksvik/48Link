# SPDX-License-Identifier: GPL-3.0-only
"""Verify the reviewed Saturnus source subset and distribution boundary."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build


BASE = Path(__file__).resolve().parent
REPLAY = Path("tools/saturnus/upstream-patch-inputs")
PATCH = Path("tools/saturnus/saturnus-v0.12.1-private-control.patch")


class SaturnusPackagingTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("patch"), "requires GNU patch")
    def test_patch_reproduces_all_seven_reviewed_files(self):
        def check_manifest(root, entries):
            for line in entries:
                value, path = line.split(maxsplit=1)
                self.assertEqual(sha256((root / path).read_bytes()).hexdigest(), value, path)

        self.assertEqual(sha256((BASE / PATCH).read_bytes()).hexdigest(),
                         "77ef60415b0dd6ade8c6833699b5200a5904f29dc6961fdea4be52ef940194a6")
        with TemporaryDirectory() as work:
            checkout = Path(work) / "tree"
            shutil.copytree(BASE / REPLAY, checkout)
            check_manifest(checkout, (checkout / "SHA256SUMS").read_text().splitlines())
            subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-i", str(BASE / PATCH)],
                           cwd=checkout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
            after = (checkout / "PATCHED.sha256").read_text().splitlines()
            self.assertEqual(len(after), 7)
            check_manifest(checkout, after)

    def test_runtime_payload_carries_original_notices_and_scoped_mit_grant(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            build.install_payload(root)
            docs = root / "usr/share/doc/48link"
            for name in ("LICENSE", "AI_NOTICE", "48LINK-MODIFICATIONS.md"):
                rel = Path("notices/saturnus") / name
                self.assertEqual((docs / rel).read_bytes(), (BASE / rel).read_bytes())
            self.assertFalse(any(p.name == "saturnus" and p.is_file() for p in root.rglob("*")))
            self.assertFalse((docs / REPLAY).exists())

    @unittest.skipUnless(shutil.which("dpkg-deb"), "requires dpkg-deb")
    def test_source_packaging_omits_local_engine_firmware_and_unreviewed_assets(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            checkout = work / "48Link"
            checkout.mkdir()
            for item in BASE.iterdir():
                if item.name in ("engine-dev", "private-archive", "dist", "stage", "prime", "parts", "__pycache__", "tools") or item.name.startswith("."):
                    continue
                (checkout / item.name).symlink_to(item, target_is_directory=item.is_dir())
            shutil.copytree(BASE / "tools", checkout / "tools")
            forbidden = [Path("engine-dev/bin/saturnus"), REPLAY / "extra/keyboard.tsv",
                         REPLAY / "golden/display.png", REPLAY / "gxrom-r", REPLAY / "saved.state"]
            for rel in forbidden:
                (checkout / rel.parent).mkdir(parents=True, exist_ok=True)
                (checkout / rel).write_bytes(b"synthetic test marker")
            with patch.object(build, "BASE", checkout), redirect_stdout(StringIO()):
                build.build()
            with ZipFile(work / build.SRC) as archive:
                names = {Path(n).relative_to("48Link") for n in archive.namelist()}
                self.assertEqual({p for p in names if p.is_relative_to(REPLAY)}, set(build.PATCH_INPUTS))
                self.assertIn(PATCH, names)
                self.assertIn(Path("engine/saturnus-gx/Cargo.lock"), names)
                self.assertIn(Path("engine/saturnus-gx-build/build.py"), names)
                self.assertIn(Path("notices/saturnus-gx/SHA256SUMS"), names)
                self.assertFalse(any(p.parts[:2] == ("engine","prebuilt") for p in names))
                self.assertFalse(any(p.suffix == ".crate" for p in names))
                self.assertFalse(names.intersection(forbidden))
                for rel in build.PATCH_INPUTS:
                    self.assertEqual(archive.read("48Link/" + str(rel)), (BASE / rel).read_bytes())
