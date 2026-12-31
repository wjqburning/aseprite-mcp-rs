# Aseprite MCP RS installation and client setup

[Home](../README.md) · [Editing guide](guide.md) · [简体中文](clients.zh-CN.md)

[Install with Homebrew, crates.io or the MCP Registry](https://wjqburning.github.io/aseprite-mcp-rs/headless/) or download a native archive below. If your client registered the MCPB, skip manual setup and [verify the connection](#verify-the-connection).

## Platforms

| Platform | Archive target | Verification |
| --- | --- | --- |
| macOS, Apple Silicon | `aarch64-apple-darwin` | Real batch, session and live tests with Aseprite 1.3.18.7 |
| macOS, Intel | `x86_64-apple-darwin` | CI builds and tests the server without Aseprite |
| Linux, x86-64 | `x86_64-unknown-linux-gnu` | CI uses Ubuntu 24.04 with glibc, without Aseprite |
| Windows, x64 | `x86_64-pc-windows-msvc` | Native CI tests with a simulated editor and bridge peer |

Install Aseprite separately. Native Windows support and prebuilt packages start with v0.8.0. Download your archive and its `.sha256` file from the same [release](https://github.com/wjqburning/aseprite-mcp-rs/releases). Substitute the actual filename below or [build from source](../README.md#build-from-source). On macOS or Linux use the following commands.

```sh
archive=aseprite-mcp-rs-vX.Y.Z-aarch64-apple-darwin.tar.gz
shasum -a 256 -c "$archive.sha256" && tar -xzf "$archive"
```

Keep the unpacked folder in a stable location. Replace `/absolute/path/to/aseprite-mcp-rs` below with the **executable** from your installation, or your source build's `target/release/aseprite-mcp-rs`. Use one configuration per client. Merge entries into existing settings and preserve other servers.

## Windows x64

Use stable Rust with the MSVC toolchain, Visual Studio C++ Build Tools and the Windows SDK for source builds. Point the client directly at `target/release/aseprite-mcp-rs.exe`. For a packaged build, verify and unpack the ZIP in PowerShell.

```powershell
$archive = "aseprite-mcp-rs-vX.Y.Z-x86_64-pc-windows-msvc.zip"
$expected = ((Get-Content -Raw "$archive.sha256") -split '\s+')[0]
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $expected) { throw "SHA-256 mismatch" }
Expand-Archive -LiteralPath $archive -DestinationPath .\tools
```

Use a full path such as `C:/Tools/aseprite-mcp-rs.exe` in JSON or TOML. Use local NTFS folders for projects and the bridge. The server uses file IDs, hard links, access control lists and a temporary `.aseprite-mcp.lock` in each output folder. Network shares and device paths are unsupported. Set `ASEPRITE_PATH` to your actual `Aseprite.exe` if automatic discovery fails.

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

For [live editing](guide.md#batch-and-live-editing), only one server can listen on the bridge port at a time. Set `ASEPRITE_MCP_PORT=0` for other clients that only need Batch or Session. Check `live.connected` before working with unsaved edits.
