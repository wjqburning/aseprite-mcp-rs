"""Preservation checks using native files and the real editor."""
import json
import os
import struct
import zlib

from acceptance import bounds, fails, op
from asset_edges import canvas


def stamp(path):
    s = path.stat()
    return s.st_ino, s.st_mtime_ns, path.read_bytes()


def history(c, backend, work, rounds):
    path = work/"guard.aseprite"
    with canvas(c, backend, path, width=4, height=4, frames=2) as target:
        def batch(*steps):
            return c.call("apply_batch", **target, operations=list(steps))["steps"]

        def state():
            info = c.call("inspect_sprite", **target, operation=dict(kind="info"))
            return info["undoSteps"], info["redoSteps"], info["modified"]

        paint = op("draw.pixels", layer=1, frame=1, pixels=[dict(x=1, y=1, color="#ff0000")])
        if backend != "batch":
            batch(paint)
            c.call("undo_redo", **target, action="undo")
            assert state()[1] == 1
        base = state()
        disk = stamp(path)
        read = op("inspect_metadata.properties", action="get")
        timing = op("edit_animation.repair", changes=[dict(frame=1, expectedMs=20, durationMs=100)])
        for _ in range(rounds):
            assert not batch(read)[0]["result"]["properties"]
            assert batch(read, timing)[1]["result"]["applied"] == 0
            assert stamp(path) == disk
        for bad in (None, [1, None], {"child":None}, [], 2**63, -(2**63)-1, 2**64+1, 2**64+2):
            fails("-32602", batch, paint, op("edit_metadata.properties", action="replace", values={"v":bad}))
            fails("-32602", c.call, "edit_metadata", **target,
                  operation=dict(kind="properties", action="set", values={"v":bad}))
        assert state() == base and stamp(path) == disk
        if backend != "batch":
            c.call("undo_redo", **target, action="redo")
            pixels = c.call("inspect_sprite", **target, operation=dict(
                kind="pixels", layer=1, frame=1, rect=bounds(1,1), format="hex"))
            assert pixels["rows"] == [["#ff0000ff"]]
        # A no-op must not suppress the save of a preceding real edit.
        batch(op("edit_metadata.properties", action="set", values={"keep":7}), timing)
        assert batch(read)[0]["result"]["properties"] == {"keep":7}
        fails("-32602", batch, op("edit_metadata.properties", action="replace", values={"keep":None}))
        assert batch(read)[0]["result"]["properties"] == {"keep":7}


def property_checks(c, backend, work, rounds):
    path = work/"numbers.aseprite"
    key = backend+"-overflow"
    value = {"limits":[-(2**63), 2**63-1], "nested":{"ok":False, "ratio":1.75}}
    scope = dict(pluginKey="test", target="layer", layer=1)

    def prop(action, **kw):
        return op("edit_metadata.properties", action=action, **scope, **kw)

    with canvas(c,backend,path,width=4,height=4) as target:
        def batch(*steps, **kw):
            return c.call("apply_batch", **target, operations=list(steps), **kw)["steps"]

        def history_state():
            info = c.call("inspect_sprite", **target, operation=dict(kind="info"))
            return (info["modified"], info["undoSteps"], info["redoSteps"])

        same = prop("set", values=value)
        empty = prop("set", values={})
        missing = prop("delete", keys=["absent"])
        replace = prop("replace", values=value)
        read = op("inspect_metadata.properties", action="get", **scope)
        # An invalid request cannot reserve an ID or alter an earlier receipt.
        disk = stamp(path)
        for i in range(rounds):
            n = 2**64 + i + 1
            fails("-32602", batch, same, prop("replace", values={"ids":[n]}), requestId=key)
        assert c.call("get_status",requestId=key)["state"] == "unknown" and stamp(path)==disk
        first = batch(same,requestId=key)
        assert first[0]["result"]["properties"] == value
        assert first == batch(same,requestId=key)
        fails("-32602", batch, prop("set",values={"x":-(2**63)-1}),requestId=key)
        assert c.call("get_status",requestId=key)["state"] == "completed"
        if backend!="batch":
            c.call("save_sprite", **target)
            batch(op("draw.pixels",layer=1,frame=1,pixels=[dict(x=0,y=0,color="#ff0000")]))
            c.call("undo_redo", **target, action="undo")
            assert history_state()[2] == 1
        before = history_state(), stamp(path)
        for step in (empty, missing, same, replace):
            result = c.call("edit_metadata",**target,operation=dict(kind="properties",**step["args"]))
            assert result["properties"] == value
        for _ in range(rounds):
            result = batch(empty, same, missing, replace, read)
            assert all(item["result"]["properties"]==value for item in result)
        assert before == (history_state(),stamp(path))
        if backend!="batch":
            c.call("undo_redo",**target,action="redo")
            assert c.call("inspect_sprite",**target,operation=dict(
                kind="pixels",layer=1,frame=1,rect=bounds(0,0),format="hex"))["rows"] == [["#ff0000ff"]]
        # Evaluate sequentially even if the final operation matched the initial state.
        result = batch(same, prop("set",values={"temp":True}), replace,
                       prop("delete",keys=["nested"]), same)
        assert result[1]["result"]["properties"] == dict(value,temp=True)
        assert result[2]["result"]["properties"] == value
        assert "nested" not in result[3]["result"]["properties"]
        assert result[4]["result"]["properties"] == value
        if backend!="batch":
            c.call("save_sprite", **target)
    assert c.call("inspect_metadata",backend="batch",sprite=str(path),
                  operation=dict(kind="properties",action="get",**scope))["properties"] == value

    # A re-encode can strip ancillary PNG chunks, even with identical pixels.
    png = work/"comment.png"
    data = (work/"input.png").read_bytes()
    chunk = b"tEXtComment\0preserve this note"
    png.write_bytes(data[:33]+struct.pack(">I",len(chunk)-4)+chunk+
                    struct.pack(">I",zlib.crc32(chunk))+data[33:])
    disk = stamp(png)
    with canvas(c,backend,png) as target:
        before = history_state()
        for _ in range(rounds):
            batch(empty, missing, prop("replace", values={}))
            assert stamp(png)==disk
        assert history_state()==before


