# Aseprite MCP servers compared

Four servers changed the timing of the same 24-frame animation and exported matching pixels. The bigger choice is how to keep a canvas open, group edits and recover a previous state.

## Workflow evidence

Checked on **2026-12-31** by wjqburning, author of Aseprite MCP RS. **Test** means we ran this operation on Moonrun. **Doc** means the linked revision describes it. **Unknown** means we did not establish support. The comparison used headless file operations. GUI setup and persistent sessions were outside this shared test.

[Aseprite MCP RS `394cdb0`](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md) · [asugan `de3554d`](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) · [Dizzd `21bfadb`](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md) · [shin2344234 `496235e`](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md)

| Workflow | Aseprite MCP RS | asugan | Dizzd | shin2344234 |
| --- | --- | --- | --- | --- |
| Headless file edit | [Test · Batch](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#batch-and-live-editing) | [Test · File](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) | [Test · CLI](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#architecture) | [Test · Batch](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#batch-and-live-mode) |
| Persistent headless canvas | [Doc · Session](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#headless-session) | Unknown | Unknown | Unknown |
| Live editing | [Doc · Live](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#batch-and-live-editing) | Unknown | [Doc · Optional plugin](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#websocket-plugin-optional) | [Doc · Bridge](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#batch-and-live-mode) |
| Two edits in one call | [Test · apply_batch](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [Test · batch_operations](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#batches-and-snapshots) | Unknown | Unknown |
| Animation check | [Test · Frame diff](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [Test · Loop seam](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#quality-checks) | [Test · Timing & tag](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#features) | [Test · Timing & tag](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#what-the-tools-cover) |
| Checkpoint restore | [Test · New file](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#animation-editing-and-snapshots) | [Test · In place](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#batches-and-snapshots) | Unknown | Unknown |
| GIF export | [Test · export_assets](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [Test · export_animation](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#export-and-preview) | [Test · export_sprite](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#features) | [Test · export](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#what-the-tools-cover) |

## One edit, four servers

1. Copy [Moonrun](/aseprite-mcp-rs/assets/moonrun.aseprite) into a new directory. Read all frame durations and the `moonrun` tag. The first and last frames each last 80 ms.
2. Change frame 1 to 160 ms. Read again, exit the MCP process and start a fresh one against the same copy. Verify that the edit survived on disk.
3. Export a GIF at native size. Decode all frames and compare them in order with the [reference atlas](/aseprite-mcp-rs/assets/moonrun.png). Check timing, the native file after export and the original bytes.

All four servers passed **three runs each**. The reopened tag still covered frames 1–24. Each GIF contained 24 matching 192 × 54 RGBA frames with durations of 160 ms followed by 23 × 80 ms, or **2,000 ms** in total. The encoded files had two different hashes. Their decoded pixels and timing agreed. The test checks the tag in the native file. It makes no claim about preserving engine metadata in a GIF.

## Where workflows differ

Aseprite MCP RS and asugan both measured **1,847 changed pixels** from frame 24 to frame 1. On the edited copy, we saved a checkpoint and changed both endpoint durations to 120 ms in a single call. Both restored the 160/80 ms values. Aseprite MCP RS restored to a fresh file. asugan restored over the test copy. The other two servers did not undergo these extra checks.

For a file-to-GIF job, all four passed this example. If you need interactive feedback between calls, see the separate [Batch, Session and Live measurements](../benchmark/) for Aseprite MCP RS. This comparison does not rank server speed. The Node.js project by shin2344234 inspired Aseprite MCP RS.

## Reproduce or correct a result

Apple M5 Pro, macOS 27.3.1, Aseprite `1.3.18.7-dirty-dev`, Rust 1.99.1 release builds, Node.js 24.21.0, Python 3.12.13 and Pillow 12.2.0. Each server used stdio, an isolated profile and a fresh copy on a RAM disk. Aseprite MCP RS was tested from the unreleased commit above.

[Results and tool names](/aseprite-mcp-rs/assets/moonrun-comparison.json) · [Build instructions](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/site/README.md) · [Test script](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/tests/compare_servers.py)

[Suggest a correction](https://github.com/wjqburning/aseprite-mcp-rs/issues/new). Include the server revision, Aseprite version, tool arguments and a minimal example.
