"""Offline regression tests for stable release distribution."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import homebrew
import mcpb
import registry_status


class TapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.formula = self.root / "aseprite-mcp-rs.rb"
        self.formula.write_text(homebrew.formula("v0.9.0", "a" * 64, "b" * 64))
        self.digests = []
        for arch in ("aarch64", "x86_64"):
            base = f"aseprite-mcp-rs-v0.10.0-{arch}-apple-darwin"
            path = self.root / (base + ".tar.gz")
            with tarfile.open(path, "w:gz") as archive:
                info = tarfile.TarInfo(f"{base}/aseprite-mcp-rs")
                info.mode = 0o755
                info.size = len(arch)
                archive.addfile(info, io.BytesIO(arch.encode()))
            sha = mcpb.digest(path.read_bytes())
            self.digests.append(sha)
            Path(str(path) + ".sha256").write_text(f"{sha}  {path.name}\n")

    def update(self):
        homebrew.update("v0.10.0", self.root, self.formula)

    def test_advance_and_replay(self):
        self.update()
        result = self.formula.read_text()
        self.assertIn('version "0.10.0"', result)
        arm, intel = result.split("on_intel do")
        self.assertIn(self.digests[0], arm)
        self.assertIn(self.digests[1], intel)
        self.update()
        self.assertEqual(result, self.formula.read_text())

    def test_downgrade_and_same_version_drift(self):
        for tag in ("v0.11.0", "v0.10.0"):
            before = homebrew.formula(tag, "0" * 64, "1" * 64)
            self.formula.write_text(before)
            with self.assertRaises(ValueError):
                self.update()
            self.assertEqual(before, self.formula.read_text())

    def test_bad_checksum_keeps_formula(self):
        before = self.formula.read_bytes()
        next(self.root.glob("*x86_64*.tar.gz")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.update()
        self.assertEqual(before, self.formula.read_bytes())


class RegistryTests(unittest.TestCase):
    expected = mcpb.registry("v0.10.0", "a" * 64)

    def test_only_404_is_absent(self):
        for status in (404, 403, 429, 500):
            with patch.object(registry_status, "urlopen", side_effect=HTTPError(
                    "url", status, "response", {}, None)):
                if status == 404:
                    self.assertFalse(registry_status.present(self.expected))
                else:
                    with self.assertRaises(HTTPError):
                        registry_status.present(self.expected)

    def test_idempotence_and_conflicts(self):
        for status, sha in (("active", "a"), ("deleted", "a"), ("active", "b")):
            body = {"server": mcpb.registry("v0.10.0", sha * 64),
                    "_meta": {"io.modelcontextprotocol.registry/official": {"status": status}}}
            with patch.object(registry_status, "urlopen", return_value=io.BytesIO(json.dumps(body).encode())) as get:
                if status == "active" and sha == "a":
                    self.assertTrue(registry_status.present(self.expected))
                    self.assertIn("io.github.wjqburning%2Faseprite-mcp-rs/versions/0.10.0", get.call_args.args[0])
                else:
                    with self.assertRaises(ValueError):
                        registry_status.present(self.expected)


if __name__ == "__main__":
    unittest.main()
