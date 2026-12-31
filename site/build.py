"""Render the bilingual guides into target/pages/aseprite-mcp-rs."""
import json
import shutil
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urljoin

import mistune
from mistune.renderers.markdown import MarkdownRenderer

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
BASE = "/aseprite-mcp-rs/"
ORIGIN = "https://wjqburning.github.io"
REPO = "https://github.com/wjqburning/aseprite-mcp-rs"
LANGUAGES = {"en": "English", "zh": "简体中文"}
HOME = {
    "en": ("Pixel art for AI agents", "Connect Codex or Claude Code to Aseprite. Edit sprites in the background or on a live canvas, check animation loops and export to Unreal Paper2D."),
    "zh": ("用 AI 智能体编辑像素画", "让 Codex 或 Claude Code 在后台或打开的 Aseprite 画布上编辑像素画，检查动画循环并导出到 Unreal Paper2D。"),
}
OUT = ROOT / "target/pages" / BASE.strip("/")
TOPICS = [
    ("headless", "Install & edit", "安装与无头编辑"),
    ("codex", "Codex setup", "配置 Codex"),
    ("claude-code", "Claude Code setup", "配置 Claude Code"),
    ("editing-modes", "Batch, Session & Live", "三种编辑模式"),
    ("animation", "Sprite animation", "制作像素动画"),
    ("animation-checks", "Animation checks", "检查动画"),
    ("paper2d", "Unreal Paper2D", "导出到 Paper2D"),
    ("skills", "Skills over MCP", "Skills over MCP"),
    ("comparison", "Server comparison", "同类项目对比"),
    ("benchmark", "Performance", "性能实测"),
]
template = Template((SITE / "layout.html").read_text())
markdown = mistune.create_markdown(escape=True, plugins=["table"])


def url(lang, slug=""):
    return BASE + ("zh/" if lang == "zh" else "") + (slug + "/" if slug else "")


def article(lang, slug):
    if slug == "benchmark":
        name = "benchmark.zh-CN.md" if lang == "zh" else "benchmark.md"
        _, _, body = (ROOT / "docs" / name).read_text().split("\n\n", 2)
        title, lead = (
            ("Batch、Session 与 Live 性能实测", "用同一份 24 帧动画比较启动耗时、内存、逐步和批量编辑、GIF 导出与工具调用的 Token 数。")
            if lang == "zh" else
            ("Batch, Session and Live benchmarks", "Compare startup, memory, individual and grouped edits, GIF export and tool token counts on the same 24-frame animation.")
        )
        body = body.replace("(assets/", f"({BASE}assets/").replace("(guide.", f"({REPO}/blob/main/docs/guide.")
    else:
        heading, lead, body = (SITE / lang / f"{slug}.md").read_text().split("\n\n", 2)
        title = heading.removeprefix("# ")
    return title, lead, body


class GuideMarkdown(MarkdownRenderer):
    """Keep examples intact when moving a guide under its language section."""
    def __init__(self, canonical):
        super().__init__()
        self.canonical = canonical

    def link(self, token, state):
        attrs = token["attrs"]
        absolute = urljoin(self.canonical, attrs["url"])
        return super().link(dict(token, attrs=dict(attrs, url=absolute), label=None), state)

    def heading(self, token, state):
        attrs = token["attrs"]
        return super().heading(dict(token, attrs=dict(attrs, level=min(6, attrs["level"]+2))), state)


def indexes(guides):
    intro = "# Aseprite MCP RS\n\n> " + " ".join(HOME[lang][1] for lang in LANGUAGES)
    brief = [intro, f"[Full text · 完整文档]({ORIGIN}{BASE}llms-full.txt)"]
    full = [intro]
    seen = {}
    for lang, label in LANGUAGES.items():
        section = f"## {label}\n\n"
        home = f"[{HOME[lang][0]}]({ORIGIN}{url(lang)})"
        entries = ["- " + home]
        full.append(section + home)
        for slug, (title, lead, body) in guides[lang].items():
            canonical = ORIGIN + url(lang, slug)
            content = " ".join(body.split())
            if not content or content in seen:
                raise ValueError(f"Empty or duplicate guide at {canonical}, previous {seen.get(content)}")
            seen[content] = canonical
            link = f"[{title}]({canonical})"
            entries.append(f"- {link} — {lead}")
            render_text = mistune.create_markdown(renderer=GuideMarkdown(canonical))
            full.append(f"### {link}\n\n{lead}\n\n{render_text(body).strip()}")
        brief.append(section + "\n".join(entries))
    return {"llms.txt": "\n\n".join(brief) + "\n", "llms-full.txt": "\n\n".join(full) + "\n"}


