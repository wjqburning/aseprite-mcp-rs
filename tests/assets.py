"""Non-destructive acceptance for sprite workflows and engine packages."""
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zlib

from acceptance import SERVER, ROOT, bounds, fails, op, session, wait_for_editor
from asset_edges import edges
from asset_safety import indexed, safety
from marker_safety import anchor_limits, marker_safety, timing_limits


def reference(file):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name+data))

    def sample(x, y):
        x, y = x//4, y//4
        if (x, y) in [(2, 2), (3, 2)]:
            return bytes([250, 10, 0, 127 if x == 2 else 128])
        if 4 <= x <= 11 and 4 <= y <= 11 and (x in (4, 11) or y in (4, 11)):
            return bytes([234, 10, 5, 255])
        return bytes([0, 250, 1, 255])

    data = b"".join(b"\0" + b"".join(sample(x, y) for x in range(64)) for y in range(64))
    file.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 64, 64, 8, 6, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b""))


def check(c, root, backend, rounds=1):
    if backend == "live":
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend=backend, operation=dict(kind="sprites"))
    work = root / ("assets-" + backend)
    work.mkdir()
    timing_limits(c,backend,work,rounds)
    anchor_limits(c,backend,work,rounds)
    indexed(c,backend,work,rounds)
    src = work / "input.png"
    reference(src)
    original = src.read_bytes()
    path = work / "hero.aseprite"
    blank = dict(kind="blank", width=16, height=16, frames=6, layerName="ink", frameDurationMs=100)
    made = c.call("create_sprite", backend=backend, operation=dict(blank, file=str(path)))
    sprite = str(path) if backend == "batch" else made["id"]

    def call(tool, **kw):
        return c.call(tool, backend=backend, sprite=sprite, **kw)

    def edit(tool, kind, **kw):
        return call(tool, operation=dict(kind=kind, **kw))

    def pixels(n):
        return edit("inspect_sprite", "pixels", format="hex", layer="ink",
                    frame=n, rect=bounds(0, 0, 16, 16))["rows"]

    def info():
        return edit("inspect_sprite", "info")

    def batch(steps):
        return call("apply_batch", operations=steps)

    try:
        ref = dict(file=str(src), layer="ink", frame=6, width=16, height=16, background="#00ff00",
                   tolerance=5, alphaThreshold=128, palette=["#00ff00", "#ff0000"])
        if backend == "batch":
            alias = work/"alias.png"
            os.link(src, alias)
            for image in [src, alias]:
                fails("distinct", c.call, "draw", backend="batch", sprite=str(src),
                      operation=dict(ref, kind="reference", frame=1, layer=1, file=str(image)))
                assert src.read_bytes() == alias.read_bytes() == original
        edit("draw", "reference", **ref)
        values = pixels(6)
        assert values[0][0] is None and values[6][6] == "#00ff00ff"
        assert values[2][2] is None and values[2][3] == "#ff0000ff"
        assert {v for row in values for v in row if v is not None} == {"#00ff00ff", "#ff0000ff"}
        edit("draw", "reference", **ref)
        assert pixels(6) == values and src.read_bytes() == original

        def pose(n, x, color, edge):
            return op("draw.pixels", frame=n, layer="ink", pixels=[
                dict(x=x, y=8, color=color), dict(x=x+1, y=8, color=edge), dict(x=x+3, y=7, color="#887766")])

        red, blue, white = "#ff0000", "#0000ff", "#ffffff"
        steps = [pose(1, 2, red, red), pose(2, 2, blue, blue), pose(3, 5, red, white),
                 pose(4, 7, red, red), pose(5, 9, red, red),
                 op("edit_animation_tracks.anchors", action="set", name="foot",
                    points=[dict(frame=i+1, x=x, y=8) for i, x in enumerate([2, 2, 5, 7])]),
                 op("edit_frames.set_duration", frame=2, durationMs=180)]
        batch(steps)
        def slide(**kw):
            return edit("analyze_frames", "foot_slide", layer="ink", tolerance=1, **kw)
        assert slide(groundY=8, frames=[1, 2])["status"] == "ok"
        assert slide(groundY=8, frames=[1, 2, 3])["issues"] == [dict(fromFrame=2, frame=3, slipX=3)]
        assert slide(groundY=8, frames=[2, 3], travelX=3)["status"] == "ok"
        assert slide(groundY=15)["status"] == "unknown"
        assert slide(groundY=8, frames=[1, 3])["checkedPairs"] == 0
        assert slide(groundY=7, frames=[1, 2, 3])["checkedPairs"] == 2

        patch = dict(layer="ink", rect=bounds(2, 8, 2, 1), anchor="foot", baseFrame=1, sourceFrame=2)
        snapshot = pixels(3)
        preview = edit("preview", "propagate", frames=[3, 4, 5], **patch)
        assert preview["affected"] == 2 and preview["frames"][0]["diverged"] == 1, preview
        assert preview["frames"][2]["skip"] and pixels(3) == snapshot
        fails("out of range", edit, "edit_animation", "propagate", frames=[3, 100], **patch)
        assert pixels(3) == snapshot
        edit("edit_layers", "update", layer="ink", editable=False)
        fails("locked", edit, "edit_animation", "propagate", frames=[3], **patch)
        edit("edit_layers", "update", layer="ink", editable=True)
        assert edit("edit_animation", "propagate", frames=[3, 5], **patch)["affected"] == 1
        snapshot[8][5] = "#0000ffff"
        assert pixels(3) == snapshot and pixels(4)[8][7] == "#ff0000ff"
        assert edit("edit_animation", "propagate", frames=[3], **patch)["affected"] == 0

        edit("edit_tags_and_slices", "add_tag", name="walk_east", **{"from": 1, "to": 2})
        edit("edit_tags_and_slices", "add_tag", name="walk_north", repeats=1, **{"from": 3, "to": 4})
        for size in (4, 8):
            rows = edit("preview", "directions", prefix="walk", directions=size)["directions"]
            assert len(rows) == size and {r["status"] for r in rows} == {"draw", "mirror", "existing"}
        assert info()["frames"] == 6
        fails("hand drawing", edit, "edit_animation", "directions", prefix="walk",
              directions=8, generate=["west", "north_east"])
        assert info()["frames"] == 6
        edit("edit_animation", "directions", prefix="walk", directions=4, generate=["west"])
        fails("already exists", edit, "edit_animation", "directions", prefix="walk", directions=4, generate=["west"])
        assert info()["frameDurationsMs"] == [100, 180, 100, 100, 100, 100, 100, 180]
        assert pixels(7)[8] == pixels(1)[8][::-1] and pixels(3) == snapshot
        anchors = edit("inspect_metadata", "anchors", action="list", name="foot")["points"]
        assert [(p["frame"], p["x"]) for p in anchors if p["frame"]>6] == [(7, 13), (8, 13)]
        edit("edit_animation_tracks", "anchors", action="set", name="foot",
             points=[dict(frame=i, x=8, y=8) for i in (5, 6)])

        def pack(folder, engine="generic", extra=()):
            opts = dict(additionalFiles=list(map(str, extra))) if extra else {}
            return edit("export_assets", "pack", file=str(folder), engine=engine, pivotAnchor="foot", **opts)

        single = work/"solo"
        pack(single)
        second = single/"manifest.json"
        old = second.read_bytes()
        fails("already exists", pack, single)
        assert second.read_bytes() == old
        fails("missing additional", pack, work/"missing", extra=[work/"absent"])
        # The second source lacks the requested anchor. The first was already rendered.
        fails("missing pivot", pack, work/"partial", extra=[src])
        assert not (work/"partial").exists() and not (work/"missing").exists()
        other = work/"other.aseprite"
        c.call("create_sprite", backend="batch", operation=dict(blank, file=str(other)))
        c.call("edit_animation_tracks", backend="batch", sprite=str(other), operation=dict(
            kind="anchors", action="set", name="foot", points=[dict(frame=n, x=3, y=5) for n in range(1, 7)]))
        disk = (path.read_bytes(), other.read_bytes())
        for engine in ("generic", "godot", "unity"):
            dest = work/engine
            result = pack(dest, engine, [other])
            assert result["count"] == 2
            manifest = json.loads(Path(result["manifest"]).read_text())
            assert manifest["engine"] == engine
            for i, entry in enumerate(manifest["assets"]):
                doc = json.loads((dest/entry["descriptor"]).read_text())
                assert (dest/entry["image"]).read_bytes().startswith(b"\x89PNG") and doc["meta"]["image"] == entry["image"]
                assert [f["sourceFrame"] for f in doc["frames"]] == list(range(1, 7 if i else 9))
                if not i:
                    assert doc["frames"][0]["pivot"] == dict(x=2/16, y=0.5)
                    assert doc["frames"][6]["pivot"] == dict(x=13/16, y=0.5)
                    clips = {k["name"]: k for k in doc["clips"]}
                    assert set(clips) == {"walk_east", "walk_north", "walk_west"}
                    assert clips["walk_west"]["cells"] == [6, 7] and clips["walk_west"]["durationMs"] == 280
                if engine == "godot":
                    assert (dest/entry["scene"]).is_file()
            if engine == "unity":
                assert (dest/manifest["importer"]).read_bytes() == (ROOT/"engines/AsepritePackImporter.cs").read_bytes()
        assert disk == (path.read_bytes(), other.read_bytes())

        # Compare one compound transaction with the same operations run separately.
        steps = [op("edit_frames.move", **{"from": 1, "to": 2}),
                 op("edit_animation.repair", changes=[dict(frame=2, expectedMs=100, durationMs=70)]),
                 op("edit_metadata.properties", action="set", values={"phase": 9}),
                 op("inspect_metadata.properties", action="get")]
        def state():
            return (pixels(1), info()["frameDurationsMs"], edit("inspect_metadata", "properties", action="get")["properties"])
        baseline = state()
        fails("Step 5", batch, steps+[op("edit_layers.update", layer="absent", name="X")])
        assert state() == baseline
        if backend == "batch":
            backup = work/"copy.aseprite"
            shutil.copy2(path, backup)
        for step in steps:
            edit(*step["tool"].split("."), **step["args"])
        expected = state()
        if backend == "batch":
            shutil.copy2(backup, path)
        else:
            for _ in range(3):
                call("undo_redo", action="undo")
        assert state() == baseline
        assert batch(steps)["steps"][-1]["result"]["properties"]["phase"] == 9
        assert state() == expected
        if backend != "batch":
            call("undo_redo", action="undo")
            assert state() == baseline
        fails("-32602", batch, [steps[-1]]*65)
        for i in range(rounds):
            write = op("edit_metadata.properties", action="set", values={"cycle": i})
            noop = op("edit_animation.repair", changes=[dict(frame=1, expectedMs=1, durationMs=expected[1][0] if backend=="batch" else 100)])
            result = batch([write, noop]+[steps[-1]]*62)
            assert len(result["steps"]) == 64
            assert edit("inspect_metadata", "properties", action="get")["properties"]["cycle"] == i
        edit("edit_layers", "update", layer=1, continuous=True)
        edit("edit_frames", "add", count=1)
        linked = edit("edit_animation", "propagate", frames=[9], **patch)
        assert linked["affected"] == 0 and linked["frames"][0]["skip"] == "linked cel", linked
        print(backend, "asset checks passed,", rounds, "64-step batches", flush=True)
    finally:
        if backend != "batch":
            call("close_sprite", discardChanges=True)
    marker_safety(c,backend,work,rounds)
    edges(c,backend,work,rounds)
    safety(c,backend,work,rounds)
    return work


