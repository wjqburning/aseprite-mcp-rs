"""Preservation checks using native files and the real editor."""
import os
import struct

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
        for bad in (None, [1, None], {"child":None}, [], 2**63):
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


def indexed(c, backend, work):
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
            actual = c.call("run_lua",backend="batch",sprite=str(path),mutates=False,code="""
                local s=app.sprite
                local out={}
                for n=1,#s.frames do
                  local img=Image(4,4,ColorMode.RGB)
                  img:clear()
                  img:drawSprite(s,n)
                  for x=0,3 do
                    local p=img:getPixel(x,1)
                    if app.pixelColor.rgbaA(p)>0 then table.insert(out,{x,app.pixelColor.rgbaR(p),app.pixelColor.rgbaG(p)}) end
                  end
                end
                return out""")
            expected = [[1,255,0],[2,0,255],[3,0,255],[2,255,0]] if mirror else [[2,0,255],[3,0,255],[1,255,0]]
            assert actual==expected,(mirror,actual)


def safety(c,backend,work,rounds):
    history(c,backend,work,rounds)
    reference_paths(c,backend,work)
    namespaces(c,backend,work)
    indexed(c,backend,work)
    print(backend, rounds, "read/repair pairs, redo, property round trips, source guards and palette checks passed")
