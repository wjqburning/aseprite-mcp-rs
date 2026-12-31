# Aseprite MCP RS documentation site

[English site](https://wjqburning.github.io/aseprite-mcp-rs/) · [中文站](https://wjqburning.github.io/aseprite-mcp-rs/zh/)

Run from the repository root with Python 3.10+ and Node.js. The site uses one build-only Python dependency. No editor or API key is needed.

在仓库根目录使用 Python 3.10 以上版本和 Node.js。仅构建时需要一个 Python 依赖，无需编辑器或 API 密钥。

```sh
python3 -m venv target/pages-env
target/pages-env/bin/python -m pip install --require-hashes -r site/requirements.txt
target/pages-env/bin/python site/build.py
target/pages-env/bin/python site/check.py
target/pages-env/bin/python site/test_indexes.py
node --check site/assets/site.js
python3 -m http.server 8000 --bind 127.0.0.1 --directory target/pages
```

Open [the local preview](http://127.0.0.1:8000/aseprite-mcp-rs/). In each language, keep a heading, a plain-text summary and the Markdown body separated by blank lines. The benchmark reuses `docs/benchmark*.md`. Preview both languages before pushing. Only the generated site is deployed from `main`.

打开[本地预览](http://127.0.0.1:8000/aseprite-mcp-rs/)。中英文专题的标题、纯文本摘要和 Markdown 正文之间各留一个空行。性能页复用 `docs/benchmark*.md`。推送前检查两个语言版本。部署仅发布 `main` 构建出的静态站点。

The player uses the two Moonrun files exported by the [Paper2D example](en/paper2d.md). When updating the sprite, regenerate both files together and verify timing and geometry.

播放器使用 [Paper2D 示例](zh/paper2d.md)导出的两个文件。更新原稿时请同时重新导出这两个文件，并核对时长与图集布局。

## Text indexes and crawl checks · 文本索引与抓取检查

The site build produces [llms.txt](https://wjqburning.github.io/aseprite-mcp-rs/llms.txt) and [llms-full.txt](https://wjqburning.github.io/aseprite-mcp-rs/llms-full.txt) from the same English and Chinese sources as the HTML. The first lists both homepages and 20 guides. The second includes the guide text, examples and absolute links. Edit the Markdown sources. The Pages workflow checks both downloads against the build hashes after deployment.

站点从生成 HTML 的中英文原稿构建两份索引。简版列出两个首页和 20 篇专题，完整版包含正文、示例和完整网址。修改原稿即可更新索引。Pages 部署后会下载两个文件并与本次构建的哈希比对。

On 2026-12-31, HTTP GET returned 200 for the two homepages, 20 topic pages and sitemap. [The origin’s robots.txt](https://wjqburning.github.io/robots.txt) returned 404. This project deploys only under `/aseprite-mcp-rs/`. Only the origin owner can set the [root crawler rules](https://developers.google.com/search/docs/crawling-indexing/robots/robots_txt). Successful requests show reachability, without establishing search inclusion or crawler adoption of the [llms.txt proposal](https://llmstxt.org/).

2026-12-31 实测两个首页、20 篇专题和站点地图均返回 HTTP 200，根域 `/robots.txt` 返回 404。本站只部署在 `/aseprite-mcp-rs/`，根域抓取规则由根站点管理。页面可访问不代表搜索引擎已收录，也无法据此判断爬虫是否采用文本索引。

## Reproduce the server comparison · 复现四项目对比

Run in a fresh checkout containing the comparison script. The recorded Aseprite MCP RS server came from `394cdb032cbcfa70b66cdbe81cb000a9d1629d17`. Keep this server build fixed when replaying the recorded run. The commands below use a POSIX shell, Cargo, Node.js, npm and uv. Set `ASEPRITE_PATH` to the same editor executable for every server. The test runs third-party programs directly on disposable copies, without registering MCP servers or installing GUI extensions.

在包含测试脚本的新检出目录中执行。复现本次结果时，主项目服务端需使用上方固定提交构建的二进制文件。下面的命令适用于 POSIX shell，需要 Cargo、Node.js、npm 和 uv。设置 `ASEPRITE_PATH` 指向同一个编辑器可执行文件。测试直接运行第三方程序，只操作临时副本，无需注册 MCP 服务或安装图形界面扩展。

```sh
set -eu
: "${ASEPRITE_PATH:?Set ASEPRITE_PATH to your Aseprite executable}"
export ASEPRITE_PATH
cargo build --release --locked
mkdir -p target/comparison
fetch_source() {
    dest=target/comparison/$1
    mkdir "$dest"
    curl -fsSL "https://codeload.github.com/$2/tar.gz/$3" -o "$dest.tgz"
    tar -xzf "$dest.tgz" --strip-components 1 -C "$dest"
}
fetch_source asugan asugan/aseprite-mcp-rust de3554d7e7aeb510146a67a075a4121cca726b6b
fetch_source dizzd Dizzd/aseprite_mcp 21bfadb08401da3fae76df36d16a8a0737e68638
fetch_source shin shin2344234/aseprite-mcp 496235e4d0c4359e0fc2d1c11ef89d19647f9326
for project in asugan dizzd; do
    (cd "target/comparison/$project" && cargo build --release --locked)
done
(cd target/comparison/shin && npm ci --ignore-scripts && npm run build && chmod +x dist/index.js)
for run in 1 2 3; do
    uv run --python 3.12 tests/compare_servers.py > "target/comparison/run-$run.json"
done
```

Compare the three outputs with the [recorded result](assets/moonrun-comparison.json). The script checks the source, native tag range, frame timings and decoded GIF frames. GIF file hashes can vary with encoders. A null `extra` means that workflow was not tested.

将三次输出与[记录样本](assets/moonrun-comparison.json)核对。脚本检查原稿、原生标签范围、帧时长及 GIF 每帧解码结果。不同编码器的 GIF 文件哈希可以不同。`extra` 为空表示未做附加测试。