def verify_engine(folder, exe, unity=False, stress=False):
    def run(args, marker=None):
        p = subprocess.run([exe] + list(map(str, args)), timeout=600 if unity else 60,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode or (marker and marker not in p.stdout):
            raise RuntimeError(p.stdout[-3000:])
        if marker:
            result = next(s for s in p.stdout.splitlines() if marker in s)
            if marker == "ASEPRITE_PACK_OK Unity":
                count = 5 if stress else 1
                proof = next(s for s in p.stdout.splitlines() if "IMPORT_SAFETY_OK" in s)
                assert proof.endswith(f"rollbacks={count}"), proof
                print(proof)
            if marker == "PLAY_OK Unity":
                assert result.endswith("clips=4 samples=12 wide=6147x12"), result
            elif unity:
                # Three two-frame directions and a separate six-frame default clip.
                assert result.split()[-2:] == ["assets=2", "samples=12"], result
            print(result)
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp).resolve()/"Game"
        if unity:
            run(["-batchmode", "-nographics", "-quit", "-createProject", project, "-logFile", "-"])
            assets = project/"Assets"
            shutil.copytree(folder/"unity", assets/"Pack")
            shutil.copytree(folder/"unity", assets/"Broken")
            (assets/"Broken"/"sprite_01.json").unlink()
            count = 5 if stress else 1
            for i in range(count):
                bad = assets/f"Partial{i}"
                shutil.copytree(folder/"unity", bad)
                file = bad/"sprite_01.json"
                sheet = json.loads(file.read_text())
                sheet["clips"][0]["durationMs"] += 1
                file.write_text(json.dumps(sheet))
            shutil.copytree(folder/"wide", assets/"Wide")
            (assets/"Editor").mkdir(exist_ok=True)
            shutil.copyfile(assets/"Pack/AsepritePackImporter.cs.txt", assets/"Editor/AsepritePackImporter.cs")
            shutil.copyfile(ROOT/"tests/fixtures/PackPlayback.cs", assets/"Editor/PackPlayback.cs")
            for method,marker in [("PackPlayback.Import","ASEPRITE_PACK_OK Unity"),
                                  ("PackPlayback.Verify","PLAY_OK Unity")]:
                run(["-batchmode", "-nographics", "-quit", "-projectPath", project,
                     "-executeMethod", method, "-logFile", "-"], marker)
        else:
            shutil.copytree(folder/"godot", project)
            (project/"project.godot").write_text('config_version=5\n[application]\nconfig/name="Pack verification"\n')
            shutil.copyfile(ROOT/"tests/fixtures/verify_pack.gd", project/"verify.gd")
            run(["--headless", "--path", project, "--import"])
            run(["--headless", "--path", project, "--script", "res://verify.gd"], "ASEPRITE_PACK_OK Godot")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--godot", help="Godot 4 executable")
    parser.add_argument("--unity", help="Unity 6 Editor executable")
    parser.add_argument("--only", choices=["batch", "session", "live"])
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for backend in ([opts.only] if opts.only else ["batch", "session"] + (["live"] if opts.live else [])):
            with session(opts.server.absolute(), root, backend == "live") as c:
                work = check(c, root, backend, 100 if opts.stress else 1)
            if backend == "batch":
                if opts.godot:
                    verify_engine(work, opts.godot)
                if opts.unity:
                    verify_engine(work, opts.unity, True, opts.stress)
