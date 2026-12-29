#!/usr/bin/env bash
# Run from the repository root after cargo build --release --locked.
set -euo pipefail

name=aseprite-mcp-rs
host=$(rustc -vV | awk '/^host:/ {print $2}')
if [[ -z "$host" || "${TARGET:-$host}" != "$host" ]]; then
  echo "Expected ${TARGET:-native} but rustc targets $host" >&2
  exit 1
fi
metadata=$(cargo metadata --locked --no-deps --format-version 1)
version=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["packages"][0]["version"])' <<< "$metadata")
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
cp "target/release/$name" README*.md LICENSE MIGRATION.md Cargo.toml Cargo.lock tools.json \
  CHANGELOG.md CONTRIBUTING.md CODE_OF_CONDUCT.md SECURITY.md "$tmp/$base/"
cp data/api/LICENSE.txt "$tmp/$base/data/api/"
cp -R docs skills "$tmp/$base/"
export COPYFILE_DISABLE=1
tar -C "$tmp" -czf "$tmp/$base.tar.gz" "$base"
tar -C "$tmp/check" -xzf "$tmp/$base.tar.gz"
python3 -B tests/skills.py --server "$tmp/check/$base/$name"
(
  cd "$tmp"
  shasum -a 256 "$base.tar.gz" > "$base.tar.gz.sha256"
  shasum -a 256 -c "$base.tar.gz.sha256"
)
mv "$tmp/$base.tar.gz" "$tmp/$base.tar.gz.sha256" "$dest/"