def move_checks(c, backend, work, rounds):
    path = work/"timeline.aseprite"
    with canvas(c,backend,path,width=4,height=4,frames=4) as target:
        def batch(*steps):
            return c.call("apply_batch",**target,operations=list(steps))

        def move(src,dest):
            return op("edit_frames.move",**{"from":src,"to":dest})

        def tag(name,a,b):
            return op("edit_tags_and_slices.add_tag",name=name,data=name,**{"from":a,"to":b})

        def ranges():
            info = c.call("inspect_sprite",**target,operation=dict(kind="info"))
            assert all(t["data"]==t["name"] for t in info["tags"])
            return {t["name"]:(t["from"],t["to"]) for t in info["tags"]}

        batch(tag("east",1,1),tag("north",2,2),tag("both",1,2),tag("all",1,4),
              op("edit_animation_tracks.anchors",action="set",name="foot",points=[dict(frame=1,x=1,y=2)]),
              op("edit_animation_tracks.events",action="set",name="hit",events=[dict(frame=2)]),
              op("edit_frames.set_duration",frame=1,durationMs=73))
        initial = dict(east=(1,1),north=(2,2),both=(1,2),all=(1,4))
        moved = dict(initial,east=(2,2),north=(1,1))
        assert ranges()==initial
        disk = stamp(path)
        for step in [move(1,4),move(4,2)]:
            fails("split tag",batch,move(1,2),step)
            assert ranges()==initial and stamp(path)==disk
        for _ in range(rounds):
            batch(move(1,2))
            assert ranges()==moved
            batch(move(2,1))
            assert ranges()==initial
        c.call("edit_frames",**target,operation=dict(kind="move",**{"from":1,"to":2}))
        assert ranges()==moved
        if backend!="batch":
            c.call("undo_redo",**target,action="undo")
            assert ranges()==initial
            c.call("undo_redo",**target,action="redo")
            assert ranges()==moved
            c.call("save_sprite",**target)
    target = dict(backend="batch",sprite=str(path))
    assert ranges()==moved
    dest = work/"moved"
    c.call("export_assets",**target,operation=dict(kind="pack",file=str(dest)))
    sheet = json.loads((dest/"sprite_00.json").read_text())
    assert {clip["name"]:clip["cells"] for clip in sheet["clips"]} == {
        "east":[1],"north":[0],"both":[0,1],"all":[0,1,2,3]}
    a,b = sheet["frames"][:2]
    assert a["events"]==[dict(name="hit")] and b["durationMs"]==73
    assert b["anchors"]["foot"]==dict(x=1,y=2)


