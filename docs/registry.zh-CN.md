# MCPB 打包和官方 Registry 收录

[English](registry.md) · [构建流程](../.github/workflows/ci.yml) · [手动发布流程](../.github/workflows/registry.yml)

Aseprite MCP RS 是本地 stdio 服务，需单独安装 Aseprite。MCPB 仅包含服务端可执行文件、清单和许可声明。工具和技能内嵌在程序中。客户端需支持二进制扩展、平台命令覆盖和可执行权限。此包未经签名。客户端无法安装时，请用[原生压缩包](clients.zh-CN.md)。

## 只构建和验证

在可信分支手动运行 **CI → Run workflow**。四个平台全部通过后才会组装 MCPB。从 `package-mcpb` 下载包、SHA-256 文件和 `server.json`。预览中的下载链接指向未来的正式发布。手动运行 CI 不上传 Release 附件，也不提交注册。

本地复现时，把同一提交的四个平台原生压缩包和各自的校验文件放在同一个 `packages` 目录。macOS 使用 `lipo`，Linux 使用 `llvm-lipo`。将示例标签替换为对应的稳定版本，使用新的输出目录。

```sh
python3 -B scripts/mcpb.py v0.9.0 packages --output bundle
python3 -B tests/mcpb.py v0.9.0 bundle
python3 -B scripts/mcpb.py v0.9.0 bundle
mcp-publisher validate bundle/server.json --offline
```

macOS 使用同时包含 Apple Silicon 和 Intel 的通用程序，Windows 与 Linux 分别使用各自的 x64 程序。可用 [MCPB CLI](https://github.com/modelcontextprotocol/mcpb) 解包并校验根目录中的清单，再用 `python3 -B tests/skills.py --server PATH` 验证当前平台的程序。

## 将未来的稳定版提交至官方目录

1. 四个平台和 MCPB 检查都通过后，另行发布匹配版本的 GitHub Release。发布工作流会附加原生包、MCPB、校验文件和 Registry 清单。已有 v0.9.0 早于该流程，仅提供原生压缩包和校验文件。
2. 核对 Release，在 `main` 手动运行 **Publish existing MCPB to MCP Registry**，填写正式版标签，保持 `publish` 未勾选。流程会下载公开附件，检查清单、下载地址和摘要，并用固定版本的官方工具离线验证。
3. 确认需要公开收录后，再勾选 `publish` 运行。流程使用 [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions) 认证仓库。完成后去[官方目录](https://registry.modelcontextprotocol.io/)核对 `io.github.wjqburning/aseprite-mcp-rs` 和版本。若中途失败，重试前先查该版本是否已收录。不要覆盖已发布的文件来修正摘要。

[官方 MCPB 包规则](https://modelcontextprotocol.io/registry/package-types)要求可公开下载的 Release 地址和 SHA-256 摘要。离线验证无法确认链接可用性或目录是否接受提交。
