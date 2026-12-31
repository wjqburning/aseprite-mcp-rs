# Aseprite MCP RS

**English** · [简体中文](README.zh-CN.md)

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)
[![Aseprite MCP RS on Glama](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs/badges/score.svg)](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs)

**Headless and live pixel art editing for AI agents**

Aseprite MCP RS is a local Rust [MCP](https://modelcontextprotocol.io/) server. Use Codex or Claude Code to check a sprite animation frame by frame in the background or edit an open Aseprite canvas. Preview GIFs and export sprite sheets for Unreal Paper2D.

[Documentation](https://wjqburning.github.io/aseprite-mcp-rs/) · [Download](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · [Codex](docs/clients.md#codex) · [Claude Code](docs/clients.md#claude-code) · [Examples](docs/examples.md) · [Benchmarks](docs/benchmark.md)

![A fox running through a moonlit forest, animated and exported with Aseprite MCP](docs/assets/moonrun.gif)

[Open the 24-frame sprite](docs/assets/moonrun.aseprite) · [Try the GIF export](docs/examples.md#moonrun)

## Quick start

**Install [Aseprite](https://www.aseprite.org/) separately.** Choose one way to install the local MCP server. All packages include 42 tools and 6 skills.

| Installation | How to get the server |
| --- | --- |
| [Homebrew](https://github.com/wjqburning/homebrew-tap) · Apple Silicon or Intel Mac | `brew install wjqburning/tap/aseprite-mcp-rs` |
| [crates.io](https://crates.io/crates/aseprite-mcp-rs) · stable Rust and Cargo | `cargo install --locked aseprite-mcp-rs` · Windows needs [MSVC](docs/clients.md#windows-x64). |
| [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) · clients with binary MCPB support | Search for `io.github.wjqburning/aseprite-mcp-rs` and install the unsigned `.mcpb` bundle if your client allows it. |
| [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · macOS, Windows x64 or Linux x64 | [Verify and extract](docs/clients.md#platforms) the native archive for your platform. |

[Configure your client](docs/clients.md) to run the installed executable over stdio. Use `command -v aseprite-mcp-rs` on macOS or Linux, or `(Get-Command aseprite-mcp-rs).Source` in PowerShell to find it on your PATH. If the client registered the bundle for you, skip manual setup.

Call `get_status` and check `batch.version` for the Aseprite version. If the editor is missing, set [`ASEPRITE_PATH`](docs/guide.md#environment-variables). Only connect trusted clients. The server can run Lua and editor commands, read and write files, and access the clipboard.

[Step-by-step installation](https://wjqburning.github.io/aseprite-mcp-rs/headless/) · `mcp-name: io.github.wjqburning/aseprite-mcp-rs`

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
