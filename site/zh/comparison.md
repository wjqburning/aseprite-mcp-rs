# Aseprite MCP 开源项目对比

先看日常编辑方式。一次提交多步批处理、在后台持续编辑和直接修改图形窗口的保存时机不同，只看工具数量很难分辨。

## 四个项目的典型工作流

本页由 Aseprite MCP RS 作者 wjqburning 维护，链接固定到核对时的项目版本。表中未列出的能力仍可能存在。这里没有进行跨项目跑分。

| 项目 | 运行环境 | 值得验证的工作流 |
| --- | --- | --- |
| [wjqburning/aseprite-mcp-rs v0.9.0](https://github.com/wjqburning/aseprite-mcp-rs/tree/v0.9.0) | Rust | 跨调用保留无头画布、编辑窗口标签页或处理磁盘文件。支持恢复草稿与 Paper2D 描述文件。 |
| [asugan/aseprite-mcp-rust](https://github.com/asugan/aseprite-mcp-rust/blob/de3554d7e7aeb510146a67a075a4121cca726b6b/README.md) | Rust | 用 `batch_operations` 组合编辑步骤，通过洋葱皮和多帧预览图检查动作。 |
| [Dizzd/aseprite_mcp](https://github.com/Dizzd/aseprite_mcp/blob/21bfadb08401da3fae76df36d16a8a0737e68638/README.md) | Rust | 通过 Lua 调用 Aseprite 批处理，使用独立的图层、帧、切片和图集工具。 |
| [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp/blob/496235e4d0c4359e0fc2d1c11ef89d19647f9326/README.md) | Node.js | 通过 npx 启动，编辑磁盘文件或连接 Live 窗口。这是 Aseprite MCP RS 的参考项目。 |

## 用同一个任务比较

1. 各用一份新的 [Moonrun 原稿](/aseprite-mcp-rs/assets/moonrun.aseprite)副本。读取首尾帧，比较输出及原文件。
2. 修改一帧的时长。下次调用时，确认结果已存盘还是留在内存里，以及能否撤销。
3. 导出动画。检查格式和标签时序，确认交给引擎后轴点或事件是否保留。

需要反复无头预览时，可参考 Aseprite MCP RS 内部的 [Batch 与 Session 实测](../benchmark/)。比较其他服务时，请按各自说明在同一台机器上测试。
