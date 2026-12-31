# 安装 Aseprite MCP RS 并开始无头编辑

通过 Homebrew、crates.io、MCP Registry 或 GitHub 压缩包安装服务端，接入客户端后，无需打开 Aseprite 窗口就能画出第一个像素。

## 选择一种安装方式

请先单独安装 [Aseprite](https://www.aseprite.org/)。MCP 服务会在本机运行编辑器。以下四种方式都提供相同的 42 个工具和 6 个技能。

### macOS 上使用 Homebrew

[Homebrew Tap](https://github.com/wjqburning/homebrew-tap) 会根据 Apple 芯片或 Intel 架构选择对应的 GitHub 正式版。最后一条命令输出客户端需要的路径。

```sh
brew install wjqburning/tap/aseprite-mcp-rs
brew test wjqburning/tap/aseprite-mcp-rs
echo "$(brew --prefix)/bin/aseprite-mcp-rs"
```

升级时先运行 `brew update`，再运行 `brew upgrade wjqburning/tap/aseprite-mcp-rs`。

### 用 Cargo 从 crates.io 安装

使用稳定版 Rust 和 Cargo 在本地编译 [crates.io 上的正式包](https://crates.io/crates/aseprite-mcp-rs)。Windows 还需要 [MSVC 生成工具](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.zh-CN.md#windows-x64)。

```sh
cargo install --locked aseprite-mcp-rs
```

以 Cargo 输出的路径为准。macOS 和 Linux 默认安装到 `~/.cargo/bin/aseprite-mcp-rs`，Windows 默认为 `%USERPROFILE%\.cargo\bin\aseprite-mcp-rs.exe`。请在客户端中填入展开后的绝对路径。

### 通过 MCP Registry 查找 MCPB

在支持[官方 MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) 的客户端里搜索 `io.github.wjqburning/aseprite-mcp-rs`。该条目指向一个在本机通过 stdio 运行的服务，提供未签名的二进制扩展包。如果客户端支持本地导入，也可以从 [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) 下载 `.mcpb`，对照同名 `.sha256` 文件验证后导入。

如果客户端要求扩展签名，或无法选择对应平台的可执行文件，请使用预编译压缩包。如果导入后已自动注册服务，跳过手动配置。

### 从 GitHub 下载预编译包

从 [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) 下载适用于 macOS（Apple 芯片或 Intel）、Windows x64 或 Linux x64 的压缩包和同名 `.sha256` 文件。按[安装说明](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.zh-CN.md#平台支持)校验后解压，保存在固定位置。

## 连接并验证

手动配置 [Codex](../codex/) 或 [Claude Code](../claude-code/) 时，将 stdio 启动命令设为服务端可执行文件的绝对路径。调用 `get_status`，查看 `batch.version` 中的编辑器版本。如果找不到编辑器，将 `ASEPRITE_PATH` 设为 Aseprite 可执行文件的路径。42 个工具中有 29 个支持 Session。它可以跨调用保留画布、选区和撤销历史，无需安装 Live 桥接扩展。

服务可执行命令、读写文件和访问剪贴板，请只连接可信客户端。

## 画出第一个像素

在空工作目录中让智能体用 Session 创建 16 × 16 的 RGB 画布，在 (1, 2) 画一个红点，预览后保存为 `first.aseprite` 并关闭。预期能在透明画布左上角附近看到一个不透明像素。

自行接入 MCP 时，每行作为一次 `tools/call` 的参数。用第一次返回的 `handle` 替换后续的 `HANDLE`，全程保持同一条连接。

```jsonl
{"name":"create_sprite","arguments":{"backend":"session","operation":{"kind":"blank","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"png"}}}
{"name":"save_sprite","arguments":{"backend":"session","sprite":"HANDLE","file":"first.aseprite"}}
{"name":"close_sprite","arguments":{"backend":"session","sprite":"HANDLE"}}
```

## 意外断开后怎么办？

平时请显式保存。中断后检查 `get_status.session.recoveryFiles`，根据旧句柄定位草稿。先恢复到新路径，再重新打开。草稿可能没有最后一次操作、选区和撤销历史。详见[恢复与覆盖规则](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/guide.zh-CN.md#常驻无头会话)。
