# Aseprite MCP RS 性能实测 | Batch 与 Session

[首页](../README.zh-CN.md) · [常驻无头会话](guide.zh-CN.md#常驻无头会话) · [测试说明](testing.zh-CN.md) · [English](benchmark.md)

**逐帧预览一段 24 帧动画需要多久？** 在 Apple M5 Pro 上，Aseprite MCP RS v0.9.0 预览[小狐狸动画](assets/moonrun.aseprite)的耗时中位数为 Session **130.6 毫秒**、Batch **1,860.0 毫秒**。两者相差 **14.24 倍**，每帧 PNG 与参考结果逐字节一致。

Session 在多次调用间复用同一个无头 Aseprite 进程，适合反复编辑和预览同一张画布。Batch 每次请求都启动新进程，默认保存修改。这里测量的是同一张 192 × 54 像素画的连续预览，无法据此估算单次导出、大型多图层文档或整段 AI 对话的提速。

## 六轮计时

| 轮次 | 先运行 | Batch（毫秒） | Session（毫秒） |
| ---: | --- | ---: | ---: |
| 1 | Batch | 1,871.1 | 125.0 |
| 2 | Session | 1,832.8 | 124.8 |
| 3 | Batch | 2,115.9 | 140.0 |
| 4 | Session | 2,015.3 | 156.2 |
| 5 | Batch | 1,848.9 | 133.6 |
| 6 | Session | 1,803.5 | 127.6 |
| **中位数** | | **1,860.0** | **130.6** |

- **环境**　Apple M5 Pro，macOS 27.3.1，本地编译的 Aseprite `1.3.18.7-dirty-dev`（API 42），Rust 1.99.1 发布构建，Python 3.9.6，临时文件放在内存盘。
- **方法**　两种模式各预热一次，随后轮换先后顺序。每次计时前都新建并初始化 MCP 服务，使用独立的编辑器配置目录。通过 stdio 依次调用 24 次 `preview`，逐帧读取第 1 至 24 帧。Session 包含启动无头进程、打开和关闭文档的时间。计时不含 MCP 初始化和服务退出。
- **校验**　每轮将每帧 PNG 与 Batch 预热时的相应帧比对，检查原文件字节未变。用未舍入的中位数计算倍数。测试不设置速度达标线。

## 双客户端并发

两个客户端各使用独立的 16 × 16 画布和进程，共用恢复目录。**2,000 组**绘制与读回的颜色全部正确。期间还检查撤销、重做、选区移动、草稿被替换、非法缩放、进程是否保持以及存盘后的像素。下表只统计每次绘制及紧接着的读回耗时。

| 客户端 | 组数 | 中位数 | 第 95 百分位 |
| --- | ---: | ---: | ---: |
| 0 | 1,000 | 0.76 毫秒 | 1.05 毫秒 |
| 1 | 1,000 | 0.77 毫秒 | 1.11 毫秒 |

## 复现方法

单独安装 Aseprite、稳定版 Rust 和 Python 3.9 以上版本。必要时设置 [`ASEPRITE_PATH`](guide.zh-CN.md#环境变量)。在新目录执行以下命令，无需打开图形界面或安装桥接扩展。

```sh
git clone --branch v0.9.0 --depth 1 https://github.com/wjqburning/aseprite-mcp-rs.git
cd aseprite-mcp-rs
cargo build --locked --release
python3 -B tests/headless.py --stress
```

[查看测试代码](https://github.com/wjqburning/aseprite-mcp-rs/blob/v0.9.0/tests/headless.py)。脚本会先运行回归测试。建议在同一台机器上比较结果，并记录编辑器版本、存储介质和后台负载。
