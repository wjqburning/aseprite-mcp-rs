---
name: aseprite-export
description: Export Aseprite art to PNG, GIF, generic sprite sheets or Unreal Engine Paper2D atlases with pivots and event metadata.
---

# Deliver the right files

In grouped calls, put the short `kind` and its fields inside `operation`. Use Aseprite MCP. Check the source dimensions, frame range, tag direction and destination. Target a live sprite ID, a session handle or a batch path. Use `backend="session"` to export the current headless draft. Exporting does not save the editable canvas. Confirm the output directory exists and avoid unrelated file collisions.

- Use `export_assets` (`kind=image`) for rendered frames. Use `export_assets` (`kind=sheet`) with `textureFilename` and optionally `dataFilename` for custom layouts and JSON. Check trim and padding against the consuming engine.
- Use `export_assets` (`kind=gif`) with a new `.gif` path for a looping preview. Compare source and encoded durations. GIF uses 10 ms timing, binary transparency and a limited palette.
- Save a reviewed `analyze_frames` (`kind=derive_style`) profile with `export_assets` (`kind=style`) to a fresh JSON `file`. Preview selected fixes with `preview` (`kind=style`). Keep default repair unless the artist explicitly requests normalization of compliant details. Review the mask, `remainingIssues`, `newViolations` and `worsenedViolations`. When `canExport` is true, use `export_assets` (`kind=correct_style`) on the same backend and sprite with identical file, frame, fixes, strategy and sequence settings. Pass the returned `previewId` and a fresh PNG `out`. Review again after any change. Check the flattened full-resolution frame even if the preview was reduced.
- For Paper2D use `export_paper2d` with a new PNG path and an unused matching `.paper2dsprites` path. Choose a fixed pixel `pivot` or a named `pivotAnchor` present in every exported frame. Omitting both centers the pivot. The descriptor stores normalized pivots.
- Check the sheet dimensions, cell count, clips and events. Source frames start at 1 and sheet cells at 0. Keep both files together and import the descriptor in Unreal Editor. The game consumes clip timing and events separately. Report actual output paths.

Example for a 16 × 16 sprite with three frames

```jsonl
{"name":"export_assets","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"gif","frames":[1,2,3],"file":"demo.gif"}}}
{"name":"export_paper2d","arguments":{"backend":"batch","sprite":"demo.aseprite","file":"demo.png","columns":3,"pivot":{"x":8,"y":14}}}
```
