# Testing aseprite-mcp-rs

[Home](../README.md) · [Guide](guide.md) · [Examples](examples.md) · [简体中文](testing.zh-CN.md)

## Coverage

**All 42 tools were called successfully** in tests of v0.7.9 with Aseprite 1.3.18.7 on macOS. The automated batch and live suite covers all 89 original operations and verifies successful calls to 40 tools. For the two tools below, the suite only checks that invalid requests are rejected. We tested their write operations separately to keep routine runs from changing personal settings or clipboard contents.

- `set_preference` changed `general.show_full_path` in the live editor. We used `inspect_editor` to verify the new value and confirm that the original value was restored.
- `write_clipboard` wrote UTF-8 text, wrote an image, and cleared the clipboard in batch mode. We verified each result using the macOS clipboard.

The tests cover representative options and file formats.

Regression tests cover failed saves, concurrent writers, source preservation, read-only batches, stale export files, frame placement and metadata, preview limits, linked cels through undo and redo, and failed close requests. Rust tests also reject unauthenticated connections and incomplete native saves.

## Rust checks

Pushes to `main` and `feature/**` and pull requests run on Linux and Windows x64. Manual runs and published releases add both Mac architectures. CI builds a native test child for process failures, simulates an authenticated WebSocket peer and tests the server from its extracted archive. Real editor checks are separate. Windows CI does not run the Aseprite GUI.

On Windows, use Git Bash with `python` in place of `python3` for the Python checks. The full editor suite creates symbolic links and needs permission to do so. Run it from a local NTFS directory.

Run these checks from the repository root. The final command requires an installed copy of Aseprite.

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
(
  profile=$(mktemp -d) || exit 1
  trap 'rm -rf "$profile"' EXIT
  ASEPRITE_USER_DIR="$profile" ASEPRITE_USER_FOLDER="$profile" ASEPRITE_MCP_PORT=0 cargo test --locked -- --include-ignored
)
```

## Batch and live editing

Build the executable first with `cargo build --release --locked`. Each Python batch client gets its own temporary directory for both bridge installation (`ASEPRITE_USER_DIR`) and editor settings (`ASEPRITE_USER_FOLDER`). Live tests use the connected editor's profile. Neither method isolates the OS clipboard. Run clipboard write checks only in a disposable desktop session.

The end-to-end tests use the Python 3 standard library to communicate with the release binary over MCP. Batch tests use temporary files and a separate extension directory. For live tests, open a dedicated Aseprite window with the matching extension and close all documents. Leave the window untouched during the test. The script creates and closes test canvases, exercises undo, redo, selection moves, linked cels, events, and previews, then reconnects several times to read an unsaved pixel. It leaves the editor open with no documents.

```sh
python3 tests/acceptance.py
python3 tests/acceptance.py --live
python3 tests/acceptance.py --live --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

If Aseprite is closed, add `--launch` to a live test to exercise startup. With existing tabs in an idle editor, `--preserve-open` runs on temporary canvases and checks that the original document summaries and active tab are restored. Use a dedicated idle session for mcp-lazy tests. If the port is busy, identify the owning session before proceeding.

## Agent skills

After building the release binary, run the first command for protocol checks alone. The other two also execute all six workflows on a disposable sprite in Aseprite. The last command expects a dedicated mcp-lazy launcher.

```sh
python3 -B tests/skills.py
python3 -B tests/skills.py --examples
python3 -B tests/skills.py --examples --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

For mcp-lazy tests, point the launcher at the matching server version. The wrapper adds one lifecycle tool.

## Process and stress tests

After a release build, run `python3 tests/batch_process.py` to simulate stalled processes, invalid replies and inherited pipes without opening Aseprite. The server and test client share defaults in `data/timeouts.json`. The client adds 10 seconds for cleanup and error reporting. The optional `python3 tests/batch_stress.py` runs 1,410 measured calls with real Aseprite, including two concurrent clients.
