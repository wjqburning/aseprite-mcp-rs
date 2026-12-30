"""Regression checks for a freshly assembled release bundle."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mcpb


class BundleTests(unittest.TestCase):
    def test_registry(self):
        mcpb.verify(folder, tag)
        record = json.loads((folder / "server.json").read_text())
        self.assertEqual(record["name"], "io.github.wjqburning/aseprite-mcp-rs")
        self.assertLessEqual(len(record["description"]), 100)
        self.assertEqual(record["version"], tag[1:])
        package, = record["packages"]
        self.assertEqual(package["transport"], {"type": "stdio"})
        self.assertEqual(package["registryType"], "mcpb")
        self.assertTrue(package["identifier"].endswith(f"/{tag}/{bundle.name}"))

    def test_platform_commands(self):
        with zipfile.ZipFile(bundle) as archive:
            data = json.loads(archive.read("manifest.json"))
            self.assertEqual(data["version"], tag[1:])
            self.assertEqual(data["server"]["type"], "binary")
            config = data["server"]["mcp_config"]
            for platform, magic in [("linux", b"\x7fELF"), ("win32", b"MZ"),
                                    ("darwin", b"\xca\xfe\xba\xbe")]:
                cmd = config["platform_overrides"].get(platform, config)["command"]
                prefix = "${__dirname}/"
                self.assertTrue(cmd.startswith(prefix))
                path = cmd[len(prefix):]
                self.assertTrue(path.startswith(f"server/{platform}/"))
                with archive.open(path) as stream:
                    self.assertEqual(stream.read(len(magic)), magic)
                self.assertTrue(archive.getinfo(path).external_attr >> 16 & 0o111)

    def test_wrong_release(self):
        for bad in ["main", "../v0.9.0", "v0.9.0-rc", "v0.9.0/other"]:
            with self.assertRaises(ValueError):
                mcpb.verify(folder, bad)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                mcpb.build(Path(tmp), tag, Path(tmp) / "out")

    def test_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / bundle.name
            path.write_bytes(bundle.read_bytes())
            checksum = root / (path.name + ".sha256")
            checksum.write_bytes((folder / checksum.name).read_bytes())
            record = json.loads((folder / "server.json").read_text())
            record["packages"][0]["identifier"] = "https://example.com/wrong.mcpb"
            (root / "server.json").write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "metadata"):
                mcpb.verify(root, tag)
            with path.open("ab") as output:
                output.write(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                mcpb.verify(root, tag)

    def test_reject_bad_native_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / f"{mcpb.NAME}-{tag}-x86_64-unknown-linux-gnu.tar.gz"
            archive.write_bytes(b"bad archive")
            Path(str(archive) + ".sha256").write_text("0" * 64 + "  " + archive.name)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                mcpb.native(Path(tmp), tag, "x86_64-unknown-linux-gnu")


if __name__ == "__main__":
    tag = sys.argv.pop(1)
    folder = Path(sys.argv.pop(1))
    bundle = folder / f"{mcpb.NAME}-{tag}.mcpb"
    unittest.main()
