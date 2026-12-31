# Aseprite MCP RS 测试

[首页](../README.zh-CN.md) · [使用指南](guide.zh-CN.md) · [示例](examples.zh-CN.md) · [English](testing.md)

## 测试范围

**v0.9.0** 在 Apple 芯片 Mac 上用本地构建的 Aseprite 1.3.18.7 验证了 29 个 Session 工具和 36 个批处理及配置工具，两个集合有重叠。见[性能报告和复现步骤](benchmark.zh-CN.md)。开发期间分段验证了 Live 与 Session 共存、文件冲突和三次重连。一次 Live Paper2D 导出测试的事件数或帧时长断言失败，随后连续 10 次通过，首次失败原因未确认。最终打包前的自动检查使用模拟桥接客户端，不操作用户的窗口、偏好设置或剪贴板。

**v0.8.0** 在 macOS 和 Aseprite 1.3.18.7 上通过批处理和实时编辑测试，覆盖原有 89 项操作，成功调用 40 个工具。连续三次重连均保留了未保存的像素。为避免改动个人偏好和剪贴板，以下两个工具本次只验证了无效请求会被拒绝。

**v0.7.9** 在 macOS 上成功调用了全部 42 个工具，包括以下单独进行的写入测试。

- `set_preference` 在实时编辑器中修改了 `general.show_full_path`。我们用 `inspect_editor` 读回新值，并在恢复后再次核对了原值。
- `write_clipboard` 在批处理模式下依次写入 UTF-8 文本、写入图片、清空剪贴板。我们通过 macOS 系统剪贴板逐项核对了结果。

测试未穷举所有参数和文件格式。

回归测试覆盖保存失败、并发写入、源文件保护、纯查询批处理、旧导出文件、插帧位置、帧元数据、预览限制、关联帧的撤销重做和关闭失败保护。Rust 测试还验证了拒绝未认证连接和不完整的原生文件。

## Rust 检查

推送到 `main`、`feature/**` 或提交拉取请求时，CI 只跑 Linux 和 Windows x64。手动运行和正式发布时再加上两种 Mac 架构。CI 使用原生测试进程模拟异常退出，模拟通过认证的 WebSocket 客户端，并从解压后的包运行服务。真实编辑器单独验证。Windows CI 不启动 Aseprite 图形界面。

Windows 下可使用 Git Bash，并将 Python 测试命令的 `python3` 换成 `python`。完整编辑器测试会创建符号链接，请在具有相应权限的本地 NTFS 目录中运行。

在仓库根目录执行以下命令。最后一条命令还需安装 Aseprite。

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
(
  profile=$(mktemp -d) || exit 1
  trap 'rm -rf "$profile"' EXIT
  ASEPRITE_USER_DIR="$profile" ASEPRITE_USER_FOLDER="$profile" ASEPRITE_MCP_PORT=0 cargo test --locked -- --include-ignored
)
```

## 批处理与实时编辑

先运行 `cargo build --release --locked` 构建可执行文件。每个 Python 批处理测试客户端使用独立临时目录，同时隔离桥接扩展安装位置（`ASEPRITE_USER_DIR`）和编辑器偏好（`ASEPRITE_USER_FOLDER`）。实时测试使用已连接编辑器的配置。两种模式都无法隔离系统剪贴板，剪贴板写入测试仅应在可丢弃的独立桌面会话中执行。

端到端测试用 Python 3 标准库直接与编译产物进行 MCP 通信。批处理使用临时文件夹和独立扩展安装目录。实时测试需打开已安装匹配扩展的 Aseprite，关闭全部文档并保留空窗口。测试期间不要操作该窗口。脚本会创建并关闭测试画布，验证真实撤销、重做、选区移动、关联帧、事件和预览，再多次重连并读回未保存的像素。末尾会保留空窗口。

```sh
python3 tests/acceptance.py
python3 tests/acceptance.py --live
python3 tests/acceptance.py --live --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

