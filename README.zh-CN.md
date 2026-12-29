# aseprite-mcp-rs

[English](README.md) · **简体中文**

[![CI](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/wjqburning/aseprite-mcp-rs/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/wjqburning/aseprite-mcp-rs)](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest)
[![Rust 2024](https://img.shields.io/badge/Rust-2024-b7410e)](Cargo.toml)
[![MIT](https://img.shields.io/badge/license-MIT-318354)](LICENSE)

通过 [MCP](https://modelcontextprotocol.io/) 客户端在 Aseprite 中编辑像素画。你可以处理磁盘文件或打开的画布，比较动画帧、预览 GIF，也可以为 Unreal Paper2D 导出精灵图集。

Rust 服务将 **42 个工具** 和 **6 个 Agent 技能** 打包为一个可执行文件。Aseprite 需单独安装。

![用 Aseprite MCP 制作和导出的小狐狸月夜穿林动画](docs/assets/moonrun.gif)

[下载 24 帧动画原稿](docs/assets/moonrun.aseprite) · [试试导出 GIF](docs/examples.zh-CN.md#moonrun)

## 快速上手

**1. 安装服务**。先查看[平台支持和预编译包](docs/clients.zh-CN.md#平台支持)。没有对应安装包时，可使用稳定版 Rust 和 Cargo 编译。[Windows x64](docs/clients.zh-CN.md#windows-x64) 使用 MSVC 编译的原生 `.exe`。

```sh
git clone https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --release --locked
```

**2. 连接客户端**。参照 [Codex、Claude Code、Claude Desktop 和 Antigravity 配置示例](docs/clients.zh-CN.md)接入 stdio。使用 `mcpServers` 的客户端可替换下方绝对路径。

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs/target/release/aseprite-mcp-rs"
    }
  }
}
```

只接入可信客户端。服务可以运行 Lua 和编辑器命令、读写本机文件、访问剪贴板。

**3. 验证连接**。让客户端调用 `get_status`，检查 `batch.version`。如果找不到 Aseprite，请将 [`ASEPRITE_PATH`](docs/guide.zh-CN.md#环境变量) 指向其可执行文件。

## 试一试

选择一个空目录作为工作目录，向智能体发出以下请求。无需打开 Aseprite。

> 用批处理模式新建一张 16 × 16 的精灵图，命名为 `example.aseprite`。在 (1, 2) 画一个颜色为 `#ff0044` 的像素，保存后读回它的颜色。

预期读到 `#ff0044ff`，末尾的 `ff` 表示完全不透明。查看[对应的三次工具调用](docs/examples.zh-CN.md#绘制并读回一个像素)，或继续[制作两帧 GIF](docs/examples.zh-CN.md#批量编辑与动画检查)。

## 选择编辑模式

| `backend` | 行为 |
| --- | --- |
| `batch` | 每次调用都会启动独立进程打开文件，默认保存修改。 |
| `live` | 操作已连接的编辑器。处理未保存的画布、选区或撤销历史时用此模式。 |
| `auto`（默认） | 优先使用已连接的编辑器，未连接时使用批处理。 |

要实时编辑，调用 `prepare_editor` 并传入 `{"operation":{"kind":"launch"}}`。它会按需安装桥接扩展并启动 Aseprite。再调用 `get_status`，确认 `live.connected` 为 `true`。

## 文档

- [配置与编辑指南](docs/guide.zh-CN.md) · [Agent 技能](docs/guide.zh-CN.md#agent-技能) · [文件保护](docs/guide.zh-CN.md#保存与导出)
- [调用示例](docs/examples.zh-CN.md) · [动画与快照](docs/examples.zh-CN.md#动画编辑与快照) · [Unreal Paper2D](docs/examples.zh-CN.md#export_paper2d)
- [工具参数](tools.json) · [从 0.6 迁移](MIGRATION.md) · [测试说明](docs/testing.zh-CN.md)
- [更新记录](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

在 macOS 上使用 Aseprite 1.3.18.7 和服务端 v0.8.0 实测，批处理和实时编辑通过了 **40 个工具、89 项操作** 的验证。另两个工具的写入操作单独验证，详见[测试范围](docs/testing.zh-CN.md#测试范围)。

## 来源和许可

基于 [shin2344234/aseprite-mcp](https://github.com/shin2344234/aseprite-mcp)。参见 [MIT 许可](LICENSE)、[Aseprite API 文档许可](data/api/LICENSE.txt)和[完整来源说明](docs/guide.zh-CN.md#来源和许可)。
