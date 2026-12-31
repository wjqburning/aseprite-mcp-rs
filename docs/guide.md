# Setup and editing guide

[Home](../README.md) · [Examples](examples.md) · [Tests](testing.md) · [简体中文](guide.zh-CN.md)

Rust handles stdio, argument validation, batch jobs, the live connection, and image previews. Lua runs drawing operations inside Aseprite. One executable bundles the tool definitions, scripts, bridge extension, and API reference. Existing files keep their anchor and event data because the document property keys are unchanged.

## Batch and live editing

| `backend` | When to use it | What happens |
| --- | --- | --- |
| `batch` | Edit a file by path | Each call starts a headless editor. Edits save by default. Tools that accept `save` can take `false`. Selections, undo history, and UI state end with the call. |
| `session` | Iterate on one headless canvas | Pass the handle as `sprite` on each call and save explicitly. |
| `live` | Edit an open document, including unsaved changes | Requires a connected Aseprite MCP Bridge. Use this mode when the call must reach the open canvas. |
| `auto` (default) | Use whichever backend is available | Prefers a connected editor and otherwise runs in batch mode. |

For live editing, call `prepare_editor` (`kind=install_bridge`) and start Aseprite, or call `prepare_editor` (`kind=launch`) to do both. Only those two operations attempt to install a missing extension. They refuse to overwrite a different version. Approve any required permissions in Aseprite on first use, then check that `get_status` reports `live.connected` as `true`.

**Upgrading to 0.9.0.** Keep Bridge 0.2.0 if installed. For older bridges, quit Aseprite, move the previous `aseprite-mcp-bridge` folder outside the extensions directory as a backup, then run `prepare_editor` with `kind=launch`. All 42 tool names remain available. Refresh the six skills if you installed them separately.

**Optional mcp-lazy launcher.** Use `mcp-lazy run --idle-timeout 0 -- /absolute/path/to/aseprite-mcp-rs`. Before replacing an older installation, check which client and session own the bridge port. Only one server can listen on a given port.

**Use trusted clients only.** The server can run Lua and editor commands, access local files, and use the clipboard. The working directory provides no sandbox. Before loading code, the loopback bridge checks the host and origin and exchanges one-time proofs through a private file in the extension directory. The directory must belong to you and deny group and other writes. Processes with access to your account remain trusted. For file-only work, set `ASEPRITE_MCP_PORT=0`.

**Application preferences.** Read the current setting with `inspect_editor` first. To keep a change across sessions, use `set_preference` with `backend=live` and quit the editor normally. A batch process discards application preferences on exit.

## Saving safely

Starting in v0.9.0, `create_sprite` and `save_sprite` refuse to replace unrelated files by default, including numbered copies. Pass `overwrite=true` at the top level only when replacement is intended. An ordinary save to the associated file needs no flag. The flag cannot override open tabs, a disk revision conflict or protection of the profile's recovery folder. This policy covers managed file tools. Custom Lua and CLI commands have direct filesystem access.

Batch `edit_metadata` can write `filename` to the source or a new path. To replace another file, use `save_sprite` with `overwrite=true`. Custom properties, anchors and events participate in undo, redo and unsaved-close protection in Live and Session.

Native metadata strings, including generated layer names and serialized tracks, must fit in 65,535 UTF-8 bytes and cannot contain NUL. Canvas and cel image dimensions must be 1–65,535. Cel coordinates must be −32,768 to 32,767. A canvas change that moves a cel outside that range rolls back. Pixel ratio components must be 1–255. Grid origins and dimensions follow the same limits as cel positions and sizes.

## Headless session

Available since v0.9.0. One MCP connection owns at most one headless Aseprite process and one document. No bridge is needed. `auto` never selects a session. Keep the same connection and replace `HANDLE` below with the first reply's `handle`. Alternatively start with `open_sprite` and a complete file.

