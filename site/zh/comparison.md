# Aseprite MCP 开源项目对比

四个项目都能调整同一段 24 帧动画的节奏，导出的逐帧像素一致。选择时可以优先看能否保留画布、合并多步编辑，以及如何恢复到之前的状态。

## 工作流与证据

由 Aseprite MCP RS 作者 wjqburning 于 **2026-12-31** 核对。**实测**表示在 Moonrun 上执行过该操作，**文档**表示固定版本有相关说明，**未知**表示尚未确认。本次共同测试使用无头文件模式，图形界面和常驻会话另行评估。

[Aseprite MCP RS `394cdb0`](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md) · [asugan `de3554d`](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) · [Dizzd `21bfadb`](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md) · [shin2344234 `496235e`](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md)

| 工作流 | Aseprite MCP RS | asugan | Dizzd | shin2344234 |
| --- | --- | --- | --- | --- |
| 无头改文件 | [实测 · Batch](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#batch-and-live-editing) | [实测 · 文件](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) | [实测 · CLI](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#architecture) | [实测 · Batch](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#batch-and-live-mode) |
| 常驻无头画布 | [文档 · Session](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#headless-session) | 未知 | 未知 | 未知 |
| 实时编辑 | [文档 · Live](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/guide.md#batch-and-live-editing) | 未知 | [文档 · 可选插件](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#websocket-plugin-optional) | [文档 · 桥接](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#batch-and-live-mode) |
| 单次两步编辑 | [实测 · apply_batch](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [实测 · batch_operations](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#batches-and-snapshots) | 未知 | 未知 |
| 动画检查 | [实测 · 帧差](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [实测 · 循环接缝](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#quality-checks) | [实测 · 时长与标签](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#features) | [实测 · 时长与标签](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#what-the-tools-cover) |
| 恢复快照 | [实测 · 另存恢复](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#animation-editing-and-snapshots) | [实测 · 原位恢复](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#batches-and-snapshots) | 未知 | 未知 |
| 导出 GIF | [实测 · export_assets](https://github.com/wjqburning/aseprite-mcp-rs/blob/394cdb032cbcfa70b66cdbe81cb000a9d1629d17/docs/examples.md#batch-edits-and-animation-checks) | [实测 · export_animation](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/docs/tools.md#export-and-preview) | [实测 · export_sprite](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md#features) | [实测 · export](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md#what-the-tools-cover) |

## 四个项目执行同一个任务

1. 将 [Moonrun 原稿](/aseprite-mcp-rs/assets/moonrun.aseprite)复制到新的目录。读取逐帧时长和 `moonrun` 标签，首尾帧均为 80 毫秒。
2. 把第 1 帧改为 160 毫秒，立即读回。退出 MCP 进程，再启动新进程读取同一份副本，检查改动是否已保存到磁盘。
3. 按原尺寸导出 GIF，逐帧解码并按顺序与[参考图集](/aseprite-mcp-rs/assets/moonrun.png)比对。核对时长、导出前后的原生文件及原稿字节。

四个项目**各三轮全部通过**。重新打开的原生文件中，标签仍覆盖第 1 至 24 帧。每份 GIF 的 24 帧均与参考图集的 192 × 54 RGBA 像素一致。首帧 160 毫秒，后 23 帧各 80 毫秒，共 **2,000 毫秒**。四份 GIF 有两种文件哈希，解码后的像素和时序相同。标签只在原生文件中核对，本次未验证引擎元数据能否随 GIF 传递。

## 工作流的差异

Aseprite MCP RS 和 asugan 从第 24 帧到第 1 帧均测出 **1,847 个像素变化**。在已修改的副本上创建快照，一次调用将首尾帧时长都改为 120 毫秒，再从快照恢复。两者都恢复到了 160 和 80 毫秒。Aseprite MCP RS 输出到新文件，asugan 在测试副本上原位恢复。另两个项目未做这组附加测试。

如果只需改时长再导出 GIF，四个项目都通过了这个样例。需要边看边改时，可以参考 Aseprite MCP RS 单独进行的[三种后端实测](../benchmark/)。本次没有对四个项目做速度排名。shin2344234 的 Node.js 项目是 Aseprite MCP RS 的参考项目。

## 复现与更正

环境为 Apple M5 Pro、macOS 27.3.1、Aseprite `1.3.18.7-dirty-dev`、Rust 1.99.1 优化构建、Node.js 24.21.0、Python 3.12.13 和 Pillow 12.2.0。统一使用 stdio、隔离的配置目录和内存盘上的新副本。Aseprite MCP RS 使用上方未发布的提交。

[实测记录与工具名](/aseprite-mcp-rs/assets/moonrun-comparison.json) · [构建说明](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/site/README.md) · [测试脚本](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/tests/compare_servers.py)

如有出入，请[提交更正](https://github.com/wjqburning/aseprite-mcp-rs/issues/new)，附上服务端提交、Aseprite 版本、工具参数及最小复现样例。
