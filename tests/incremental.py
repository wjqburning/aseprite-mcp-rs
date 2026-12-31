"""Verify exact preview reconstruction and compare actual stdio responses."""
import argparse
import base64
import json
import os
from pathlib import Path
from statistics import median
import struct
import subprocess
import tempfile
import time
import zlib

from acceptance import SERVER, bounds, fails, session, wait_for_editor

SIZE = 64


def decode(data):
    """Independent RGBA8 PNG reader for our small, non-interlaced test images."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    assert (depth, color, interlace) == (8, 6, 0)
    compressed = bytearray()
    i = 8
    while i < len(data):
        length, kind = struct.unpack(">I4s", data[i:i+8])
        if kind == b"IDAT":
            compressed.extend(data[i+8:i+8+length])
        i += 12 + length
    raw = iter(zlib.decompress(compressed))
    prev = bytearray(w * 4)
    rows = []
    for _ in range(h):
        row = bytearray(w * 4)
        mode = next(raw)
        for j in range(len(row)):
            a, b, c = row[j-4] if j >= 4 else 0, prev[j], prev[j-4] if j >= 4 else 0
            if mode == 4:
                p = a + b - c
                predictor = min((a,b,c), key=lambda v: abs(p-v))
            else:
                predictor = (0, a, b, (a+b)//2)[mode]
            row[j] = (next(raw) + predictor) % 256
        rows.append(row)
        prev = row
    assert next(raw, None) is None
    return rows


def rss(c):
    if os.name == "nt":
        return None
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(c.p.pid)]))


def memory(server, root):
    for incremental in (False, True):
        with session(server, root, False) as c:
            h = c.call("create_sprite", backend="session", operation=dict(
                kind="blank", width=64, height=64, layerName="ink"))["handle"]
            target = dict(backend="session", sprite=h)
            opts = dict(kind="png", frame=1, maxSize=1024)
            if incremental:
                opts["delta"] = "start"
            samples = []
            for i in range(12):
                c.call("draw", **target, operation=dict(kind="pixels", pixels=[
                    dict(x=3, y=4, color="#334455" if i%2 else "#bb4455")]))
                result = c.call("preview", **target, operation=opts)
                if incremental:
                    opts["delta"] = result["delta"]["id"]
                if i >= 2:
                    samples.append(rss(c))
            c.call("close_sprite", **target, discardChanges=True)
            print("Session 1024px", "delta" if incremental else "full", "median server RSS KiB", median(samples))


def exercise(c, root, mode, count):
    if mode == "live":
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend=mode, operation=dict(kind="sprites"))
    path = str(root / (mode + ".aseprite"))
    created = c.call("create_sprite", backend=mode, operation=dict(
        kind="blank", width=SIZE, height=SIZE, layerName="ink", file=path))
    target = dict(backend=mode, sprite=path if mode == "batch" else created["id"])
    config = dict(kind="png", frame=1, maxSize=SIZE, pixelGrid=False, checkerboard=False)
    pixels = dict(kind="pixels", frame=1, layer="ink")
    token = "start"
    canvas = []
    samples = []

    def fetch(**kw):
        start = time.perf_counter()
        reply = c.rpc("tools/call", dict(name="preview", arguments=dict(**target, operation=dict(**config, **kw))))
        ms = (time.perf_counter() - start) * 1000
        assert not reply.get("isError"), reply
        content = reply["content"]
        data = base64.b64decode(content[0]["data"]) if len(content) == 2 else b""
        size = len(json.dumps(reply, separators=(",", ":")).encode())
        return json.loads(content[-1]["text"]), data, ms, size

    def compare(kind, changed=None, record=False):
        nonlocal token, canvas
        if len(samples) % 2:
            meta, data, delta_ms, delta_size = fetch(delta=token)
            _, full, full_ms, full_size = fetch()
        else:
            _, full, full_ms, full_size = fetch()
            meta, data, delta_ms, delta_size = fetch(delta=token)
        d = meta["delta"]
        assert d["kind"] == kind and (d["width"], d["height"]) == (SIZE, SIZE), d
        if changed is not None:
            assert d["base"] == token and d["changedPixels"] == changed, d
        token = d["id"]
        if kind == "full":
            canvas = decode(data)
        elif kind == "patch":
            box = d["bounds"]
            patch = decode(data)
            assert len(patch) == box["height"] and len(patch[0]) == 4*box["width"]
            x = 4 * box["x"]
            for i, row in enumerate(patch):
                canvas[i+box["y"]][x:x+len(row)] = row
        else:
            assert not data and d["bounds"] is None
        assert canvas == decode(full)
        if record:
            samples.append((full_ms, delta_ms, full_size, delta_size))
        else:
            print(mode, kind, d.get("bounds"), full_size, delta_size)

    def paint(x, y, color):
        c.call("draw", **target, operation=dict(**pixels, pixels=[dict(x=x, y=y, color=color)]))

    try:
        for empty in ("", "   "):
            fails("nonblank layer", c.call, "preview", **target,
                  operation=dict(**config, layer=empty, delta="start"))
            fails("explicit sprite", c.call, "preview", backend=mode, sprite=empty,
                  operation=dict(**config, delta="start"))
            fails("explicit sprite", c.call, "draw", backend=mode, sprite=empty,
                  operation=dict(**pixels, pixels=[dict(x=2, y=3, color="#123456")]),
                  feedback=dict(frame=1, delta="start"))
        fails("single frame", c.call, "preview", **target, operation=dict(kind="png", delta="start"))
        fails("requires preview", c.call, "draw", **target, operation=dict(**pixels, pixels=[
            dict(x=2, y=3, color="#123456")]), feedback=dict(frame=1, delta="start", include=["stats"]))
        compare("full")
        compare("unchanged", 0)
        paint(1, 2, "#11223380")
        compare("patch", 1)
        stats = c.call("analyze_frames", **target, operation=dict(kind="stats", frame=1))
        assert stats["visiblePixels"] == 1 and stats["bounds"] == bounds(1, 2)
        assert stats["centroid"] == dict(x=1, y=2) and stats["perimeter"] == 4
        paint(1, 2, "#00000000")
        compare("patch", 1)
        assert not any(map(any, canvas))
        field = [dict(x=x, y=y, color=f"#{(x*13791+y*2718281) % 2**24:06x}")
                 for y in range(SIZE) for x in range(SIZE)]
        c.call("draw", **target, operation=dict(**pixels, pixels=field))
        compare("full", SIZE**2)
        assert all(row[x*4:x*4+4] == bytes.fromhex(field[y*SIZE+x]["color"][1:]+"ff")
                   for y, row in enumerate(canvas) for x in range(SIZE))
        c.call("edit_layers", **target, operation=dict(kind="update", layer="ink", visible=False))
        compare("full", SIZE**2)
        if mode == "batch":
            c.call("edit_layers", **target, operation=dict(kind="update", layer="ink", visible=True))
        else:
            c.call("undo_redo", **target, action="undo")
        compare("full", SIZE**2)
        # Feedback and standalone preview share the same display settings by default.
        a = dict(**target, operation=dict(kind="png", frame=1, maxSize=SIZE, delta="start"))
        base = c.call("preview", **a)["delta"]["id"]
        unchanged = c.call("preview", **target, operation=dict(kind="png", frame=1,
                           maxSize=SIZE, delta=base))["delta"]
        assert unchanged["kind"] == "unchanged"
        c.call("edit_layers", **target, operation=dict(kind="update",layer="ink",name="renamed"),
               feedback=dict(frame=1,maxSize=SIZE,delta=unchanged["id"]))
        c.call("edit_layers", **target, operation=dict(kind="update",layer="renamed",name="ink"))
        base = c.call("preview", **a)["delta"]["id"]
        reply = c.rpc("tools/call", dict(name="draw", arguments=dict(**target, operation=dict(**pixels,
            pixels=[dict(x=5, y=8, color="#0000bb")]), feedback=dict(frame=1, maxSize=SIZE, delta=base))))
        chunks = reply["content"]
        diff = json.loads(chunks[-1]["text"])["feedback"]["preview"]["delta"]
        assert diff["bounds"] == bounds(5, 8) and diff["base"] == base
        assert decode(base64.b64decode(chunks[0]["data"])) == [bytearray.fromhex("0000bbff")]
        compare("full")
        before = rss(c)
        for i in range(count):
            paint(7, 4, "#00cc00" if i%2 else "#ee4400")
            compare("patch", 1, True)
        print(mode, count, "median full/delta ms, full/delta result bytes",
              [round(median(v), 3) for v in zip(*samples)], "server RSS KiB before/after", before, rss(c))
    finally:
        if mode != "batch":
            c.call("close_sprite", **target, discardChanges=True)


def reopened_document(c,root,count):
    path = str(root/"reopen.aseprite")
    c.call("create_sprite",backend="batch",operation=dict(
        kind="blank",file=path,width=16,height=16,layerName="ink"))
    token = "start"
    for i in range(count+1):
        sid = c.call("open_sprite",backend="live",file=path)["id"]
        try:
            target = dict(backend="live",sprite=path)
            if i%2:
                reply = c.rpc("tools/call",dict(name="draw",arguments=dict(**target,
                    operation=dict(kind="pixels",layer="ink",frame=1,pixels=[dict(x=0,y=0,color="#0055ff")]),
                    feedback=dict(frame=1,delta=token))))
                first = json.loads(reply["content"][-1]["text"])["feedback"]["preview"]["delta"]
            else:
                first = c.call("preview",**target,operation=dict(kind="png",frame=1,delta=token))["delta"]
            assert first["kind"]=="full" and "base" not in first, first
            same = c.call("preview",**target,operation=dict(kind="png",frame=1,delta=first["id"]))["delta"]
            assert same["kind"]=="unchanged"
            token = same["id"]
        finally:
            c.call("close_sprite",backend="live",sprite=sid,discardChanges=True)
    print(count,"Live same-path reopen cycles reset standalone and feedback previews")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--stress", action="store_true")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    with tempfile.TemporaryDirectory(prefix="ase-delta-") as folder:
        root = Path(folder).resolve()
        if opts.stress and os.name != "nt":
            memory(opts.server.absolute(), root)
        for backend in ["batch", "session"] + (["live"] if opts.live else []):
            with session(opts.server.absolute(), root, backend == "live") as client:
                exercise(client, root, backend, 100 if opts.stress else 3)
                if backend=="live":
                    reopened_document(client,root,20 if opts.stress else 2)
