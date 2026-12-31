# Aseprite MCP RS

[English](README.md) · **简体中文**

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)
[![Aseprite MCP RS 的 Glama 评分](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs/badges/score.svg)](https://glama.ai/mcp/servers/wjqburning/aseprite-mcp-rs)

**用 Codex 或 Claude Code 编辑 Aseprite 像素画。** 可以在后台检查动画循环、导出精灵图集，也可以直接编辑 Aseprite 中打开的画布。

本地 [MCP](https://modelcontextprotocol.io/) 服务 · Rust · **42 个工具** · [6 个 Agent 技能](docs/guide.zh-CN.md#agent-技能)

[快速上手](#快速上手) · [编辑模式](#编辑模式) · [v0.11.0 新功能](#v0110-新功能) · [中文文档](https://wjqburning.github.io/aseprite-mcp-rs/zh/) · [性能实测](docs/benchmark.zh-CN.md)

![Moonrun，一只狐狸在月光下穿过森林](docs/assets/moonrun.gif)

**Moonrun** · 192 × 54 像素 · 24 帧 · [下载动画原稿](docs/assets/moonrun.aseprite) · [导出同款 GIF](docs/examples.zh-CN.md#moonrun)

## 快速上手

### 1. 安装服务

先单独安装 [Aseprite](https://www.aseprite.org/)，再任选一种方式安装 MCP 服务。

| 安装方式 | 操作 |
| --- | --- |
| [Homebrew](https://github.com/wjqburning/homebrew-tap) · Apple 芯片和 Intel Mac | `brew install wjqburning/tap/aseprite-mcp-rs` |
| [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) · macOS、Windows x64、Linux x64 | 下载对应平台的预编译包，[校验后解压](docs/clients.zh-CN.md#平台支持)。 |
| [crates.io](https://crates.io/crates/aseprite-mcp-rs) · 稳定版 Rust 和 Cargo | `cargo install --locked aseprite-mcp-rs`，Windows 还需 [MSVC 工具链](docs/clients.zh-CN.md#windows-x64)。 |
| [官方 MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) | 如果客户端允许安装未签名的二进制 `.mcpb` 包，搜索 `io.github.wjqburning/aseprite-mcp-rs` 安装。 |

### 2. 连接客户端

[Codex](docs/clients.zh-CN.md#codex) · [Claude Code](docs/clients.zh-CN.md#claude-code) · [Claude Desktop](docs/clients.zh-CN.md#claude-desktop) · [Antigravity](docs/clients.zh-CN.md#antigravity)

将 stdio 启动命令设为可执行文件的绝对路径。如果客户端安装 MCPB 时已自动注册，可以跳过手动配置。

<details>
<summary>查看 Codex 和 Claude Code 配置示例</summary>

如果程序已加入 PATH，在 macOS 或 Linux 上运行 `command -v aseprite-mcp-rs`，在 PowerShell 中运行 `(Get-Command aseprite-mcp-rs).Source`。用查到的路径替换下方示例路径。

**Codex** — 把以下内容加入 `~/.codex/config.toml`，然后开启新会话。

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

**Claude Code** — 运行以下命令，为当前用户注册服务。

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- /absolute/path/to/aseprite-mcp-rs
```

</details>

请只连接可信客户端。服务可执行 Lua 和编辑器命令、读写文件及访问剪贴板。

让智能体调用 `get_status`，确认 `batch.version` 显示了 Aseprite 版本。如果找不到编辑器，请设置 [`ASEPRITE_PATH`](docs/guide.zh-CN.md#环境变量)。

### 3. 检查动画循环

把 [moonrun.aseprite](docs/assets/moonrun.aseprite) 放到工作目录，将下面这段话发给智能体。无需打开 Aseprite 窗口。

> 用无头 Session 打开 `moonrun.aseprite`，检查每帧时长，比较第 24 帧和第 1 帧。给我看差异图，告诉我有多少像素发生了变化。最后关闭画布，不保存。

预期结果为 **24 帧，每帧 80 毫秒**。从最后一帧切回第一帧时，有 **1,847 个像素** 变色，[差异图](docs/examples.zh-CN.md#批量编辑与动画检查)会用金色标出。

## 编辑模式

| 模式（`backend`） | 适用场景 | 对画布和文件的影响 |
| --- | --- | --- |
| [`session`](docs/guide.zh-CN.md#常驻无头会话) | 反复预览、调整同一张图。 | 后台保留画布、选区和撤销历史，需显式保存。 |
| `batch` | 批量处理文件，或用 `apply_batch` 一次执行多步操作。 | 每次调用启动独立进程，**默认保存修改**。 |
| `live` | 在 Aseprite 里边看边改。 | 直接操作打开的标签页，包括尚未保存的内容。 |

默认的 `auto` 在编辑器已连接时使用 Live，否则使用 Batch。要保留后台画布，请指定 `session`。如果希望写回原稿前必须先审阅，在 Session 中打开 Aseprite 原生文件时设置 `draft: true`。

使用 Live 时，调用 `prepare_editor` 并传入 `{"operation":{"kind":"launch"}}`，按需安装桥接扩展并启动 Aseprite。再调用 `get_status`，确认 `live.connected` 为 `true`。

在 Apple M5 Pro 上逐帧预览 Moonrun 的全部 24 帧，Session 耗时中位数为 **130.6 毫秒**，Batch 为 **1,860 毫秒**。[查看 v0.9.0 的六轮实测](docs/benchmark.zh-CN.md)

## v0.11.0 新功能

- **[匹配参考图风格](docs/guide.zh-CN.md#从参考图建立风格规范)** — 从定稿提取规则，比对轮廓和颜色，预览修正效果后导出为新的单层 PNG。
- **[调整行走动画](docs/guide.zh-CN.md#素材处理与引擎交付)** — 检查脚底打滑，预览四向或八向动作，将局部修正同步到其他帧，只修改与原图匹配的像素。
- **[导出到 Godot 4 或 Unity 6](docs/guide.zh-CN.md#素材处理与引擎交付)** — 将精灵和动画片段打包到新目录。Unreal 项目可用 [Paper2D 导出](docs/examples.zh-CN.md#export_paper2d)。
- **[按需加载工具](docs/guide.zh-CN.md#素材处理与引擎交付)** — 只需检查和预览时可用 `--tools base` 启动，默认仍启用全部 42 个工具。

参考图转换、动画时长修正和 Live 编辑保护等改动详见[更新记录](CHANGELOG.md)。

## 从源码构建

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

将客户端启动路径改为 `target/release/aseprite-mcp-rs` 的绝对路径，Windows 下文件名加 `.exe`。

## 文档

- **快速入门** · [分步安装](https://wjqburning.github.io/aseprite-mcp-rs/zh/headless/) · [画一个像素](docs/examples.zh-CN.md#绘制并读回一个像素) · [制作 GIF](docs/examples.zh-CN.md#批量编辑与动画检查)
- **安全编辑** · [保存文件](docs/guide.zh-CN.md#安全保存) · [动画与快照](docs/examples.zh-CN.md#动画编辑与快照) · [工具参数](tools.json)
- **项目资料** · [更新记录](CHANGELOG.md) · [从 0.6 迁移](MIGRATION.md) · [测试说明](docs/testing.zh-CN.md) · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

## 来源和许可

基于 [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp)。参见 [MIT 许可](LICENSE)、[Aseprite API 文档许可](data/api/LICENSE.txt)和[完整来源说明](docs/guide.zh-CN.md#来源和许可)。

`mcp-name: io.github.wjqburning/aseprite-mcp-rs`
