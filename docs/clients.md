# Installation and MCP clients

[Home](../README.md) · [Editing guide](guide.md) · [简体中文](clients.zh-CN.md)

## Platforms

| Platform | Archive target | Verification |
| --- | --- | --- |
| macOS, Apple Silicon | `aarch64-apple-darwin` | Real batch and live tests with Aseprite 1.3.18.7 |
| macOS, Intel | `x86_64-apple-darwin` | CI builds and tests the server without Aseprite |
| Linux, x86-64 | `x86_64-unknown-linux-gnu` | CI uses Ubuntu 24.04 with glibc, without Aseprite |
| Windows, native | — | Unsupported. Process and file handling require Unix APIs. |

Install Aseprite separately. For a [release](https://github.com/wjqburning/aseprite-mcp-rs/releases) with binaries, download the matching `.tar.gz` and `.tar.gz.sha256` into an empty directory. Substitute the actual archive name below. Releases through v0.7.9 have source only. Follow the [build steps](../README.md#quick-start) for those versions.

```sh
archive=aseprite-mcp-rs-vX.Y.Z-aarch64-apple-darwin.tar.gz
shasum -a 256 -c "$archive.sha256" && tar -xzf "$archive"
```

Keep the unpacked folder in a stable location. Replace `/absolute/path/to/aseprite-mcp-rs` below with the **executable** inside it, or your source build's `target/release/aseprite-mcp-rs`. Use one configuration per client. Merge entries into existing settings and preserve other servers.

## Codex

Add a stdio entry to [`~/.codex/config.toml`](https://developers.openai.com/codex/mcp/) and start a new session.

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

## Claude Code

Run these [Claude Code CLI](https://code.claude.com/docs/en/mcp) commands for a user-level server.

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- /absolute/path/to/aseprite-mcp-rs
claude mcp get aseprite-mcp
```

## Claude Desktop

Open [Settings → Developer → Edit Config](https://modelcontextprotocol.io/docs/develop/connect-local-servers). On macOS the file is `~/Library/Application Support/Claude/claude_desktop_config.json`. After saving, quit and reopen Claude Desktop.

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs"
    }
  }
}
```

## Antigravity

Open the [MCP server settings](https://antigravity.google/docs/mcp/). Edit the global `~/.gemini/config/mcp_config.json` or the workspace file `.agents/mcp_config.json`, then refresh the server list.

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs"
    }
  }
}
```

## Verify the connection

Call `get_status`. Check the `executable` path and `batch.version`. If discovery fails, set `ASEPRITE_PATH` to the Aseprite executable in the server environment. On macOS the path ends in `Aseprite.app/Contents/MacOS/aseprite`.

For [live editing](guide.md#batch-and-live-editing), only one server can listen on the bridge port at a time. Set `ASEPRITE_MCP_PORT=0` for other clients that only need batch mode. Check `live.connected` before working with unsaved edits.
