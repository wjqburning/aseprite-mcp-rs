# 在 Claude Code 中使用 Aseprite

Claude Code 可以通过 stdio 启动 Aseprite MCP RS。使用用户级配置后，本机不同项目都可以调用这项服务。

## 注册可执行文件

[安装两个程序](../headless/)，将命令中的路径换成服务端绝对路径。保留引号以支持带空格的目录。若已有同名配置，先用第二条命令查看现有条目。

```sh
claude mcp add --transport stdio --scope user aseprite-mcp -- "/absolute/path/to/aseprite-mcp-rs"
claude mcp get aseprite-mcp
```

检查启动命令是否指向安装后的服务端程序，Windows 需包含 `.exe`。若只想在一个项目中使用，请查看 [Claude Code 的作用域说明](https://code.claude.com/docs/en/mcp)。

## 让 Claude 预览循环衔接

把 [moonrun.aseprite](/aseprite-mcp-rs/assets/moonrun.aseprite) 放进工作目录并启动 Claude Code。用 `/mcp` 检查连接，核对工具请求的权限。

> 调用 get_status。用 backend=session 打开 moonrun.aseprite，用同一句柄依次预览第 24 帧和第 1 帧的 PNG。描述过渡效果，关闭未修改的画布。

应看到同一场景中狐狸的两张预览图。Aseprite 窗口可以保持关闭。需要量化结果时参阅[动画检查](../animation-checks/)。

## 预览失败时怎么处理？

若缺少 `batch.version`，检查服务环境中的编辑器路径。若句柄失效，先查看恢复文件，确认有无未保存的修改。这个只读示例可直接重新打开原稿获得新句柄。
