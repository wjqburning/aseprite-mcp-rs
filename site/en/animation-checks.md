# Detect sprite animation errors

Use analyze_frames to flag timing and loop issues, then inspect the actual frames. A large pixel difference can be normal motion. A clean report can still miss a distracting pose.

## Reproduce the Moonrun check

Download the source above. Send each line as a separate `tools/call` request's parameters. Both calls read the file without saving it.

```jsonl
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"validate","tag":"moonrun","loop":true}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"compare","from":24,"to":1}}}
```

| Measured in v0.9.0 | Result |
| --- | --- |
| Frames and duration | 24 frames · 1,920 ms |
| Validation | 0 reported issues |
| Frame 24 → 1 | 1,847 recolored pixels · 0 added · 0 removed |

## Interpret the transition

Move the slider from frame 24 back to 1. Follow the fox separately from the scrolling forest. The comparison uses the whole composited image, so moving scenery contributes to the count. Compare the transition with 23 → 24 before changing a pose.

## Check a planted foot

For your own walk cycle, place an anchor named `foot` with `edit_animation_tracks` on each contact frame. Use `kind=validate` with `anchor="foot"`, the contact frames and `maxAnchorDrift=1` for a one-pixel tolerance. Drift is measured from the first available anchor. Check for missing points first and exclude the airborne phase. Moonrun has no authored foot anchors.