确认应用还未启动时，可在实时测试中加 `--launch` 测试启动流程。空闲编辑器中已有文档时，可加 `--preserve-open`，脚本会使用临时画布并核对原有文档摘要和活动标签页是否恢复。通过 mcp-lazy 验证时需使用独立的空闲会话。端口被其他进程占用时，先核对会话归属。

## 编辑反馈

在专用空编辑器上运行 `python3 -B tests/feedback.py --live --stress`。去掉 `--live` 只测 Batch 和 Session。加 `--server /path/to/entry` 可验证已安装的启动入口。脚本覆盖 15 个支持反馈的工具，对比单步和批量编辑与三次独立读取的结果，逐字节核对 PNG，并检查非法参数、步骤失败、反馈失败、保存边界和撤销重做。压力模式为每个后端增加 100 次交替进行的单步和批量编辑。

## 常驻无头会话

Live 和 Session 共用元数据撤销、未保存关闭保护、保存回读和越界画布回滚测试。无头测试还会检查自动生成的图层名，以及 RGB、灰度、索引色三种模式下的选区和像素移动。压力测试会在绘图过程中穿插元数据编辑、选区移动和越界扩画布请求。

使用 `--live` 时请准备一个没有打开文档的专用编辑器。可用 `ASEPRITE_TEST_PORT` 指定该编辑器的桥接端口。测试覆盖 29 个 Session 工具、回滚、旧句柄失效、崩溃恢复和两个后端之间的文件保护，也会检查草稿替换、存储故障、UTF-8 边界、覆盖授权、颜色隔离和查询超限后的撤销历史。压力测试启动两个共享恢复目录的独立客户端，各执行 1,000 轮编辑和回读，定期撤销、重做、预览，最后核对保存的文件。去掉全部参数可单独运行无头回归。

```sh
python3 -B tests/headless.py --live --stress
```

## Agent 技能

完成 release 构建后，第一条命令可单独测试协议。后两条还会在 Aseprite 中使用临时精灵运行全部 6 个工作流。最后一条需要独立的 mcp-lazy 启动入口。

```sh
python3 -B tests/skills.py
python3 -B tests/skills.py --examples
python3 -B tests/skills.py --examples --lazy --server "$HOME/.local/bin/mcp/aseprite-mcp"
```

测试 mcp-lazy 时，启动入口应指向相同版本的服务。包装器还会提供一个生命周期管理工具。

## 进程与压力测试

完成 release 构建后，用 `python3 tests/batch_process.py` 模拟进程卡住、无效响应和管道被继承，无需启动 Aseprite。服务端和验收客户端共用 `data/timeouts.json` 的默认值。客户端额外预留 10 秒用于清理及错误返回。可选的 `python3 tests/batch_stress.py` 会用真实 Aseprite 测量 1,410 次调用，包含两个客户端并发的场景。

## 草稿与预览验收

构建 release 二进制后，用专用空编辑器依次执行 `python3 -B tests/incremental.py --stress --live` 和 `python3 -B tests/review.py --stress --live`。纯无头测试可省略 --live。前者将每次重建的图像与全新完整 PNG 对比。后者使用临时原生文件和不支持表单的客户端，检查 initialize 和 server/discover 两种入口、同一审阅编号并发写回、旧编号失效、断连、放弃、另存、冲突及 Live 未保存内容隔离。通过 mcp-lazy 验收时，给 review.py 传入 `--server 路径 --lazy` 测试其 initialize 入口。

使用专用空白编辑器运行 `python3 -B tests/workflows.py --live --stress`，每种后端执行 100 轮编辑、重放、状态查询和风格校验。省略 `--live` 仅测 Batch 和 Session。

用 `python3 -B tests/style.py --stress` 验证 Batch 和 Session 的风格提取、结构检查、视觉对照、修正与防覆盖。对空白独立编辑器追加 `--live-only` 单测 Live。每个后端完成 100 轮导出和冲突检查。可用 `--evidence 新目录` 保留对照图。 每轮还会拒绝过期预览。用例覆盖规范重名字段、编号图片、修正引入新违规、并发写入、2400 × 2400 大图和 macOS 中已移动文件的等价路径。 压测还验证 Live 文件别名读取未保存画面、Session 连续编号路径保护和三个后端对违规恶化的拦截，并回读导出图核对高光。

