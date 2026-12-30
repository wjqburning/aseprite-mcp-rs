# 如何选择 Batch、Session 和 Live

单次文件操作用 Batch，在后台反复编辑一张画布用 Session，要看到用户正在编辑的内容用 Live。默认 auto 优先连接 Live，未连接时使用 Batch。

## 每次操作的目标

| 模式 | 传给 `sprite` 的值 | 保留的状态 |
| --- | --- | --- |
| `batch` | 文件路径 | 默认保存文件修改，每次调用后编辑器进程退出。 |
| `session` | 服务返回的句柄 | 每条连接保留一张画布、选区和撤销历史，需显式保存。 |
| `live` | 已打开的文档 ID | 修改留在图形界面中，包含未保存的内容，需显式保存。 |

需要精确指定目标时，每次都传入模式。Batch 预览读取磁盘版本。如果用户刚在窗口里添了几笔，这些内容可能只有 Live 能看到。

## 查看尚未保存的作品

1. 连接 [Live 桥接扩展](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/guide.zh-CN.md#批处理和实时编辑)，确认 `get_status.live.connected` 为真。同一桥接端口只能由一个服务监听。
2. 调用 `inspect_editor`，传入 `backend=live` 和 `operation.kind=sprites`。核对目标文件，再按文档 ID 预览。
3. 修改前询问用户。高风险改动前把原生快照存到新文件，确认结果后再显式保存。

## 保护未保存的修改

写入超时后先检查目标，避免重复执行。Session 句柄只属于当前连接，关闭画布后失效。没有文档的进程空闲五分钟后退出。遇到磁盘版本冲突时，重新打开文件或另存到新路径。[查看预览耗时对比](../benchmark/)。
