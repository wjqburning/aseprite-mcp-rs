# 配置与编辑指南

[首页](../README.zh-CN.md) · [示例](examples.zh-CN.md) · [测试](testing.zh-CN.md) · [English](guide.md)

Rust 负责 stdio、参数校验、批处理、实时连接和图片预览，Lua 在 Aseprite 内执行绘图操作。单个可执行文件内嵌工具定义、脚本、桥接扩展和 API 参考。锚点和事件沿用原有的文档属性键，已有文件可以直接打开。

## 批处理和实时编辑

| `backend` | 使用场景 | 行为 |
| --- | --- | --- |
| `batch` | 按路径编辑文件 | 每次调用启动无界面编辑器，默认保存修改。支持 `save` 的工具可传 `false`。选区、撤销历史和界面状态不会跨调用保留。 |
| `session` | 后台持续编辑一张画布 | 每次将句柄传给 `sprite`，显式保存。 |
| `live` | 编辑已打开的文档，包括未保存的修改 | 需要连接 Aseprite MCP Bridge。需要确保操作作用于打开的画布时，明确指定此模式。 |
| `auto`（默认） | 自动选择可用模式 | 优先使用已连接的编辑器，否则使用批处理。 |

实时编辑时，先调用 `prepare_editor`（`kind=install_bridge`） 再启动 Aseprite，或直接调用 `prepare_editor`（`kind=launch`） 完成这两步。只有这两项操作会尝试安装缺失的扩展，已有不同版本时会报错。首次使用可能需要在 Aseprite 中确认权限，然后调用 `get_status` 检查 `live.connected` 是否为 `true`。

**升级到 0.9.0。** 已安装桥接扩展 0.2.0 的用户可以直接沿用。如果扩展版本更早，请退出 Aseprite，将旧的 `aseprite-mcp-bridge` 文件夹移到扩展目录之外备份，再调用 `prepare_editor`（`kind=launch`）。42 个工具名保持不变。若单独安装过 6 个技能，请同步更新。

**可选的 mcp-lazy 启动方式**　运行 `mcp-lazy run --idle-timeout 0 -- /absolute/path/to/aseprite-mcp-rs`。切换旧版服务前先核对占用端口的客户端和会话。同一端口只能由一个服务监听。

**只接入可信客户端。** 服务可执行 Lua 和编辑器命令、读写本机文件及使用剪贴板。工作目录不提供沙箱隔离。加载代码前，本机桥接会检查主机和来源，并通过扩展目录内的私有文件交换一次性凭据。该目录必须归当前用户所有，且不能允许同组或其他用户写入。能访问当前用户账户的进程仍在信任范围内。仅处理文件时建议设置 `ASEPRITE_MCP_PORT=0`。

**应用偏好设置**。先用 `inspect_editor` 读取当前值。若希望下次启动时保留修改，请用 `set_preference` 指定 `backend=live`，然后正常退出编辑器。批处理进程退出后不会保留应用偏好的修改。

## 安全保存

从 v0.9.0 起， `create_sprite` 和 `save_sprite` 默认拒绝覆盖其他文件，包括编号副本。确定要替换时，在顶层传 `overwrite=true`。保存当前关联文件无需此参数。此参数无法绕过已打开文档保护、磁盘版本检查和当前配置的恢复目录保护。上述限制适用于托管文件工具。自定义 Lua 和 CLI 命令可以直接访问文件系统。

Batch 的 `edit_metadata` 只允许将 `filename` 写回原路径或写到新路径。要替换其他文件，请用 `save_sprite` 并明确传入 `overwrite=true`。自定义属性、动画锚点和事件支持撤销和重做。未保存时，Live 和 Session 会阻止直接关闭。

原生元数据的每个字符串最多 65,535 个 UTF-8 字节，不允许包含空字符（NUL）。复制图层自动生成的名称也受此限制。画布和 cel 图像的宽高范围为 1–65,535，cel 坐标范围为 −32,768 到 32,767。调整画布可能导致 cel 越界，此时操作会回滚。像素宽高比分量范围为 1–255，网格原点和宽高分别遵循 cel 坐标和尺寸范围。

## 常驻无头会话

从 v0.9.0 起可用。每条 MCP 连接最多使用一个无头 Aseprite 进程和一张画布，无需桥接扩展。`auto` 不会自动选择 Session。请保持连接，将下例中的 `HANDLE` 换成首次返回的 `handle`。编辑已有完整文档时，也可从 `open_sprite` 开始。

