"""Build and check the crates.io archive without uploading it."""
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from acceptance import ROOT, session
from skills import check_catalog

sys.path.insert(0, str(ROOT / "scripts"))
import release


class CrateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tag = release.cargo_tag()
        cls.version = release.version(cls.tag)
        # The checkout and Cargo's extracted source must not reuse each other's
        # generated files in OUT_DIR, even when the version is unchanged.
        cls.target = ROOT / "target/crate-check"
        subprocess.run(["cargo", "package", "--locked", "--target-dir", cls.target],
                       cwd=ROOT, check=True)
        cls.source = cls.target / "package" / f"{release.NAME}-{cls.version}"

    def test_release_tag(self):
        self.assertEqual(release.cargo_tag(self.tag), self.tag)
        for bad in ("", "main", self.version, self.tag + "-rc.1", self.tag + "1"):
            with self.subTest(tag=bad), self.assertRaises(ValueError):
                release.cargo_tag(bad)

    def test_archive(self):
        with tarfile.open(str(self.source) + ".crate", "r:gz") as archive:
            files = {m.name.split("/", 1)[1] for m in archive if m.isfile()}
            for path in ("LICENSE", "data/api/LICENSE.txt", "Cargo.lock", "Cargo.toml.orig",
                         "tools.json", "engines/AsepritePackImporter.cs", "README.md", "README.zh-CN.md", "tests/fixtures/editor.rs"):
                original = "Cargo.toml" if path == "Cargo.toml.orig" else path
                self.assertEqual(archive.extractfile(f"{self.source.name}/{path}").read(),
                                 (ROOT / original).read_bytes(), path)
            for folder in ("src", "data", "extension", "skills", "lua"):
                expected = {p.relative_to(ROOT).as_posix() for p in (ROOT / folder).rglob("*")
                            if p.is_file() and not p.name.startswith(".")}
                self.assertEqual({p for p in files if p.startswith(folder + "/")}, expected)
            self.assertFalse(any(p.startswith((".github/", "docs/", "site/", "scripts/"))
                                 for p in files))
            self.assertEqual({p for p in files if p.startswith("tests/")}, {"tests/fixtures/editor.rs"})

    def test_readmes(self):
        for name in ("README.md", "README.zh-CN.md"):
            text = (self.source / name).read_text(encoding="utf-8")
            self.assertIn(f"cargo install --locked {release.NAME}", text)
            self.assertIn(f"`mcp-name: {release.SERVER_ID}`", text)

    def test_installed_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["cargo", "install", "--locked", "--offline", "--debug", "--path",
                            self.source, "--root", root, "--target-dir", self.target, "--bin", release.NAME],
                           check=True)
            exe = root / "bin" / (release.NAME + (".exe" if os.name == "nt" else ""))
            for discover in (False, True):
                with session(exe, root, False, discover=discover) as client:
                    if not discover:
                        self.assertEqual(client.info["serverInfo"]["version"], self.version)
                    check_catalog(client, False)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for the MCP catalog checks")
    unittest.main()
