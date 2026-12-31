"""Exercise the compiled server over stdio against a real Aseprite installation."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "target" / "release" / ("aseprite-mcp-rs.exe" if os.name == "nt" else "aseprite-mcp-rs")
TIMEOUTS = json.loads((ROOT / "data" / "timeouts.json").read_text())
RPC_MARGIN = 10  # Allow the server to reap its child and report the actual error.


def readable(stream, remaining):
    if os.name != "nt":
        return bool(select.select([stream], [], [], remaining)[0])
    # Windows select() supports sockets only. Never start a blocking pipe read
    # until the kernel confirms data or EOF, even for a partial JSON message.
    import ctypes
    import msvcrt
    from ctypes import wintypes
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    available = wintypes.DWORD()
    end = time.monotonic() + remaining
    while True:
        if not api.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None):
            if ctypes.get_last_error() == 109:  # ERROR_BROKEN_PIPE
                return True
            raise ctypes.WinError(ctypes.get_last_error())
        if available.value:
            return True
        remaining = end - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.005, remaining))


def read_rpc_line(stream, pending, deadline):
    # A readable pipe may contain only part of a JSON message. Check the
    # same deadline between chunks and retain any following messages.
    offset = 0
    while (remaining := deadline - time.monotonic()) > 0:
        end = pending.find(b"\n", offset)
        if end != -1:
            line = pending[:end]
            del pending[:end + 1]
            return line
        if not readable(stream, remaining):
            break
        chunk = os.read(stream.fileno(), 65536)
        if not chunk:
            raise RuntimeError("server exited before completing its reply")
        offset = len(pending)
        pending.extend(chunk)
    raise TimeoutError("incomplete RPC reply")


class Client:
    def __init__(self, binary, folder, live, env=None, *, discover=False):
        port = os.environ.get("ASEPRITE_TEST_PORT", "41234") if live else "0"
        settings = {**os.environ, "ASEPRITE_MCP_PORT": port, **(env or {})}
        self.batch_limit = int(settings.get("ASEPRITE_MCP_BATCH_TIMEOUT_MS", TIMEOUTS["batch_ms"])) / 1000
        self.live_limit = int(settings.get("ASEPRITE_MCP_LIVE_TIMEOUT_MS", TIMEOUTS["live_ms"])) / 1000
        command = binary if isinstance(binary, list) else [binary]
        self.p = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, bufsize=0, env=settings)
        self.idx = 0
        self.pending = bytearray()
        self.discover = discover
        self.passed = set()
        self.operations = set()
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

    def rpc_timeout(self, params):
        name = params.get("name")
        args = params.get("arguments", {})
        budget = self.batch_limit
        if name == "run_cli":
            if args.get("args") in TIMEOUTS["simple_cli_args"]:
                budget = min(budget, TIMEOUTS["simple_cli_ms"] / 1000)
            budget = args.get("timeoutSeconds", budget)
        elif name == "show_dialog":
            timeout = self.catalog[name]["inputSchema"]["properties"]["timeoutSeconds"]
            budget = args.get("timeoutSeconds", timeout["default"]) + 15
        elif name == "prepare_editor":
            budget = max(budget, args.get("operation", {}).get("waitSeconds", 30))
        elif name != "get_status":
            if name == "save_sprite" and not args.get("file"):
                budget *= 2  # Resolve the associated filename, then save.
            if args.get("backend") != "batch":
                budget = max(budget, self.live_limit)
        return budget + RPC_MARGIN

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
        deadline = time.monotonic() + self.rpc_timeout(params)
        while True:
            try:
                line = read_rpc_line(self.p.stdout, self.pending, deadline)
            except TimeoutError as exc:
                raise TimeoutError(f"{method} {params.get('name', '')} exceeded the RPC deadline") from exc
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

    def call(self, tool, /, **args):
        result = self.rpc("tools/call", {"name": tool, "arguments": args})
        chunks = result["content"]
        raw = chunks[-1]["text"]
        if result.get("isError"):
            raise RuntimeError(tool + ": " + raw[:350])
        fields = args.get("operation", args)
        kind = fields.get("kind", tool)
        if kind == "gif":
            data = base64.b64decode(chunks[0]["data"])
            assert chunks[0]["mimeType"] == "image/gif" and data.startswith(b"GIF89a")
            if "file" in fields:
                assert Path(json.loads(raw)["file"]).read_bytes() == data
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        def check_png(meta, request):
            delta = meta.get("delta", {})
            if delta.get("kind") == "unchanged":
                assert request.get("delta") and delta["base"] == request["delta"]
                assert delta["changedPixels"] == 0 and delta["bounds"] is None
                assert delta["id"] != delta["base"] and len(chunks) == 1
                return
            assert len(chunks) == 2 and chunks[0]["mimeType"] == "image/png"
            assert base64.b64decode(chunks[0]["data"]).startswith(b"\x89PNG\r\n\x1a\n")
        if kind in ("png", "compare", "preview_scene") or (tool=="preview" and kind in ("directions", "propagate")):
            check_png(value, fields)
        if tool == "read_clipboard":
            value.pop("text", None)
        if "feedback" in args:
            feedback = value["feedback"]
            assert value["editApplied"] and feedback["ok"], feedback
            assert feedback["frame"] == args["feedback"]["frame"]
            expected = set(args["feedback"].get("include", ["preview", "stats", "validate"]))
            assert set(feedback) == expected | {"ok", "frame"}
            if "preview" in expected:
                check_png(feedback["preview"], args["feedback"])
        self.passed.add(tool)
        self.operations.add(f"{tool}.{kind}" if "operation" in args else tool)
        if isinstance(value, dict) and "result" in value:
            return value["result"]
        return value


@contextmanager
def session(binary, folder, live, env=None, *, discover=False, client_type=Client):
    with ExitStack() as stack:
        # Concurrent batch clients can share artwork, but never editor settings.
        settings = dict(env or {}, ASEPRITE_MCP_WORKDIR=str(folder.resolve()))
        if not live:
            profile = stack.enter_context(tempfile.TemporaryDirectory(dir=folder.resolve()))
            settings.update(ASEPRITE_USER_DIR=profile, ASEPRITE_USER_FOLDER=profile)
        c = client_type(binary, folder, live, settings, discover=discover)
        stack.callback(c.close)
        yield c


def xy(x, y):
    return dict(x=x, y=y)


def bounds(x, y, w=1, h=1):
    return dict(x=x, y=y, width=w, height=h)


def batch_checks(c, root):
    call = c.call
    status = call("get_status")
    assert status["batch"]["mode"] == "batch"
    assert status["batch"]["runtime"] == c.info["serverInfo"]["version"]
    fails("not connected", call, "inspect_editor", backend="live", operation=dict(kind="state"))
    (root / "bad.aseprite").write_bytes(bytes(128))
    for out, error in [("new.aseprite", "invalid or incomplete"), ("new.png", "native out path")]:
        fails(error, call, "manage_snapshots", action="restore", file="bad.aseprite", out=out)
        assert not (root / out).exists()
    assert "Invert" in call("read_reference", operation=dict(kind="commands", query="Invert"))
    assert "Sprite" in call("read_reference", operation=dict(kind="lua_api", topic="sprite"))
    assert "language" in call("read_reference", operation=dict(kind="preferences", section="general"))
    assert "value" in call("inspect_editor", backend="batch", operation=dict(kind="preference", action="get", section="general", option="language"))
    assert "Aseprite" in call("run_cli", args=["--version"])["stdout"]
    assert "--save-as" in call("run_cli", args=["--help"])["stdout"]
    assert call("run_cli", args=[])["exitCode"] == 0
    assert call("run_lua", backend="batch", code="return args.x+1", args={"x": 41}, mutates=False) == 42

    def make(file):
        assert call("create_sprite", backend="batch", operation=dict(kind="blank", file=file, width=16, height=16, layerName="ink"))["width"] == 16

        def apply(name, /, **kw):
            return call(name, backend="batch", sprite=file, **kw)
        return apply

    def pixel(act, x, y):
        return act("inspect_sprite", operation=dict(kind="pixels", format="hex", rect=bounds(x, y)))["rows"][0][0]

    a = make("draw.aseprite")
    original = root / "draw.aseprite"
    before = original.read_bytes(), original.stat().st_mtime_ns
    assert a("inspect_sprite", operation=dict(kind="selection", action="get"))["empty"]
    assert (original.read_bytes(), original.stat().st_mtime_ns) == before
    assert a("configure_editor", operation=dict(kind="active", layer="ink"))["activeLayer"] == "ink"
    assert "grid" in a("inspect_sprite", operation=dict(kind="view"))
    assert a("draw", operation=dict(kind="pixels", pixels=[dict(x=0, y=0, color="#ff0044")]))["drawn"] == 1
    assert a("edit_colors", operation=dict(kind="replace", **{"from": "#ff0044", "to": "#11dd00"}))["changedPixels"] == 1
    assert pixel(a, 0, 0) == "#11dd00ff"
    a("edit_canvas", operation=dict(kind="flip_rotate", flip="horizontal"))
    assert pixel(a, 15, 0) == "#11dd00ff"
    a("run_command", name="Flip", params={"target": "canvas", "orientation": "horizontal"})
    assert pixel(a, 0, 0) == "#11dd00ff"
    a("edit_colors", operation=dict(kind="filter", filter="InvertColor"))
    fails("-32602", a, "edit_colors", operation=dict(kind="filter", filter="Flip"))
    assert pixel(a, 0, 0) == "#ee22ffff"
    a("remove_content", operation=dict(kind="clear_pixels", rect=bounds(0, 0)))
    assert pixel(a, 0, 0) is None
    a("draw", operation=dict(kind="stroke", tool="pencil", points=[xy(2, 3)], color="#aa3311"))
    assert pixel(a, 2, 3) == "#aa3311ff"
    a("draw", operation=dict(kind="shapes", shapes=[dict(type="line", points=[xy(5, 6), xy(8, 6)], color="#112233")]))
    assert pixel(a, 6, 6) == "#112233ff"
    assert a("draw", operation=dict(kind="text", text="A", x=3, y=8, color="#cccccc"))["bounds"]["width"] > 0
    sel = a("set_selection", action="polygon", points=[xy(1, 1), xy(5, 1), xy(5, 5)])
    assert not sel["empty"] and sel["bounds"] == bounds(1, 1, 5, 5)
    assert a("preview", operation=dict(kind="png", maxSize=128))["previewScale"] == 8
    a("export_assets", operation=dict(kind="image", file="out.png"))
    assert (root / "out.png").read_bytes().startswith(b"\x89PNG")
    a("save_sprite", file="saved.aseprite", copy=True)
    assert call("open_sprite", backend="batch", file="saved.aseprite")["height"] == 16
    call("create_sprite", backend="batch", operation=dict(kind="duplicate", sprite="draw.aseprite", file="dup.aseprite"))
    assert (root / "dup.aseprite").is_file()
    a("edit_metadata", operation=dict(kind="sprite", data="qa"))
    assert a("inspect_sprite", operation=dict(kind="info"))["data"] == "qa"
    a("edit_metadata", operation=dict(kind="properties", action="set", values={"probe": 17}))
    assert a("inspect_metadata", operation=dict(kind="properties", action="get"))["properties"]["probe"] == 17
    a("edit_canvas", operation=dict(kind="resize_image", width=20, height=20))
    assert a("inspect_sprite", operation=dict(kind="info"))["width"] == 20
    a("edit_canvas", operation=dict(kind="resize_bounds", width=24, height=24))
    assert a("inspect_sprite", operation=dict(kind="info"))["height"] == 24
    a("edit_canvas", operation=dict(kind="crop", rect=bounds(1, 1, 13, 14)))
    assert a("inspect_sprite", operation=dict(kind="info"))["width"] == 13
    a("edit_canvas", operation=dict(kind="color_mode", mode="gray"))
    assert a("inspect_sprite", operation=dict(kind="info"))["colorMode"] == "gray"

    a = make("layers.aseprite")
    a("draw", operation=dict(kind="image", file="out.png"))
    assert pixel(a, 2, 3) == "#aa3311ff"
    a("edit_layers", operation=dict(kind="add", name="top"))
    assert a("edit_layers", operation=dict(kind="update", layer="top", name="upper", opacity=177))["opacity"] == 177
    a("edit_layers", operation=dict(kind="duplicate", layer="ink", name="copy"))
    assert len(a("inspect_sprite", operation=dict(kind="info"))["layers"]) == 3
    a("remove_content", operation=dict(kind="layer", layer="upper"))
    assert len(a("inspect_sprite", operation=dict(kind="info"))["layers"]) == 2
    a("remove_content", operation=dict(kind="merge_layers", mode="flatten"))
    assert len(a("inspect_sprite", operation=dict(kind="info"))["layers"]) == 1
    a("edit_layers", operation=dict(kind="convert", layer=1, to="background"))
    assert a("inspect_sprite", operation=dict(kind="info"))["layers"][0]["background"] is True

    a = make("timeline.aseprite")
    a("draw", operation=dict(kind="image", file="out.png"))
    a("edit_frames", operation=dict(kind="add", count=2, empty=True))
    assert a("inspect_sprite", operation=dict(kind="info"))["frames"] == 3
    a("edit_cels", operation=dict(kind="copy", fromFrame=1, toFrame=2, fromLayer="ink"))
    assert len(a("inspect_sprite", operation=dict(kind="cels", layer="ink", frame=2))) == 1
    a("edit_cels", operation=dict(kind="update", layer="ink", frame=2, opacity=178))
    assert a("inspect_sprite", operation=dict(kind="cels", frame=2))[0]["opacity"] == 178
    a("remove_content", operation=dict(kind="cel", layer="ink", frame=2))
    assert not a("inspect_sprite", operation=dict(kind="cels", frame=2))
    a("edit_frames", operation=dict(kind="set_duration", frame=1, durationMs=230))
    assert a("inspect_sprite", operation=dict(kind="info"))["frameDurationsMs"][0] == 230
    a("edit_frames", operation=dict(kind="move", **{"from": 1, "to": 2}))
    assert a("inspect_sprite", operation=dict(kind="info"))["frameDurationsMs"][1] == 230
    a("remove_content", operation=dict(kind="frames", frame=3))
    assert a("inspect_sprite", operation=dict(kind="info"))["frames"] == 2
    a("edit_tags_and_slices", operation=dict(kind="add_tag", name="walk", **{"from": 1, "to": 2}))
    a("edit_tags_and_slices", operation=dict(kind="update_tag", tag="walk", name="run"))
    assert a("inspect_sprite", operation=dict(kind="info"))["tags"][0]["name"] == "run"
    a("edit_tags_and_slices", operation=dict(kind="delete_tag", tag="run"))
    assert not a("inspect_sprite", operation=dict(kind="info"))["tags"]
    a("edit_tags_and_slices", operation=dict(kind="add_slice", name="s", bounds=bounds(0, 0, 5, 5), pivot=xy(2, 2)))
    a("edit_tags_and_slices", operation=dict(kind="update_slice", slice="s", name="updated", pivot=xy(2, 3)))
    assert a("inspect_sprite", operation=dict(kind="info"))["slices"][0]["pivot"] == xy(2, 3)
    a("edit_tags_and_slices", operation=dict(kind="delete_slice", slice="updated"))
    assert not a("inspect_sprite", operation=dict(kind="info"))["slices"]
    a("export_assets", operation=dict(kind="sheet",
        textureFilename="atlas.png", dataFilename="atlas.json", type="horizontal"))
    atlas = json.loads((root / "atlas.json").read_text())
    assert len(atlas["frames"]) == 2 and atlas["meta"]["image"] == "atlas.png"
    call("create_sprite", backend="batch", operation=dict(kind="from_sheet",
        file="atlas.png", frameWidth=16, frameHeight=16, saveAs="atlas.aseprite"))
    assert call("inspect_sprite", backend="batch", sprite="atlas.aseprite", operation=dict(kind="info"))["frames"] == 2

    a = make("palette-tiles.aseprite")
    a("edit_palette", operation=dict(kind="set", colors=["#000000", "#ff0000", "#00ff00"], replace=True))
    assert a("inspect_sprite", operation=dict(kind="palette"))["size"] == 3
    a("edit_palette", operation=dict(kind="entries", action="add", colors=["#010203"]))
    assert a("inspect_sprite", operation=dict(kind="palette"))["size"] == 4
    a("export_assets", operation=dict(kind="palette", file="palette.gpl"))
    assert "GIMP Palette" in (root / "palette.gpl").read_text()
    a("edit_layers", operation=dict(kind="add", type="tilemap", name="map", tileSize={"width": 4, "height": 4}))
    assert len(a("inspect_tiles", operation=dict(kind="tileset", action="list"))) == 1
    a("edit_tiles", operation=dict(kind="tileset", action="add_tile", tileset=1))
    a("edit_tiles", operation=dict(kind="tilemap", layer="map", action="set", rows=[[1, 1]]))
    assert a("inspect_tiles", operation=dict(kind="tilemap", layer="map", action="get"))["rows"][0][:2] == [1, 1]


def fails(fragment, fn, /, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except (RuntimeError, ValueError) as exc:
        assert fragment in str(exc), str(exc)
    else:
        raise AssertionError(f"Expected failure containing {fragment}")


def op(tool, **args):
    return {"tool": tool, "args": args}


def output_checks(edit, root):
    output = str(root / "blocked.png")
    first, second, third = (root / f"blocked{i}.png" for i in range(1, 4))
    first.write_bytes(b"original")
    second.mkdir()
    for tool, args in [
        ("export_assets", dict(operation=dict(kind="image", file=output))),
        ("save_sprite", dict(copy=True, file=output)),
        ("save_sprite", dict(file=output)),
    ]:
        fails("invalid output file", edit, tool, **args)
        assert first.read_bytes() == b"original" and second.is_dir() and not third.exists()
    second.rmdir()
    fails("requires one file", edit, "save_sprite", file=output)
    assert first.read_bytes() == b"original" and not second.exists() and not third.exists()
    fails("overwrite=true", edit, "save_sprite", copy=True, file=output)
    assert first.read_bytes() == b"original" and not second.exists() and not third.exists()
    result = edit("save_sprite", copy=True, file=output, overwrite=True)
    assert "saved" not in result
    assert result["files"] == [str(first), str(second), str(third)]
    assert all(f.read_bytes().startswith(b"\x89PNG") for f in (first, second, third))
    image = first.read_bytes()
    for data in [first, root / "alias.json"]:
        if data != first:
            os.link(first, data)
        fails("distinct", edit, "export_assets", operation=dict(kind="sheet",
            textureFilename=str(first), dataFilename=str(data)))
        assert first.read_bytes() == image


def export_collisions(export, source, folder, message):
    alias = folder / ("alias" + source.suffix)
    os.link(source, alias)
    parent = folder / "via-link"
    parent.symlink_to(folder, target_is_directory=True)
    before = source.read_bytes()
    for target in [source, alias, parent / source.name]:
        for kind, extra in [("palette", {}), ("selection", {"action":"save"}),
                            ("image", {}), ("clipboard_image", {"action":"get_image"})]:
            fails(message, export, kind=kind, file=str(target), **extra)
        for field in ("textureFilename", "dataFilename"):
            outputs = dict(textureFilename=str(folder / "sheet.png"), dataFilename=str(folder / "sheet.json"))
            outputs[field] = str(target)
            fails(message, export, kind="sheet", **outputs)
        assert source.samefile(alias) and source.read_bytes() == before
        assert not (folder / "sheet.png").exists() and not (folder / "sheet.json").exists()
    link = folder / "redirect.png"
    link.symlink_to(source)
    fails("invalid output file", export, kind="palette", file=str(link))
    assert link.is_symlink() and source.read_bytes() == before


def scoped_edit_checks(c, root):
    root = root / "scoped-edits"
    root.mkdir()
    path = root / "art.aseprite"

    def blank(ms):
        return c.call("create_sprite", backend="batch", operation=dict(kind="blank", width=4, height=4,
                      layerName="ink", file=str(path), background="#ffaa00", frameDurationMs=ms))

    def edit(tool, kind, **fields):
        return c.call(tool, backend="batch", sprite=str(path), operation=dict(kind=kind, **fields))

    def stamp():
        return path.stat().st_mtime_ns, path.read_bytes()

    def pixel(file):
        return c.call("inspect_sprite", backend="batch", sprite=str(file),
                      operation=dict(kind="pixels", format="hex", rect=bounds(0,0)))["rows"][0][0]

    fails("-32602", blank, 65536)
    assert not path.exists()
    blank(1)
    before = stamp()
    for action in ["delete", "crop", "move_content", "fill", "cut"]:
        fails("No selection", edit, "edit_selection", "modify", action=action)
    for kind in ["add", "set_duration"]:
        fails("-32602", edit, "edit_frames", kind, durationMs=70000)
    fails("step 1", c.call, "apply_batch", backend="batch", sprite=str(path),
          operations=[op("edit_frames.add", durationMs=65536)])
    assert stamp() == before
    edit("edit_frames", "add", durationMs=65535, empty=True)
    assert edit("inspect_sprite", "info")["frameDurationsMs"] == [1,65535]
    edit("edit_frames", "set_duration", frame=1, durationMs=65535)
    assert edit("inspect_sprite", "info")["frameDurationsMs"] == [65535,65535]

    for target in [{}, dict(pluginKey="qa"), dict(target="layer",layer=1), dict(target="cel",layer=1,frame=1)]:
        edit("edit_metadata", "properties", action="set", values={"keep":42}, **target)
        before = stamp()
        fails("-32602", edit, "edit_metadata", "properties", action="replace", **target)
        assert stamp() == before
        assert edit("inspect_metadata","properties",action="get",**target)["properties"] == {"keep":42}
        edit("edit_metadata","properties",action="replace",values={},**target)
        assert edit("inspect_metadata","properties",action="get",**target)["properties"] == {}

    copy = dict(fromLayer=1, toLayer=1, fromFrame=1, toFrame=2)
    edit("edit_cels","copy",**copy)
    edit("edit_cels","update",layer=1,frame=2,opacity=132,zIndex=3,data="keep",properties={"x":1})
    before = stamp()
    fails("overwrite=true", edit, "edit_cels", "copy", **copy)
    assert stamp() == before
    replaced = edit("edit_cels","copy",overwrite=True,**copy)
    assert replaced["opacity"] == 255 and replaced["zIndex"] == 0 and not replaced.get("data")
    edit("edit_cels","update",layer=1,frame=1,x=1)
    clear = dict(layer=1,frame=1,rect=bounds(0,0))
    assert edit("remove_content","clear_pixels",**clear)["clearedCels"] == 0
    assert pixel(path) is None
    assert edit("remove_content","clear_pixels",color="#00ff00",**clear)["clearedCels"] == 1
    assert pixel(path) == "#00ff00ff"

    edit("edit_layers","add",type="group",name="outer")
    edit("edit_layers","add",type="group",name="group",parent="outer")
    edit("edit_layers","update",layer="ink",parent="group")
    edit("edit_layers","add",name="draft",parent="group")
    edit("draw","pixels",layer="draft",frame=1,pixels=[dict(x=0,y=0,color="#ff0000")])
    edit("edit_layers","update",layer="draft",visible=False)
    edit("edit_tags_and_slices","add_tag",name="one",**{"from":1,"to":1})
    png, data = root / "atlas.png", root / "atlas.json"
    sheet = dict(textureFilename=str(png),dataFilename=str(data))
    fails("No tag",edit,"export_assets","sheet",tag="missing",**sheet)
    assert not png.exists() and not data.exists()
    before = stamp()
    for layer, color in [("outer","#00ff00ff"),("outer/group/draft","#ff0000ff")]:
        edit("export_assets","sheet",tag="one",layer=layer,**sheet)
        assert len(json.loads(data.read_text())["frames"]) == 1 and pixel(png) == color
        image = root / "image.png"
        edit("export_assets","image",layers=[layer],tag="one",file=str(image))
        assert pixel(image) == color
        reply = c.rpc("tools/call", dict(name="preview", arguments=dict(backend="batch",sprite=str(path),
                      operation=dict(kind="png",layer=layer,frame=1,pixelGrid=False,checkerboard=False))))
        image.write_bytes(base64.b64decode(reply["content"][0]["data"]))
        assert pixel(image) == color
    assert stamp() == before
    edit("edit_layers","add",name="draft",parent="outer")
    edit("edit_tags_and_slices","add_tag",name="one",**{"from":2,"to":2})
    outputs = png.read_bytes(), data.read_bytes()
    for error, fields in [("No layer",dict(layer="missing")),("No tag",dict(tag="missing")),
                          ("ambiguous",dict(layer="draft")),("ambiguous",dict(tag="one"))]:
        fails(error,edit,"export_assets","sheet",**fields,**sheet)
        assert outputs == (png.read_bytes(),data.read_bytes())
    fails("Group layers",edit,"edit_layers","update",layer="outer",opacity=0)
    edit("edit_layers","update",layer="outer",editable=False)
    before = stamp()
    fails("locked",edit,"edit_layers","update",layer="ink",opacity=0,data="changed")
    fails("locked",edit,"edit_layers","duplicate",layer="ink")
    for target in ("layer","cel"):
        fails("locked",edit,"edit_metadata","properties",layer="ink",frame=1,target=target,action="set",values={"x":1})
    assert stamp() == before
    edit("edit_layers","update",layer="outer",editable=True)
    print("Scoped edits, frame limits, metadata, sheet filters and preview pixels passed")


def batch_export_checks(c, root):
    for ext in ["png", "aseprite"]:
        folder = root / ("export-" + ext)
        folder.mkdir()
        source = folder / ("art." + ext)
        c.call("create_sprite", backend="batch", operation=dict(kind="blank", width=4,
               height=4, file=str(source), background="#ffaa00"))

        def export(**operation):
            return c.call("export_assets", backend="batch", sprite=str(source), operation=operation)

        export_collisions(export, source, folder, "distinct")
        before = source.read_bytes()
        for kind, extra in [("palette", {}), ("selection", {"action":"save"})]:
            output = folder / (kind + ".png")
            output.write_bytes(b"previous output")
            export(kind=kind, file=str(output), **extra)
            assert output.read_bytes().startswith(b"\x89PNG")
        assert source.read_bytes() == before
    frames = root / "frames-source.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", width=4,
           height=4, frames=2, file=str(frames), background="#ffaa00"))
    before = frames.read_bytes()
    os.link(frames, root / "collision2.png")
    fails("distinct", c.call, "export_assets", backend="batch", sprite=str(frames),
          operation=dict(kind="image", file=str(root / "collision.png")))
    assert not (root / "collision1.png").exists()
    assert (root / "collision2.png").samefile(frames) and frames.read_bytes() == before
    print("Batch export sources, aliases, numbered collisions and independent outputs passed")


def document_checks(c, root):
    png = root / "editable.png"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=str(png),
           width=4, height=4, background="#ffaa00"))
    before = png.read_bytes()

    def edit(tool, **args):
        return c.call(tool, backend="batch", sprite=str(png), **args)

    for tool, operation in [
        ("edit_layers", dict(kind="update", layer=1, visible=False)),
        ("edit_layers", dict(kind="update", layer=1, opacity=120)),
        ("edit_layers", dict(kind="add", name="draft")),
        ("edit_cels", dict(kind="update", frame=1, layer=1, data="note")),
        ("edit_tags_and_slices", dict(kind="add_tag", name="solo", **{"from":1,"to":1})),
        ("edit_metadata", dict(kind="sprite", data="draft")),
        ("edit_metadata", dict(kind="sprite", gridBounds=bounds(0,0,2,2))),
        ("edit_palette", dict(kind="entries", action="add", colors=["#010203"])),
        ("edit_metadata", dict(kind="properties", action="set", pluginKey="test", values={"a":1})),
    ]:
        fails("Save as .aseprite", edit, tool, operation=operation)
        assert png.read_bytes() == before
    fails("Save as .aseprite", edit, "apply_batch", operations=[
        op("draw.pixels", pixels=[dict(x=0,y=0,color="#ff0000")]),
        op("edit_layers.update", layer=1, visible=False)])
    fails("distinct", edit, "save_sprite", copy=True, file=str(png))
    fails("distinct", edit, "export_assets", operation=dict(kind="image", file=str(png)))
    assert png.read_bytes() == before
    native = root / "editable.aseprite"
    edit("save_sprite", file=str(native))
    c.call("edit_layers", backend="batch", sprite=str(native),
           operation=dict(kind="update", layer=1, visible=False))
    info = c.call("inspect_sprite", backend="batch", sprite=str(native), operation=dict(kind="info"))
    assert not info["layers"][0]["visible"]
    fails("Save as .aseprite", c.call, "save_sprite", backend="batch", sprite=str(native), file=str(png))
    assert png.read_bytes() == before
    print("Flat PNG writeback, metadata, same-file exports and native recovery passed")


def scope_checks(c, root):
    file = "scope.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file,
        width=4, height=4, layerName="ink", background="#ffaa00"))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    edit("edit_frames", operation=dict(kind="add", count=2, copyFrom=1))
    before = (root / file).read_bytes()
    for error, fields in [("Duplicate frame", dict(frames=[2,2])), ("Empty frame", dict(frames=[])),
                          ("Choose one", dict(frame=2, frames=[1])), ("Choose one", dict(tag="a", to=1)),
                          ("starts after", {"from":3,"to":1})]:
        fails(error, edit, "remove_content", operation=dict(kind="frames", **fields))
    clear = dict(kind="clear_pixels", layer="ink")
    fails("No selection", edit, "remove_content", operation=dict(clear, useSelection=True))
    fails("Choose rect", edit, "remove_content", operation=dict(clear, useSelection=True, rect=bounds(0,0)))
    cels = edit("inspect_sprite", operation=dict(kind="cels", to=2))
    assert sorted(v["frame"] for v in cels) == [1,2]
    assert edit("preview", operation=dict(kind="gif", frames=[2,2,1]))["frames"] == [2,2,1]
    output_checks(edit, root)
    assert before == (root / file).read_bytes()
    tag = edit("edit_tags_and_slices", operation=dict(kind="add_tag", name="solo", data="note",
        properties={"check":"kept"}, color="#123456", **{"from":2, "to":2}))
    for src, dest in [(2,3), (3,1)]:
        edit("edit_frames", operation={"kind":"move", "from":src, "to":dest})
        tags = edit("inspect_sprite", operation=dict(kind="info"))["tags"]
        assert tags == [{**tag, "from":dest, "to":dest}], tags
    assert len(edit("export_assets", operation=dict(kind="image", tag="solo", file="solo.png"))["files"]) == 1
    pixel = dict(kind="pixels", layer="ink", pixels=[dict(x=0,y=0,color="#123456")])
    edit("edit_layers", operation=dict(kind="update", layer="ink", editable=False))
    for layer in ["ink", "group"]:
        if layer == "group":
            edit("edit_layers", operation=dict(kind="add", name="group", type="group"))
            edit("edit_layers", operation=dict(kind="update", layer="ink", parent="group", editable=True))
            edit("edit_layers", operation=dict(kind="update", layer="group", editable=False))
        before = (root / file).read_bytes()
        fails("locked", edit, "remove_content", operation=clear)
        fails("locked", edit, "draw", operation=pixel)
        if layer == "group":
            for field in ("above","below"):
                fails("locked", edit, "edit_layers", operation=dict(kind="add", name="extra", **{field:"ink"}))
            fails("locked", edit, "edit_layers", operation=dict(kind="update", layer="ink", parent="", editable=True))
        assert before == (root / file).read_bytes()
    edit("edit_layers", operation=dict(kind="update", layer="group", editable=True))
    edit("edit_layers", operation=dict(kind="add", name="ink"))
    fails("ambiguous", edit, "draw", operation=pixel)
    edit("draw", operation=dict(pixel, layer="group/ink"))
    edit("draw", operation=dict(pixel, layer=3))
    print("Frame scopes, selection, locked ancestors, layer ambiguity, tags and export conflicts passed")


def palette_checks(c, root):
    red, green = "#ff0000", "#00ff00"
    source, dest = "colors.aseprite", "swapped.aseprite"
    for file, colors in [(source,[red,red,green,red]), (dest,["#000000",green,red])]:
        c.call("create_sprite", backend="batch", operation=dict(kind="blank", width=4, height=4,
            file=file, colorMode="indexed", palette=colors))

    def edit(file, tool, kind, **args):
        return c.call(tool, backend="batch", sprite=file, operation=dict(kind=kind, **args))

    def entries(file, action, **args):
        return edit(file, "edit_palette", "entries", action=action, **args)

    def row(file):
        return edit(file, "inspect_sprite", "pixels", rect=bounds(0,0,4,1), format="hex")["rows"][0]

    edit(source, "draw", "pixels", pixels=[dict(x=i, y=0, color=i) for i in range(4)])
    expected = [None, red+"ff", green+"ff", red+"ff"]
    assert row(source) == expected
    assert entries(source,"dedupe")["size"] == 3
    assert row(source) == expected
    before = (root / source).read_bytes()
    for fragment, action, args in [
        ("transparent", "remove", dict(indices=[0])),
        ("Duplicate", "move", dict(indices=[1,1], to=2)),
        ("out of range", "move", dict(indices=[3], to=1)),
        ("out of range", "move", dict(indices=[1], to=3)),
        ("Empty", "move", dict(indices=[], to=0)),
        ("Move requires", "move", {"from":1, "to":2}),
        ("Choose indices", "remove", dict(indices=[1], to=2)),
    ]:
        fails(fragment, entries, source, action, **args)
    copy = dict(fromSprite=source, fromLayer=1, fromFrame=1, toLayer=1, toFrame=1, overwrite=True)
    edit(dest, "edit_cels", "copy", **copy)
    assert row(dest) == expected
    assert entries(dest, "move", indices=[0], to=2)["colors"] == [green+"ff",red+"ff","#000000ff"]
    assert row(dest) == expected
    edit(dest, "edit_cels", "copy", **copy)
    assert row(dest) == expected
    assert entries(dest, "move", **{"from":0, "to":1, "at":1})["size"] == 3
    assert row(dest) == expected
    entries(dest, "remove", indices=[2])
    dest_before = (root / dest).read_bytes()
    fails("Destination palette lacks", edit, dest, "edit_cels", "copy", **copy)
    assert (root / dest).read_bytes() == dest_before
    assert (root / source).read_bytes() == before
    entries(source, "remove", indices=[1])
    assert row(source) == [None,green+"ff",green+"ff",green+"ff"]
    edit(dest, "edit_frames", "add", empty=True)
    edit(dest, "draw", "text", text="X", font="builtin", color=green, opacity=128, frame=2)
    assert edit(dest, "inspect_sprite", "pixels", frame=2, rect=bounds(0,0),
                format="hex")["rows"] == [[green+"80"]]
    print("Palette transparency, removal, valid and invalid moves and cross-file cel colors passed")


def linked_guards(edit):
    for fields in [dict(x=1), dict(dy=1), dict(opacity=0), dict(data="shared"),
                   dict(color="#ff0000"), dict(properties={"x":1})]:
        fails("linked outside",edit,"edit_cels","update",layer=1,frame=2,**fields)
    fails("linked outside",edit,"edit_metadata","properties",action="set",target="cel",
          layer=1,frame=2,values={"key":42})
    fails("overwrite=true",edit,"edit_cels","copy",fromLayer=1,fromFrame=1,toFrame=2)


def indexed_checks(c, root):
    palette = ["#000000", "#ff0000", "#00ff00"]
    source = "linked.aseprite"

    def blank(file, **fields):
        c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file,
               width=4, height=4, colorMode="indexed", palette=palette, **fields))

    def edit(file, tool, kind, /, **fields):
        return c.call(tool, backend="batch", sprite=file, operation=dict(kind=kind, **fields))

    def sample(file, **fields):
        return edit(file, "inspect_sprite", "pixels", format="hex", rect=bounds(0,0,2,1), **fields)["rows"][0]

    blank(source)
    edit(source, "draw", "pixels", pixels=[dict(x=0,y=0,color=1)])
    edit(source, "export_assets", "image", file="red.png")
    for file in ("red1.png", "red2.png"):
        (root / file).write_bytes(b"keep")
    png = (root / "red.png").read_bytes()
    (root / "alias-dir").mkdir()
    for ref in ("red.png", "./red.png", "alias-dir/../red.png"):
        fails("requires one file", edit, ref, "edit_frames", "add", count=1)
        assert (root / "red.png").read_bytes() == png
        assert all((root / f"red{i}.png").read_bytes() == b"keep" for i in (1,2))
    (root / "ordinary.png").write_bytes(png)
    edit("./ordinary.png", "draw", "pixels", pixels=[dict(x=1,y=0,color=1)])
    assert sample("ordinary.png") == ["#ff0000ff"]*2
    before = (root / source).read_bytes()
    for value in [-1, 3, 257, 1.5, {"index": 3}]:
        fails("valid palette index", edit, source, "draw", "pixels", pixels=[dict(x=0,y=0,color=value)])
    for fields in [dict(), dict(fromLayer=1,fromFrame=1,toLayer=1,toFrame=1)]:
        fails("same cel", edit, source, "edit_cels", "copy", **fields)
    ramp = dict(action="ramp", steps=2, fromColor=palette[1], toColor=palette[2])
    fails("out of range", edit, source, "edit_palette", "entries", at=6, **ramp)
    assert (root / source).read_bytes() == before
    edit(source, "edit_layers", "update", layer=1, continuous=True)
    edit(source, "edit_frames", "add", count=1)
    result = edit(source, "edit_palette", "entries", action="reverse", **{"from":1,"to":2})
    assert result["remappedPixels"] == 1
    cels = edit(source, "inspect_sprite", "cels")
    assert len(cels) == 2 and cels[0]["imageId"] == cels[1]["imageId"]
    before = (root / source).read_bytes()
    linked_guards(lambda *args, **fields: edit(source,*args,**fields))
    fails("linked outside", edit, source, "edit_colors", "replace", frame=2, **{"from":2,"to":1})
    fails("linked outside", edit, source, "remove_content", "clear_pixels", frame=1)
    fails("linked outside", edit, source, "draw", "pixels", frame=1, pixels=[dict(x=0,y=0,color=1)])
    fails("still in use", edit, source, "edit_palette", "set", size=2)
    fails("still in use", edit, source, "edit_palette", "entries", action="remove", indices=[1], remapPixels=False)
    fails("256 colors", edit, source, "edit_palette", "set", start=255, colors=palette[:2])
    assert (root / source).read_bytes() == before
    expected = ["#ff0000ff", None]
    for frame in (1,2):
        assert sample(source, frame=frame) == expected
        assert sample(source, layer=1, frame=frame) == [2,None]
    assert edit(source, "edit_palette", "entries", at=3, **ramp)["size"] == 5
    blank("bg.aseprite", background=0, backgroundLayer=True)
    assert sample("bg.aseprite", layer=1) == [0,0]
    assert sample("bg.aseprite") == ["#000000ff"]*2
    for src,dst in [(0,1),(1,0)]:
        result = edit("bg.aseprite","edit_colors","remap",layer=1,mapping=[{"from":src,"to":dst}])
        assert result["changedPixels"] == 16 and sample("bg.aseprite", layer=1) == [dst,dst]
    fails("Transparent source", edit, source, "edit_colors", "remap", layer=1, mapping=[{"from":0,"to":1}])
    edit(source,"edit_colors","replace", frames=[1,2], **{"from":2,"to":1})
    assert all(sample(source, frame=n)[0] == "#00ff00ff" for n in (1,2))
    edit(source,"edit_cels","links",layer=1,action="unlink",frames=[1,2])
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file="rgb.aseprite", width=4,height=4))
    for file in [source,"rgb.aseprite"]:
        edit(file, "draw", "image", file="red.png", mode="replace", frame=1)
        assert sample(file, frame=1) == expected
        for opacity in [128,128,255]:
            edit(file,"draw","image",file="red.png",mode="replace",frame=1,opacity=opacity)
            assert sample(file,frame=1)[0] == f"#ff0000{opacity:02x}"
    edit(source, "edit_layers", "add", name="imported", image="red.png")
    assert sample(source, layer="imported", frame=1) == [2,None]
    assert sample(source, frame=2)[0] == "#00ff00ff"
    blank("mixed.aseprite")
    edit("mixed.aseprite","draw","pixels",pixels=[dict(x=0,y=0,color=1),dict(x=3,y=0,color=2)])
    edit("mixed.aseprite","export_assets","image",file="mixed.png")
    blank("crop.aseprite")
    edit("crop.aseprite","edit_palette","set",size=2)
    edit("crop.aseprite","draw","image",file="mixed.png",sourceRect=bounds(0,0),mode="replace")
    assert sample("crop.aseprite") == expected
    fails("palette lacks", edit, "crop.aseprite","draw","image",file="mixed.png",sourceRect=bounds(3,0))
    print("Single-file writeback, indexed imports, linked palette remap, background and index checks passed")


def tile_checks(c, root):
    path = root / "tiles.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=str(path), width=16, height=16, frames=2))

    def edit(tool, kind, **fields):
        return c.call(tool, backend="batch", sprite=str(path), operation=dict(kind=kind, **fields))

    edit("edit_layers", "add", type="tilemap", name="map", tileSize=dict(width=8,height=8))
    edit("edit_tiles", "tileset", action="add_tile", tileset=1)
    chars = [chr(65+i) for i in range(64)]
    colors = {ch:f"#{i:02x}0101" for i,ch in enumerate(chars)}
    edit("edit_tiles", "tileset", action="set_tile", tileset=1, index=1, legend=colors,
         rows=["".join(chars[i:i+8]) for i in range(0,64,8)])
    result = edit("inspect_tiles", "tileset", action="get_tile", tileset=1, index=1)
    assert len(result["rows"]) == 8 and all(len(row) == 8 for row in result["rows"])
    assert [result["legend"][ch] for row in result["rows"] for ch in row] == [v+"ff" for v in colors.values()]
    before = path.read_bytes()
    for fields in [dict(rows=[[1,2]]),dict(rows=[[-2]]),dict(cells=[dict(col=0,row=0,tile=99)])]:
        fails("Tile index", edit, "edit_tiles", "tilemap", layer="map", action="set", frame=2, **fields)
    assert path.read_bytes() == before
    edit("edit_tiles", "tilemap", layer="map", action="set", frame=1, rows=[[1]])
    edit("edit_layers", "add", type="tilemap", name="map2", tileSize=dict(width=8,height=8))
    for i in (1,2):
        edit("edit_tiles","tileset",tileset=i,action="update",name="shared")
    before = path.read_bytes()
    fails("ambiguous", edit, "edit_tiles","tileset",action="add_tile",tileset="shared")
    fails("same tileset", edit, "edit_cels","copy",fromLayer="map",fromFrame=1,toLayer="map2",toFrame=1)
    fails("same tileset", edit, "edit_layers","update",layer="map",tileset=2)
    assert path.read_bytes() == before
    edit("edit_layers","update",layer="map2",tileset=1)
    edit("edit_cels","copy",fromLayer="map",fromFrame=1,toLayer="map2",toFrame=1)
    assert edit("inspect_tiles","tilemap",layer="map2",frame=1,action="get")["rows"][0][0] == 1
    edit("edit_layers", "update", layer="map", editable=False)
    fails("locked", edit, "edit_tiles", "tileset", action="delete_tile", tileset=1, index=1)
    before = path.read_bytes()
    fails("map, map2",edit,"edit_tiles","tileset",action="delete",tileset=1)
    fails("locked",edit,"edit_metadata","properties",action="set",target="tileset",tileset=1,values={"x":1})
    assert path.read_bytes() == before
    assert edit("inspect_tiles","tilemap",layer="map2",frame=1,action="get")["rows"][0][0] == 1
    print("Tile indices, locked tileset and lossless tile legends passed")


def edit_guard_checks(c, root):
    path = root / "guards.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=path.name,
        width=8, height=8, frames=4, layerName="ink", background="#ffaa00"))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=path.name, **args)

    def stamp():
        return path.stat().st_mtime_ns, path.read_bytes()

    def pixel(frame):
        return edit("inspect_sprite", operation=dict(kind="pixels", frame=frame,
            rect=bounds(0,0), format="hex"))["rows"][0][0]

    before = stamp()
    measure = dict(text="X", font="builtin", measureOnly=True)
    assert edit("draw", operation=dict(kind="text", **measure))["width"] == 5
    edit("apply_batch", operations=[op("draw.text", **measure), op("inspect_metadata.events", action="list")])
    assert stamp() == before
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file="ink.png",
        width=4, height=4, background="#ff0000"))
    edit("draw", operation=dict(kind="image", frame=2, file="ink.png", opacity=0))
    edit("draw", operation=dict(kind="text", frame=3, text="X", font="builtin", color="#ff0000", opacity=0))
    assert pixel(2) is None and pixel(3) is None
    assert not edit("inspect_sprite", operation=dict(kind="cels", frames=[2,3]))
    edit("draw", operation=dict(kind="image", frame=4, file="ink.png", opacity=128))
    assert pixel(4) == "#ff000080"
    edit("edit_layers", operation=dict(kind="add", name="upper"))
    edit("draw", operation=dict(kind="pixels", layer="upper", pixels=[dict(x=0,y=0,color="#111111")]))
    edit("edit_layers", operation=dict(kind="update", layer="ink", editable=False))
    locked = stamp()
    for mode in ["down","flatten","visible"]:
        fails("locked", edit, "remove_content", operation=dict(kind="merge_layers", layer="upper", mode=mode))
    assert stamp() == locked
    edit("edit_layers", operation=dict(kind="update", layer="ink", editable=True))
    assert edit("remove_content", operation=dict(kind="merge_layers", layer="upper", mode="down"))["layers"] == ["ink"]
    edit("edit_layers", operation=dict(kind="add", type="group", name="group"))
    edit("edit_layers", operation=dict(kind="add", name="locked", parent="group", editable=False))
    fails("locked", edit, "remove_content", operation=dict(kind="merge_layers", layer="group", mode="down"))
    locked = stamp()
    fails("locked", edit, "remove_content", operation=dict(kind="layer", layer="group"))
    assert stamp() == locked
    names = "edit_tags_and_slices"
    for i in (1,3):
        edit(names, operation={"kind":"add_tag", "name":"dup", "from":i, "to":i})
        edit(names, operation=dict(kind="add_slice", name="dup", bounds=bounds(i,i)))
    edit(names, operation={"kind":"add_tag", "name":"solo", "from":1, "to":1})
    before = stamp()
    fails("ambiguous", edit, "remove_content", operation=dict(kind="frames", tag="dup"))
    fails("ambiguous", edit, names, operation=dict(kind="delete_tag", tag="dup"))
    fails("ambiguous", edit, names, operation=dict(kind="delete_slice", slice="dup"))
    out = root / "guarded-slice.png"
    out.write_bytes(b"keep")
    for ref, message in [("dup","ambiguous"), ("missing","No slice")]:
        fails(message, edit, "export_assets", operation=dict(kind="image", file=str(out), slice=ref))
        assert out.read_bytes() == b"keep"
    fails("starts after", edit, names, operation={"kind":"add_tag","name":"bad","from":3,"to":1})
    fails("starts after", edit, names, operation={"kind":"update_tag","tag":"solo","name":"bad","from":4})
    assert stamp() == before
    for first,last in [(3,4),(1,2)]:
        tag = edit(names, operation={"kind":"update_tag","tag":"solo","from":first,"to":last})
        assert (tag["from"],tag["to"]) == (first,last)
    edit(names, operation=dict(kind="delete_slice", slice=1))
    assert len(edit("inspect_sprite", operation=dict(kind="info"))["slices"]) == 1
    print("Measurement, opacity, merge locks, ambiguous names and tag ranges passed")


def integrity_checks(c, root, binary):
    def blank(file, size=8, frames=1):
        return c.call("create_sprite", backend="batch", operation=dict(kind="blank",
            file=file, width=size, height=size, frames=frames, background="#ffaa00"))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite="target.aseprite", **args)

    def probe(code):
        return edit("run_lua", code=code, mutates=False, save=False)

    def stamp(file):
        path = root / file
        return path.stat().st_mtime_ns, path.read_bytes()

    blank("source.aseprite")
    blank("target.aseprite", frames=3)
    original = stamp("source.aseprite")
    edit("edit_cels", operation=dict(kind="copy", fromSprite="source.aseprite",
         fromFrame=1, fromLayer=1, toFrame=2, toLayer=1))
    assert stamp("source.aseprite") == original
    assert probe("return #sprite.cels") == 2
    before = stamp("target.aseprite")
    edit("apply_batch", operations=[op("inspect_metadata.anchors", action="list"),
                                    op("inspect_metadata.events", action="list")])
    assert stamp("target.aseprite") == before

    # A metadata rename is a writeback in Batch, including through aliases.
    fails("overwrite=true", edit, "edit_metadata",
          operation=dict(kind="sprite", filename="source.aseprite", data="rejected"))
    assert stamp("source.aseprite") == original
    edit("edit_metadata", operation=dict(kind="sprite", filename="renamed.aseprite", data="fresh"))
    assert c.call("inspect_sprite", backend="batch", sprite="renamed.aseprite",
                  operation=dict(kind="info"))["data"] == "fresh"
    assert stamp("target.aseprite") == before

    (root / "blocked").write_text("file, not directory")
    fails("output directory", blank, "blocked/out.aseprite")
    fails("output directory", edit, "save_sprite", copy=True, file="blocked/out.aseprite")
    fails("output directory", edit, "edit_metadata", operation=dict(kind="sprite", filename="blocked/out.aseprite"))
    for operation in [dict(kind="palette", file="blocked/pal.gpl"),
                      dict(kind="image", file="blocked/image.png"),
                      dict(kind="sheet", textureFilename="no-partial.png", dataFilename="blocked/data.json")]:
        fails("output directory", edit, "export_assets", operation=operation)
    assert not (root / "no-partial.png").exists()
    assert stamp("target.aseprite") == before

    # A previous sequence, including an exact base name, must not appear in files.
    for stale in ("seq.png", "seq99.png"):
        (root / stale).write_bytes(b"old")
    result = edit("export_assets", operation=dict(kind="image", file="seq.png"))
    assert sorted(Path(f).name for f in result["files"]) == ["seq1.png", "seq2.png", "seq3.png"]
    assert (root / "seq99.png").read_bytes() == b"old"
    assert (root / "seq.png").read_bytes() == b"old"
    result = edit("export_assets", operation=dict(kind="image", file="out.png",
        filenameFormat="{path}/parts/{title}-frame{frame}.{extension}"))
    assert result["files"] == [str(root / "parts" / f"out-frame{i}.png") for i in range(3)]
    fails("Save failed", edit, "export_assets", operation=dict(kind="image",file="image.badtype"))

    edit("run_lua", code="""
        local c=sprite.layers[1]:cel(1)
        c.data="note"; c.properties.check="ok"; c.zIndex=2
        c.color=Color{r=23,g=42,b=53}; c.opacity=188
        sprite.frames[1].duration=0.12
        return true""")
    edit("edit_animation_tracks", operation=dict(kind="events", action="set", name="foot",
         events=[dict(frame=1),dict(frame=3)]))
    def event_frames():
        return [v["frame"] for v in edit("inspect_metadata", operation=dict(kind="events", action="list"))["events"]]
    assert edit("edit_frames", operation=dict(kind="add", at=4, copyFrom=1, durationMs=290))["created"] == [4]
    assert event_frames() == [1,3,4]
    assert edit("inspect_sprite", operation=dict(kind="info"))["frameDurationsMs"] == [120,100,100,290]
    assert edit("edit_frames", operation=dict(kind="add", copyFrom=1))["created"] == [5]
    assert event_frames() == [1,3,4,5]
    edit("edit_frames", operation=dict(kind="move", **{"from":1,"to":3}))
    assert probe("""local c=sprite.layers[1]:cel(3)
        return {c.data,c.properties.check,c.zIndex,c.color.red,c.opacity,c.frame.duration}""") == [
            "note","ok",2,23,188,0.12]
    assert event_frames() == [2,3,4,5]
    assert edit("edit_frames", operation=dict(kind="add", at=1, copyFrom=3, count=2))["created"] == [1,2]
    assert event_frames() == [1,2,4,5,6,7]
    assert edit("inspect_sprite", operation=dict(kind="info"))["frameDurationsMs"][:2] == [120,120]
    fails("out of range", edit, "edit_frames", operation=dict(kind="add", at=99))

    blank("large.aseprite", size=520, frames=64)
    def png(**args):
        res = c.rpc("tools/call", dict(name="preview", arguments=dict(backend="batch",
            sprite="large.aseprite", operation=dict(kind="png", maxSize=64, **args))))
        data = base64.b64decode(res["content"][0]["data"])
        return struct.unpack(">II", data[16:24])
    assert png(frame=1) == (64,64)
    fails("16 megapixels", c.call, "preview", backend="batch", sprite="large.aseprite",
          operation=dict(kind="png", frames="all"))
    assert png(frames="all", crop=bounds(3, 2, 64, 32)) == (64,32)

    # Hold process A between read and write while process B tries to edit.
    with session(binary, root, False) as other, ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(edit, "run_lua", code="""
            local ready=assert(io.open("ready","w")); ready:close()
            local start=os.time()
            while not app.fs.isFile("release") do
              if os.time()-start>10 then error("test timed out") end
            end
            sprite.layers[1].name="first"
            return true""")
        try:
            for _ in range(200):
                if (root / "ready").is_file() or job.done():
                    break
                time.sleep(.025)
            assert (root / "ready").is_file()
            other.call("apply_batch", backend="batch", sprite="source.aseprite",
                       operations=[op("inspect_metadata.events",action="list")])
            assert stamp("source.aseprite") == original
            fails("busy", other.call, "edit_layers", backend="batch", sprite="target.aseprite",
                  operation=dict(kind="add", name="second"))
        finally:
            (root / "release").touch()
        assert job.result()
        other.call("edit_layers", backend="batch", sprite="target.aseprite",
                   operation=dict(kind="add", name="second"))
        assert probe("return {sprite.layers[1].name,sprite.layers[2].name}") == ["first","second"]
    print("Save, copy, query, sequence, frame, preview and concurrent-writer checks passed")


def feature_checks(c, root):
    file = "features.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file, width=8, height=8, layerName="ink", frames=4))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    def markers():
        return [(p["frame"], p["x"]) for p in edit("inspect_metadata", operation=dict(kind="anchors", action="list", name="foot"))["points"]]

    pixels = [dict(x=x, y=2, color="#0080ff") for x in (1, 2)]
    steps = [op("draw.pixels", frame=1, pixels=pixels),
             op("draw.pixels", frame=2, pixels=[dict(x=x, y=2, color="#ffffff") for x in (2, 3)]),
             op("edit_frames.set_duration", frame=2, durationMs=223),
             op("edit_tags_and_slices.add_tag", name="stride", aniDir="ping_pong", **{"from": 1, "to": 3}),
             op("edit_animation_tracks.anchors", action="set", name="foot",
                points=[dict(frame=n, x=n, y=4) for n in (1, 2)]),
             op("inspect_metadata.anchors", action="list", name="foot"),
             op("inspect_metadata.events", action="list")]
    result = edit("apply_batch", operations=steps)["steps"]
    assert [step["tool"] for step in result] == [step["tool"] for step in steps]
    assert [p["frame"] for p in result[-2]["result"]["points"]] == [1, 2]
    assert result[-1]["result"]["events"] == []
    assert markers() == [(1, 1), (2, 2)]
    before = (root / file).read_bytes()
    m = edit("analyze_frames", operation=dict(kind="stats"))
    assert m["visiblePixels"] == 2 and m["bounds"] == bounds(1, 2, 2, 1)
    assert m["centroid"] == xy(1.5, 2) and m["perimeter"] == 6
    assert m["topColors"] == [{"rgba": "#0080ffff", "count": 2}]
    d = edit("analyze_frames", operation=dict(kind="compare", **{"from": 1, "to": 2}, scale=3))
    assert d["added"] == d["removed"] == d["recolored"] == 1
    assert d["changedPixels"] == 3 and d["centroidShift"] == xy(1, 0)
    issues = edit("analyze_frames", operation=dict(kind="validate", anchor="foot", maxDurationMs=200))["issues"]
    assert {i["kind"] for i in issues} == {"duplicate", "large_change", "empty", "duration",
                                          "missing_anchor", "anchor_drift"}, issues
    assert any(i.get("loop") and i["frame"] == 1 and i["previous"] == 4 for i in issues)
    assert not edit("analyze_frames", operation=dict(kind="validate",
                   frames=[1, 2], loop=False, maxChangeRatio=1, anchor="foot", maxAnchorDrift=1))["issues"]
    g = edit("export_assets", operation=dict(kind="gif", tag="stride", scale=2, file="stride.gif"))
    assert g["frames"] == [1, 2, 3, 2] and g["durationsMs"] == [100, 223, 100, 223]
    assert g["encodedDurationsMs"] == [100, 220, 100, 230] and g["width"] == 16
    saved = (root / "stride.gif").read_bytes()
    fails("file exists", edit, "export_assets", operation=dict(kind="gif", frames=[1], file="stride.gif"))
    assert saved == (root / "stride.gif").read_bytes()
    fails("Choose frames or tag", edit, "preview", operation=dict(kind="gif", frames=[1], tag="stride"))
    fails("Duplicate frame", edit, "edit_animation_tracks", operation=dict(kind="anchors", action="set", name="foot", points=[dict(frame=1, x=2, y=3)] * 2))
    fails("Step 2", edit, "apply_batch", operations=[steps[1], op("edit_layers.update", layer="absent", name="new")])
    fails("step 2", edit, "apply_batch", operations=[steps[1], op("edit_layers.add", name="x", save=True)])
    fails("step 2", edit, "apply_batch", operations=[steps[1], op("draw.pixels", pixels=[[0, 0, "#ffffff"]])])
    edit("apply_batch", operations=[op("edit_layers.add", name="transient")], save=False)
    assert before == (root / file).read_bytes()
    edit("edit_animation_tracks", operation=dict(kind="anchors", action="set", name="foot", points=[dict(frame=1, x=7, y=1)]))
    assert markers() == [(1, 7), (2, 2)]
    edit("edit_frames", operation=dict(kind="add", at=2, empty=True))
    assert markers() == [(1, 7), (3, 2)]
    edit("edit_frames", operation=dict(kind="move", **{"from": 3, "to": 2}))
    assert markers() == [(1, 7), (2, 2)]
    edit("remove_content", operation=dict(kind="frames", frame=1))
    assert markers() == [(1, 2)]
    edit("edit_frames", operation=dict(kind="add", at=2, copyFrom=1))
    assert markers() == [(1, 2), (2, 2)]
    edit("edit_animation_tracks", operation=dict(kind="anchors", action="delete", name="foot", frames=[2]))
    assert markers() == [(1, 2)]
    assert edit("analyze_frames", operation=dict(kind="stats", frame=1))["bounds"] == bounds(2, 2, 2, 1)
    edit("edit_cels", operation=dict(kind="update", layer="ink", frame=1, dx=-3))
    assert edit("analyze_frames", operation=dict(kind="stats", frame=1))["bounds"] == bounds(0, 2)
    kinds = {i["kind"] for i in edit("analyze_frames", operation=dict(kind="validate", frames=[1]))["issues"]}
    assert {"isolated_pixels", "cel_outside_canvas"} <= kinds, kinds


def live_features(edit):
    first = op("edit_layers.add", name="QA-overlay")
    ops = [first, op("draw.pixels", layer="QA-overlay", frame=1, pixels=[dict(x=0, y=0, color="#ffaa11")]),
           op("edit_animation_tracks.anchors", name="hand", action="set", points=[dict(frame=1, x=2, y=3)])]

    def check(changed):
        assert len(edit("inspect_sprite", operation=dict(kind="info"))["layers"]) == 1 + changed
        assert len(edit("inspect_metadata", operation=dict(kind="anchors", action="list"))["points"]) == changed
        assert edit("analyze_frames", operation=dict(kind="stats", frame=1))["visiblePixels"] == 1 + changed

    edit("apply_batch", operations=ops)
    check(True)
    edit("undo_redo", action="undo")
    check(False)
    edit("undo_redo", action="redo")
    check(True)
    assert edit("analyze_frames", operation=dict(kind="compare", **{"from": 1, "to": 2}))["removed"] == 1
    assert edit("preview", operation=dict(kind="gif", frames=[2, 1]))["frames"] == [2, 1]
    assert edit("analyze_frames", operation=dict(kind="validate", anchor="hand"))["frameCount"] == 2
    edit("undo_redo", action="undo")
    fails("Step 4", edit, "apply_batch", operations=ops + [op("edit_layers.update", layer="missing", name="x")])
    check(False)


def production_checks(c, root):
    file = "motion.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file, width=12, height=10, frames=3, layerName="ink"))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    red, blue = "#ff3300", "#0077cc"
    keys = {"from": 1, "to": 3}
    steps = [op("draw.pixels", frame=n, pixels=[dict(x=x, y=3, color=red) for x in range(start, start+3)])
             for n, start in [(1, 1), (3, 7)]]
    steps.extend([op("edit_cels.update", frame=3, opacity=55), op("edit_frames.set_duration", frame=2, durationMs=180),
                  op("edit_tags_and_slices.add_tag", name="right", aniDir="reverse", **keys),
                  op("edit_animation_tracks.anchors", name="hand", action="set", points=[dict(frame=1, x=2, y=4)])])
    edit("apply_batch", operations=steps)
    path = root / "key.aseprite"
    edit("manage_snapshots", action="create", file=path.name)
    before = path.read_bytes()
    fails("file already exists", edit, "manage_snapshots", action="create", file=path.name)
    assert not edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file=path.name))["changedFrames"]
    assert edit("edit_animation", operation=dict(kind="tween", degrees=180, **keys))["frames"] == [2]
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["bounds"] == bounds(5, 2, 1, 3)
    assert edit("inspect_sprite", operation=dict(kind="cels", frame=2))[0]["opacity"] == 155
    fails("already has a cel", edit, "edit_animation", operation=dict(kind="tween", **keys))
    assert edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file=path.name))["changedFrames"] == [2]
    assert edit("edit_animation", operation=dict(kind="mirror", tag="right", newTag="left"))["frames"] == [4, 5, 6]
    info = edit("inspect_sprite", operation=dict(kind="info"))
    assert [(t["name"], t["from"], t["to"], t["aniDir"]) for t in info["tags"]] == [
        ("right", 1, 3, "reverse"), ("left", 4, 6, "reverse")]
    assert info["frameDurationsMs"] == [100, 180, 100] * 2
    assert edit("analyze_frames", operation=dict(kind="stats", frame=4))["bounds"] == bounds(8, 3, 3, 1)
    assert edit("inspect_metadata", operation=dict(kind="anchors", action="list"))["points"][1] == dict(name="hand", frame=4, x=9, y=4)
    edit("edit_animation", operation=dict(kind="mirror", tag="left", axis="vertical"))
    assert edit("inspect_metadata", operation=dict(kind="anchors", action="list"))["points"][1]["y"] == 5
    assert edit("analyze_frames", operation=dict(kind="stats", frame=4))["bounds"] == bounds(8, 6, 3, 1)
    diff = edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file=path.name))
    assert diff["tagsChanged"] and diff["anchorsChanged"] and diff["timingChanges"] == [4, 5, 6]
    fails("file already exists", c.call, "manage_snapshots", backend="batch", action="restore", file=path.name, out=file)
    c.call("manage_snapshots", backend="batch", action="restore", file=path.name, out="restored.aseprite")
    assert (root / "restored.aseprite").read_bytes() == before == path.read_bytes()
    assert c.call("inspect_sprite", backend="batch", sprite="restored.aseprite", operation=dict(kind="info"))["frames"] == 3
    assert edit("edit_colors", operation=dict(kind="outline", color=blue, frames=[1], sourceColor=red))["changedPixels"] == 8
    palette = edit("analyze_frames", operation=dict(kind="palette", frame=1))
    assert palette["colors"] == [blue+"ff", red+"ff"] and palette["swatches"][0]["count"] == 8
    swap = [{"from": red, "to": blue}, {"from": blue, "to": red}]
    assert edit("edit_colors", operation=dict(kind="remap", frames=[1], mapping=swap))["changedPixels"] == 11
    assert edit("analyze_frames", operation=dict(kind="palette", limit=1))["colors"] == [red+"ff"]
    assert edit("edit_colors", operation=dict(kind="outline",
               frames=[1], mode="inner", color="#ffffff", sourceColor=red, connectivity=8))["changedPixels"] == 8
    move = dict(frame=1, rect=bounds(0, 2, 5, 3), degrees=90, dx=3, dy=1)
    assert edit("edit_selection", operation=dict(kind="transform", **move))["bounds"] == bounds(4, 2, 3, 5)
    assert edit("analyze_frames", operation=dict(kind="stats", frame=1))["visiblePixels"] == 11
    assert edit("edit_selection", operation=dict(kind="transform", frame=1, rect=bounds(4, 2, 3, 5), scaleX=2, scaleY=1, shearX=0.5))["writtenPixels"] == 22
    assert c.call("preview_scene", backend="batch", width=32, height=16,
                  items=[dict(sprite=file, x=0, y=1), dict(sprite=path.name, x=14, y=1)])["items"] == 2
    original = (root / file).read_bytes()
    fails("Step 2", edit, "apply_batch", operations=[
        op("edit_colors.remap", mapping=swap), op("edit_animation.mirror", tag="right", newTag="left")])
    fails("Duplicate source", edit, "edit_colors", operation=dict(kind="remap", mapping=swap[:1]*2))
    fails("No visible", edit, "edit_selection", operation=dict(kind="transform", rect=bounds(0, 0, 12, 10), dx=20))
    assert (root / file).read_bytes() == original
    file = "indexed.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file, width=8, height=8, layerName="ink", colorMode="indexed"))
    edit("edit_palette", operation=dict(kind="set", colors=["#000000", red, blue], replace=True))
    edit("draw", operation=dict(kind="pixels", pixels=[dict(x=2, y=2, color=1)]))
    assert edit("edit_colors", operation=dict(kind="remap", mapping=[{"from": 1, "to": 2}]))["changedPixels"] == 1
    assert edit("edit_colors", operation=dict(kind="outline", color=1, sourceColor=2, connectivity=8))["changedPixels"] == 8
    assert edit("inspect_sprite", operation=dict(kind="pixels", layer="ink", rect=bounds(1, 2, 3), format="hex"))["rows"] == [[1, 2, 1]]


def live_production(live, edit, sid, baseline):
    fails("linked outside", edit, "edit_animation", operation=dict(kind="mirror", frames=[1]))
    edit("edit_cels", operation=dict(kind="links", layer="QA-ink", frames=[1, 2], action="unlink"))
    edit("edit_frames", operation=dict(kind="add", at=2, empty=True))
    edit("edit_cels", operation=dict(kind="update", frame=3, dx=6))
    edit("manage_snapshots", action="create", file="live.aseprite")
    assert not edit("inspect_sprite", operation=dict(kind="info"))["hasFile"]
    assert edit("edit_animation", operation=dict(kind="tween", **{"from": 1, "to": 3}))["frames"] == [2]
    assert edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file="live.aseprite"))["changedFrames"] == [2]
    assert edit("analyze_frames", operation=dict(kind="palette", frame=2))["colors"] == ["#779911ff"]
    edit("set_selection", action="rect", rect=bounds(5, 3))
    edit("edit_selection", operation=dict(kind="transform", layer="QA-ink", frame=2, dx=1))
    assert edit("inspect_sprite", operation=dict(kind="selection", action="get"))["bounds"] == bounds(6, 3)
    edit("set_selection", action="none")
    edit("edit_animation", operation=dict(kind="mirror", frames=[2]))
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["bounds"] == bounds(9, 3)
    mapping = [{"from": "#779911", "to": "#123456"}]
    assert edit("edit_colors", operation=dict(kind="remap", frames=[2], mapping=mapping))["changedPixels"] == 1
    assert edit("edit_colors", operation=dict(kind="outline", frames=[2], color="#111111"))["changedPixels"] == 4
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["visiblePixels"] == 5
    edit("undo_redo", action="undo")
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["visiblePixels"] == 1
    edit("apply_batch", operations=[op("edit_animation.mirror", frames=[2]),
        op("edit_colors.outline", color="#222222", frames=[2])])
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["visiblePixels"] == 5
    edit("undo_redo", action="undo")
    assert edit("analyze_frames", operation=dict(kind="stats", frame=2))["bounds"] == bounds(9, 3)
    items = [dict(sprite=sid, frame=2, x=0, y=0), dict(sprite="live.aseprite", frame=1, x=4, y=0)]
    assert live("preview_scene", width=32, height=16, items=items)["items"] == 2
    items[-1]["frame"] = 99
    fails("out of range", live, "preview_scene", width=32, height=16, items=items)
    assert test_documents(live("inspect_editor", operation=dict(kind="sprites")), baseline) == [sid]
    assert not edit("inspect_sprite", operation=dict(kind="info"))["hasFile"]


def unreal_checks(c, root):
    file = "events.aseprite"
    c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=file, width=8, height=6, frames=4, layerName="ink"))

    def edit(tool, /, **args):
        return c.call(tool, backend="batch", sprite=file, **args)

    def events(**args):
        tool = "inspect_metadata" if args["action"] == "list" else "edit_animation_tracks"
        return edit(tool, operation=dict(kind="events", **args))["events"]

    def steps():
        return [v["frame"] for v in events(action="list", name="step")]

    edit("apply_batch", operations=[
        op("draw.pixels", frame=2, pixels=[dict(x=3,y=2,color="#ffeecc")]),
        op("edit_tags_and_slices.add_tag", name="walk", aniDir="ping_pong_reverse", **{"from":2,"to":4}),
        op("edit_frames.set_duration", frame=3, durationMs=123),
        op("edit_animation_tracks.anchors", action="set", name="foot", points=[dict(frame=i,x=i,y=4) for i in (2,3,4)]),
        op("edit_animation_tracks.events", action="set", name="step", events=[dict(frame=1),dict(frame=3,payload="左")])])
    assert steps() == [1, 3]
    edit("manage_snapshots", action="create", file="before.aseprite")
    events(action="set", name="hit", events=[dict(frame=3,payload="weapon")])
    assert edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file="before.aseprite"))["eventsChanged"]
    events(action="set", name="step", events=[dict(frame=3,payload="右")])
    assert steps() == [1, 3]
    assert events(action="list")[-1] == dict(name="step", frame=3, payload="右")
    original = (root / file).read_bytes()
    fails("Missing event", events, action="delete", name="step", frames=[1, 2])
    fails("Duplicate frame", events, action="set", name="step", events=[dict(frame=2)]*2)
    fails("out of range", events, action="set", name="step", events=[dict(frame=9)])
    fails("Step 2", edit, "apply_batch", operations=[
        op("edit_animation_tracks.events", action="set", name="blink", events=[dict(frame=1)]),
        op("edit_animation_tracks.events", action="delete", name="unknown", frames=[1])])
    edit("edit_animation_tracks", save=False,
         operation=dict(kind="events", action="delete", name="step", frames=[1]))
    fails("missing pivot anchor", edit, "export_paper2d", pivotAnchor="foot", file="missing.png")
    fails("choose pivot", edit, "export_paper2d", pivotAnchor="foot", pivot=xy(1,1), file="missing.png")
    assert not (root / "missing.png").exists() and not (root / "missing.paper2dsprites").exists()
    result = edit("export_paper2d", file="walk.png", columns=2, tag="walk", pivotAnchor="foot")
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
    fails("file already exists", edit, "export_paper2d", file="walk.png")
    (root / "reserved.paper2dsprites").write_text("keep")
    fails("file already exists", edit, "export_paper2d", file="reserved.png")
    assert (root / "reserved.paper2dsprites").read_text() == "keep" and not (root / "reserved.png").exists()
    assert (root / file).read_bytes() == original
    edit("edit_animation", operation=dict(kind="mirror", tag="walk", newTag="back"))
    assert steps() == [1, 3, 6] and events(action="list",name="step")[-1]["payload"] == "右"
    events(action="delete", name="step", frames=[1,6])
    edit("edit_frames", operation=dict(kind="add", at=1, empty=True))
    assert steps() == [4]
    # Moving the middle of walk (3..5) to 2 would leave a gap in that clip.
    before_move = (root / file).read_bytes()
    fails("split tag", edit, "edit_frames", operation=dict(kind="move", **{"from":4,"to":2}))
    assert (root / file).read_bytes() == before_move and steps() == [4]
    edit("edit_tags_and_slices", operation=dict(kind="update_tag", tag="walk", **{"from":2}))
    edit("edit_frames", operation=dict(kind="move", **{"from":4,"to":2}))
    assert steps() == [2]
    edit("edit_frames", operation=dict(kind="add", at=3, copyFrom=2))
    assert steps() == [2,3]
    edit("remove_content", operation=dict(kind="frames", frame=2))
    assert steps() == [2]
    edit("remove_content", operation=dict(kind="frames", frame=2))
    assert events(action="list", name="step") == []


def live_events(edit, root):
    marker = op("edit_animation_tracks.events", action="set", name="cast", events=[dict(frame=2,payload="fire")])
    edit("apply_batch", operations=[marker,op("edit_frames.set_duration",frame=2,durationMs=147)])
    assert edit("inspect_metadata", operation=dict(kind="events", action="list"))["events"] == [dict(name="cast",frame=2,payload="fire")]
    edit("undo_redo", action="undo")
    assert edit("inspect_metadata", operation=dict(kind="events", action="list"))["events"] == []
    edit("undo_redo", action="redo")
    result = edit("export_paper2d", file="live_scene.png", pivot=xy(8,14))
    doc = json.loads((root / "live_scene.paper2dsprites").read_text())
    assert result["eventCount"] == 1 and doc["frames"][1]["durationMs"] == 147
    assert doc["frames"][1]["events"] == [dict(name="cast",payload="fire")]
    assert doc["frames"][1]["pivot"] == xy(0.5,0.875)
    assert doc["clips"][0]["cells"] == [0,1,2] and not edit("inspect_sprite", operation=dict(kind="info"))["hasFile"]
    fails("Step 2", edit, "apply_batch", operations=[
        op("edit_animation_tracks.events", action="set", name="cast", events=[dict(frame=2,payload="ice")]),
        op("edit_animation_tracks.events", action="delete", name="cast", frames=[1])])
    assert edit("inspect_metadata", operation=dict(kind="events", action="list"))["events"] == [dict(name="cast",frame=2,payload="fire")]


def wait_for_editor(c, seconds=18):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        state = c.call("get_status")["live"]
        assert state["listening"], state
        if state["connected"]:
            assert state["aseprite"]["ui"]
            return True
        time.sleep(.35)
    return False


def live_edit_guards(live, root):
    folder = root.resolve() / "live-guards"
    folder.mkdir()
    original = folder / "original.aseprite"
    sid = live("create_sprite", operation=dict(kind="blank", width=4, height=4, frames=3,
        background="#ffaa00", layerName="ink"))["id"]

    def edit(tool, /, **args):
        return live(tool, sprite=sid, **args)

    def info():
        return edit("inspect_sprite", operation=dict(kind="info"))

    def pixels():
        return [edit("inspect_sprite", operation=dict(kind="pixels", format="hex", frame=f,
            rect=bounds(0,0)))["rows"][0][0] for f in (1,2)]

    def clean():
        current = info()
        assert not current["modified"] and len(current["layers"]) == 1, current
        assert [c["frame"] for c in edit("inspect_sprite", operation=dict(kind="cels"))] == [1]

    def draw(color, x=0):
        return edit("draw", operation=dict(kind="pixels", frame=2, pixels=[dict(x=x,y=0,color=color)]))

    try:
        edit("save_sprite", file=str(original))
        before = original.read_bytes()
        fails("Bad color", draw, "invalid")
        assert draw("#ff0000",8)["drawn"] == 0
        fails("only applies", edit, "edit_layers", operation=dict(kind="add", type="group",
            name="bad", image=str(folder / "missing.png")))
        fails("not a group", edit, "edit_layers", operation=dict(kind="add", name="bad", parent="ink"))
        clean()
        draw("#ff0000")
        both = ["#ffaa00ff", "#ff0000ff"]
        assert pixels() == both
        edit("undo_redo", action="undo")
        clean()
        edit("undo_redo", action="redo")
        assert pixels() == both
        move = dict(kind="update", layer=1, frame=1, toFrame=2)
        fails("overwrite=true", edit, "edit_cels", operation=dict(move, dx=1))
        fails("overwrite=true", edit, "apply_batch", operations=[
            op("edit_layers.add", name="rolled back"), op("edit_cels.update", layer=1, frame=1, toFrame=2)])
        assert len(info()["layers"]) == 1 and pixels() == both
        edit("edit_cels", operation=dict(move, overwrite=True))
        assert pixels() == [None, both[0]]
        edit("undo_redo", action="undo")
        assert pixels() == both

        # The second destination is rejected by Rust after rendering succeeds.
        (folder / "out2.png").symlink_to(original)
        fails("invalid output file", edit, "save_sprite", file=str(folder / "out.png"))
        current = info()
        assert current["modified"] and current["filename"] == str(original), current
        assert original.read_bytes() == before and not (folder / "out1.png").exists()
        assert not (folder / "out3.png").exists() and (folder / "out2.png").is_symlink()
        fails("unsaved changes", edit, "close_sprite")
        assert pixels() == both
        edit("save_sprite")
        assert not info()["modified"] and original.read_bytes() != before
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    print("Live failed saves, creation rollback, one-step drawing undo and cel overwrite protection passed")


def test_documents(docs, baseline):
    def identities(items):
        return {s["id"]: {k:v for k,v in s.items() if k != "active"} for s in items}
    expected = identities(baseline)
    assert identities(s for s in docs if s["id"] in expected) == expected
    return [s["id"] for s in docs if s["id"] not in expected]


def live_scope_checks(live, root, baseline):
    root = root.resolve() / "live-scope"
    root.mkdir()
    ids = []

    def edit(tool, /, **args):
        return live(tool, sprite=ids[0], **args)

    def check_focus():
        state = live("inspect_editor", operation=dict(kind="state"))
        assert sorted(test_documents(state["sprites"], baseline)) == sorted(ids)
        assert [s["id"] for s in state["sprites"] if s.get("active")] == [ids[-1]], state
        return state["activeLayer"], state["activeFrame"]

    try:
        ids.append(live("create_sprite", operation=dict(kind="blank", width=4, height=4,
            background="#ffaa00", layerName="ink"))["id"])
        disk = str(root / "disk.aseprite")
        edit("save_sprite", file=disk, copy=True)
        edit("edit_frames", operation=dict(kind="add", count=2, copyFrom=1))
        edit("edit_tags_and_slices", operation=dict(kind="add_tag", name="solo", **{"from":2,"to":2}))
        edit("edit_frames", operation=dict(kind="move", **{"from":2, "to":3}))
        for action, frame in [(None,3), ("undo",2), ("redo",3)]:
            if action:
                edit("undo_redo", action=action)
            tag = edit("inspect_sprite", operation=dict(kind="info"))["tags"][0]
            assert tag["from"] == tag["to"] == frame
        clear = dict(kind="clear_pixels", useSelection=True, layer="ink", frame=1)
        fails("No selection", edit, "remove_content", operation=clear)
        edit("set_selection", action="rect", rect=bounds(0,0))
        edit("remove_content", operation=clear)
        pixels = edit("inspect_sprite", operation=dict(kind="pixels", frame=1, rect=bounds(0,0,2,1), format="hex"))
        assert pixels["rows"] == [[None, "#ffaa00ff"]], pixels
        edit("set_selection", action="none")
        output_checks(edit, root)
        info = edit("inspect_sprite", operation=dict(kind="info"))
        assert info["modified"] and not info["hasFile"], info
        ids.append(live("create_sprite", operation=dict(kind="blank", width=4, height=4,
            frames=2, layerName="focus"))["id"])
        focus = check_focus()
        assert not edit("inspect_sprite", operation=dict(kind="info")).get("active")
        assert check_focus() == focus
        fails("No layer", edit, "inspect_sprite", operation=dict(kind="cels", layer="absent"))
        assert check_focus() == focus
        edit("preview", operation=dict(kind="png", frame=1))
        assert check_focus() == focus
        edit("apply_batch", operations=[op("inspect_metadata.events", action="list")])
        assert check_focus() == focus
        live("inspect_sprite", sprite=disk, operation=dict(kind="info"))
        assert check_focus() == focus
        fails("No layer", live, "inspect_sprite", sprite=disk, operation=dict(kind="cels", layer="absent"))
        assert check_focus() == focus
        target = root / "live-export.png"
        fails("requires one file", edit, "save_sprite", file=str(target))
        assert not list(root.glob("live-export*.png"))
        saved = edit("save_sprite", file=str(target), copy=True)
        assert saved["files"] == [str(root / f"live-export{i}.png") for i in (1,2,3)]
        assert all(Path(f).is_file() for f in saved["files"])
        current = edit("inspect_sprite", operation=dict(kind="info"))
        assert current["modified"] and not current["hasFile"] and current["filename"] == info["filename"]
        original = Path(disk).read_bytes()
        fails("overwrite=true", edit, "save_sprite", file=disk)
        assert original == Path(disk).read_bytes()
        assert not edit("inspect_sprite",operation=dict(kind="info"))["hasFile"]
        saved = edit("save_sprite", file=disk, overwrite=True)
        assert saved["sprite"]["filename"] == disk and not saved["sprite"]["modified"]
        before = Path(disk).read_bytes()
        for copy in (False, True):
            fails("open sprite", live, "save_sprite", sprite=ids[1], file=disk, copy=copy)
        fails("open sprite", live, "edit_metadata", sprite=ids[1], operation=dict(kind="sprite", filename=disk))
        fails("open sprite", live, "create_sprite", operation=dict(kind="blank", file=disk, width=4, height=4))
        fails("open sprite", live, "open_sprite", file=disk, oneFrame=True)
        assert Path(disk).read_bytes() == before
        assert live("inspect_sprite", sprite=disk, operation=dict(kind="info"))["id"] == ids[0]
        assert not live("inspect_sprite", sprite=ids[1], operation=dict(kind="info"))["hasFile"]
    finally:
        for sid in reversed(ids):
            live("close_sprite", sprite=sid, discardChanges=True)
    print("Live tab restoration, selected clear, tag undo and failed sequence saves passed")


def live_indexed(live, root):
    sid = live("create_sprite", operation=dict(kind="blank", width=4, height=4, colorMode="indexed",
               palette=["#000000","#ff0000","#00ff00"]))["id"]

    def edit(tool, kind, **fields):
        return live(tool, sprite=sid, operation=dict(kind=kind, **fields))

    def pixels(index):
        cels = edit("inspect_sprite", "cels")
        assert len(cels) == 2 and cels[0]["imageId"] == cels[1]["imageId"]
        for n in (1,2):
            for extra, color in [({}, "#ff0000ff"), ({"layer":1}, index)]:
                result = edit("inspect_sprite", "pixels", frame=n, format="hex", rect=bounds(0,0), **extra)
                assert result["rows"] == [[color]]
    try:
        edit("draw", "pixels", pixels=[dict(x=0,y=0,color=1)])
        file = str(root / "live-red.png")
        edit("export_assets", "image", file=file)
        edit("edit_cels", "update", layer=1, frame=1, data="retain", zIndex=2)
        before = edit("inspect_sprite", "cels")
        fails("same cel", edit, "edit_cels", "copy")
        assert edit("inspect_sprite", "cels") == before
        edit("edit_layers", "update", layer=1, continuous=True)
        edit("edit_frames", "add", count=1)
        pixels(1)
        before = edit("inspect_sprite","info")
        linked_guards(edit)
        assert edit("inspect_sprite","info") == before
        edit("edit_cels","update",layer=1,frame=2,zIndex=3)
        assert [v["zIndex"] for v in edit("inspect_sprite","cels")] == [2,3]
        assert edit("edit_palette", "entries", action="reverse", **{"from":1,"to":2})["remappedPixels"] == 1
        pixels(2)
        live("undo_redo", sprite=sid, action="undo")
        pixels(1)
        live("undo_redo", sprite=sid, action="redo")
        pixels(2)
        fails("linked outside", edit, "draw", "image", file=file, mode="replace", frame=1)
        pixels(2)
        edit("edit_cels","links",layer=1,frames=[1,2],action="unlink")
        edit("draw", "image", file=file, mode="replace", frame=1)
        for frame in [1,2]:
            assert edit("inspect_sprite","pixels",frame=frame,format="hex",rect=bounds(0,0))["rows"] == [["#ff0000ff"]]
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    print("Live cel preservation, linked remapping, indexed PNG, undo and redo passed")


def live_tiles(live, root):
    sid = live("create_sprite", operation=dict(kind="blank", width=16, height=16, frames=2))["id"]

    def tile(tool, **fields):
        return live(tool, sprite=sid, operation=dict(kind="tilemap", layer="map", frame=2, **fields))

    try:
        live("edit_layers", sprite=sid, operation=dict(kind="add", type="tilemap", name="map",
             tileSize=dict(width=8,height=8)))
        live("edit_tiles", sprite=sid, operation=dict(kind="tileset", tileset=1, action="add_tile"))
        live("save_sprite", sprite=sid, file=str(root / "live-tiles.aseprite"))
        for fragment, rows in [("outside", [[1,1,1]]), ("Tile index", [[1,99]])]:
            fails(fragment, tile, "edit_tiles", action="set", rows=rows)
        tile("edit_tiles", action="set", rows=[[None,-1]])
        assert tile("inspect_tiles", action="get")["empty"]
        assert not live("inspect_sprite", sprite=sid, operation=dict(kind="info"))["modified"]
        tile("edit_tiles", action="set", rows=[[1,None],[-1,1]])
        expected = [[1,0],[0,1]]
        assert tile("inspect_tiles", action="get")["rows"] == expected
        fails("in use by: map",live,"edit_tiles",sprite=sid,operation=dict(kind="tileset",tileset=1,action="delete"))
        fails("Tile index", tile, "edit_tiles", action="set", rows=[[0,99]])
        assert tile("inspect_tiles", action="get")["rows"] == expected
        live("undo_redo", sprite=sid, action="undo")
        assert tile("inspect_tiles", action="get")["empty"]
        assert not live("inspect_sprite", sprite=sid, operation=dict(kind="info"))["modified"]
        live("undo_redo", sprite=sid, action="redo")
        assert tile("inspect_tiles", action="get")["rows"] == expected
        live("edit_tiles",sprite=sid,operation=dict(kind="tileset",action="add",name="unused"))
        assert live("edit_tiles",sprite=sid,operation=dict(kind="tileset",action="delete",tileset=2))["deleted"]
        live("undo_redo",sprite=sid,action="undo")
        assert len(live("inspect_tiles",sprite=sid,operation=dict(kind="tileset",action="list"))) == 2
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    print("Live tile validation, atomic creation, undo and redo passed")


def live_creation_checks(live, root):
    def tabs():
        return live("inspect_editor", operation=dict(kind="sprites"))

    def create(**fields):
        return live("create_sprite", operation=fields)

    before = tabs()
    palette = ["#000000","#ffaa00"]
    fails("palette index", create, kind="blank", width=17, height=13,
          colorMode="indexed", palette=palette, background=2)
    assert tabs() == before
    fails("requires one file", create, kind="blank", width=19, height=12,
          frames=2, background="#ff0000", file=str(root/"failed-create.png"))
    assert tabs() == before and not list(root.glob("failed-create*.png"))
    sheet, sliced, other = (str(root / n) for n in ("source-sheet.png","sliced.aseprite","wrong.png"))
    sid = create(kind="blank", width=12, height=8, colorMode="indexed",
                 palette=palette, background=1, file=sheet)["id"]
    ids = [sid]
    try:
        fails("palette index", live, "edit_metadata", sprite=sid,
              operation=dict(kind="sprite",filename=other,transparentColor=2,data="invalid"))
        info = live("inspect_sprite",sprite=sid,operation=dict(kind="info"))
        assert info["filename"] == sheet and not info["modified"] and not info.get("data")
        assert live("save_sprite",sprite=sid)["files"] == [sheet] and not Path(other).exists()
        live("draw",sprite=sid,operation=dict(kind="pixels",pixels=[dict(x=0,y=0,color=0)]))
        original = Path(sheet).read_bytes()
        result = create(kind="from_sheet", file=sheet, frameWidth=4,frameHeight=4,saveAs=sliced)
        assert result["id"] != sid
        ids.append(result["id"])
        assert result["frames"] == 3 and result["width"] == 4 and result["filename"] == sliced
        info = live("inspect_sprite",sprite=sid,operation=dict(kind="info"))
        assert info["filename"] == sheet and info["modified"] and info["frames"] == 1 and info["width"] == 12
        assert Path(sheet).read_bytes() == original
        for doc, pixel in [(sid,None),(result["id"],"#ffaa00ff")]:
            assert live("inspect_sprite",sprite=doc,operation=dict(kind="pixels", frame=1,
                        format="hex",rect=bounds(0,0)))["rows"] == [[pixel]]
    finally:
        for doc in reversed(ids):
            live("close_sprite",sprite=doc,discardChanges=True)
    assert tabs() == before
    print("Live creation rollback, rename failure and independent sheet import passed")


def live_export_checks(c, live, root):
    folder = root / "live-exports"
    folder.mkdir()
    source = folder / "art.aseprite"
    sid = live("create_sprite", operation=dict(kind="blank", width=4, height=4,
               file=str(source), background="#ffaa00"))["id"]

    def export(**operation):
        return live("export_assets", sprite=sid, operation=operation)

    try:
        live("draw", sprite=sid, operation=dict(kind="pixels", pixels=[dict(x=0,y=0,color="#ff0000")]))
        live("set_selection", sprite=sid, action="rect", rect=bounds(0,0))
        export_collisions(export, source, folder, "open sprite")
        for kind, extra in [("selection", {"action":"save"}), ("palette", {})]:
            output = folder / (kind + ".png")
            export(kind=kind, file=str(output), **extra)
            assert output.read_bytes().startswith(b"\x89PNG")
        mask = folder / "mask.msk"
        export(kind="selection", action="save", file=str(mask))
        assert mask.stat().st_size > 0
        pixels = dict(kind="pixels", format="hex", rect=bounds(0,0,2,1))
        assert c.call("inspect_sprite", backend="batch", sprite=str(folder / "selection.png"),
                      operation=pixels)["rows"] == [["#ffffffff", None]]
        assert live("inspect_sprite", sprite=sid, operation=pixels)["rows"] == [["#ff0000ff","#ffaa00ff"]]
        assert live("inspect_sprite", sprite=sid, operation=dict(kind="info"))["modified"]
        source.unlink()
        fails("open sprite", live, "manage_snapshots", sprite=sid, action="create", file=str(source))
        assert not source.exists()
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    print("Live palette, mask, open document and unsaved pixel protection passed")


def live_input_checks(c, live, root):
    root = root / "live-inputs"
    root.mkdir()
    path = str(root / "source.aseprite")
    c.call("create_sprite",backend="batch",operation=dict(kind="blank",file=path,width=4,height=4,background="#00ff00"))
    sid = live("create_sprite",operation=dict(kind="blank",file=str(root / "target.aseprite"),
               width=4,height=4,background="#ffaa00"))["id"]

    def tabs():
        return live("inspect_editor",operation=dict(kind="sprites"))

    def edit(tool,kind,**fields):
        return live(tool,sprite=sid,operation=dict(kind=kind,**fields))

    def row():
        return edit("inspect_sprite","pixels",format="hex",rect=bounds(0,0,2,1))["rows"][0]

    try:
        before = edit("inspect_sprite","info")
        fails("No selection",edit,"edit_selection","modify",action="delete")
        assert edit("inspect_sprite","info") == before and row() == ["#ffaa00ff"]*2
        live("set_selection",sprite=sid,action="rect",rect=bounds(0,0))
        edit("edit_selection","modify",action="delete")
        assert row() == [None,"#ffaa00ff"]
        live("undo_redo",sprite=sid,action="undo")
        assert row() == ["#ffaa00ff"]*2
        edit("edit_cels","update",layer=1,frame=1,x=1)
        live("set_selection",sprite=sid,action="rect",rect=bounds(0,0))
        edit("remove_content","clear_pixels",useSelection=True,color="#0000ff")
        assert row() == ["#0000ffff","#ffaa00ff"]
        live("set_selection",sprite=sid,action="none")
        baseline = tabs()
        copy = dict(fromSprite=path,fromFrame=1,toLayer=1,toFrame=1)
        fails("No layer",edit,"edit_cels","copy",fromLayer="bad",overwrite=True,**copy)
        assert tabs() == baseline
        fails("overwrite=true",edit,"edit_cels","copy",fromLayer=1,**copy)
        assert row() == ["#0000ffff","#ffaa00ff"] and tabs() == baseline
        edit("edit_cels","copy",fromLayer=1,overwrite=True,**copy)
        assert row() == ["#00ff00ff"]*2 and tabs() == baseline
        live("export_assets",sprite=path,operation=dict(kind="image",file=str(root / "green.png")))
        fails("No layer",live,"export_assets",sprite=path,operation=dict(kind="sheet",layer="bad",
              textureFilename=str(root / "bad.png")))
        assert tabs() == baseline and not (root / "bad.png").exists()
        source = live("open_sprite",file=path)["id"]
        try:
            live("draw",sprite=source,operation=dict(kind="pixels",pixels=[dict(x=0,y=0,color="#ff0000")]))
            edit("edit_cels","copy",fromLayer=1,overwrite=True,**copy)
            assert row() == ["#ff0000ff","#00ff00ff"]
            assert next(s for s in tabs() if s["id"] == source)["modified"]
            live("save_sprite",sprite=source)
        finally:
            live("close_sprite",sprite=source,discardChanges=True)
    finally:
        live("close_sprite",sprite=sid,discardChanges=True)
    print("Live selection boundaries, undo, temporary inputs and unsaved sources passed")


def live_document_checks(c, live, root):
    png = root / "live-flat.png"
    sid = live("create_sprite", operation=dict(kind="blank", file=str(png),
               width=4, height=4, background="#ffaa00"))["id"]
    try:
        before = png.read_bytes()
        live("edit_layers", sprite=sid, operation=dict(kind="add", name="draft"))
        live("draw", sprite=sid, operation=dict(kind="pixels", layer="draft",
             pixels=[dict(x=0,y=0,color="#00ff88")]))
        live("edit_layers", sprite=sid, operation=dict(kind="update", layer="draft", visible=False))
        fails("Save as .aseprite", live, "save_sprite", sprite=sid)
        fails("Save as .aseprite", live, "close_sprite", sprite=sid, save=True)
        assert png.read_bytes() == before
        preview = root / "flat-copy.png"
        live("save_sprite", sprite=sid, copy=True, file=str(preview))
        info = live("inspect_sprite", sprite=sid, operation=dict(kind="info"))
        assert preview.is_file() and info["modified"] and info["filename"] == str(png)
        work = root / "layered.aseprite"
        live("save_sprite", sprite=sid, file=str(work))
        draft = c.call("inspect_sprite", backend="batch", sprite=str(work),
                       operation=dict(kind="pixels", layer="draft", format="hex", rect=bounds(0,0)))
        assert draft["rows"] == [["#00ff88ff"]] and png.read_bytes() == before
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)

    path = root / "conflict.aseprite"
    replacement = root / "external.aseprite"
    for file, color in [(path,"#000000"), (replacement,"#00ff00")]:
        c.call("create_sprite", backend="batch", operation=dict(kind="blank", file=str(file),
               width=4, height=4, background=color))
    alias = root / "alias.aseprite"
    os.link(path, alias)
    sid = live("open_sprite", file=str(path))["id"]
    try:
        def pixel(backend, ref):
            return c.call("inspect_sprite", backend=backend, sprite=ref, operation=dict(
                kind="pixels", format="hex", rect=bounds(0,0)))["rows"][0][0]

        stroke = dict(kind="pixels", pixels=[dict(x=0,y=0,color="#ff0000")])
        live("draw", sprite=sid, operation=stroke)
        for ref in (path, alias):
            fails("open sprite", c.call, "draw", backend="batch", sprite=str(ref), operation=stroke)
            fails("open sprite", c.call, "save_sprite", backend="batch", sprite=str(replacement),
                  copy=True, file=str(ref))
        assert pixel("batch", str(path)) == "#000000ff" and pixel("live", sid) == "#ff0000ff"
        live("save_sprite", sprite=sid)
        assert pixel("batch", str(path)) == "#ff0000ff"
        live("edit_metadata", sprite=sid, operation=dict(kind="sprite", data="unsaved"))
        os.replace(replacement, path)
        external = path.read_bytes()
        assert live("open_sprite", file=str(path))["id"] == sid
        fails("changed on disk", live, "save_sprite", sprite=sid, file=str(path))
        fails("changed on disk", live, "save_sprite", sprite=sid, file=str(path), overwrite=True)
        fails("changed on disk", live, "close_sprite", sprite=sid, save=True)
        info = live("inspect_sprite", sprite=sid, operation=dict(kind="info"))
        assert info["modified"] and info["data"] == "unsaved"
        recovered = root / "rescued.aseprite"
        live("edit_metadata",sprite=sid,operation=dict(kind="sprite",filename=str(recovered)))
        fails("changed on disk",live,"save_sprite",sprite=sid,file=str(path))
        fails("open sprite",live,"save_sprite",sprite=sid,file=str(path),copy=True)
        alias = root / "external-alias.aseprite"
        os.link(path,alias)
        fails("open sprite",live,"save_sprite",sprite=sid,file=str(alias))
        fails("open sprite",live,"export_assets",sprite=sid,operation=dict(kind="image",file=str(path)))
        live("edit_metadata",sprite=sid,operation=dict(kind="sprite",filename=str(path)))
        fails("changed on disk",live,"close_sprite",sprite=sid,save=True)
        assert pixel("live",sid) == "#ff0000ff"
        live("edit_metadata",sprite=sid,operation=dict(kind="sprite",filename=str(recovered)))
        live("save_sprite",sprite=sid)
        live("save_sprite",sprite=sid,file=str(recovered))
        assert path.read_bytes() == external and pixel("batch", str(path)) == "#00ff00ff"
        assert pixel("batch", str(recovered)) == "#ff0000ff"
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    print("Live hidden artwork, open-file conflicts, external replacement and Save As passed")


def persistent_edit_checks(c, root, backend):
    path = root / f"{backend}-transactions.aseprite"
    sid = c.call("create_sprite", backend=backend, operation=dict(
        kind="blank", file=str(path), width=16, height=16, background="#ee3300", layerName="ink"))["id"]

    def edit(tool, **kw):
        return c.call(tool, backend=backend, sprite=sid, **kw)

    def info():
        return edit("inspect_sprite", operation=dict(kind="info"))

    try:
        for kind, values in [
            ("properties", dict(values={"note":"一"})),
            ("anchors", dict(name="foot", points=[dict(frame=1, x=2, y=4)])),
            ("events", dict(name="hit", events=[dict(frame=1, payload="impact")]))
        ]:
            query = dict(kind=kind, action="get" if kind == "properties" else "list")
            old = edit("inspect_metadata", operation=query)
            before = info()
            assert not before["modified"]
            tool = "edit_metadata" if kind == "properties" else "edit_animation_tracks"
            edit(tool, operation=dict(kind=kind, action="set", **values))
            current = edit("inspect_metadata", operation=query)
            assert current != old and info()["modified"]
            assert info()["undoSteps"] == before["undoSteps"] + 1
            fails("unsaved", edit, "close_sprite")
            if backend == "session":
                draft = c.call("get_status")["session"]["draft"]
                assert c.call("inspect_metadata", backend="batch", sprite=draft, operation=query) == current
            edit("undo_redo", action="undo")
            assert edit("inspect_metadata", operation=query) == old and not info()["modified"]
            edit("undo_redo", action="redo")
            assert edit("inspect_metadata", operation=query) == current
            edit("save_sprite")
            assert c.call("inspect_metadata", backend="batch", sprite=str(path), operation=query) == current

        before, disk = info(), path.read_bytes()
        for operation, error in [
            (dict(kind="resize_bounds", width=40000, anchor="right"), "cel.x"),
            (dict(kind="resize_bounds", bottom=65520), "canvas.height"),
            (dict(kind="resize_image", scale=4096), "canvas.width"),
            (dict(kind="crop", rect=bounds(0,0,65537,1)), "canvas.width")
        ]:
            fails(error, edit, "edit_canvas", operation=operation)
            assert info() == before
        fails("NUL", edit, "edit_metadata", operation=dict(kind="properties", action="set",
              values={"note":"a\0b"}))
        assert info() == before and path.read_bytes() == disk
        if backend == "session":
            assert c.call("get_status")["session"]["draft"] is None
    finally:
        edit("close_sprite", discardChanges=True)
    print(f"{backend} metadata undo, close protection, saved values and geometry rollback passed")


def live_checks(c, root, baseline=()):
    def live(tool, /, **args):
        return c.call(tool, backend="live", **args)

    assert live("inspect_editor", operation=dict(kind="state"))["ui"]
    assert live("inspect_editor", operation=dict(kind="sprites")) == list(baseline), "unexpected editor documents"
    persistent_edit_checks(c, root, "live")
    live_creation_checks(live, root)
    live_export_checks(c, live, root)
    live_input_checks(c, live, root)
    live_document_checks(c, live, root)
    live_edit_guards(live, root)
    live_scope_checks(live, root, baseline)
    live_indexed(live, root)
    live_tiles(live, root)
    sid = live("create_sprite", operation=dict(kind="blank",width=8,height=8,background="#ffaa00"))["id"]
    try:
        fails("never been saved", live, "close_sprite", sprite=sid, save=True)
        assert live("inspect_sprite", sprite=sid, operation=dict(kind="info"))["id"] == sid
        live("edit_frames", sprite=sid, operation=dict(kind="add", count=2))
        live("edit_cels", sprite=sid, operation=dict(kind="links", layer=1, frames=[1,2], action="link"))
        def linked():
            cels = live("inspect_sprite", sprite=sid, operation=dict(kind="cels"))
            return {cel["frame"]: cel["imageId"] for cel in cels}
        live("edit_frames", sprite=sid, operation=dict(kind="move", **{"from":1,"to":3}))
        moved = linked()
        assert moved[1] == moved[3] != moved[2], moved
        live("undo_redo", sprite=sid, action="undo")
        undone = linked()
        assert undone[1] == undone[2] != undone[3], undone
        live("undo_redo", sprite=sid, action="redo")
        redone = linked()
        assert redone[1] == redone[3] != redone[2], redone
        target = root / "live-saved.aseprite"
        live("save_sprite", sprite=sid, file=str(target))
        live("edit_metadata", sprite=sid, operation=dict(kind="sprite",data="retained"))
        # Make the output path invalid without touching any user document.
        target.rename(root / "old.aseprite")
        target.mkdir()
        fails("invalid output file", live, "close_sprite", sprite=sid, save=True)
        assert live("inspect_sprite", sprite=sid, operation=dict(kind="info"))["data"] == "retained"
        target.rmdir()
        fails("changed on disk", live, "close_sprite", sprite=sid, save=True)
        assert not target.exists()
        target = root / "recovered.aseprite"
        live("save_sprite", sprite=sid, file=str(target))
        live("close_sprite", sprite=sid, save=True)
        sid = None
        assert c.call("inspect_sprite",backend="batch",sprite=str(target),operation=dict(kind="info"))["data"] == "retained"
    finally:
        if sid is not None:
            live("close_sprite", sprite=sid, discardChanges=True)
    print("Live failed-close protection, linked cels, undo, redo and verified save passed")
    assert "hasText" in live("read_clipboard", action="info")
    dialog = c.call("show_dialog", title="MCP test", text="Automatic test (1 second)",
                    fields=[dict(id="sample", type="entry", value="test")], timeoutSeconds=1)
    assert dialog["timedOut"] is True and not dialog.get("button"), dialog
    assert dialog["values"]["sample"] == "test", dialog
    assert live("inspect_editor", operation=dict(kind="state"))["ui"]
    doc = live("create_sprite", operation=dict(kind="blank", width=16, height=16, layerName="QA-ink"))
    sid = doc["id"]

    def edit(tool, /, **args):
        return live(tool, sprite=sid, **args)

    def sample():
        return edit("inspect_sprite", operation=dict(kind="pixels", frame=1, rect=bounds(2, 3), format="hex"))["rows"][0][0]

    try:
        assert sample() is None
        edit("draw", operation=dict(kind="pixels", pixels=[dict(x=2, y=3, color="#aa3311")]))
        assert sample() == "#aa3311ff"
        edit("undo_redo", action="undo")
        assert sample() is None
        edit("undo_redo", action="redo")
        assert sample() == "#aa3311ff"
        edit("edit_colors", operation=dict(kind="replace", **{"from": "#aa3311", "to": "#779911"}))
        assert sample() == "#779911ff"
        selected = edit("set_selection", action="rect", rect=bounds(0, 0, 3, 3))
        assert selected["bounds"] == bounds(0, 0, 3, 3)
        edit("edit_selection", operation=dict(kind="modify", action="move_bounds", dx=2, dy=1))
        assert edit("inspect_sprite", operation=dict(kind="selection", action="get"))["bounds"] == bounds(2, 1, 3, 3)
        edit("set_selection", action="none")
        edit("edit_frames", operation=dict(kind="add", count=1))
        links = edit("edit_cels", operation=dict(kind="links", layer="QA-ink", frames=[1, 2], action="link"))
        assert len(links) == 2 and links[0]["imageId"] == links[1]["imageId"], links
        assert live("inspect_editor", operation=dict(kind="events", includeMcp=True, types=["sprite_change"]))["events"]
        assert edit("preview", operation=dict(kind="png", maxSize=128))["previewScale"] == 8
        live_features(edit)
        live_production(live, edit, sid, baseline)
        live_events(edit, root)
    finally:
        live("close_sprite", sprite=sid, discardChanges=True)
    assert live("inspect_editor", operation=dict(kind="sprites")) == list(baseline)


def client_conflict_checks(binary, folder, owner):
    path = str(folder / "two-clients.aseprite")
    sid = owner.call("create_sprite",backend="live",operation=dict(kind="blank",width=4,height=4,file=path))["id"]
    try:
        def dot(color):
            return dict(kind="pixels",pixels=[dict(x=0,y=0,color=color)])

        sample = dict(kind="pixels",format="hex",rect=bounds(0,0))
        owner.call("draw",backend="live",sprite=sid,operation=dot("#ff0000"))
        with session(binary, folder, True) as other:
            status = other.call("get_status")["live"]
            assert not status["connected"] and not status["listening"]
            other.call("draw",backend="auto",sprite=path,operation=dot("#00ff00"))
        owner.call("edit_metadata",backend="live",sprite=sid,operation=dict(
                   kind="sprite",filename=str(folder / "two-clients-new.aseprite")))
        fails("changed on disk",owner.call,"save_sprite",backend="live",sprite=sid,file=path)
        assert owner.call("inspect_sprite",backend="batch",sprite=path,operation=sample)["rows"] == [["#00ff00ff"]]
        assert owner.call("inspect_sprite",backend="live",sprite=sid,operation=sample)["rows"] == [["#ff0000ff"]]
    finally:
        owner.call("close_sprite",backend="live",sprite=sid,discardChanges=True)
    print("Separate clients preserved both versions after a rename")


def reconnect_checks(binary, folder, baseline=()):
    # Retain an unsaved document across clean server exits and close another
    # before reconnecting. The latter used to crash Aseprite in Events_off.
    persisted = folder / "reconnect.aseprite"
    with session(binary, folder, True) as c:
        assert wait_for_editor(c)
        assert c.call("inspect_editor", backend="live", operation=dict(kind="sprites")) == list(baseline)
        client_conflict_checks(binary, folder, c)
        sid = c.call("create_sprite", backend="live", operation=dict(kind="blank", width=12, height=12, layerName="QA-retain"))["id"]
        c.call("draw", backend="live", sprite=sid, requestId="before-disconnect",
               operation=dict(kind="pixels", pixels=[dict(x=3, y=3, color="#ffcc12")]))
        assert c.call("get_status", requestId="before-disconnect")["state"] == "completed"
        saved_id = c.call("create_sprite", backend="live", operation=dict(kind="blank",
                          width=4, height=4, file=str(persisted)))["id"]
        target = dict(backend="live", sprite=sid)
        revision = c.call("inspect_sprite", **target, operation=dict(kind="info"))["revision"]
    for attempt in range(3):
        with session(binary, folder, True) as c:
            assert wait_for_editor(c), "editor did not reconnect"
            docs = c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
            assert sorted(test_documents(docs, baseline)) == sorted([sid, saved_id])
            assert not next(s for s in docs if s["id"] == sid)["hasFile"]
            assert c.call("get_status", requestId="before-disconnect")["state"] == "unknown"
            current = c.call("inspect_sprite", **target, operation=dict(kind="info"))
            assert current["revision"] != revision
            fails("revision conflict", c.call, "draw", **target, expectedRevision=revision,
                  operation=dict(kind="pixels", pixels=[dict(x=3, y=3, color="#000000")]))
            revision = current["revision"]
            pixel = c.call("inspect_sprite", backend="live", sprite=sid, operation=dict(kind="pixels", format="hex", rect=bounds(3, 3)))["rows"][0][0]
            assert pixel == "#ffcc12ff"
            if attempt == 0:
                c.call("save_sprite", backend="live", sprite=saved_id)
                c.call("edit_metadata", backend="live", sprite=saved_id, operation=dict(kind="sprite", data="draft"))
                persisted.rename(folder / "moved.aseprite")
                c.call("edit_metadata",backend="live",sprite=saved_id,operation=dict(
                       kind="sprite",filename=str(folder / "renamed.aseprite")))
            else:
                fails("changed on disk", c.call, "save_sprite", backend="live", sprite=saved_id, file=str(persisted))
                if attempt == 1:
                    c.call("edit_metadata",backend="live",sprite=saved_id,
                           operation=dict(kind="sprite",filename=str(persisted)))
                fails("changed on disk", c.call, "save_sprite", backend="live", sprite=saved_id)
                assert not persisted.exists()
            temp = c.call("create_sprite", backend="live", operation=dict(kind="blank", width=4, height=4))["id"]
            c.call("close_sprite", backend="live", sprite=temp, discardChanges=True)
            if attempt == 2:
                c.call("close_sprite", backend="live", sprite=saved_id, discardChanges=True)
                c.call("close_sprite", backend="live", sprite=sid, discardChanges=True)
            print(f"Reconnect {attempt+1} preserved the unsaved pixel")
    with session(binary, folder, True) as c:
        assert wait_for_editor(c)
        assert c.call("inspect_editor", backend="live", operation=dict(kind="sprites")) == list(baseline)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--lazy", action="store_true", help="Expect mcp-lazy's extra lifecycle tool")
    parser.add_argument("--live", action="store_true", help="Use a dedicated editor with no open files")
    parser.add_argument("--preserve-open", action="store_true", help="Allow existing tabs and check them after live tests")
    parser.add_argument("--launch", action="store_true", help="Start Aseprite if it is not open")
    opts = parser.parse_args()
    # The shared launcher uses argv[0] to choose its backend.
    binary = opts.server.absolute()
    if not __debug__:
        parser.error("assertions must be enabled")
    if opts.launch and not opts.live:
        parser.error("--launch requires --live")
    definitions = json.loads((ROOT / "tools.json").read_text())
    expected = {t["name"] for t in definitions}
    assert len(expected) == 42
    with tempfile.TemporaryDirectory(prefix="ase-acceptance-") as tmp:
        # Aseprite resolves relative output paths from the physical working directory.
        root = Path(tmp).resolve(strict=True)
        with session(binary, root, False) as c:
            assert set(c.catalog) == expected | ({"mcp_lazy_lifetime"} if opts.lazy else set())
            assert c.info["serverInfo"]["name"] == "aseprite-mcp-rs"
            if opts.lazy:
                assert "not running" in c.call("mcp_lazy_lifetime", action="status")
            install = Path(c.call("prepare_editor", operation=dict(kind="install_bridge"))["installedTo"])
            assert install.is_relative_to(root)
            profile = c.call("run_lua", backend="batch", code="return app.fs.userConfigPath", mutates=False)
            assert Path(profile).samefile(install.parent.parent)
            for file in ["package.json", "plugin.lua"]:
                assert (install / file).read_bytes() == (ROOT / "extension" / file).read_bytes()
            from workflows import check as check_workflows
            check_workflows(c, root, "batch")
            from assets import check as check_assets
            check_assets(c, root, "batch")
            batch_checks(c, root)
            integrity_checks(c, root, binary)
            batch_export_checks(c, root)
            scoped_edit_checks(c, root)
            document_checks(c, root)
            scope_checks(c, root)
            palette_checks(c, root)
            indexed_checks(c, root)
            tile_checks(c, root)
            edit_guard_checks(c, root)
            feature_checks(c, root)
            production_checks(c, root)
            unreal_checks(c, root)
            # Exercise rejection paths without changing global preferences or clipboard contents.
            fails("required", c.call, "set_preference", action="set", section="general", option="language")
            fails("-32602", c.call, "write_clipboard", action="info")
            rejected = {"set_preference", "write_clipboard"}
            passed = c.passed - {"mcp_lazy_lifetime"}
            operations = c.operations - {"mcp_lazy_lifetime"}
            print(f"Batch and setup passed for {len(passed)} tools")
        from style import run as check_style
        style_root = root / "style-checks"
        style_root.mkdir()
        with session(binary, style_root, False) as c:
            check_style(c, style_root, "batch", 1, None, binary)
            passed.update(c.passed)
            operations.update(c.operations)
        if opts.live:
            with session(binary, root, True) as c:
                state = c.call("get_status")
                assert state["extensionInstalled"] and state["live"]["listening"], state["live"]
                if wait_for_editor(c, 6):
                    assert c.call("prepare_editor", operation=dict(kind="launch"))["alreadyConnected"]
                elif opts.launch:
                    assert c.call("prepare_editor", operation=dict(kind="launch", waitSeconds=20))["connected"]
                else:
                    raise RuntimeError("Start a dedicated empty editor or pass --launch")
                baseline = c.call("inspect_editor", backend="live", operation=dict(kind="sprites")) if opts.preserve_open else []
                live_checks(c, root, baseline)
                passed.update(c.passed)
                operations.update(c.operations)
                print(f"Live passed for {len(c.passed)} tools")
            reconnect_checks(binary, root, baseline)
            assert passed == expected - rejected, sorted(expected - rejected - passed)
            # Repeated short kinds such as draw.pixels and inspect_sprite.pixels
            # must reach distinct handlers. Split read/write routes may share one.
            routes = {}
            for t in definitions:
                schema = t["inputSchema"]
                for arm in schema["properties"].get("operation", {}).get("anyOf", []):
                    kind = arm["properties"]["kind"]["enum"][0]
                    routes[t["name"] + "." + kind] = arm["x-handler"]
                if "operation" not in schema["properties"]:
                    routes[t["name"]] = schema.get("x-handler", t["name"])
            handlers = {routes[key] for key in operations}
            assert len(handlers) == 103 and handlers == set(routes.values()), sorted(set(routes.values()) - handlers)
            print("Verified 103 distinct operations and two safe rejection paths")
        print("Verified", len(passed), "distinct tools:", ", ".join(sorted(passed)))


if __name__ == "__main__":
    main()