```jsonl
{"name":"create_sprite","arguments":{"backend":"session","operation":{"kind":"blank","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"png"}}}
{"name":"save_sprite","arguments":{"backend":"session","sprite":"HANDLE","file":"example.aseprite"}}
{"name":"close_sprite","arguments":{"backend":"session","sprite":"HANDLE"}}
```

- Use a fresh save path. Edits stay in memory. Use `save_sprite` or close an associated document with `save=true`. Confirm before closing with `discardChanges=true`. After closing, the handle expires and an empty worker exits after five idle minutes. Open canvases keep their selections and undo history even after saving.
- The catalog lists 29 tools supporting Session. Some operations are restricted. Scripts, arbitrary commands and filters, UI or preference changes, clipboard access, partial opens and cross-document edits are unavailable. Use Batch or Live separately for those operations. Session requests and responses are limited to 32 MiB each and each worker exchange uses the batch timeout.
- Successful edits replace a private native recovery copy under `ASEPRITE_USER_DIR/aseprite-mcp-recovery` (one per transaction for `apply_batch`). Saving the document or deliberately discarding edits removes its current draft. Exports and save-as-copy keep it. Allow space for both the previous and next copy.
- An oversized query returns an error. Request a smaller region on the same handle. If an edit returns `resultOmitted`, it already ran. Inspect the canvas before continuing.
- A `recoveryWarning` means the operation ran. Do not replay it. Check `get_status.session.draft` and `recoveryError`. If a draft changed externally, the next edit writes a fresh copy and preserves the replacement. If recovery storage fails, save to a fresh file immediately. A blank canvas that cannot create its first draft is rolled back.
- After a crash or disconnect, look at `get_status` → `session.recoveryFiles` (up to 100 files in the profile, possibly including other active connections). Match the handle and any replacement suffix against the last reported draft. Use `manage_snapshots` with `backend=batch`, `action=restore`, the draft as `file` and a fresh `out`, then open that file. This restores the last completed copy. Undo history, selections and in-flight changes are not recoverable. Inspect the file and canvas before retrying a cancelled or timed-out edit. Dispatched requests can finish after cancellation.
- File protection covers this server's Session and connected Live tabs. A disconnected GUI or another connection's in-memory changes are invisible. Use different destinations across clients. Reopen after a disk version conflict or save to a new path.

For `edit_selection` with `kind=modify`, use `move_bounds` to move the mask alone or `move_content` to move pixels and the mask on a transparent image layer. Start with the selection inside the canvas. With `wrap=true` pixels cycle inside the fixed selection. Moves that would cross an irregular mask boundary are rejected.

## Environment variables

On Windows, the server searches the Aseprite and default Steam folders under Program Files, then `PATH`. The bridge defaults to `%APPDATA%/Aseprite/extensions/aseprite-mcp-bridge`. The installer creates a private directory for the current user. The bridge rejects inherited or shared permissions and directory junctions. Back up an existing incompatible extension outside the extensions folder before reinstalling.

| Variable | Default and behavior |
| --- | --- |
| `ASEPRITE_PATH` | Path to the Aseprite executable. On macOS the server checks the system and user Applications folders and the default Steam installation. It also looks for `aseprite` on `PATH`. |
| `ASEPRITE_MCP_PORT` | `41234` on `127.0.0.1` only. Set `0` to disable the bridge. A custom port must match the extension. Batch mode still works if the port is busy. |
| `ASEPRITE_MCP_WORKDIR` | Base directory for relative paths. Defaults to the server's current directory. |
| `ASEPRITE_USER_DIR` | Aseprite user directory where the server installs the extension. |
| `ASEPRITE_MCP_BATCH_TIMEOUT_MS` | `120000` ms per batch process, including shutdown. |
| `ASEPRITE_MCP_LIVE_TIMEOUT_MS` | `55000` ms for live calls. |

### Timeouts

Once the bundled Lua runner closes and publishes its reply, the server allows up to 2 seconds for shutdown within the original deadline. A timeout identifies the phase and fails the request. The server reaps the child and discards staged files without replaying the edit. Check files and the canvas before retrying, especially for direct writes from custom scripts or CLI commands.

