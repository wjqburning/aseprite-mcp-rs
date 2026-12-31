"""Compare edit feedback with separate real-editor reads on disposable sprites."""
import argparse
import base64
import json
from pathlib import Path
import struct
import tempfile
import zlib

from acceptance import SERVER, fails, op, session, wait_for_editor


def draw(x, color="#ff4400", frame=1):
    return dict(frame=frame, pixels=[dict(x=x, y=1, color=color)])


def partial_feedback(c, root, backend, count):
    # A real image just beyond the statistics color limit, well within
    # the preview and validation bounds. No third-party PNG dependency.
    def chunk(tag, data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    w,h = 513,512
    path = root / (backend+"-colors.png")
    rows = b"".join(b"\0"+b"".join((y*w+x).to_bytes(3,"big") for x in range(w)) for y in range(h))
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+
                     chunk(b"IDAT",zlib.compress(rows))+chunk(b"IEND",b""))
    sprite = str(path) if backend=="batch" else c.call("open_sprite",backend=backend,file=str(path))["id"]
    target = dict(backend=backend,sprite=sprite)
    try:
        base = "start"
        for i in range(count):
            request = dict(**target, operation=dict(kind="pixels",**draw(1, "#ffaabb")),
                           feedback=dict(frame=1,maxSize=64,delta=base))
            response = c.rpc("tools/call",dict(name="draw",arguments=request))
            chunks = response["content"]
            assert not response.get("isError"), chunks[-1]
            body = json.loads(chunks[-1]["text"])
            f = body["feedback"]
            assert body["editApplied"] and not f["ok"] and body["result"]["drawn"] == 1
            assert "stats" not in f and list(f["errors"]) == ["stats"] and "262144" in f["errors"]["stats"]
            assert "Do not repeat" in f["error"]
            assert f["validate"] == c.call("analyze_frames",**target,operation=dict(kind="validate",frames=[1]))
            delta = f["preview"]["delta"]
            if i:
                assert len(chunks)==1 and delta["kind"]=="unchanged" and delta["base"]==base
            else:
                assert len(chunks)==2 and chunks[0]["mimeType"]=="image/png" and delta["kind"]=="full"
            base = delta["id"]
    finally:
        if backend!="batch":
            c.call("close_sprite", **target, discardChanges=True)
    print(backend, count, "partial feedback responses preserved validation and preview")


