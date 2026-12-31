# Aseprite MCP RS

**English** · [简体中文](README.zh-CN.md)

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)

**Headless and live pixel art editing for AI agents**

Aseprite MCP RS is a local Rust [MCP](https://modelcontextprotocol.io/) server. Use Codex or Claude Code to check a sprite animation frame by frame in the background or edit an open Aseprite canvas. Preview GIFs and export sprite sheets for Unreal Paper2D.

[Documentation](https://wjqburning.github.io/aseprite-mcp-rs/) · [Download](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · [Codex](docs/clients.md#codex) · [Claude Code](docs/clients.md#claude-code) · [Examples](docs/examples.md) · [Benchmarks](docs/benchmark.md)

![A fox running through a moonlit forest, animated and exported with Aseprite MCP](docs/assets/moonrun.gif)

[Open the 24-frame sprite](docs/assets/moonrun.aseprite) · [Try the GIF export](docs/examples.md#moonrun)

## Quick start

1. **Install Aseprite separately.** Download, verify and extract the [package for your platform](docs/clients.md#platforms). The executable bundles 42 tools and 6 skills for macOS (Apple Silicon and Intel), Windows x64 and Linux x64.
2. [Connect your MCP client](docs/clients.md) over stdio using the extracted executable. Only connect trusted clients. The server can run Lua and editor commands, read and write files, and access the clipboard.
3. Call `get_status` and check `batch.version`. If the editor is missing, set [`ASEPRITE_PATH`](docs/guide.md#environment-variables).

## Try it

Copy the sprite above to an empty working directory. Leave the Aseprite GUI closed and ask your agent:

> Open `moonrun.aseprite` in Session mode. Preview frames 1 and 24, check how the loop joins, then close the canvas without changing the original.

To start from scratch, [draw a pixel](docs/examples.md#draw-and-read-a-pixel) and [make a two-frame GIF](docs/examples.md#batch-edits-and-animation-checks).

## Choose an editing mode

| `backend` | Behavior |
| --- | --- |
| `batch` | Opens a file in a fresh process for each call. Edits save by default. |
| [`session`](docs/guide.md#headless-session) | Keeps one headless canvas, selection and undo history across calls. Save explicitly. |
| `live` | Edits a tab in the connected GUI, including unsaved changes. |
| `auto` (default) | Uses the live editor when connected, otherwise falls back to batch. |

Previewing all 24 frames above took a median 130.6 ms in Session and 1,860 ms in Batch on an Apple M5 Pro. [See all six runs](docs/benchmark.md).

For live editing, call `prepare_editor` with `{"operation":{"kind":"launch"}}` to install the bridge if needed and start Aseprite. Confirm that `get_status` reports `live.connected: true`.

## Install with Homebrew on macOS

```sh
brew install wjqburning/tap/aseprite-mcp-rs
echo "$(brew --prefix)/bin/aseprite-mcp-rs"
```

The tap installs the GitHub release for Apple Silicon or Intel. Use the printed path as the stdio command. Install Aseprite separately. [Homebrew Tap](https://github.com/wjqburning/homebrew-tap) · [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest)

## Install with Cargo

Use stable Rust and Cargo. On Windows, install the [MSVC toolchain](docs/clients.md#windows-x64). Aseprite is a separate installation.

For versions published on crates.io, run the command below. If the crate is unavailable, use the [GitHub packages](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) or build from source.

```sh
cargo install --locked aseprite-mcp-rs
```

Set your client's stdio command to `aseprite-mcp-rs` or the full path printed by Cargo. The default location is `~/.cargo/bin` (`%USERPROFILE%\.cargo\bin` on Windows).

MCP Registry ID · `mcp-name: io.github.wjqburning/aseprite-mcp-rs`

## Build from source

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

## Documentation

- [Setup and editing guide](docs/guide.md) · [Agent skills](docs/guide.md#agent-skills) · [File safety](docs/guide.md#saving-and-exporting)
- [Examples](docs/examples.md) · [Animation and snapshots](docs/examples.md#animation-editing-and-snapshots) · [Unreal Paper2D](docs/examples.md#export_paper2d)
- [Tool schemas](tools.json) · [Migration from 0.6](MIGRATION.md) · [Tests](docs/testing.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Credits and licenses

Based on [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp). See the [MIT license](LICENSE), the [Aseprite API documentation license](data/api/LICENSE.txt), and [full credits](docs/guide.md#credits-and-licenses).
