# Make a pixel animation with an AI agent

Use a native sprite as the editable master, review the motion one frame at a time and deliver a GIF. Moonrun is a 24-frame example with an 80 ms hold on each frame.

## Start with a reference

Download the source above into an empty directory. Drag the slider to compare the fox’s paws at contact and in flight. The playback shows a full cycle in 1.92 seconds. Ask the agent to check the tag and frame durations with `inspect_sprite` before changing timing.

## Try a timing variation

> Work on a copy in Session. Open moonrun.aseprite and set frame 1 to 160 ms with edit_frames.set_duration. Check the total duration, preview the loop, then save as slow-start.aseprite. Preserve the original.

One extra 80 ms hold brings the cycle to **2,000 ms**. Decide whether the pause adds emphasis or makes the loop hitch. If you prefer the original, export directly from the original file.

## Export the original GIF

Send this as the parameters of `tools/call`. Use a fresh filename each time.

```json
{"name":"export_assets","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"gif","tag":"moonrun","scale":4,"file":"moonrun.gif"}}}
```

Expect a **768 × 216** GIF. Compare it to the [reference GIF](/aseprite-mcp-rs/assets/moonrun.gif). GIF timing uses 10 ms increments and supports only binary transparency. Keep the layered source for later edits. For a blank canvas, follow the [two-frame example](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/examples.md#draw-and-read-a-pixel).
