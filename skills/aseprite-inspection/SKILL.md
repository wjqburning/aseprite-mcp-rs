---
name: aseprite-inspection
description: Review Aseprite sprites and animations for pixel differences, foot sliding, loop seams, timing, clipping and anchor drift without editing them.
---

# Inspect before suggesting fixes

In grouped calls, put the short `kind` and its fields inside `operation`. Use Aseprite MCP read-only calls. Target an open sprite ID with `backend="live"` for a GUI tab, the handle with `backend="session"` for a headless draft or an existing file with `backend="batch"`. Use `inspect_sprite` (`kind=info`) to identify frame numbers, tags and playback direction. Limit the check to the requested range.

- Run `analyze_frames` (`kind=validate`) on the tag or ordered frames. Set `loop=false` for a one-shot. Separate timing and clipping issues from intentional holds or isolated highlights.
- For foot sliding, list `inspect_metadata` (`kind=anchors`) points first. Check the named foot only over planted frames. `maxAnchorDrift` is measured from the first available point. A missing anchor or moving silhouette alone cannot establish sliding.
- Compare suspicious pairs with `analyze_frames` (`kind=compare`). Green shows additions, red removals, gold changes in color or alpha. Use `analyze_frames` (`kind=stats`) for coverage, bounds and centroid. Check the loop boundary in playback order.
- Review `preview` (`kind=gif`) without a file argument to avoid writing output. Report frame numbers, measured differences and uncertain findings separately. Use source timings for diagnosis because GIF timing is rounded.
- Use `analyze_frames` with `kind=derive_style` on representative reference frames. Review the proposed palette, rim and aspect range with the artist. Apply a saved JSON profile using `kind=style`. A passing report covers only the listed rules.
- For a visual style review use `analyze_frames` with `kind=compare_style`, a saved `reference` path, `referenceFrame` and target `frame`. Inspect all three panels at pixel scale. Compare proportions, outline continuity and thickness, light direction and shadow clusters. Tie findings to visible regions. Distinguish pose or placement changes from style deviations. Give one concrete correction per material mismatch. If unable to see the PNG, report the measurements and leave visual judgment open.
- Numbered stills are separate by default. Use `sequence=true` or `referenceSequence=true` only for intentional sequences. When `sampleStep` exceeds 1, the image combines pixels. Inspect fine details separately at full resolution.
- Use `preview` with `kind=style`, a profile `file`, `frame` and explicit `fixes`. Compare original, proposal and mask, especially eyes, thin details and intentional single pixels. Check `remainingIssues`, `newViolations`, `worsenedViolations` and `canExport`. Retain the matching `previewId` and settings. Use `strategy=normalize` only when the artist requests full normalization.

Example for three frames

```jsonl
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"validate","frames":[1,2,3],"loop":false}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"compare","from":1,"to":3,"scale":2}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"stats","frame":1}}}
```

Use full PNGs for visual inspection. Only a client that reconstructs RGBA patches should request delta=start with an explicit sprite and frame. Keep the returned delta.id and matching pixels together. Replace the patch including transparent bytes, advance the ID even on unchanged, and request a new full preview if the base is lost.
