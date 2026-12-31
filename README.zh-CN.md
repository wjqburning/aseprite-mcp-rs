# Aseprite MCP RS

[English](README.md) · **简体中文**

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)
[![Aseprite MCP RS 的 Glama 评分](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs/badges/score.svg)](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs)

**面向 AI Agent 的无头与实时像素画编辑工具**

Aseprite MCP RS 是用 Rust 编写的本地 [MCP](https://modelcontextprotocol.io/) 服务。让 Codex 或 Claude Code 在后台逐帧检查动画，或直接编辑 Aseprite 中打开的画布。可预览 GIF，也能为 Unreal Paper2D 导出精灵图集。

[中文文档](https://wjqburning.github.io/aseprite-mcp-rs/zh/) · [下载预编译包](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · [Codex](docs/clients.zh-CN.md#codex) · [Claude Code](docs/clients.zh-CN.md#claude-code) · [示例](docs/examples.zh-CN.md) · [性能实测](docs/benchmark.zh-CN.md)

![用 Aseprite MCP 制作和导出的小狐狸月夜穿林动画](docs/assets/moonrun.gif)

[下载 24 帧动画原稿](docs/assets/moonrun.aseprite) · [试试导出 GIF](docs/examples.zh-CN.md#moonrun)

## 快速上手

**请先单独安装 [Aseprite](https://www.aseprite.org/)**，再任选一种方式安装本地 MCP 服务。每种方式都包含 42 个工具和 6 个技能。

| 安装方式 | 操作 |
| --- | --- |
| [Homebrew](https://github.com/wjqburning/homebrew-tap) · Apple 芯片和 Intel Mac | `brew install wjqburning/tap/aseprite-mcp-rs` |
| [crates.io](https://crates.io/crates/aseprite-mcp-rs) · 已安装稳定版 Rust 和 Cargo | `cargo install --locked aseprite-mcp-rs`，Windows 还需 [MSVC 工具链](docs/clients.zh-CN.md#windows-x64)。 |
| [官方 MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) · 支持二进制 MCPB 的客户端 | 搜索 `io.github.wjqburning/aseprite-mcp-rs`。若客户端允许安装未签名的扩展，可选择 `.mcpb` 包。 |
| [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · macOS、Windows x64 和 Linux x64 | 下载对应平台的预编译包，[校验后解压](docs/clients.zh-CN.md#平台支持)。 |

按[客户端配置指南](docs/clients.zh-CN.md)将 stdio 启动命令设为服务端可执行文件的绝对路径。已加入 PATH 的程序可用 `command -v aseprite-mcp-rs`（macOS 或 Linux）或 `(Get-Command aseprite-mcp-rs).Source`（PowerShell）定位。若客户端安装 MCPB 时已自动注册，跳过手动配置。

调用 `get_status`，查看 `batch.version` 中的 Aseprite 版本。找不到编辑器时，设置 [`ASEPRITE_PATH`](docs/guide.zh-CN.md#环境变量)。服务可执行 Lua 和编辑器命令、读写文件及访问剪贴板，请只连接可信客户端。

[分步安装指南](https://wjqburning.github.io/aseprite-mcp-rs/zh/headless/) · `mcp-name: io.github.wjqburning/aseprite-mcp-rs`

## 试一试

将上方的动画原稿放入空工作目录。无需打开 Aseprite，直接告诉智能体：

> 用 Session 打开 `moonrun.aseprite`，分别预览第 1 帧和第 24 帧。检查循环衔接，然后关闭画布，保留原文件。

也可以从零开始[画一个像素](docs/examples.zh-CN.md#绘制并读回一个像素)，再[制作两帧 GIF](docs/examples.zh-CN.md#批量编辑与动画检查)。

## 选择编辑模式

| `backend` | 行为 |
| --- | --- |
| `batch` | 每次调用都会启动独立进程打开文件，默认保存修改。 |
| [`session`](docs/guide.zh-CN.md#常驻无头会话) | 后台保留一张画布、选区和撤销历史，需显式保存。 |
| `live` | 操作已连接的图形界面中的标签页，包括未保存的修改。 |
| `auto`（默认） | 优先使用已连接的编辑器，未连接时使用批处理。 |

在 Apple M5 Pro 上逐帧预览上方动画，Session 耗时中位数为 130.6 毫秒，Batch 为 1,860 毫秒。[查看六轮实测](docs/benchmark.zh-CN.md)

要实时编辑，调用 `prepare_editor` 并传入 `{"operation":{"kind":"launch"}}`。它会按需安装桥接扩展并启动 Aseprite。再调用 `get_status`，确认 `live.connected` 为 `true`。

## 从源码构建

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

## 文档

- [配置与编辑指南](docs/guide.zh-CN.md) · [Agent 技能](docs/guide.zh-CN.md#agent-技能) · [文件保护](docs/guide.zh-CN.md#保存与导出)
- [调用示例](docs/examples.zh-CN.md) · [动画与快照](docs/examples.zh-CN.md#动画编辑与快照) · [Unreal Paper2D](docs/examples.zh-CN.md#export_paper2d)
- [工具参数](tools.json) · [从 0.6 迁移](MIGRATION.md) · [测试说明](docs/testing.zh-CN.md)
- [更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

## 来源和许可

基于 [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp)。参见 [MIT 许可](LICENSE)、[Aseprite API 文档许可](data/api/LICENSE.txt)和[完整来源说明](docs/guide.zh-CN.md#来源和许可)。
