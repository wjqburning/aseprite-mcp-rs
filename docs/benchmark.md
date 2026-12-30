# Aseprite MCP RS performance | Batch vs. Session

[Home](../README.md) · [Headless Session](guide.md#headless-session) · [Tests](testing.md) · [简体中文](benchmark.zh-CN.md)

**How long does it take to preview a 24-frame sprite?** On an Apple M5 Pro, Aseprite MCP RS v0.9.0 rendered [Moonrun](assets/moonrun.aseprite) in **130.6 ms** with Session and **1,860.0 ms** with Batch. The ratio of the two medians was **14.24×**. Every PNG matched its reference byte for byte.

Session reuses one headless Aseprite process across calls. Choose it for repeated previews and edits on the same canvas. Batch starts a process for each request and saves edits by default. The result below measures repeated previews on one 192 × 54 sprite. It does not predict the speed of a single export, a large layered document or a full AI conversation.

## Six timed runs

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

## Two simultaneous clients

Each client used its own 16 × 16 canvas and worker, sharing a recovery directory. All **2,000** draw-and-read pairs returned the expected color. The test also checked undo, redo, selection movement, draft replacement, invalid resizes, worker identity and saved pixels. The timings include only each draw and its readback.

| Client | Pairs | Median | 95th percentile |
| --- | ---: | ---: | ---: |
| 0 | 1,000 | 0.76 ms | 1.05 ms |
| 1 | 1,000 | 0.77 ms | 1.11 ms |

## Reproduce

Install Aseprite separately, stable Rust and Python 3.9+. Set [`ASEPRITE_PATH`](guide.md#environment-variables) if needed. Run the following in a new directory. No GUI or bridge is required.

```sh
git clone --branch v0.9.0 --depth 1 https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --locked --release
python3 -B tests/headless.py --stress
```

[Read the benchmark code](https://github.com/wjqburning/aseprite-mcp-rs/blob/v0.9.0/tests/headless.py). The script runs regression checks first. Compare results on the same machine and note the editor build, storage and background load.
