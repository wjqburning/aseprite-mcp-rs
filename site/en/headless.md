# Install Aseprite MCP RS and edit headlessly

Choose Homebrew, crates.io, the MCP Registry or a GitHub archive. Then connect your client and draw a pixel without opening the Aseprite window.

## Choose one installation method

Install [Aseprite](https://www.aseprite.org/) separately. The MCP server runs the editor on your computer. All four options include the same 42 tools and six skills.

### Homebrew on macOS

The [Homebrew tap](https://github.com/wjqburning/homebrew-tap) selects the GitHub release for Apple Silicon or Intel. The last command prints the path to use in your client.

```sh
brew install wjqburning/tap/aseprite-mcp-rs
brew test wjqburning/tap/aseprite-mcp-rs
echo "$(brew --prefix)/bin/aseprite-mcp-rs"
```

To upgrade, run `brew update` and then `brew upgrade wjqburning/tap/aseprite-mcp-rs`.

### Cargo from crates.io

With stable Rust and Cargo, build the [published crate](https://crates.io/crates/aseprite-mcp-rs) locally. Windows also requires the [MSVC build tools](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.md#windows-x64).

```sh
cargo install --locked aseprite-mcp-rs
```

Use the path Cargo prints. The default is `~/.cargo/bin/aseprite-mcp-rs` on macOS and Linux or `%USERPROFILE%\.cargo\bin\aseprite-mcp-rs.exe` on Windows. Expand it to an absolute path in your client.

### MCP Registry and MCPB

Search for `io.github.wjqburning/aseprite-mcp-rs` in a client that supports the [official MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest). The entry describes a local stdio server and links to an unsigned binary bundle. Clients that support local MCPB imports can also open the `.mcpb` from [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest). Verify its SHA-256 against the matching `.sha256` file before importing.

If your client requires signed bundles or cannot select the platform executable, use a native archive. If it already registered the bundle, skip manual configuration.

### Native archives from GitHub

Download the archive and matching `.sha256` file for macOS (Apple Silicon or Intel), Windows x64 or Linux x64 from [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest). [Verify and extract the archive](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.md#platforms). Keep the folder in a stable location.

## Connect and verify

For manual setup in [Codex](../codex/) or [Claude Code](../claude-code/), set the stdio command to the installed server executable. Call `get_status` and check `batch.version` for the editor version. If it is missing, set `ASEPRITE_PATH` to the Aseprite executable. Session supports 29 of the 42 tools and keeps the canvas, selection and undo history across calls without a Live bridge.

Only connect trusted clients. The server can run commands, read and write files, and access the clipboard.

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
