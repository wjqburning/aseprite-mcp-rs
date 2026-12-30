# Export Aseprite sprites to Unreal Paper2D

Aseprite MCP RS exports a PNG atlas and a matching .paper2dsprites descriptor. Keep both files together and import the descriptor in Unreal Editor to create sprites.

## Try the sample pair

Download [moonrun.png](/aseprite-mcp-rs/assets/moonrun.png) and [moonrun.paper2dsprites](/aseprite-mcp-rs/assets/moonrun.paper2dsprites). Save both under those exact names. The player above reads the same atlas. To create your own pair, use an empty directory with the source sprite and pass these parameters to `tools/call`.

```json
{"name":"export_paper2d","arguments":{"backend":"batch","sprite":"moonrun.aseprite","file":"moonrun.png","columns":4}}
```

The output folder must exist. Both filenames must be unused. Each 192 × 54 cell includes the full canvas, so four columns and six rows produce **768 × 324** pixels.

## Check alignment and playback

- Cell 0 is source frame 1. Cell 4 starts the second row at (0, 54). The default centered pivot is stored as (0.5, 0.5).
- For a character, choose `pivot` in canvas pixels or `pivotAnchor` for a named point present in every exported frame. A missing anchor cancels the export.
- The `moonrun` clip runs forward for 1,920 ms. Use `frames[clip.cells[j]].events` at playback step `j`. This sample has no events.

## What needs game code?

Prepare the Flipbook and Anim Notifies in your project. The standard importer does not wire the extra clip and event fields to gameplay. See the [event example](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/examples.md#animation-events-and-unreal-engine-export).
