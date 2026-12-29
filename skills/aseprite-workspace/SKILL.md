---
name: aseprite-workspace
description: Manage Aseprite documents, connect a live editor, protect unsaved changes, and compare or restore native snapshots.
---

# Choose the document and save boundary

In grouped calls, put the short `kind` and its fields inside `operation`. Use the Aseprite MCP server. Call `get_status` to check the executable, bridge and extension. For unsaved work require `backend="live"` and a connected editor. Use `inspect_editor` (`kind=sprites`) and target the open sprite ID so a similarly named file cannot receive the edit. If disconnected, preserve the window and reconnect. Use `prepare_editor` with `kind=launch` or `kind=install_bridge` only when startup or installation is intended.

For disk work choose `backend="batch"` with an explicit path. Edits normally save immediately. A batch call has its own editor process, so selections and undo history do not carry across calls. Check `inspect_sprite` (`kind=info`) before changing an unfamiliar document.

- For a reversible checkpoint use `manage_snapshots` with a fresh native path. Compare it against the same document with `inspect_metadata` (`kind=snapshot_diff`, `action=compare`). A comparison can miss hidden-layer edits.
- Restore to a new `out` path without a `sprite` argument. Open the result with `open_sprite` if requested. Use `save_sprite` with `copy=true` to keep the original document name.
- Only undo known live edits with `undo_redo`. Check the document after a timeout before retrying. Keep unrelated tabs and unsaved work open.

Example for a disk document in a fresh directory

```jsonl
{"name":"manage_snapshots","arguments":{"backend":"batch","sprite":"demo.aseprite","action":"create","file":"before.aseprite"}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"snapshot_diff","action":"compare","file":"before.aseprite"}}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"restore","file":"before.aseprite","out":"recovered.aseprite"}}
```
