# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Exercise the shipped guide, its firmware examples and both local packages."""
from contextlib import redirect_stdout
from hashlib import sha256
from html.parser import HTMLParser
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from PyQt5.QtGui import QImage

import build
from run_source import encode_program


BASE = Path(__file__).resolve().parent
MANUAL = BASE / "manual"


class Markup(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.tags = []
        self.programs = []
        self.in_pre = False
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == "pre":
            self.in_pre = True
            self.programs.append("")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.in_pre = False

    def handle_data(self, data):
        if self.in_pre:
            self.programs[-1] += data

    def attrs(self, tag):
        return [attrs for name, attrs in self.tags if name == tag]


class ManualResourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {p.name: Markup(p) for p in sorted((MANUAL / "en").glob("*.html"))}
        cls.ordered = ["index.html", *sorted(n for n in cls.pages if n != "index.html")]

    def test_all_chapters_are_reachable_in_order_and_from_the_contents(self):
        self.assertEqual(list(range(1, 21)), [int(n[:2]) for n in self.ordered[1:]])
        contents = {a["href"] for a in self.pages["index.html"].attrs("a")}
        self.assertTrue(set(self.ordered[1:]) <= contents)
        for i, name in enumerate(self.ordered):
            with self.subTest(page=name):
                links = self.pages[name].attrs("a")
                if i:
                    self.assertIn("index.html", [a["href"] for a in links])
                    self.assertIn(self.ordered[i-1], [a["href"] for a in links if a.get("rel") == "prev"])
                if i < len(self.ordered) - 1:
                    self.assertIn(self.ordered[i+1], [a["href"] for a in links if a.get("rel") == "next"])

    def test_every_link_and_section_exists(self):
        for name, page in self.pages.items():
            anchors = [attrs["id"] for _, attrs in page.tags if "id" in attrs]
            self.assertEqual(len(anchors), len(set(anchors)), name)
            self.assertEqual(len(page.attrs("h1")), 1, name)
            self.assertEqual(page.attrs("html")[0]["lang"], "en", name)
            for link in page.attrs("a"):
                ref = urlsplit(link["href"])
                with self.subTest(page=name, href=link["href"]):
                    self.assertFalse(ref.scheme or ref.netloc or ref.query)
                    target = self.pages[unquote(ref.path) or name]
                    if ref.fragment:
                        self.assertIn(unquote(ref.fragment), [attrs.get("id") for _, attrs in target.tags])

    def test_pages_use_only_packaged_resources_and_readable_images(self):
        images = set()
        for name, page in self.pages.items():
            with self.subTest(page=name):
                self.assertEqual([link["href"] for link in page.attrs("link")], ["../manual.css"])
                for tag, attrs in page.tags:
                    self.assertNotIn(tag, {"script", "iframe", "embed", "object", "base", "video", "audio"})
                    self.assertFalse(any(k.startswith("on") for k in attrs))
                    if "src" in attrs:
                        self.assertEqual(tag, "img")
                        self.assertRegex(attrs["src"], r"^\.\./assets/[a-z0-9-]+\.png$")
                        self.assertTrue(attrs.get("alt", "").strip())
                        image = MANUAL / "en" / attrs["src"]
                        self.assertFalse(QImage(str(image)).isNull(), str(image))
                        images.add(image.resolve())
        self.assertEqual(images, set((MANUAL / "assets").glob("*.png")))
        css = (MANUAL / "manual.css").read_text(encoding="utf-8").lower()
        self.assertNotRegex(css, r"@import|url\s*\(")
        self.assertIn("prefers-color-scheme: dark", css)

    def test_worked_examples_match_revision_r_records(self):
        programs = self.pages["16-examples.html"].programs
        names = ("ARITHMETIC", "AVERAGE", "PYTHAG", "LOCALVAR", "BRANCH", "FORLOOP")
        self.assertEqual(len(programs), len(names) + 1)
        evidence = json.loads((BASE / "docs/verification/48l-017/results.json").read_text())
        self.assertEqual(evidence["firmware_revision"], "R")
        for name, program in zip(names, programs):
            with self.subTest(program=name):
                payload = encode_program(program)
                suite = evidence["example_suites"][name]
                self.assertEqual(payload, (BASE / "examples/rpl-tests" / suite["program"]).read_bytes())
                self.assertEqual(sha256(payload).hexdigest(), suite["source_sha256"])
                self.assertTrue(suite["results"])
                self.assertTrue(all(result["status"] == "PASS" for result in suite["results"]))
        flags = json.loads((BASE / "reference/firmware.json").read_text())
        record = next(entry for entry in flags["examples"] if entry["command"] == "FS?")
        self.assertEqual(flags["revision"], "R")
        self.assertEqual(programs[-1], record["source"])
        self.assertTrue(record["lcd_sha256"])
        self.assertEqual([str(v) for v in record["stack"]], ["77", "1"])

    @unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb is required to exercise Debian packaging")
    def test_built_deb_and_source_ship_identical_manual(self):
        resources = [p.relative_to(BASE) for p in MANUAL.rglob("*") if p.is_file()]
        with TemporaryDirectory() as work:
            checkout = Path(work) / "48Link"
            checkout.mkdir()
            for item in BASE.iterdir():
                if not item.name.startswith(".") and item.name not in {"engine-dev", "__pycache__", "manual"}:
                    (checkout / item.name).symlink_to(item, target_is_directory=item.is_dir())
            shutil.copytree(MANUAL, checkout / "manual")
            # A local screenshot awaiting review has no chapter reference.
            unlisted = Path("manual/assets/unlisted.png")
            (checkout / unlisted).write_bytes(b"unlisted QA fixture")
            with patch.object(build, "BASE", checkout), redirect_stdout(StringIO()):
                build.build()
            extracted = Path(work) / "snap-layout"
            subprocess.run(["dpkg-deb", "-x", next(Path(work).glob("*.deb")), extracted], check=True)
            share = extracted / "usr/share/48link"
            docs = extracted / "usr/share/doc/48link"
            self.assertTrue((docs / "manual/en/index.html").samefile(share / "manual/en/index.html"))
            with ZipFile(Path(work) / build.SRC) as archive:
                self.assertIsNone(archive.testzip())
                self.assertNotIn("48Link/" + str(unlisted), archive.namelist())
                self.assertFalse((share / unlisted).exists())
                for name in ("LICENSE", "COPYRIGHT.md", "THIRD-PARTY-NOTICES.md",
                             "SBOM.spdx.json", "CORRESPONDING-SOURCE.md"):
                    with self.subTest(document=name):
                        expected = (BASE / name).read_bytes()
                        self.assertEqual((docs / name).read_bytes(), expected)
                        self.assertEqual(archive.read("48Link/" + name), expected)
                self.assertEqual((docs / "copyright").read_bytes(),
                                 archive.read("48Link/packaging/copyright"))
                for name in ("LICENSE", "AI_NOTICE"):
                    notice = Path("notices/saturnus") / name
                    self.assertEqual((docs / notice).read_bytes(), (BASE / notice).read_bytes())
                    self.assertEqual(archive.read("48Link/" + str(notice)), (BASE / notice).read_bytes())
                for rel in [*resources, Path("manual_viewer.py")]:
                    with self.subTest(path=rel):
                        self.assertEqual((share / rel).read_bytes(), (BASE / rel).read_bytes())
                        self.assertEqual(archive.read("48Link/" + str(rel)), (BASE / rel).read_bytes())
                self.assertEqual({p.relative_to(share) for p in (share / "manual").rglob("*") if p.is_file()},
                                 set(resources))
