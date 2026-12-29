---
name: aseprite-workspace
description: Manage Aseprite documents, connect a live editor, protect unsaved changes, and compare or restore native snapshots.
---

# Choose the document and save boundary

Use the Aseprite MCP server. Call `status` to check the executable, bridge and extension. For unsaved work require `backend="live"` and a connected editor. Use `list_sprites` and target the open sprite ID so a similarly named file cannot receive the edit. If disconnected, preserve the window and reconnect. Use `launch_aseprite` or `install_extension` only when startup or installation is intended.

For disk work choose `backend="batch"` with an explicit path. Edits normally save immediately. A batch call has its own editor process, so selections and undo history do not carry across calls. Check `get_sprite_info` before changing an unfamiliar document.

- For a reversible checkpoint use `snapshot` with a fresh native path. Compare it against the same document after changes. A comparison can miss hidden-layer edits.
- Restore to a new `out` path without a `sprite` argument. Open the result with `open_sprite` if requested. Use `save_sprite` with `copy=true` to keep the original document name.
- Only undo known live edits with `undo_redo`. Check the document after a timeout before retrying. Keep unrelated tabs and unsaved work open.

Example for a disk document in a fresh directory

```jsonl
{"name":"snapshot","arguments":{"backend":"batch","sprite":"demo.aseprite","action":"create","file":"before.aseprite"}}
{"name":"snapshot","arguments":{"backend":"batch","sprite":"demo.aseprite","action":"compare","file":"before.aseprite"}}
{"name":"snapshot","arguments":{"backend":"batch","action":"restore","file":"before.aseprite","out":"recovered.aseprite"}}
```
