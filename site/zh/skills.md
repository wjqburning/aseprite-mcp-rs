# 用 Skills over MCP 指导像素画工作流

Aseprite MCP RS 内置六份技能指南。智能体可以先读取相关步骤，再选择工具。技能不授予额外权限，工具总数仍为 42 个。

## 按任务选择技能

| 技能 | 示例任务 |
| --- | --- |
| `aseprite-workspace` | 修改前为当前画布建立快照。 |
| `aseprite-drawing` | 在指定图层画一个像素并读回。 |
| `aseprite-animation` | 把走路动画镜像到新标签。 |
| `aseprite-inspection` | 检查脚掌着地时是否滑动。 |
| `aseprite-palette` | 在指定帧范围内重映射两种颜色。 |
| `aseprite-export` | 按标签导出到 Paper2D。 |

## 通过 MCP 发现技能

先检查客户端是否支持 [Skills over MCP 扩展](https://skills.extensions.modelcontextprotocol.io/)。服务端会声明 `io.modelcontextprotocol/skills`。调用 `skills/list` 并传入 `{}`。把下列参数先传给 `skills/get` 获取文件清单，再传给 `resources/read` 读取 Markdown。

```json
{"uri":"skill://aseprite-inspection/SKILL.md"}
```

清单包含字节数和 SHA-256 摘要。`resources/list` 也会列出这六个文件。即使客户端可以列出工具，也要单独确认它能否自动加载技能。

## 使用本地技能目录

如果客户端支持本地技能，可把同版发布包里的六个[技能目录](https://github.com/wjqburning/aseprite-mcp-rs/tree/main/skills)复制或软链到客户端的发现目录。保留 MCP 服务配置，每个客户端选一种发现途径，防止重复加载。在 Codex 中可以用[示例动画](../animation/)尝试以下请求。

> 用 $aseprite-inspection 检查 moonrun.aseprite 的循环衔接。如果有问题，报告相应帧号，保留原稿不动。