Raw `run_cli` commands have no script completion signal. The exact argument lists `[]`, `["--version"]` and `["--help"]` default to 3 seconds, capped by the batch limit. All other argument lists use the batch limit. An explicit `timeoutSeconds` (1–600 seconds) overrides both defaults.

## Agent skills

The server bundles six workflows. Each skill guides a sequence of calls and adds no tools or permissions.

| Skill | When to use it |
| --- | --- |
| [aseprite-workspace](../skills/aseprite-workspace/SKILL.md) | Choose a live tab or disk file, take a snapshot, or restore to a new file. |
| [aseprite-drawing](../skills/aseprite-drawing/SKILL.md) | Edit pixels, shapes, selections, and outlines on the intended layer and frame. |
| [aseprite-animation](../skills/aseprite-animation/SKILL.md) | Tween frames, mirror tags, or place anchors and events. |
| [aseprite-palette](../skills/aseprite-palette/SKILL.md) | Extract, organize, and remap colors, including indexed palettes. |
| [aseprite-inspection](../skills/aseprite-inspection/SKILL.md) | Check foot sliding, timing, loop seams, and frame differences without editing. |
| [aseprite-export](../skills/aseprite-export/SKILL.md) | Deliver PNGs, GIFs, sprite sheets, or Unreal Paper2D atlases. |

