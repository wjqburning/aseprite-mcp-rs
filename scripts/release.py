"""Use Cargo's version for native packages, MCPB and crates.io."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
NAME = "aseprite-mcp-rs"
OWNER = "wjqburning"
SERVER_ID = f"io.github.{OWNER}/{NAME}"


def version(tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a stable vX.Y.Z release tag")
    return tag[1:]


def cargo_tag(expected=None):
    metadata = subprocess.check_output(
        ["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"], cwd=ROOT
    )
    package, = json.loads(metadata)["packages"]
    tag = "v" + package["version"]
    if package["name"] != NAME or (expected is not None and expected != tag):
        raise ValueError(f"Expected {NAME} release tag {tag} from Cargo.toml")
    version(tag)
    return tag


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", nargs="?", help="Require an exact match with Cargo.toml")
    print(cargo_tag(parser.parse_args().tag), end="")
