# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==12.2.0"]
# ///
"""Exercise prebuilt stdio servers. See site/README.md for the pinned builds."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from acceptance import ROOT, SERVER, op, session
from moonrun import DURATIONS, SOURCE, check_gif, reference_frames

PEERS = ROOT / "target/comparison"
SERVERS = {
    "wjqburning": SERVER,
    "asugan": PEERS / "asugan/target/release/aseprite-mcp-rust",
    "Dizzd": PEERS / "dizzd/target/release/aseprite_mcp",
    "shin2344234": PEERS / "shin/dist/index.js",
}
SLOW = [160, *DURATIONS[1:]]


def calls(name, file, gif):
    # Use each server's public file tools. No Lua or CLI fallback.
    if name == "asugan":
        target = dict(filename=file)
        return (("get_sprite_info", target),
                ("set_frame_duration", dict(**target, frame_index=1, duration_ms=160)),
                ("export_animation", dict(**target, output_filename=gif)))
    if name == "Dizzd":
        target = dict(file_path=file)
        return (("list_frames", target),
                ("set_frame_duration", dict(**target, frame_number=1, duration_ms=160)),
                ("export_sprite", dict(**target, output_path=gif)))
    target = dict(backend="batch", sprite=file)
    if name == "shin2344234":
        return (("get_sprite_info", target),
                ("set_frame_duration", dict(**target, frame=1, durationMs=160)),
                ("export", dict(**target, file=gif)))
    return (("inspect_sprite", dict(**target, operation=dict(kind="info"))),
            ("edit_frames", dict(**target, operation=dict(kind="set_duration", frame=1, durationMs=160))),
            ("export_assets", dict(**target, operation=dict(kind="gif", file=gif))))


def check_info(c, read, durations):
    tool, params = read
    info = c.call(tool, **params)
    if tool == "list_frames":
        assert [f["frameNumber"] for f in info["frames"]] == list(range(1, 25))
        assert [round(f["duration"] * 1000) for f in info["frames"]] == durations
        tag, = c.call("list_tags", **params)["tags"]
        assert (tag["fromFrame"], tag["toFrame"]) == (1, 24)
    else:
        assert info["durations_ms" if "filename" in params else "frameDurationsMs"] == durations
        tag, = info["tags"]
        assert (tag["from"], tag["to"]) == (1, 24)
    assert tag["name"] == "moonrun"


def extra_checks(c, name, root, file, read):
    # Separate from the common export trial. Only these two adapters exercise
    # multi-edit transactions, the loop seam and explicit snapshot recovery.
    if name == "asugan":
        args = dict(filename=str(file))
        seam = c.call("check_loop_continuity", **args)["seam"]["changed_pixels"]
        snap = c.call("create_snapshot", **args)
        c.call("batch_operations", **args, operations=[
            dict(type="set_frame_duration", frame_index=i, duration_ms=120) for i in (1, 24)])
        check_info(c, read, [120, *SLOW[1:-1], 120])
        c.call("restore_snapshot", **args, snapshot_id=snap["id"])
        restored = read
    else:
        args = dict(backend="batch", sprite=str(file))
        seam = c.call("analyze_frames", **args,
                      operation={"kind": "compare", "from": 24, "to": 1})["changedPixels"]
        snap = str(root / "before.aseprite")
        c.call("manage_snapshots", **args, action="create", file=snap)
        c.call("apply_batch", **args, operations=[
            op("edit_frames.set_duration", frame=i, durationMs=120) for i in (1, 24)])
        check_info(c, read, [120, *SLOW[1:-1], 120])
        out = str(root / "restored.aseprite")
        c.call("manage_snapshots", backend="batch", action="restore", file=snap, out=out)
        restored = ("inspect_sprite", dict(read[1], sprite=out))
    check_info(c, restored, SLOW)
    assert seam == 1847
    return dict(seamPixels=seam, groupedEndpointsMs=[120, 120], restoredEndpointsMs=[160, 80])


def run(name, server, root, source, frames, editor):
    file, gif = root / "input.aseprite", root / "edited.gif"
    file.write_bytes(source)
    read, edit, export = calls(name, str(file), str(gif))
    env = dict(HOME=str(root), ASEPRITE_PATH=editor, ASEPRITE_SNAPSHOT_DIR=str(root / "snapshots"),
               ASEPRITE_OUTPUT_DIR=str(root))
    with session(server, root, False, env) as c:
        check_info(c, read, DURATIONS)
        assert file.read_bytes() == source
        c.call(edit[0], **edit[1])
        assert file.read_bytes() != source
        check_info(c, read, SLOW)
        version = c.info["serverInfo"]["version"]
    with session(server, root, False, env) as c:
        check_info(c, read, SLOW)
        saved = file.read_bytes()
        c.call(export[0], **export[1])
        assert file.read_bytes() == saved
        check_gif(gif, frames, SLOW)
        extra = extra_checks(c, name, root, file, read) if name in ("wjqburning", "asugan") else None
    assert SOURCE.read_bytes() == source
    return dict(project=name, version=version, tools=[read[0], edit[0], export[0]],
                reopenedDurationsMs=SLOW, tag=["moonrun", 1, 24], matchingFrames=len(frames),
                gifDurationMs=sum(SLOW), gifSha256=sha256(gif.read_bytes()).hexdigest(), extra=extra)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    editor = str(Path(os.environ["ASEPRITE_PATH"]).resolve(strict=True))
    original = SOURCE.read_bytes()
    frames = reference_frames()
    results = []
    for project, binary in SERVERS.items():
        with tempfile.TemporaryDirectory() as tmp:
            results.append(run(project, binary, Path(tmp).resolve(), original, frames, editor))
    print(json.dumps(dict(sourceSha256=sha256(original).hexdigest(), results=results), indent=2))
