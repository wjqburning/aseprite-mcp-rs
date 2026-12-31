# Contributing to aseprite-mcp-rs

Use [Issues](https://github.com/wjqburning/aseprite-mcp-rs/issues) for bugs and proposals. Search for an existing report first. For security concerns, see [SECURITY.md](SECURITY.md). Follow the [code of conduct](CODE_OF_CONDUCT.md).

## Development

1. Create a topic branch from `main`. Use stable Rust with Cargo, rustfmt and Clippy, plus Python 3.9 or newer.
2. Keep one change per pull request. Update the relevant tests and both languages of the affected docs. Preserve original attribution when changing bundled material.
3. Run the [Rust checks](docs/testing.md#rust-checks) and the following editor-free checks from the repository root.

```sh
cargo build --release --locked
python3 -B tests/batch_process.py
python3 -B tests/skills.py
bash scripts/package.sh
python3 -B tests/distribution.py
python3 -B tests/crate.py
```

Run the crate check from a clean commit. It verifies the packaged sources and licenses, tests the release tag and README identifiers, and installs the extracted crate into a temporary directory. See [crates.io publication](docs/registry.md#cratesio) for the one-time setup and release checks.

Changes to the tool catalog, Lua runtime or bridge also need [editor checks](docs/testing.md#batch-and-live-editing). Use disposable artwork. Report which platforms, versions and backends you tested, along with anything you could not verify.

## Packaging

Pushes to `main` and `feature/**` and pull requests test Linux and Windows x64. Use **Run workflow** on [CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml) for all [four targets](docs/clients.md#platforms) without publishing. On Windows use Git Bash and `python` for Python commands. Packaging writes a Windows ZIP or Unix tarball and a SHA-256 file to `target/packages/` and exercises the extracted server.

Only publication of a GitHub Release with a tag matching `v<package version>` triggers asset uploads. All targets must pass first. The workflow does not create tags or releases, overwrite existing assets, or distribute Aseprite.

Full CI also assembles a [cross-platform MCPB](docs/registry.md) from the four native archives. Stable releases sync the official MCP Registry and Homebrew tap after the GitHub assets upload. Use the [distribution workflow](.github/workflows/registry.yml) on `main` for manual checks or retries.
