# Use Aseprite with Claude Code

Claude Code can start Aseprite MCP RS over stdio. A user-scoped entry makes it available across projects on this machine.

## Register the executable

[Install both programs](../headless/) and substitute the full server path below. Keep the quotes for paths containing spaces. If the name is already registered, inspect the existing entry with the second command first.

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- "/absolute/path/to/aseprite-mcp-rs"
claude mcp get aseprite-mcp
```

Check that the command names the extracted binary, including `.exe` on Windows. If you only need access in one project, see the [Claude Code scope options](https://code.claude.com/docs/en/mcp).

## Ask Claude to preview a loop

Start Claude Code in a folder containing [moonrun.aseprite](/aseprite-mcp-rs/assets/moonrun.aseprite). Use `/mcp` to check the connection and review requested tool permissions.

> Call get_status. Open moonrun.aseprite with backend=session. Preview frames 24 and 1 as PNGs using the same handle. Describe the transition and close the unchanged sprite.

The result should contain two previews with the fox in the same scene. The editor window can stay closed. For numerical checks, use the [animation checks guide](../animation-checks/).

## When a preview fails

If `batch.version` is missing, check the editor path in the server environment. If the handle expired, first check recovery files for unsaved work. For this read-only example, opening the original again gives a new handle.
