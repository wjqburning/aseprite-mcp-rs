# 用 AI 智能体无头编辑像素画

Aseprite MCP RS 可以在后台保留一张画布，让智能体连续绘制，期间无需打开窗口。v0.9.0 的 42 个工具中有 29 个支持 Session，选区和撤销历史可以跨调用保留。

## 准备环境

1. 单独安装 [Aseprite](https://www.aseprite.org/)。实际绘画由后台运行的编辑器完成，Session 无需安装 Live 桥接扩展。
2. 从 [GitHub Releases](https://github.com/wjqburning/aseprite-mcp-rs/releases/latest) 下载当前平台的压缩包和同名 `.sha256` 文件。按[安装说明](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/clients.zh-CN.md#平台支持)校验后解压，保存在固定位置。
3. 通过 stdio 接入 [Codex](../codex/) 或 [Claude Code](../claude-code/)。调用 `get_status`，检查 `batch.version`。服务可执行命令、读写文件和访问剪贴板，请只连接可信客户端。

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
