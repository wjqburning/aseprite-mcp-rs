# Headless pixel art editing for AI agents

Aseprite MCP RS lets an AI agent draw on a persistent Aseprite canvas without opening a window. Session keeps the selection and undo history across calls and supports 29 of the 42 tools in v0.9.0.

## What to install

1. Install [Aseprite](https://www.aseprite.org/) separately. The server runs the actual editor in the background. Session needs no Live bridge.
2. From [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest), download the archive for your platform and its matching `.sha256` file. [Verify the archive](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.md#platforms), extract it and keep the folder in a stable location.
3. Connect [Codex](../codex/) or [Claude Code](../claude-code/) over stdio. Call `get_status` and check `batch.version`. Only connect trusted clients. The server can run commands, read and write files, and access the clipboard.

## Draw your first pixel

Use an empty working directory. Ask your agent to create a 16 × 16 RGB sprite in Session, draw one red pixel at (1, 2), preview it, save as `first.aseprite` and close it. Expect a transparent canvas with one opaque pixel near the top left.

For a custom MCP client, send each line as the parameters of a separate `tools/call`. Replace `HANDLE` with the first response's `handle`. Keep the same connection throughout.

```jsonl
{"name":"create_sprite","arguments":{"backend":"session","operation":{"kind":"blank","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"png"}}}
{"name":"save_sprite","arguments":{"backend":"session","sprite":"HANDLE","file":"first.aseprite"}}
{"name":"close_sprite","arguments":{"backend":"session","sprite":"HANDLE"}}
```

## What happens if I disconnect?

Save explicitly. After an interruption, check `get_status.session.recoveryFiles` and match the draft to your previous handle. Restore it to a fresh path before reopening. Drafts may omit the last operation, selections and undo history. See [recovery and overwrite rules](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/guide.md#headless-session).
