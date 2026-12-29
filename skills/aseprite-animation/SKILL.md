---
name: aseprite-animation
description: Build or edit Aseprite animations, frame timing, tweens, mirrored tags, attachment points and frame events.
---

# Edit the timeline

Use Aseprite MCP with an explicit live sprite ID or disk path. Inspect `get_sprite_info` and `get_cels`. Read existing points and events with `manage_anchors` and `animation_events` before rearranging frames. Frame numbers are one-based. Set durations in milliseconds.

- Ensure both keyframes exist on the target layer. Use `add_frames` for missing slots. `tween_frames` transforms the first key's artwork toward the last key's position and opacity. Preserve occupied intermediate cels unless replacement was requested.
- Use `add_tag` for a playback range. Give `mirror_animation` both `tag` and a fresh `newTag` to append the opposite direction. Omitting `newTag` mirrors in place. Anchor positions mirror with the artwork, but event payload text stays the same. Check directional labels.
- Set anchors in canvas pixels and events by name and source frame. A repeated event key replaces its payload. List both tracks again after edits and use `preview_animation` to check playback and timing. Keep live work unsaved unless saving was requested.

Example with keys at frames 1 and 3 and an empty frame 2

```jsonl
{"name":"batch_operations","arguments":{"backend":"batch","sprite":"demo.aseprite","operations":[{"tool":"tween_frames","args":{"layer":"ink","from":1,"to":3}},{"tool":"add_tag","args":{"name":"walk","from":1,"to":3}},{"tool":"animation_events","args":{"action":"set","name":"step","events":[{"frame":1,"payload":"left"}]}}]}}
{"name":"preview_animation","arguments":{"backend":"batch","sprite":"demo.aseprite","tag":"walk","scale":2}}
```
