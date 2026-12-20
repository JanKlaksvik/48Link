# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise packaging with reserved, offline test data."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build


BASE = Path(__file__).resolve().parent
# Reserved by RFC 2606. The test only serializes the value locally.
FIXTURE = "https://example.invalid/a%20b?x=1&y=two"


class SupportPackagingTests(unittest.TestCase):
    def test_metadata_omits_missing_empty_and_invalid_settings(self):
        with TemporaryDirectory() as temp:
            config = Path(temp) / "support.json"
            self.assertEqual(build.snap_donation_field(config), "")
            for value in ("", "not a URL", "file:///tmp/fixture"):
                with self.subTest(value=value):
                    config.write_text(json.dumps({"donation_url": value}), encoding="utf-8")
                    self.assertEqual(build.snap_donation_field(config), "")

    def test_metadata_exports_the_configured_https_url(self):
        with TemporaryDirectory() as temp:
            config = Path(temp) / "support.json"
            config.write_text(json.dumps({"donation_url": FIXTURE}), encoding="utf-8")
            key, value = build.snap_donation_field(config).split(": ", 1)
            self.assertEqual(key, "donation")
            self.assertEqual(json.loads(value), FIXTURE)

    @unittest.skipUnless(shutil.which("dpkg-deb"), "requires dpkg-deb")
    def test_local_packages_include_the_configured_support_resources(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            checkout = work / "48Link"
            checkout.mkdir()
            for item in BASE.iterdir():
                if item.name not in {"__pycache__", "dist", "engine-dev", "support.json"} and not item.name.startswith("."):
                    (checkout / item.name).symlink_to(item, target_is_directory=item.is_dir())
            config = checkout / "support.json"
            config.write_text(json.dumps({"donation_url": FIXTURE}), encoding="utf-8")
            with patch.object(build, "BASE", checkout), redirect_stdout(StringIO()):
                build.build()
            root = work / "package"
            subprocess.run(["dpkg-deb", "-x", next(work.glob("*.deb")), root], check=True)
            share = root / "usr/share/48link"
            docs = root / "usr/share/doc/48link"
            with ZipFile(work / build.SRC) as archive:
                for resource in ["support.py", "support.json"]:
                    expected = (checkout / resource).read_bytes()
                    self.assertEqual((share / resource).read_bytes(), expected)
                    self.assertEqual(archive.read("48Link/" + resource), expected)
                for resource in ["SUPPORT-DEVELOPMENT.md", "docs/screenshots/support-light.png",
                                 "docs/screenshots/support-dark.png"]:
                    self.assertEqual((docs / resource).read_bytes(), archive.read("48Link/" + resource))
            self.assertEqual(build.snap_donation_field(share / "support.json"),
                             build.snap_donation_field(config))
