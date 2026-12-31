---
name: aseprite-drawing
description: Draw or edit Aseprite pixel art, shapes, text, selections and outlines on specific layers and frames.
---

# Edit pixels on the intended cel

In grouped calls, put the short `kind` and its fields inside `operation`. Use `inspect_sprite` (`kind=info`) on the target in Aseprite MCP. For a headless draft pass `backend="session"` and the handle as `sprite`. Use a live ID for a GUI tab or a batch path for disk edits. Confirm the canvas dimensions, editable layer and frame. Layers and frames start at 1. Pixel coordinates start at (0, 0) in the top left. Check `inspect_sprite` (`kind=cels`) for linked images before editing one frame. Unlink only when the requested change should be independent.

- Use `draw` with `kind=pixels` for exact samples or a legend and rows for a block. Choose `kind=shapes` for geometry and `kind=text` for lettering. Use `edit_colors` (`kind=outline`) for an edge on one layer. Limit the frame range explicitly when outlining a single pose.
- Use `set_selection` and `edit_selection` (`kind=modify`) in live or session mode for a persistent selection. For a file-based transform supply `rect` to `edit_selection` (`kind=transform`). Pixels outside the canvas are clipped.
- Group supported edits in `apply_batch` for one transaction. Put the qualified ID (e.g. `draw.pixels`) in `tool` and the fields in `args`. Put the target and backend on the outer request.
- Where supported, add top-level `"feedback":{"frame":1}` for the final composite PNG, pixel stats and single-frame checks. Limit `include` to what you need. If `feedback.ok` is false, the edit already ran. Keep successful results and any new preview ID. Check `feedback.errors` and read missing results separately. Never replay the edit. Verify individual layer pixels with `inspect_sprite` (`kind=pixels`).

Example for frame 1 of a writable RGB sprite with layer `ink`

```jsonl
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"demo.aseprite","feedback":{"frame":1,"include":["preview","stats"]},"operations":[{"tool":"draw.pixels","args":{"layer":"ink","frame":1,"pixels":[{"x":2,"y":5,"color":"#ff3300"}]}},{"tool":"edit_colors.outline","args":{"layer":"ink","frames":[1],"color":"#222222","connectivity":4}}]}}
{"name":"inspect_sprite","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"pixels","layer":"ink","frame":1,"format":"hex","rect":{"x":2,"y":5,"width":1,"height":1}}}}
```