```jsonl
{"name":"create_sprite","arguments":{"backend":"session","operation":{"kind":"blank","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"HANDLE","operation":{"kind":"png"}}}
{"name":"save_sprite","arguments":{"backend":"session","sprite":"HANDLE","file":"example.aseprite"}}
{"name":"close_sprite","arguments":{"backend":"session","sprite":"HANDLE"}}
```

- 使用新的目标路径。编辑保留在内存中，调用 `save_sprite` 正式保存。有关联文件时也可以用 `close_sprite` 并传 `save=true`。传 `discardChanges=true` 放弃修改前先确认。关闭画布后句柄失效，空闲五分钟后回收空进程。只要画布仍打开，保存后也会保留选区和撤销历史。
- 29 个工具支持 Session，具体操作见工具描述。脚本、任意命令及滤镜、界面和偏好设置、剪贴板、只打开首帧、跨文档编辑等操作请另用 Batch 或 Live。每次向进程发送请求和接收回复各限 32 MiB，单次通信沿用批处理超时。
- 编辑成功后，服务在 `ASEPRITE_USER_DIR/aseprite-mcp-recovery` 下替换私有恢复副本。`apply_batch` 每批只写一次。正式保存或明确放弃修改会清理当前草稿，导出或保存副本会保留草稿。请预留新旧两份副本所需的空间。
- 查询结果过大时，可用同一句柄缩小区域后重查。编辑返回 `resultOmitted` 时操作已经生效，请先检查画布。
- 收到 `recoveryWarning` 时操作已经执行，请勿重放。检查 `get_status.session.draft` 和 `recoveryError`。草稿被外部修改后，下一次编辑会保留外部文件并另建副本。如果恢复存储不可用，请立即另存到新路径。空白画布无法建立首份草稿时会回滚创建。
- 进程崩溃或连接断开后，在 `get_status` 的 `session.recoveryFiles` 中按句柄和最后报告的草稿后缀定位副本。列表最多显示当前配置目录中的 100 个文件，可能包含其他连接正在使用的草稿。用 `manage_snapshots`，传 `backend=batch`、`action=restore`、草稿路径 `file` 和新路径 `out`，再打开恢复的文件。仅恢复最近完成的副本，选区、撤销历史和执行中的改动可能丢失。取消请求后，已发出的操作仍可能完成。取消或超时后先核对文件和画布再决定是否重试。
- 文件保护覆盖当前服务的 Session 和已连接的 Live 标签页。断开连接的界面和其他客户端的未保存内容不可见。多客户端请选不同的输出路径。磁盘版本冲突时请重新打开或另存新文件。

使用 `edit_selection` 的 `modify` 操作时，`move_bounds` 只移动选区边界，`move_content` 移动透明图层上的选中像素和选区。源选区必须在画布内。使用 `wrap=true` 时选区固定，像素在内部循环移动。若循环移动会跨过不规则选区边界，操作会被拒绝。

## 环境变量

Windows 下会依次查找 Program Files 中的 Aseprite 和默认 Steam 目录，再检查 `PATH`。桥接扩展默认安装到 `%APPDATA%/Aseprite/extensions/aseprite-mcp-bridge`。安装时会创建仅当前用户可访问的目录。桥接会拒绝继承权限、共享权限和目录联接。重新安装前，请将不兼容的旧扩展备份到扩展目录之外。

| 变量 | 默认值和用途 |
| --- | --- |
| `ASEPRITE_PATH` | Aseprite 可执行文件路径。未指定时，macOS 下会检查系统及用户的应用程序目录、Steam 默认安装目录，也会在 `PATH` 中查找 `aseprite`。 |
| `ASEPRITE_MCP_PORT` | 默认 `41234`，仅监听 `127.0.0.1`。设为 `0` 可关闭实时桥。自定义端口需与扩展一致。端口占用时仍可使用批处理。 |
| `ASEPRITE_MCP_WORKDIR` | 相对路径的基准目录，默认为服务的当前工作目录。 |
| `ASEPRITE_USER_DIR` | 用于安装扩展的 Aseprite 用户目录。 |
| `ASEPRITE_MCP_BATCH_TIMEOUT_MS` | 每个批处理进程的总超时，含退出时间，默认 `120000` 毫秒。 |
| `ASEPRITE_MCP_LIVE_TIMEOUT_MS` | 实时调用超时，默认 `55000` 毫秒。 |

### 超时处理

