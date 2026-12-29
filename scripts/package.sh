#!/usr/bin/env bash
# Run from the repository root after cargo build --release --locked.
set -euo pipefail

name=aseprite-mcp-rs
host=$(rustc -vV | awk '/^host:/ {print $2}' | tr -d '\r')
exe=$name
python=python3
if [[ "$host" == *-windows-msvc ]]; then
  exe="$name.exe"
  python=python
fi
if [[ -z "$host" || "${TARGET:-$host}" != "$host" ]]; then
  echo "Expected ${TARGET:-native} but rustc targets $host" >&2
  exit 1
fi
metadata=$(cargo metadata --locked --no-deps --format-version 1)
version=$("$python" -c 'import json,sys; print(json.load(sys.stdin)["packages"][0]["version"],end="")' <<< "$metadata")
if [[ -n "${RELEASE_TAG:-}" && "$RELEASE_TAG" != "v$version" ]]; then
  echo "Release tag must match Cargo.toml (v$version)" >&2
  exit 1
fi

base="$name-v$version-$host"
dest=target/packages
mkdir -p "$dest"
tmp=$(mktemp -d "$dest/.package.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/$base/data/api" "$tmp/check"
cp "target/release/$exe" README*.md LICENSE MIGRATION.md Cargo.toml Cargo.lock tools.json \
  CHANGELOG.md CONTRIBUTING.md CODE_OF_CONDUCT.md SECURITY.md "$tmp/$base/"
cp data/api/LICENSE.txt "$tmp/$base/data/api/"
cp -R docs skills "$tmp/$base/"
export COPYFILE_DISABLE=1
if [[ "$host" == *-windows-msvc ]]; then
  archive="$base.zip"
  (cd "$tmp" && "$python" -m zipfile -c "$archive" "$base" && "$python" -m zipfile -e "$archive" check)
else
  archive="$base.tar.gz"
  tar -C "$tmp" -czf "$tmp/$archive" "$base"
  tar -C "$tmp/check" -xzf "$tmp/$archive"
fi
"$python" -B tests/skills.py --server "$tmp/check/$base/$exe"
(
  cd "$tmp"
  if command -v sha256sum >/dev/null; then
    hash=(sha256sum)
  else
    hash=(shasum -a 256)
  fi
  "${hash[@]}" "$archive" > "$archive.sha256"
  "${hash[@]}" -c "$archive.sha256"
)
mv "$tmp/$archive" "$tmp/$archive.sha256" "$dest/"
