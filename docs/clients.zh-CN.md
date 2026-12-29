# 安装与客户端配置

[首页](../README.zh-CN.md) · [编辑指南](guide.zh-CN.md) · [English](clients.md)

## 平台支持

| 平台 | 压缩包目标名称 | 验证范围 |
| --- | --- | --- |
| macOS，Apple 芯片 | `aarch64-apple-darwin` | 使用 Aseprite 1.3.18.7 验证过批处理和实时编辑 |
| macOS，Intel 芯片 | `x86_64-apple-darwin` | CI 编译和测试服务，未运行 Aseprite |
| Linux，x86-64 | `x86_64-unknown-linux-gnu` | CI 使用 Ubuntu 24.04 和 glibc，未运行 Aseprite |
| Windows 原生 | — | 暂不支持，进程和文件操作依赖 Unix 接口 |

请单独安装 Aseprite。若 [Release](https://github.com/wjqburning/aseprite-mcp-rs/releases) 提供预编译包，将对应的 `.tar.gz` 和 `.tar.gz.sha256` 下载到空目录，用实际文件名替换下方示例。v0.7.9 及更早版本只提供源码，请参考[构建步骤](../README.zh-CN.md#快速上手)。

```sh
archive=aseprite-mcp-rs-vX.Y.Z-aarch64-apple-darwin.tar.gz
shasum -a 256 -c "$archive.sha256" && tar -xzf "$archive"
```

将解压后的目录放在固定位置。把下文的 `/absolute/path/to/aseprite-mcp-rs` 替换为包内**可执行文件**的绝对路径。自行编译时使用 `target/release/aseprite-mcp-rs` 的绝对路径。每个客户端只配置一次，合并条目时保留原有服务。

## Codex

将以下 stdio 配置加入 [`~/.codex/config.toml`](https://developers.openai.com/codex/mcp/)，再打开新会话。

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

## Claude Code

使用 [Claude Code CLI](https://code.claude.com/docs/en/mcp) 注册用户级服务并核对配置。

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- /absolute/path/to/aseprite-mcp-rs
claude mcp get aseprite-mcp
```

## Claude Desktop

打开[设置 → 开发者 → 编辑配置](https://modelcontextprotocol.io/docs/develop/connect-local-servers)。macOS 配置文件位于 `~/Library/Application Support/Claude/claude_desktop_config.json`。保存后完全退出并重新打开 Claude Desktop。

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs"
    }
  }
}
```

## Antigravity

打开 [MCP 服务设置](https://antigravity.google/docs/mcp/)。选择全局配置 `~/.gemini/config/mcp_config.json` 或工作区配置 `.agents/mcp_config.json`，编辑后刷新服务列表。

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs"
    }
  }
}
```

## 验证连接

调用 `get_status`，核对 `executable` 路径和 `batch.version`。若找不到 Aseprite，在服务的环境变量里将 `ASEPRITE_PATH` 指向 Aseprite 可执行文件。macOS 上该路径以 `Aseprite.app/Contents/MacOS/aseprite` 结尾。

使用[实时编辑](guide.zh-CN.md#批处理和实时编辑)时，同一桥接端口只能有一个服务监听。其他仅需批处理的客户端可设 `ASEPRITE_MCP_PORT=0`。操作未保存画布前请确认 `live.connected` 为真。
