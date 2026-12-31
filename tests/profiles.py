"""Exercise the live stdio tool catalog, including reduced profiles and hidden calls."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from acceptance import ROOT, SERVER, fails, session

PROFILES = ["all", "base", "drawing", "animation", "export", "drawing,animation,export"]


def profiles(binary, encoding, lazy):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        all_tools = {t["name"] for t in json.loads((ROOT/"tools.json").read_text())}
        for value in ("", "typo", "drawing,all", "base,"):
            p = subprocess.run([binary, "--tools", value], input=b"", capture_output=True, timeout=8,
                               env=dict(os.environ, ASEPRITE_MCP_PORT="0"))
            assert p.returncode and b"--tools" in p.stderr, p.stderr
        prefix = [lazy,"run","--idle-timeout","0","--"] if lazy else []
        for index, profile in enumerate(PROFILES + (["all","base"] if lazy else [])):
            cmd = prefix + [binary, "--tools", profile]
            env = {"XDG_CACHE_HOME":str(root/"cache"),"MCP_LAZY_NO_UPDATE_CHECK":"1"} if lazy else {}
            with session(cmd, root, False, env) as c:
                if lazy:
                    del c.catalog["mcp_lazy_lifetime"]
                tools = set(c.catalog)
                assert tools <= all_tools and (tools == all_tools) == (profile == "all")
                if profile!="all":
                    fails("unknown tool", c.call, "run_lua", backend="batch", code="return 1", mutates=False)
                if "apply_batch" in tools:
                    props = c.catalog["apply_batch"]["inputSchema"]["properties"]
                    ops = props["operations"]["items"]["properties"]["tool"]["enum"]
                    assert {k.split(".")[0] for k in ops} <= tools
                    if "edit_animation" not in tools:
                        fails("-32602", c.call, "apply_batch", operations=[dict(tool="edit_animation.mirror", args={})])
                skills = c.rpc("skills/list", {})["skills"]
                assert len(skills) == len(c.rpc("resources/list", {})["resources"])
                names = {s["frontmatter"]["name"].split("-")[1] for s in skills}
                assert {"workspace","inspection"} <= names, names
                for x in ("animation","drawing","export"):
                    assert (x in names) == (profile=="all" or x in profile), names
                for skill in skills:
                    uri = skill["uri"]
                    body = c.rpc("resources/read", {"uri":uri})["contents"][0]["text"]
                    assert body.startswith("---")
                    for line in body.split("```jsonl\n")[1].split("\n```")[0].splitlines():
                        assert json.loads(line)["name"] in tools
                if "drawing" not in names:
                    fails("Unknown skill", c.rpc, "skills/get", {"uri":"skill://aseprite-drawing/SKILL.md"})
                path = str(root/f"art-{index}.aseprite")
                c.call("create_sprite", backend="batch", operation=dict(kind="blank", width=8, height=8, file=path))
                def edit(tool, kind, **kw):
                    return c.call(tool, backend="batch", sprite=path, operation=dict(kind=kind, **kw))
                if "drawing" in names:
                    edit("draw","pixels",pixels=[dict(x=0,y=0,color="#ff0000")])
                    assert edit("analyze_frames","stats")["visiblePixels"] == 1
                if "animation" in names:
                    edit("edit_frames","add",empty=True)
                    assert edit("inspect_sprite","info")["frames"]==2
                if "export" in names:
                    edit("export_assets","pack",file=path+".pack")
                    assert (Path(path+".pack")/"manifest.json").exists()
                schemas = json.dumps([t["inputSchema"] for t in c.catalog.values()], separators=(",",":"),ensure_ascii=False)
                print(profile, len(tools), len(skills), len(schemas.encode()), len(encoding.encode(schemas)) if encoding else "-",
                      " ".join(sorted(tools)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokens", action="store_true", help="Use optional tiktoken o200k_base")
    ap.add_argument("--lazy", type=Path, help="Path to mcp-lazy for a cache switching check")
    opts = ap.parse_args()
    if not __debug__:
        ap.error("Enable assertions")
    enc = None
    if opts.tokens:
        import tiktoken
        enc = tiktoken.get_encoding("o200k_base")
    profiles(SERVER, enc, opts.lazy)
