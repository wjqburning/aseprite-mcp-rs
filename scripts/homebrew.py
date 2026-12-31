"""Generate the tap formula only from verified, published macOS archives."""
from pathlib import Path
import argparse
import re

from mcpb import digest, native
from release import NAME, version


def formula(tag, arm, intel):
    template = Path(__file__).with_name(NAME + ".rb.in").read_text()
    return (template.replace("@VERSION@", version(tag))
            .replace("@ARM@", arm).replace("@INTEL@", intel))


def update(tag, packages, path):
    requested = version(tag)
    hashes = []
    for arch in ("aarch64", "x86_64"):
        target = arch + "-apple-darwin"
        native(packages, tag, target)
        hashes.append(digest((packages / f"{NAME}-{tag}-{target}.tar.gz").read_bytes()))
    content = formula(tag, *hashes)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected the existing tap formula")
    current = path.read_text()
    installed, = re.findall(r'^  version "([0-9]+\.[0-9]+\.[0-9]+)"$', current, re.M)
    if tuple(map(int, installed.split("."))) > tuple(map(int, requested.split("."))):
        raise ValueError(f"Refusing to downgrade {installed} to {requested}")
    if installed == requested:
        if current != content:
            raise ValueError("Formula differs for an already published version")
        print(f"Tap already matches {tag}")
        return
    path.write_text(content)
    print(f"Updated {NAME} from {installed} to {requested}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("packages", type=Path)
    parser.add_argument("formula", type=Path)
    args = parser.parse_args()
    update(args.tag, args.packages, args.formula)
