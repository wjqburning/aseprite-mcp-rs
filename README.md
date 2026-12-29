# aseprite-mcp-rs

**English** · [简体中文](README.zh-CN.md)

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)

Edit pixel art in Aseprite from an [MCP](https://modelcontextprotocol.io/) client. Work on a file or an open canvas, compare animation frames, preview a GIF, or export a sprite sheet for Unreal Paper2D.

The Rust server bundles **42 tools** and **6 agent skills** in one executable. Install Aseprite separately.

![A fox running through a moonlit forest, animated and exported with Aseprite MCP](docs/assets/moonrun.gif)

[Open the 24-frame sprite](docs/assets/moonrun.aseprite) · [Try the GIF export](docs/examples.md#moonrun)

## Quick start

**1. Install** a [package for your platform](docs/clients.md#platforms) when available, or build with stable Rust and Cargo. [Windows x64](docs/clients.md#windows-x64) uses a native `.exe` built with MSVC.

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

**2. Connect** over stdio. Follow the [Codex, Claude Code, Claude Desktop or Antigravity instructions](docs/clients.md). For clients using `mcpServers`, replace the absolute path below.

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs/target/release/aseprite-mcp-rs"
    }
  }
}
```

Connect only trusted clients. The server can run Lua and editor commands, read and write local files, and access the clipboard.

**3. Verify** the connection. Ask your client to call `get_status` and check `batch.version`. If Aseprite isn't found, set [`ASEPRITE_PATH`](docs/guide.md#environment-variables) to its executable.

## Try it

Start in an empty working directory. You can leave Aseprite closed.

> Create a 16 × 16 sprite named `example.aseprite` in batch mode. Draw one `#ff0044` pixel at (1, 2), save it, and read the pixel back.

The expected value is `#ff0044ff`. The final `ff` means fully opaque. [See the three tool calls](docs/examples.md#draw-and-read-a-pixel) or [continue to a two-frame GIF](docs/examples.md#batch-edits-and-animation-checks).

## Choose an editing mode

| `backend` | Behavior |
| --- | --- |
| `batch` | Opens a file in a fresh process for each call. Edits save by default. |
| `live` | Uses the connected editor. Choose this for unsaved work, selections, or undo. |
| `auto` (default) | Uses the live editor when connected, otherwise falls back to batch. |

For live editing, call `prepare_editor` with `{"operation":{"kind":"launch"}}` to install the bridge if needed and start Aseprite. Confirm that `get_status` reports `live.connected: true`.

## Documentation

- [Setup and editing guide](docs/guide.md) · [Agent skills](docs/guide.md#agent-skills) · [File safety](docs/guide.md#saving-and-exporting)
- [Examples](docs/examples.md) · [Animation and snapshots](docs/examples.md#animation-editing-and-snapshots) · [Unreal Paper2D](docs/examples.md#export_paper2d)
- [Tool schemas](tools.json) · [Migration from 0.6](MIGRATION.md) · [Tests](docs/testing.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

**Tested on macOS** with Aseprite 1.3.18.7 and server v0.8.0. Batch and live checks exercised 40 tools and 89 operations. [Coverage details](docs/testing.md#coverage) explain the two write operations kept out of routine tests.

## Credits and licenses

Based on [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp). See the [MIT license](LICENSE), the [Aseprite API documentation license](data/api/LICENSE.txt), and [full credits](docs/guide.md#credits-and-licenses).
