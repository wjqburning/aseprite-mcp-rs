# 用 AI 智能体制作像素动画

用原生精灵文件保留可编辑图层，逐帧检查动作，最终交付 GIF。示例 Moonrun 共 24 帧，每帧停留 80 毫秒。

## 先看原始节奏

把上方原稿下载到空目录中。拖动滑块，观察狐狸落地和腾空时爪子的位置。一个完整循环为 1.92 秒。修改前请智能体通过 `inspect_sprite` 核对标签和帧时长。

## 试着改变节奏

> 用 Session 打开 moonrun.aseprite，在副本上用 edit_frames.set_duration 把第 1 帧改为 160 毫秒。核对总时长并预览循环，再另存为 slow-start.aseprite。保留原稿。

首帧增加 80 毫秒后，总时长应为 **2,000 毫秒**。看看这次停顿是强化了动作，还是让循环显得卡顿。更喜欢原本的节奏时，可直接从原稿导出。

## 导出原版 GIF

将下列内容作为 `tools/call` 参数，每次导出都用新文件名。

```json
{"name":"export_assets","arguments":{"backend":"batch","sprite":"moonrun.aseprite","operation":{"kind":"gif","tag":"moonrun","scale":4,"file":"moonrun.gif"}}}
```

输出应为 **768 × 216** 的 GIF。可以和[参考动画](/aseprite-mcp-rs/assets/moonrun.gif)对比。GIF 时长精度为 10 毫秒，像素只支持全透明或不透明。请保留分层原稿。想从空画布开始，可跟着[两帧动画示例](https://github.com/wjqburning/aseprite-mcp-rs/blob/main/docs/examples.zh-CN.md#绘制并读回一个像素)操作。
