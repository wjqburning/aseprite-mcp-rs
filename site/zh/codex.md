# 在 Codex 中使用 Aseprite

把 Aseprite MCP RS 的可执行文件注册为本地 stdio 服务。接通后先让 Codex 只读检查一份动画，确认文件路径和编辑器版本正确。

## 配置服务

先[安装编辑器和服务端](../headless/)。在 `~/.codex/config.toml` 中加入以下配置，已有同名条目就直接修改。将示例路径换成安装后的服务端可执行文件绝对路径。Windows 可用 `C:/Tools/aseprite-mcp-rs.exe` 这样的路径。

```toml
[mcp_servers.aseprite-mcp]
command = "/absolute/path/to/aseprite-mcp-rs"
```

`command` 指向 MCP 服务端。服务端找不到 Aseprite 时，在 `[mcp_servers.aseprite-mcp.env]` 下设置 `ASEPRITE_PATH`。macOS 的编辑器路径应以 `Aseprite.app/Contents/MacOS/aseprite` 结尾。参见 [Codex MCP 配置](https://developers.openai.com/codex/mcp/)。

## 验证一次真实调用

新建 Codex 会话，把 [Moonrun 原稿](/aseprite-mcp-rs/assets/moonrun.aseprite) 放到工作目录，输入以下提示。

> 调用 get_status，再用 Batch 模式的 inspect_sprite 检查 moonrun.aseprite。报告画布尺寸、帧数和各帧时长。不要编辑或保存。

预期为 **192 × 54 像素、24 帧、每帧 80 毫秒**。能列出服务却找不到文件时，改传原稿的绝对路径。连续编辑时请明确指定 [Session](../editing-modes/)。

## 添加工作流

使用本地技能时，把同版的六个 `skills/aseprite-*` 目录放入 `~/.agents/skills/`。试试用 `$aseprite-inspection` 检查同一份动画。启用其他发现方式前，先了解[技能如何加载](../skills/)。
