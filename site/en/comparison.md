# Aseprite MCP servers compared

Choose a server by how you edit. A multi-step batch, a persistent headless canvas and an open GUI document have different save boundaries. Tool counts alone hide these differences.

## Four documented workflows

This comparison is maintained by wjqburning, author of Aseprite MCP RS. Links point to the versions reviewed. An unlisted feature may still exist. No cross-project speed test was performed.

| Project | Runtime | Workflow to evaluate |
| --- | --- | --- |
| [wjqburning/aseprite-mcp-rs v0.9.0](https://github.com/wjqburning/aseprite-mcp-rs/tree/v0.9.0) | Rust | Keep a headless canvas across calls, edit a GUI tab or run a file job. Includes recovery drafts and Paper2D descriptors. |
| [asugan/aseprite-mcp-rust](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) | Rust | Group edits with `batch_operations` and review motion using onion skins and contact sheets. |
| [Dizzd/aseprite_mcp](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md) | Rust | Invoke Aseprite in batch mode with Lua. Work with individual layer, frame, slice and sheet tools. |
| [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md) | Node.js | Run via npx and work on files or in a connected Live window. This project inspired Aseprite MCP RS. |

## Try the same task in each server

1. Use a fresh copy of [Moonrun](/aseprite-mcp-rs/assets/moonrun.aseprite). Read frames 1 and 24, then compare the output and original file.
2. Change one frame duration. In the next call, check whether the edit is on disk or in memory, and whether it can be undone.
3. Export the animation. Check the format, tag timing and whether pivots or events survive the handoff to your engine.

For repeated headless previews, see the [Batch and Session benchmark](../benchmark/) within Aseprite MCP RS. For other servers, follow their own instructions and measure on the same machine.
