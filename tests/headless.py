"""Exercise the compiled Session backend with real, disposable artwork."""
import argparse
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import signal
from statistics import median, quantiles
import tempfile
import time

from acceptance import ROOT, SERVER, Client, bounds, fails, op, persistent_edit_checks, session, wait_for_editor
from batch_process import exited


def blank(c, **kw):
    return c.call("create_sprite", backend="session", operation=dict(
        kind="blank", width=16, height=16, layerName="ink", **kw))["handle"]


def state(c):
    return c.call("get_status")["session"]


def pixel(c, handle, x=0, y=0):
    return c.call("inspect_sprite", backend="session", sprite=handle, operation=dict(
        kind="pixels", format="hex", frame=1, layer="ink", rect=bounds(x, y)))["rows"][0][0]


def draw(c, handle, color="#ff2200", x=0, y=0):
    return c.call("draw", backend="session", sprite=handle, operation=dict(
        kind="pixels", layer="ink", frame=1, pixels=[dict(x=x, y=y, color=color)]))


def lifecycle(root):
    with session(SERVER, root, False) as c:
        assert len(c.catalog) == 42 and not state(c)["running"]
        fails("-32602", c.call, "run_lua", backend="session", code="return 1")
        fails("expired", draw, c, 3)
        assert not state(c)["running"]
        h = blank(c)
        def edit(tool, **kw):
            return c.call(tool, backend="session", sprite=h, **kw)

        first = state(c)
        pid = first["pid"]
        draft = Path(first["draft"])
        assert first["handle"] == h and draft.is_file()
        if os.name != "nt":
            assert draft.stat().st_mode & 0o077 == 0
        fails("already has", blank, c)
        fails("stale", draw, c, 3)
        fails("requires backend=session", c.call, "inspect_sprite", sprite=h, operation=dict(kind="info"))
        fails("unsupported selection", edit, "edit_selection", operation=dict(kind="modify", action="paste"))
        fails("unavailable", edit, "export_assets", operation=dict(kind="clipboard_image", file="bad.png", action="get_image"))
        assert draw(c, h)["drawn"] == 1 and pixel(c, h) == "#ff2200ff"
        before = draft.read_bytes()
        edit("undo_redo", action="undo")
        assert pixel(c, h) is None
        edit("undo_redo", action="redo")
        assert pixel(c, h) == "#ff2200ff"
        step = op("draw.pixels", layer="ink", pixels=[dict(x=0, y=0, color="#11ff00")])
        fails("Step 2", edit, "apply_batch", operations=[step, op("edit_layers.update", layer="absent", name="x")])
        assert pixel(c, h) == "#ff2200ff"
        fails("cannot override batch scope", edit, "apply_batch", operations=[op("draw.pixels", backend="batch")])
        edit("apply_batch", operations=[step, op("edit_layers.add", name="tmp")])
        assert draft.read_bytes() != before and pixel(c, h) == "#11ff00ff"
        edit("remove_content", operation=dict(kind="layer", layer="tmp"))
        edit("set_selection", action="rect", rect=bounds(0, 0, 4, 4))
        assert edit("inspect_sprite", operation=dict(kind="selection", action="get"))["bounds"] == bounds(0, 0, 4, 4)
        edit("edit_selection", operation=dict(kind="modify", action="fill", color="#773344", layer="ink"))
        edit("set_selection", action="none")
        edit("edit_colors", operation=dict(kind="replace", **{"from": "#773344", "to": "#ff0000"}))
        assert pixel(c, h) == "#ff0000ff"
        edit("edit_canvas", operation=dict(kind="resize_bounds", width=20, height=20))
        edit("edit_palette", operation=dict(kind="set", colors=["#000000", "#ff0000"], replace=True))
        edit("edit_frames", operation=dict(kind="add", count=1))
        edit("edit_cels", operation=dict(kind="copy", fromLayer="ink", fromFrame=1, toFrame=2, overwrite=True))
        edit("edit_tags_and_slices", operation=dict(kind="add_tag", name="run", **{"from": 1, "to": 2}))
        edit("edit_animation", operation=dict(kind="mirror", tag="run", newTag="left"))
        edit("edit_animation_tracks", operation=dict(kind="anchors", action="set", name="foot", points=[dict(frame=1,x=3,y=4)]))
        edit("edit_metadata", operation=dict(kind="sprite", data="test"))
        edit("edit_layers", operation=dict(kind="add", type="tilemap", name="map", tileSize=dict(width=4, height=4)))
        edit("edit_tiles", operation=dict(kind="tileset", action="add_tile", tileset=1))
        assert len(edit("inspect_tiles", operation=dict(kind="tileset", action="list"))) == 1
        edit("preview", operation=dict(kind="png", frames="all"))
        edit("preview", operation=dict(kind="gif", frames=[1,2,3,4]))
        edit("analyze_frames", operation=dict(kind="compare", **{"from":1,"to":2}))
        edit("export_paper2d", file="sheet.png")
        edit("export_assets", operation=dict(kind="image", file="image.png"))
        edit("manage_snapshots", action="create", file="copy.aseprite")
        diff = edit("inspect_metadata", operation=dict(kind="snapshot_diff", action="compare", file="copy.aseprite"))
        assert not diff["changedFrames"]
        fails("unsaved", edit, "close_sprite")
        edit("save_sprite", file="文档.aseprite")
        assert not draft.exists()
        file = root / "文档.aseprite"
        original = file.read_bytes()
        assert state(c)["pid"] == pid
        fails("open sprite", c.call, "draw", backend="batch", sprite=str(file), operation=step["args"] | {"kind":"pixels"})
        fails("open sprite", edit, "save_sprite", copy=True, file=str(file))
        draw(c, h)
        assert original == file.read_bytes()
        file.write_bytes(original+b"external")
        fails("changed on disk", edit, "close_sprite", save=True)
        assert draft.exists() and file.read_bytes() == original+b"external"
        edit("save_sprite", file="saved.aseprite")
        draw(c, h)
        edit("close_sprite", save=True)
        assert not draft.exists() and state(c)["handle"] is None
        old = h
        h = c.call("open_sprite", backend="session", file="saved.aseprite")["handle"]
        assert old != h and state(c)["pid"] == pid
        fails("stale", draw, c, old)
        assert pixel(c,h) == "#ff2200ff"
        edit("close_sprite")
        supported = {name for name, t in c.catalog.items() if "session" in
                     t["inputSchema"]["properties"].get("backend", {}).get("enum", [])}
        assert len(supported) == 29 and not supported - c.passed, supported - c.passed
    assert exited(pid)
    print("Session lifecycle, 29 tools, transactions, exports, stale handles and disk conflicts passed")