内置 Lua 脚本关闭并发布完整响应后，服务端在原始时限内最多再等 2 秒让进程退出。超时会报告所处阶段，请求按失败处理，服务端回收子进程并丢弃暂存文件，不自动重试。超时或断开连接后，请先核对文件和画布再决定是否重试，尤其要注意自定义脚本和 CLI 的直接写入。

原始 `run_cli` 没有脚本完成信号。参数列表恰好为 `[]`、`["--version"]` 或 `["--help"]` 时，默认超时为 3 秒，批处理时限更短时取更短值。其他参数使用批处理时限。显式传入的 `timeoutSeconds`（1 至 600 秒）优先于上述默认值。

## Agent 技能

服务内嵌 6 个工作流。技能用于指导调用顺序，不增加工具或权限。

| 技能 | 使用场景 |
| --- | --- |
| [aseprite-workspace](../skills/aseprite-workspace/SKILL.md) | 选择实时画布或磁盘文件，创建快照，恢复到新文件。 |
| [aseprite-drawing](../skills/aseprite-drawing/SKILL.md) | 在指定图层和帧编辑像素、形状、选区和描边。 |
| [aseprite-animation](../skills/aseprite-animation/SKILL.md) | 制作补间、镜像标签，设置锚点和动画事件。 |
| [aseprite-palette](../skills/aseprite-palette/SKILL.md) | 提取、整理和重映射颜色，处理索引色板。 |
| [aseprite-inspection](../skills/aseprite-inspection/SKILL.md) | 只读检查脚底漂移、帧时长、循环衔接和帧差异。 |
| [aseprite-export](../skills/aseprite-export/SKILL.md) | 导出 PNG、GIF、精灵表或 Unreal Paper2D 图集。 |

