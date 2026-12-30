"""Build one MCP bundle from the four native CI archives, or check a release."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "aseprite-mcp-rs"
OWNER = "wjqburning"
REPO = f"https://github.com/{OWNER}/{NAME}"
HOME = f"https://{OWNER}.github.io/{NAME}/"
TITLE = "Aseprite MCP RS"
DESCRIPTION = "Headless and live pixel art editing, animation checks and Paper2D export. Requires Aseprite."
MAC = f"server/darwin/{NAME}"
LINUX = f"server/linux/{NAME}"
WINDOWS = f"server/win32/{NAME}.exe"


def version(tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a stable vX.Y.Z release tag")
    return tag[1:]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(tag):
    def command(path):
        return {"command": "${__dirname}/" + path, "args": []}

    return {
        "manifest_version": "0.3", "name": NAME, "version": version(tag),
        "display_name": TITLE, "description": DESCRIPTION,
        "author": {"name": OWNER}, "homepage": HOME, "license": "MIT",
        "repository": {"type": "git", "url": REPO},
        "compatibility": {"platforms": ["darwin", "linux", "win32"]},
        "server": {
            "type": "binary", "entry_point": MAC,
            "mcp_config": {**command(MAC), "platform_overrides": {
                "linux": command(LINUX), "win32": command(WINDOWS)
            }}
        },
        "tools_generated": True,
    }


def registry(tag, bundle_hash):
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": f"io.github.{OWNER}/{NAME}", "title": TITLE, "description": DESCRIPTION,
        "websiteUrl": HOME, "version": version(tag),
        "repository": {"url": REPO, "source": "github"},
        "packages": [{
            "registryType": "mcpb", "transport": {"type": "stdio"},
            "identifier": f"{REPO}/releases/download/{tag}/{NAME}-{tag}.mcpb",
            "fileSha256": bundle_hash,
        }],
    }


def native(folder, tag, target):
    base = f"{NAME}-{tag}-{target}"
    windows = target.endswith("-windows-msvc")
    archive = folder / (base + (".zip" if windows else ".tar.gz"))
    checksum = Path(str(archive) + ".sha256").read_text().strip()
    sha = digest(archive.read_bytes())
    if checksum not in (sha + "  " + archive.name, sha + " *" + archive.name):
        raise ValueError(f"Invalid SHA-256 for {archive.name}")
    # Only read the expected entry. Never extract untrusted archive paths.
    if windows:
        with zipfile.ZipFile(archive) as z:
            return z.read(f"{base}/{NAME}.exe")
    with tarfile.open(archive, "r:gz") as tar:
        member = tar.getmember(f"{base}/{NAME}")
        if not member.isfile() or not member.mode & 0o111:
            raise ValueError(f"Missing executable in {archive.name}")
        return tar.extractfile(member).read()


def build(folder, tag, output):
    version(tag)
    linux = native(folder, tag, "x86_64-unknown-linux-gnu")
    windows = native(folder, tag, "x86_64-pc-windows-msvc")
    # MCPB platform overrides distinguish OS but not CPU architecture.
    with tempfile.TemporaryDirectory() as tmp:
        arm, intel, mac = (Path(tmp) / part for part in ("arm64", "x86_64", "mac"))
        arm.write_bytes(native(folder, tag, "aarch64-apple-darwin"))
        intel.write_bytes(native(folder, tag, "x86_64-apple-darwin"))
        lipo = shutil.which("lipo") or shutil.which("llvm-lipo-18") or "llvm-lipo"
        subprocess.run([lipo, "-create", arm, intel, "-output", mac], check=True)
        if set(subprocess.check_output([lipo, "-archs", mac], text=True).split()) != {"arm64", "x86_64"}:
            raise ValueError("macOS binary must support Apple Silicon and Intel")
        binaries = {MAC: mac.read_bytes(), LINUX: linux, WINDOWS: windows}

    output.mkdir(parents=True, exist_ok=True)
    bundle = output / f"{NAME}-{tag}.mcpb"
    with zipfile.ZipFile(bundle, "w") as z:
        def add(path, data, mode=0o644):
            info = zipfile.ZipInfo(path)
            info.create_system = 3
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)

        add("manifest.json", json.dumps(manifest(tag), indent=2) + "\n")
        for path, data in binaries.items():
            add(path, data, 0o755)
        for path in ["LICENSE", "data/api/LICENSE.txt"]:
            add(path, (ROOT / path).read_bytes())
    sha = digest(bundle.read_bytes())
    Path(str(bundle) + ".sha256").write_text(f"{sha}  {bundle.name}\n")
    (output / "server.json").write_text(json.dumps(registry(tag, sha), indent=2) + "\n")
    verify(output, tag)


def verify(folder, tag):
    version(tag)
    bundle = folder / f"{NAME}-{tag}.mcpb"
    sha = digest(bundle.read_bytes())
    if Path(str(bundle) + ".sha256").read_text().strip() != f"{sha}  {bundle.name}":
        raise ValueError("MCPB checksum mismatch")
    if json.loads((folder / "server.json").read_text()) != registry(tag, sha):
        raise ValueError("Registry metadata does not match the release")
    with zipfile.ZipFile(bundle) as z:
        expected = ["manifest.json", MAC, LINUX, WINDOWS, "LICENSE", "data/api/LICENSE.txt"]
        if sorted(z.namelist()) != sorted(expected) or z.testzip():
            raise ValueError("Invalid MCPB contents")
        if json.loads(z.read("manifest.json")) != manifest(tag):
            raise ValueError("Invalid MCPB manifest")
        for path in [MAC, LINUX, WINDOWS]:
            entry = z.getinfo(path)
            if not entry.file_size or entry.external_attr >> 16 != 0o100755:
                raise ValueError(f"Invalid executable {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path, help="Build from native archives instead of verifying")
    args = parser.parse_args()
    if args.output:
        build(args.folder, args.tag, args.output)
    else:
        verify(args.folder, args.tag)