## 素材验收

使用空闲的独立编辑器执行 `python3 -B tests/assets.py --live --stress --godot godot`。有授权的 Unity 6 编辑器可追加 `--unity /path/to/Unity`。两个引擎都使用临时项目。Godot 推进实际播放并逐帧核对。Unity 导入两份素材，在带有 Animator 和 SpriteRenderer 的临时对象上采样四段动画，要求 12 个采样点的精灵全部符合预期。再次启动编辑器播放已保存的动画，并导入自动排版的宽图集。素材检查还覆盖 PNG 回滚、索引色透明度、反向预览与风格检查去重。`tests/batch_process.py` 在写入阻塞时取消排队中的 32 个带编号保存和 1 个普通保存，并核对文件和实际调用记录。省略某个引擎只检查其生成文件。

执行 `python3 -B tests/profiles.py` 检查工具与技能筛选。追加 `--lazy /path/to/mcp-lazy` 检查切换配置后的工具列表缓存。可用 tiktoken 0.12.0 追加 `--tokens`，按 o200k_base 统计紧凑输入 Schema。

| 工具集 | 工具数 | 技能数 | 输入 Token |
|---|---:|---:|---:|
| `all` | 42 | 6 | 35,696 |
| `animation` | 22 | 3 | 19,390 |
| `base` | 13 | 2 | 7,055 |
| `drawing` | 24 | 4 | 22,599 |
| `drawing,animation,export` | 31 | 6 | 30,514 |
| `export` | 16 | 3 | 10,065 |

统计仅包含输入 Schema。客户端可能按需加载工具，或加入自己的提示词。测试将四次调用合并为一次事务，编辑调用减少 75%，对比像素、时长和属性。步数上限仍为 64。

原有 27 个批量操作

`edit_layers.add`, `edit_layers.update`, `edit_frames.add`, `edit_frames.set_duration`, `draw.pixels`, `draw.shapes`, `draw.text`, `remove_content.clear_pixels`, `edit_colors.replace`, `edit_cels.update`, `edit_cels.copy`, `remove_content.cel`, `edit_tags_and_slices.add_tag`, `edit_tags_and_slices.update_tag`, `edit_tags_and_slices.delete_tag`, `edit_tags_and_slices.add_slice`, `edit_tags_and_slices.update_slice`, `edit_tags_and_slices.delete_slice`, `inspect_metadata.anchors`, `edit_animation_tracks.anchors`, `edit_animation.tween`, `edit_animation.mirror`, `edit_selection.transform`, `edit_colors.remap`, `edit_colors.outline`, `inspect_metadata.events`, `edit_animation_tracks.events`

新增 4 个操作

`edit_frames.move`, `edit_animation.repair`, `edit_metadata.properties`, `inspect_metadata.properties`

资源测试还会核对文件字节和时间戳、实际重做效果、嵌套属性校验、重新打开后的插件数据、硬链接参考图和跨调色板的渲染颜色。Unity 会核对原图元数据、其他未保存资源及多次部分导入失败后的回滚结果。

压力模式在每个后端执行 100 轮，逐轮检查相同属性值、带文本注释的 PNG、越界整数在请求登记前被拒绝，以及重叠标签下的双向移帧。另验证拆分标签时的回滚、撤销与重做、整数边界保存及导出片段的帧归属。

资产测试通过原生 API 删帧，分别构造越界锚点和事件。压力模式在各后端对每种情况执行 100 次先绘制再镜像失败的事务，核对源文件、像素、历史、标签和标记，并检查导出未留下半成品。明确修正后重新打开文件，检查新帧和导出的事件。另用独立样例验证重复锚点和事件。

测试还会重新打开索引图并渲染，核对一次增删多帧后的颜色，检查调色板缺色和锚点偏移溢出时的回滚。压力模式在每个后端重复这些失败场景 100 轮，在 Session 中遍历全部合法帧时长。三个后端都检查修复、移帧、镜像、保存和图集导出后的毫秒值。
