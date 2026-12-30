# MCP bundles and the official Registry

[中文](registry.zh-CN.md) · [CI](../.github/workflows/ci.yml) · [Manual publication](../.github/workflows/registry.yml)

Aseprite MCP RS is a local stdio server. Aseprite must be installed separately. Its MCPB contains only the server executables, the manifest and license notices. The executable embeds the tools and skills. The client must support binary extensions, platform overrides and executable permissions. The bundle is unsigned. Use the [native archives](clients.md) when your client cannot install it.

## Build without publishing

Run **CI → Run workflow** on a trusted branch. The four native builds must pass before the bundle job runs. Download the `package-mcpb` artifact to inspect the bundle, its SHA-256 file and `server.json`. The URLs in the preview describe a future release. A manual CI run does not upload release assets or register a server.

To reproduce, download the four native CI archives and their checksums from one commit into a single directory called `packages`. Use macOS with `lipo` or Linux with `llvm-lipo`. Replace the example tag with the matching stable version. Use a fresh output directory.

```sh
python3 -B scripts/mcpb.py v0.9.0 packages --output bundle
python3 -B tests/mcpb.py v0.9.0 bundle
python3 -B scripts/mcpb.py v0.9.0 bundle
mcp-publisher validate bundle/server.json --offline
```

The macOS command runs a universal Apple Silicon / Intel executable. The Windows and Linux overrides each select a native x64 executable. The [MCPB CLI](https://github.com/modelcontextprotocol/mcpb) can unpack the archive and validate its root manifest. Smoke-test the extracted command with `python3 -B tests/skills.py --server PATH`.

## Publish a future stable version

1. After the four-platform workflow and bundle checks pass, publish the matching GitHub Release separately. The release workflow attaches the native archives, MCPB, checksums and registry file. The existing v0.9.0 release predates this workflow and has only native archives and checksums.
2. Review the release and run **Publish existing MCPB to MCP Registry** on `main` with the release tag and `publish` unchecked. It downloads the public release assets, checks the manifest, download URL and digest, and runs the pinned publisher offline.
3. Only when publication is intended, rerun with `publish` checked. [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions) authenticates the repository. Confirm `io.github.wjqburning/aseprite-mcp-rs` and the version in the [registry](https://registry.modelcontextprotocol.io/). If publication fails, check whether the version is already listed before retrying. Never replace published files to repair a digest.

The [MCPB package rules](https://modelcontextprotocol.io/registry/package-types) require a public release URL and a SHA-256 digest. Offline checks cannot establish download availability or acceptance by the registry.