**原生发现。** 支持 [Skills over MCP](https://skills.extensions.modelcontextprotocol.io/) 的客户端能发现 `io.modelcontextprotocol/skills` 扩展，通过 `skills/list` 或 `skills/get` 获取技能信息，使用 `resources/read` 读取 Markdown。例如，将 `{"uri":"skill://aseprite-inspection/SKILL.md"}` 分别传给 `skills/get` 和 `resources/read`。前者返回元数据及含字节数和 SHA-256 摘要的文件清单，后者返回正文。`resources/list` 也会列出这些文件。仅允许读取已内嵌的资源。

**本地发现。** 如果客户端支持本地技能，将对应版本的 6 个 `skills/aseprite-*` 文件夹复制或软链到技能目录（例如 Codex 的 `~/.agents/skills/`），并保留 MCP 服务配置。每个客户端选一种发现方式即可，避免重复条目。在新的 Codex 会话里可以试试“用 $aseprite-inspection 检查走路动画循环时脚底有没有漂移，保留原文件不动”。

## 工具参数与迁移

原有 89 项操作整合为 **42 个公开工具**。升级时请一起更新脚本、权限列表和本地 Skills，再刷新客户端的工具列表。[迁移对照表](../MIGRATION.md) 列出了每个旧名称的去向。

分组工具用 `operation.kind` 选择操作，具体参数放进同一个 `operation` 对象。共用的 `backend`、`sprite` 和 `save` 按工具定义放在外层。单独的工具仍用平铺参数。例如，单独绘制像素用 `draw`，传入 `operation.kind="pixels"`。在 `apply_batch` 中，步骤用 `tool="draw.pixels"`，像素数据放进 `args`。

查询与写入使用不同入口。例如 `preview` 只返回预览，保存 GIF 用 `export_assets`。脚本、菜单命令和命令行各自独立授权。

公开工具名用小写 `snake_case`，动作在前，例如 `create_sprite`、`inspect_sprite`。`draw`、`preview` 和 `undo_redo` 保留简短写法。组内操作省去工具名已表达的部分，例如 `edit_layers` 用 `kind=add`，`draw` 用 `kind=pixels`。

**Live 对话框**　有人在编辑器前操作时，可用 `show_dialog` 提问。无人值守时，请先在会话中收集输入。默认等待 300 秒，可用 `timeoutSeconds` 指定 1 至 3600 秒。返回的 `values` 以字段 ID 为键，点击按钮后还会返回对应的 `button` 文字。超时后对话框自动关闭并返回 `timedOut=true`。仅在用户明确点击预期的确认按钮后继续。如果客户端的超时时间更短，它可能先于对话框结束等待。

## 保存与导出

**保存文件。** 服务会先核对磁盘上的写入结果，再报告成功或执行 `save=true` 的关闭请求。新画布请先指定文件名保存。写入和批处理编辑期间，服务会锁定输出目录。若目录忙，请等待另一个操作完成并重新核对文件。手工编辑、自定义脚本和其他程序仍可独立写入。

图片、图集、调色板、选区蒙版和剪贴板图片都先写入临时目录。导出不能覆盖原稿或已连接编辑器中的打开文档。检查范围包括硬链接和序列中的每个编号文件。GIF、Paper2D 和快照导出只允许新建文件，其他导出仍可替换无关的已有文件。服务会检查各个目标路径，再替换文件。替换失败时会尝试恢复旧文件。进程崩溃仍可能中断多文件写入。图集图片和 JSON 必须使用不同文件。`filenameFormat` 请使用固定目录，把帧占位符放在文件名中。批处理导入图集需要指定 `saveAs`。

实时保存会先生成副本，所有目标文件都写入后，Aseprite 再通过一次临时保存更新画布的保存状态。这会额外占用临时空间。如果期间画布内容发生变化，服务会提示文件已写入，并保留新修改的未保存状态。

Live 返回 `saveConflict` 时，请保留标签页并另存到全新的原生文件。重连后 MCP 仍会阻止普通关闭，直到另存成功或明确放弃修改。通过符号链接打开时会同时保护链接名、实际路径和文件身份。多文件导出回滚时会保留外部修改过的文件，错误消息中会列出保留的备份路径。

- 可编辑原稿请保存为 `.aseprite` 或 `.ase`。单帧、单个可见图层且图层不透明度为 100% 的普通 PNG 仍可直接修改像素。保存会合并图层或丢失编辑信息时，请另存为新的原生文件。只需要合成图时，用 `export_assets` 或 `save_sprite` 加 `copy=true`，写到其他路径。`close_sprite(save=true)` 保存失败会保留画布。
- 桥接已连接时，批处理不能覆盖已打开的文档。离线批处理无法查看编辑器标签页。实时保存会核对 MCP 打开或上次保存时记录的磁盘版本。文件已变化、已删除或缺少版本记录（如手动打开的画布）时，请另存到新的 `.aseprite` 路径，再对比两份文件。检查依据包括文件标识、大小和时间戳，无法阻止其他程序同时写入。
- 标签页改名后，成功保存前仍校验原始磁盘版本。实时导出和跨画布复制只关闭本次临时打开且未修改的输入。
- 文档保存和批处理自动写回必须在指定路径生成单个文件。需要编号 PNG 序列时，使用 `export_assets` 或给 `save_sprite` 传入 `copy=true`，从 `files` 读取实际路径。实时保存、复制和导出都会检查目标是否与已打开的画布冲突，包括序列中的每个文件。

### 精灵表和预览

- 精灵表的图层和标签筛选必须唯一匹配。指定父组会保留子层的隐藏状态，需要隐藏子层时请单独指定。
- 导入图集会从磁盘读取已保存的图片，另建画布。需要包含未保存的修改时，请先保存原图。创建失败时仅清理本次新建的画布，修改元数据失败时保留原文件名。

PNG 预览只渲染指定的裁剪区域，最多 16 兆像素，单边不超过 65,535 像素。`maxSize` 限制返回图片的最长边，大图会按比例缩小。

## 编辑保护

**编辑范围。** 实时查询结束后会恢复原来的标签页、图层和帧，查询失败也一样。遇到重名图层，请使用唯一路径或序号。绘制和清除像素时会检查父组锁定状态。使用 `useSelection=true` 清除像素前必须建立选区。删除帧时只用一种方式指定范围，帧号不能重复。移动带单帧标签的帧时，标签和属性会一起移动。

### 图层、画格和帧

- 复制到已有画格需要 `overwrite=true`，会替换整格。修改共享元数据或位置前先解除链接。父组锁定时先解锁父组。删除瓦片集前先解除地图图层对它的引用。
- 用 `edit_cels`（`kind=update`）设置 `toFrame` 移动 Cel 时，默认拒绝覆盖已有内容。确定要替换目标时，在 `operation` 内传 `overwrite=true`。批量操作中的 `edit_cels.update` 遵循相同规则。
- 换色或清除像素时，须包含共享图像的全部帧。只编辑其中一帧时，先用 `edit_cels` 的 `kind=links, action=unlink` 解除关联。复制瓦片画格要求两层共用同一瓦片集。切换瓦片集前，图层必须没有画格。
- 遇到同名标签或切片时，请在支持序号的操作中使用从 1 开始的序号，或先改名。标签起始帧不能晚于结束帧。向下合并会检查两层及其子层的锁定状态，拼合前需要解锁所有图层。
- 局部选区操作要求当前会话已有选区。替换属性必须传 `values`，清空时显式传 `{}`。帧时长范围为 1 至 65535 毫秒。填色会按需扩展已有画格，范围限于画布。索引色替换时指定的不透明度是绝对值。
- `draw.text` 使用 `measureOnly=true` 时只测量文字。仅含测量和查询的批量操作也不会写回文件。在空帧绘制像素后，撤销一次即可恢复原状。

### 瓦片和调色板

- 切片和瓦片集请使用唯一名称。移动图层前请解锁原组和目标组。缩减调色板时会检查透明色和画格、瓦片中使用的索引。导入图片时只检查裁剪区域内的颜色。
- 禁止把画格复制到自身，或删除含锁定子层的组。瓦片地图先校验整次输入，再一次提交。请使用已有的瓦片编号，填 0 清除，行数据中的 `-1` 或 `null` 表示跳过。读取图例时按 Unicode 字符计数。
- 导入索引色图片时使用源调色板，索引色目标需要有对应颜色。关联画格共享的图像只换色一次，背景层上的透明索引仍显示为可见色。颜色索引必须是调色板范围内的整数。渐变可以从调色板末尾开始追加。
- 复制索引色 Cel 时按颜色精确匹配，透明色单独映射。目标调色板缺少颜色时，请先补齐。调色板去重会保留透明色槽，删除颜色时不会把可见色映射到透明色槽，也不允许直接删除该槽。
- 用 `edit_palette`（`kind=entries`、`action=move`）移动颜色时，用不重复的 `indices` 和目标位置 `to`，或用含首尾的 `from`、`to` 范围和目标位置 `at`。位置从 0 开始，目标位置指移动后整组颜色的首个索引。

## 来源和许可

Rust 服务使用 MCP Rust SDK（rmcp）、yaml_serde、jsonschema、Tokio、tokio-tungstenite、image 和 gif。版本见 [Cargo.toml](../Cargo.toml) 和 [Cargo.lock](../Cargo.lock)。

工具定义由 [shin2344234/aseprite-mcp 0.1.1](https://github.com/shin2344234/aseprite-mcp) 的工具清单转换，沿用其 Lua 运行时、桥接扩展、命令和偏好数据，修正了多边形选择行为。原 MIT 声明见 [LICENSE](../LICENSE)。内嵌的 [Aseprite API 文档](https://github.com/aseprite/api) 保留[独立许可](../data/api/LICENSE.txt)。本项目不含 Aseprite 应用程序。

## 草稿审阅和增量 PNG（未发布）

图块的公开属性和数据变化会计入 `metadataChanged`。Live 重新打开相同路径的文档时，独立预览和编辑反馈都会重新发送完整预览图。

用同一条 MCP 连接，从磁盘上最后保存的原稿创建独立的 Session 画布。Live 标签页里的未保存内容不会进入草稿。下面依次用返回的 handle 和 reviewId 替换 H、R。

```json
{"name":"open_sprite","arguments":{"backend":"session","draft":true,"file":"hero.aseprite"}}
{"name":"draw","arguments":{"backend":"session","sprite":"H","operation":{"kind":"pixels","frame":1,"pixels":[{"x":1,"y":1,"color":"#22aa44"}]}}}
{"name":"preview","arguments":{"backend":"session","sprite":"H","operation":{"kind":"png","frame":1}}}
{"name":"inspect_metadata","arguments":{"backend":"session","sprite":"H","operation":{"kind":"snapshot_diff","action":"review"}}}
```

向用户展示原稿路径、预览图和可见画面、帧时长、画布、标签、锚点、事件的变化。还要检查 `layerChanges`（含隐藏图层的图块）、`paletteChanged`、`metadataChanged` 和 `limitations`。图层按堆叠位置比较。`celsChanged` 会反映全透明像素下保存的 RGB 变化。`changedFields` 列出变动的图层字段，`omittedFields` 标出需单独查看的属性和过长的值。遇到列表截断或省略名称时，单独检查相关图层。图块集里的图像、色彩配置和扩展私有属性不在完整比较范围内。快照比较和审阅都按块扫描整个时间轴，完成审阅才签发 ID。导出和创建快照会保留 ID。等待用户选择替换整个原稿、另存或放弃。

用户明确同意用这一版替换原稿后，再调用

```json
{"name":"save_sprite","arguments":{"backend":"session","sprite":"H","reviewId":"R"}}
```

- **写回**会立即执行。客户端或 Agent 负责在会话中取得同意，服务端校验审阅版本，无法独立核实人工同意。继续编辑、撤销、重新审阅、关闭或断开会话都会使旧编号失效。使用有效编号发起写回后，即使遇到冲突也需重新审阅。启用 Live 时，需保持连接并关闭原稿标签页。纯无头环境（端口 0）无法检查其他编辑器，请自行核对未保存内容。
- **另存**时用 `save_sprite` 指定全新的原生文件路径，省略 `reviewId`，后续按普通文档编辑。仍会检查版本冲突、别名、恢复文件和打开的标签页。外部修改过原稿时，先另存，再比较两个版本。
- **放弃**时用 `close_sprite` 并指定 `discardChanges:true`。若保存确认期间文件发生变化，保留恢复副本并将画布另存到新路径。断连后先核对磁盘和 `get_status.session.recoveryFiles`，已发送的写回可能已经完成。恢复副本只保留作品，恢复到新路径无法继承审阅编号。

若 `get_status.session.saveConflict` 为真，先检查 `conflictFiles`。当前连接会继续保护原稿和另存目标，包括改名后的文件和硬链接。请保留恢复副本，另存到全新原生文件或明确放弃。重新审阅无法解除这种冲突。

增量预览需要指定非空图层，预览合成图时省略 `layer`。能拼接 PNG 的客户端可在 `preview` 中指定 sprite、单帧、`kind:"png"` 和 `operation.delta:"start"`，也可在编辑时使用含预览的 `feedback.delta:"start"`。保存解码图像，下次传回 `delta.id`，编辑响应中该字段位于 `feedback.preview` 下。full 替换整图，patch 要先核对 base，再按从零开始的显示像素 bounds 覆盖全部 RGBA 字节，包括透明像素。unchanged 仅返回文本。每次都更新编号。丢包时单独请求 start 预览，切勿重放编辑。每条连接保留一张基图，60 秒过期。目标或显示参数变化时重新返回完整图。默认仍发完整图。见[测量方法](benchmark.zh-CN.md)。

## 编辑保护与复用检查

- Live 中先用 `inspect_sprite` 的 `info` 操作读取数字文档 ID 和 `revision`。调用支持反馈的编辑、撤销重做、保存或关闭时，将两者分别传给 `sprite` 与 `expectedRevision`。操作依赖当前标签页、图层或帧时，还可将 `contextRevision` 传给 `expectedContext`。发生冲突或桥接重连后重新读取。检查依赖编辑器变化事件和当前操作位置，不涵盖任意 Lua 和命令。
- 为每次写入指定唯一的顶层 `requestId`，丢失应答后用同一 ID 调用 `get_status`。排队中（`queued`）取消会记为 `cancelled`，不会执行。若决定重新提交，请使用新 ID。执行中（`running`）取消等待后操作仍可能完成。相同请求可回放已缓存的结果，参数不同时拒绝执行。记录只在当前 MCP 进程中保留，完成后 10 分钟过期，最多 1,024 条、共 16 MiB，单次结果最多缓存 256 KiB。容量不足时拒绝新的带编号写入。状态未知、重启或记录过期后，先核对文件或画布，再决定是否重试。
- 用 `export_assets` 保存规范，传 `operation={"kind":"style","file":"hero.json","profile":{"width":32,"height":32,"padding":1,"hardAlpha":true,"maxColors":16,"palette":["#20263A","#73C26B"]}}`。只允许写新文件。对不同素材调用 `analyze_frames` 并传 `operation={"kind":"style","file":"hero.json"}`。对每个实际画格只检查一次合成画面中的可见 RGB 颜色，往返播放和重复帧号不会重复计数。最多列出 16 个违规色样。
- 用 `analyze_frames` 预览修复，传 `operation={"kind":"validate","planRepairs":true,"minDurationMs":20,"maxDurationMs":1000}`。从 `repairPlan` 选取要修改的项，作为 `edit_animation` 的 `kind=repair` 操作的 `changes` 数组。每项包含 frame、expectedMs 和 durationMs。原时长已变化时整批拒绝，已修正的帧跳过。空帧和重复帧只报告。

PNG 存在插件属性时需要另存为原生格式。回滚或撤销后，只要画布重新符合单层 PNG 的保存条件，就可以继续保存。重做恢复属性时，保护也随之恢复。

### 从参考图建立风格规范

1. 在参考素材上调用 `analyze_frames`，传入 `{"kind":"derive_style","frames":[1,2]}`。可改用一个 `tag`，默认检查全部帧。核对返回的 `profile`，再用上面的 `export_assets` 保存。色板取所有可见 RGB 的并集，超过 256 色或全部为空会拒绝提取。非空帧决定比例和边距。只有同一颜色在每个非空帧的轮廓上均占过半时，才会建议描边色。纯色填充也可能符合这个条件。
2. 对待检查素材调用 `analyze_frames` 的 `style`。可选规则包括八邻域孤立像素上限 `maxIsolated`、亮度级数上限 `maxTones`（按 0.299R + 0.587G + 0.114B 四舍五入）、可见包围框宽高比 `minAspect` 和 `maxAspect`。描边用 `outlineColor`、`outlineWidth`（向内 1 至 4 像素，默认 1）和 `minOutlineCoverage`（匹配比例，默认 1）。按上下左右到透明像素或画布外的距离测量，包含透明孔洞。空帧不检查轮廓和比例，可另用 `validate` 检出。
3. 用 `analyze_frames` 传入 `{"kind":"compare_style","reference":"hero.aseprite","referenceFrame":1,"frame":1,"scale":4}`。磁盘参考图和当前帧左上对齐，右侧差异图用绿、红、黄分别表示新增、移除和颜色或透明度变化。请能看图的 Agent 对照比例、描边、光源和明暗分区，区分姿势差异。轮廓交并比只衡量空间重叠。服务本身不调用外部模型。
4. 用 `preview` 传入 `{"kind":"style","file":"hero.json","frame":1,"fixes":["palette","outline","isolated"]}`。默认的 `repair` 只处理违规项。规范允许保留部分孤立点时，程序无法判断该删哪些，会保留并提示。若要统一所有描边或清除全部孤立点，明确选择 `"strategy":"normalize"` 并重新预览。描边优先于最近 RGB 映射，着色保留透明度。检查原图、结果、差异图和 `remainingIssues`。默认修正引入新违规时会阻止导出。
5. 确认 `canExport` 为真后，用同一后端、素材、帧和修正选项调用 `export_assets`。将 `kind` 改为 `correct_style`，加上返回的 `previewId` 和 `"out":"candidate.png"`。素材或规范有变，请重新预览。仅新建单帧合成 PNG，保留图层、原文件和已有输出。

编号静态图默认只读单张。按需对目标启用 `sequence=true`，对磁盘参考图启用 `referenceSequence=true`。原生动画保留多帧。规范文件中的字段名必须唯一。大图预览会自动缩放，`sampleStep` 大于 1 时一个显示像素可能合并多处差异。统计和导出均使用原始分辨率。

Live 风格操作通过硬链接和软链接也会读取已打开的画布。若匹配多个画布，或路径指向已打开序列的后续成员，请指定画布 ID、帧号和 `sequence=true`。对照用的参考图始终从磁盘读取。服务根据打开时的帧数保护连续编号的原始路径，文件移走后仍生效。手动跳选的不连续序列请使用独立输出目录，Aseprite 不会返回各帧的完整路径。

默认修正先清理不允许的孤立点和映射颜色，再重新判断是否需要描边。新增违规 `newViolations` 或已有违规恶化 `worsenedViolations` 都会阻止默认导出。显式选择统一处理时仍会报告这两项，需要单独预览。

## 素材处理与引擎交付

启动时传入工具集，例如 `aseprite-mcp-rs --tools drawing,animation` 或 `mcp-lazy run --idle-timeout 0 -- aseprite-mcp-rs --tools base`。默认 `all` 保留 42 个工具原名。`base` 提供文档管理、检查和预览。`drawing`、`animation`、`export` 在基础工具上增加对应功能，可用逗号组合。直接调用和批量步骤都会拒绝未启用的工具，依赖缺失的 Skills 也会隐藏。工具集只精简上下文，不提供权限隔离。

- `draw.reference` 接受 RGB 或索引色参考图、透明 RGB 图层、帧、目标宽高和十六进制 RGB 色板。可用 `background` 与 `tolerance` 去掉与边缘四连通的背景。按透明度加权平均颜色，再按 `alphaThreshold`（默认 128）判定透明度并匹配最近的色板颜色。仅支持缩小，透明像素也会覆盖目标矩形。
- `analyze_frames.foot_slide` 检查脚部图层在 `groundY` 行的连续接地位置。指定有符号行进量 `travelX` 与像素容差 `tolerance`。透明索引和完全透明的调色板颜色均不算接地。腾空、跳帧会中断比较，无可比较帧对时返回 `unknown`。结果受轮廓变化影响，需结合时间轴判断。
- 用 `preview.directions`，传 `prefix="walk"` 和 `directions=4` 或 8，从北向顺时针查看各标签的播放首帧 `previewFrame`。反向标签从范围末帧开始。空缺方向需手绘。核对非对称装备后，用 `edit_animation.directions` 加 `generate=["west"]` 从 `walk_east` 镜像生成西向。已有标签不会覆盖。
- 用 `preview.propagate` 传修改前帧 `baseFrame`、修改后帧 `sourceFrame`、修改后帧的矩形 `rect`、透明 RGB 图层 `layer`、锚点名 `anchor` 和目标 `frames`。对照每帧修改前后预览，选定目标后调用 `edit_animation.propagate`。跳过关联画格和无法对齐的帧，仅改动仍匹配原图的像素。Live 建议同时传入修订标识。
- `export_assets.pack` 的 `file` 必须指向新目录。主素材使用指定后端，最多 31 个 `additionalFiles` 通过 Batch 读取磁盘内容。`engine` 可选 `generic`、`godot` 或 `unity`。`manifest.json` 引用 PNG 和元数据，片段格子从 0 计数，时间单位为毫秒，轴点按左上角原点归一化。可传每帧都有的 `pivotAnchor`。重复次数为 0 时循环，正数导出单次播放片段，有限次重复由游戏调度。

Godot 4 将目录放入项目，打开场景，在 AnimationPlayer 选择片段。Unity 资源包默认自动排版，每边最多 8192 像素，总计最多 8 兆像素。指定 `columns` 时必须符合限制，否则在生成目标目录前报错。Unity 6 将目录放入 Assets，审核随包附带的导入器文本后，复制一份到 `Assets/Editor/AsepritePackImporter.cs`。选中清单，执行 **Assets → Import Aseprite Pack**。导入器转换为左下角原点，在新的 Generated 目录写入精灵和片段。再次导入需使用新目录。

### 保护原有数据

- 读取、无需修改的时长修复、原地移帧和属性值未变的操作，单独或组合执行时都会保留重做历史，磁盘文件保持不变。批次中有实际改动时仍会统一保存一次。参考图与目标文件必须独立，指向同一文件的链接也会被拒绝。
- 移帧时，标签、锚点和事件会随原画格移动。Aseprite 的标签必须连续，移帧会拆分标签时会拒绝操作。若确实需要改变片段包含的画格，请先明确调整标签范围。
- 在编辑器里直接改动时间轴后，用 `inspect_metadata.anchors` 和 `inspect_metadata.events` 的 `action=list` 检查标记。增删帧、移帧、镜像和图集导出会拒绝越界标记及同一轨道内同帧同名的重复标记。对齐时检查锚点轨道。确认失效后，用 `edit_animation_tracks` 的 `action=delete` 指定名称和帧号删除。遇到重复记录，请先检查原始属性，在副本上明确修正整个列表。帧号仍在范围内但内容已错位的标记无法自动识别。
- 索引图增删帧、移帧和镜像时，按画格最终位置的调色板精确匹配使用中的 RGBA 颜色。缺少匹配颜色，或需要改写锁定、关联画格的像素时，整笔操作取消。镜像标签和图块会保留插件属性。复制最多支持 256 个命名空间，原生文件扩展目录上限为 1 MiB。
- 帧时长按 1 至 65,535 的整数毫秒写入并回读核对。画布外的锚点仍可用于对齐，只要目标矩形在画布内。镜像或对齐时，若坐标相减会超出有符号 64 位整数范围，操作会被拒绝。
- 写入属性时会在请求去重前递归拒绝 null、空数组和超出有符号 64 位范围的数值。最小整数请用整数形式传入。绝对值达到 2^63 的浮点数可能来自越界整数舍入，也会被拒绝。更大的标识符请用字符串。
- Unity 会在 Generated 目录里为每张图集多存一份 PNG，只修改副本的导入设置，保留原图及其 .meta 文件，也不会一并保存其他资源。
