"""Exercise the compiled server over stdio against a real Aseprite installation."""
import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "target" / "release" / "aseprite-mcp-rs"


class Client:
    def __init__(self, binary, folder, live, env=None, *, discover=False):
        self.p = subprocess.Popen([binary], cwd=folder, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, bufsize=0, env={**os.environ,
            "ASEPRITE_MCP_PORT": "41234" if live else "0", **(env or {})})
        self.idx = 0
        self.discover = discover
        self.passed = set()
        self.catalog = {}
        try:
            if discover:
                self.info = self.rpc("server/discover", {})
                assert "2026-07-28" in self.info["supportedVersions"]
            else:
                self.info = self.rpc("initialize", {"protocolVersion": "2025-11-25",
                    "capabilities": {}, "clientInfo": {"name": "aseprite-check", "version": "1"}})
                self.rpc("notifications/initialized", {}, notice=True)
            self.catalog = {t["name"]: t for t in self.rpc("tools/list", {})["tools"]}
        except BaseException:
            self.close()
            raise

    def close(self):
        self.p.stdin.close()
        if self.p.wait(timeout=12):
            raise RuntimeError(f"server exit {self.p.returncode}")
        self.p.stdout.close()

    def rpc(self, method, params, notice=False):
        self.idx += 1
        if self.discover:
            params = {**params, "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "aseprite-check", "version": "1"},
            }}
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notice:
            msg["id"] = self.idx
        self.p.stdin.write(json.dumps(msg).encode()+b"\n")
        if notice:
            return
        while select.select([self.p.stdout], [], [], 75)[0]:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("server exited during " + method)
            reply = json.loads(line)
            if "method" in reply:
                if "id" in reply:
                    raise RuntimeError(reply["method"])
                continue
            assert reply["id"] == self.idx, reply["id"]
            if "error" in reply:
                raise ValueError(str(reply["error"])[:350])
            if self.discover:
                assert reply["result"]["resultType"] == "complete"
            return reply["result"]
        raise TimeoutError(method)

    def call(self, tool, /, **args):
        result = self.rpc("tools/call", {"name": tool, "arguments": args})
        chunks = result["content"]
        raw = chunks[-1]["text"]
        if result.get("isError"):
            raise RuntimeError(tool + ": " + raw[:350])
        if tool == "preview_animation":
            data = base64.b64decode(chunks[0]["data"])
            assert chunks[0]["mimeType"] == "image/gif" and data.startswith(b"GIF89a")
            if "file" in args:
                assert Path(json.loads(raw)["file"]).read_bytes() == data
        if tool in ("render_preview", "compare_frames", "compose_preview"):
            assert base64.b64decode(chunks[0]["data"]).startswith(b"\x89PNG\r\n\x1a\n")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        if tool == "clipboard":
            value.pop("text", None)
        self.passed.add(tool)
        if isinstance(value, dict) and "result" in value:
            return value["result"]
        return value


@contextmanager
def session(binary, folder, live, env=None, *, discover=False):
    c = Client(binary, folder, live, env, discover=discover)
    try:
        yield c
    finally:
        c.close()


def xy(x, y):
    return dict(x=x, y=y)


def bounds(x, y, w=1, h=1):
    return dict(x=x, y=y, width=w, height=h)


