# Aseprite MCP RS performance | Batch, Session and Live

[Home](../README.md) · [Headless Session](guide.md#headless-session) · [Tests](testing.md) · [简体中文](benchmark.zh-CN.md)

## Twenty edits and a 24-frame GIF

**For a fixed sequence, send one `apply_batch`.** Batch finished the complete job in **97.1 ms** grouped versus **1,814.0 ms** step by step. If each edit depends on the last result, Session completed the 20 individual edits including file handling in **287.2 ms**. Use Live to keep the work visible in Aseprite.

| Backend | 20 calls, edits / total | 1 call, edits / total | Total speedup | GIF only |
| --- | ---: | ---: | ---: | ---: |
| Batch | 1,814.0 / 1,814.0 | 97.1 / 97.1 | 18.67× | 102.0 |
| Session | 189.4 / 287.2 | 12.9 / 110.8 | 2.59× | 20.0 |
| Live | 164.0 / 410.1 | 13.7 / 265.5 | 1.54× | 42.1 |

Times are medians in milliseconds. Each run draws one orange pixel at (frame number, 2) on the Forest layer in frames 1–20 of a fresh [Moonrun](assets/moonrun.aseprite) copy. The server receives an explicit backend on every call.

- **Editing** covers 20 sequential `draw` calls or one `apply_batch` with the same 20 steps. Total adds open, save and close for Session and Live. Batch already does all three per call. MCP startup, Live connection and verification are outside these timers.
- **GIF** times one `export_assets` call on a separate unedited copy. Session and Live start with the canvas open. Batch reads from disk. This column measures export from those starting states.
- **Checks** reopen saved files through Batch and compare every rendered frame against the reference atlas with the expected edits. The GIF decoder checks the original frames in order. All 24 frames matched exactly at 192 × 54 pixels and 80 ms each. The source bytes stayed unchanged.

Measured on Apple M5 Pro, macOS 27.3.1, Aseprite `1.3.18.7-dirty-dev`, Rust 1.99.1 release build from [394cdb0](https://github.com/wjqburning/aseprite-mcp-rs/commit/394cdb032cbcfa70b66cdbe81cb000a9d1629d17) (unreleased), Python 3.12.13 and RAM-backed temporary storage. Each case uses a fresh server. One warm-up precedes six measured rounds per backend and case. Backend order rotates and the two edit cases swap order each round. Results describe this small single-layer file.

### Startup and resident memory

| Backend | Initialize | Ready with catalog | First open alone | Start to first canvas |
| --- | ---: | ---: | ---: | ---: |
| Batch | 5.42 | 6.62 | 84.75 | 91.92 |
| Session | 5.62 | 6.73 | 76.46 | 83.21 |
| Live | 6.16 | 7.30 | 133.90 | 1,215.32 |

All times are in milliseconds. Each cold process starts with warm OS caches. Timing begins just before launching the client’s server process. Initialize includes the initialized notification. Ready includes listing all tools. The last column ends when `open_sprite` replies. Live includes waiting for the bridge, status polling, checking the PID and confirming an empty editor. The GUI is already running. Batch returns document information and then exits its editor process.

| Backend | Idle | Editing peak | After close | Sampling interval (ms) |
| --- | ---: | ---: | ---: | ---: |
| Batch | 9.9 / 0.0 | 10.7 / 43.1 | 10.7 / 0.0 | 18.15 |
| Session | 10.0 / 42.0 | 10.4 / 44.7 | 10.5 / 44.7 | 6.26 |
| Live | 10.8 / 217.3 | 11.2 / 217.5 | 11.3 / 217.6 | 6.26 |

Each pair shows **MCP server / Aseprite RSS in MiB**. The editor column tracks transient Batch children, the persistent Session worker or the entire Live GUI. Shared pages can appear in both processes. Zero means no child was resident. Session can retain its worker after closing the document. Live includes the GUI’s existing memory.

The memory pass samples at rest 250 ms after open and again 250 ms after save and close, keeping MCP alive. Peak is the median of six per-process maxima during 20 individual edits. A separate sampler targets 5 ms. The table gives the median of actual per-run intervals. Enumerating short-lived Batch children costs time and brief peaks can be missed.

### Tool schemas and edit tokens

The `aseprite-check/1` client loads **all 42 tools** over stdio. The compact tool array costs **31,372 tokens**, including **28,075** for the array of input schemas measured separately. The individual `draw` and `apply_batch` input schemas cost 2,929 and 531 tokens. A client that selects tools on demand may load fewer.

| Backend | 20 calls, request / reply | 1 call, request / reply | Combined tokens | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Batch | 1,060 / 1,850 | 744 / 1,247.5 | 2,910 → 1,991.5 | 31.6% |
| Session | 1,400 / 1,200 | 760.5 / 1,215 | 2,600 → 1,975.5 | 24.0% |
| Live | 1,020 / 1,220 | 742 / 1,235 | 2,240 → 1,977 | 11.7% |

Counts use `tiktoken 0.12.0` with `o200k_base` for `gpt-4.1-2025-04-14`. We tokenize each real edit’s compact UTF-8 JSON parameters (model output) and returned content array (model input), then sum within each run. Totals use their own medians. Session handles and editor IDs vary. Grouped replies still include all 20 results.

These are measured text counts and an estimate of model context usage. No model was called. The edit totals exclude tool definitions, setup, saves, verification, JSON-RPC envelopes and chat formatting. No images enter this text-only task and no cache discount is applied.

### Reproduce the three-backend run

Use the checkout containing `tests/benchmark.py`, Cargo, uv and a dedicated empty Aseprite GUI with the matching bridge. Set `ASEPRITE_PATH` if needed. Supply the GUI process ID in `LIVE_PID`. Omit `--live-pid "$LIVE_PID"` for headless runs.

```sh
cargo build --locked --release
uv run --python 3.12 tests/benchmark.py --rounds 6 --live-pid "$LIVE_PID" > target/benchmark.jsonl
```

The script pins its test dependencies and prints medians to stderr. [Download the recorded samples](assets/moonrun-benchmark.jsonl). The first line identifies the binary, source image and tokenizer. Each following line contains one case. RSS values are bytes, ordered server then editor.

## Earlier 24-frame preview results (v0.9.0)

**How long does it take to preview a 24-frame sprite?** On an Apple M5 Pro, Aseprite MCP RS v0.9.0 rendered [Moonrun](assets/moonrun.aseprite) in **130.6 ms** with Session and **1,860.0 ms** with Batch. The ratio of the two medians was **14.24×**. Every PNG matched its reference byte for byte.

Session reuses one headless Aseprite process across calls. Choose it for repeated previews and edits on the same canvas. Batch starts a process for each request and saves edits by default. The result below measures repeated previews on one 192 × 54 sprite. It does not predict the speed of a single export, a large layered document or a full AI conversation.

### Six timed runs

| Run | First mode | Batch (ms) | Session (ms) |
| ---: | --- | ---: | ---: |
| 1 | Batch | 1,871.1 | 125.0 |
| 2 | Session | 1,832.8 | 124.8 |
| 3 | Batch | 2,115.9 | 140.0 |
| 4 | Session | 2,015.3 | 156.2 |
| 5 | Batch | 1,848.9 | 133.6 |
| 6 | Session | 1,803.5 | 127.6 |
| **Median** | | **1,860.0** | **130.6** |

- **Environment** — Apple M5 Pro, macOS 27.3.1, local Aseprite `1.3.18.7-dirty-dev` (API 42), Rust 1.99.1 release build, Python 3.9.6, RAM-backed temporary directory.
- **Method** — Warm up both modes once, then alternate the order. Each measurement starts with a fresh initialized MCP server and a private editor profile. Issue 24 sequential `preview` calls for frames 1–24 over stdio. Session timing includes starting the worker, opening the document and closing it. MCP initialization and server shutdown are outside the timer.
- **Checks** — Compare each returned PNG payload to its frame in the warm-up Batch run and verify the input bytes are unchanged. Compute the ratio from unrounded medians. There is no speed threshold.

### Two simultaneous clients

Each client used its own 16 × 16 canvas and worker, sharing a recovery directory. All **2,000** draw-and-read pairs returned the expected color. The test also checked undo, redo, selection movement, draft replacement, invalid resizes, worker identity and saved pixels. The timings include only each draw and its readback.

| Client | Pairs | Median | 95th percentile |
| --- | ---: | ---: | ---: |
| 0 | 1,000 | 0.76 ms | 1.05 ms |
| 1 | 1,000 | 0.77 ms | 1.11 ms |

### Reproduce the v0.9.0 run

Install Aseprite separately, stable Rust and Python 3.9+. Set [`ASEPRITE_PATH`](guide.md#environment-variables) if needed. Run the following in a new directory. No GUI or bridge is required.

```sh
git clone --branch v0.9.0 --depth 1 https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --locked --release
python3 -B tests/headless.py --stress
```

[Read the benchmark code](https://github.com/wjqburning/aseprite-mcp-rs/blob/v0.9.0/tests/headless.py). The script runs regression checks first. Compare results on the same machine and note the editor build, storage and background load.

## Incremental PNG experiment (unreleased)

On Apple Silicon with Aseprite 1.3.18.7-dirty-dev, a one-pixel edit in a deterministic high-detail 64 × 64 RGBA field reduced the median compact MCP result from 19,099 to 561 bytes (97.1%). Each backend alternated request order for 100 pairs. Times include rendering, encoding, local stdio transfer and JSON parsing, excluding the edit and client image reconstruction. Bytes include base64 and metadata, excluding the JSON-RPC envelope.

| Backend | Full median ms | Patch median ms | Server RSS before → after 100 pairs (KiB) |
| --- | ---: | ---: | ---: |
| Batch | 67.965 | 67.851 | 21,904 → 22,000 |
| Session | 0.621 | 0.550 | 21,760 → 21,792 |
| Live | 8.283 | 7.917 | 22,416 → 22,592 |

Full and reconstructed PNGs matched in every comparison, including a translucent dot, clearing it back to transparent, hiding a layer, a full-frame change and undo in Session and Live. A single changed display pixel produced a 1 × 1 patch. A full-frame change sent 19,317 bytes including delta metadata versus 19,091 normally. No change returned 377 bytes without a PNG.

In fresh Session processes, 1024 × 1024 previews used median server RSS of 15,216 KiB for full and 19,328 KiB for incremental output (10 readings per mode after two warmups). RSS includes allocator effects and excludes editor processes. One RGBA baseline costs four bytes per display pixel, at most 16 MiB, until replaced or expired.

A separate 50-iteration release microbenchmark at 512 × 512 averaged 4.872 ms for Rust display scaling and compositing, 1.519 ms for full PNG encoding, 0.885 ms for comparison plus patch encoding and 0.251 ms for original 64 × 64 pixel statistics. Aseprite still renders the full source. Rust already computes visible-pixel statistics. The independent reference dot gave one visible pixel, centroid (1, 2), perimeter 4 and the same bounds. Transport comparison also tracks RGB differences under zero alpha for exact reconstruction. Keep the existing analysis and full-preview default. Only opt in for clients that maintain a baseline and benefit from smaller responses. Another renderer would have to duplicate Aseprite layer, blend and undo semantics.

Reproduce with a dedicated empty editor after building the release binary. Run `python3 -B tests/incremental.py --live --stress` and `cargo test --release --locked preview_costs -- --ignored --nocapture`. RSS samples use Unix ps. Timings vary with load and image content.
