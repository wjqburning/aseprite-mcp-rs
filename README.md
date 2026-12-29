# aseprite-mcp-rs

本地 Aseprite MCP 服务。Rust 负责 stdio、参数校验、批处理、实时连接和图片预览，Lua 在 Aseprite 内执行绘图操作。单个二进制文件内嵌工具定义、脚本、扩展和 API 参考，运行时需要用户自行安装的 Aseprite，无需 Go 或 Node.js。锚点和事件继续使用原有的文档属性键，已有文件可以直接打开。

## 构建和测试

使用稳定版 Rust 和 Cargo，在项目根目录执行以下命令。最后一条命令还需安装 Aseprite。

```sh
cargo build --release --locked
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
ASEPRITE_MCP_PORT=0 cargo test --locked -- --include-ignored
```

在 macOS arm64、Aseprite 1.3.18.7 上已通过 89 个工具的代表性功能测试。其中 79 个覆盖批处理、安装或资料查询，36 个在实时会话中调用，两组有 26 个重叠。每个工具至少验证一种用法，未穷举所有选项和文件格式。剪贴板仅验证状态读取，对话框验证自动超时。

端到端测试用 Python 3 标准库直接与编译产物进行 MCP 通信。批处理使用临时文件夹和独立扩展安装目录。实时测试需打开已安装匹配扩展的 Aseprite，关闭全部文档并保留空窗口。测试期间不要操作该窗口。脚本会创建并关闭测试画布，验证真实撤销、重做、选区移动、关联帧、事件和预览，再多次重连并读回未保存的像素。末尾会保留空窗口。

