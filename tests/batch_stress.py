"""Repeat the macOS exit investigation through the built MCP server, without a live bridge."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, quantiles
import tempfile
import time

from acceptance import SERVER, session, tile_checks


def exercise(root, case, worker, count):
    folder = root / f"{case}-{worker}"
    folder.mkdir()
    durations = []
    failures = []
    with session(SERVER, folder, False, {"ASEPRITE_USER_DIR": str(folder / "config")}) as c:
        if case == "tile":
            tile_checks(c, folder)
        for i in range(count):
            start = time.monotonic()
            try:
                if case == "tile":
                    result = c.call("inspect_tiles", backend="batch", sprite="tiles.aseprite",
                                    operation=dict(kind="tilemap", layer="map2", action="get", frame=1))
                    assert result["rows"] == [[1,0],[0,0]], result
                elif case == "script":
                    assert c.call("run_lua", backend="batch", code="return app.isUIAvailable", mutates=False) is False
                else:
                    assert c.call("run_cli", args=[])["exitCode"] == 0
            except RuntimeError as error:
                # Record every failed invocation. Never replay an operation.
                failures.append((worker, i, round(time.monotonic() - start, 3), str(error)))
            else:
                durations.append((time.monotonic() - start) * 1000)
    return durations, failures


def main():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    errors = 0
    with tempfile.TemporaryDirectory(prefix="ase-stress-") as tmp:
        for case, workers, total in [("tile",1,140), ("script",1,250), ("script",2,420), ("bare",2,600)]:
            with ThreadPoolExecutor(workers) as pool:
                group = Path(tmp).resolve() / f"{case}-x{workers}"
                group.mkdir()
                runs = [pool.submit(exercise, group, case, i, total // workers) for i in range(workers)]
                samples, failures = [], []
                for run in runs:
                    durations, failed = run.result()
                    samples.extend(durations)
                    failures.extend(failed)
            errors += len(failures)
            print(f"{case} x{workers}: {len(samples)}/{total} successful", flush=True)
            if len(samples) > 1:
                print(f"milliseconds: median {median(samples):.1f}, p95 {quantiles(samples,n=20)[18]:.1f}, max {max(samples):.1f}")
            for failure in failures:
                print(failure)
    if errors:
        raise SystemExit(f"{errors} failed requests")


if __name__ == "__main__":
    main()
