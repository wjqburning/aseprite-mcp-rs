# Aseprite MCP RS 调用示例

[首页](../README.zh-CN.md) · [使用指南](guide.zh-CN.md) · [测试](testing.zh-CN.md) · [English](examples.md)

以下示例分为两组，组内按顺序执行。第一组使用 `example.aseprite`，第二组使用 `walk.aseprite`。每组都从空目录开始。

1. [绘制像素](#绘制并读回一个像素) → [比较帧并导出 GIF](#批量编辑与动画检查)
2. [制作行走动画](#动画编辑与快照) → [导出到 Unreal Engine](#动画事件与-unreal-engine-导出)

## Moonrun

把 [moonrun.aseprite](assets/moonrun.aseprite) 复制到空工作目录。小狐狸的奔跑动画共 24 帧，每帧 80 毫秒。将以下参数传给 `tools/call`，按 4 倍尺寸导出首页 GIF。再次导出时请换一个新文件名。

```json
{"name":"export_assets","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"gif","tag":"moonrun","scale":4,"file":"moonrun.gif"}}}
```

## 绘制并读回一个像素

[tools.json](../tools.json) 定义了工具名与参数。坐标写成 `{"x":1,"y":2}`，像素写成 `{"x":1,"y":2,"color":"#ff0044"}`。左上角像素为 `(0,0)`，帧和图层索引从 **1** 开始。

以下每一行都是一次 MCP `tools/call` 请求的 `params` 对象。在空工作目录中按顺序调用。前三步会创建一幅 16 × 16 的精灵图，写入一个像素，再将它读回。预期 `rows[0][0]` 为 `#ff0044ff`。

```jsonl
{"name":"create_sprite","arguments":{"backend":"batch","operation":{"kind":"blank","file":"example.aseprite","width":16,"height":16}}}
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}}
{"name":"inspect_sprite","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","format":"hex","rect":{"x":1,"y":2,"width":1,"height":1}}}}
```

## 编辑后返回反馈

以下示例使用 `example.aseprite` 的临时副本。Batch、Session 和 Live 均可在 `operation` 或 `operations` 同级传入 `feedback`，按**编辑完成后**的帧号选择一帧。第一条返回全部三项结果，第二条在两个步骤都成功后只返回文字。

```jsonl
{"name":"draw","arguments":{"backend":"batch","sprite":"example.aseprite","operation":{"kind":"pixels","pixels":[{"x":3,"y":4,"color":"#4488ff"}]},"feedback":{"frame":1}}}
{"name":"apply_batch","arguments":{"backend":"batch","sprite":"example.aseprite","operations":[{"tool":"draw.pixels","args":{"pixels":[{"x":4,"y":4,"color":"#4488ff"}]}},{"tool":"draw.pixels","args":{"pixels":[{"x":5,"y":4,"color":"#4488ff"}]}}],"feedback":{"frame":1,"include":["stats","validate"]}}}
```

- 支持 `draw`、`remove_content`、全部 12 个 `edit_*` 工具和 `apply_batch`，各后端原有操作限制不变。纯文本测量、只读批次和选区操作 `copy`、`copy_merged`、`new_sprite` 不支持反馈。批次子步骤不能指定反馈。
- `preview` 返回 PNG 图片块。`maxSize` 限制预览长边，范围为 64–2048 像素，默认 512。`stats` 和 `validate` 共用同一张可见图层合成图，按原尺寸分析，最多 8 兆像素。检查涵盖空帧、孤立像素、帧时长和越界图块。跨帧检查请用 `analyze_frames`。
- 最后一个文字块包含 `result`、`editApplied`、`feedback` 及相关保存或恢复信息。`feedback.ok` 为 false 表示编辑已执行，**不要重做编辑**。保留已成功的结果及新的预览 ID。查看 `feedback.error` 和按失败项目或公共截图阶段 `capture` 分类的 `feedback.errors`，单独读取缺少的结果。参数格式错误会在编辑前被拒绝，批次中某一步执行失败会回滚整个事务。
- 不传 `feedback` 时返回格式不变。Batch 默认保存，传入 `save:false` 时反馈展示进程退出前的临时画布。Live 和 Session 仍需显式保存。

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

- `apply_batch` 对同一画布依次执行 1 至 64 步。支持的 27 个步骤名见 [tools.json](../tools.json) 中的枚举。先校验参数，再在一个事务中执行。步骤失败时回滚，实时编辑可一次撤销或重做，批处理成功后只保存一次。子步骤不能覆盖画布、后端、保存方式或跨文档复制。脚本和导出需单独调用。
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
