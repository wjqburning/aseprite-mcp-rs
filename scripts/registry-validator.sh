#!/usr/bin/env bash
# Linux x64 CI only. Keep the publisher outside the uploaded build directory.
set -euo pipefail
version=v1.8.59
archive=mcp-publisher_linux_amd64.tar.gz
sha=e0ba114f5b674f9284de511a88103fbd9a3ec0020c036638ac755adca86e9808
cd "${RUNNER_TEMP:?}"
curl --fail --silent --show-error --location --retry 3 \
  "https://github.com/modelcontextprotocol/registry/releases/download/$version/$archive" -o "$archive"
echo "$sha  $archive" | sha256sum --check -
tar -xzf "$archive" mcp-publisher
