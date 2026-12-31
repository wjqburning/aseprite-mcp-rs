"""Check generated files, navigation, page metadata and the sample player."""
from hashlib import sha256
import json
import re
import struct
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from build import BASE, ORIGIN, OUT, TOPICS, url


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = []
        self.alternates = {}
        self.urls = []
        self.ids = set()
        self.headings = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "h1":
            self.headings += 1
        if "id" in a:
            self.ids.add(a["id"])
        if a.get("rel") == "canonical":
            self.canonical.append(a["href"])
        if a.get("rel") == "alternate":
            self.alternates[a["hreflang"]] = a["href"]
        for attr in ["href", "src"]:
            if attr in a:
                self.urls.append(a[attr])


def check_pages():
    slugs = ["", *(key for key, *_ in TOPICS)]
    locations = [node.text for node in ElementTree.parse(OUT / "sitemap.xml").findall(".//{*}loc")]
    assert len(locations) == len(set(locations)) == 22
    titles, descriptions = set(), set()
    for lang in ["en", "zh"]:
        for slug in slugs:
            path = url(lang, slug)
            canonical = ORIGIN + path
            assert canonical in locations
            source = (OUT / path.removeprefix(BASE) / "index.html").read_text()
            links = Links()
            links.feed(source)
            assert links.canonical == [canonical] and links.headings == 1, path
            assert links.alternates == {
                "en": ORIGIN + url("en",slug), "zh-CN": ORIGIN + url("zh",slug),
                "x-default": ORIGIN + url("en",slug)
            }
            assert all(url(lang, key) in links.urls for key in slugs), path
            schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>',source)[1])
            assert schema["url"] == canonical
            titles.add(schema["name"])
            descriptions.add(schema["description"])
            for link in links.urls:
                dest = urlsplit(urljoin(canonical, link))
                assert dest.scheme == "https", link
                if dest.hostname != urlsplit(ORIGIN).hostname:
                    continue
                assert dest.path.startswith(BASE)
                if dest.path.endswith("/"):
                    assert ORIGIN + dest.path in locations, (path, link)
                else:
                    assert (OUT / dest.path.removeprefix(BASE)).is_file(), link
                if dest.path == path and dest.fragment:
                    assert dest.fragment in links.ids
    assert len(titles) == len(descriptions) == len(locations)


def check_player():
    sheet = json.loads((OUT / "assets/moonrun.paper2dsprites").read_text())
    png = (OUT / "assets" / sheet["meta"]["image"]).read_bytes()
    assert struct.unpack_from(">II", png, 16) == (768,324)
    assert len(sheet["frames"]) == 24
    for index, frame in enumerate(sheet["frames"]):
        assert frame["sourceFrame"] == index + 1 and frame["durationMs"] == 80
        assert frame["frame"] == dict(x=index%4*192, y=index//4*54, w=192, h=54)


def check_comparison():
    assets = OUT / "assets"
    record = json.loads((assets / "moonrun-comparison.json").read_text())
    assert record["sourceSha256"] == sha256((assets / "moonrun.aseprite").read_bytes()).hexdigest()
    assert [row["project"] for row in record["results"]] == ["wjqburning", "asugan", "Dizzd", "shin2344234"]
    for row in record["results"]:
        assert row["reopenedDurationsMs"] == [160] + [80] * 23
        assert row["tag"] == ["moonrun", 1, 24]
        assert row["matchingFrames"] == 24 and row["gifDurationMs"] == 2000
        if row["project"] in ("wjqburning", "asugan"):
            assert row["extra"] == dict(seamPixels=1847, groupedEndpointsMs=[120, 120],
                                        restoredEndpointsMs=[160, 80])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    check_pages()
    check_player()
    check_comparison()
    print("22 pages, links, alternate URLs, sitemap, structured data and 24 atlas cells verified")