def batch_checks(c, root):
    call = c.call
    status = call("status")
    assert status["batch"]["mode"] == "batch"
    assert status["batch"]["runtime"] == "0.6.0"
    fails("not connected", call, "app_state", backend="live")
    (root / "bad.aseprite").write_bytes(bytes(128))
    for out, error in [("new.aseprite", "invalid or incomplete"), ("new.png", "native out path")]:
        fails(error, call, "snapshot", action="restore", file="bad.aseprite", out=out)
        assert not (root / out).exists()
    assert "Invert" in call("list_commands", query="Invert")
    assert "Sprite" in call("api_docs", topic="sprite")
    assert "language" in call("list_preferences", section="general")
    assert "value" in call("preferences", backend="batch", action="get", section="general", option="language")
    assert "Aseprite" in call("cli", args=["--version"])["stdout"]
    assert call("run_lua", backend="batch", code="return args.x+1", args={"x": 41}, mutates=False) == 42

    def make(file):
        assert call("new_sprite", backend="batch", file=file, width=16, height=16, layerName="ink")["width"] == 16

        def apply(name, /, **kw):
            return call(name, backend="batch", sprite=file, **kw)
        return apply

    def pixel(act, x, y):
        return act("get_pixels", format="hex", rect=bounds(x, y))["rows"][0][0]

    a = make("draw.aseprite")
    assert a("set_active", layer="ink")["activeLayer"] == "ink"
    assert "grid" in a("view_settings")
    assert a("draw_pixels", pixels=[dict(x=0, y=0, color="#ff0044")])["drawn"] == 1
    assert a("replace_color", **{"from": "#ff0044", "to": "#11dd00"})["changedPixels"] == 1
    assert pixel(a, 0, 0) == "#11dd00ff"
    a("flip_rotate", flip="horizontal")
    assert pixel(a, 15, 0) == "#11dd00ff"
    a("run_command", name="Flip", params={"target": "canvas", "orientation": "horizontal"})
    assert pixel(a, 0, 0) == "#11dd00ff"
    a("apply_filter", filter="InvertColor")
    assert pixel(a, 0, 0) == "#ee22ffff"
    a("clear", rect=bounds(0, 0))
    assert pixel(a, 0, 0) is None
    a("use_tool", tool="pencil", points=[xy(2, 3)], color="#aa3311")
    assert pixel(a, 2, 3) == "#aa3311ff"
    a("draw_shapes", shapes=[dict(type="line", points=[xy(5, 6), xy(8, 6)], color="#112233")])
    assert pixel(a, 6, 6) == "#112233ff"
    assert a("draw_text", text="A", x=3, y=8, color="#cccccc")["bounds"]["width"] > 0
    sel = a("select", action="polygon", points=[xy(1, 1), xy(5, 1), xy(5, 5)])
    assert not sel["empty"] and sel["bounds"] == bounds(1, 1, 5, 5)
    assert a("render_preview", maxSize=128)["previewScale"] == 8
    a("export", file="out.png")
    assert (root / "out.png").read_bytes().startswith(b"\x89PNG")
    a("save_sprite", file="saved.aseprite", copy=True)
    assert call("open_sprite", backend="batch", file="saved.aseprite")["height"] == 16
    a("duplicate_sprite", file="dup.aseprite")
    assert (root / "dup.aseprite").is_file()
    a("set_sprite_properties", data="qa")
    assert a("get_sprite_info")["data"] == "qa"
    a("properties", action="set", values={"probe": 17})
    assert a("properties", action="get")["properties"]["probe"] == 17
    a("resize_sprite", width=20, height=20)
    assert a("get_sprite_info")["width"] == 20
    a("canvas_size", width=24, height=24)
    assert a("get_sprite_info")["height"] == 24
    a("crop_sprite", rect=bounds(1, 1, 13, 14))
    assert a("get_sprite_info")["width"] == 13
    a("change_color_mode", mode="gray")
    assert a("get_sprite_info")["colorMode"] == "gray"

    a = make("layers.aseprite")
    a("draw_image", file="out.png")
    assert pixel(a, 2, 3) == "#aa3311ff"
    a("add_layer", name="top")
    assert a("update_layer", layer="top", name="upper", opacity=177)["opacity"] == 177
    a("duplicate_layer", layer="ink", name="copy")
    assert len(a("get_sprite_info")["layers"]) == 3
    a("delete_layer", layer="upper")
    assert len(a("get_sprite_info")["layers"]) == 2
    a("merge_layers", mode="flatten")
    assert len(a("get_sprite_info")["layers"]) == 1
    a("convert_layer", layer=1, to="background")
    assert a("get_sprite_info")["layers"][0]["background"] is True

    a = make("timeline.aseprite")
    a("draw_image", file="out.png")
    a("add_frames", count=2, empty=True)
    assert a("get_sprite_info")["frames"] == 3
    a("copy_cel", fromFrame=1, toFrame=2, fromLayer="ink")
    assert len(a("get_cels", layer="ink", frame=2)) == 1
    a("update_cel", layer="ink", frame=2, opacity=178)
    assert a("get_cels", frame=2)[0]["opacity"] == 178
    a("delete_cel", layer="ink", frame=2)
    assert not a("get_cels", frame=2)
    a("set_frame_duration", frame=1, durationMs=230)
    assert a("get_sprite_info")["frameDurationsMs"][0] == 230
    a("move_frame", **{"from": 1, "to": 2})
    assert a("get_sprite_info")["frameDurationsMs"][1] == 230
    a("delete_frames", frame=3)
    assert a("get_sprite_info")["frames"] == 2
    a("add_tag", name="walk", **{"from": 1, "to": 2})
    a("update_tag", tag="walk", name="run")
    assert a("get_sprite_info")["tags"][0]["name"] == "run"
    a("delete_tag", tag="run")
    assert not a("get_sprite_info")["tags"]
    a("add_slice", name="s", bounds=bounds(0, 0, 5, 5), pivot=xy(2, 2))
    a("update_slice", slice="s", name="updated", pivot=xy(2, 3))
    assert a("get_sprite_info")["slices"][0]["pivot"] == xy(2, 3)
    a("delete_slice", slice="updated")
    assert not a("get_sprite_info")["slices"]
    a("export_sprite_sheet", textureFilename="atlas.png", dataFilename="atlas.json", type="horizontal")
    assert len(json.loads((root / "atlas.json").read_text())["frames"]) == 2
    call("import_sprite_sheet", backend="batch", file="atlas.png",
         frameWidth=16, frameHeight=16, saveAs="atlas.aseprite")
    assert call("get_sprite_info", backend="batch", sprite="atlas.aseprite")["frames"] == 2

    a = make("tiles.aseprite")
    a("set_palette", colors=["#000000", "#ff0000", "#00ff00"], replace=True)
    assert a("get_palette")["size"] == 3
    a("palette_edit", action="add", colors=["#010203"])
    assert a("get_palette")["size"] == 4
    a("save_palette", file="palette.gpl")
    assert "GIMP Palette" in (root / "palette.gpl").read_text()
    a("add_layer", type="tilemap", name="map", tileSize={"width": 4, "height": 4})
    assert len(a("tileset", action="list")) == 1
    a("tileset", action="add_tile", tileset=1)
    a("tilemap", layer="map", action="set", rows=[[1, 1]])
    assert a("tilemap", layer="map", action="get")["rows"][0][:2] == [1, 1]