```sh
python3 tests/acceptance.py
python3 tests/acceptance.py --live
python3 tests/acceptance.py --live --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

确认应用还未启动时，可在实时测试中加 `--launch` 测试启动流程。通过 mcp-lazy 验证时需使用独立的空闲会话。端口被其他进程占用时，先核对会话归属。

## 使用

MCP 客户端以 stdio 启动 `target/release/aseprite-mcp-rs`，无需参数。经 mcp-lazy 使用时，运行 `mcp-lazy run --idle-timeout 0 -- /absolute/path/to/aseprite-mcp-rs`。启动路径应填写绝对路径。与旧版同名服务切换前先核对配置和会话归属。不要让两个进程同时管理同一个实时编辑端口。

- `status` 返回检测到的编辑器、批处理版本和桥接状态。通过 `ASEPRITE_PATH` 可指定可执行文件的路径。macOS 会自动查找应用目录和用户 Steam 的默认目录。
- 批处理使用 `backend="batch"` 以及文件路径。每次调用启动一个无界面的编辑器。文件编辑默认回写，支持 `save` 的工具可以传 `false`。选区、撤销历史和界面状态不会跨批处理调用保留。
- 实时编辑使用 `backend="live"`。需要加载匹配的 Aseprite MCP Bridge 扩展并连接。只有明确调用 `install_extension` 或 `launch_aseprite` 时才会尝试安装缺失的扩展，已有不同版本会报错。首次加载可能需要在应用中确认权限。默认 `auto` 优先选择已连接的窗口，否则走批处理。
- `ASEPRITE_MCP_PORT` 默认为 41234，仅监听 127.0.0.1。设为 0 可关闭实时模式。端口被占用时可继续批处理。自定义端口需要在扩展内同步设置。`ASEPRITE_MCP_WORKDIR` 指定相对路径的基准目录，`ASEPRITE_USER_DIR` 指定扩展安装的用户目录。
- `ASEPRITE_MCP_BATCH_TIMEOUT_MS` 和 `ASEPRITE_MCP_LIVE_TIMEOUT_MS` 分别默认为 120000 和 55000。遇到超时或连接断开，请先核对文件和画布再决定是否重试。预览限制为 16 兆像素，过大时请传 `crop`。
- 只接入可信客户端。服务可执行 Lua、运行编辑器命令、操作本机文件和剪贴板。工作目录不提供沙箱隔离。原版扩展通过本机 WebSocket 连接，协议没有身份认证。仅需处理文件时建议关闭实时模式。

## 工具定义

`tools.json` 是服务端工具契约。沿用 73 个工具名，8 个包含坐标元组的工具统一使用对象。坐标写成 `{"x":1,"y":2}`，像素写成 `{"x":1,"y":2,"color":"#ff0044"}`。不再接受位置数组。帧和图层索引从 1 开始。示例在同一工作目录依次调用。

```json
{"name":"new_sprite","arguments":{"backend":"batch","file":"example.aseprite","width":16,"height":16}}
{"name":"draw_pixels","arguments":{"backend":"batch","sprite":"example.aseprite","pixels":[{"x":1,"y":2,"color":"#ff0044"}]}}
{"name":"get_pixels","arguments":{"backend":"batch","sprite":"example.aseprite","format":"hex","rect":{"x":1,"y":2,"width":1,"height":1}}}
```

本机 Codex CLI 0.180.0-alpha.5.1 在隔离配置下向本地模拟模型提交了全部 89 个原生工具。通过 mcp-lazy 0.7.3 另有一个生命周期管理工具。多边形选区使用连续套索路径，替换颜色时颜色参数与帧范围分开解析。实时桥接校验连接来源与本机监听地址，重连时只对仍然打开的文档解除事件监听。

## 0.2.0 新增的工具

下列示例接着上面的单帧文件执行。批量编辑增加空白帧、画入像素并标记手部位置。后续调用展示读取、对比、检查和预览。

```jsonl
{"name":"batch_operations","arguments":{"backend":"batch","sprite":"example.aseprite","operations":[{"tool":"add_frames","args":{"empty":true,"durationMs":125}},{"tool":"draw_pixels","args":{"frame":2,"pixels":[{"x":2,"y":1,"color":"#ff0044"}]}},{"tool":"manage_anchors","args":{"action":"set","name":"hand","points":[{"frame":1,"x":1,"y":1},{"frame":2,"x":2,"y":1}]}}]}}
{"name":"manage_anchors","arguments":{"backend":"batch","sprite":"example.aseprite","action":"list","name":"hand"}}
{"name":"analyze_sprite","arguments":{"backend":"batch","sprite":"example.aseprite","frame":1}}
{"name":"compare_frames","arguments":{"backend":"batch","sprite":"example.aseprite","from":1,"to":2,"scale":8}}
{"name":"validate_animation","arguments":{"backend":"batch","sprite":"example.aseprite","anchor":"hand","maxAnchorDrift":1}}
{"name":"preview_animation","arguments":{"backend":"batch","sprite":"example.aseprite","frames":[1,2],"scale":8,"file":"example.gif"}}
```

- `batch_operations` 对同一画布依次执行 1 至 64 步。支持的 25 种编辑见工具定义中的枚举。先校验参数，再在一个事务中执行。步骤失败时回滚，实时编辑可一次撤销或重做，批处理成功后只保存一次。子步骤不能覆盖画布、后端、保存方式或跨文档复制。脚本和导出需单独调用。
- `manage_anchors` 用名称和帧号定位挂点，`set` 合并指定点，`delete` 需要名称和帧号列表。使用画布像素坐标，左上角为 (0,0)。锚点随原生 .aseprite 或 .ase 文件保存。通过本服务增删、移动帧会更新对应帧号。手动重排时间轴或变换画布后请复核位置。
- `analyze_sprite` 统计当前帧或指定帧的可见区域、透明度加权重心、覆盖率、轮廓边长和高频颜色。轮廓按四邻域计算，孤立像素按八邻域判断。完全透明的像素不参与颜色统计和差异计算。
- `compare_frames` 返回 PNG 差异图和统计。绿色表示新增，红色表示消失，金色表示颜色或透明度改变。变化比例以两帧可见像素并集为分母。
- `validate_animation` 提示空帧、相邻重复、孤立像素、画布外的图层单元边界和异常时长（默认范围 20 至 1000 毫秒）。默认也比较首尾，变化比例超过 75% 时提示复核。指定锚点后会报告缺失或相对首次出现位置的偏移。这些提示不会修改画布。
- `preview_animation` 返回循环 GIF、原始帧时长和编码后的时长，可选写到新的 .gif 文件。按累计时间取整到 10 毫秒，每帧至少 10 毫秒。透明度低于 128 的像素透明，其余像素不透明。单帧超过 255 种可见颜色时量化为 216 色，并返回 `quantized=true`。

检查和预览默认使用全部帧，也可任选 `frames`（按给定顺序）或 `tag`（按标签方向播放一个周期）。合成画面使用 Aseprite 的可见图层。最多处理 512 个播放帧，合成图集含空位最多 8 兆像素，放大后总量最多 16 兆像素。

## 0.3.0 新增的工具

以下示例独立运行。先制作两个关键帧并保存快照，再补间、镜像、换色和预览。所有写入使用新文件名，请在空目录里试用。

```jsonl
{"name":"new_sprite","arguments":{"backend":"batch","file":"walk.aseprite","width":16,"height":16,"frames":3,"layerName":"ink"}}
{"name":"batch_operations","arguments":{"backend":"batch","sprite":"walk.aseprite","operations":[{"tool":"draw_pixels","args":{"frame":1,"pixels":[{"x":2,"y":5,"color":"#ff3300"}]}},{"tool":"draw_pixels","args":{"frame":3,"pixels":[{"x":8,"y":5,"color":"#ff3300"}]}},{"tool":"add_tag","args":{"name":"right","from":1,"to":3}}]}}
{"name":"snapshot","arguments":{"backend":"batch","action":"create","sprite":"walk.aseprite","file":"keys.aseprite"}}
{"name":"tween_frames","arguments":{"backend":"batch","sprite":"walk.aseprite","layer":"ink","from":1,"to":3,"degrees":0}}
{"name":"mirror_animation","arguments":{"backend":"batch","sprite":"walk.aseprite","tag":"right","newTag":"left"}}
{"name":"generate_outline","arguments":{"backend":"batch","sprite":"walk.aseprite","layer":"ink","color":"#222222","connectivity":8}}
{"name":"palette_remap","arguments":{"backend":"batch","sprite":"walk.aseprite","tag":"left","mapping":[{"from":"#ff3300","to":"#0088ff"}]}}
{"name":"transform_selection","arguments":{"backend":"batch","sprite":"walk.aseprite","frame":2,"rect":{"x":4,"y":4,"width":3,"height":3},"degrees":90,"scaleX":2,"shearX":0.5}}
{"name":"extract_palette","arguments":{"backend":"batch","sprite":"walk.aseprite","frame":4,"limit":8}}
{"name":"compose_preview","arguments":{"backend":"batch","width":32,"height":16,"items":[{"sprite":"walk.aseprite","frame":2,"x":0,"y":0},{"sprite":"walk.aseprite","frame":5,"x":16,"y":0}]}}
{"name":"snapshot","arguments":{"backend":"batch","action":"compare","sprite":"walk.aseprite","file":"keys.aseprite"}}
{"name":"snapshot","arguments":{"backend":"batch","action":"restore","file":"keys.aseprite","out":"recovered.aseprite"}}
```

- `tween_frames` 在已有时间轴上填入两个关键帧之间的空画格。按两端可见区域中心和图层单元透明度插值，使用首帧图案，`degrees` 指定总旋转角度。保留两端关键帧，不推断肢体形变。中间已有画格时须明确传 `overwrite=true`。
- `mirror_animation` 默认原地水平翻转全部图层，可用 `axis="vertical"` 垂直翻转。传入 `tag` 和 `newTag` 会在末尾追加副本，保留原标签范围，复制帧时长、标签方向及挂点。挂点按像素坐标镜像。
- `transform_selection` 在实时模式使用当前选区，也可给出画布内的 `rect`。围绕中心缩放、沿 X 轴倾斜、顺时针旋转，再按 `dx` 和 `dy` 平移。使用最近邻采样，超出画布的部分会裁掉。
- `palette_remap` 一次应用所有颜色映射，可交换两种颜色。默认处理全部图层。RGB 和灰度图使用十六进制颜色，索引图使用色板索引。完全透明的像素不能作为换色来源。
- `generate_outline` 在单个图层做内描边或外描边，支持 1–8 像素宽、四邻域或八邻域和 `sourceColor` 限色。外描边只写入透明位置。
- `extract_palette` 从参考图的合成帧按频率提取最多 256 个可见颜色，默认 16 个。返回的 `colors` 可直接传给 `set_palette`。
- `compose_preview` 把最多 32 个角色按从后到前的顺序叠放到同一张 PNG，可指定每个角色的帧号、左上角位置和透明度。支持实时画布编号与文件路径混用。
- `snapshot` 保存原生 .aseprite 或 .ase 副本，包括未落盘的实时编辑。比较项包括合成帧、时长、画布尺寸、标签、锚点及事件，隐藏图层内部的变化可能不会体现在合成帧里。恢复要求给出新的 `out` 路径，逐字节还原文件，保留现有画布、原文件和快照。可用 `open_sprite` 打开恢复后的文件。

补间、镜像、选区变换、换色、描边都可以在 `batch_operations` 中使用。镜像、换色、描边可用 `frames` 或 `tag` 限定范围，默认全部帧。单次最多选 512 帧，像素处理预算为 8 兆像素，宽描边还受邻域计算量限制。请选用可编辑的普通图层。如果修改会波及范围之外的关联帧，先用 `link_cels` 解除关联。

## 0.4.0 动画事件与 Unreal 图集

下列调用接着上面的 `walk.aseprite` 示例执行。

```jsonl
{"name":"animation_events","arguments":{"backend":"batch","sprite":"walk.aseprite","action":"set","name":"footstep","events":[{"frame":1,"payload":"left"},{"frame":3,"payload":"right"}]}}
{"name":"animation_events","arguments":{"backend":"batch","sprite":"walk.aseprite","action":"list","name":"footstep"}}
{"name":"export_unreal","arguments":{"backend":"batch","sprite":"walk.aseprite","file":"walk_sheet.png","columns":3,"pivot":{"x":8,"y":14}}}
{"name":"animation_events","arguments":{"backend":"batch","sprite":"walk.aseprite","action":"delete","name":"footstep","frames":[1,3]}}
```

### animation_events

事件在进入指定帧时触发，由游戏代码消费。名称和源帧号共同确定一条事件，同一帧可有多个不同名称。可选的 `payload` 是字符串。重复设置会替换该条记录，包括其参数。删除时必须指定名称及全部目标帧号，任一记录缺失时整次删除失败。事件保存在 .aseprite 或 .ase 中，也支持未保存的实时画布。

可以加入 `batch_operations`，实时编辑支持撤销和重做。通过本服务插帧、复制、删除或移动帧时，事件和锚点一起更新。镜像到新标签会复制事件，参数文本保持原样。手工重排时间轴后请检查帧号。快照比较结果中的 `eventsChanged` 表示事件是否改变。

### export_unreal

同目录生成 PNG 和同名的 `.paper2dsprites`（UTF-8 JSON）。两个目标都必须是新文件，父目录需已存在。每格保留完整画布，按源帧顺序从左到右、从上到下排列，无裁边和间隔。默认每行 8 格，不满 8 帧时默认一行。可用 `columns` 调整列数，或指定一个 `tag` 单独导出。最多 512 帧、含空位 8 兆像素。

- **Paper2D** 直接导入描述文件，同目录 PNG 供导入器读取。每格生成一个精灵。默认枢轴为画布中心。可传相对左上角的像素坐标 `pivot`，或传 `pivotAnchor` 使用每一帧的同名锚点，两者互斥。锚点缺失或枢轴超出画布时取消导出。JSON 的 `pivot` 为归一化坐标。
- **自定义材质** 可直接读取 PNG。例如，角色行走图集有 8 列 × 9 行，每格 48 × 48 像素，足底位于 (24, 38)，可将该点用作枢轴。导出时显式传入固定枢轴或已有的足底锚点。
- **动画数据** 由项目读取。每个 `frames[i]` 包含从 0 开始的 `cell`、从 1 开始的 `sourceFrame`、图集矩形、源顺序的起始时间 `startMs`、时长 `durationMs`、像素坐标 `anchors` 和事件数组 `events`。每个 `clips` 项保留标签方向和重复次数，`cells` 给出一个周期的格子顺序，`startMs` 给出对应的周期内时间。比如进入第 j 个播放位置时读取 `frames[clip.cells[j]].events`。往返播放经过同一帧时再次触发事件。无标签时生成一个顺序播放的 default 片段。原稿标签可重叠，导出时保留其实际范围。

Paper2D 默认导入器不会为扩展数据创建 Flipbook、Anim Notify 或游戏逻辑。UE 可能提示不熟悉导出程序名称 `aseprite-mcp-rs`。使用编辑器导入，纯命令行模式可能缺少 Paper2D 调用的 Slate 界面组件。

## 来源和许可

Rust 服务使用 MCP Rust SDK（rmcp）、jsonschema、Tokio、tokio-tungstenite、image 和 gif。版本见 Cargo.toml 和 Cargo.lock。

工具定义由 [shin2344234/aseprite-mcp 0.1.1](https://github.com/shin2344234/aseprite-mcp) 的工具清单转换，沿用其 Lua 运行时、桥接扩展、命令和偏好数据，修正了多边形选择行为。原 MIT 声明见 [LICENSE](LICENSE)。内嵌的 [Aseprite API 文档](https://github.com/aseprite/api) 保留[独立许可](data/api/LICENSE.txt)。本项目不含 Aseprite 应用程序。
