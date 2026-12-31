# Aseprite MCP RS examples

[Home](../README.md) · [Guide](guide.md) · [Tests](testing.md) · [简体中文](examples.zh-CN.md)

Run each pair of examples in order. The first pair uses `example.aseprite` and the second uses `walk.aseprite`. Start each pair in an empty directory.

1. [Draw a pixel](#draw-and-read-a-pixel) → [Compare frames and export a GIF](#batch-edits-and-animation-checks)
2. [Edit a walk cycle](#animation-editing-and-snapshots) → [Export to Unreal Engine](#animation-events-and-unreal-engine-export)

## Moonrun

Copy [moonrun.aseprite](assets/moonrun.aseprite) to an empty working directory. The fox runs for 24 frames at 80 ms per frame. Pass the following as `tools/call` parameters to export the README animation at 4× scale. Choose a new filename for each export.

```json
{"name":"export_assets","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"gif","tag":"moonrun","scale":4,"file":"moonrun.gif"}}}
```

## Draw and read a pixel

[tools.json](../tools.json) defines the tool names and arguments. Write a point as `{"x":1,"y":2}` and a pixel as `{"x":1,"y":2,"color":"#ff0044"}`. The top-left pixel is `(0,0)`. Frames and layers start at **1**.

Each line below is the `params` object for one MCP `tools/call` request. Run the calls in order in an empty working directory. The first three create a 16 × 16 sprite, set one pixel, and read it back. Expect `#ff0044ff` in `rows[0][0]`.

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"example.aseprite","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"inspect_sprite","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","format":"hex","rect":{"x":1,"y":2,"width":1,"height":1}}}}
```

## Feedback from an edit

Use a disposable copy of `example.aseprite` for these examples. On Batch, Session and Live, pass `feedback` alongside `operation` or `operations`. Choose one frame by its **post-edit** number. The first call returns all three outputs. The second requests text only after both steps succeed.

```jsonl
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":3,"y":4,"color":"#4488ff"}]},"feedback":{"frame":1}}}
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"example.aseprite","operations":[{"tool":"draw.pixels","args":{"pixels":[{"x":4,"y":4,"color":"#4488ff"}]}},{"tool":"draw.pixels","args":{"pixels":[{"x":5,"y":4,"color":"#4488ff"}]}}],"feedback":{"frame":1,"include":["stats","validate"]}}}
```

- `draw`, `remove_content`, all 12 `edit_*` tools and `apply_batch` support feedback within their usual backend limits. Text measurement, read-only batches and selection actions `copy`, `copy_merged` and `new_sprite` are excluded. Batch steps cannot override feedback.
- `preview` adds a PNG image block. `maxSize` sets its longest side limit (64–2048 px, default 512). `stats` and `validate` use the same original visible composite, up to 8 megapixels. Checks cover empty frames, isolated pixels, timing and off-canvas cels. Use `analyze_frames` for comparisons across frames.
- The final text block contains `result`, `editApplied`, `feedback` and any save or recovery information. If `feedback.ok` is false, **do not repeat the edit**. Keep successful outputs, including any new preview ID. Read `feedback.error` and `feedback.errors` keyed by failed output or shared `capture`. Inspect missing results separately. Invalid request shapes fail before editing. A failed batch step rolls back the transaction.
- Omitting `feedback` preserves the original response. Batch still saves by default. With `save:false`, feedback shows the temporary canvas before it disappears. Live and Session still require explicit saves.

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

- `apply_batch` runs 1–64 steps on a single canvas. See the 27 allowed step IDs in [tools.json](../tools.json). The server validates the steps first and runs them in one transaction. A failure rolls back the batch. Live editing supports a single undo or redo for the whole batch. Batch mode saves once on success. Steps cannot override the target sprite, backend, or save behavior, or copy from a different document. Run scripts and exports separately.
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
