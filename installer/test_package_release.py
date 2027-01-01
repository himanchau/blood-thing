import posixpath
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

import package_release as release


class PreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / ".local" / "checkout"
        self.root.mkdir(parents=True)
        self.files = self.root / "files.txt"
        patcher = patch.multiple(release, ROOT=self.root, FILES=self.files)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_archive_members_are_checked_for_private_names(self):
        (self.root / "README.md").write_text("preview")
        self.files.write_text("README.md\n")
        release.package()
        with zipfile.ZipFile(self.root / "dist/blood-thing-preview.zip") as archive:
            self.assertEqual(archive.namelist(), ["blood-thing/README.md"])

    def test_reject_private_and_noncanonical_members(self):
        for name in [".local/data", "radio.json", "docs/.env.dev", "docs/../secret",
                     "./README.md", str(self.root / "README.md"), r"docs\private"]:
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
                self.files.write_text(name + "\n")
                with self.assertRaises(ValueError):
                    release.package()

    def test_reject_promo_media_private_projects_and_oversize_files(self):
        for name in ["docs/blood-thing.mp4", "docs/preview.gif", "docs/shift-hero.jpg",
                     "launch/scene.cjs", "Launch/other.cjs", "experiments/range/map.py",
                     "Backups/data", "Docs/Preview.gif",
                     "blood-thing-backups/manifest.json", "dist/build", "docs/large.png"]:
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("wb") as f:
                    f.truncate(2 * 1024 * 1024 + 1 if name == "docs/large.png" else 1)
                self.files.write_text(name + "\n")
                with self.assertRaises(ValueError):
                    release.package()

    def test_repackaging_offline_readme_is_deterministic(self):
        path = self.root / "README.md"
        data = b"Dash\n<!-- repo-only -->\n[Film](docs/demo.mp4)\n<!-- /repo-only -->\n\nInstall\n"
        path.write_bytes(data)
        self.files.write_text("README.md\n")
        release.package()
        self.assertEqual(path.read_bytes(), data)
        bundle = self.root / "dist/blood-thing-preview.zip"
        original = bundle.read_bytes()
        with zipfile.ZipFile(bundle) as z:
            path.write_bytes(z.read("blood-thing/README.md"))
        self.assertEqual(path.read_bytes(), b"Dash\nInstall\n")
        release.package()
        self.assertEqual(bundle.read_bytes(), original)

    def test_reject_unbalanced_or_duplicate_film_markers(self):
        start, end = b"<!-- repo-only -->", b"<!-- /repo-only -->"
        for data in (start, end, end + start, (start + end) * 2):
            with self.subTest(data=data), self.assertRaises(ValueError):
                release.offline_readme(data)


class ReleaseDocsTests(unittest.TestCase):
    def test_offline_docs_link_to_packaged_files(self):
        names = set(release.FILES.read_text().splitlines())
        for name in sorted(names):
            if not name.endswith(".md"):
                continue
            data = (release.ROOT / name).read_bytes()
            if name == "README.md":
                data = release.offline_readme(data)
                self.assertIn(b"## Install on Car Thing", data)
            for link in re.findall(r'(?:\]\(|(?:href|src)=")([^)"\n]+)', data.decode()):
                url = urlsplit(link)
                if url.scheme or url.netloc or not url.path:
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
                with self.subTest(source=name, link=link):
                    self.assertTrue(target in names or any(n.startswith(target + "/") for n in names))
