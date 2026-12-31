"""Real-editor regression and stress cases for the four editing workflows."""
import argparse
import json
from pathlib import Path
import tempfile

from acceptance import SERVER, fails, session, wait_for_editor


def check(c, root, backend, rounds=1):
    live = backend == "live"
    if live:
        assert wait_for_editor(c)
        assert not c.call("inspect_editor", backend=backend, operation={"kind":"sprites"})
    assert len(set(c.catalog) - {"mcp_lazy_lifetime"}) == 42
    path = root / (backend + "-work.aseprite")
    made = c.call("create_sprite", backend=backend, operation=dict(
        kind="blank", file=str(path), width=8, height=8, frames=3, frameDurationMs=10, layerName="ink"))
    target = dict(backend=backend, sprite=str(path) if backend=="batch" else made["id"])

    def call(tool, **kwargs):
        return c.call(tool, **target, **kwargs)

    def info():
        return call("inspect_sprite", operation=dict(kind="info"))

    def repair(changes, **kwargs):
        return call("edit_animation", operation=dict(kind="repair", changes=changes), **kwargs)

    def inspect_profile(file):
        return call("analyze_frames", operation=dict(kind="style", file=str(file)))

    def coords(x):
        return dict(kind="pixels", frame=1, layer="ink", pixels=[
            dict(x=x, y=0, color="#ff0000"), dict(x=1, y=1, color="#00ff0080")])

    try:
        initial=info()
        assert initial["frameDurationsMs"] == [10]*3
        assert c.call("get_status",requestId="absent")["state"]=="unknown"
        req=dict(requestId=backend+"-add",operation=dict(kind="add",empty=True,durationMs=90))
        first=call("edit_frames",**req)
        assert call("edit_frames",**req)==first
        assert info()["frames"]==4
        fails("different arguments",call,"edit_frames",requestId=req["requestId"],
              operation=dict(kind="add",empty=True,durationMs=95))
        before=info()
        if live:
            guard=dict(expectedRevision=before["revision"], expectedContext=before["contextRevision"])
            call("configure_editor",operation=dict(kind="active",frame=1))
            guard["expectedContext"]=info()["contextRevision"]
            call("configure_editor",operation=dict(kind="active",frame=2))
            fails("context conflict",call,"draw",operation=coords(0),**guard)
            assert info()["undoSteps"]==before["undoSteps"]
            call("draw",operation=coords(0),expectedRevision=guard["expectedRevision"])
            changed=info()
            assert changed["revision"]!=guard["expectedRevision"]
            fails("revision conflict",call,"draw",operation=coords(2),expectedRevision=guard["expectedRevision"])
            assert info()["undoSteps"]==changed["undoSteps"]
            fails("revision conflict", call, "save_sprite", expectedRevision=guard["expectedRevision"])
            # Changing the active tab must not redirect an explicitly targeted edit.
            tab = c.call("create_sprite", backend=backend, operation=dict(
                kind="blank", width=8, height=8, layerName="ink"))["id"]
            try:
                def tab_info():
                    return c.call("inspect_sprite", backend=backend, sprite=tab, operation=dict(kind="info"))
                untouched = tab_info()
                assert untouched["active"]
                call("draw", operation=coords(3), expectedRevision=changed["revision"])
                assert tab_info()["undoSteps"] == untouched["undoSteps"]
                assert info()["undoSteps"] == changed["undoSteps"] + 1
            finally:
                c.call("close_sprite", backend=backend, sprite=tab, discardChanges=True)
        else:
            fails("Live guard",call,"draw",operation=coords(2),expectedRevision="stale")
            call("draw",operation=coords(0))
        original=path.read_bytes()
        profile=root/(backend+"-rules.json")
        rules=dict(width=8,height=8,maxColors=1,hardAlpha=True,padding=1,palette=["#110000"])
        export=dict(kind="style",file=str(profile),profile=rules)
        call("export_assets",operation=export)
        saved=profile.read_bytes()
        fails("exist",call,"export_assets",operation=export)
        assert profile.read_bytes()==saved
        report=inspect_profile(profile)
        assert Path(report["filename"]).name == path.name, report
        assert report["profile"] == rules
        bad={i["rule"]:i for i in report["issues"]}
        assert set(bad)=={"palette","maxColors","hardAlpha","padding"},report
        assert all(i["frame"]==1 for i in report["issues"])
        assert "#FF0000" in bad["palette"]["actual"]["colors"]
        other=root/(backend+"-other.aseprite")
        c.call("create_sprite",backend="batch",operation=dict(kind="blank",width=8,height=8,file=str(other)))
        second=c.call("analyze_frames",backend="batch",sprite=str(other),operation=dict(kind="style",file=str(profile)))
        assert second["issueCount"] == 0 and Path(second["filename"]).name == other.name, second
        profile.write_text(json.dumps(dict(width=9, height=7)))
        dimensions = inspect_profile(profile)
        assert dimensions["issueCount"] == 8
        assert {(i["frame"], i["rule"], i["actual"]) for i in dimensions["issues"]} == {
            (frame, rule, 8) for frame in range(1, 5) for rule in ("width", "height")}
        profile.write_text('{"palette":["not-a-color"]}')
        fails("palette", inspect_profile, profile)
        profile.write_bytes(b" " * 65537)
        fails("64 KiB", inspect_profile, profile)
        profile.write_text('{"maxColors":0}')
        fails("minimum",inspect_profile,profile)
        profile.write_bytes(saved)
        plan=call("analyze_frames",operation=dict(kind="validate",planRepairs=True))
        assert {"empty","duplicate","duration"} <= {i["kind"] for i in plan["issues"]}
        changes=plan["repairPlan"]
        assert changes==[dict(frame=i,expectedMs=10,durationMs=20) for i in (1,2,3)]
        fails("Stale repair",repair,[changes[0],dict(changes[1],expectedMs=99)])
        fails("Duplicate repair",repair,[changes[0]]*2)
        assert info()["frameDurationsMs"]==[10,10,10,90]
        assert path.read_bytes()==original
        assert repair(changes[:2])["applied"]==2
        after=path.read_bytes()
        assert repair(changes[:2])["applied"]==0
        assert path.read_bytes()==after
        assert info()["frameDurationsMs"]==[20,20,10,90]
        if backend!="batch":
            call("undo_redo",action="undo")
            assert info()["frameDurationsMs"]==[10,10,10,90]
            call("undo_redo",action="redo")
            assert info()["frameDurationsMs"]==[20,20,10,90]
        for n in range(rounds):
            rid=f"{backend}-loop-{n}"
            ms=30 if n%2==0 else 20
            fix=[dict(frame=1,expectedMs=50-ms,durationMs=ms)]
            opts=dict(requestId=rid)
            if live:
                site=info()
                opts.update(expectedRevision=site["revision"],expectedContext=site["contextRevision"])
            assert repair(fix,**opts)["applied"]==1
            assert repair(fix,**opts)["applied"]==1
            state=c.call("get_status",requestId=rid)
            assert state["state"]=="completed" and state["replayable"]
            assert inspect_profile(profile)==report
            assert info()["frameDurationsMs"]==[ms,20,10,90]
        print(backend, "workflow checks passed,",rounds,"edit/replay/query/style cycles",flush=True)
    finally:
        if backend!="batch":
            call("close_sprite",discardChanges=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--server",type=Path,default=SERVER)
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--stress",action="store_true")
    parser.add_argument("--live-only",action="store_true")
    opts=parser.parse_args()
    if not __debug__:
        parser.error("assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp).resolve()
        for backend in (["live"] if opts.live_only else ["batch","session"]+(["live"] if opts.live else [])):
            with session(opts.server.absolute(),folder,backend=="live") as client:
                check(client,folder,backend,100 if opts.stress else 1)
