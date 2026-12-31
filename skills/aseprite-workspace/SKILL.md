---
name: aseprite-workspace
description: Manage Aseprite documents, connect a live editor, protect unsaved changes, and compare or restore native snapshots.
---

# Choose the document and save boundary

In grouped calls, put the short `kind` and its fields inside `operation`. Use the Aseprite MCP server. Call `get_status` to check the executable, bridge and extension. For work in a GUI tab require `backend="live"` and a connected editor. Use `inspect_editor` (`kind=sprites`) and target the open sprite ID so a similarly named file cannot receive the edit. If disconnected, preserve the window and reconnect. Use `prepare_editor` with `kind=launch` or `kind=install_bridge` only when startup or installation is intended.

For iterative headless edits, call `open_sprite` or `create_sprite` (blank) with `backend="session"`. Keep the same MCP connection. Use the returned `handle` as `sprite` and pass `backend="session"` on every call. Only one document can be open. Save explicitly with `save_sprite`, then `close_sprite`. Confirm before discarding. On an expired handle, inspect `get_status.session.recoveryFiles` and restore the intended draft to a fresh path. Opening a file again cannot restore a selection or undo history.

For disk work choose `backend="batch"` with an explicit path. Edits normally save immediately. A batch call has its own editor process, so selections and undo history do not carry across calls. Check `inspect_sprite` (`kind=info`) before changing an unfamiliar document.

- Prefer fresh destinations. Only pass top-level `overwrite=true` to `create_sprite` or `save_sprite` with explicit intent to replace other files. Never write to the recovery directory. A `recoveryWarning` or `resultOmitted` means the operation already ran. Inspect the canvas and `get_status.session` before continuing.
- For a reversible checkpoint use `manage_snapshots` with a fresh native path. Compare it against the same document with `inspect_metadata` (`kind=snapshot_diff`, `action=compare`). In both comparison and review, check layerChanges including hidden cels, paletteChanged, metadataChanged and limitations even if changedFrames is empty. Check celsChanged for stored pixels including transparent RGB. Check changedFields for layer attributes. Inspect omittedFields and truncated entries separately.
- Restore to a new `out` path without a `sprite` argument. Open the result with `open_sprite` if requested. Use `save_sprite` with `copy=true` to keep the original document name.
- Only undo known live or session edits with `undo_redo`. Check the document after a timeout before retrying. Keep unrelated tabs and unsaved work open.

Example for a disk document in a fresh directory

```jsonl
{"name":"manage_snapshots","arguments":{"backend":"batch","sprite":"demo.aseprite","action":"create","file":"before.aseprite"}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"demo.aseprite","operation":{"kind":"snapshot_diff","action":"compare","file":"before.aseprite"}}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"restore","file":"before.aseprite","out":"recovered.aseprite"}}
```

For review before replacing an original, open a saved native file with backend=session and draft=true. Preview changes, then inspect_metadata with kind=snapshot_diff and action=review, omitting file. Show the path, preview, changes and limitations of visible-frame comparison. Wait for the user's explicit agreement to replace this version. Only then call save_sprite on that handle with the latest reviewId and no file, overwrite or copy. It writes immediately. After a change or failed write, review again. After disconnection, check disk and recovery files first. When get_status.session.saveConflict is true, inspect conflictFiles and keep recovery. Offer Save As to a fresh native path or explicit discard. Do not retry review or writeback. Never bypass review with another backend.
