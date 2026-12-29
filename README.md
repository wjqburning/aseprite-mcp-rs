# aseprite-mcp-rs

**English** · [简体中文](README.zh-CN.md)

A local [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for Aseprite. Its **42 tools** let you edit sprites on disk or work on an open canvas, compare frames, preview animations as GIFs, and export sprite sheets for Unreal Engine.

Rust handles stdio, argument validation, batch jobs, the live connection, and image previews. Lua runs drawing operations inside Aseprite. One executable bundles the tool definitions, scripts, bridge extension, and API reference. Existing files keep their anchor and event data because the document property keys are unchanged.

## Quick start

**1. Build the server.** Install Aseprite separately. Use stable Rust and Cargo to build from the repository root. The server runs without Go or Node.js.

```sh
cargo build --release --locked
```

**2. Configure your MCP client.** Start `target/release/aseprite-mcp-rs` over stdio with an **absolute path** and no arguments. For clients that use an `mcpServers` object, replace the path in this example.

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs/target/release/aseprite-mcp-rs"
    }
  }
}
```

**3. Check the connection.** Call `get_status` in your client. Check the executable path, the Aseprite version under `batch`, and the bridge state under `live`. You can try the [first example](#draw-and-read-a-pixel) with the editor closed.

**Optional mcp-lazy launcher.** Use `mcp-lazy run --idle-timeout 0 -- /absolute/path/to/aseprite-mcp-rs`. Before replacing an older installation, check which client and session own the bridge port. Only one server can listen on a given port.

## Migrating to 0.7.0

The 89 operations now share **42 public tools**. Update scripts, permission lists and local skills together, then refresh the client’s tool list. The [migration table](MIGRATION.md) maps every previous name.

Grouped tools take an `operation` object containing `kind` and the fields for that kind. Keep shared `backend`, `sprite` and `save` at the top level where declared. Standalone tools keep flat arguments. For example, call `draw` with `operation.kind="pixels"`. Inside `apply_batch`, use `tool="draw.pixels"` and put the pixel data in `args`.

Read and write paths are separate. For example, `preview` returns an inline image and `export_assets` writes a GIF. Scripts, menu commands and raw CLI calls each have a separate permission boundary.

Public tool names use lowercase `snake_case` with the action first, as in `create_sprite` and `inspect_sprite`. The short forms are `draw`, `preview` and `undo_redo`. Within a group, omit words the tool already supplies. For example, use `edit_layers` with `kind=add` and `draw` with `kind=pixels`.

## Agent skills

The server bundles six workflows. Each skill guides a sequence of calls and adds no tools or permissions.

| Skill | When to use it |
| --- | --- |
| [aseprite-workspace](skills/aseprite-workspace/SKILL.md) | Choose a live tab or disk file, take a snapshot, or restore to a new file. |
| [aseprite-drawing](skills/aseprite-drawing/SKILL.md) | Edit pixels, shapes, selections, and outlines on the intended layer and frame. |
| [aseprite-animation](skills/aseprite-animation/SKILL.md) | Tween frames, mirror tags, or place anchors and events. |
| [aseprite-palette](skills/aseprite-palette/SKILL.md) | Extract, organize, and remap colors, including indexed palettes. |
| [aseprite-inspection](skills/aseprite-inspection/SKILL.md) | Check foot sliding, timing, loop seams, and frame differences without editing. |
| [aseprite-export](skills/aseprite-export/SKILL.md) | Deliver PNGs, GIFs, sprite sheets, or Unreal Paper2D atlases. |

**Native discovery.** Clients that support [Skills over MCP](https://skills.extensions.modelcontextprotocol.io/) can discover `io.modelcontextprotocol/skills`, call `skills/list` or `skills/get`, then use `resources/read` for the Markdown. For example, pass `{"uri":"skill://aseprite-inspection/SKILL.md"}` to both `skills/get` and `resources/read`. The former returns metadata and a file manifest with byte size and SHA-256 digest. The latter returns the file contents. The same files appear in `resources/list`. Only bundled URIs are readable.

**Local discovery.** If your client reads local skills, copy or symlink the six `skills/aseprite-*` folders from the matching release into its skills directory (for example, `~/.agents/skills/` for Codex). Keep the MCP server configured. Choose one discovery method per client to avoid duplicate entries. In a new Codex session try “Use $aseprite-inspection to check the walk loop for foot drift without editing the file.”

## Batch and live editing

| `backend` | When to use it | What happens |
| --- | --- | --- |
| `batch` | Edit a file by path | Each call starts a headless editor. Edits save by default. Tools that accept `save` can take `false`. Selections, undo history, and UI state end with the call. |
| `live` | Edit an open document, including unsaved changes | Requires a connected Aseprite MCP Bridge. Use this mode when the call must reach the open canvas. |
| `auto` (default) | Use whichever backend is available | Prefers a connected editor and otherwise runs in batch mode. |

For live editing, call `prepare_editor` (`kind=install_bridge`) and start Aseprite, or call `prepare_editor` (`kind=launch`) to do both. Only those two operations attempt to install a missing extension. They refuse to overwrite a different version. Approve any required permissions in Aseprite on first use, then check that `get_status` reports `live.connected` as `true`.

**Upgrading to 0.7.9.** Keep Bridge 0.2.0 if installed. For older bridges, quit Aseprite, move the previous `aseprite-mcp-bridge` folder outside the extensions directory as a backup, then run `prepare_editor` with `kind=launch`. The 42 tool names and six skills are unchanged.

**Editing scope.** Live inspections restore the active tab, layer and frame even on failure. Use a unique layer path or index if names repeat. Drawing and clearing respect parent locks. Clearing with `useSelection=true` requires a selection. Use one frame selector per deletion and list each frame once. Moving a single-frame tag's frame moves the tag and its metadata too.

**Use trusted clients only.** The server can run Lua and editor commands, access local files, and use the clipboard. The working directory provides no sandbox. Before loading code, the loopback bridge checks the host and origin and exchanges one-time proofs through a private file in the extension directory. The directory must belong to you and deny group and other writes. Processes with access to your account remain trusted. For file-only work, set `ASEPRITE_MCP_PORT=0`.

**Saving files.** The server verifies on-disk changes before reporting a save or closing a tab with `save=true`. Save new tabs to a named file first. Cooperating servers lock the output directory during writes and batch edits. If it is busy, wait for the other operation to finish and recheck the file. Manual edits, raw scripts and other programs can still write independently.

The server stages images, sprite sheets, palettes, selection masks and clipboard images in temporary directories. Export paths must differ from the source and from documents open in the connected editor. This includes hard links and each numbered output. GIF, Paper2D and snapshot exports require new files. Other exports may replace unrelated files. The server checks destinations before replacing files and attempts to restore previous files if publication fails. A crash can still interrupt a multi-file write. Use distinct files for the sheet image and JSON. For `filenameFormat`, keep the directory fixed and put frame placeholders in the filename. Batch sheet imports require `saveAs`.

Live saves render a copy first. Only after publication does Aseprite mark the document saved, using a second private save. This requires extra temporary space. If the document changes between these steps, the server reports that the files were written and leaves the newer edits unsaved.

### Editing safeguards in 0.7.9

- Renaming a tab keeps the original disk version check until a successful save. Live exports and cross-document copies close only temporary, unchanged inputs.
- Copying into an occupied cel requires `overwrite=true` and replaces the whole cel. Unlink before editing shared metadata or position. A locked parent protects its children. Unlock the parent first. Remove tilemap references before deleting a tileset.
- Local selection edits require a selection in the same session. Replacing properties requires `values` (use `{}` to clear). Frame durations range from 1 to 65535 ms. A color fill can grow an existing cel within the canvas. Explicit indexed replacement opacity is absolute.
- Sheet filters must resolve uniquely. Selecting a group preserves hidden children. Select a hidden child explicitly to include it.

- Save editable artwork as `.aseprite` or `.ase`. Plain single-frame PNGs with one visible, opaque layer still support pixel edits. If a save would flatten layers or discard editable data, save to a new native file. To flatten intentionally, use `export_assets` or `save_sprite` with `copy=true` and a different path. A failed `close_sprite(save=true)` leaves the document open.
- While the bridge is connected, batch writes cannot replace an open document. Offline batch processes cannot see editor tabs. Live saves check the disk version recorded when MCP opened or last saved the file. If that version is unknown (for example, a tab opened manually), changed or missing, save to a new `.aseprite` path and compare both versions. These checks use file identity, size and timestamps. They do not lock out other applications.
- Sheet import reads the saved image into a separate document. Save any edits you want included first. A failed creation closes its own temporary tab. A failed metadata edit keeps the previous filename.
- When replacing or clearing pixels, include every frame sharing the image. To edit a single linked frame, unlink it first with `edit_cels` and `kind=links, action=unlink`. Copy tilemap cels only between layers sharing a tileset. Switch tilesets before adding cels.
- Use unique slice and tileset names. Unlock both groups before moving a layer. Palette resizing preserves the transparent slot and rejects out-of-range pixel or tile colors. Image imports check colors within the requested crop.
- Document saves and automatic batch writebacks must produce one file at the requested path. For numbered PNGs, use `export_assets` or `save_sprite` with `copy=true`. Read `files` for the actual paths. Live saves, copies and exports check for conflicts with open tabs, including numbered outputs.
- Indexed image imports use the source palette. Indexed destinations require matching colors. Linked cels share one remap, and the transparent index remains visible on background layers. Use integer indices within the palette. A ramp may start at the end of the palette to append colors.
- Copying a cel onto itself and removing a group with a locked descendant are rejected. Tilemap edits validate the full input before committing. Use existing tile IDs, zero to clear, or `-1` or `null` in rows to skip a cell. Read legend rows by Unicode character.
- Moving a cel with `edit_cels` (`kind=update`, `toFrame`) rejects occupied destinations by default. To intentionally replace the destination, include `overwrite=true` inside `operation`. The same rule applies to `edit_cels.update` in a batch.
- For duplicate tag and slice names, use a one-based index where supported or rename the item. Tag ranges must be ordered. Merging checks locks on both layers and their children. Flattening requires unlocked layers.
- `draw.text` with `measureOnly=true` only measures text. A measurement-only batch also leaves files untouched. Drawing pixels into an empty frame takes one undo step.
- Indexed cel copies match colors exactly and preserve the transparent index separately. Add missing destination colors before copying. Palette deduplication keeps the transparent slot distinct. Removal excludes that slot from replacement colors and rejects removing it directly.
- For `edit_palette` (`kind=entries`, `action=move`), pass distinct zero-based `indices` with destination `to`, or an inclusive `from` and `to` range with destination `at`. The destination is the first index of the moved block in the final palette.

### Environment variables

| Variable | Default and behavior |
| --- | --- |
| `ASEPRITE_PATH` | Path to the Aseprite executable. On macOS the server checks the system and user Applications folders and the default Steam installation. It also looks for `aseprite` on `PATH`. |
| `ASEPRITE_MCP_PORT` | `41234` on `127.0.0.1` only. Set `0` to disable the bridge. A custom port must match the extension. Batch mode still works if the port is busy. |
| `ASEPRITE_MCP_WORKDIR` | Base directory for relative paths. Defaults to the server's current directory. |
| `ASEPRITE_USER_DIR` | Aseprite user directory where the server installs the extension. |
| `ASEPRITE_MCP_BATCH_TIMEOUT_MS` | `120000` ms per batch process, including shutdown. |
| `ASEPRITE_MCP_LIVE_TIMEOUT_MS` | `55000` ms for live calls. |

Once the bundled Lua runner closes and publishes its reply, the server allows up to 2 seconds for shutdown within the original deadline. A timeout identifies the phase and fails the request. The server reaps the child and discards staged files without replaying the edit. Check files and the canvas before retrying, especially for direct writes from custom scripts or CLI commands.

Raw `run_cli` commands have no script completion signal. The exact argument lists `[]`, `["--version"]` and `["--help"]` default to 3 seconds, capped by the batch limit. All other argument lists use the batch limit. An explicit `timeoutSeconds` (1–600 seconds) overrides both defaults.

PNG previews render only the requested crop. The rendered region is limited to 16 megapixels and 65,535 pixels per side. `maxSize` caps the longest side of the returned image, including when downscaling.

## Draw and read a pixel

[tools.json](tools.json) defines the tool names and arguments. Write a point as `{"x":1,"y":2}` and a pixel as `{"x":1,"y":2,"color":"#ff0044"}`. The top-left pixel is `(0,0)`. Frames and layers start at **1**.

Each line below is the `params` object for one MCP `tools/call` request. Run the calls in order in an empty working directory. The first three create a 16 × 16 sprite, set one pixel, and read it back. Expect `#ff0044ff` in `rows[0][0]`.

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"example.aseprite","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"inspect_sprite","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","format":"hex","rect":{"x":1,"y":2,"width":1,"height":1}}}}
```

## Batch edits and animation checks

Continue with `example.aseprite`. Add a blank frame, draw a pixel, and mark the hand position on both frames. The remaining calls inspect the anchors, compare frames, run checks, and write `example.gif`.

```jsonl
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"example.aseprite","operations":[{"tool":"edit_frames.add","args":{"empty":true,"durationMs":125}},{"tool":"draw.pixels","args":{"frame":2,"pixels":[{"x":2,"y":1,"color":"#ff0044"}]}},{"tool":"edit_animation_tracks.anchors","args":{"action":"set","name":"hand","points":[{"frame":1,"x":1,"y":1},{"frame":2,"x":2,"y":1}]}}]}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"anchors","action":"list","name":"hand"}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"stats","frame":1}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"compare","from":1,"to":2,"scale":8}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"validate","anchor":"hand","maxAnchorDrift":1}}}
{"name":"export_assets","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"gif","frames":[1,2],"scale":8,"file":"example.gif"}}}
```

- `apply_batch` runs 1–64 steps on a single canvas. See the 27 allowed step IDs in [tools.json](tools.json). The server validates the steps first and runs them in one transaction. A failure rolls back the batch. Live editing supports a single undo or redo for the whole batch. Batch mode saves once on success. Steps cannot override the target sprite, backend, or save behavior, or copy from a different document. Run scripts and exports separately.
- `inspect_metadata` (`kind=anchors`) lists anchors. Use `edit_animation_tracks` with the same kind to edit them. Each record identifies each point by name and frame number. `set` merges the supplied points. `delete` requires a name and a list of frames. Coordinates are in canvas pixels. Native `.aseprite` and `.ase` files store the points. The server updates frame numbers when it adds, deletes, or moves frames. Check anchors after manually rearranging the timeline or transforming the canvas.
- `analyze_frames` (`kind=stats`) reports visible bounds, alpha-weighted centroid, coverage, perimeter, and frequent colors for the active or specified frame. It checks four neighbors for perimeter and eight for isolated pixels. Color counts and comparisons ignore fully transparent pixels.
- `analyze_frames` (`kind=compare`) returns a PNG difference mask and statistics. Green marks added pixels, red marks removed pixels, and gold marks changes in color or opacity. The change ratio divides changed pixels by the number of positions visible in either frame.
- `analyze_frames` (`kind=validate`) flags empty or consecutive duplicate frames, isolated pixels, cels extending outside the canvas, and unusual durations (default range 20–1,000 ms). By default it also compares the last frame with the first and flags changes above 75%. Provide an anchor name to check for missing points or drift from the first recorded position. These checks leave the canvas unchanged.
- `preview` (`kind=gif`) returns a looping GIF with the original and encoded frame durations. Use the same kind under `export_assets` with `file` to save a new GIF. The encoder rounds cumulative playback time to 10 ms, with a minimum of 10 ms per frame. Alpha below 128 becomes transparent, and other pixels become opaque. Frames with more than 255 visible colors use a 216-color palette and set `quantized=true`.

`analyze_frames` (`kind=validate`) and `preview` (`kind=gif`) use all frames by default. Pass `frames` for an explicit order or `tag` for one playback cycle in the tag's direction. Aseprite composites visible layers. Limits are 512 playback frames, 8 megapixels for the sheet including empty cells, and 16 megapixels after scaling.

## Animation editing and snapshots

This example starts a separate `walk.aseprite` file. Save two keyframes as a snapshot, then tween, mirror, recolor, and preview the animation. Use a fresh directory so all output names are available.

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"walk.aseprite","width":16,"height":16,"frames":3,"layerName":"ink"}}}
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"walk.aseprite","operations":[{"tool":"draw.pixels","args":{"frame":1,"pixels":[{"x":2,"y":5,"color":"#ff3300"}]}},{"tool":"draw.pixels","args":{"frame":3,"pixels":[{"x":8,"y":5,"color":"#ff3300"}]}},{"tool":"edit_tags_and_slices.add_tag","args":{"name":"right","from":1,"to":3}}]}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"create","sprite":"walk.aseprite","file":"keys.aseprite"}}
{"name":"edit_animation","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"tween","layer":"ink","from":1,"to":3,"degrees":0}}}
{"name":"edit_animation","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"mirror","tag":"right","newTag":"left"}}}
{"name":"edit_colors","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"outline","layer":"ink","color":"#222222","connectivity":8}}}
{"name":"edit_colors","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"remap","tag":"left","mapping":[{"from":"#ff3300","to":"#0088ff"}]}}}
{"name":"edit_selection","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"transform","frame":2,"rect":{"x":4,"y":4,"width":3,"height":3},"degrees":90,"scaleX":2,"shearX":0.5}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"palette","frame":4,"limit":8}}}
{"name":"preview_scene","arguments":{"backend":"batch","width":32,"height":16,"items":[{"sprite":"walk.aseprite","frame":2,"x":0,"y":0},{"sprite":"walk.aseprite","frame":5,"x":16,"y":0}]}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"snapshot_diff","action":"compare","file":"keys.aseprite"}}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"restore","file":"keys.aseprite","out":"recovered.aseprite"}}
```

- `edit_animation` (`kind=tween`) fills empty cels between two keyframes on the existing timeline. It uses the first keyframe's artwork, interpolates the center of the visible bounds and cel opacity, and applies the total rotation in `degrees`. The keyframes stay intact. The tool does not infer limb deformation. To replace existing intermediate cels, pass `overwrite=true`.
- `edit_animation` (`kind=mirror`) flips all layers horizontally in place by default. Use `axis="vertical"` for a vertical flip. Pass `tag` and `newTag` to append a mirrored copy while keeping the original tag range. The copy retains frame durations and tag direction, and mirrors anchors in pixel coordinates.
- `edit_selection` (`kind=transform`) uses the current live selection or a `rect` inside the canvas. It scales around the center, shears along X, rotates clockwise, then translates by `dx` and `dy`. It samples the nearest pixel and clips the result to the canvas.
- `edit_colors` (`kind=remap`) applies all mappings at once, so two colors can swap. It targets all layers by default. Use hex colors for RGB and grayscale sprites, or palette indices for indexed sprites. Fully transparent pixels cannot serve as source colors.
- `edit_colors` (`kind=outline`) draws an inner or outer outline on one layer. Choose a width of 1–8 pixels, four or eight neighbors, and optionally a `sourceColor`. Outer outlines fill only transparent pixels.
- `analyze_frames` (`kind=palette`) ranks colors by frequency in a composited reference frame. It returns 16 colors by default and up to 256. Pass the returned `colors` directly to `edit_palette` (`kind=set`).
- `preview_scene` places up to 32 sprites in a single PNG, back to front. Set each sprite's frame, top-left position, and opacity. Live sprite IDs and file paths can appear in the same request.
- `manage_snapshots` saves a native `.aseprite` or `.ase` copy, including unsaved live edits. Use `inspect_metadata` with `kind=snapshot_diff` and `action=compare`. Comparisons cover composited frames, durations, canvas size, tags, anchors, and events. Changes inside hidden layers may be invisible to the comparison. Restore to a new `out` path to get a byte-for-byte copy while keeping the open canvas, original file, and snapshot intact. Open the restored copy with `open_sprite`.

You can use tweening, mirroring, selection transforms, recoloring, and outlines in `apply_batch`. Mirroring, recoloring, and outlines default to all frames. Use `frames` or `tag` to narrow the range. Each call allows up to 512 frames and an 8-megapixel processing budget. Wide outlines also have a limit on neighbor checks. Use editable image layers. If an edit would affect linked cels outside the range, unlink them first with `edit_cels` (`kind=links`).

## Animation events and Unreal Engine export

Continue with `walk.aseprite`. The last call removes the footstep events from the source after export. The exported sheet keeps both events.

```jsonl
{"name":"edit_animation_tracks","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"set","name":"footstep","events":[{"frame":1,"payload":"left"},{"frame":3,"payload":"right"}]}}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"list","name":"footstep"}}}
{"name":"export_paper2d","arguments":{"backend":"batch","sprite":"walk.aseprite","file":"walk_sheet.png","columns":3,"pivot":{"x":8,"y":14}}}
{"name":"edit_animation_tracks","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"delete","name":"footstep","frames":[1,3]}}}
```

### Animation events

Use `inspect_metadata` to list events and `edit_animation_tracks` to set or delete them. Both use `kind=events`. Game code can read events when playback enters a frame. An event is identified by its name and source frame number. Different names can share a frame. Setting the same event again replaces the record, including its optional string `payload`. Deletion requires a name and all target frame numbers. If any record is missing, the entire deletion fails. Events work with unsaved live documents and persist in `.aseprite` and `.ase` files.

In `apply_batch`, use `edit_animation_tracks.events` to write events with live undo and redo. The server updates events and anchors together when inserting, copying, deleting, or moving frames. Mirroring into a new tag copies events with their payloads unchanged. Check frame numbers after manual timeline edits. Snapshot comparisons report event changes in `eventsChanged`.

### export_paper2d

The tool writes a PNG and a matching `.paper2dsprites` descriptor (UTF-8 JSON) in the same directory. The directory must exist and both filenames must be unused. Each cell holds the full canvas. Frames follow source order, left to right and then top to bottom, without trimming or padding. The default is eight columns or one row for fewer than eight frames. Override `columns` or export a single `tag`. Limits are 512 frames and 8 megapixels including empty cells.

- **Paper2D** — Import the descriptor in Unreal Editor. Keep the PNG beside it. Paper2D creates one sprite per cell. The pivot defaults to the canvas center. Choose either `pivot` in pixels from the top left or `pivotAnchor` to use a named anchor on each frame. A missing anchor or out-of-bounds pivot cancels the export. The descriptor stores normalized `pivot` coordinates.
- **Custom materials** — Read the PNG directly. For example, an 8 × 9 walk sheet with 48 × 48 pixel cells might place the feet at `(24, 38)`. Pass that point as a fixed pivot or use an existing foot anchor.
- **Animation data** — Each `frames[i]` entry includes a zero-based `cell`, a one-based `sourceFrame`, the sheet rectangle, source-order `startMs`, `durationMs`, pixel-space `anchors`, and `events`. Each `clips` entry preserves the tag direction and repeat count. Its `cells` and `startMs` arrays describe the playback order and timing of one cycle. At playback position `j`, read `frames[clip.cells[j]].events`. Ping-pong playback triggers an event again when it revisits a frame. Untagged sprites get one forward `default` clip. Overlapping tags retain their original ranges.

The default Paper2D importer leaves Flipbook creation, Anim Notifies, and game logic to your project. Unreal Engine may warn that it does not recognize the exporter name `aseprite-mcp-rs`. Use the editor for imports because command-line mode may lack the Slate UI components Paper2D uses.

## Tests

Run these checks from the repository root. The final command requires an installed copy of Aseprite.

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
ASEPRITE_MCP_PORT=0 cargo test --locked -- --include-ignored
```

**All 42 tools were called successfully** in tests of v0.7.9 with Aseprite 1.3.18.7 on macOS. The automated batch and live suite covers all 89 original operations and verifies successful calls to 40 tools. For the two tools below, the suite only checks that invalid requests are rejected. We tested their write operations separately to keep routine runs from changing personal settings or clipboard contents.

- `set_preference` changed `general.show_full_path` in the live editor. We used `inspect_editor` to verify the new value and confirm that the original value was restored.
- `write_clipboard` wrote UTF-8 text, wrote an image, and cleared the clipboard in batch mode. We verified each result using the macOS clipboard.

The tests cover representative options and file formats.

Regression tests cover failed saves, concurrent writers, source preservation, read-only batches, stale export files, frame placement and metadata, preview limits, linked cels through undo and redo, and failed close requests. Rust tests also reject unauthenticated connections and incomplete native saves.

The end-to-end tests use the Python 3 standard library to communicate with the release binary over MCP. Batch tests use temporary files and a separate extension directory. For live tests, open a dedicated Aseprite window with the matching extension and close all documents. Leave the window untouched during the test. The script creates and closes test canvases, exercises undo, redo, selection moves, linked cels, events, and previews, then reconnects several times to read an unsaved pixel. It leaves the editor open with no documents.

```sh
python3 tests/acceptance.py
python3 tests/acceptance.py --live
python3 tests/acceptance.py --live --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

If Aseprite is closed, add `--launch` to a live test to exercise startup. With existing tabs in an idle editor, `--preserve-open` runs on temporary canvases and checks that the original document summaries and active tab are restored. Use a dedicated idle session for mcp-lazy tests. If the port is busy, identify the owning session before proceeding.

After building the release binary, run the first command for protocol checks alone. The other two also execute all six workflows on a disposable sprite in Aseprite. The last command expects a dedicated mcp-lazy launcher.

```sh
python3 -B tests/skills.py
python3 -B tests/skills.py --examples
python3 -B tests/skills.py --examples --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

After a release build, run `python3 tests/batch_process.py` to simulate stalled processes, invalid replies and inherited pipes without opening Aseprite. The server and test client share defaults in `data/timeouts.json`. The client adds 10 seconds for cleanup and error reporting. The optional `python3 tests/batch_stress.py` runs 1,410 measured calls with real Aseprite, including two concurrent clients.

For mcp-lazy tests, point the launcher at the matching server version. The wrapper adds one lifecycle tool.

## Credits and licenses

The Rust server uses the MCP Rust SDK (rmcp), yaml_serde, jsonschema, Tokio, tokio-tungstenite, image, and gif. See [Cargo.toml](Cargo.toml) and [Cargo.lock](Cargo.lock) for versions.

The tool definitions were adapted from [shin2344234/aseprite-mcp 0.1.1](https://github.com/shin2344234/aseprite-mcp). This project reuses its Lua runtime, bridge extension, command data, and preference data, with a fix for polygon selections. See the original [MIT license](LICENSE). The embedded [Aseprite API documentation](https://github.com/aseprite/api) retains its [own license](data/api/LICENSE.txt). Aseprite is distributed separately.