**Native discovery.** Clients that support [Skills over MCP](https://skills.extensions.modelcontextprotocol.io/) can discover `io.modelcontextprotocol/skills`, call `skills/list` or `skills/get`, then use `resources/read` for the Markdown. For example, pass `{"uri":"skill://aseprite-inspection/SKILL.md"}` to both `skills/get` and `resources/read`. The former returns metadata and a file manifest with byte size and SHA-256 digest. The latter returns the file contents. The same files appear in `resources/list`. Only bundled URIs are readable.

**Local discovery.** If your client reads local skills, copy or symlink the six `skills/aseprite-*` folders from the matching release into its skills directory (for example, `~/.agents/skills/` for Codex). Keep the MCP server configured. Choose one discovery method per client to avoid duplicate entries. In a new Codex session try “Use $aseprite-inspection to check the walk loop for foot drift without editing the file.”

## Tool arguments and migration

The 89 operations now share **42 public tools**. Update scripts, permission lists and local skills together, then refresh the client’s tool list. The [migration table](../MIGRATION.md) maps every previous name.

Grouped tools take an `operation` object containing `kind` and the fields for that kind. Keep shared `backend`, `sprite` and `save` at the top level where declared. Standalone tools keep flat arguments. For example, call `draw` with `operation.kind="pixels"`. Inside `apply_batch`, use `tool="draw.pixels"` and put the pixel data in `args`.

Read and write paths are separate. For example, `preview` returns an inline image and `export_assets` writes a GIF. Scripts, menu commands and raw CLI calls each have a separate permission boundary.

Public tool names use lowercase `snake_case` with the action first, as in `create_sprite` and `inspect_sprite`. The short forms are `draw`, `preview` and `undo_redo`. Within a group, omit words the tool already supplies. For example, use `edit_layers` with `kind=add` and `draw` with `kind=pixels`.

**Live dialogs.** Use `show_dialog` when someone is at the editor. For unattended runs, collect input in chat first. The dialog waits up to 300 seconds by default. Set `timeoutSeconds` to 1–3600 to change the interval. The result includes `values` keyed by field ID and the clicked `button` label, if any. The timer closes the dialog and returns `timedOut=true` on expiry. Continue only if the expected affirmative button was clicked. A client with a shorter timeout can stop waiting before the dialog closes.

## Saving and exporting

**Saving files.** The server verifies on-disk changes before reporting a save or closing a tab with `save=true`. Save new tabs to a named file first. Cooperating servers lock the output directory during writes and batch edits. If it is busy, wait for the other operation to finish and recheck the file. Manual edits, raw scripts and other programs can still write independently.

The server stages images, sprite sheets, palettes, selection masks and clipboard images in temporary directories. Export paths must differ from the source and from documents open in the connected editor. This includes hard links and each numbered output. GIF, Paper2D and snapshot exports require new files. Other exports may replace unrelated files. The server checks destinations before replacing files and attempts to restore previous files if publication fails. A crash can still interrupt a multi-file write. Use distinct files for the sheet image and JSON. For `filenameFormat`, keep the directory fixed and put frame placeholders in the filename. Batch sheet imports require `saveAs`.

Live saves render a copy first. Only after publication does Aseprite mark the document saved, using a second private save. This requires extra temporary space. If the document changes between these steps, the server reports that the files were written and leaves the newer edits unsaved.

If Live reports `saveConflict`, keep the tab open and save to a fresh native file. The MCP blocks ordinary close across bridge reconnects until that save succeeds or you explicitly discard the canvas. Opening through a symbolic link pins the link name, resolved path and file identity. During a multi-file rollback, externally changed outputs are left in place. Check the error for retained backup paths.

- Save editable artwork as `.aseprite` or `.ase`. Plain single-frame PNGs with one visible, opaque layer still support pixel edits. If a save would flatten layers or discard editable data, save to a new native file. To flatten intentionally, use `export_assets` or `save_sprite` with `copy=true` and a different path. A failed `close_sprite(save=true)` leaves the document open.
- While the bridge is connected, batch writes cannot replace an open document. Offline batch processes cannot see editor tabs. Live saves check the disk version recorded when MCP opened or last saved the file. If that version is unknown (for example, a tab opened manually), changed or missing, save to a new `.aseprite` path and compare both versions. These checks use file identity, size and timestamps. They do not lock out other applications.
- Renaming a tab keeps the original disk version check until a successful save. Live exports and cross-document copies close only temporary, unchanged inputs.
- Document saves and automatic batch writebacks must produce one file at the requested path. For numbered PNGs, use `export_assets` or `save_sprite` with `copy=true`. Read `files` for the actual paths. Live saves, copies and exports check for conflicts with open tabs, including numbered outputs.

### Sprite sheets and previews

- Sheet filters must resolve uniquely. Selecting a group preserves hidden children. Select a hidden child explicitly to include it.
- Sheet import reads the saved image into a separate document. Save any edits you want included first. A failed creation closes its own temporary tab. A failed metadata edit keeps the previous filename.

PNG previews render only the requested crop. The rendered region is limited to 16 megapixels and 65,535 pixels per side. `maxSize` caps the longest side of the returned image, including when downscaling.

## Editing safeguards

**Editing scope.** Live inspections restore the active tab, layer and frame even on failure. Use a unique layer path or index if names repeat. Drawing and clearing respect parent locks. Clearing with `useSelection=true` requires a selection. Use one frame selector per deletion and list each frame once. Moving a single-frame tag's frame moves the tag and its metadata too.

### Layers, cels and frames

- Copying into an occupied cel requires `overwrite=true` and replaces the whole cel. Unlink before editing shared metadata or position. A locked parent protects its children. Unlock the parent first. Remove tilemap references before deleting a tileset.
- Moving a cel with `edit_cels` (`kind=update`, `toFrame`) rejects occupied destinations by default. To intentionally replace the destination, include `overwrite=true` inside `operation`. The same rule applies to `edit_cels.update` in a batch.
- When replacing or clearing pixels, include every frame sharing the image. To edit a single linked frame, unlink it first with `edit_cels` and `kind=links, action=unlink`. Copy tilemap cels only between layers sharing a tileset. Switch tilesets before adding cels.
- For duplicate tag and slice names, use a one-based index where supported or rename the item. Tag ranges must be ordered. Merging checks locks on both layers and their children. Flattening requires unlocked layers.
- Local selection edits require a selection in the same session. Replacing properties requires `values` (use `{}` to clear). Frame durations range from 1 to 65535 ms. A color fill can grow an existing cel within the canvas. Explicit indexed replacement opacity is absolute.
- `draw.text` with `measureOnly=true` only measures text. A measurement-only batch also leaves files untouched. Drawing pixels into an empty frame takes one undo step.

### Tiles and palettes

- Use unique slice and tileset names. Unlock both groups before moving a layer. Palette resizing preserves the transparent slot and rejects out-of-range pixel or tile colors. Image imports check colors within the requested crop.
- Copying a cel onto itself and removing a group with a locked descendant are rejected. Tilemap edits validate the full input before committing. Use existing tile IDs, zero to clear, or `-1` or `null` in rows to skip a cell. Read legend rows by Unicode character.
- Indexed image imports use the source palette. Indexed destinations require matching colors. Linked cels share one remap, and the transparent index remains visible on background layers. Use integer indices within the palette. A ramp may start at the end of the palette to append colors.
- Indexed cel copies match colors exactly and preserve the transparent index separately. Add missing destination colors before copying. Palette deduplication keeps the transparent slot distinct. Removal excludes that slot from replacement colors and rejects removing it directly.
- For `edit_palette` (`kind=entries`, `action=move`), pass distinct zero-based `indices` with destination `to`, or an inclusive `from` and `to` range with destination `at`. The destination is the first index of the moved block in the final palette.

## Credits and licenses

The Rust server uses the MCP Rust SDK (rmcp), yaml_serde, jsonschema, Tokio, tokio-tungstenite, image, and gif. See [Cargo.toml](../Cargo.toml) and [Cargo.lock](../Cargo.lock) for versions.

The tool definitions were adapted from [shin2344234/aseprite-mcp 0.1.1](https://github.com/shin2344234/aseprite-mcp). This project reuses its Lua runtime, bridge extension, command data, and preference data, with a fix for polygon selections. See the original [MIT license](../LICENSE). The embedded [Aseprite API documentation](https://github.com/aseprite/api) retains its [own license](../data/api/LICENSE.txt). Aseprite is distributed separately.

## Draft review and incremental PNGs (unreleased)

Public tile properties and tile data participate in `metadataChanged`. Reopening a Live document at the same path resets the preview baseline, including for edit feedback.

Start from the last saved native file on disk. The Session worker owns an independent canvas. An unsaved Live tab stays separate. Use the same MCP connection throughout. Replace H and R with the returned handle and reviewId.

```json
{"name":"open_sprite","arguments":{"backend":"session","draft":true,"file":"hero.aseprite"}}
{"name":"draw","arguments":{"backend":"session","sprite":"H","operation":{"kind":"pixels","frame":1,"pixels":[{"x":1,"y":1,"color":"#22aa44"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"H","operation":{"kind":"png","frame":1}}}
{"name":"inspect_metadata","arguments":{"backend":"session","sprite":"H","operation":{"kind":"snapshot_diff","action":"review"}}}
```

Show the user the original path, previews and changes to visible frames, timing, canvas, tags, anchors and events. Also check `layerChanges` (including hidden cels), `paletteChanged`, `metadataChanged` and `limitations`. Layer entries compare stack positions. Check `celsChanged` for stored pixels including RGB under zero alpha. Check `changedFields` for layer attributes and inspect `omittedFields` separately for properties and long values. Inspect the affected layers separately if the list is truncated or names are omitted. Tile artwork, color profiles and private extension properties are not fully compared. Both snapshot comparison and review scan the entire timeline in bounded tiles. Only a completed review returns an ID. Exports and checkpoints preserve it. Wait for the user to choose whether to replace the whole original, save separately or discard.

Only after explicit agreement to replace this version, call

```json
{"name":"save_sprite","arguments":{"backend":"session","sprite":"H","reviewId":"R"}}
```

- **Writeback** starts immediately. The client or agent obtains consent in the conversation. The server checks the reviewed version and cannot verify human consent. Editing, undo, another review, closing or losing the session invalidates the ID. A valid writeback attempt consumes it even on a conflict. Review again before another write. If Live is enabled it must be connected and the original closed. In a headless-only environment (port 0), check for unsaved work in other editors yourself.
- **Save As** with `save_sprite` and a fresh native `file` instead of `reviewId`. This moves the session to a normal document. Disk conflicts, aliases, recovery files and open tabs remain protected. For an external change, compare the new source and the saved alternative before merging.
- **Discard** with `close_sprite` and `discardChanges:true`. If the file changes during save confirmation, keep the recovery copy and save the canvas to a new path. After connection loss inspect the original and `get_status.session.recoveryFiles` before retrying. A dispatched save may already have finished. A recovery copy contains artwork only. Restoring it to a fresh path does not restore a review ID.

If `get_status.session.saveConflict` is true, check `conflictFiles`. The original and attempted destinations stay protected within the connection, including moved files and hard links. Preserve the recovery copy. Save to a fresh native file or explicitly discard. A new review cannot resolve this conflict.

For incremental previews, omit `layer` for a composite or use a nonblank layer selector. For clients that can composite PNGs, set `operation.delta:"start"` on `preview` with `kind:"png"`, explicit sprite and frame, or `feedback.delta:"start"` with preview enabled. Send the returned `delta.id` (under `feedback.preview` for edits) next time. Keep the matching decoded image. A full PNG replaces it. For a patch verify `base`, then replace every RGBA byte at the zero-based display-pixel `bounds`, including transparent pixels. Unchanged returns text only. Always advance the ID. On loss, request a standalone preview with `start`. Never replay an edit to resync. One baseline per connection expires after 60 seconds or resets on a different target or display settings. Default previews stay complete. See [measurements](benchmark.md).

## Editing safeguards and reusable checks

- In Live, read `inspect_sprite` with `operation.kind=info`. Pass the numeric sprite ID and `expectedRevision` from `revision` to a feedback-capable edit, undo/redo, save or close. For edits depending on the active tab, layer or frame, also pass `expectedContext` from `contextRevision`. Reinspect after a conflict or bridge reconnect. Checks cover editor change events and the active site, not arbitrary Lua or commands.
- Give a write a unique top-level `requestId`. After a lost reply, call `get_status` with just that ID. Cancellation while `queued` records `cancelled` without dispatch. Use a new ID for a deliberate new attempt. A `running` operation can finish even after cancellation. Identical retries return the cached result when available. Changed inputs are rejected. The ledger is local to this MCP process for 10 minutes after completion (1,024 entries, 16 MiB total, 256 KiB per cached result). Full history rejects new tracked edits. Unknown status, server restart, or expiration requires inspecting the file or canvas before deciding whether to try again. IDs do not persist across restarts.
- Save reusable rules with `export_assets` and `operation={"kind":"style","file":"hero.json","profile":{"width":32,"height":32,"padding":1,"hardAlpha":true,"maxColors":16,"palette":["#20263A","#73C26B"]}}`. Use a new path. On each sprite call `analyze_frames` with `operation={"kind":"style","file":"hero.json"}`. Rules apply to visible composite RGB pixels once per physical frame, even for ping-pong tags and repeated frame numbers. The report samples up to 16 offending colors.
- Preview timing corrections with `analyze_frames` and `operation={"kind":"validate","planRepairs":true,"minDurationMs":20,"maxDurationMs":1000}`. Pass selected repairPlan entries as `changes` in `edit_animation` with `kind=repair`. Each entry has frame, expectedMs and durationMs. A mismatched duration aborts the transaction unless already corrected. Empty and duplicate frames are reported only.

A PNG with plugin metadata requires a native save to preserve it. Rollback or undo restores PNG saving when the actual document is flat again. Redo restores the metadata protection.

### Learn and review a pixel style

1. On a reference sprite, call `analyze_frames` with `{"kind":"derive_style","frames":[1,2]}`. Supply a tag instead or omit both for all frames. Review the proposed `profile` and save it with `export_assets` as above. The union of visible RGB colors must contain 1 to 256 colors. Nonempty frames determine margins and aspect limits. A rim color is proposed only if it forms a strict majority on every nonempty frame. Solid fills can meet that condition too.
2. Check candidates with `analyze_frames` and `kind=style`. Optional rules limit eight-neighbor singletons (`maxIsolated`), distinct rounded luma values (`maxTones`, using 0.299R + 0.587G + 0.114B), and visible bounding-box width divided by height (`minAspect`, `maxAspect`). Set `outlineColor`, `outlineWidth` (1 to 4 inward pixels, default 1) and `minOutlineCoverage` (matching fraction, default 1). Measure four-way distance to transparency or the canvas edge, including holes. Empty frames skip rim and aspect checks. Use `validate` to detect them.
3. Call `analyze_frames` with `{"kind":"compare_style","reference":"hero.aseprite","referenceFrame":1,"frame":1,"scale":4}`. The PNG aligns the disk reference and candidate at the top left. The right panel marks additions in green, removals in red and color or alpha changes in gold. Ask a vision-capable agent to critique proportions, outlines, lighting and shadow clusters separately from pose changes. Silhouette IoU measures spatial overlap only. The server calls no external model.
4. Call `preview` with `{"kind":"style","file":"hero.json","frame":1,"fixes":["palette","outline","isolated"]}`. Default `repair` targets violations and preserves ambiguous singletons when the rules allow some. Explicit `"strategy":"normalize"` applies selected fixes even to compliant details. Review this separately. Rim color takes precedence over nearest RGB mapping. Recoloring preserves alpha. Check the mask and `remainingIssues`. Repair blocks export if it introduces a new violation.
5. When `canExport` is true, call `export_assets` on the same backend and sprite with identical settings. Change `kind` to `correct_style` and add the returned `previewId` and `"out":"candidate.png"`. Preview again after changes. Export creates a fresh flattened PNG of one frame and preserves layers, source and existing files.

Numbered stills default to a single image. Opt into a sequence with `sequence=true` for the target and `referenceSequence=true` for the disk reference. Native animations retain their frames. Profile files require unique keys. Large previews shrink automatically. A `sampleStep` above 1 can combine differences into a single display pixel. Metrics and exports always use full resolution.

Live style tools resolve hard links and symbolic links to the open canvas. For ambiguous matches or a member of an open numbered sequence, use the sprite ID, explicit frame and `sequence=true`. A comparison reference always reads from disk. The server protects consecutive numbered source paths using the initial frame count, even when a file moves. For a manually selected nonconsecutive sequence, use a separate output directory because Aseprite does not report the individual paths.

Repair removes disallowed singletons and maps colors before testing outline coverage again. Inspect `newViolations` and `worsenedViolations`. Either list blocks default export. Explicit normalization still reports both lists and requires its own preview.

## Sprite workflows and engine delivery

Select tools at launch, e.g. `aseprite-mcp-rs --tools drawing,animation` or `mcp-lazy run --idle-timeout 0 -- aseprite-mcp-rs --tools base`. The default `all` exposes the original 42 names. Start with `base` for inspection, document management and previews. Choose `drawing`, `animation`, `export` or a comma-separated combination to add tools to the base. Disabled calls, including nested batch steps, are rejected. Skills with missing dependencies stay hidden. Profiles reduce schema size and do not grant or isolate permissions.

- `draw.reference` takes an RGB or indexed file, a transparent RGB layer, frame, target width and height, and a palette of hex RGB colors. Optional `background` and `tolerance` remove four-connected border colors. Each output cell averages RGB weighted by alpha, applies `alphaThreshold` (128 by default) and selects the nearest palette color. The rectangle is replaced, including transparent pixels. Only downsampling is supported.
- `analyze_frames.foot_slide` checks consecutive contacts on a foot layer at row `groundY`. Set signed `travelX` and pixel `tolerance`. The transparent index and zero-alpha palette entries do not count as contact. Missing contact or skipped frames break the chain. No comparable pair yields `unknown`. A silhouette is a heuristic, so verify the layer and timeline.
- Use `preview.directions` with `prefix="walk"` and `directions=4` or 8. The first playback pose (`previewFrame`) of each tag is shown in compass order from north. Reverse tags start at the last physical frame. Blank slots need drawing. Check asymmetric equipment before calling `edit_animation.directions` with the same options and e.g. `generate=["west"]` to mirror `walk_east`. Existing tags are protected.
- Use `preview.propagate` with `baseFrame` (before), `sourceFrame` (corrected), a source `rect`, transparent RGB `layer`, named `anchor` and target `frames`. Review before/after pairs, select a subset and send the fields to `edit_animation.propagate`. Linked or unaligned cels are skipped. Only pixels still matching the base change. Use Live revision checks when applying a preview.
- `export_assets.pack` requires a new directory in `file`. The primary sprite uses the selected backend. Up to 31 `additionalFiles` are read from disk using Batch. Choose `engine` from `generic`, `godot` or `unity`. Each entry in `manifest.json` points to a PNG and metadata with zero-based clip cells, millisecond times and normalized top-left pivots. Use `pivotAnchor` for a named anchor available on every frame. A zero repeat count loops. Positive counts produce one-shot engine clips, so the game must schedule any finite repetitions.

For Godot 4, copy the directory into a project and open each scene. Choose a clip in AnimationPlayer. Unity packs default to automatic layout within 8192 pixels per side and 8 megapixels total. Explicit `columns` must fit. An oversized pack fails before publication. For Unity 6, copy the pack under Assets, review the included importer text, and install one copy as `Assets/Editor/AsepritePackImporter.cs`. Select the manifest and use **Assets → Import Aseprite Pack**. The importer creates sprites and clips in a new Generated directory and converts Y to bottom-up coordinates. Use a fresh pack for another import.

### Preserving assets

- Reads, unchanged timings, same-frame moves and unchanged property edits preserve redo and leave files untouched when used alone or together. A batch with actual changes still saves once. A reference image must be separate from the target, including linked paths.
- Frame moves keep tags with their original frames, along with anchors and events. Aseprite requires contiguous tags. A move that would split a tag is rejected. Adjust the range explicitly if you intend to change clip membership.
- After native timeline edits, check `inspect_metadata.anchors` and `inspect_metadata.events` with `action=list`. Timeline edits and atlas exports reject out-of-range markers and duplicate names within a frame and track. Alignment checks the anchor track. Remove a confirmed stale entry with `edit_animation_tracks`, `action=delete`, its name and exact frames. For duplicates, inspect the original property and explicitly correct the whole list on a copy. The server cannot detect a shifted marker whose frame number still exists.
- When inserting, deleting, moving or mirroring indexed frames, the server matches used colors exactly against each final frame’s palette. A missing RGBA match or a required pixel edit on locked or linked artwork cancels the transaction. Mirrored tags and cels carry plugin properties. Copying supports up to 256 namespaces and a 1 MiB native extension directory.
- Frame durations are written and checked in whole milliseconds (1–65,535). Off-canvas anchors can align a patch when the resulting rectangle fits. Mirroring or aligning an anchor fails if subtracting coordinates would overflow a signed 64-bit integer.
- Property writes reject nulls, empty arrays and numbers outside signed 64-bit storage before checking request IDs, including nested values. Pass the minimum integer as an exact integer. Floating-point values of magnitude 2^63 or higher could be rounded overflow and are rejected. Use strings for larger identifiers.
- Unity imports one extra PNG per atlas under Generated. Import settings apply to these copies. The importer leaves the original textures and their .meta files alone and avoids saving unrelated assets.
