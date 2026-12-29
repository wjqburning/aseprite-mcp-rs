"""Check SEP-2640 over stdio and run the published examples on disposable sprites."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from acceptance import ROOT, SERVER, fails, session


def check_catalog(c, lazy):
    caps = c.info["capabilities"]
    assert "resources" in caps and "tools" in caps
    assert caps["extensions"]["io.modelcontextprotocol/skills"] == {}
    definitions = json.loads((ROOT / "tools.json").read_text(encoding="utf-8"))
    expected = {t["name"] for t in definitions}
    assert len(expected) == 42
    assert set(c.catalog) == expected | ({"mcp_lazy_lifetime"} if lazy else set())
    identifier = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
    for name in expected:
        assert identifier.fullmatch(name) and ("_" in name or name in {"draw", "preview"}), name
        schema = c.catalog[name]["inputSchema"]
        for arm in schema["properties"].get("operation", {}).get("anyOf", []):
            kind, = arm["properties"]["kind"]["enum"]
            assert identifier.fullmatch(kind) and not kind.startswith(name + "_"), (name, kind)
    files = sorted(p for p in (ROOT / "skills").rglob("*") if p.is_file())
    assert len(files) == 6 and all(p.name == "SKILL.md" for p in files)
    listing = c.rpc("skills/list", {})
    resources = c.rpc("resources/list", {})
    assert not listing.get("nextCursor") and not resources.get("nextCursor")
    if c.discover:
        assert listing["cacheScope"] == "private" and listing["ttlMs"] == 0
    assert len(listing["skills"]) == len(resources["resources"]) == len(files)
    entries = {s["uri"]: s for s in listing["skills"]}
    links = {r["uri"]: r for r in resources["resources"]}
    for file in files:
        name = file.parent.name
        uri = f"skill://{name}/SKILL.md"
        doc = file.read_bytes()
        entry = entries[uri]
        assert entry["frontmatter"]["name"] == name
        assert entry["frontmatter"]["description"] == links[uri]["description"]
        assert links[uri]["name"] == name and links[uri]["mimeType"] == "text/markdown"
        assert entry["resources"] == [{"uri": uri, "size": len(doc),
            "digest": "sha256:" + hashlib.sha256(doc).hexdigest()}]
        assert c.rpc("skills/get", {"uri": uri})["skill"] == entry
        content, = c.rpc("resources/read", {"uri": uri})["contents"]
        assert content["uri"] == uri and content["mimeType"] == "text/markdown"
        assert content["text"].encode() == doc

    for uri in ["skill://unknown/SKILL.md", "file:///etc/hosts",
                "skill://aseprite-drawing/../aseprite-workspace/SKILL.md",
                "skill://aseprite-export/%2e%2e/Cargo.toml"]:
        fails("-32602", c.rpc, "skills/get", {"uri": uri})
        fails("-32602" if c.discover else "-32002", c.rpc, "resources/read", {"uri": uri})
    for method in ["skills/list", "resources/list"]:
        fails("-32602", c.rpc, method, {"cursor": "invalid"})
    print("Verified 6 skills and resources, manifests, URI errors and 42 tools",
          "via mcp-lazy" if lazy else "via server/discover" if c.discover else "via initialize")


def check_examples(c, root):
    for topic in ["workspace", "drawing", "animation", "inspection", "palette", "export"]:
        name = "aseprite-" + topic
        # Run the checked-in examples whose exact bytes were verified above.
        text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        block = text.split("```jsonl\n")[1].split("\n```")[0]
        calls = [json.loads(line) for line in block.splitlines()]
        original = (root / "demo.aseprite").read_bytes()
        results = [c.call(q["name"], **q["arguments"]) for q in calls]
        if topic == "workspace":
            assert not results[1]["changedFrames"]
            # Aseprite serializes the checkpoint. Restore copies that checkpoint verbatim.
            assert (root / "recovered.aseprite").read_bytes() == (root / "before.aseprite").read_bytes()
            assert (root / "demo.aseprite").read_bytes() == original
        elif topic == "drawing":
            assert results[-1]["rows"] == [["#ff3300ff"]]
        elif topic == "animation":
            assert results[-1]["frames"] == [1, 2, 3]
        elif topic == "inspection":
            assert results[0]["frameCount"] == 3 and results[1]["changedPixels"] > 0
            assert results[2]["visiblePixels"] == 5
            assert (root / "demo.aseprite").read_bytes() == original
        elif topic == "palette":
            assert "#ff3300ff" in results[0]["colors"] and "#0088ffff" in results[-1]["colors"]
            assert "#ff3300ff" not in results[-1]["colors"]
        elif topic == "export":
            assert (root / "demo.png").read_bytes().startswith(b"\x89PNG")
            doc = json.loads((root / "demo.paper2dsprites").read_text())
            assert len(doc["frames"]) == 3
            assert doc["frames"][0]["events"][0]["name"] == "step"
            assert doc["frames"][0]["pivot"] == {"x": 0.5, "y": 0.875}
        print(name, len(calls), "example calls passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--lazy", action="store_true")
    parser.add_argument("--examples", action="store_true", help="Requires Aseprite")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions must be enabled")
    binary = args.server.absolute()
    with tempfile.TemporaryDirectory(prefix="ase-skills-") as tmp:
        root = Path(tmp)
        if not args.lazy:
            with session(binary, root, False, discover=True) as c:
                check_catalog(c, False)
        with session(binary, root, False) as c:
            check_catalog(c, args.lazy)
            if args.examples:
                c.call("create_sprite", backend="batch", operation=dict(kind="blank", file="demo.aseprite", width=16, height=16, frames=3, layerName="ink"))
                c.call("draw", backend="batch", sprite="demo.aseprite", operation=dict(kind="pixels", frame=3, layer="ink", pixels=[dict(x=8, y=5, color="#ff3300")]))
                check_examples(c, root)


if __name__ == "__main__":
    main()
