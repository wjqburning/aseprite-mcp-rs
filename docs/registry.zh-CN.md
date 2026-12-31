# MCPB 打包和官方 Registry 收录

[English](registry.md) · [构建流程](../.github/workflows/ci.yml) · [分发流程](../.github/workflows/registry.yml)

Aseprite MCP RS 是本地 stdio 服务，需单独安装 Aseprite。MCPB 仅包含服务端可执行文件、清单和许可声明。工具和技能内嵌在程序中。客户端需支持二进制扩展、平台命令覆盖和可执行权限。此包未经签名。客户端无法安装时，请用[原生压缩包](clients.zh-CN.md)。

## 只构建和验证

在可信分支手动运行 **CI → Run workflow**。四个平台全部通过后才会组装 MCPB。从 `package-mcpb` 下载包、SHA-256 文件和 `server.json`。预览中的下载链接指向未来的正式发布。手动运行 CI 不上传 Release 附件，也不提交注册。

本地复现时，把同一提交的四个平台原生压缩包和各自的校验文件放在同一个 `packages` 目录。macOS 使用 `lipo`，Linux 使用 `llvm-lipo`。将示例标签替换为对应的稳定版本，使用新的输出目录。

```sh
python3 -B scripts/mcpb.py v0.10.0 packages --output bundle
python3 -B tests/mcpb.py v0.10.0 bundle
python3 -B scripts/mcpb.py v0.10.0 bundle
mcp-publisher validate bundle/server.json --offline
```

macOS 使用同时包含 Apple Silicon 和 Intel 的通用程序，Windows 与 Linux 分别使用各自的 x64 程序。可用 [MCPB CLI](https://github.com/modelcontextprotocol/mcpb) 解包并校验根目录中的清单，再用 `python3 -B tests/skills.py --server PATH` 验证当前平台的程序。

## 正式版自动分发

正式版的四个平台和 MCPB 全部通过验证、附件上传完成后，CI 调用 [Sync MCP Registry and Homebrew](../.github/workflows/registry.yml)。预发布版本和普通 CI 不会对外分发。

- [官方 MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.wjqburning%2Faseprite-mcp-rs/versions/latest) 通过 [GitHub OIDC](https://modelcontextprotocol.io/registry/github-actions) 登记同一份 MCPB。流程会核对正式版清单、下载地址和 SHA-256，已有的同版本记录必须处于活跃状态且内容一致。
- [Homebrew Tap](https://github.com/wjqburning/homebrew-tap) 使用同一正式版的 Apple 芯片和 Intel 压缩包。生成公式前校验两个归档。主仓库的 Actions Secret `HOMEBREW_TAP_SSH_KEY` 对应仅在 Tap 仓库启用写入的部署密钥。公式变更后，Tap 会测试两种架构的安装。已安装的用户运行 `brew update` 和 `brew upgrade wjqburning/tap/aseprite-mcp-rs` 更新。

失败时先查看出错的任务。可在 `main` 手动运行上述工作流，填写正式标签并保持 `publish` 未勾选，只验证不写入。勾选后重试两项同步。内容一致时跳过写入，版本冲突或回退时停止。不要替换已发布的附件。

## crates.io

`Cargo.toml` 中的版本号用于服务端、内嵌 Lua 运行时、原生压缩包、MCPB、`server.json` 和 Cargo 包。升级时一并更新清单和 `Cargo.lock`。GitHub Release 标签必须与这个版本号加 `v` 前缀后的结果完全一致。桥接扩展仍使用自己的版本号。

### 只验证，不发布

在工作区干净的提交上，用稳定版 Rust 运行以下命令。

```sh
python3 -B tests/crate.py
cargo publish --locked --dry-run --registry crates-io
```

测试在 `target/crate-check` 目录中执行 `cargo package --locked`，检查归档文件并将解包后的源码安装到临时目录，通过 stdio 核对服务版本、工具和技能。第二条命令只用于尚未发布的版本。两条命令都不会上传包。两份 README 都应保留可见的 `mcp-name` 标识。[MCP Registry](https://modelcontextprotocol.io/registry/package-types) 通过渲染后的文本验证 Cargo 包归属。当前 Registry 流程仍只登记 MCPB。

### 首次发布和后续自动化

1. 暂不设置仓库变量 `CRATES_IO_TRUSTED_PUBLISHING`。待包含本次改动的稳定版获准发布到 GitHub，四个平台、MCPB 检查和附件上传均成功后，使用该标签对应的干净工作区。原 v0.9.0 标签早于本流程。
2. 用 `python3 -B scripts/release.py "$(git describe --tags --exact-match HEAD)"` 核对标签，并执行上面的验证。[crates.io 首次发布需要 API 令牌](https://crates.io/docs/trusted-publishing/)。另行确认发布后，在本地使用短期令牌执行 `cargo publish --locked --registry crates-io`。用完撤销，不提交到仓库或写入 GitHub Secrets。
3. 核对已发布的版本，将 `cargo install --locked aseprite-mcp-rs --version "=X.Y.Z"` 中的版本号换成实际值并测试。在 crate 的 Trusted Publishing 设置中授权 GitHub 仓库 `wjqburning/aseprite-mcp-rs`，工作流文件名填 `ci.yml`，环境留空。然后将 GitHub Actions 仓库变量 `CRATES_IO_TRUSTED_PUBLISHING` 设为 `true`。
4. 后续稳定版上传附件成功后，CI 会核对标签、预演发布，再通过 OIDC 申请短期令牌。推送、PR、手动 CI 和预发布版本均不会发布到 crates.io。

若发布失败，先核对 crates.io 是否已有该版本。确认未发布后，排除故障，仅重跑同一发布提交中失败的发布任务。不要重新上传附件或覆盖已发布版本。删除仓库变量即可停用自动发布。