def check(c, root, backend, count):
    live = backend == "live"
    if live:
        assert wait_for_editor(c), "Start a dedicated empty editor"
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
    path = root / (backend + ".aseprite")
    created = c.call("create_sprite", backend=backend, operation=dict(
        kind="blank", width=16, height=16, file=str(path), layerName="ink"))
    sprite = str(path) if backend == "batch" else created["id"]
    target = dict(backend=backend, sprite=sprite)

    def raw(tool, **kw):
        resp = c.rpc("tools/call", dict(name=tool, arguments=dict(**target, **kw)))
        chunks = resp["content"]
        assert not resp.get("isError"), chunks[-1]
        assert chunks[-1]["type"] == "text"
        image = None
        if len(chunks) > 1:
            assert len(chunks) == 2 and chunks[0]["mimeType"] == "image/png"
            image = base64.b64decode(chunks[0]["data"], validate=True)
            assert image.startswith(b"\x89PNG\r\n\x1a\n")
        return json.loads(chunks[-1]["text"]), image

    def stats(n=1):
        return c.call("analyze_frames", **target, operation=dict(kind="stats", frame=n))

    def compare(tool, n, **kw):
        start = c.idx
        response, image = raw(tool, feedback=dict(frame=n, maxSize=128), **kw)
        assert c.idx == start + 1
        assert response["editApplied"] and response["feedback"]["ok"], response
        assert ("saved" in response) == (backend == "batch")
        preview, reference = raw("preview", operation=dict(kind="png", frame=n, maxSize=128))
        checks = c.call("analyze_frames", **target, operation=dict(kind="validate", frames=[n]))
        assert image and image == reference
        assert response["feedback"] == dict(frame=n, ok=True, preview=preview, stats=stats(n), validate=checks)
        assert c.idx == start + 4
        return response

    try:
        before = path.read_bytes()
        one = compare("draw", 1, operation=dict(kind="pixels", **draw(1)))
        assert one["result"]["drawn"] == 1 and one["feedback"]["stats"]["visiblePixels"] == 1
        assert one["feedback"]["validate"]["issues"] == [dict(kind="isolated_pixels", frame=1, count=1)]
        steps = [op("edit_frames.add", empty=True, durationMs=135),
                 op("draw.pixels", **draw(2, frame=2)), op("draw.pixels", **draw(3, frame=2))]
        batch = compare("apply_batch", 2, operations=steps)
        assert len(batch["result"]["steps"]) == 3
        assert batch["feedback"]["stats"]["visiblePixels"] == 2
        assert batch["feedback"]["validate"]["totalDurationMs"] == 135
        assert not batch["feedback"]["validate"]["issues"]
        if backend != "batch":
            assert path.read_bytes() == before
            c.call("undo_redo", **target, action="undo")
            fails("out of range", stats, 2)
            assert stats() == one["feedback"]["stats"]
            c.call("undo_redo", **target, action="redo")
            assert stats(2) == batch["feedback"]["stats"]
        else:
            disk = path.read_bytes()
            transient, image = raw("draw", operation=dict(kind="pixels", **draw(5)),
                                   feedback=dict(frame=1, include=["stats"]), save=False)
            assert transient["feedback"]["stats"]["visiblePixels"] == 2
            assert not image and "saved" not in transient and disk == path.read_bytes()

        bad = [op("draw.pixels", **draw(7)), op("edit_layers.update", layer="absent", name="never")]
        fails("Step 2", c.call, "apply_batch", **target, operations=bad, feedback=dict(frame=1))
        fails("-32602", raw, "draw", operation=dict(kind="pixels", **draw(5)), feedback=dict(frame=0))
        measure = dict(text="X", measureOnly=True, font="builtin")
        fails("-32602", raw, "draw", operation=dict(kind="text", **measure), feedback=dict(frame=1))
        fails("-32602", raw, "apply_batch", operations=[op("draw.text", **measure)], feedback=dict(frame=1))
        fails("-32602", raw, "edit_selection", operation=dict(kind="modify", action="new_sprite"),
              feedback=dict(frame=1))
        assert stats() == one["feedback"]["stats"]

        # The edit commits once even if the requested post-edit frame doesn't exist.
        failed, image = raw("edit_frames", operation=dict(kind="add", empty=True), feedback=dict(frame=9))
        assert failed["editApplied"] and not image and not failed["feedback"]["ok"]
        assert "out of range" in failed["feedback"]["error"] and "result" in failed
        assert stats(3)["visiblePixels"] == 0
        fails("out of range", stats, 4)
        if backend != "batch":
            c.call("undo_redo", **target, action="undo")
            fails("out of range", stats, 3)
            c.call("undo_redo", **target, action="redo")
            assert stats(3)["visiblePixels"] == 0
        plain, image = raw("draw", operation=dict(kind="pixels", **draw(1)))
        assert "feedback" not in plain and "editApplied" not in plain and not image
        assert plain.get("result", plain)["drawn"] == 1
        print(backend, "single and batch: 1 vs 4 calls, identical PNG, stats and validation. Failure checks passed.")
        for i in range(count):
            color = f"#{i+1:06x}"
            pixel = draw(1, color)
            parts = [["preview"], ["stats"], ["validate"], ["preview", "stats", "validate"]][i % 4]
            feedback = dict(frame=1, include=parts)
            if "preview" in parts:
                feedback["maxSize"] = 64
            if i % 2:
                response, image = raw("apply_batch", operations=[op("draw.pixels", **pixel)], feedback=feedback)
            else:
                response, image = raw("draw", operation=dict(kind="pixels", **pixel), feedback=feedback)
            data = response["feedback"]
            assert data["ok"] and set(data) == {"ok", "frame", *parts}
            assert bool(image) == ("preview" in parts)
            if "stats" in parts:
                assert data["stats"]["topColors"] == [dict(rgba=color+"ff", count=1)]
            if "validate" in parts:
                assert data["validate"]["issueCount"] == 1
        if count:
            assert stats()["topColors"] == [dict(rgba=color+"ff", count=1)]
            print(backend, count, "feedback edits passed")
        # Exercise each remaining schema against the same target, including
        # edits where the active layer or timeline can change.
        edits = [
            ("edit_selection", dict(kind="transform", layer="ink", frame=2,
                                    rect=dict(x=2,y=1,width=2,height=1), dx=1)),
            ("edit_colors", {"kind":"replace", "from":"#ff4400", "to":"#1144cc", "frame":2}),
            ("edit_animation", dict(kind="mirror", frames=[2])),
            ("edit_cels", dict(kind="update", layer="ink", frame=2, opacity=180)),
            ("edit_tags_and_slices", {"kind":"add_tag", "name":"poses", "from":1, "to":2}),
            ("edit_animation_tracks", dict(kind="anchors", action="set", name="hand",
                                           points=[dict(frame=2,x=1,y=2)])),
            ("edit_metadata", dict(kind="properties", action="set", values={"probe":17})),
            ("edit_palette", dict(kind="entries", action="add", colors=["#010203"])),
            ("remove_content", dict(kind="clear_pixels", layer="ink", frame=2)),
            ("edit_canvas", dict(kind="resize_bounds", width=18, height=18)),
            ("edit_layers", dict(kind="add", name="map", type="tilemap", tileSize=dict(width=4,height=4))),
            ("edit_tiles", dict(kind="tileset", action="add_tile", tileset=1)),
        ]
        for tool, operation in edits:
            response, image = raw(tool, operation=operation, feedback=dict(frame=2, include=["stats"]))
            assert not image and response["feedback"]["ok"], (tool, response)
            assert response["feedback"]["stats"] == stats(2), (tool, response)
        assert {tool for tool, _ in edits} | {"draw","apply_batch","edit_frames"} == {
            name for name, tool in c.catalog.items() if "feedback" in tool["inputSchema"]["properties"]}
        print(backend, "all 15 feedback tools checked")
        if backend != "batch":
            assert path.read_bytes() == before
            c.call("save_sprite", **target)
            assert path.read_bytes() != before
    finally:
        if backend != "batch":
            c.call("close_sprite", **target, discardChanges=True)
    if live:
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
    saved = c.call("analyze_frames", backend="batch", sprite=str(path), operation=dict(kind="stats",frame=1))
    assert saved["visiblePixels"] == 1
    if count:
        assert saved["topColors"] == [dict(rgba=color+"ff", count=1)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--stress", action="store_true")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    with tempfile.TemporaryDirectory(prefix="ase-feedback-") as tmp:
        folder = Path(tmp).resolve()
        for backend in ["batch", "session"] + (["live"] if opts.live else []):
            with session(opts.server.absolute(), folder, backend == "live") as client:
                check(client, folder, backend, 100 if opts.stress else 0)
                partial_feedback(client, folder, backend, 10 if opts.stress else 2)
