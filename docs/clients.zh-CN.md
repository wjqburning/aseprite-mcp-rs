# Aseprite MCP RS 安装与客户端配置

[首页](../README.zh-CN.md) · [编辑指南](guide.zh-CN.md) · [English](clients.md)

可通过 [Homebrew、crates.io 或 MCP Registry](https://wjqburning.github.io/aseprite-mcp-rs/zh/headless/) 安装，也可以按下文下载预编译包。若客户端已通过 MCPB 注册服务，请直接[验证连接](#验证连接)，避免重复注册。

## 平台支持

| 平台 | 压缩包目标名称 | 验证范围 |
| --- | --- | --- |
| macOS，Apple 芯片 | `aarch64-apple-darwin` | 使用 Aseprite 1.3.18.7 验证过批处理、常驻无头会话和实时编辑 |
| macOS，Intel 芯片 | `x86_64-apple-darwin` | CI 编译和测试服务，未运行 Aseprite |
| Linux，x86-64 | `x86_64-unknown-linux-gnu` | CI 使用 Ubuntu 24.04 和 glibc，未运行 Aseprite |
| Windows，x64 | `x86_64-pc-windows-msvc` | 原生 CI 使用模拟编辑器和桥接客户端测试 |

请单独安装 Aseprite。Windows 原生支持和预编译包从 v0.8.0 开始提供。从同一个 [Release](https://github.com/wjqburning/aseprite-mcp-rs/releases) 下载对应平台的压缩包和 `.sha256` 文件，用实际文件名替换示例，也可以[从源码构建](../README.zh-CN.md#从源码构建)。macOS 和 Linux 可用以下命令。

```sh
archive=aseprite-mcp-rs-vX.Y.Z-aarch64-apple-darwin.tar.gz
shasum -a 256 -c "$archive.sha256" && tar -xzf "$archive"
```

将解压后的目录放在固定位置。把下文的 `/absolute/path/to/aseprite-mcp-rs` 替换为已安装的**服务端可执行文件**的绝对路径。自行编译时使用 `target/release/aseprite-mcp-rs` 的绝对路径。每个客户端只配置一次，合并条目时保留原有服务。

## Windows x64

从源码编译需要稳定版 Rust 的 MSVC 工具链、Visual Studio C++ 生成工具和 Windows SDK。将客户端直接指向 `target/release/aseprite-mcp-rs.exe`。使用预编译包时，在 PowerShell 中校验并解压 ZIP。

```powershell
$archive = "aseprite-mcp-rs-vX.Y.Z-x86_64-pc-windows-msvc.zip"
$expected = ((Get-Content -Raw "$archive.sha256") -split '\s+')[0]
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $expected) { throw "SHA-256 mismatch" }
Expand-Archive -LiteralPath $archive -DestinationPath .\tools
```

在 JSON 和 TOML 中可使用 `C:/Tools/aseprite-mcp-rs.exe` 这样的绝对路径。工程和桥接目录请使用本地 NTFS 分区。服务依赖文件 ID、硬链接、访问控制列表和输出目录中的临时锁文件 `.aseprite-mcp.lock`。不支持网络共享和设备路径。若自动查找失败，将 `ASEPRITE_PATH` 指向实际的 `Aseprite.exe`。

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

使用[实时编辑](guide.zh-CN.md#批处理和实时编辑)时，同一桥接端口只能有一个服务监听。其他仅需批处理或常驻无头会话的客户端可设 `ASEPRITE_MCP_PORT=0`。操作未保存画布前请确认 `live.connected` 为真。
