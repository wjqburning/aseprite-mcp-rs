---
name: aseprite-export
description: Export Aseprite art to PNG, GIF, generic sprite sheets or Unreal Engine Paper2D atlases with pivots and event metadata.
---

# Deliver the right files

Use Aseprite MCP. Check the source dimensions, frame range, tag direction and destination. Target a connected live sprite ID for unsaved edits or a disk path for batch work. Confirm the output directory exists and avoid unrelated file collisions.

- Use `export` for rendered frames. Use `export_sprite_sheet` with `textureFilename` and optionally `dataFilename` for custom layouts and JSON. Check trim and padding against the consuming engine.
- Use `preview_animation` with a new `.gif` path for a looping preview. Compare source and encoded durations. GIF uses 10 ms timing, binary transparency and a limited palette.
- For Paper2D use `export_unreal` with a new PNG path and an unused matching `.paper2dsprites` path. Choose a fixed pixel `pivot` or a named `pivotAnchor` present in every exported frame. Omitting both centers the pivot. The descriptor stores normalized pivots.
- Check the sheet dimensions, cell count, clips and events. Source frames start at 1 and sheet cells at 0. Keep both files together and import the descriptor in Unreal Editor. The game consumes clip timing and events separately. Report actual output paths.

Example for a 16 × 16 sprite with three frames

```jsonl
{"name":"preview_animation","arguments":{"backend":"batch","sprite":"demo.aseprite","frames":[1,2,3],"file":"demo.gif"}}
{"name":"export_unreal","arguments":{"backend":"batch","sprite":"demo.aseprite","file":"demo.png","columns":3,"pivot":{"x":8,"y":14}}}
```
