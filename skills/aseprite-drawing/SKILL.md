---
name: aseprite-drawing
description: Draw or edit Aseprite pixel art, shapes, text, selections and outlines on specific layers and frames.
---

# Edit pixels on the intended cel

Use `get_sprite_info` on the target in Aseprite MCP. Specify the live sprite ID for unsaved work or a batch file path for disk edits. Confirm the canvas dimensions, editable layer and frame. Layers and frames start at 1. Pixel coordinates start at (0, 0) in the top left. Check `get_cels` for linked images before editing one frame. Unlink only when the requested change should be independent.

- Use `draw_pixels` for exact samples or a legend and rows for a block. Use `draw_shapes` for lines and geometry, `draw_text` for lettering, and `generate_outline` for an edge on one layer. Limit the frame range explicitly when outlining a single pose.
- Use `select` and `selection_edit` in a live session for a persistent selection. For a file-based transform supply `rect` to `transform_selection`. Pixels outside the canvas are clipped.
- Group supported edits in `batch_operations` for one transaction. Put the target and backend on the outer request. Inspect the rendered result with `render_preview` and verify small areas using `get_pixels` on the edited layer.

Example for frame 1 of a writable RGB sprite with layer `ink`

```jsonl
{"name":"batch_operations","arguments":{"backend":"batch","sprite":"demo.aseprite","operations":[{"tool":"draw_pixels","args":{"layer":"ink","frame":1,"pixels":[{"x":2,"y":5,"color":"#ff3300"}]}},{"tool":"generate_outline","args":{"layer":"ink","frames":[1],"color":"#222222","connectivity":4}}]}}
{"name":"get_pixels","arguments":{"backend":"batch","sprite":"demo.aseprite","layer":"ink","frame":1,"format":"hex","rect":{"x":2,"y":5,"width":1,"height":1}}}
```
