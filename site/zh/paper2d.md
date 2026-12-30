# 从 Aseprite 导出到 Unreal Paper2D

Aseprite MCP RS 会导出 PNG 图集和同名的 .paper2dsprites 描述文件。把两者放在同一目录，在 Unreal Editor 导入描述文件即可创建精灵。

## 试用示例文件

下载 [moonrun.png](/aseprite-mcp-rs/assets/moonrun.png) 和 [moonrun.paper2dsprites](/aseprite-mcp-rs/assets/moonrun.paper2dsprites)，保留这两个文件名。上方播放器读取的就是这张图集。要亲自导出，请在空目录中放入原稿，把以下参数传给 `tools/call`。

```json
{"name":"export_paper2d","arguments":{"backend":"batch","sprite":"moonrun.aseprite","file":"moonrun.png","columns":4}}
```

输出目录必须存在，两个文件名都必须未被占用。每格包含完整的 192 × 54 画布，四列六行得到 **768 × 324** 像素的图集。

## 检查对齐和播放顺序

- 第 0 格对应原稿第 1 帧。第 4 格位于第二行开头，坐标为 (0, 54)。默认中心轴点存为 (0.5, 0.5)。
- 角色可用 `pivot` 指定画布像素坐标，或用 `pivotAnchor` 指定每一帧都存在的锚点名称。缺少锚点会取消导出。
- `moonrun` 片段正向播放 1,920 毫秒。播放到第 `j` 步时，读取 `frames[clip.cells[j]].events`。本示例没有事件。

## 还需在项目中完成什么？

在项目中制作 Flipbook、配置 Anim Notify。默认导入器不会把额外的片段与事件字段自动绑定到游戏逻辑。参阅[动画事件示例](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/examples.zh-CN.md#动画事件与-unreal-engine-导出)。