def fails(fragment, fn, /, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except (RuntimeError, ValueError) as exc:
        assert fragment in str(exc), str(exc)
    else:
        raise AssertionError(f"Expected failure containing {fragment}")


def op(tool, **args):
    return {"tool": tool, "args": args}


def feature_checks(c, root):
    file = "features.aseprite"
    c.call("new_sprite", backend="batch", file=file, width=8, height=8, layerName="ink", frames=4)

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    def markers():
        return [(p["frame"], p["x"]) for p in edit("manage_anchors", action="list", name="foot")["points"]]

    pixels = [dict(x=x, y=2, color="#0080ff") for x in (1, 2)]
    steps = [op("draw_pixels", frame=1, pixels=pixels),
             op("draw_pixels", frame=2, pixels=[dict(x=x, y=2, color="#ffffff") for x in (2, 3)]),
             op("set_frame_duration", frame=2, durationMs=223),
             op("add_tag", name="stride", aniDir="ping_pong", **{"from": 1, "to": 3}),
             op("manage_anchors", action="set", name="foot",
                points=[dict(frame=n, x=n, y=4) for n in (1, 2)])]
    assert len(edit("batch_operations", operations=steps)["steps"]) == len(steps)
    assert markers() == [(1, 1), (2, 2)]
    before = (root / file).read_bytes()
    m = edit("analyze_sprite")
    assert m["visiblePixels"] == 2 and m["bounds"] == bounds(1, 2, 2, 1)
    assert m["centroid"] == xy(1.5, 2) and m["perimeter"] == 6
    assert m["topColors"] == [{"rgba": "#0080ffff", "count": 2}]
    d = edit("compare_frames", **{"from": 1, "to": 2}, scale=3)
    assert d["added"] == d["removed"] == d["recolored"] == 1
    assert d["changedPixels"] == 3 and d["centroidShift"] == xy(1, 0)
    issues = edit("validate_animation", anchor="foot", maxDurationMs=200)["issues"]
    assert {i["kind"] for i in issues} == {"duplicate", "large_change", "empty", "duration",
                                          "missing_anchor", "anchor_drift"}, issues
    assert any(i.get("loop") and i["frame"] == 1 and i["previous"] == 4 for i in issues)
    assert not edit("validate_animation", frames=[1, 2], loop=False, maxChangeRatio=1,
                    anchor="foot", maxAnchorDrift=1)["issues"]
    g = edit("preview_animation", tag="stride", scale=2, file="stride.gif")
    assert g["frames"] == [1, 2, 3, 2] and g["durationsMs"] == [100, 223, 100, 223]
    assert g["encodedDurationsMs"] == [100, 220, 100, 230] and g["width"] == 16
    saved = (root / "stride.gif").read_bytes()
    fails("file exists", edit, "preview_animation", frames=[1], file="stride.gif")
    assert saved == (root / "stride.gif").read_bytes()
    fails("Choose frames or tag", edit, "preview_animation", frames=[1], tag="stride")
    fails("Duplicate frame", edit, "manage_anchors", action="set", name="foot",
          points=[dict(frame=1, x=2, y=3)] * 2)
    fails("Step 2", edit, "batch_operations", operations=[steps[1], op("update_layer", layer="absent", name="new")])
    fails("step 2", edit, "batch_operations", operations=[steps[1], op("add_layer", name="x", save=True)])
    fails("step 2", edit, "batch_operations", operations=[steps[1], op("draw_pixels", pixels=[[0, 0, "#ffffff"]])])
    edit("batch_operations", operations=[op("add_layer", name="transient")], save=False)
    assert before == (root / file).read_bytes()
    edit("manage_anchors", action="set", name="foot", points=[dict(frame=1, x=7, y=1)])
    assert markers() == [(1, 7), (2, 2)]
    edit("add_frames", at=2, empty=True)
    assert markers() == [(1, 7), (3, 2)]
    edit("move_frame", **{"from": 3, "to": 2})
    assert markers() == [(1, 7), (2, 2)]
    edit("delete_frames", frame=1)
    assert markers() == [(1, 2)]
    edit("add_frames", copyFrom=1)
    assert markers() == [(1, 2), (2, 2)]
    edit("manage_anchors", action="delete", name="foot", frames=[2])
    assert markers() == [(1, 2)]
    assert edit("analyze_sprite", frame=1)["bounds"] == bounds(2, 2, 2, 1)
    edit("update_cel", layer="ink", frame=1, dx=-3)
    assert edit("analyze_sprite", frame=1)["bounds"] == bounds(0, 2)
    kinds = {i["kind"] for i in edit("validate_animation", frames=[1])["issues"]}
    assert {"isolated_pixels", "cel_outside_canvas"} <= kinds, kinds


def live_features(edit):
    first = op("add_layer", name="QA-overlay")
    ops = [first, op("draw_pixels", layer="QA-overlay", frame=1, pixels=[dict(x=0, y=0, color="#ffaa11")]),
           op("manage_anchors", name="hand", action="set", points=[dict(frame=1, x=2, y=3)])]

    def check(changed):
        assert len(edit("get_sprite_info")["layers"]) == 1 + changed
        assert len(edit("manage_anchors", action="list")["points"]) == changed
        assert edit("analyze_sprite", frame=1)["visiblePixels"] == 1 + changed

    edit("batch_operations", operations=ops)
    check(True)
    edit("undo_redo", action="undo")
    check(False)
    edit("undo_redo", action="redo")
    check(True)
    assert edit("compare_frames", **{"from": 1, "to": 2})["removed"] == 1
    assert edit("preview_animation", frames=[2, 1])["frames"] == [2, 1]
    assert edit("validate_animation", anchor="hand")["frameCount"] == 2
    edit("undo_redo", action="undo")
    fails("Step 4", edit, "batch_operations", operations=ops + [op("update_layer", layer="missing", name="x")])
    check(False)


def production_checks(c, root):
    file = "motion.aseprite"
    c.call("new_sprite", backend="batch", file=file, width=12, height=10, frames=3, layerName="ink")

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    red, blue = "#ff3300", "#0077cc"
    keys = {"from": 1, "to": 3}
    steps = [op("draw_pixels", frame=n, pixels=[dict(x=x, y=3, color=red) for x in range(start, start+3)])
             for n, start in [(1, 1), (3, 7)]]
    steps.extend([op("update_cel", frame=3, opacity=55), op("set_frame_duration", frame=2, durationMs=180),
                  op("add_tag", name="right", aniDir="reverse", **keys),
                  op("manage_anchors", name="hand", action="set", points=[dict(frame=1, x=2, y=4)])])
    edit("batch_operations", operations=steps)
    path = root / "key.aseprite"
    edit("snapshot", action="create", file=path.name)
    before = path.read_bytes()
    fails("file already exists", edit, "snapshot", action="create", file=path.name)
    assert not edit("snapshot", action="compare", file=path.name)["changedFrames"]
    assert edit("tween_frames", degrees=180, **keys)["frames"] == [2]
    assert edit("analyze_sprite", frame=2)["bounds"] == bounds(5, 2, 1, 3)
    assert edit("get_cels", frame=2)[0]["opacity"] == 155
    fails("already has a cel", edit, "tween_frames", **keys)
    assert edit("snapshot", action="compare", file=path.name)["changedFrames"] == [2]
    assert edit("mirror_animation", tag="right", newTag="left")["frames"] == [4, 5, 6]
    info = edit("get_sprite_info")
    assert [(t["name"], t["from"], t["to"], t["aniDir"]) for t in info["tags"]] == [
        ("right", 1, 3, "reverse"), ("left", 4, 6, "reverse")]
    assert info["frameDurationsMs"] == [100, 180, 100] * 2
    assert edit("analyze_sprite", frame=4)["bounds"] == bounds(8, 3, 3, 1)
    assert edit("manage_anchors", action="list")["points"][1] == dict(name="hand", frame=4, x=9, y=4)
    edit("mirror_animation", tag="left", axis="vertical")
    assert edit("manage_anchors", action="list")["points"][1]["y"] == 5
    assert edit("analyze_sprite", frame=4)["bounds"] == bounds(8, 6, 3, 1)
    diff = edit("snapshot", action="compare", file=path.name)
    assert diff["tagsChanged"] and diff["anchorsChanged"] and diff["timingChanges"] == [4, 5, 6]
    fails("file already exists", c.call, "snapshot", backend="batch", action="restore", file=path.name, out=file)
    c.call("snapshot", backend="batch", action="restore", file=path.name, out="restored.aseprite")
    assert (root / "restored.aseprite").read_bytes() == before == path.read_bytes()
    assert c.call("get_sprite_info", backend="batch", sprite="restored.aseprite")["frames"] == 3
    assert edit("generate_outline", color=blue, frames=[1], sourceColor=red)["changedPixels"] == 8
    palette = edit("extract_palette", frame=1)
    assert palette["colors"] == [blue+"ff", red+"ff"] and palette["swatches"][0]["count"] == 8
    swap = [{"from": red, "to": blue}, {"from": blue, "to": red}]
    assert edit("palette_remap", frames=[1], mapping=swap)["changedPixels"] == 11
    assert edit("extract_palette", limit=1)["colors"] == [red+"ff"]
    assert edit("generate_outline", frames=[1], mode="inner", color="#ffffff",
                sourceColor=red, connectivity=8)["changedPixels"] == 8
    move = dict(frame=1, rect=bounds(0, 2, 5, 3), degrees=90, dx=3, dy=1)
    assert edit("transform_selection", **move)["bounds"] == bounds(4, 2, 3, 5)
    assert edit("analyze_sprite", frame=1)["visiblePixels"] == 11
    assert edit("transform_selection", frame=1, rect=bounds(4, 2, 3, 5), scaleX=2,
                scaleY=1, shearX=0.5)["writtenPixels"] == 22
    assert c.call("compose_preview", backend="batch", width=32, height=16,
                  items=[dict(sprite=file, x=0, y=1), dict(sprite=path.name, x=14, y=1)])["items"] == 2
    original = (root / file).read_bytes()
    fails("Step 2", edit, "batch_operations", operations=[
        op("palette_remap", mapping=swap), op("mirror_animation", tag="right", newTag="left")])
    fails("Duplicate source", edit, "palette_remap", mapping=swap[:1]*2)
    fails("No visible", edit, "transform_selection", rect=bounds(0, 0, 12, 10), dx=20)
    assert (root / file).read_bytes() == original
    file = "indexed.aseprite"
    c.call("new_sprite", backend="batch", file=file, width=8, height=8, layerName="ink", colorMode="indexed")
    edit("set_palette", colors=["#000000", red, blue], replace=True)
    edit("draw_pixels", pixels=[dict(x=2, y=2, color=1)])
    assert edit("palette_remap", mapping=[{"from": 1, "to": 2}])["changedPixels"] == 1
    assert edit("generate_outline", color=1, sourceColor=2, connectivity=8)["changedPixels"] == 8
    assert edit("get_pixels", layer="ink", rect=bounds(1, 2, 3), format="hex")["rows"] == [[1, 2, 1]]


def live_production(live, edit, sid):
    fails("linked outside", edit, "mirror_animation", frames=[1])
    edit("link_cels", layer="QA-ink", frames=[1, 2], action="unlink")
    edit("add_frames", at=2, empty=True)
    edit("update_cel", frame=3, dx=6)
    edit("snapshot", action="create", file="live.aseprite")
    assert not edit("get_sprite_info")["hasFile"]
    assert edit("tween_frames", **{"from": 1, "to": 3})["frames"] == [2]
    assert edit("snapshot", action="compare", file="live.aseprite")["changedFrames"] == [2]
    assert edit("extract_palette", frame=2)["colors"] == ["#779911ff"]
    edit("select", action="rect", rect=bounds(5, 3))
    edit("transform_selection", layer="QA-ink", frame=2, dx=1)
    assert edit("select", action="get")["bounds"] == bounds(6, 3)
    edit("select", action="none")
    edit("mirror_animation", frames=[2])
    assert edit("analyze_sprite", frame=2)["bounds"] == bounds(9, 3)
    mapping = [{"from": "#779911", "to": "#123456"}]
    assert edit("palette_remap", frames=[2], mapping=mapping)["changedPixels"] == 1
    assert edit("generate_outline", frames=[2], color="#111111")["changedPixels"] == 4
    assert edit("analyze_sprite", frame=2)["visiblePixels"] == 5
    edit("undo_redo", action="undo")
    assert edit("analyze_sprite", frame=2)["visiblePixels"] == 1
    edit("batch_operations", operations=[op("mirror_animation", frames=[2]),
        op("generate_outline", color="#222222", frames=[2])])
    assert edit("analyze_sprite", frame=2)["visiblePixels"] == 5
    edit("undo_redo", action="undo")
    assert edit("analyze_sprite", frame=2)["bounds"] == bounds(9, 3)
    items = [dict(sprite=sid, frame=2, x=0, y=0), dict(sprite="live.aseprite", frame=1, x=4, y=0)]
    assert live("compose_preview", width=32, height=16, items=items)["items"] == 2
    items[-1]["frame"] = 99
    fails("out of range", live, "compose_preview", width=32, height=16, items=items)
    assert [s["id"] for s in live("list_sprites")] == [sid]
    assert not edit("get_sprite_info")["hasFile"]


def unreal_checks(c, root):
    file = "events.aseprite"
    c.call("new_sprite", backend="batch", file=file, width=8, height=6, frames=4, layerName="ink")

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    def events(**args):
        return edit("animation_events", **args)["events"]

    def steps():
        return [v["frame"] for v in events(action="list", name="step")]

    edit("batch_operations", operations=[
        op("draw_pixels", frame=2, pixels=[dict(x=3,y=2,color="#ffeecc")]),
        op("add_tag", name="walk", aniDir="ping_pong_reverse", **{"from":2,"to":4}),
        op("set_frame_duration", frame=3, durationMs=123),
        op("manage_anchors", action="set", name="foot", points=[dict(frame=i,x=i,y=4) for i in (2,3,4)]),
        op("animation_events", action="set", name="step", events=[dict(frame=1),dict(frame=3,payload="左")])])
    assert steps() == [1, 3]
    edit("snapshot", action="create", file="before.aseprite")
    events(action="set", name="hit", events=[dict(frame=3,payload="weapon")])
    assert edit("snapshot", action="compare", file="before.aseprite")["eventsChanged"]
    events(action="set", name="step", events=[dict(frame=3,payload="右")])
    assert steps() == [1, 3]
    assert events(action="list")[-1] == dict(name="step", frame=3, payload="右")
    original = (root / file).read_bytes()
    fails("Missing event", events, action="delete", name="step", frames=[1, 2])
    fails("Duplicate frame", events, action="set", name="step", events=[dict(frame=2)]*2)
    fails("out of range", events, action="set", name="step", events=[dict(frame=9)])
    fails("Step 2", edit, "batch_operations", operations=[
        op("animation_events", action="set", name="blink", events=[dict(frame=1)]),
        op("animation_events", action="delete", name="unknown", frames=[1])])
    events(action="delete", name="step", frames=[1], save=False)
    fails("missing pivot anchor", edit, "export_unreal", pivotAnchor="foot", file="missing.png")
    fails("choose pivot", edit, "export_unreal", pivotAnchor="foot", pivot=xy(1,1), file="missing.png")
    assert not (root / "missing.png").exists() and not (root / "missing.paper2dsprites").exists()
    result = edit("export_unreal", file="walk.png", columns=2, tag="walk", pivotAnchor="foot")
    assert (result["frameCount"],result["eventCount"],result["anchorCount"]) == (3,2,3)
    desc = Path(result["descriptor"])
    assert desc == root / "walk.paper2dsprites"
    doc = json.loads(desc.read_text())
    assert doc["meta"]["size"] == dict(w=16,h=12) and doc["meta"]["image"] == "walk.png"
    assert doc["clips"] == [dict(name="walk", direction="ping_pong_reverse", repeats=0,
                                cells=[2,1,0,1], startMs=[0,100,223,323], durationMs=446)]
    assert [f["sourceFrame"] for f in doc["frames"]] == [2,3,4]
    frame = doc["frames"][1]
    assert frame["pivot"] == xy(3/8,4/6) and frame["anchors"] == dict(foot=xy(3,4))
    assert frame["events"] == [dict(name="hit",payload="weapon"),dict(name="step",payload="右")]
    assert frame["frame"] == dict(x=8,y=0,w=8,h=6) and frame["startMs"] == 100
    assert doc["frames"][2]["startMs"] == 223 and doc["frames"][2]["events"] == []
    fails("file already exists", edit, "export_unreal", file="walk.png")
    (root / "reserved.paper2dsprites").write_text("keep")
    fails("file already exists", edit, "export_unreal", file="reserved.png")
    assert (root / "reserved.paper2dsprites").read_text() == "keep" and not (root / "reserved.png").exists()
    assert (root / file).read_bytes() == original
    edit("mirror_animation", tag="walk", newTag="back")
    assert steps() == [1, 3, 6] and events(action="list",name="step")[-1]["payload"] == "右"
    events(action="delete", name="step", frames=[1,6])
    edit("add_frames", at=1, empty=True)
    assert steps() == [4]
    edit("move_frame", **{"from":4,"to":2})
    assert steps() == [2]
    edit("add_frames", copyFrom=2)
    assert steps() == [2,3]
    edit("delete_frames", frame=2)
    assert steps() == [2]
    edit("delete_frames", frame=2)
    assert events(action="list", name="step") == []


def live_events(edit, root):
    marker = op("animation_events", action="set", name="cast", events=[dict(frame=2,payload="fire")])
    edit("batch_operations", operations=[marker,op("set_frame_duration",frame=2,durationMs=147)])
    assert edit("animation_events", action="list")["events"] == [dict(name="cast",frame=2,payload="fire")]
    edit("undo_redo", action="undo")
    assert edit("animation_events", action="list")["events"] == []
    edit("undo_redo", action="redo")
    result = edit("export_unreal", file="live_scene.png", pivot=xy(8,14))
    doc = json.loads((root / "live_scene.paper2dsprites").read_text())
    assert result["eventCount"] == 1 and doc["frames"][1]["durationMs"] == 147
    assert doc["frames"][1]["events"] == [dict(name="cast",payload="fire")]
    assert doc["frames"][1]["pivot"] == xy(0.5,0.875)
    assert doc["clips"][0]["cells"] == [0,1,2] and not edit("get_sprite_info")["hasFile"]
    fails("Step 2", edit, "batch_operations", operations=[
        op("animation_events", action="set", name="cast", events=[dict(frame=2,payload="ice")]),
        op("animation_events", action="delete", name="cast", frames=[1])])
    assert edit("animation_events", action="list")["events"] == [dict(name="cast",frame=2,payload="fire")]


def wait_for_editor(c, seconds=18):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        state = c.call("status")["live"]
        assert state["listening"], state
        if state["connected"]:
            assert state["aseprite"]["ui"]
            return True
        time.sleep(.35)
    return False


def live_checks(c, root):
    def live(tool, /, **args):
        return c.call(tool, backend="live", **args)

    assert live("app_state")["ui"]
    assert live("list_sprites") == [], "need an empty editor"
    assert "hasText" in live("clipboard", action="info")
    dialog = c.call("ask_user", title="MCP test", text="Automatic test (1 second)", timeoutSeconds=1)
    assert dialog["timedOut"]
    doc = live("new_sprite", width=16, height=16, layerName="QA-ink")
    sid = doc["id"]

    def edit(tool, /, **args):
        return live(tool, sprite=sid, **args)

    def sample():
        return edit("get_pixels", frame=1, rect=bounds(2, 3), format="hex")["rows"][0][0]

    try:
        assert sample() is None
        edit("draw_pixels", pixels=[dict(x=2, y=3, color="#aa3311")])
        assert sample() == "#aa3311ff"
        edit("undo_redo", action="undo")
        assert sample() is None
        edit("undo_redo", action="redo")
        assert sample() == "#aa3311ff"
        edit("replace_color", **{"from": "#aa3311", "to": "#779911"})
        assert sample() == "#779911ff"
        selected = edit("select", action="rect", rect=bounds(0, 0, 3, 3))
        assert selected["bounds"] == bounds(0, 0, 3, 3)
        edit("selection_edit", action="move_bounds", dx=2, dy=1)
        assert edit("select", action="get")["bounds"] == bounds(2, 1, 3, 3)
        edit("select", action="none")
        edit("add_frames", count=1)
        links = edit("link_cels", layer="QA-ink", frames=[1, 2], action="link")
        assert len(links) == 2 and links[0]["imageId"] == links[1]["imageId"], links
        assert live("recent_events", includeMcp=True, types=["sprite_change"])["events"]
        assert edit("render_preview", maxSize=128)["previewScale"] == 8
        live_features(edit)
        live_production(live, edit, sid)
        live_events(edit, root)
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    assert live("list_sprites") == []


def reconnect_checks(binary, folder):
    # Retain an unsaved document across clean server exits and close another
    # before reconnecting. The latter used to crash Aseprite in Events_off.
    with session(binary, folder, True) as c:
        assert wait_for_editor(c)
        assert not c.call("list_sprites", backend="live")
        sid = c.call("new_sprite", backend="live", width=12, height=12, layerName="QA-retain")["id"]
        c.call("draw_pixels", backend="live", sprite=sid, pixels=[dict(x=3, y=3, color="#ffcc12")])
    for attempt in range(3):
        with session(binary, folder, True) as c:
            assert wait_for_editor(c), "editor did not reconnect"
            docs = c.call("list_sprites", backend="live")
            assert len(docs) == 1 and docs[0]["id"] == sid and not docs[0]["hasFile"]
            pixel = c.call("get_pixels", backend="live", sprite=sid, format="hex",
                           rect=bounds(3, 3))["rows"][0][0]
            assert pixel == "#ffcc12ff"
            temp = c.call("new_sprite", backend="live", width=4, height=4)["id"]
            c.call("close_sprite", backend="live", sprite=temp, discardChanges=True)
            if attempt == 2:
                c.call("close_sprite", backend="live", sprite=sid, discardChanges=True)
            print(f"Reconnect {attempt+1} preserved the unsaved pixel")
    with session(binary, folder, True) as c:
        assert wait_for_editor(c)
        assert not c.call("list_sprites", backend="live")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--lazy", action="store_true", help="Expect mcp-lazy's extra lifecycle tool")
    parser.add_argument("--live", action="store_true", help="Use a dedicated editor with no open files")
    parser.add_argument("--launch", action="store_true", help="Start Aseprite if it is not open")
    opts = parser.parse_args()
    # The shared launcher uses argv[0] to choose its backend.
    binary = opts.server.absolute()
    if not __debug__:
        parser.error("assertions must be enabled")
    if opts.launch and not opts.live:
        parser.error("--launch requires --live")
    expected = {t["name"] for t in json.loads((ROOT / "tools.json").read_text())}
    assert len(expected) == 89
    with tempfile.TemporaryDirectory(prefix="ase-acceptance-") as tmp:
        root = Path(tmp)
        with session(binary, root, False, {"ASEPRITE_USER_DIR": str(root / "config")}) as c:
            assert set(c.catalog) == expected | ({"mcp_lazy_lifetime"} if opts.lazy else set())
            assert c.info["serverInfo"]["name"] == "aseprite-mcp-rs"
            if opts.lazy:
                assert "not running" in c.call("mcp_lazy_lifetime", action="status")
            install = Path(c.call("install_extension")["installedTo"])
            assert install.is_relative_to(root)
            for file in ["package.json", "plugin.lua"]:
                assert (install / file).read_bytes() == (ROOT / "extension" / file).read_bytes()
            batch_checks(c, root)
            feature_checks(c, root)
            production_checks(c, root)
            unreal_checks(c, root)
            passed = c.passed - {"mcp_lazy_lifetime"}
            print(f"Batch and setup passed for {len(passed)} tools")
        if opts.live:
            with session(binary, root, True) as c:
                state = c.call("status")
                assert state["extensionInstalled"] and state["live"]["listening"], state["live"]
                if wait_for_editor(c, 6):
                    assert c.call("launch_aseprite")["alreadyConnected"]
                elif opts.launch:
                    assert c.call("launch_aseprite", waitSeconds=20)["connected"]
                else:
                    raise RuntimeError("Start a dedicated empty editor or pass --launch")
                live_checks(c, root)
                passed.update(c.passed)
                print(f"Live passed for {len(c.passed)} tools")
            reconnect_checks(binary, root)
            assert passed == expected, sorted(expected-passed)
        print("Verified", len(passed), "distinct tools:", ", ".join(sorted(passed)))


if __name__ == "__main__":
    main()
