---
name: aseprite-animation
description: Build or edit Aseprite animations, frame timing, tweens, mirrored tags, attachment points and frame events.
---

# Edit the timeline

In grouped calls, put the short `kind` and its fields inside `operation`. Use Aseprite MCP with a live sprite ID, a session handle or a disk path. Call `inspect_sprite` with `kind=info` and `kind=cels`. Read existing points and events with `inspect_metadata` (`kind=anchors` or `kind=events`, `action=list`) before rearranging frames. Frame numbers are one-based. Set durations in milliseconds.

- Ensure both keyframes exist on the target layer. Use `edit_frames` (`kind=add`) for missing slots. `edit_animation` (`kind=tween`) transforms the first key's artwork toward the last key's position and opacity. Preserve occupied intermediate cels unless replacement was requested.
- Use `edit_tags_and_slices` (`kind=add_tag`) for a playback range. Give `edit_animation` (`kind=mirror`) both `tag` and a fresh `newTag` to append the opposite direction. Omitting `newTag` mirrors in place. Anchor positions mirror with the artwork, but event payload text stays the same. Check directional labels.
- Use `edit_animation_tracks` with `kind=anchors` or `kind=events` and `action=set` to record anchors in canvas pixels and events by name and source frame. A repeated event key replaces its payload. List both tracks again after edits and use `preview` (`kind=gif`) to check playback and timing. Keep live work unsaved unless saving was requested.

Example with keys at frames 1 and 3 and an empty frame 2

```jsonl
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"demo.aseprite","operations":[{"tool":"edit_animation.tween","args":{"layer":"ink","from":1,"to":3}},{"tool":"edit_tags_and_slices.add_tag","args":{"name":"walk","from":1,"to":3}},{"tool":"edit_animation_tracks.events","args":{"action":"set","name":"step","events":[{"frame":1,"payload":"left"}]}}]}}
{"name":"preview","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"gif","tag":"walk","scale":2}}}
```
