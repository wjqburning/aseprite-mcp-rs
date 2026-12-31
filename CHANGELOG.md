# Changelog

## [0.11.0](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.11.0)

- Derive a style profile from approved frames, check candidates against it and compare a sprite with a reference image. Preview palette, outline and isolated-pixel fixes. Export requires the matching `previewId` and writes a new flattened PNG. Default repair blocks new or worsened violations.
- Downsample reference images into a chosen palette on a transparent RGB layer, with optional border background removal.
- Detect foot sliding and preview timing repairs. Mirror missing directions from tagged animations and propagate local fixes to matching pixels using named anchors. Preserve indexed colors, frame timing, tags and event data when editing animations.
- Export a fresh asset directory with a manifest, sprites and clips for Godot 4, Unity 6 or a custom importer. Unity packs include an editor importer. Existing Paper2D export remains available.
- Guard Live operations with document and context revisions. Track writes by `requestId` and cancel queued work. Check the result of a running write before retrying it.
- Resolve directory aliases even when several parent directories are missing, so recovery paths and moved documents stay protected.
- Select tool groups with `--tools`. The default still exposes all 42 tool names and six skills. The Live bridge remains at 0.2.0.
- Automate Homebrew and MCP Registry updates from verified GitHub release assets.

## [0.10.0](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.10.0)

- Request a PNG preview, pixel statistics and validation results with a single edit or batch. These optional results use the same post-edit frame across Batch, Session and Live.
- Reuse a previous preview to request a smaller PNG patch. Clients can still request a full frame at any time.
- Open a native file as a Session draft, review the changes and use a single-use `reviewId` to save back to the original. A changed draft requires a fresh review. A disk conflict preserves the recovery copy.
- Strengthened Live save conflict checks, reset stale previews when documents change and enforced the timeout for Live dialogs.
- Added a cross-platform MCPB build and checks for the Cargo package, including a temporary installation. Aseprite remains a separate dependency.
- Published bilingual guides and reproducible benchmarks covering all three backends. Kept all 42 tool names, six skills and Bridge 0.2.0 compatibility.

## [0.9.0](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.9.0)

- Added opt-in `backend=session` for 29 tools. Keep a headless Aseprite canvas, selection and undo history across calls. Save explicitly. `auto` still selects Live or Batch.
- Added native recovery drafts, stale handle checks, disk conflict detection and protection for open documents. Creating or saving over an unrelated file now requires `overwrite=true`.
- Fixed a Unix directory lock that could outlive a write during concurrent process launches.
- Added a [reproducible preview benchmark](docs/benchmark.md) and a two-client stress test.
- Retained all 42 tool names and Bridge 0.2.0 compatibility. Updated the six bundled skills for Session.

## [0.8.0](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.8.0)

- Added a native Windows x64 server, private bridge permissions and verified ZIP packaging. Routine CI runs on Linux and Windows. Manual and release builds also test both Mac architectures.
- Added native package builds and protocol checks for Apple Silicon, Intel Macs and Linux x86-64. Published releases can receive verified archives and SHA-256 checksums.
- Added client setup examples, a sample animation and contribution guidelines.
- Isolated batch test profiles and clarified the lifetime of application preferences.
- Kept the 42 tool names, six skills and Bridge 0.2.0 unchanged.

## [0.7.9](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.7.9)

- Limited the wait for Aseprite to exit after publishing a script response.
- Added shorter default timeouts for empty CLI calls, `--help` and `--version`.
- Kept 42 tool names, six skills and compatibility with Bridge 0.2.0.

## [0.7.8](https://github.com/wjqburning/aseprite-mcp-rs/releases/tag/v0.7.8)

- Strengthened document identity checks, scoped edits and export protection.
- Preserved open tabs during exports and copying between documents.

See [the migration table](MIGRATION.md) for tool names used before 0.7.
