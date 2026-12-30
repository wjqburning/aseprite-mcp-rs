# Batch, Session or Live?

Choose Batch for one file operation, Session for repeated edits on one headless canvas and Live for an open Aseprite tab. The default auto mode prefers Live and falls back to Batch.

## What each call targets

| Backend | Pass as `sprite` | What persists |
| --- | --- | --- |
| `batch` | File path | File edits save by default. The editor exits after each call. |
| `session` | Returned handle | One canvas per connection, including selections and undo history. Save explicitly. |
| `live` | Open document ID | Changes in the GUI, including unsaved edits. Save explicitly. |

Set the backend on every call when the destination matters. A Batch preview reads the version on disk. If a person has painted over it in the GUI, those strokes may only be visible in Live.

## Review unsaved artwork

1. Connect the [Live bridge](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/guide.md#batch-and-live-editing) and confirm `get_status.live.connected` is true. Only one server can listen on a given bridge port.
2. Call `inspect_editor` with `backend=live` and `operation.kind=sprites`. Match the requested file, then use its ID to preview the open document.
3. Ask before editing. For risky changes, take a native snapshot to a new file. Save explicitly when the result is approved.

## Avoid losing an edit

Never replay a timed-out write blindly. Inspect the destination first. A Session handle belongs to one connection. After closing the document the handle expires, and an empty worker exits after five idle minutes. If a file changes on disk, reopen it or save to a new path. [Compare preview times](../benchmark/).