def recovery(root):
    with session(SERVER, root, False) as c:
        h = blank(c, file="safe.aseprite")
        original = (root / "safe.aseprite").read_bytes()
        draw(c, h)
        first = state(c)
        draft = Path(first["draft"])
        os.kill(first["pid"], signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        for _ in range(20):
            if not state(c)["running"]:
                break
            time.sleep(.05)
        assert not state(c)["running"] and draft.exists()
        assert (root / "safe.aseprite").read_bytes() == original
        recovered = c.call("open_sprite", backend="session", file=str(draft))["handle"]
        assert pixel(c, recovered) == "#ff2200ff"
        fails("stale", draw, c, h)
        c.call("save_sprite", backend="session", sprite=recovered, file="recovered.aseprite")
        c.call("close_sprite", backend="session", sprite=recovered)
        h = blank(c)
        draw(c,h)
        draft = Path(state(c)["draft"])
        c.call("close_sprite",backend="session",sprite=h,discardChanges=True)
        assert not draft.exists()
    print("Worker death, recovery and discard passed")


def disconnect(root):
    profile = root / "persistent"
    profile.mkdir()
    env = dict(ASEPRITE_USER_DIR=str(profile), ASEPRITE_USER_FOLDER=str(profile))
    c = Client(SERVER, root, False, env)
    try:
        handle = blank(c)
        draw(c, handle)
        info = state(c)
    finally:
        c.close()
    draft = Path(info["draft"])
    assert exited(info["pid"]) and draft.is_file()
    c = Client(SERVER, root, False, env)
    try:
        assert str(draft) in state(c)["recoveryFiles"]
        fails("expired", draw, c, handle)
        c.call("manage_snapshots", backend="batch", action="restore", file=str(draft), out="restore.aseprite")
        h = c.call("open_sprite", backend="session", file="restore.aseprite")["handle"]
        assert pixel(c, h) == "#ff2200ff"
        draw(c, h)
        current = Path(state(c)["draft"])
        current.write_bytes(b"external")
        assert state(c)["draft"] is None
        assert "recoveryWarning" in draw(c, h, "#0000ff")
        assert pixel(c,h) == "#0000ffff" and current.read_bytes() == b"external"
        fresh = Path(state(c)["draft"])
        assert fresh != current and h in fresh.name and disk_pixel(c, fresh) == pixel(c,h)
        fresh.write_bytes(b"replaced")
        saved = c.call("save_sprite", backend="session", sprite=h)
        assert "recoveryWarning" in saved and disk_pixel(c, root/"restore.aseprite") == pixel(c,h)
        assert state(c)["draft"] is None and fresh.read_bytes() == b"replaced"
        draw(c,h)
        latest = Path(state(c)["draft"])
        assert disk_pixel(c,latest) == pixel(c,h) and fresh.read_bytes() == b"replaced"
        latest.write_bytes(b"keep")
        closed = c.call("close_sprite", backend="session", sprite=h, discardChanges=True)
        assert "externally modified recovery file retained" in closed["recoveryWarning"]
        assert latest.read_bytes() == b"keep"
        assert current.read_bytes() == b"external" and state(c)["handle"] is None
    finally:
        c.close()
    print("Disconnect, draft restore and external draft replacement checks passed")


def disk_pixel(c, path):
    return c.call("inspect_sprite", backend="batch", sprite=str(path),
                  operation=dict(kind="pixels", format="hex", rect=bounds(0,0)))["rows"][0][0]


def shared_client(folder, profile):
    env = dict(ASEPRITE_USER_DIR=str(profile), ASEPRITE_USER_FOLDER=str(profile),
               ASEPRITE_MCP_WORKDIR=str(folder))
    return closing(Client(SERVER, folder, False, env))


def recovery_guards(root):
    profile = root/"shared"
    profile.mkdir()
    with shared_client(root, profile) as a, shared_client(root, profile) as b:
        directory = Path(state(a)["recoveryDir"])
        directory.write_text("unavailable")
        fails("initialize recovery", blank, a)
        empty = state(a)
        assert empty["handle"] is None and not empty["running"] and not empty["documentCount"]
        directory.unlink()
        h = blank(a)
        draw(a,h)
        draft = Path(state(a)["draft"])
        assert str(draft) in state(b)["recoveryFiles"]
        other = b.call("open_sprite", backend="session", file=str(draft))["handle"]
        draw(b,other,"#00ff00")
        before = draft.read_bytes()
        for overwrite in (False, True):
            fails("recovery directory", b.call, "save_sprite", backend="session",
                  sprite=other, overwrite=overwrite)
        fails("recovery directory", b.call, "draw", backend="batch", sprite=str(draft),
              operation=dict(kind="pixels",pixels=[dict(x=0,y=0,color="#00ff00")]))
        fails("recovery directory", b.call, "manage_snapshots", backend="batch",
              action="restore", file=str(draft), out=str(directory/"out.aseprite"))
        if os.name != "nt":
            link = root/"alias"
            link.symlink_to(directory, target_is_directory=True)
            fails("recovery directory", b.call, "save_sprite", backend="session",
                  sprite=other, file=str(link/draft.name), overwrite=True)
        assert draft.read_bytes() == before
        b.call("save_sprite", backend="session", sprite=other, file="rescued.aseprite")
        assert disk_pixel(b,root/"rescued.aseprite") == "#00ff00ff"
        draw(a,h,"#112233")
        assert disk_pixel(a,draft) == "#112233ff"
        draft.unlink()
        assert "recoveryWarning" in draw(a,h,"#445566")
        assert disk_pixel(a,state(a)["draft"]) == "#445566ff"
        # A transient filesystem error should not prompt a retry of an applied edit.
        moved = root/"offline"
        directory.rename(moved)
        directory.write_text("blocked")
        assert "Edit applied" in draw(a,h,"#abcd00")["recoveryWarning"]
        assert state(a)["recoveryError"] and pixel(a,h) == "#abcd00ff"
        directory.unlink()
        moved.rename(directory)
        draw(a,h,"#bbccdd")
        assert state(a)["recoveryError"] is None and disk_pixel(a,state(a)["draft"]) == "#bbccddff"
    print("Initialization rollback, shared profile protection and recovery repair passed")


def save_guards(root):
    with session(SERVER,root,False) as c:
        path = root/"existing.aseprite"
        h = blank(c,file=str(path),background="#ff0000")
        c.call("close_sprite",backend="session",sprite=h)
        before = path.read_bytes()
        create = dict(kind="blank", file=str(path), width=16, height=16, layerName="ink")
        for backend in ("session","batch"):
            fails("overwrite=true",c.call,"create_sprite",backend=backend,operation=create)
            assert path.read_bytes() == before and state(c)["handle"] is None
        h = blank(c)
        draw(c,h,"#00ff00")
        def edit(tool, **kw):
            return c.call(tool,backend="session",sprite=h,**kw)
        for copy in (False, True):
            fails("overwrite=true",edit,"save_sprite",file=str(path),copy=copy)
            assert path.read_bytes() == before and pixel(c,h) == "#00ff00ff"
        edit("save_sprite",file=str(path),overwrite=True)
        assert disk_pixel(c,path) == "#00ff00ff"
        draw(c,h)
        edit("save_sprite")
        assert disk_pixel(c,path) == pixel(c,h)
        path.write_bytes(before)
        fails("changed on disk",edit,"save_sprite",overwrite=True,file=str(path))
        assert path.read_bytes() == before
        edit("close_sprite",discardChanges=True)
        h = c.call("create_sprite",backend="session",operation=create,overwrite=True)["handle"]
        assert disk_pixel(c,path) is None
        prior = edit("inspect_sprite",operation=dict(kind="info"))
        long = "中"*21845
        for fields, message in [
            (dict(data=long+"!"),"65535 UTF-8"),
            (dict(properties={"note":long+"!"}),"65535 UTF-8"),
            (dict(pixelRatio=dict(width=300,height=1)),"pixelRatio.width"),
            (dict(gridBounds=bounds(40000,1)),"gridBounds.x"),
            (dict(gridBounds=bounds(0,0,65536,1)),"gridBounds.width")]:
            fails(message,edit,"edit_metadata",operation=dict(kind="sprite",**fields))
        fails("65535 UTF-8",edit,"apply_batch",operations=[
            op("edit_layers.add",name="partial"),op("edit_layers.update",layer="ink",name=long+"!")])
        assert prior == edit("inspect_sprite",operation=dict(kind="info"))
        assert state(c)["draft"] is None
        values = dict(data=long,pixelRatio=dict(width=255,height=1),gridBounds=bounds(-32768,32767))
        edit("edit_metadata",operation=dict(kind="sprite",**values))
        for p in (state(c)["draft"],path):
            if p == path:
                edit("save_sprite")
            result = c.call("inspect_sprite",backend="batch",sprite=str(p),operation=dict(kind="info"))
            assert all(result[k] == v for k,v in values.items())
    print("Create, Save As, disk conflict and native metadata round trips passed")


def native_boundaries(root):
    with session(SERVER, root, False) as c:
        persistent_edit_checks(c, root, "session")
        h = blank(c, background="#334455")
        def edit(tool, kind, **fields):
            return c.call(tool, backend="session", sprite=h, operation=dict(kind=kind, **fields))

        for action, data in [("set", dict(values={"one":123})), ("replace", dict(values={"two":456})),
                             ("delete", dict(keys=["two"]))]:
            old = edit("inspect_metadata", "properties", action="get")
            result = edit("edit_metadata", "properties", action=action, **data)
            assert old != result
            c.call("undo_redo",backend="session",sprite=h,action="undo")
            assert edit("inspect_metadata", "properties",action="get") == old
            c.call("undo_redo",backend="session",sprite=h,action="redo")
            assert edit("inspect_metadata", "properties",action="get") == result

        name = "名" * 21845
        edit("edit_layers", "update", layer=1, name=name)
        draft = Path(state(c)["draft"])
        prior = draft.read_bytes()
        before = edit("inspect_sprite", "info")
        fails("65535 UTF-8", edit, "edit_layers", "duplicate", layer=1)
        fails("NUL", edit, "edit_layers", "update", layer=1, name="a\0b")
        fails("NUL", edit, "edit_metadata", "sprite", properties={"a\0b":"bad"})
        fails("NUL", edit, "edit_metadata", "properties", action="delete", keys=["a\0b"])
        fails("cel.y", edit, "edit_canvas", "resize_bounds", top=32768)
        assert draft.read_bytes() == prior and edit("inspect_sprite", "info") == before
        edit("edit_layers", "duplicate", layer=1, name="copy")
        edit("edit_canvas", "resize_bounds", left=32767, right=32752)
        target = root/"limits.aseprite"
        c.call("save_sprite", backend="session", sprite=h, file=str(target))
        info = c.call("inspect_sprite", backend="batch", sprite=str(target),
                      operation=dict(kind="info", includeCels=True))
        assert info["width"] == 65535 and sorted(l["name"] for l in info["layers"]) == ["copy", name]
        cels = c.call("inspect_sprite", backend="batch", sprite=str(target), operation=dict(kind="cels"))
        assert len(cels) == 2 and all(cel["bounds"]["x"] == 32767 for cel in cels)
        c.call("close_sprite", backend="session", sprite=h)
    print("Native dimension, position, generated name and NUL checks passed")


def selection_moves(root):
    with session(SERVER, root, False) as c:
        arms = c.catalog["edit_selection"]["inputSchema"]["properties"]["operation"]["anyOf"]
        modify = next(a for a in arms if a["properties"]["kind"]["enum"] == ["modify"])
        assert "move_bounds" in modify["description"].split("Session actions: ")[1]
        for mode in ("rgb", "gray", "indexed"):
            h = blank(c, colorMode=mode)
            def edit(tool, **kw):
                return c.call(tool, backend="session", sprite=h, **kw)
            def move(action, dx, dy, wrap=False):
                edit("edit_selection", operation=dict(kind="modify", action=action, dx=dx, dy=dy, wrap=wrap))
                return edit("inspect_sprite", operation=dict(kind="selection", action="get"))["bounds"]
            draw(c,h,1 if mode == "indexed" else "#ff2200",4,4)
            ink = pixel(c,h,4,4)
            assert ink is not None
            edit("set_selection", action="rect", rect=bounds(3,3,3,3))
            assert move("move_bounds",1,1) == bounds(4,4,3,3)
            assert pixel(c,h,4,4) == ink and pixel(c,h,5,5) is None
            assert move("move_content",2,2) == bounds(6,6,3,3)
            assert pixel(c,h,4,4) is None and pixel(c,h,6,6) == ink
            assert move("move_content",-1,-1,True) == bounds(6,6,3,3)
            assert pixel(c,h,6,6) is None and pixel(c,h,8,8) == ink
            edit("undo_redo", action="undo")
            assert pixel(c,h,6,6) == ink and pixel(c,h,8,8) is None
            edit("undo_redo", action="undo")
            assert pixel(c,h,4,4) == ink and pixel(c,h,6,6) is None
            assert edit("inspect_sprite",operation=dict(kind="selection",action="get"))["bounds"] == bounds(4,4,3,3)
            fails("No visible", move, "move_content", 100, 0)
            assert pixel(c,h,4,4) == ink
            edit("set_selection", action="rect", mode="subtract", rect=bounds(6,6))
            before = edit("inspect_sprite",operation=dict(kind="info"))
            fails("outside the selection", move, "move_content", 1, 0, True)
            assert edit("inspect_sprite",operation=dict(kind="info")) == before and pixel(c,h,4,4) == ink
            edit("close_sprite", discardChanges=True)
    print("RGB, gray, indexed selection movement, wrap, rollback and undo passed")


def worker_state(root):
    with session(SERVER,root,False) as c:
        def edit(tool, **kw):
            return c.call(tool,backend="session",sprite=h,**kw)
        def pencil():
            edit("draw",operation=dict(kind="stroke",tool="pencil",points=[dict(x=0,y=0)]))
            return pixel(c,h)
        h = blank(c)
        pid = state(c)["pid"]
        default = pencil()
        edit("set_selection",action="all")
        for act in ("fill","stroke"):
            edit("edit_selection",operation=dict(kind="modify",action=act,color="#11ff00"))
        assert pixel(c,h) == "#11ff00ff" and default != "#11ff00ff"
        edit("close_sprite",discardChanges=True)
        h = blank(c)
        assert pencil() == default and state(c)["pid"] == pid
        edit("close_sprite",discardChanges=True)
        h = c.call("create_sprite",backend="session",operation=dict(
            kind="blank",width=1728,height=1728,layerName="ink",background="#ff2200"))["handle"]
        draw(c,h,"#333333")
        edit("set_selection",action="rect",rect=bounds(1,1,8,8))
        before = edit("inspect_sprite",operation=dict(kind="info"))
        fails("32 MiB",edit,"inspect_sprite",operation=dict(
            kind="pixels",layer="ink",frame=1,format="hex",maxPixels=3000000))
        assert state(c)["pid"] == pid and pixel(c,h) == "#333333ff"
        assert before == edit("inspect_sprite",operation=dict(kind="info"))
        edit("undo_redo",action="undo")
        assert edit("inspect_sprite",operation=dict(kind="info"))["redoSteps"] == 1
    print("Foreground isolation and oversized read preserved worker, selection and undo history")


def preview_frames(root):
    original = (ROOT / "docs" / "assets" / "moonrun.aseprite").read_bytes()
    path = root / "moonrun.aseprite"
    path.write_bytes(original)

    def render(c, backend):
        sprite = str(path)
        if backend == "session":
            sprite = c.call("open_sprite", backend=backend, file=sprite)["handle"]
        pngs = []
        for frame in range(1, 25):
            reply = c.rpc("tools/call", dict(name="preview", arguments=dict(
                backend=backend, sprite=sprite, operation=dict(kind="png", frame=frame))))
            assert not reply.get("isError") and reply["content"][0]["mimeType"] == "image/png"
            pngs.append(reply["content"][0]["data"])
        if backend == "session":
            c.call("close_sprite", backend=backend, sprite=sprite)
        return pngs

    # Warm the filesystem once. Each measured session still starts a new worker.
    with session(SERVER, root, False) as c:
        reference = render(c, "batch")
        assert len(set(reference)) > 1 and render(c, "session") == reference
        assert path.read_bytes() == original
    order = ["batch", "session"]
    samples = {name: [] for name in order}
    for trial in range(6):
        for name in order:
            with session(SERVER, root, False) as c:
                start = time.monotonic()
                pngs = render(c, name)
                elapsed = (time.monotonic() - start) * 1000
                assert pngs == reference and path.read_bytes() == original, (trial, name)
                samples[name].append(elapsed)
        order.reverse()
    for name, values in samples.items():
        print(f"{name} 24 PNGs (ms):", *(f"{v:.1f}" for v in values), f"median {median(values):.1f}")
    speedup = median(samples["batch"]) / median(samples["session"])
    print(f"24 matching previews, session incl. open/close, ratio of medians {speedup:.2f}x")



def coexist(root):
    with session(SERVER,root,True) as c:
        assert wait_for_editor(c)
        def tabs():
            return c.call("inspect_editor",backend="live",operation=dict(kind="sprites"))
        assert not tabs(), "Use an empty dedicated editor"
        path = str(root/"coexist-live.aseprite")
        live = c.call("create_sprite",backend="live",operation=dict(kind="blank",width=8,height=8,file=path))["id"]
        try:
            other = str(root/"session.aseprite")
            h = blank(c,file=other)
            draw(c,h)
            draft = state(c)["draft"]
            fails("recovery directory", c.call, "save_sprite", backend="live", sprite=live,
                  file=draft, overwrite=True)
            fails("65535 UTF-8", c.call, "edit_metadata", backend="live", sprite=live,
                  operation=dict(kind="sprite", data="a"*65536))
            assert not c.call("inspect_sprite", backend="live", sprite=live,
                              operation=dict(kind="info"))["modified"]
            fails("open sprite",c.call,"save_sprite",backend="session",sprite=h,file=path)
            fails("open sprite",c.call,"save_sprite",backend="live",sprite=live,file=other)
            if os.name != "nt":
                alias = root/"alias-live"
                alias.symlink_to(root, target_is_directory=True)
                moved = root/"relocated.aseprite"
                Path(other).rename(moved)
                try:
                    fails("open sprite", c.call, "edit_metadata", backend="live", sprite=live,
                          operation=dict(kind="sprite",filename=str(alias/"session.aseprite")))
                finally:
                    moved.rename(other)
                # A filesystem rename updates ctime, so save the session to a new path.
                c.call("save_sprite",backend="session",sprite=h,file=str(root/"session-copy.aseprite"))
            assert c.call("inspect_sprite",backend="auto",operation=dict(kind="info"))["id"] == live
            assert pixel(c,h) == "#ff2200ff"
            c.call("close_sprite",backend="session",sprite=h,save=True)
        finally:
            c.call("close_sprite",backend="live",sprite=live,discardChanges=True)
        assert not tabs()
    print("Live and Session coexistence passed")


def stress(root, index, n, profile):
    folder=root/str(index)
    folder.mkdir()
    durations=[]
    with shared_client(folder,profile) as c:
        h=blank(c)
        pid=state(c)["pid"]
        displaced=[]
        for i in range(n):
            x, y = i%16, (i//16)%16
            color=f"#{index*100000+i:06x}"
            conflict = i%250 == 125
            if conflict:
                old = Path(state(c)["draft"])
                old.write_bytes(b"external")
                displaced.append(old)
            start=time.monotonic()
            result=draw(c,h,color,x,y)
            assert pixel(c,h,x,y)==color+"ff"
            durations.append(1000*(time.monotonic()-start))
            assert ("recoveryWarning" in result) == conflict
            if conflict:
                new = Path(state(c)["draft"])
                assert new not in displaced and new.is_file() and h in new.name
            if i%50==0:
                for action in ["undo","redo"]:
                    c.call("undo_redo",backend="session",sprite=h,action=action)
                c.call("preview",backend="session",sprite=h,operation=dict(kind="png"))
                assert pixel(c,h,x,y)==color+"ff"
            if i%100==0:
                def edit(tool, **kw):
                    return c.call(tool, backend="session", sprite=h, **kw)
                edit("edit_metadata", operation=dict(kind="properties",action="set",values={"round":i}))
                edit("set_selection", action="rect", rect=bounds(x,y))
                dx = -1 if x else 1
                edit("edit_selection", operation=dict(kind="modify",action="move_content",dx=dx))
                assert pixel(c,h,x+dx,y)==color+"ff"
                edit("undo_redo",action="undo")
                assert pixel(c,h,x,y)==color+"ff"
                edit("set_selection",action="none")
                fails("cel.x",edit,"edit_canvas",operation=dict(kind="resize_bounds",left=32768))
                assert edit("inspect_metadata",operation=dict(kind="properties",action="get"))["properties"]["round"]==i
        assert state(c)["pid"]==pid
        c.call("save_sprite",backend="session",sprite=h,file="final.aseprite")
        c.call("close_sprite",backend="session",sprite=h)
        assert all(p.read_bytes()==b"external" for p in displaced)
        result=c.call("inspect_sprite",backend="batch",sprite="final.aseprite",
                      operation=dict(kind="pixels",format="hex",layer="ink"))["rows"]
        for i in range(max(0,n-256),n):
            assert result[(i//16)%16][i%16]==f"#{index*100000+i:06x}ff"
    assert exited(pid)
    print(f"Client {index}: {n} edit + read pairs, ms p50 {median(durations):.2f}, p95 {quantiles(durations,n=20)[18]:.2f}")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--stress",action="store_true")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="headless 测试 ") as tmp:
        root=Path(tmp).resolve()
        lifecycle(root)
        recovery(root)
        disconnect(root)
        recovery_guards(root)
        save_guards(root)
        native_boundaries(root)
        selection_moves(root)
        worker_state(root)
        if args.live:
            coexist(root)
        if args.stress:
            preview_frames(root)
            profile = root/"stress-profile"
            profile.mkdir()
            with ThreadPoolExecutor(2) as pool:
                results=[pool.submit(stress,root,i,1000,profile) for i in range(2)]
                for result in results:
                    result.result()
            assert len(list((profile/"aseprite-mcp-recovery").glob("*.aseprite"))) == 8