def viewer(zh):
    alt = "月光下穿过森林的狐狸" if zh else "Fox running through a moonlit forest"
    return f"""<figure>
    <div class="scene" role="img" aria-label="{alt}"></div>
    <figcaption><b>Moonrun</b>
    <button id="play" hidden></button>
    <input type="range" min="1" max="24" value="1" aria-label="{'帧' if zh else 'Frame'}" hidden>
    <output hidden>01 / 24</output>
    <a href="{BASE}assets/moonrun.aseprite" download>{'下载原稿' if zh else 'Source'} ↓</a>
    </figcaption></figure>"""


def render(lang, pages, slug=""):
    zh = lang == "zh"
    def tr(en, cn):
        return cn if zh else en

    home = url(lang)
    other = url(tr("zh", "en"), slug)
    path = url(lang, slug)
    canonical = ORIGIN + path
    nav = ""
    cards = ""
    for n, (key, en, cn) in enumerate(TOPICS, 1):
        link = url(lang, key)
        label = tr(en, cn)
        current = ' aria-current="page"' if key == slug else ""
        nav += f'<a href="{link}"{current}><small>{n:02}</small>{escape(label)}</a>'
        cards += f'<a class="card" href="{link}"><small>{n:02}</small><span>{escape(pages[key][0])}</span><i>↗</i></a>'
    guides = tr("Guides", "专题指南")
    if slug:
        title, desc, body = pages[slug]
        n = list(pages).index(slug)
        target = TOPICS[(n+1) % len(TOPICS)]
        next_link = url(lang, target[0]) if n < len(TOPICS)-1 else home
        next_title = tr(target[1], target[2]) if next_link != home else guides
        demo = viewer(zh) if slug in ("animation", "animation-checks", "paper2d") else ""
        main = f"""<div class="reading">
        <aside><details><summary>{guides}</summary><nav>{nav}</nav></details></aside>
        <article><div class="overline">{guides} / {n+1:02}</div>
        <h1>{escape(title)}</h1><p class="lead">{escape(desc)}</p>{demo}{markdown(body)}
        <a class="next" href="{next_link}">{tr('Next','下一篇')} · {escape(next_title)} →</a></article></div>"""
    else:
        title, desc = HOME[lang]
        main = f"""<section class="hero">
        <div><div class="overline">{tr('Aseprite MCP RS · Field guide','Aseprite MCP RS · 使用指南')}</div>
        <h1>{tr('Pixel art for<br><em>AI agents.</em>', '用 AI 智能体<br><em>编辑像素画</em>')}</h1>
        <p>{desc}</p>
        <div class="buttons"><a class="primary" href="{home}headless/">{tr('Installation','安装指南')} →</a>
        <a href="{REPO}/releases/latest">{tr('Download','下载')} ↓</a></div></div>
        <div>{viewer(zh)}<p class="caption">192 × 54 px　·　24 {tr('frames','帧')}　·　80 ms</p></div></section>
        <section id="guides"><h2>{guides}</h2><div class="cards">{cards}</div></section>"""
    page_title = title + " | Aseprite MCP RS"
    data = {"@context": "https://schema.org", "@type": "TechArticle" if slug else "WebSite",
            "name": page_title, "description": desc, "url": canonical, "inLanguage": tr("en", "zh-CN"),
            "author": {"@type": "Person", "name": "wjqburning", "url": "https://github.com/wjqburning"}}
    doc = template.substitute(
        lang=data["inLanguage"], title=escape(page_title), desc=escape(desc),
        base=BASE, repo=REPO, canonical=canonical, home=home, guides=guides,
        en=ORIGIN+url("en",slug), zh=ORIGIN+url("zh",slug), alternate=other,
        language=tr("简体中文","English"), main=main, schema=json.dumps(data).replace("<", r"\u003c"),
        note=tr("Requires a separate Aseprite installation.", "需单独安装 Aseprite。"),
        issues=tr("Report an issue","反馈问题"), skip=tr("Skip to content","跳至正文"))
    dest = ROOT / "target/pages" / path.strip("/")
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "index.html").write_text(doc)
    return f"<url><loc>{canonical}</loc></url>"


if __name__ == "__main__":
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SITE / "assets", OUT / "assets")
    for name in ("moonrun.aseprite", "moonrun.gif", "moonrun-benchmark.jsonl"):
        shutil.copyfile(ROOT / "docs/assets" / name, OUT / "assets" / name)
    urls = []
    guides = {}
    for lang in LANGUAGES:
        pages = {slug: article(lang, slug) for slug, *_ in TOPICS}
        guides[lang] = pages
        urls.extend(render(lang, pages, key) for key in ["", *pages])
    for name, text in indexes(guides).items():
        (OUT / name).write_text(text, encoding="utf-8")
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls) + "\n</urlset>\n")
    print(f"Built {len(urls)} pages in {OUT}")