def reference_paths(c, backend, work):
    path = work/"input.png"
    alias = work/"linked-reference.png"
    os.link(path,alias)
    before = stamp(path)
    with canvas(c,backend,path) as target:
        for image in [path,alias]:
            ref = dict(kind="reference", file=str(image), layer=1, frame=1,
                       width=16, height=16, palette=["#ff0000"])
            fails("distinct", c.call, "draw", **target, operation=ref)
            if backend == "live":
                fails("distinct", c.call, "draw", backend=backend, operation=ref)
        assert not c.call("inspect_sprite", **target, operation=dict(kind="info"))["modified"]
        assert stamp(path) == stamp(alias) == before


def namespaces(c, backend, work):
    path = work/"properties.aseprite"
    with canvas(c, backend, path, width=4, height=4, frames=1) as target:
        def batch(*steps):
            return c.call("apply_batch", **target, operations=list(steps))["steps"]
        value = {"nested":{"labels":["left","right"],"scale":1.75,"valid":False}}
        def props(scope, frame, tag, key):
            ref = dict(target="tag",tag=tag) if scope=="tag" else dict(target="cel",layer=1,frame=frame)
            if key:
                ref["pluginKey"] = key
            return ref
        batch(op("draw.pixels", layer=1,frame=1,pixels=[dict(x=1,y=1,color="#ff0000")]),
              op("edit_tags_and_slices.add_tag", name="walk_east", **{"from":1,"to":1}))
        batch(*(op("edit_metadata.properties",action="set",values=value,**props(scope,1,"walk_east",key))
                for key in [None,"qa","扩展"] for scope in ["tag","cel"]))
        c.call("edit_animation", **target, operation=dict(kind="directions",prefix="walk",directions=4,generate=["west"]))
        batch(op("edit_metadata.properties",action="set",values=value,**props("tag",1,"walk_east","new")),
              op("edit_animation.mirror",tag="walk_east",newTag="copy"))
        if backend != "batch":
            c.call("save_sprite", **target)
    for frame, tag in enumerate(["walk_east","walk_west","copy"],1):
        for scope in ["tag","cel"]:
            for key in [None,"qa","扩展"] + (["new"] if scope=="tag" and tag=="copy" else []):
                read = dict(kind="properties", action="get", **props(scope,frame,tag,key))
                actual = c.call("inspect_metadata", backend="batch",sprite=str(path),operation=read)
                assert actual["properties"] == value, (frame, tag, key, actual)


def palette_chunks(data):
    end = 128 + struct.unpack_from("<I",data,128)[0]
    at = 144
    while at < end:
        size, kind = struct.unpack_from("<IH",data,at)
        assert size >= 6 and at+size <= end
        if kind in (4,17,0x2019):
            yield data[at:at+size]
        at += size


def indexed(c, backend, work, rounds):
    # Aseprite Lua can only set the first palette. Insert a second native
    # palette key at frame 2 using a chunk from the same editor version.
    def make(name, colors):
        file = work/(name+".aseprite")
        with canvas(c,"batch",file,width=4,height=4,frames=3,colorMode="indexed",
                    palette=["#000000"]+colors) as target:
            c.call("apply_batch", **target, operations=[
                op("draw.pixels",layer=1,frame=i,pixels=[dict(x=i,y=1,color=1)]) for i in range(1,4)])
        return file.read_bytes()
    red, green, blue = "#ff0000","#00ff00","#0000ff"
    data = make("red",[red,green])
    pos = 128+struct.unpack_from("<I",data,128)[0]
    def fixture(name, colors):
        chunks = list(palette_chunks(make(name,colors)))
        assert chunks
        extra = b"".join(chunks)
        buf = bytearray(data[:pos+16]+extra+data[pos+16:])
        for at,fmt,inc in [(0,"<I",len(extra)),(pos,"<I",len(extra)),(pos+6,"<H",len(chunks)),
                           (pos+12,"<I",len(chunks))]:
            count = struct.unpack_from(fmt,buf,at)[0]
            if at!=pos+12 or count:
                struct.pack_into(fmt,buf,at,count+inc)
        return buf
    indexed_edits(c,backend,work,rounds,fixture("swapped",[green,red]),fixture("missing",[blue,green]))
    for possible, colors in [(False,[green,blue]),(True,[green,red])]:
        image = fixture("alternate"+str(possible),colors)
        for mirror in (False,True):
            path = work/f"indexed-{possible}-{mirror}.aseprite"
            path.write_bytes(image)
            with canvas(c,backend,path) as target:
                if mirror:
                    c.call("edit_tags_and_slices",**target,operation=dict(
                        kind="add_tag",name="run_east",**{"from":1,"to":1}))
                def edit():
                    if mirror:
                        return c.call("edit_animation",**target,operation=dict(
                            kind="directions",prefix="run",directions=4,generate=["west"]))
                    return c.call("apply_batch",**target,operations=[op("edit_frames.move",**{"from":1,"to":3})])
                def info():
                    return c.call("inspect_sprite",**target,operation=dict(kind="info"))
                initial = info()
                assert initial["palettes"] == 2
                before = stamp(path)
                if not possible:
                    fails("exact palette match",edit)
                    assert stamp(path)==before and info()["undoSteps"]==initial["undoSteps"]
                    assert info()["frames"]==3
                    continue
                edit()
                if backend!="batch":
                    c.call("save_sprite",**target)
            actual = indexed_rows(c,path)
            expected = [[1,255,0],[2,0,255],[3,0,255],[2,255,0]] if mirror else [[2,0,255],[3,0,255],[1,255,0]]
            assert actual==expected,(mirror,actual)


