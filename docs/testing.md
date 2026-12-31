# Testing Aseprite MCP RS

[Home](../README.md) · [Guide](guide.md) · [Examples](examples.md) · [简体中文](testing.zh-CN.md)

## Coverage

**v0.9.0** was tested with a local build of Aseprite 1.3.18.7 on Apple Silicon. The 29 Session tools and 36 Batch and setup tools overlap. See the [benchmark and reproduction steps](benchmark.md). Separate Live runs during development covered Session coexistence, file conflicts and three reconnects. One Live Paper2D event count or frame duration assertion failed once and passed on ten consecutive repeats. The cause remains unknown. Final automated checks use a simulated bridge peer and leave user windows, preferences and clipboard untouched.

**v0.8.0** passed batch and live checks with Aseprite 1.3.18.7 on macOS. The suite covered 89 original operations and successful calls to 40 tools. Three reconnects preserved an unsaved pixel. The two tools below were tested for rejection of invalid requests only, to avoid changing personal settings or clipboard contents.

**v0.7.9** passed all 42 tools on macOS, including these separate write checks.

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

## Edit feedback

Run `python3 -B tests/feedback.py --live --stress` with an empty dedicated editor. Omit `--live` for Batch and Session only. Use `--server /path/to/entry` to check an installed launcher. The script checks all 15 feedback tools and compares a single edit and a transaction against three separate reads, including byte-for-byte PNG equality. It also exercises rejected inputs, failed steps, failed feedback, save boundaries and undo/redo. Stress mode adds 100 alternating single and batch edits per backend.

## Headless session

Live and Session share checks for metadata undo, unsaved-close protection, saved values and rollback of out-of-range canvas edits. The headless suite also verifies generated layer names and mask and pixel movement in RGB, grayscale and indexed sprites. The stress run interleaves metadata edits, selection moves and rejected resizes with ordinary drawing.

Use an empty dedicated GUI for `--live`. To use a separate port, set `ASEPRITE_TEST_PORT` to match that editor's bridge. The suite checks all 29 session tools, rollback, stale handles, crash recovery and protection between editors. It also checks external draft replacement, storage failures, UTF-8 boundaries, overwrite consent, color isolation and preservation of undo history after oversized queries. The stress run uses two independent clients sharing a recovery directory, each issuing 1,000 edit/read pairs with periodic undo, redo, previews and final disk verification. Run without flags for headless regression checks alone.

```sh
python3 -B tests/headless.py --live --stress
```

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

## Draft and preview checks

After a release build run `python3 -B tests/incremental.py --stress --live` and `python3 -B tests/review.py --stress --live` sequentially with an empty dedicated editor. Omit --live for headless checks. The former reconstructs each response against a fresh full PNG. The latter uses disposable files and clients without forms to test both initialize and server/discover, paired concurrent saves using one review ID, stale IDs, disconnection, discard, Save As, conflicts and unsaved Live work. For an mcp-lazy launcher pass `--server PATH --lazy` to review.py to exercise its initialize route.

Run `python3 -B tests/workflows.py --live --stress` with an empty dedicated editor for 100 edit, replay, status and style cycles per backend. Omit `--live` for Batch and Session.

Run `python3 -B tests/style.py --stress` for reference learning, structural checks, visual comparisons and 100 correction and collision cycles per backend in Batch and Session. Add `--live-only` to test Live separately with an empty dedicated editor. Pass `--evidence NEW_FOLDER` to keep the comparison sheets. Each round also rejects a stale preview. The suite covers duplicate profile keys, numbered stills, new violations, concurrent writers, 2400 × 2400 previews and equivalent macOS names for moved files. Stress tests also exercise Live aliases with unsaved pixels, Session protection of moved sequence members and rejection of worsened violations on all backends. Reopen the result to check highlights.

## Asset acceptance

Run `python3 -B tests/assets.py --live --stress --godot godot` with a dedicated idle editor. Add `--unity /path/to/Unity` for a licensed Unity 6 Editor. Both engine checks use temporary projects. The Godot test advances playback and checks every frame. Unity imports two assets and samples four clips on a temporary object with an Animator and a SpriteRenderer. All 12 frame samples must match the expected sprites. A second editor process plays the saved clips and imports the automatically arranged wide atlas. Asset checks also cover PNG rollback, indexed transparency, reverse previews and unique style counts. `tests/batch_process.py` cancels 32 tracked saves and one ordinary save behind a blocked writer and checks the files and dispatch log. Omitting an engine only checks its generated files.

Run `python3 -B tests/profiles.py` to check tool and skill selection. Use `--lazy /path/to/mcp-lazy` to switch profiles and check cached catalogs. Add `--tokens` with tiktoken 0.12.0 for compact input schemas measured in o200k_base.

| Profile | Tools | Skills | Input tokens |
|---|---:|---:|---:|
| `all` | 42 | 6 | 35,696 |
| `animation` | 22 | 3 | 19,390 |
| `base` | 13 | 2 | 7,055 |
| `drawing` | 24 | 4 | 22,599 |
| `drawing,animation,export` | 31 | 6 | 30,514 |
| `export` | 16 | 3 | 10,065 |

These counts cover input schemas only. A client may defer loading tools or add its own prompt. The test compares four separate operations with one 4-step transaction (75% fewer edit calls), checking pixels, timings and properties. The 64-step limit is unchanged.

Original 27 batch operations

`edit_layers.add`, `edit_layers.update`, `edit_frames.add`, `edit_frames.set_duration`, `draw.pixels`, `draw.shapes`, `draw.text`, `remove_content.clear_pixels`, `edit_colors.replace`, `edit_cels.update`, `edit_cels.copy`, `remove_content.cel`, `edit_tags_and_slices.add_tag`, `edit_tags_and_slices.update_tag`, `edit_tags_and_slices.delete_tag`, `edit_tags_and_slices.add_slice`, `edit_tags_and_slices.update_slice`, `edit_tags_and_slices.delete_slice`, `inspect_metadata.anchors`, `edit_animation_tracks.anchors`, `edit_animation.tween`, `edit_animation.mirror`, `edit_selection.transform`, `edit_colors.remap`, `edit_colors.outline`, `inspect_metadata.events`, `edit_animation_tracks.events`

Four additional operations

`edit_frames.move`, `edit_animation.repair`, `edit_metadata.properties`, `inspect_metadata.properties`

The asset suite also checks byte and timestamp stability, redo playback, nested property validation, plugin data after reopening, hard-linked references and rendered colors across indexed palette changes. Unity checks source metadata, unrelated dirty assets and repeated rollback after a partial import.

Stress mode repeats 100 cycles per backend. Each cycle checks unchanged properties, a PNG with a text comment, rejection of overflow before request tracking, and forward and reverse moves with overlapping tags. Tests also verify split-tag rollback, undo and redo, saved integer limits and exported clip membership.

The asset suite deletes a frame through the native API, then repeats a paint and failed mirror transaction 100 times per backend for each detached track in stress mode. It checks the file, pixels, history, tags, markers and absence of partial exports. After explicit repair it reopens the sprite and verifies the new frame and exported events. Separate fixtures cover duplicate anchors and events.

The suite renders indexed frames after reopening, checks multi-frame insertions and deletions, and exercises rollback on missing colors and overflowing anchor offsets. Stress mode repeats these failures 100 times per backend and checks every legal frame duration in Session. All three backends verify exact timing after repair, movement, mirroring, save and atlas export.
