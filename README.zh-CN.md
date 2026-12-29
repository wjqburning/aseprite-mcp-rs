# aseprite-mcp-rs

[English](README.md) · **简体中文**

本地运行的 Aseprite [模型上下文协议（MCP）](https://modelcontextprotocol.io/) 服务。通过 **42 个工具**，你可以直接编辑磁盘文件或已打开的画布，比较帧差异、生成 GIF 动画预览，还能为 Unreal Engine 导出精灵图集。

Rust 负责 stdio、参数校验、批处理、实时连接和图片预览，Lua 在 Aseprite 内执行绘图操作。单个可执行文件内嵌工具定义、脚本、桥接扩展和 API 参考。锚点和事件沿用原有的文档属性键，已有文件可以直接打开。

## 快速上手

**1. 构建服务。** 单独安装 Aseprite，使用稳定版 Rust 和 Cargo 在仓库根目录构建。运行服务无需 Go 或 Node.js。

```sh
cargo build --release --locked
```

**2. 配置 MCP 客户端。** 通过 stdio 启动 `target/release/aseprite-mcp-rs`，填写**绝对路径**，无需参数。使用 `mcpServers` 配置的客户端可参考下例，替换其中的路径。

```json
{
  "mcpServers": {
    "aseprite-mcp": {
      "command": "/absolute/path/to/aseprite-mcp-rs/target/release/aseprite-mcp-rs"
    }
  }
}
```

**3. 检查连接。** 在客户端调用 `get_status`，确认可执行文件路径、`batch` 中的 Aseprite 版本和 `live` 中的桥接状态。关闭编辑器也能运行[第一个示例](#绘制并读回一个像素)。

**可选的 mcp-lazy 启动方式**　运行 `mcp-lazy run --idle-timeout 0 -- /absolute/path/to/aseprite-mcp-rs`。切换旧版服务前先核对占用端口的客户端和会话。同一端口只能由一个服务监听。

## 0.7.0 工具迁移

原有 89 项操作整合为 **42 个公开工具**。升级时请一起更新脚本、权限列表和本地 Skills，再刷新客户端的工具列表。[迁移对照表](MIGRATION.md) 列出了每个旧名称的去向。

分组工具用 `operation.kind` 选择操作，具体参数放进同一个 `operation` 对象。共用的 `backend`、`sprite` 和 `save` 按工具定义放在外层。单独的工具仍用平铺参数。例如，单独绘制像素用 `draw`，传入 `operation.kind="pixels"`。在 `apply_batch` 中，步骤用 `tool="draw.pixels"`，像素数据放进 `args`。

查询与写入使用不同入口。例如 `preview` 只返回预览，保存 GIF 用 `export_assets`。脚本、菜单命令和命令行各自独立授权。

公开工具名用小写 `snake_case`，动作在前，例如 `create_sprite`、`inspect_sprite`。`draw`、`preview` 和 `undo_redo` 保留简短写法。组内操作省去工具名已表达的部分，例如 `edit_layers` 用 `kind=add`，`draw` 用 `kind=pixels`。

## Agent 技能

服务内嵌 6 个工作流。技能用于指导调用顺序，不增加工具或权限。

| 技能 | 使用场景 |
| --- | --- |
| [aseprite-workspace](skills/aseprite-workspace/SKILL.md) | 选择实时画布或磁盘文件，创建快照，恢复到新文件。 |
| [aseprite-drawing](skills/aseprite-drawing/SKILL.md) | 在指定图层和帧编辑像素、形状、选区和描边。 |
| [aseprite-animation](skills/aseprite-animation/SKILL.md) | 制作补间、镜像标签，设置锚点和动画事件。 |
| [aseprite-palette](skills/aseprite-palette/SKILL.md) | 提取、整理和重映射颜色，处理索引色板。 |
| [aseprite-inspection](skills/aseprite-inspection/SKILL.md) | 只读检查脚底漂移、帧时长、循环衔接和帧差异。 |
| [aseprite-export](skills/aseprite-export/SKILL.md) | 导出 PNG、GIF、精灵表或 Unreal Paper2D 图集。 |

**原生发现。** 支持 [Skills over MCP](https://skills.extensions.modelcontextprotocol.io/) 的客户端能发现 `io.modelcontextprotocol/skills` 扩展，通过 `skills/list` 或 `skills/get` 获取技能信息，使用 `resources/read` 读取 Markdown。例如，将 `{"uri":"skill://aseprite-inspection/SKILL.md"}` 分别传给 `skills/get` 和 `resources/read`。前者返回元数据及含字节数和 SHA-256 摘要的文件清单，后者返回正文。`resources/list` 也会列出这些文件。仅允许读取已内嵌的资源。

**本地发现。** 如果客户端支持本地技能，将对应版本的 6 个 `skills/aseprite-*` 文件夹复制或软链到技能目录（例如 Codex 的 `~/.agents/skills/`），并保留 MCP 服务配置。每个客户端选一种发现方式即可，避免重复条目。在新的 Codex 会话里可以试试“用 $aseprite-inspection 检查走路动画循环时脚底有没有漂移，保留原文件不动”。

## 批处理和实时编辑

| `backend` | 使用场景 | 行为 |
| --- | --- | --- |
| `batch` | 按路径编辑文件 | 每次调用启动无界面编辑器，默认保存修改。支持 `save` 的工具可传 `false`。选区、撤销历史和界面状态不会跨调用保留。 |
| `live` | 编辑已打开的文档，包括未保存的修改 | 需要连接 Aseprite MCP Bridge。需要确保操作作用于打开的画布时，明确指定此模式。 |
| `auto`（默认） | 自动选择可用模式 | 优先使用已连接的编辑器，否则使用批处理。 |

实时编辑时，先调用 `prepare_editor`（`kind=install_bridge`） 再启动 Aseprite，或直接调用 `prepare_editor`（`kind=launch`） 完成这两步。只有这两项操作会尝试安装缺失的扩展，已有不同版本时会报错。首次使用可能需要在 Aseprite 中确认权限，然后调用 `get_status` 检查 `live.connected` 是否为 `true`。

**升级到 0.7.9。** 已安装桥接扩展 0.2.0 的用户可以直接沿用。如果扩展版本更早，请退出 Aseprite，将旧的 `aseprite-mcp-bridge` 文件夹移到扩展目录之外备份，再调用 `prepare_editor`（`kind=launch`）。42 个工具名和 6 个 Skills 保持不变。

**编辑范围。** 实时查询结束后会恢复原来的标签页、图层和帧，查询失败也一样。遇到重名图层，请使用唯一路径或序号。绘制和清除像素时会检查父组锁定状态。使用 `useSelection=true` 清除像素前必须建立选区。删除帧时只用一种方式指定范围，帧号不能重复。移动带单帧标签的帧时，标签和属性会一起移动。

**只接入可信客户端。** 服务可执行 Lua 和编辑器命令、读写本机文件及使用剪贴板。工作目录不提供沙箱隔离。加载代码前，本机桥接会检查主机和来源，并通过扩展目录内的私有文件交换一次性凭据。该目录必须归当前用户所有，且不能允许同组或其他用户写入。能访问当前用户账户的进程仍在信任范围内。仅处理文件时建议设置 `ASEPRITE_MCP_PORT=0`。

**保存文件。** 服务会先核对磁盘上的写入结果，再报告成功或执行 `save=true` 的关闭请求。新画布请先指定文件名保存。写入和批处理编辑期间，服务会锁定输出目录。若目录忙，请等待另一个操作完成并重新核对文件。手工编辑、自定义脚本和其他程序仍可独立写入。

图片、图集、调色板、选区蒙版和剪贴板图片都先写入临时目录。导出不能覆盖原稿或已连接编辑器中的打开文档。检查范围包括硬链接和序列中的每个编号文件。GIF、Paper2D 和快照导出只允许新建文件，其他导出仍可替换无关的已有文件。服务会检查各个目标路径，再替换文件。替换失败时会尝试恢复旧文件。进程崩溃仍可能中断多文件写入。图集图片和 JSON 必须使用不同文件。`filenameFormat` 请使用固定目录，把帧占位符放在文件名中。批处理导入图集需要指定 `saveAs`。

实时保存会先生成副本，所有目标文件都写入后，Aseprite 再通过一次临时保存更新画布的保存状态。这会额外占用临时空间。如果期间画布内容发生变化，服务会提示文件已写入，并保留新修改的未保存状态。

### 0.7.9 编辑保护

- 标签页改名后，成功保存前仍校验原始磁盘版本。实时导出和跨画布复制只关闭本次临时打开且未修改的输入。
- 复制到已有画格需要 `overwrite=true`，会替换整格。修改共享元数据或位置前先解除链接。父组锁定时先解锁父组。删除瓦片集前先解除地图图层对它的引用。
- 局部选区操作要求当前会话已有选区。替换属性必须传 `values`，清空时显式传 `{}`。帧时长范围为 1 至 65535 毫秒。填色会按需扩展已有画格，范围限于画布。索引色替换时指定的不透明度是绝对值。
- 精灵表的图层和标签筛选必须唯一匹配。指定父组会保留子层的隐藏状态，需要隐藏子层时请单独指定。

- 可编辑原稿请保存为 `.aseprite` 或 `.ase`。单帧、单个可见图层且图层不透明度为 100% 的普通 PNG 仍可直接修改像素。保存会合并图层或丢失编辑信息时，请另存为新的原生文件。只需要合成图时，用 `export_assets` 或 `save_sprite` 加 `copy=true`，写到其他路径。`close_sprite(save=true)` 保存失败会保留画布。
- 桥接已连接时，批处理不能覆盖已打开的文档。离线批处理无法查看编辑器标签页。实时保存会核对 MCP 打开或上次保存时记录的磁盘版本。文件已变化、已删除或缺少版本记录（如手动打开的画布）时，请另存到新的 `.aseprite` 路径，再对比两份文件。检查依据包括文件标识、大小和时间戳，无法阻止其他程序同时写入。
- 导入图集会从磁盘读取已保存的图片，另建画布。需要包含未保存的修改时，请先保存原图。创建失败时仅清理本次新建的画布，修改元数据失败时保留原文件名。
- 换色或清除像素时，须包含共享图像的全部帧。只编辑其中一帧时，先用 `edit_cels` 的 `kind=links, action=unlink` 解除关联。复制瓦片画格要求两层共用同一瓦片集。切换瓦片集前，图层必须没有画格。
- 切片和瓦片集请使用唯一名称。移动图层前请解锁原组和目标组。缩减调色板时会检查透明色和画格、瓦片中使用的索引。导入图片时只检查裁剪区域内的颜色。
- 文档保存和批处理自动写回必须在指定路径生成单个文件。需要编号 PNG 序列时，使用 `export_assets` 或给 `save_sprite` 传入 `copy=true`，从 `files` 读取实际路径。实时保存、复制和导出都会检查目标是否与已打开的画布冲突，包括序列中的每个文件。
- 导入索引色图片时使用源调色板，索引色目标需要有对应颜色。关联画格共享的图像只换色一次，背景层上的透明索引仍显示为可见色。颜色索引必须是调色板范围内的整数。渐变可以从调色板末尾开始追加。
- 禁止把画格复制到自身，或删除含锁定子层的组。瓦片地图先校验整次输入，再一次提交。请使用已有的瓦片编号，填 0 清除，行数据中的 `-1` 或 `null` 表示跳过。读取图例时按 Unicode 字符计数。
- 用 `edit_cels`（`kind=update`）设置 `toFrame` 移动 Cel 时，默认拒绝覆盖已有内容。确定要替换目标时，在 `operation` 内传 `overwrite=true`。批量操作中的 `edit_cels.update` 遵循相同规则。
- 遇到同名标签或切片时，请在支持序号的操作中使用从 1 开始的序号，或先改名。标签起始帧不能晚于结束帧。向下合并会检查两层及其子层的锁定状态，拼合前需要解锁所有图层。
- `draw.text` 使用 `measureOnly=true` 时只测量文字。仅含测量和查询的批量操作也不会写回文件。在空帧绘制像素后，撤销一次即可恢复原状。
- 复制索引色 Cel 时按颜色精确匹配，透明色单独映射。目标调色板缺少颜色时，请先补齐。调色板去重会保留透明色槽，删除颜色时不会把可见色映射到透明色槽，也不允许直接删除该槽。
- 用 `edit_palette`（`kind=entries`、`action=move`）移动颜色时，用不重复的 `indices` 和目标位置 `to`，或用含首尾的 `from`、`to` 范围和目标位置 `at`。位置从 0 开始，目标位置指移动后整组颜色的首个索引。

### 环境变量

| 变量 | 默认值和用途 |
| --- | --- |
| `ASEPRITE_PATH` | Aseprite 可执行文件路径。未指定时，macOS 下会检查系统及用户的应用程序目录、Steam 默认安装目录，也会在 `PATH` 中查找 `aseprite`。 |
| `ASEPRITE_MCP_PORT` | 默认 `41234`，仅监听 `127.0.0.1`。设为 `0` 可关闭实时桥。自定义端口需与扩展一致。端口占用时仍可使用批处理。 |
| `ASEPRITE_MCP_WORKDIR` | 相对路径的基准目录，默认为服务的当前工作目录。 |
| `ASEPRITE_USER_DIR` | 用于安装扩展的 Aseprite 用户目录。 |
| `ASEPRITE_MCP_BATCH_TIMEOUT_MS` | 每个批处理进程的总超时，含退出时间，默认 `120000` 毫秒。 |
| `ASEPRITE_MCP_LIVE_TIMEOUT_MS` | 实时调用超时，默认 `55000` 毫秒。 |

内置 Lua 脚本关闭并发布完整响应后，服务端在原始时限内最多再等 2 秒让进程退出。超时会报告所处阶段，请求按失败处理，服务端回收子进程并丢弃暂存文件，不自动重试。超时或断开连接后，请先核对文件和画布再决定是否重试，尤其要注意自定义脚本和 CLI 的直接写入。

原始 `run_cli` 没有脚本完成信号。参数列表恰好为 `[]`、`["--version"]` 或 `["--help"]` 时，默认超时为 3 秒，批处理时限更短时取更短值。其他参数使用批处理时限。显式传入的 `timeoutSeconds`（1 至 600 秒）优先于上述默认值。

PNG 预览只渲染指定的裁剪区域，最多 16 兆像素，单边不超过 65,535 像素。`maxSize` 限制返回图片的最长边，大图会按比例缩小。

## 绘制并读回一个像素

[tools.json](tools.json) 定义了工具名与参数。坐标写成 `{"x":1,"y":2}`，像素写成 `{"x":1,"y":2,"color":"#ff0044"}`。左上角像素为 `(0,0)`，帧和图层索引从 **1** 开始。

以下每一行都是一次 MCP `tools/call` 请求的 `params` 对象。在空工作目录中按顺序调用。前三步会创建一幅 16 × 16 的精灵图，写入一个像素，再将它读回。预期 `rows[0][0]` 为 `#ff0044ff`。

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"example.aseprite","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"inspect_sprite","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","format":"hex","rect":{"x":1,"y":2,"width":1,"height":1}}}}
```

## 批量编辑与动画检查

继续使用 `example.aseprite`。先增加空白帧、画入像素并标记两帧的手部位置。后续调用会读取锚点、对比帧、检查动画并写出 `example.gif`。

```jsonl
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"example.aseprite","operations":[{"tool":"edit_frames.add","args":{"empty":true,"durationMs":125}},{"tool":"draw.pixels","args":{"frame":2,"pixels":[{"x":2,"y":1,"color":"#ff0044"}]}},{"tool":"edit_animation_tracks.anchors","args":{"action":"set","name":"hand","points":[{"frame":1,"x":1,"y":1},{"frame":2,"x":2,"y":1}]}}]}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"anchors","action":"list","name":"hand"}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"stats","frame":1}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"compare","from":1,"to":2,"scale":8}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"validate","anchor":"hand","maxAnchorDrift":1}}}
{"name":"export_assets","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"gif","frames":[1,2],"scale":8,"file":"example.gif"}}}
```

- `apply_batch` 对同一画布依次执行 1 至 64 步。支持的 27 个步骤名见 [tools.json](tools.json) 中的枚举。先校验参数，再在一个事务中执行。步骤失败时回滚，实时编辑可一次撤销或重做，批处理成功后只保存一次。子步骤不能覆盖画布、后端、保存方式或跨文档复制。脚本和导出需单独调用。
- `inspect_metadata`（`kind=anchors`） 可列出挂点。修改时用 `edit_animation_tracks` 和相同的 `kind`，用名称和帧号定位挂点，`set` 合并指定点，`delete` 需要名称和帧号列表。使用画布像素坐标，左上角为 (0,0)。锚点随原生 .aseprite 或 .ase 文件保存。通过本服务增删、移动帧会更新对应帧号。手动重排时间轴或变换画布后请复核位置。
- `analyze_frames`（`kind=stats`） 统计当前帧或指定帧的可见区域、透明度加权重心、覆盖率、轮廓边长和高频颜色。轮廓按四邻域计算，孤立像素按八邻域判断。完全透明的像素不参与颜色统计和差异计算。
- `analyze_frames`（`kind=compare`） 返回 PNG 差异图和统计。绿色表示新增，红色表示消失，金色表示颜色或透明度改变。变化比例以两帧可见像素并集为分母。
- `analyze_frames`（`kind=validate`） 提示空帧、相邻重复、孤立像素、画布外的图层单元边界和异常时长（默认范围 20 至 1000 毫秒）。默认也比较首尾，变化比例超过 75% 时提示复核。指定锚点后会报告缺失或相对首次出现位置的偏移。这些提示不会修改画布。
- `preview`（`kind=gif`） 返回循环 GIF、原始帧时长和编码后的时长，要保存到新的 GIF 文件，用 `export_assets`，保留相同的 `kind` 并指定 `file`。按累计时间取整到 10 毫秒，每帧至少 10 毫秒。透明度低于 128 的像素透明，其余像素不透明。单帧超过 255 种可见颜色时量化为 216 色，并返回 `quantized=true`。

`analyze_frames`（`kind=validate`） 和 `preview`（`kind=gif`） 默认使用全部帧，也可任选 `frames`（按给定顺序）或 `tag`（按标签方向播放一个周期）。合成画面使用 Aseprite 的可见图层。最多处理 512 个播放帧，合成图集含空位最多 8 兆像素，放大后总量最多 16 兆像素。

## 动画编辑与快照

以下示例独立运行。先制作两个关键帧并保存快照，再补间、镜像、换色和预览。所有写入使用新文件名，请在空目录里试用。

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"walk.aseprite","width":16,"height":16,"frames":3,"layerName":"ink"}}}
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"walk.aseprite","operations":[{"tool":"draw.pixels","args":{"frame":1,"pixels":[{"x":2,"y":5,"color":"#ff3300"}]}},{"tool":"draw.pixels","args":{"frame":3,"pixels":[{"x":8,"y":5,"color":"#ff3300"}]}},{"tool":"edit_tags_and_slices.add_tag","args":{"name":"right","from":1,"to":3}}]}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"create","sprite":"walk.aseprite","file":"keys.aseprite"}}
{"name":"edit_animation","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"tween","layer":"ink","from":1,"to":3,"degrees":0}}}
{"name":"edit_animation","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"mirror","tag":"right","newTag":"left"}}}
{"name":"edit_colors","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"outline","layer":"ink","color":"#222222","connectivity":8}}}
{"name":"edit_colors","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"remap","tag":"left","mapping":[{"from":"#ff3300","to":"#0088ff"}]}}}
{"name":"edit_selection","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"transform","frame":2,"rect":{"x":4,"y":4,"width":3,"height":3},"degrees":90,"scaleX":2,"shearX":0.5}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"palette","frame":4,"limit":8}}}
{"name":"preview_scene","arguments":{"backend":"batch","width":32,"height":16,"items":[{"sprite":"walk.aseprite","frame":2,"x":0,"y":0},{"sprite":"walk.aseprite","frame":5,"x":16,"y":0}]}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"snapshot_diff","action":"compare","file":"keys.aseprite"}}}
{"name":"manage_snapshots","arguments":{"backend":"batch","action":"restore","file":"keys.aseprite","out":"recovered.aseprite"}}
```

- `edit_animation`（`kind=tween`） 在已有时间轴上填入两个关键帧之间的空画格。按两端可见区域中心和图层单元透明度插值，使用首帧图案，`degrees` 指定总旋转角度。保留两端关键帧，不推断肢体形变。中间已有画格时须明确传 `overwrite=true`。
- `edit_animation`（`kind=mirror`） 默认原地水平翻转全部图层，可用 `axis="vertical"` 垂直翻转。传入 `tag` 和 `newTag` 会在末尾追加副本，保留原标签范围，复制帧时长、标签方向及挂点。挂点按像素坐标镜像。
- `edit_selection`（`kind=transform`） 在实时模式使用当前选区，也可给出画布内的 `rect`。围绕中心缩放、沿 X 轴倾斜、顺时针旋转，再按 `dx` 和 `dy` 平移。使用最近邻采样，超出画布的部分会裁掉。
- `edit_colors`（`kind=remap`） 一次应用所有颜色映射，可交换两种颜色。默认处理全部图层。RGB 和灰度图使用十六进制颜色，索引图使用色板索引。完全透明的像素不能作为换色来源。
- `edit_colors`（`kind=outline`） 在单个图层做内描边或外描边，支持 1–8 像素宽、四邻域或八邻域和 `sourceColor` 限色。外描边只写入透明位置。
- `analyze_frames`（`kind=palette`） 从参考图的合成帧按频率提取最多 256 个可见颜色，默认 16 个。返回的 `colors` 可直接传给 `edit_palette`（`kind=set`）。
- `preview_scene` 把最多 32 个角色按从后到前的顺序叠放到同一张 PNG，可指定每个角色的帧号、左上角位置和透明度。支持实时画布编号与文件路径混用。
- `manage_snapshots` 保存原生 .aseprite 或 .ase 副本，包括未落盘的实时编辑。用 `inspect_metadata`（`kind=snapshot_diff`、`action=compare`）比较。比较项包括合成帧、时长、画布尺寸、标签、锚点及事件，隐藏图层内部的变化可能不会体现在合成帧里。恢复要求给出新的 `out` 路径，逐字节还原文件，保留现有画布、原文件和快照。可用 `open_sprite` 打开恢复后的文件。

补间、镜像、选区变换、换色、描边都可以在 `apply_batch` 中使用。镜像、换色、描边可用 `frames` 或 `tag` 限定范围，默认全部帧。单次最多选 512 帧，像素处理预算为 8 兆像素，宽描边还受邻域计算量限制。请选用可编辑的普通图层。如果修改会波及范围之外的关联帧，先用 `edit_cels`（`kind=links`） 解除关联。

## 动画事件与 Unreal Engine 导出

继续使用 `walk.aseprite`。最后一步会删除源文件中的脚步事件，导出的图集仍保留这两个事件。

```jsonl
{"name":"edit_animation_tracks","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"set","name":"footstep","events":[{"frame":1,"payload":"left"},{"frame":3,"payload":"right"}]}}}
{"name":"inspect_metadata","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"list","name":"footstep"}}}
{"name":"export_paper2d","arguments":{"backend":"batch","sprite":"walk.aseprite","file":"walk_sheet.png","columns":3,"pivot":{"x":8,"y":14}}}
{"name":"edit_animation_tracks","arguments":{"backend":"batch","sprite":"walk.aseprite","operation":{"kind":"events","action":"delete","name":"footstep","frames":[1,3]}}}
```

### 动画事件

用 `inspect_metadata` 列出事件，用 `edit_animation_tracks` 设置或删除事件。两者都使用 `kind=events`。事件在进入指定帧时触发，由游戏代码消费。名称和源帧号共同确定一条事件，同一帧可有多个不同名称。可选的 `payload` 是字符串。重复设置会替换该条记录，包括其参数。删除时必须指定名称及全部目标帧号，任一记录缺失时整次删除失败。事件保存在 .aseprite 或 .ase 中，也支持未保存的实时画布。

在 `apply_batch` 中用 `edit_animation_tracks.events` 编辑事件，实时编辑支持撤销和重做。通过本服务插帧、复制、删除或移动帧时，事件和锚点一起更新。镜像到新标签会复制事件，参数文本保持原样。手工重排时间轴后请检查帧号。快照比较结果中的 `eventsChanged` 表示事件是否改变。

### export_paper2d

同目录生成 PNG 和同名的 `.paper2dsprites`（UTF-8 JSON）。两个目标都必须是新文件，父目录需已存在。每格保留完整画布，按源帧顺序从左到右、从上到下排列，无裁边和间隔。默认每行 8 格，不满 8 帧时默认一行。可用 `columns` 调整列数，或指定一个 `tag` 单独导出。最多 512 帧、含空位 8 兆像素。

- **Paper2D** 直接导入描述文件，同目录 PNG 供导入器读取。每格生成一个精灵。默认枢轴为画布中心。可传相对左上角的像素坐标 `pivot`，或传 `pivotAnchor` 使用每一帧的同名锚点，两者互斥。锚点缺失或枢轴超出画布时取消导出。JSON 的 `pivot` 为归一化坐标。
- **自定义材质** 可直接读取 PNG。例如，角色行走图集有 8 列 × 9 行，每格 48 × 48 像素，足底位于 (24, 38)，可将该点用作枢轴。导出时显式传入固定枢轴或已有的足底锚点。
- **动画数据** 由项目读取。每个 `frames[i]` 包含从 0 开始的 `cell`、从 1 开始的 `sourceFrame`、图集矩形、源顺序的起始时间 `startMs`、时长 `durationMs`、像素坐标 `anchors` 和事件数组 `events`。每个 `clips` 项保留标签方向和重复次数，`cells` 给出一个周期的格子顺序，`startMs` 给出对应的周期内时间。比如进入第 j 个播放位置时读取 `frames[clip.cells[j]].events`。往返播放经过同一帧时再次触发事件。无标签时生成一个顺序播放的 default 片段。原稿标签可重叠，导出时保留其实际范围。

Paper2D 默认导入器不会为扩展数据创建 Flipbook、Anim Notify 或游戏逻辑。UE 可能提示不熟悉导出程序名称 `aseprite-mcp-rs`。使用编辑器导入，纯命令行模式可能缺少 Paper2D 调用的 Slate 界面组件。

## 测试

在仓库根目录执行以下命令。最后一条命令还需安装 Aseprite。

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
ASEPRITE_MCP_PORT=0 cargo test --locked -- --include-ignored
```

在 macOS 上使用 Aseprite 1.3.18.7 测试 v0.7.9 时，**42 个工具均已成功调用**。批处理和实时编辑自动化测试覆盖原有 89 项操作，验证了其中 40 个工具的成功调用。为避免日常测试改动个人偏好和剪贴板，自动化测试对以下两个工具只检查无效请求是否被拒绝。我们单独验证了它们的写入功能。

- `set_preference` 在实时编辑器中修改了 `general.show_full_path`。我们用 `inspect_editor` 读回新值，并在恢复后再次核对了原值。
- `write_clipboard` 在批处理模式下依次写入 UTF-8 文本、写入图片、清空剪贴板。我们通过 macOS 系统剪贴板逐项核对了结果。

测试未穷举所有参数和文件格式。

回归测试覆盖保存失败、并发写入、源文件保护、纯查询批处理、旧导出文件、插帧位置、帧元数据、预览限制、关联帧的撤销重做和关闭失败保护。Rust 测试还验证了拒绝未认证连接和不完整的原生文件。

端到端测试用 Python 3 标准库直接与编译产物进行 MCP 通信。批处理使用临时文件夹和独立扩展安装目录。实时测试需打开已安装匹配扩展的 Aseprite，关闭全部文档并保留空窗口。测试期间不要操作该窗口。脚本会创建并关闭测试画布，验证真实撤销、重做、选区移动、关联帧、事件和预览，再多次重连并读回未保存的像素。末尾会保留空窗口。

```sh
python3 tests/acceptance.py
python3 tests/acceptance.py --live
python3 tests/acceptance.py --live --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

确认应用还未启动时，可在实时测试中加 `--launch` 测试启动流程。空闲编辑器中已有文档时，可加 `--preserve-open`，脚本会使用临时画布并核对原有文档摘要和活动标签页是否恢复。通过 mcp-lazy 验证时需使用独立的空闲会话。端口被其他进程占用时，先核对会话归属。

完成 release 构建后，用 `python3 tests/batch_process.py` 模拟进程卡住、无效响应和管道被继承，无需启动 Aseprite。服务端和验收客户端共用 `data/timeouts.json` 的默认值。客户端额外预留 10 秒用于清理及错误返回。可选的 `python3 tests/batch_stress.py` 会用真实 Aseprite 测量 1,410 次调用，包含两个客户端并发的场景。

完成 release 构建后，第一条命令可单独测试协议。后两条还会在 Aseprite 中使用临时精灵运行全部 6 个工作流。最后一条需要独立的 mcp-lazy 启动入口。

```sh
python3 -B tests/skills.py
python3 -B tests/skills.py --examples
python3 -B tests/skills.py --examples --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

测试 mcp-lazy 时，启动入口应指向相同版本的服务。包装器还会提供一个生命周期管理工具。

## 来源和许可

Rust 服务使用 MCP Rust SDK（rmcp）、yaml_serde、jsonschema、Tokio、tokio-tungstenite、image 和 gif。版本见 [Cargo.toml](Cargo.toml) 和 [Cargo.lock](Cargo.lock)。

工具定义由 [shin2344234/aseprite-mcp 0.1.1](https://github.com/shin2344234/aseprite-mcp) 的工具清单转换，沿用其 Lua 运行时、桥接扩展、命令和偏好数据，修正了多边形选择行为。原 MIT 声明见 [LICENSE](LICENSE)。内嵌的 [Aseprite API 文档](https://github.com/aseprite/api) 保留[独立许可](data/api/LICENSE.txt)。本项目不含 Aseprite 应用程序。