def indexed_rows(c,path):
    return c.call("run_lua",backend="batch",sprite=str(path),mutates=False,code="""
        local s,out=app.sprite,{}
        for i=1,#s.frames do
          local img=Image(4,4,ColorMode.RGB)
          img:clear()
          img:drawSprite(s,i)
          local row={}
          for x=0,3 do
            local p=img:getPixel(x,1)
            if app.pixelColor.rgbaA(p)>0 then
              assert(app.pixelColor.rgbaA(p)==255 and app.pixelColor.rgbaB(p)==0)
              row[#row+1]=x
              row[#row+1]=app.pixelColor.rgbaR(p)
              row[#row+1]=app.pixelColor.rgbaG(p)
            end
          end
          out[i]=#row==0 and "empty" or row
        end
        return out""")


def indexed_edits(c, backend, work, rounds, swapped, missing):
    def info():
        s = c.call("inspect_sprite",**target,operation=dict(kind="info"))
        return [s[k] for k in ("frames","undoSteps","redoSteps","modified","frameDurationsMs")]

    def insert(**kw):
        return c.call("apply_batch",**target,operations=[
            op("edit_frames.set_duration",frame=1,durationMs=1003),op("edit_frames.add",**kw)])

    def delete(frames):
        return c.call("remove_content",**target,operation=dict(kind="frames",frames=frames))

    path = work/"no-match.aseprite"
    path.write_bytes(missing)
    with canvas(c,backend,path) as target:
        first,disk = info(),stamp(path)
        for _ in range(rounds):
            fails("exact palette match",insert,at=1,empty=True)
            fails("exact palette match",delete,[1])
            assert stamp(path)==disk
        fails("exact palette match",insert,at=4,copyFrom=1)
        assert info()==first and stamp(path)==disk

    # Render after reopening so checking an unchanged index under the wrong
    # palette cannot pass. Each source frame has a different x position.
    red,green = [1,255,0],[2,0,255]
    last = [3,0,255]
    for name,edit,expected in [
        ("empty",lambda: insert(at=1,empty=True),["empty",red,green,last]),
        ("copies",lambda: insert(at=1,copyFrom=2,count=2),[green,green,red,green,last]),
        ("append",lambda: insert(at=4,copyFrom=1),[red,green,last,red]),
        ("delete",lambda: delete([1]),[green,last]),
        ("multiple",lambda: delete([1,2]),[last]),
    ]:
        path = work/f"timeline-{name}.aseprite"
        path.write_bytes(swapped)
        with canvas(c,backend,path) as target:
            before = info()
            edit()
            assert info()[0]==len(expected)
            if backend!="batch":
                c.call("undo_redo",**target,action="undo")
                assert info()[4]==before[4] and path.read_bytes()==swapped
                c.call("undo_redo",**target,action="redo")
                c.call("save_sprite",**target)
        actual = indexed_rows(c,path)
        assert actual==expected,(name,actual)
    print(backend,rounds,"indexed insert/delete rollback pairs, copies and saved colors passed")


def safety(c,backend,work,rounds):
    history(c,backend,work,rounds)
    property_checks(c,backend,work,rounds)
    move_checks(c,backend,work,rounds)
    print(backend, rounds, "property, PNG comment, numeric ID and forward/reverse tag cycles passed")
    reference_paths(c,backend,work)
    namespaces(c,backend,work)
    print(backend, rounds, "read/repair pairs, redo, property round trips, source guards and palette checks passed")
