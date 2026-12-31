"""Real editor boundary cases for the asset workflows."""
import base64
from contextlib import contextmanager
import json
import shutil

from acceptance import bounds, fails, op


@contextmanager
def canvas(c, backend, path, **blank):
    if blank:
        made = c.call("create_sprite", backend=backend, operation=dict(kind="blank", file=str(path), **blank))
    else:
        made = c.call("open_sprite", backend=backend, file=str(path))
    target = dict(backend=backend, sprite=str(path) if backend=="batch" else made["id"])
    try:
        yield target
    finally:
        if backend != "batch":
            c.call("close_sprite", **target, discardChanges=True)


def png_history(c, backend, work, rounds):
    # Batch has no undo history, so use an independent disk write after rollback.
    path = work/"history.png"
    shutil.copyfile(work/"input.png", path)
    original = path.read_bytes()
    failure = op("edit_layers.update", layer="missing", name="never")
    with canvas(c, backend, path) as target:
        for i in range(rounds):
            scope = [dict(target="sprite"), dict(target="layer",layer=1),
                     dict(target="cel",layer=1,frame=1)][i%3]
            props = dict(scope, pluginKey=f"history-{i%3}")
            change = op("edit_metadata.properties", action="set", values={"saved":True}, **props)
            fails("Step 2", c.call, "apply_batch", **target, operations=[change, failure])
            assert path.read_bytes() == original
            if backend != "batch":
                state = c.call("inspect_metadata", **target, operation=dict(kind="properties",action="get",**props))
                assert not state["properties"]
        draw = dict(kind="pixels", layer=1, frame=1, pixels=[dict(x=0,y=0,color="#ffaabb")])
        c.call("draw", **target, operation=draw)
        if backend != "batch":
            c.call("save_sprite", **target)
        assert path.read_bytes() != original
        if backend == "batch":
            return
        for scope in [dict(target="sprite"),dict(target="layer",layer=1),dict(target="cel",layer=1,frame=1)]:
            change = op("edit_metadata.properties",action="set",values={"saved":True},pluginKey="roundtrip",**scope)
            c.call("apply_batch", **target, operations=[change])
            for stage in ["set","redo"]:
                if stage == "redo":
                    c.call("undo_redo", **target, action="redo")
                saved = path.read_bytes()
                fails("Save as .aseprite",c.call,"save_sprite",**target)
                assert path.read_bytes() == saved
                c.call("undo_redo", **target, action="undo")
                c.call("save_sprite", **target)


def visibility(c, backend, work):
    with canvas(c,backend,work/"foot.aseprite",width=8,height=4,frames=3,
                colorMode="indexed",palette=["#000000","#ff0000","#00ff0000","#0000ff80"]) as target:
        for frame,x in enumerate([4,6,7],1):
            c.call("draw", **target, operation=dict(kind="pixels",frame=frame,layer=1,pixels=[
                dict(x=2,y=0,color=1 if frame<3 else 3),dict(x=x,y=0,color=2),dict(x=7,y=1,color=2)]))
        def slide(row):
            return c.call("analyze_frames", **target, operation=dict(kind="foot_slide",layer=1,groundY=row))
        assert slide(0)["contacts"] == [dict(frame=i,x=2) for i in (1,2,3)]
        assert slide(1)["status"] == "unknown"


def timeline(c, backend, work):
    rules = work/"one.json"
    rules.write_text('{"width":9}')
    with canvas(c,backend,work/"poses.aseprite",width=8,height=8,frames=3) as target:
        for n,color in enumerate(["#ff0000","#00ff00","#0000ff"],1):
            c.call("draw", **target, operation=dict(kind="pixels",layer=1,frame=n,pixels=[dict(x=1,y=1,color=color)]))
        for prefix,direction,first in [("back","reverse",3),("out","ping_pong_reverse",3),("in","ping_pong",1)]:
            tag = prefix+"_east"
            c.call("edit_tags_and_slices", **target, operation=dict(kind="add_tag",name=tag,aniDir=direction,
                                                                   **{"from":1,"to":3}))
            args = dict(target,operation=dict(kind="directions",prefix=prefix,directions=4))
            reply = c.rpc("tools/call",dict(name="preview",arguments=args))
            assert not reply.get("isError"), reply
            png, data = reply["content"]
            meta = json.loads(data["text"])
            scale = meta["previewScale"]
            img = work/(prefix+".png")
            img.write_bytes(base64.b64decode(png["data"]))
            for slot,x in [(1,1),(3,6)]:
                row = meta["directions"][slot]
                assert (row["first"],row["last"],row["previewFrame"]) == (1,3,first)
                area = bounds((8*slot+x)*scale+1,scale+1)
                pixel = c.call("inspect_sprite",backend="batch",sprite=str(img),
                    operation=dict(kind="pixels",frame=1,layer=1,format="hex",rect=area))["rows"][0][0]
                assert pixel == ("#0000ffff" if first==3 else "#ff0000ff"), (prefix,slot,pixel)
            for source in [dict(tag=tag), dict(frames=[3,1,2,1,3])]:
                report = c.call("analyze_frames", **target, operation=dict(kind="style",file=str(rules),**source))
                assert report["frameCount"] == report["issueCount"] == 3
                assert sorted(x["frame"] for x in report["issues"]) == [1,2,3]
            report = c.call("analyze_frames", **target,operation=dict(kind="validate",tag=tag))
            assert report["frameCount"] == (3 if direction=="reverse" else 4)
    if backend=="session":
        with canvas(c,backend,work/"long.aseprite",width=1,height=1,frames=258) as target:
            c.call("edit_tags_and_slices",**target,operation=dict(kind="add_tag",name="pong",aniDir="ping_pong",
                                                                **{"from":1,"to":258}))
            report = c.call("analyze_frames", **target,operation=dict(kind="style",tag="pong",file=str(rules)))
            assert report["frameCount"] == report["issueCount"] == 258


def layouts(c, backend, work):
    # Exercise both axes, the previous 16392-wide default and the exact upper bound.
    for stem,w,h,n in [("wide",2049,4,8),("tall",4,1025,65),("limit",1024,4,8),("oversize",8193,1,1)]:
        with canvas(c,backend,work/(stem+".aseprite"),width=w,height=h,frames=n) as target:
            def pack(dest, **opts):
                return c.call("export_assets", **target, operation=dict(kind="pack",engine="unity",file=str(dest),**opts))
            dest = work/stem
            if stem=="oversize":
                fails("cannot fit",pack,dest)
                assert not dest.exists()
                continue
            if stem=="wide":
                for columns in [4,8]:
                    fails("8192", pack, dest, columns=columns)
                    assert not dest.exists()
                c.call("draw", **target, operation=dict(kind="pixels",frame=1,layer=1,pixels=[dict(x=1,y=1,color="#55ff11")]))
            pack(dest)
            descriptor = json.loads((dest/"sprite_00.json").read_text())
            size = descriptor["meta"]["size"]
            assert max(size["w"],size["h"])<=8192 and len(descriptor["frames"])==n
            if stem=="limit":
                assert size["w"] == 8192
            if stem=="wide":
                assert size == {"w":6147,"h":12}
            if stem=="tall":
                assert size["w"]>8*w


def edges(c, backend, work, rounds):
    png_history(c,backend,work,rounds)
    visibility(c,backend,work)
    timeline(c,backend,work)
    layouts(c,backend,work)
    print(backend, "PNG rollback cycles", rounds, "indexed alpha, playback, style and Unity layout checks passed", flush=True)
