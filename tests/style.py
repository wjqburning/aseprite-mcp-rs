"""Check reference learning, visual review and no-clobber correction on real editors."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import struct
import sys
import tempfile

from acceptance import SERVER, fails, session, wait_for_editor
from asset_edges import canvas


def picture(c, target, tool, *, size=12, **op):
    result = c.rpc("tools/call", {"name": tool, "arguments": dict(**target, operation=op)})
    assert not result.get("isError"), result["content"][-1]
    png, metadata = result["content"]
    data = base64.b64decode(png["data"])
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    meta = json.loads(metadata["text"])
    side = int(size * meta["scale"])
    assert struct.unpack(">II", data[16:24]) == (3*side, side)
    assert side <= size * op["scale"] and 3*side*side <= 16 << 20
    if size == 12:
        assert side == 12*op["scale"]
    return meta, data


def draw(c, target, reference):
    ink, fill = ("#18243b", "#f4b861") if reference else ("#7260be", "#f2bb62")
    pixels = []
    for y in range(3, 10):
        for x in range(2, 10):
            if (x in (2, 9) and y in (3, 9)):
                continue
            edge = y in (3, 9) or x in (2, 9) or (x in (3, 8) and y in (4, 8))
            eye = y == 6 and x in (4, 7)
            pixels.append(dict(x=x, y=y, color=ink if edge else "#18243b" if eye else fill))
    if not reference:
        pixels.append(dict(x=0, y=0, color="#ff0000"))
    c.call("draw", **target, operation=dict(kind="pixels", layer="ink", frame=1, pixels=pixels))


def live_aliases(c, root, original, rounds):
    source = root/"canvas.png"
    source.write_bytes(original)
    aliases = [root/"linked.png", root/"symbolic.png"]
    os.link(source, aliases[0])
    aliases[1].symlink_to(source)
    with canvas(c, "live", source) as t:
        c.call("draw", **t, operation=dict(kind="pixels", layer=1, frame=1,
               pixels=[dict(x=0, y=0, color="#00FF00")]))
        before = c.call("inspect_sprite", **t, operation=dict(kind="info"))
        params = dict(frame=1, fixes=["palette"], file="hero02.json")
        for i in range(rounds):
            alias = dict(backend="live", sprite=str(aliases[i%2]))
            measured = c.call("analyze_frames", **alias, operation=dict(kind="derive_style"))
            assert "#00FF00" in measured["profile"]["palette"]
        for i, path in enumerate(aliases):
            alias = dict(backend="live", sprite=str(path))
            diff = c.call("analyze_frames", **alias, operation=dict(kind="compare_style",
                          frame=1, reference=str(source)))
            assert diff["difference"]["added"] == 1
            review = c.call("preview", **alias, operation=dict(kind="style", **params))
            assert review["referenceMetrics"]["isolatedPixels"] == 1
            out = root/f"alias-{i}.png"
            c.call("export_assets", **alias, operation=dict(kind="correct_style", **params,
                   previewId=review["previewId"], out=out.name))
            result = c.call("analyze_frames", backend="batch", sprite=str(out),
                            operation=dict(kind="derive_style"))
            assert result["measurements"][0]["isolatedPixels"] == 1
        after = c.call("inspect_sprite", **t, operation=dict(kind="info"))
        assert before["revision"] == after["revision"] and before["undoSteps"] == after["undoSteps"]
        assert all(path.read_bytes()==original for path in [source, *aliases])
    assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))


def numbered(c, root, backend, server, rounds):
    first, second = root/"hero01.png", root/"hero02.png"
    for path, color in [(first,"#0000FF"), (second,"#FF0000")]:
        path.with_suffix(".json").write_text(json.dumps(dict(palette=[color])))
        source = dict(backend="batch", sprite=str(root/"reference.aseprite"))
        params = dict(frame=1, fixes=["palette"], file=path.with_suffix(".json").name)
        review = c.call("preview", **source, operation=dict(kind="style", **params))
        c.call("export_assets", **source, operation=dict(kind="correct_style", **params,
               previewId=review["previewId"], out=path.name))
    snapshots = (first.read_bytes(), second.read_bytes())
    target = dict(backend=backend, sprite=str(first))
    def analyze(kind, **params):
        return c.call("analyze_frames", **target, operation=dict(kind=kind, **params))

    def check():
        assert analyze("derive_style")["profile"]["palette"] == ["#0000FF"]
        assert analyze("style", file="hero01.json")["frameCount"] == 1
        compare = dict(frame=1, reference=first.name, referenceFrame=2)
        fails("out of range", analyze, "compare_style", **compare)
        assert analyze("compare_style", **compare, referenceSequence=True)["difference"]["recolored"] > 0

    if backend == "session":
        with canvas(c, backend, first) as opened:
            target = opened
            check()
            assert len(analyze("derive_style", sequence=True)["measurements"]) == 2
            moved = root/"second-moved.png"
            second.rename(moved)
            try:
                for _ in range(rounds):
                    fails("open sprite", c.call, "export_assets", **source,
                          operation=dict(kind="correct_style", **params, previewId=review["previewId"], out=second.name))
                    assert not second.exists() and moved.read_bytes() == snapshots[1]
                assert analyze("derive_style", sequence=True, frames=[2])["profile"]["palette"] == ["#FF0000"]
            finally:
                if not second.exists():
                    moved.rename(second)
        if sys.platform == "darwin":
            old, moved = root/"Résumé.png", root/"moved.png"
            old.write_bytes(snapshots[0])
            with canvas(c, backend, old):
                old.rename(moved)
                for alias in ("Re\u0301sume\u0301.png", "RÉSUMÉ.png"):
                    fails("open sprite", c.call, "export_assets", **source,
                          operation=dict(kind="correct_style", **params, previewId=review["previewId"], out=alias))
                    assert not (root/alias).exists() and moved.read_bytes() == snapshots[0]
    else:
        check()
        if backend == "batch":
            assert analyze("derive_style", sequence=True)["profile"]["palette"] == ["#0000FF","#FF0000"]
            fails("out of range", analyze, "derive_style", frames=[2])
        params = dict(frame=1, fixes=["palette"], file="hero02.json")
        review = c.call("preview", **target, operation=dict(kind="style", **params))
        out = root/"race.png"
        export = dict(kind="correct_style", **params, previewId=review["previewId"], out=out.name)
        def write(client):
            try:
                client.call("export_assets", **target, operation=export)
                return True
            except RuntimeError as e:
                assert "exist" in str(e), e
                return False
        if backend == "batch":
            with session(server, root, False) as other, ThreadPoolExecutor(2) as pool:
                assert sum(pool.map(write, (c,other))) == 1
        else:
            assert write(c)
            assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
            live_aliases(c, root, snapshots[0], rounds)
        assert out.read_bytes() == snapshots[1]
    assert (first.read_bytes(), second.read_bytes()) == snapshots


def staged_repair(c, root, backend, rounds):
    rules = root/"detail.json"
    with canvas(c, backend, root/"detail.aseprite", width=8, height=8, layerName="ink") as t:
        pixels = [dict(x=x,y=1,color="#000000" if x<4 else "#ffffff") for x in range(1,5)]
        pixels.append(dict(x=7,y=4,color="#ffffff"))
        c.call("draw", **t, operation=dict(kind="pixels", layer=1, frame=1, pixels=pixels))
        fix = dict(frame=1, file=rules.name, fixes=["outline","isolated"])
        spec = dict(outlineColor="#000000", minOutlineCoverage=0.75, maxIsolated=0)
        rules.write_text(json.dumps(dict(spec, maxAspect=1.5)))
        review = c.call("preview", **t, operation=dict(kind="style", **fix))
        assert review["worsenedViolations"] == ["maxAspect"] and not review["canExport"], review
        assert review["newViolations"] == []
        blocked = root/"worsened.png"
        for _ in range(rounds):
            fails("worsens",c.call,"export_assets", **t, operation=dict(kind="correct_style",
                  **fix, previewId=review["previewId"], out=blocked.name))
            assert not blocked.exists()
        rules.write_text(json.dumps(spec))
        review = c.call("preview", **t, operation=dict(kind="style", **fix))
        assert review["changedPixels"] == review["removedPixels"] == 1 and review["canExport"]
        out = root/"detail.png"
        c.call("export_assets", **t, operation=dict(kind="correct_style", **fix,
               previewId=review["previewId"], out=out.name))
        actual = c.call("analyze_frames",backend="batch",sprite=str(out),operation=dict(kind="derive_style"))
        assert actual["profile"]["palette"] == ["#000000","#FFFFFF"]


def large_preview(c, root):
    with canvas(c, "batch", root/"large.aseprite", width=2400, height=2400, layerName="ink") as target:
        c.call("draw", **target, operation=dict(kind="pixels", layer="ink", frame=1,
               pixels=[dict(x=2399,y=2399,color="#00ff00")]))
        fix = dict(frame=1, fixes=["palette"], file="hero01.json")
        meta, _ = picture(c, target, "preview", kind="style", scale=4, size=2400, **fix)
        assert meta["sampleStep"] == 2 and meta["difference"]["recolored"] == 1
        out = root/"large.png"
        result = c.call("export_assets", **target, operation=dict(kind="correct_style", **fix,
                        previewId=meta["previewId"], out=out.name))
        assert result["changedPixels"] == 1
        assert struct.unpack(">II", out.read_bytes()[16:24]) == (2400,2400)


def run(c, root, backend, rounds, evidence, server):
    if backend == "live":
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
    assert len(set(c.catalog)-{"mcp_lazy_lifetime"}) == 42
    ref = root/"reference.aseprite"
    path = root/"candidate.aseprite"
    rules = root/"rules.json"
    opts = dict(width=12, height=12, frames=2, layerName="ink")
    with canvas(c, "batch", ref, **opts) as target:
        draw(c, target, True)
    original = ref.read_bytes()
    with canvas(c, backend, path, **opts) as t:
        def op(tool, kind, **kw):
            return c.call(tool, **t, operation=dict(kind=kind, **kw))

        draw(c, t, True)
        learned = op("analyze_frames", "derive_style", frames=[1, 2])
        assert learned["emptyFrames"] == 1
        spec = learned["profile"]
        assert spec["outlineColor"] == "#18243B" and spec["maxTones"] == 2
        assert spec["maxIsolated"] == 0 and spec["maxColors"] == 2
        op("export_assets", "style", file=rules.name, profile=spec)
        assert not op("analyze_frames", "style", file=rules.name)["issues"]
        saved = rules.read_bytes()
        fails("empty", op, "analyze_frames", "derive_style", frames=[2])
        fails("minAspect", op, "export_assets", "style", file="bad.json", profile=dict(minAspect=2,maxAspect=1))
        assert not (root/"bad.json").exists()
        draw(c, t, False)
        before = op("inspect_sprite", "info")
        disk = path.read_bytes() if path.exists() else None
        report = op("analyze_frames", "style", file=rules.name)
        reasons = {i["rule"] for i in report["issues"]}
        assert {"outlineColor", "maxTones", "maxIsolated", "palette", "padding"} <= reasons, report
        comparison = dict(kind="compare_style", frame=1, reference=ref.name, scale=12)
        metrics, review = picture(c, t, "analyze_frames", **comparison)
        assert metrics["difference"]["added"] == 1 and metrics["difference"]["removed"] == 0
        assert metrics["candidateMetrics"]["isolatedPixels"] == 1
        assert metrics["referenceMetrics"]["isolatedPixels"] == 0
        fix = dict(frame=1, file=rules.name, fixes=["palette","outline","isolated"])
        preview, png = picture(c, t, "preview", kind="style", scale=12, **fix)
        if evidence:
            (evidence/(backend+"-compare.png")).write_bytes(review)
            (evidence/(backend+"-preview.png")).write_bytes(png)
        assert preview["removedPixels"] == 1 and preview["changedPixels"] > 1
        assert not preview["remainingIssues"], preview
        assert op("preview", "style", **dict(fix, fixes=["isolated"]))["remainingIssues"]
        fails("missing reference", op, "analyze_frames", "compare_style", frame=1, reference="missing.png")
        fails("-32602", op, "preview", "style", **dict(fix, fixes=[]))
        fails("-32602", op, "export_assets", "correct_style", **fix, out="missing-id.png")
        assert not (root/"missing-id.png").exists()
        assert preview["canExport"] and len(preview["previewId"]) == 64
        fix["previewId"] = preview["previewId"]
        fails(".png", op, "export_assets", "correct_style", **fix, out="wrong.aseprite")
        fails("empty", op, "export_assets", "correct_style", **dict(fix,frame=2), out="blank.png")
        assert not (root/"blank.png").exists()
        try:
            rules.write_text(json.dumps(dict(spec, maxColors=3)))
            fails("Stale", op, "export_assets", "correct_style", **fix, out="changed.png")
            rules.write_text(r'{"maxIsolated":2,"max\u0049solated":0}')
            fails("duplicate style", op, "analyze_frames", "style", file=rules.name)
            fails("duplicate style", op, "export_assets", "correct_style", **fix, out="changed.png")
            rules.write_text(json.dumps(dict(maxIsolated=0, maxAspect=1.1)))
            blocked = dict(frame=1, file=rules.name, fixes=["isolated"])
            issues = op("preview", "style", **blocked)
            assert not issues["canExport"] and issues["newViolations"] == ["maxAspect"], issues
            fails("new violations", op, "export_assets", "correct_style", **blocked,
                  previewId=issues["previewId"], out="changed.png")
        finally:
            rules.write_bytes(saved)
        assert not (root/"changed.png").exists()
        for i in range(rounds):
            out = root/f"result-{i}.png"
            change = [dict(fixes=["isolated"]),dict(strategy="normalize"),dict(previewId="0"*64)][i%3]
            fails("Stale", op, "export_assets", "correct_style", **dict(fix, **change), out=out.name)
            assert not out.exists()
            data = op("export_assets","correct_style", **fix, out=out.name)
            assert data["changedPixels"] == preview["changedPixels"] and not data["remainingIssues"]
            if not i:
                expected = out.read_bytes()
                checked, _ = picture(c, dict(backend="batch",sprite=str(out)), "analyze_frames", **comparison)
                assert checked["difference"]["changedPixels"] == 0, checked
                link = root/"collision.png"
                os.link(out,link)
                fails("exist", op, "export_assets", "correct_style", **fix, out=link.name)
                assert link.read_bytes() == expected
            fails("exist", op, "export_assets", "correct_style", **fix, out=out.name)
            assert out.read_bytes() == expected
        assert report == op("analyze_frames", "style", file=rules.name)
        after = op("inspect_sprite", "info")
        if backend != "batch":
            assert before["undoSteps"] == after["undoSteps"]
        if backend == "live":
            assert before["revision"] == after["revision"]
        assert (path.read_bytes() if path.exists() else None) == disk
        assert rules.read_bytes() == saved and ref.read_bytes() == original
        op("draw", "pixels", layer="ink", frame=1, pixels=[dict(x=5,y=5,color="#040506")])
        fails("Stale", op, "export_assets", "correct_style", **fix, out="edited.png")
        assert not (root/"edited.png").exists()
        updated = op("preview", "style", **{k:v for k,v in fix.items() if k!="previewId"})
        assert updated["previewId"] != preview["previewId"]
    numbered(c, root, backend, server, rounds)
    staged_repair(c, root, backend, rounds)
    if backend == "batch":
        large_preview(c, root)
    print(backend, rounds, "style exports, collision guards, preview and pixel checks passed", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--server",type=Path,default=SERVER)
    ap.add_argument("--live-only",action="store_true")
    ap.add_argument("--stress",action="store_true")
    ap.add_argument("--evidence",type=Path,help="New directory for before/after PNGs")
    args = ap.parse_args()
    if not __debug__:
        ap.error("assertions required")
    if args.evidence:
        args.evidence.mkdir()
    for mode in (["live"] if args.live_only else ["batch","session"]):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with session(args.server.absolute(), root, mode=="live") as client:
                run(client, root, mode, 100 if args.stress else 1, args.evidence, args.server.absolute())
