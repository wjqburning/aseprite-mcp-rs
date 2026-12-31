# Use Aseprite with Codex

Register the Aseprite MCP RS executable as a local stdio server in Codex. Then give Codex a sprite path and ask for a read-only check before editing.

## Configure one server

[Install the editor and server](../headless/) first. In `~/.codex/config.toml`, add this table or edit the existing entry. Replace the example with the absolute path to the installed server executable. On Windows use a path such as `C:/Tools/aseprite-mcp-rs.exe`.

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

The command points to the MCP server. If the server cannot find Aseprite itself, set `ASEPRITE_PATH` under `[mcp_servers.aseprite-mcp.env]`. On macOS the editor path ends in `Aseprite.app/Contents/MacOS/aseprite`. See [Codex MCP settings](https://developers.openai.com/codex/mcp/).

## Verify a real request

Start a new Codex session. Download [Moonrun](/aseprite-mcp-rs/assets/moonrun.aseprite) into the working directory and try this prompt.

> Call get_status, then use inspect_sprite in Batch mode on moonrun.aseprite. Report the canvas size, frame count and duration per frame. Do not edit or save.

Expect **192 × 54**, **24 frames** and **80 ms per frame**. If the server is listed but the file is missing, supply the absolute sprite path. For a sequence of edits, choose [Session](../editing-modes/) explicitly.

## Add a workflow

If you use local skills, install the six matching `skills/aseprite-*` folders under `~/.agents/skills/`. Try `$aseprite-inspection` on the same file. [Check how skill discovery works](../skills/) before enabling another source.
