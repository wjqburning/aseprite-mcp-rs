# 检测像素动画中的错误

用 analyze_frames 筛查时间和循环问题，再逐帧检查实际画面。像素变化大可能来自正常运动，检查结果为零也可能漏掉不自然的姿势。

## 复现 Moonrun 的检查结果

下载上方原稿。以下每一行是一次 `tools/call` 的参数。两次调用都只读文件，不写回。

```jsonl
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"validate","tag":"moonrun","loop":true}}}
{"name":"analyze_frames","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"compare","from":24,"to":1}}}
```

| v0.9.0 实测项目 | 结果 |
| --- | --- |
| 帧数与总时长 | 24 帧，1,920 毫秒 |
| 自动检查 | 报告 0 个问题 |
| 第 24 帧 → 第 1 帧 | 1,847 个像素变色，新增和移除均为 0 |

## 判断衔接是否自然

把滑块从第 24 帧移回第 1 帧。分开观察狐狸和滚动的森林。工具比较的是整张合成画面，背景的移动也会计入变化量。调整动作前，先和第 23 帧到第 24 帧的过渡比较。

## 检查脚底打滑

检查自己的走路动画时，用 `edit_animation_tracks` 在脚掌着地的每帧添加名为 `foot` 的锚点。指定 `kind=validate`、`anchor="foot"`、着地帧范围及 `maxAnchorDrift=1`，容许一像素偏移。偏移相对于首个可用锚点计算。请先排查缺失点，并排除腾空阶段。Moonrun 原稿没有预设脚底锚点。
