"""Review, write back and recover disposable drafts without MCP forms."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import tempfile
import time

from acceptance import SERVER, Client, bounds, fails, read_rpc_line, session, wait_for_editor
from headless import draw, state


def new_file(c, path):
    c.call("create_sprite", backend="batch", operation=dict(
        kind="blank", file=str(path), width=16, height=16, layerName="ink"))
    return path.read_bytes()


def open_draft(c, path):
    result = c.call("open_sprite", backend="session", file=str(path), draft=True)
    assert result["reviewRequired"]
    return dict(backend="session", sprite=result["handle"])


def review(c, target):
    result = c.call("inspect_metadata", **target, operation=dict(kind="snapshot_diff", action="review"))
    assert result["changedFrames"] == [1] and not result["canvasChanged"]
    return result["reviewId"]


def read(c, **target):
    return c.call("inspect_sprite", **target, operation=dict(kind="pixels", layer="ink",
        frame=1, format="hex", rect=bounds(0, 0)))["rows"][0][0]


def moved_sources(c, root, mode, count):
    stroke = dict(kind="pixels", frame=1, layer="ink", pixels=[dict(x=0,y=0,color="#119933")])
    for i in range(count):
        path = root / f"{mode}-{i}.aseprite"
        moved = path.with_suffix(".moved.aseprite")
        fresh = path.with_suffix(".rescued.aseprite")
        original = new_file(c, path)
        if i % 2:
            os.link(path, moved)
        t = open_draft(c, path) if mode == "session" else dict(
            backend="live", sprite=c.call("open_sprite", backend="live", file=str(path))["id"])
        try:
            c.call("draw", **t, operation=stroke)
            if i % 2:
                path.unlink()
            else:
                # The protected identity must follow a successful publication.
                args = dict(reviewId=review(c,t)) if mode == "session" else {}
                c.call("save_sprite", **t, **args)
                original = path.read_bytes()
                path.rename(moved)
                path.write_bytes(b"external")
            if mode == "session":
                draw(c,t["sprite"],x=1)
                recovery = Path(state(c)["draft"])
                fails("changed on disk",review,c,t)
            for dest in (moved,path):
                fails("open sprite",c.call,"export_assets",**t,operation=dict(kind="image",file=str(dest)))
            fails("open sprite",c.call,"draw",backend="batch",sprite=str(moved),operation=stroke)
            if mode == "live":
                fails("open sprite",c.call,"save_sprite",**t,file=str(moved),overwrite=True)
            else:
                assert recovery.exists()
                fails("open sprite",c.call,"save_sprite",**t,file=str(moved))
            c.call("save_sprite",**t,file=str(fresh))
            assert moved.read_bytes() == original and fresh.exists()
            assert not path.exists() if i % 2 else path.read_bytes() == b"external"
            if mode == "session":
                assert not recovery.exists()
        finally:
            c.call("close_sprite", **t, discardChanges=True)
        assert read(c,backend="batch",sprite=str(fresh)) == "#119933ff"
    print(mode,count,"moved originals, hard links, replacement names and rescue copies passed")


def symlink_sources(c, root, mode, count):
    for i in range(count):
        path = root / f"link-{mode}-{i}.aseprite"
        original = new_file(c,path)
        link = path.with_suffix(".alias.aseprite")
        link.symlink_to(path)
        opened = c.call("open_sprite",backend=mode,file=str(link))
        t = dict(backend=mode,sprite=opened["id"])
        stroke = dict(kind="pixels",frame=1,layer="ink",pixels=[dict(x=0,y=0,color="#abcd33")])
        try:
            c.call("draw",**t,operation=stroke)
            link.unlink()
            if mode == "live":
                draft = open_draft(c,path)
                try:
                    draw(c,draft["sprite"])
                    fails("open sprite",c.call,"save_sprite",**draft,reviewId=review(c,draft))
                    assert Path(state(c)["draft"]).exists()
                finally:
                    c.call("close_sprite",**draft,discardChanges=True)
            moved = path.with_suffix(".moved.aseprite")
            path.rename(moved)
            fails("open sprite",c.call,"draw",backend="batch",sprite=str(moved),operation=stroke)
            for dest in (path,moved,link):
                fails("open sprite",c.call,"export_assets",**t,operation=dict(kind="image",file=str(dest)))
            assert moved.read_bytes()==original and not path.exists() and not link.exists()
            assert read(c,**t)=="#abcd33ff"
        finally:
            c.call("close_sprite",**t,discardChanges=True)
    print(mode,count,"removed symlinks preserved both paths and moved source identities")


def tile_review(c,root,count):
    path = root / "tile-review.aseprite"
    new_file(c,path)
    disk = dict(backend="batch",sprite=str(path))
    c.call("edit_layers",**disk,operation=dict(kind="add",type="tilemap",name="map",tileSize=dict(width=4,height=4)))
    c.call("edit_tiles",**disk,operation=dict(kind="tileset",action="add_tile",tileset=1))
    t = open_draft(c,path)
    attrs = dict(kind="properties",target="tile",tileset=1,index=1)
    def diff():
        return c.call("inspect_metadata",**t,operation=dict(kind="snapshot_diff",action="review"))
    try:
        assert not diff()["metadataChanged"]
        for i in range(count):
            values = {} if i%2 else {"collision":"solid"}
            c.call("edit_metadata",**t,operation=dict(**attrs,action="replace",values=values))
            report = diff()
            assert report["metadataChanged"] and not report["changedFrames"], report
            assert not report["layerChanges"]["count"] and not report["paletteChanged"]
            c.call("save_sprite",**t,reviewId=report["reviewId"])
            assert not diff()["metadataChanged"]
            assert c.call("inspect_metadata",**disk,operation=dict(**attrs,action="get"))["properties"]==values
    finally:
        c.call("close_sprite",**t,discardChanges=True)
    print(count,"tile property changes reviewed and read back from disk")


def review_details(c, root):
    path = root / "hidden.aseprite"
    new_file(c, path)
    disk = dict(backend="batch", sprite=str(path))
    c.call("apply_batch", **disk, operations=[
        dict(tool="edit_layers.add", args=dict(name="hidden")),
        dict(tool="draw.pixels", args=dict(layer="hidden",frame=1,pixels=[dict(x=0,y=0,color="#112233")])),
        dict(tool="edit_layers.update", args=dict(layer="hidden",visible=False))])
    t = open_draft(c, path)
    def diff():
        return c.call("inspect_metadata", **t, operation=dict(kind="snapshot_diff",action="review"))
    clean = diff()
    assert clean["layerChanges"]["count"] == 0 and not clean["paletteChanged"] and not clean["metadataChanged"], clean
    draw(c,t["sprite"],"#ff550000")
    transparent = diff()
    entry = transparent["layerChanges"]["entries"][0]
    assert not transparent["changedFrames"] and entry["celsChanged"] and not entry["changedFields"], transparent
    c.call("undo_redo",**t,action="undo")
    assert not diff()["layerChanges"]["count"]
    c.call("edit_layers",**t,operation=dict(kind="update",layer="ink",editable=False,opacity=127,data="notes"))
    entry = diff()["layerChanges"]["entries"][0]
    assert entry["changedFields"] == ["data","editable","opacity"] and not entry["celsChanged"], entry
    assert entry["before"]["data"] is None and entry["after"]["data"] == "notes"
    assert entry["before"]["editable"] and entry["after"]["editable"] is False
    assert entry["before"]["opacity"] == 255 and entry["after"]["opacity"] == 127
    c.call("undo_redo",**t,action="undo")
    c.call("edit_layers",**t,operation=dict(kind="add",type="group",name="empty",data="x"*513))
    entry = diff()["layerChanges"]["entries"][-1]
    assert entry["before"] is None and not entry["celsChanged"] and "data" in entry["omittedFields"], entry
    assert "data" not in entry["after"]
    c.call("undo_redo",**t,action="undo")
    assert not diff()["layerChanges"]["count"]
    c.call("draw", **t, operation=dict(kind="pixels", layer="hidden", frame=1,
                                       pixels=[dict(x=0,y=0,color="#123456")]))
    hidden = diff()
    assert not hidden["changedFrames"] and hidden["layerChanges"]["entries"][0]["celsChanged"]
    c.call("remove_content", **t, operation=dict(kind="layer",layer="hidden"))
    removed = diff()
    layers = removed["layerChanges"]
    assert (layers["before"],layers["after"],layers["count"]) == (2,1,1)
    assert layers["entries"][0]["before"]["name"] == "hidden" and layers["entries"][0]["after"] is None
    assert not removed["changedFrames"] and removed["limitations"]
    c.call("edit_layers", **t, operation=dict(kind="update",layer="ink",name="base",visible=False))
    c.call("edit_palette", **t, operation=dict(kind="entries",action="add",colors=["#abcd01"]))
    c.call("edit_metadata", **t, operation=dict(kind="sprite",data="review note"))
    report = diff()
    assert report["metadataChanged"] and report["paletteChanged"] and not report["changedFrames"]
    slot = report["layerChanges"]["entries"][0]
    assert slot["before"]["name"] == "ink" and slot["after"]["name"] == "base" and not slot["after"]["visible"]
    fails("stale reviewId", c.call, "save_sprite", **t, reviewId=removed["reviewId"])
    c.call("close_sprite", **t, discardChanges=True)

    for w,h,n in [(1024,1024,9), (8,8,513), (2050,2050,1)]:
        path = root / f"timeline-{n}.aseprite"
        c.call("create_sprite", backend="batch", operation=dict(
            kind="blank", file=str(path), width=w, height=h, frames=n, layerName="ink"))
        t = open_draft(c, path)
        c.call("draw", **t, operation=dict(kind="pixels",layer="ink",frame=n,
                                           pixels=[dict(x=w-1,y=h-1,color="#010203")]))
        report = diff()
        assert report["changedFrames"] == [n], report
        comparison = c.call("inspect_metadata", **t, operation=dict(
            kind="snapshot_diff",action="compare",file=str(path)))
        assert comparison == {k:v for k,v in report.items() if k!="reviewId"}
        c.call("save_sprite", **t, reviewId=report["reviewId"])
        assert not diff()["changedFrames"]
        c.call("close_sprite", **t)
    print("hidden content, layer and metadata summaries, long timelines and tiled comparisons passed")


def duplicate_writes(c, target, key):
    """Submit the same reviewed save twice before reading either reply."""
    ids = {c.idx + 1, c.idx + 2}
    c.idx += 2
    params = dict(name="save_sprite", arguments=dict(**target, reviewId=key))
    requests = [dict(jsonrpc="2.0", id=i, method="tools/call", params=params) for i in ids]
    c.p.stdin.write(b"".join(json.dumps(r).encode() + b"\n" for r in requests))
    deadline = time.monotonic() + c.rpc_timeout(params)
    replies = []
    while ids:
        msg = json.loads(read_rpc_line(c.p.stdout, c.pending, deadline))
        if "id" not in msg:
            continue
        assert "method" not in msg and "result" in msg, msg
        ids.remove(msg["id"])
        replies.append(msg["result"])
    errors = [r for r in replies if r.get("isError")]
    assert len(errors) == 1 and "stale reviewId" in errors[0]["content"][-1]["text"], replies


def exercise(server, root, count):
    path = root / "original.aseprite"
    alternative = root / "alternative.aseprite"
    with session(server, root, False) as c:
        original = new_file(c, path)
        fails("requires backend=session", c.call, "open_sprite", file=str(path), draft=True, backend="batch")
        target = open_draft(c, path)
        handle = target["sprite"]
        draw(c, handle)
        recovery = Path(state(c)["draft"])
        assert recovery.exists() and path.read_bytes() == original
        fails("requires review", c.call, "save_sprite", **target)
        fails("requires review", c.call, "close_sprite", **target, save=True)
        fails("open sprite", c.call, "save_sprite", **target, file=str(path))
        fails("requires review", c.call, "save_sprite", **target, file=str(path), overwrite=True)
        fails("requires review", c.call, "save_sprite", **target, file=str(path), copy=True)
        fails("-32602", c.call, "save_sprite", **target, _approved=True)
        fails("open sprite", c.call, "draw", backend="batch", sprite=str(path),
              operation=dict(kind="pixels", pixels=[dict(x=0, y=0, color="#abcdef")]))
        stale = review(c, target)
        c.call("undo_redo", **target, action="undo")
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=stale)
        c.call("undo_redo", **target, action="redo")
        stale = review(c, target)
        draw(c, handle, x=2)
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=stale)
        stale = review(c, target)
        key = review(c, target)
        assert key != stale
        c.call("export_assets", **target, operation=dict(kind="image",file=str(root/"review.png")))
        c.call("manage_snapshots", **target, action="create", file=str(root/"checkpoint.aseprite"))
        assert (root/"review.png").is_file() and (root/"checkpoint.aseprite").is_file()
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=stale)
        for extra in [dict(file=str(alternative)), dict(copy=False), dict(overwrite=True)]:
            fails("without file", c.call, "save_sprite", **target, reviewId=key, **extra)
        for mode in ("auto", "live", "batch"):
            fails("requires backend=session", c.call, "save_sprite", backend=mode, sprite=str(path), reviewId=key)
        fails("stale session handle", c.call, "save_sprite", backend="session", sprite="wrong", reviewId=key)
        assert path.read_bytes() == original and recovery.exists() and not alternative.exists()
        assert c.call("save_sprite", **target, reviewId=key)["reviewRequired"]
        assert read(c, backend="batch", sprite=str(path)) == "#ff2200ff"
        for i in range(count):
            color = "#1166aa" if i % 2 == 0 else "#abcdef"
            draw(c, handle, color)
            key = review(c, target)
            assert read(c, **target) == color+"ff"
            duplicate_writes(c, target, key)
            assert not recovery.exists()
            fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
            fails("requires review", c.call, "save_sprite", **target)
            assert read(c, backend="batch", sprite=str(path)) == color+"ff"
        draw(c, handle, "#020304")
        key = review(c, target)
        path.write_bytes(original)
        fails("changed on disk", c.call, "save_sprite", **target, reviewId=key)
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
        fails("changed on disk", review, c, target)
        assert path.read_bytes() == original
        c.call("save_sprite", **target, file=str(alternative))
        assert not state(c)["reviewRequired"]
        c.call("close_sprite", **target)
        assert read(c, backend="batch", sprite=str(alternative)) == "#020304ff"
        target = open_draft(c, path)
        draw(c, target["sprite"])
        fails("already exists", c.call, "save_sprite", **target, file=str(alternative))
        key = review(c, target)
        path.write_bytes(alternative.read_bytes())
        fails("changed on disk", c.call, "save_sprite", **target, reviewId=key)
        c.call("close_sprite", **target, discardChanges=True)
        assert path.read_bytes() == alternative.read_bytes()
        print("revisions, Save As, conflicts and", count, "concurrent duplicate pairs passed")

    unchanged = path.read_bytes()
    profile = root / "profile"
    profile.mkdir()
    settings = dict(ASEPRITE_USER_DIR=str(profile), ASEPRITE_USER_FOLDER=str(profile))
    with closing(Client(server, root, False, settings)) as c:
        target = open_draft(c, path)
        draw(c, target["sprite"])
        key = review(c, target)
        backup = Path(state(c)["draft"])
        assert backup.exists()
        # End this MCP connection without closing the document.
    with closing(Client(server, root, False, settings)) as c:
        assert str(backup) in state(c)["recoveryFiles"]
        fails("expired", c.call, "save_sprite", **target, reviewId=key)
        target = open_draft(c, path)
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
        c.call("close_sprite", **target, discardChanges=True)
        assert path.read_bytes() == unchanged
        print("disconnect after review retained recovery and invalidated the old ID")


def disconnected_bridge(server, root):
    path = root / "disconnected.aseprite"
    # Reserve the port so another editor cannot accidentally join the test.
    with socket.socket() as guard:
        guard.bind(("127.0.0.1", 0))
        guard.listen()
        with session(server, root, False, {"ASEPRITE_MCP_PORT": str(guard.getsockname()[1])}) as c:
            original = new_file(c, path)
            target = open_draft(c, path)
            draw(c, target["sprite"])
            key = review(c, target)
            fails("Live disconnected", c.call, "save_sprite", **target, reviewId=key)
            fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
            assert path.read_bytes() == original and Path(state(c)["draft"]).exists()
            c.call("close_sprite", **target, discardChanges=True)
            assert path.read_bytes() == original
            print("disconnected Live blocked publication, discard retained original")


def live_conflicts(server, root, count):
    path = root / "conflict-original.aseprite"
    def replace(dest,external):
        deadline = time.monotonic()+6
        while not dest.exists():
            if time.monotonic()>deadline:
                raise TimeoutError("Live Save As did not publish")
            time.sleep(0.0002)
        os.replace(external,dest)

    with ThreadPoolExecutor(1) as pool, session(server,root,True) as c:
        assert wait_for_editor(c)
        assert not c.call("inspect_editor",backend="live",operation=dict(kind="sprites"))
        original = new_file(c,path)
        t = dict(backend="live",sprite=c.call("open_sprite",backend="live",file=str(path))["id"])
        try:
            c.call("draw",**t,operation=dict(kind="pixels",layer="ink",frame=1,pixels=[dict(x=0,y=0,color="#ff7711")]))
            for i in range(count):
                dest = root / f"conflict-{i}.aseprite"
                external = root / "external-replacement.aseprite"
                external.write_bytes(original)
                pending = pool.submit(replace,dest,external)
                fails("changed on disk",c.call,"save_sprite",**t,file=str(dest))
                pending.result()
                info = c.call("inspect_sprite",**t,operation=dict(kind="info"))
                assert info["modified"] and info["saveConflict"] and read(c,**t)=="#ff7711ff"
                fails("Save conflict",c.call,"close_sprite",**t)
                fails("Save conflict",c.call,"close_sprite",**t,save=True)
                for protected in (path,dest):
                    fails("open sprite",c.call,"export_assets",**t,operation=dict(kind="image",file=str(protected)))
                    assert protected.read_bytes()==original
        except BaseException:
            c.call("close_sprite",**t,discardChanges=True)
            raise
    # The tab outlives its stdio connection. The next client must still see the conflict.
    with session(server,root,True) as c:
        assert wait_for_editor(c)
        try:
            fails("Save conflict",c.call,"close_sprite",**t)
            fresh = root / "live-rescue.aseprite"
            fails("Save conflict",c.call,"save_sprite",**t,file=str(fresh),overwrite=True)
            c.call("save_sprite",**t,file=str(fresh))
            info = c.call("inspect_sprite",**t,operation=dict(kind="info"))
            assert not info["modified"] and not info.get("saveConflict")
            assert read(c,backend="batch",sprite=str(fresh))=="#ff7711ff"
            assert all((root/f"conflict-{i}.aseprite").read_bytes()==original for i in range(count))
        except BaseException:
            c.call("close_sprite",**t,discardChanges=True)
            raise
        c.call("close_sprite",**t)
        print(count,"Live replacements blocked close across reconnect, rescue passed")


def coexist(server, root, count=2):
    path = root / "live.aseprite"

    with session(server, root, True) as c:
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
        moved_sources(c,root,"live",count)
        symlink_sources(c,root,"live",count)
        before = new_file(c, path)
        live = dict(backend="live", sprite=c.call("open_sprite", backend="live", file=str(path))["id"])
        try:
            c.call("draw", **live, operation=dict(kind="pixels", pixels=[dict(x=0, y=0, color="#333333")]))
            target = open_draft(c, path)
            try:
                assert read(c, **target) is None
                draw(c, target["sprite"])
                key = review(c, target)
                fails("open sprite", c.call, "save_sprite", **target, reviewId=key)
                fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
                assert path.read_bytes() == before and read(c, **live) == "#333333ff"
                assert read(c, **target) == "#ff2200ff"
            finally:
                c.call("close_sprite", **target, discardChanges=True)
        finally:
            c.call("close_sprite", **live, discardChanges=True)
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
        target = open_draft(c, path)
        try:
            draw(c, target["sprite"])
            c.call("save_sprite", **target, reviewId=review(c, target))
            assert read(c, backend="batch", sprite=str(path)) == "#ff2200ff"
        finally:
            c.call("close_sprite", **target, discardChanges=True)
        print("unsaved Live tab, disk original and isolated draft verified")


def discover(server, root):
    path = root / "discover.aseprite"
    with session(server, root, False, discover=True) as c:
        original = new_file(c, path)
        target = open_draft(c, path)
        draw(c, target["sprite"])
        key = review(c, target)
        assert path.read_bytes() == original
        c.call("save_sprite", **target, reviewId=key)
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
        c.call("close_sprite", **target)
        assert read(c, backend="batch", sprite=str(path)) == "#ff2200ff"
        print("server/discover review and writeback passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--stress", action="store_true")
    parser.add_argument("--lazy", action="store_true", help="Use initialize only through mcp-lazy")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    with tempfile.TemporaryDirectory(prefix="ase-review-") as folder:
        root = Path(folder).resolve()
        exercise(opts.server.absolute(), root, 100 if opts.stress else 2)
        with session(opts.server.absolute(), root, False) as c:
            review_details(c, root)
            tile_review(c,root,20 if opts.stress else 2)
            symlink_sources(c,root,"session",20 if opts.stress else 2)
            moved_sources(c,root,"session",20 if opts.stress else 2)
        disconnected_bridge(opts.server.absolute(), root)
        if not opts.lazy:
            discover(opts.server.absolute(), root)
        if opts.live:
            coexist(opts.server.absolute(), root, 10 if opts.stress else 2)
            live_conflicts(opts.server.absolute(),root,10 if opts.stress else 1)
