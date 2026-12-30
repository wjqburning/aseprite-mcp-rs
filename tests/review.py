"""Review, write back and recover disposable drafts without MCP forms."""
import argparse
from contextlib import closing
import json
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


def coexist(server, root):
    path = root / "live.aseprite"

    with session(server, root, True) as c:
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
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
        disconnected_bridge(opts.server.absolute(), root)
        if not opts.lazy:
            discover(opts.server.absolute(), root)
        if opts.live:
            coexist(opts.server.absolute(), root)
