---
name: aseprite-inspection
description: Review Aseprite sprites and animations for pixel differences, foot sliding, loop seams, timing, clipping and anchor drift without editing them.
---

# Inspect before suggesting fixes

Use Aseprite MCP read-only calls. Target an open sprite ID with `backend="live"` for unsaved work or an existing file with `backend="batch"`. Use `get_sprite_info` to identify frame numbers, tags and playback direction. Limit the check to the requested range.

- Run `validate_animation` on the tag or ordered frames. Set `loop=false` for a one-shot. Separate timing and clipping issues from intentional holds or isolated highlights.
- For foot sliding, list `manage_anchors` points first. Check the named foot only over planted frames. `maxAnchorDrift` is measured from the first available point. A missing anchor or moving silhouette alone cannot establish sliding.
- Compare suspicious pairs with `compare_frames`. Green shows additions, red removals, gold changes in color or alpha. Use `analyze_sprite` for coverage, bounds and centroid. Check the loop boundary in playback order.
- Review `preview_animation` without a file argument to avoid writing output. Report frame numbers, measured differences and uncertain findings separately. Use source timings for diagnosis because GIF timing is rounded.

Example for three frames

```jsonl
{"name":"validate_animation","arguments":{"backend":"batch","sprite":"demo.aseprite","frames":[1,2,3],"loop":false}}
{"name":"compare_frames","arguments":{"backend":"batch","sprite":"demo.aseprite","from":1,"to":3,"scale":2}}
{"name":"analyze_sprite","arguments":{"backend":"batch","sprite":"demo.aseprite","frame":1}}
```
