---
name: aseprite-palette
description: Extract, organize or remap Aseprite colors and palettes, including indexed sprites, ramps and selective recoloring.
---

# Choose between palette edits and pixel edits

Use Aseprite MCP. Read `get_sprite_info` and `get_palette` for the target live ID or file. Inspect the color mode and transparency before choosing a mapping. Palette indices start at 0.

- Use `extract_palette` on a reference frame for visible colors in frequency order. It ignores transparent pixels. Its `colors` array can seed `set_palette`, but frequency order may differ from existing indexed artwork.
- For palette structure use `palette_edit`. Keep pixel remapping enabled when sorting indexed entries to preserve appearance. Editing a shared palette entry can affect many frames.
- For artwork use `palette_remap`. Supply indices in indexed mode and hex colors in RGB or grayscale. Simultaneous mappings can swap colors. Set `layer` and either `frames` or `tag` for a limited edit. Avoid fully transparent source colors.
- Check the palette and compare rendered samples from affected and untouched frames. In batch mode edits save to the file by default.

Example for an RGB sprite with orange pixels on frame 1

```jsonl
{"name":"extract_palette","arguments":{"backend":"batch","sprite":"demo.aseprite","frame":1,"limit":8}}
{"name":"palette_remap","arguments":{"backend":"batch","sprite":"demo.aseprite","layer":"ink","frames":[1],"mapping":[{"from":"#ff3300","to":"#0088ff"}]}}
{"name":"extract_palette","arguments":{"backend":"batch","sprite":"demo.aseprite","frame":1,"limit":8}}
```
