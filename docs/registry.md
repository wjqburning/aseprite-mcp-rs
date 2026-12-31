# MCP bundles and the official Registry

[中文](registry.zh-CN.md) · [CI](../.github/workflows/ci.yml) · [Distribution workflow](../.github/workflows/registry.yml)

Aseprite MCP RS is a local stdio server. Aseprite must be installed separately. Its MCPB contains only the server executables, the manifest and license notices. The executable embeds the tools and skills. The client must support binary extensions, platform overrides and executable permissions. The bundle is unsigned. Use the [native archives](clients.md) when your client cannot install it.

## Build without publishing

Run **CI → Run workflow** on a trusted branch. The four native builds must pass before the bundle job runs. Download the `package-mcpb` artifact to inspect the bundle, its SHA-256 file and `server.json`. The URLs in the preview describe a future release. A manual CI run does not upload release assets or register a server.

To reproduce, download the four native CI archives and their checksums from one commit into a single directory called `packages`. Use macOS with `lipo` or Linux with `llvm-lipo`. Replace the example tag with the matching stable version. Use a fresh output directory.

```sh
python3 -B scripts/mcpb.py v0.11.0 packages --output bundle
python3 -B tests/mcpb.py v0.11.0 bundle
python3 -B scripts/mcpb.py v0.11.0 bundle
mcp-publisher validate bundle/server.json --offline
```

The macOS command runs a universal Apple Silicon / Intel executable. The Windows and Linux overrides each select a native x64 executable. The [MCPB CLI](https://github.com/modelcontextprotocol/mcpb) can unpack the archive and validate its root manifest. Smoke-test the extracted command with `python3 -B tests/skills.py --server PATH`.

## Stable release distribution

After all four native builds and the MCPB pass and GitHub has the release assets, CI calls [Sync MCP Registry and Homebrew](../.github/workflows/registry.yml). Prereleases and routine CI runs skip distribution.

- The [official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) receives the same MCPB via [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions). The job checks the release manifest, URL and SHA-256. An existing entry for that version must be active and match exactly.
- The [Homebrew tap](https://github.com/wjqburning/homebrew-tap) uses the Apple Silicon and Intel archives from the same release. The job verifies both before generating the formula. Store the tap-only write deploy key in the source repository’s `HOMEBREW_TAP_SSH_KEY` Actions secret. The tap tests installation on both architectures after a formula change. Users can run `brew update` and `brew upgrade wjqburning/tap/aseprite-mcp-rs`.

For recovery, inspect the failed job first. Run the distribution workflow on `main` with the stable tag and leave `publish` unchecked to validate only. Enable it to retry both channels. Matching versions skip publication. Conflicts and downgrades stop the affected job. Never replace published assets.

## crates.io

The version in `Cargo.toml` drives the server, embedded Lua runtime, native archives, MCPB, `server.json` and Cargo package. Update the manifest and refresh `Cargo.lock` together. The GitHub Release tag must equal `v` followed by this version. The bridge extension has its own version.

### Verify without publishing

From a clean commit with stable Rust, run:

```sh
python3 -B tests/crate.py
cargo publish --locked --dry-run --registry crates-io
```

The test runs `cargo package --locked` in `target/crate-check`, checks the archive and temporarily installs its extracted sources. It verifies the server version, tools and skills over stdio. The dry run is for an unpublished version. Neither command uploads a package. Keep the visible `mcp-name` identifier in both READMEs. The [MCP Registry](https://modelcontextprotocol.io/registry/package-types) checks rendered text for Cargo ownership. The current Registry workflow continues to advertise MCPB only.

### First publication and automation

1. Leave the repository variable `CRATES_IO_TRUSTED_PUBLISHING` unset. Wait for an approved stable GitHub Release containing these changes, four passing native builds, MCPB checks and successful asset upload. Use a clean checkout of that exact tag. The original v0.9.0 tag predates this workflow.
2. Verify the tag with `python3 -B scripts/release.py "$(git describe --tags --exact-match HEAD)"` and run the checks above. [crates.io requires an API token for the first publication](https://crates.io/docs/trusted-publishing/). With separate release approval, use a short-lived token locally for `cargo publish --locked --registry crates-io`. Revoke it afterwards. Never commit it or add it to GitHub secrets.
3. Confirm the version and test `cargo install --locked aseprite-mcp-rs --version "=X.Y.Z"` with that exact version. In the crate's Trusted Publishing settings, authorize GitHub repository `wjqburning/aseprite-mcp-rs`, workflow filename `ci.yml`, with no environment. Then set the GitHub Actions repository variable `CRATES_IO_TRUSTED_PUBLISHING` to `true`.
4. On subsequent stable releases, the CI job runs after asset upload, verifies the tag and rehearses publication before requesting a short-lived OIDC token. Pushes, pull requests, manual CI and prereleases cannot publish to crates.io.

If publication fails, check the exact version on crates.io before retrying. If absent, fix the cause and rerun only the failed publishing job for the same release commit. Do not rerun the asset upload or overwrite a published version. To disable automation, remove the repository variable.
