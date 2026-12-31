"""Compare a release with its public MCP Registry record before retrying."""
import argparse
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from release import SERVER_ID


def present(expected):
    server = quote(SERVER_ID, safe="")
    version = quote(expected["version"], safe="")
    url = f"https://registry.modelcontextprotocol.io/v0.1/servers/{server}/versions/{version}"
    try:
        with urlopen(url, timeout=20) as response:
            record = json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return False
        raise
    status = record["_meta"]["io.modelcontextprotocol.registry/official"]["status"]
    if status != "active" or record["server"] != expected:
        raise ValueError("Existing registry entry is inactive or differs from the GitHub release")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--require", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    exists = present(manifest)
    if args.require:
        # The public read API may lag a successful publication.
        for delay in (2, 4, 8, 16):
            if exists:
                break
            time.sleep(delay)
            exists = present(manifest)
        if not exists:
            raise SystemExit("Published version is not visible yet. Check before retrying.")
    print("present=" + str(exists).lower())
