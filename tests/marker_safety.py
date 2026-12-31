"""Native timeline edits can leave detached plugin markers in otherwise valid files."""
import json

from acceptance import bounds, fails, op
from asset_edges import canvas
from asset_safety import stamp


def marker_safety(c, backend, work, rounds):
    direction = dict(prefix="walk", directions=4)
    generate = dict(direction, generate=["west"])
    patch = dict(layer=1, baseFrame=1, sourceFrame=2, rect=bounds(0, 1), anchor="foot")
    paint = op("draw.pixels", layer=1, frame=1, pixels=[dict(x=0, y=1, color="#0000ff")])
    mirror = op("edit_animation.mirror", tag="walk_east", newTag="copy")

    def edit(tool, kind, **args):
        return c.call(tool, **target, operation=dict(kind=kind, **args))

    def batch(*steps):
        return c.call("apply_batch", **target, operations=list(steps))

    def markers(kind):
        return edit("inspect_metadata", kind, action="list")["points" if kind=="anchors" else "events"]

    def pixel(frame, x):
        return edit("inspect_sprite", "pixels", layer=1, frame=frame,
                    rect=bounds(x, 1), format="hex")["rows"][0][0]

    def state():
        info = edit("inspect_sprite", "info")
        return (stamp(path), pixel(1, 0), markers("anchors"), markers("events"),
                [info[k] for k in ("frames", "tags", "modified", "undoSteps", "redoSteps")])

    def rejected(message, count):
        before = state()
        dest = work/"rejected"
        for _ in range(count):
            fails(message, batch, paint, mirror)
            assert stamp(path) == before[0]
        fails(message, edit, "preview", "directions", **direction)
        fails(message, edit, "edit_animation", "directions", **generate)
        fails(message, edit, "edit_frames", "add", empty=True)
        fails(message, edit, "edit_frames", "move", **{"from":1, "to":2})
        fails(message, edit, "remove_content", "frames", frame=2)
        if "anchor" in message:
            for tool in ("preview", "edit_animation"):
                fails(message, edit, tool, "propagate", frames=[3], **patch)
        fails(message, edit, "export_assets", "pack", file=str(dest))
        fails(message, c.call, "export_paper2d", **target, file=str(dest.with_suffix(".png")))
        assert not list(work.glob("rejected*")) and state() == before

    # Frame 4 will be reused by the next mirror. The old anchor would silently
    # align the correction with a matching red pixel at x=2 on the new frame.
    path = work/"detached.aseprite"
    with canvas(c, "batch", path, width=8, height=8, frames=4) as target:
        batch(*(op("draw.pixels", layer=1, frame=i, pixels=[dict(x=x, y=1, color=color)])
                for i,x,color in [(1,0,"#ff0000"), (2,0,"#00ff00"), (3,5,"#ff0000")]),
              op("edit_tags_and_slices.add_tag", name="walk_east", **{"from":3, "to":3}),
              op("edit_animation_tracks.anchors", action="set", name="foot",
                 points=[dict(frame=i, x=x, y=2) for i,x in [(1,1), (2,1), (4,3)]]),
              op("edit_animation_tracks.events", action="set", name="foot",
                 events=[dict(frame=3, payload="current"), dict(frame=4, payload="obsolete")]))
        c.call("run_lua", **target, mutates=True, code="local s=app.sprite; s:deleteFrame(s.frames[4]); return #s.frames")
    with canvas(c, backend, path) as target:
        assert markers("anchors")[-1]["frame"] == markers("events")[-1]["frame"] == 4
        for kind in ("anchors", "events"):
            rejected("Stale " + kind[:-1], rounds)
            edit("edit_animation_tracks", kind, action="delete", name="foot", frames=[4])
        edit("edit_animation", "directions", **generate)
        for tool in ("preview", "edit_animation"):
            result = edit(tool, "propagate", frames=[4], **patch)
            assert result["affected"] == 0 and result["frames"][0]["skip"]
        assert pixel(4, 2) == "#ff0000ff"
        assert [p["frame"] for p in markers("anchors")] == [1, 2]
        assert markers("events") == [dict(name="foot", frame=i, payload="current") for i in (3,4)]
        # Repeated copies must use the remapped track, then delete against the old frame count.
        batch(op("edit_frames.add", count=2, copyFrom=4))
        assert [e["frame"] for e in markers("events")] == [3,4,5,6]
        edit("remove_content", "frames", frames=[5,6])
        if backend != "batch":
            c.call("save_sprite", **target)
    target = dict(backend="batch", sprite=str(path))
    assert pixel(4, 2) == "#ff0000ff"
    dest = work/"repaired"
    edit("export_assets", "pack", file=str(dest))
    frames = json.loads((dest/"sprite_00.json").read_text())["frames"]
    assert len(frames)==4 and not frames[-1]["anchors"]
    assert frames[-1]["events"] == [dict(name="foot", payload="current")]

    for kind, field, first, second in [
        ("anchors", "points", dict(x=-1,y=2), dict(x=3,y=2)),
        ("events", "events", dict(payload="one"), dict(payload="two")),
    ]:
        key = "aseprite-mcp-go/" + kind
        entries = [dict(value, name="foot", frame=3) for value in (first,second)]
        raw = json.dumps(entries)
        message = "Duplicate " + kind[:-1]
        path = work/f"duplicate-{kind}.aseprite"
        with canvas(c, "batch", path, width=8, height=8, frames=3) as target:
            batch(paint, op("edit_tags_and_slices.add_tag", name="walk_east", **{"from":3, "to":3}))
            code = f'app.transaction(function() app.sprite.properties("{key}").{field}={json.dumps(raw)} end); return true'
            c.call("run_lua", **target, mutates=True, code=code)
        with canvas(c, backend, path) as target:
            rejected(message, 1)
            before = state()
            fails(message, edit, "edit_animation_tracks", kind, action="delete", name="foot", frames=[3])
            fails(message, edit, "edit_animation_tracks", kind, action="set", name="foot",
                  **{field:[dict(first, frame=3)]})
            for bad, reason in [("{}", "Invalid"), ("[] garbage", "trailing data"),
                                ("[null]", "Invalid"), (json.dumps(entries[::-1]), message)]:
                fails(reason, edit, "edit_metadata", "properties", action="set",
                      pluginKey=key, values={field:bad})
            assert state() == before and markers(kind) == entries
            fixed = [entries[0], dict(entries[1], name="hand")]
            edit("edit_metadata", "properties", action="replace", pluginKey=key,
                 values={field:json.dumps(fixed)})
            assert markers(kind) == fixed
            edit("edit_animation", "directions", **generate)
            assert len(markers(kind)) == 4
    print(backend, "marker checks passed:", rounds, "rollback cycles per detached track")
