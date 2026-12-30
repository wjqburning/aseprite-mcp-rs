# Aseprite MCP RS documentation site

[English site](https://wjqburning.github.io/aseprite-mcp-rs/) · [中文站](https://wjqburning.github.io/aseprite-mcp-rs/zh/)

Run from the repository root with Python 3.10+ and Node.js. The site uses one build-only Python dependency. No editor or API key is needed.

在仓库根目录使用 Python 3.10 以上版本和 Node.js。仅构建时需要一个 Python 依赖，无需编辑器或 API 密钥。

```sh
python3 -m venv target/pages-env
target/pages-env/bin/python -m pip install --require-hashes -r site/requirements.txt
target/pages-env/bin/python site/build.py
target/pages-env/bin/python site/check.py
node --check site/assets/site.js
python3 -m http.server 8000 --bind 127.0.0.1 --directory target/pages
```

Open [the local preview](http://127.0.0.1:8000/aseprite-mcp-rs/). In each language, keep a heading, a plain-text summary and the Markdown body separated by blank lines. The benchmark reuses `docs/benchmark*.md`. Preview both languages before pushing. Only the generated site is deployed from `main`.

打开[本地预览](http://127.0.0.1:8000/aseprite-mcp-rs/)。中英文专题的标题、纯文本摘要和 Markdown 正文之间各留一个空行。性能页复用 `docs/benchmark*.md`。推送前检查两个语言版本。部署仅发布 `main` 构建出的静态站点。

The player uses the two Moonrun files exported by the [Paper2D example](en/paper2d.md). When updating the sprite, regenerate both files together and verify timing and geometry.

播放器使用 [Paper2D 示例](zh/paper2d.md)导出的两个文件。更新原稿时请同时重新导出这两个文件，并核对时长与图集布局。
