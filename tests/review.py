"""Real editor, disposable disk files, deterministic MCP form responses."""
import argparse
from contextlib import closing
from pathlib import Path
import tempfile
import time

from acceptance import SERVER, Client, bounds, fails, session, wait_for_editor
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


def exercise(server, root, count):
    path = root / "original.aseprite"
    alternative = root / "alternative.aseprite"
    prompts = []
    answer = "decline"

    def form(params):
        assert params["mode"] == "form" and str(path) in params["message"]
        assert params["requestedSchema"]["required"] == ["replaceOriginal"]
        prompts.append(params["message"])
        if answer == "external":
            path.write_bytes(original)
        if answer in ("decline", "cancel"):
            return dict(action=answer)
        return dict(action="accept", content=dict(replaceOriginal=answer != "unchecked"))

    with session(server, root, False, on_form=form) as c:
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
        assert not prompts
        for answer in ("cancel", "unchecked", "decline"):
            key = review(c, target)
            fails("not approved", c.call, "save_sprite", **target, reviewId=key)
            fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
            assert path.read_bytes() == original and recovery.exists()
        answer = "accept"
        for i in range(count):
            color = "#1166aa" if i % 2 == 0 else "#abcdef"
            draw(c, handle, color)
            key = review(c, target)
            assert read(c, **target) == color+"ff"
            c.call("save_sprite", **target, reviewId=key)
            assert not recovery.exists()
            fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
            fails("requires review", c.call, "save_sprite", **target)
            assert read(c, backend="batch", sprite=str(path)) == color+"ff"
        assert len(prompts) == count + 3
        draw(c, handle, "#020304")
        answer = "external"
        fails("changed on disk", c.call, "save_sprite", **target, reviewId=review(c, target))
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
        print("draft decisions, revisions, Save As and duplicate checks passed", len(prompts), "forms")

    unchanged = path.read_bytes()
    profile = root / "profile"
    profile.mkdir()
    settings = dict(ASEPRITE_USER_DIR=str(profile), ASEPRITE_USER_FOLDER=str(profile))
    with closing(Client(server, root, False, settings)) as c:
        target = open_draft(c, path)
        draw(c, target["sprite"])
        key = review(c, target)
        fails("confirmation unavailable", c.call, "save_sprite", **target, reviewId=key)
        key = review(c, target)
        backup = Path(state(c)["draft"])
        assert backup.exists()
        # End this MCP connection without closing the document.
    with closing(Client(server, root, False, settings, on_form=form)) as c:
        assert str(backup) in state(c)["recoveryFiles"]
        fails("no draft", c.call, "save_sprite", **target, reviewId=key)
        target = open_draft(c, path)
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
        c.call("close_sprite", **target, discardChanges=True)
        assert path.read_bytes() == unchanged
        print("unsupported form and expired connection passed")

    class Disconnect(Exception):
        pass

    def disconnect(_):
        raise Disconnect

    with closing(Client(server, root, False, settings, on_form=disconnect)) as c:
        target = open_draft(c, path)
        draw(c, target["sprite"])
        backup = Path(state(c)["draft"])
        try:
            c.call("save_sprite", **target, reviewId=review(c, target))
        except Disconnect:
            pass
        else:
            raise AssertionError("expected pending form")
    assert path.read_bytes() == unchanged and backup.exists()
    print("disconnect during form retained recovery without publishing")


def coexist(server, root):
    path = root / "live.aseprite"

    tab_closed = False

    def approve(params):
        assert tab_closed and str(path) in params["message"]
        return dict(action="accept", content=dict(replaceOriginal=True))

    with session(server, root, True, on_form=approve) as c:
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
                fails("open sprite", c.call, "save_sprite", **target, reviewId=review(c, target))
                assert path.read_bytes() == before and read(c, **live) == "#333333ff"
                assert read(c, **target) == "#ff2200ff"
            finally:
                c.call("close_sprite", **target, discardChanges=True)
        finally:
            c.call("close_sprite", **live, discardChanges=True)
        assert not c.call("inspect_editor", backend="live", operation=dict(kind="sprites"))
        tab_closed = True
        target = open_draft(c, path)
        try:
            draw(c, target["sprite"])
            c.call("save_sprite", **target, reviewId=review(c, target))
            assert read(c, backend="batch", sprite=str(path)) == "#ff2200ff"
        finally:
            c.call("close_sprite", **target, discardChanges=True)
        print("unsaved Live tab, disk original and isolated draft verified")


def unanswered(server, root):
    path = root / "timeout.aseprite"
    with session(server, root, False, on_form=lambda _: None) as c:
        original = new_file(c, path)
        target = open_draft(c, path)
        draw(c, target["sprite"])
        key = review(c, target)
        start = time.monotonic()
        fails("approval timed out", c.call, "save_sprite", **target, reviewId=key)
        assert time.monotonic() - start >= 60
        fails("stale reviewId", c.call, "save_sprite", **target, reviewId=key)
        assert path.read_bytes() == original and Path(state(c)["draft"]).exists()
        c.call("close_sprite", **target, discardChanges=True)
        print("unanswered form expired without replacing the original")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", type=Path, default=SERVER)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--stress", action="store_true")
    opts = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    with tempfile.TemporaryDirectory(prefix="ase-review-") as folder:
        root = Path(folder).resolve()
        exercise(opts.server.absolute(), root, 100 if opts.stress else 2)
        if opts.stress:
            unanswered(opts.server.absolute(), root)
        if opts.live:
            coexist(opts.server.absolute(), root)
