# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow==12.2.0", "psutil==7.2.2", "tiktoken==0.12.0"]
# ///
"""Benchmark real MCP calls on disposable Moonrun copies. Emit JSON Lines on stdout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import sys
import tempfile
from threading import Event
from time import perf_counter, sleep

from PIL import Image
import psutil
import tiktoken

from acceptance import Client, SERVER, op, session, wait_for_editor
from moonrun import DURATIONS, FRAMES, SOURCE, check_gif, check_image, reference_frames

MODEL = "gpt-4.1-2025-04-14"
INTERVAL = 0.005
STEPS = [dict(frame=i, layer="Forest", pixels=[dict(x=i, y=2, color="#ff3300")])
         for i in range(1, 21)]


def ms(start):
    return (perf_counter() - start) * 1000


class TimedClient(Client):
    def __init__(self, *args, **kwargs):
        self.start = perf_counter()
        super().__init__(*args, **kwargs)
        self.ready_ms = ms(self.start)

    def rpc(self, method, params, notice=False):
        reply = super().rpc(method, params, notice)
        if method == "notifications/initialized":
            self.init_ms = ms(self.start)
        return reply


def reference():
    frames = reference_frames()
    edited = [im.copy() for im in frames]
    for step in STEPS:
        im = edited[step["frame"] - 1]
        pixel, = step["pixels"]
        pos = (pixel["x"], pixel["y"])
        assert im.getpixel(pos) != (255, 51, 0, 255)
        im.putpixel(pos, (255, 51, 0, 255))
    return frames, edited


def check_saved(c, root, path, expected):
    # Reopen the saved file on disk with a separate Batch process, outside timing.
    args = dict(backend="batch", sprite=str(path))
    info = c.call("inspect_sprite", **args, operation=dict(kind="info"))
    assert info["frameDurationsMs"] == DURATIONS
    out = c.call("export_assets", **args, operation=dict(kind="image", file=str(root / "verify.png")))
    files = [root / f"verify{i}.png" for i in FRAMES]
    assert sorted(out["files"]) == sorted(map(str, files))
    for i, file in enumerate(files, 1):
        with Image.open(file) as image:
            check_image(image, expected[i-1], i)


def export_gif(c, root, target, expected):
    path = root / "movie.gif"
    operation = dict(kind="gif", frames=FRAMES, file=str(path))
    start = perf_counter()
    result = c.call("export_assets", **target, operation=operation)
    elapsed = ms(start)
    assert result["frames"] == FRAMES and result["durationsMs"] == DURATIONS
    check_gif(path, expected, DURATIONS)
    return elapsed


def tokens(encoding, value):
    return len(encoding.encode_ordinary(json.dumps(value, ensure_ascii=False, separators=(",", ":"))))


def catalog_cost(c, encoding):
    tools = list(c.catalog.values())
    return dict(tools=len(tools), catalog_tokens=tokens(encoding, tools),
                input_schemas_tokens=tokens(encoding, [t["inputSchema"] for t in tools]),
                **{name + "_schema_tokens": tokens(encoding, c.catalog[name]["inputSchema"])
                   for name in ("draw", "apply_batch")})


def edits(c, target, grouped):
    if grouped:
        requests = [dict(name="apply_batch", arguments=dict(**target, operations=[
            op("draw.pixels", **step) for step in STEPS]))]
    else:
        requests = [dict(name="draw", arguments=dict(**target, operation=dict(kind="pixels", **step)))
                    for step in STEPS]
    exchanges = []
    for request in requests:
        response = c.rpc("tools/call", request)
        assert not response.get("isError"), response
        assert all(block["type"] == "text" for block in response["content"])
        exchanges.append((request, response["content"]))
    return exchanges


def rss_pair(server, persistent):
    editors = [persistent] if persistent else server.children()
    editor_bytes = 0
    for proc in editors:
        try:
            editor_bytes += proc.memory_info().rss
        except psutil.NoSuchProcess:
            if persistent:
                raise
            # A transient Batch worker may exit between enumeration and reading.
    return server.memory_info().rss, editor_bytes


def memory_edits(c, target, gui):
    server = psutil.Process(c.p.pid)
    persistent = gui
    if target["backend"] == "session":
        # The worker is stable. Avoid repeatedly scanning the whole process table.
        persistent, = server.children()
    stop = Event()

    def sample():
        points = []
        while not stop.is_set():
            start = perf_counter()
            points.append((start, *rss_pair(server, persistent)))
            stop.wait(max(0, INTERVAL - (perf_counter() - start)))
        return points

    sleep(.25)
    idle = rss_pair(server, persistent)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(sample)
        try:
            edits(c, target, False)
        finally:
            stop.set()
        samples = pending.result()
    assert len(samples) >= 2 and max(p[2] for p in samples) > 0, "insufficient editor RSS samples"
    return dict(idle=idle, peak=[max(p[i] for p in samples) for i in (1, 2)],
                samples=len(samples), interval_ms=median(
                    (b[0]-a[0])*1000 for a, b in zip(samples, samples[1:])))


@contextmanager
def connected(root, mode, gui):
    live = mode == "live"
    with session(SERVER, root, live, client_type=TimedClient) as c:
        if live:
            assert wait_for_editor(c), "Start a dedicated empty editor"
            port = c.call("get_status")["live"]["port"]
            assert any(conn.status == "ESTABLISHED" and conn.raddr and conn.raddr.port == port
                       for conn in gui.net_connections("tcp")), "Live PID does not own the bridge"
            assert not c.call("inspect_editor", backend=mode, operation=dict(kind="sprites"))
        yield c
        if live:
            assert not c.call("inspect_editor", backend=mode, operation=dict(kind="sprites"))


def trial(mode, case, gui, original, images, encoding):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        path = root / "moon.aseprite"
        path.write_bytes(original)
        with connected(root, mode, gui) as c:
            result = {}
            target = dict(backend=mode, sprite=path.name)
            start = perf_counter()
            # Batch edits already open, save and close internally. Only the cold
            # open probe sends a standalone open_sprite to that backend.
            if mode != "batch" or case == "memory":
                opened = c.call("open_sprite", backend=mode, file=str(path))
                if mode != "batch":
                    target["sprite"] = opened["id"]
            opened_at = perf_counter()
            if case == "memory":
                assert opened["frameDurationsMs"] == DURATIONS
                result.update(init_ms=c.init_ms, ready_ms=c.ready_ms, open_ms=(opened_at-start)*1000,
                              first_ms=(opened_at-c.start)*1000)
                result.update(memory_edits(c, target, gui))
            elif case == "gif":
                result["gif_ms"] = export_gif(c, root, target, images[0])
            else:
                calls = edits(c, target, case == "grouped")
                result["edit_ms"] = ms(opened_at)
            if mode != "batch":
                if case != "gif":
                    c.call("save_sprite", **target)
                c.call("close_sprite", **target)
            if case == "memory":
                sleep(.25)
                result["closed"] = rss_pair(psutil.Process(c.p.pid), gui)
            elif case == "gif":
                assert path.read_bytes() == original
            else:
                result.update(total_ms=ms(start) if mode != "batch" else result["edit_ms"],
                              calls=len(calls),
                              request_tokens=sum(tokens(encoding, req) for req, _ in calls),
                              response_tokens=sum(tokens(encoding, rep) for _, rep in calls))
            if case != "gif":
                check_saved(c, root, path, images[1])
            assert SOURCE.read_bytes() == original
            return result


def emit(**record):
    row = {k: round(v, 4) if isinstance(v, float) else v for k, v in record.items()}
    print(json.dumps(row, separators=(",", ":")), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-pid", type=int, help="PID of the dedicated empty Aseprite GUI")
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    if args.rounds < 1 or not __debug__:
        parser.error("Use at least one round and enable assertions")
    gui = psutil.Process(args.live_pid) if args.live_pid is not None else None
    encoding = tiktoken.encoding_for_model(MODEL)
    original = SOURCE.read_bytes()
    images = reference()
    with tempfile.TemporaryDirectory() as tmp, connected(Path(tmp), "batch", None) as c:
        editor = c.call("get_status")["batch"]
        assert len(c.catalog) == 42
        emit(server=c.info["serverInfo"], sha256=sha256(SERVER.read_bytes()).hexdigest(),
             source_sha256=sha256(original).hexdigest(), editor=editor["version"], os=editor["os"],
             python=platform.python_version(), model=MODEL, encoding=encoding.name,
             client="aseprite-check/1", rounds=args.rounds, sample_target_ms=INTERVAL*1000,
             **catalog_cost(c, encoding))
    modes = ["batch", "session"] + (["live"] if gui else [])
    records = {}
    for i in range(args.rounds + 1):
        for mode in modes:
            print(f"{i or 'warmup'} {mode}", file=sys.stderr, flush=True)
            pair = ["single", "grouped"]
            if i % 2 == 0:
                pair.reverse()
            for case in ["memory", *pair, "gif"]:
                row = trial(mode, case, gui if mode == "live" else None, original, images, encoding)
                if i:
                    emit(round=i, backend=mode, case=case, **row)
                    records.setdefault((mode, case), []).append(row)
        modes = modes[1:] + modes[:1]
    for key, rows in records.items():
        print(*key, {k: [median(col) for col in zip(*(r[k] for r in rows))]
                     if isinstance(v, (list, tuple)) else median(r[k] for r in rows)
                     for k, v in rows[0].items()}, file=sys.stderr)


if __name__ == "__main__":
    main()
