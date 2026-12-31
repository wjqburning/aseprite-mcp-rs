# Aseprite MCP RS

**English** · [简体中文](README.zh-CN.md)

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)
[![Aseprite MCP RS on Glama](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs/badges/score.svg)](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs)

**Edit pixel art in Aseprite with Codex or Claude Code.** Check animation loops and export sprite sheets headlessly, or edit an open canvas in real time.

Local [MCP](https://modelcontextprotocol.io/) server · Rust · **42 tools** · [6 agent skills](docs/guide.md#agent-skills)

[Quick start](#quick-start) · [Editing modes](#editing-modes) · [New in v0.11.0](#new-in-v0110) · [Documentation](https://wjqburning.github.io/aseprite-mcp-rs/) · [Benchmarks](docs/benchmark.md)

![Moonrun, a fox running through a moonlit forest](docs/assets/moonrun.gif)

**Moonrun** · 192 × 54 px · 24 frames · [Download the sprite](docs/assets/moonrun.aseprite) · [Recreate this GIF](docs/examples.md#moonrun)

## Quick start

### 1. Install the server

Install [Aseprite](https://www.aseprite.org/) separately, then choose one installation method.

| Method | Instructions |
| --- | --- |
| [Homebrew](https://github.com/wjqburning/homebrew-tap) · Apple Silicon and Intel Macs | `brew install wjqburning/tap/aseprite-mcp-rs` |
| [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · macOS, Windows x64, Linux x64 | [Verify and extract](docs/clients.md#platforms) the archive for your platform. |
| [crates.io](https://crates.io/crates/aseprite-mcp-rs) · stable Rust and Cargo | `cargo install --locked aseprite-mcp-rs`. Windows also requires [MSVC](docs/clients.md#windows-x64). |
| [Official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) | Search for `io.github.wjqburning/aseprite-mcp-rs` if your client accepts unsigned binary `.mcpb` bundles. |

### 2. Connect your client

[Codex](docs/clients.md#codex) · [Claude Code](docs/clients.md#claude-code) · [Claude Desktop](docs/clients.md#claude-desktop) · [Antigravity](docs/clients.md#antigravity)

Set the stdio command to the executable’s absolute path unless your client registered the bundle automatically.

<details>
<summary>Show Codex and Claude Code configuration</summary>

To find the path, run `command -v aseprite-mcp-rs` on macOS or Linux, or `(Get-Command aseprite-mcp-rs).Source` in PowerShell. Substitute it below.

**Codex** — Add this entry to `~/.codex/config.toml` and start a new session.

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

**Claude Code** — Register the server for your user account.

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- /absolute/path/to/aseprite-mcp-rs
```

</details>

Only connect trusted clients. The server can run Lua and editor commands, read and write files, and access the clipboard.

Call `get_status` and check `batch.version` for the Aseprite version. If missing, set [`ASEPRITE_PATH`](docs/guide.md#environment-variables).

### 3. Check an animation loop

Save [moonrun.aseprite](docs/assets/moonrun.aseprite) in your working directory. Try this prompt with the editor closed.

> Open `moonrun.aseprite` in a headless Session. Check the frame timing and compare frame 24 with frame 1. Show the difference mask and the number of changed pixels. Close the canvas without saving.

You should see **24 frames at 80 ms each**. At the loop seam, **1,847 pixels** change color. The [difference mask](docs/examples.md#batch-edits-and-animation-checks) marks them in gold.

## Editing modes

| `backend` | Best for | Effect on your work |
| --- | --- | --- |
| [`session`](docs/guide.md#headless-session) | Inspect and refine a sprite over several calls. | One headless canvas keeps your selection and undo history. Save explicitly. |
| `batch` | Process files or run a fixed sequence with `apply_batch`. | Each call starts a fresh process. **Edits save by default.** |
| `live` | Watch edits as they happen in Aseprite. | Edits affect the open tab, including unsaved work. |

The default `auto` uses Live when connected and Batch otherwise. Select `session` explicitly. Open a native file with `draft: true` in Session to require review before saving back to the original.

For Live, call `prepare_editor` with `{"operation":{"kind":"launch"}}` to install the bridge if needed and start Aseprite. Check that `get_status` reports `live.connected` as `true`.

On an Apple M5 Pro, previewing all 24 Moonrun frames took **130.6 ms in Session** and **1,860 ms in Batch** (medians over [six runs on v0.9.0](docs/benchmark.md)).

## New in v0.11.0

- **[Match a reference style](docs/guide.md#learn-and-review-a-pixel-style)** — Derive rules from approved sprites, compare outlines and colors, then preview fixes before exporting a new flattened PNG.
- **[Refine a walk cycle](docs/guide.md#sprite-workflows-and-engine-delivery)** — Detect foot sliding, preview four or eight directions and apply corrections across frames where pixels still match.
- **[Export to Godot 4 or Unity 6](docs/guide.md#sprite-workflows-and-engine-delivery)** — Package sprites and animation clips in a new directory. For Unreal, use [Paper2D export](docs/examples.md#export_paper2d).
- **[Choose a tool profile](docs/guide.md#sprite-workflows-and-engine-delivery)** — Start with `--tools base` for inspection and previews, or keep all 42 tools enabled by default.

See the [changelog](CHANGELOG.md) for reference image conversion, animation timing repairs and safeguards for Live edits.

## Build from source

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

Set the client command to the absolute path of `target/release/aseprite-mcp-rs` (`.exe` on Windows).

## Documentation

- **Get started** · [Installation](https://wjqburning.github.io/aseprite-mcp-rs/headless/) · [Draw a pixel](docs/examples.md#draw-and-read-a-pixel) · [Make a GIF](docs/examples.md#batch-edits-and-animation-checks)
- **Edit safely** · [Saving files](docs/guide.md#saving-safely) · [Animation and snapshots](docs/examples.md#animation-editing-and-snapshots) · [Tool schemas](tools.json)
- **Project** · [Changelog](CHANGELOG.md) · [Migration from 0.6](MIGRATION.md) · [Tests](docs/testing.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## Credits and licenses

Based on [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp). See the [MIT license](LICENSE), the [Aseprite API documentation license](data/api/LICENSE.txt) and [full credits](docs/guide.md#credits-and-licenses).

`mcp-name: io.github.wjqburning/aseprite-mcp-rs`
