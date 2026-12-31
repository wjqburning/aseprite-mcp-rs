"""Independent checks shared by the Moonrun benchmarks and server comparison."""
import json

from PIL import Image, ImageSequence

from acceptance import ROOT

SOURCE = ROOT / "docs/assets/moonrun.aseprite"
FRAMES = list(range(1, 25))
DURATIONS = [80] * len(FRAMES)


def reference_frames():
    # The checked-in atlas supplies an independent expected image for each frame.
    assets = ROOT / "site/assets"
    cells = json.loads((assets / "moonrun.paper2dsprites").read_text())["frames"]
    assert [c["sourceFrame"] for c in cells] == FRAMES
    assert [c["durationMs"] for c in cells] == DURATIONS
    atlas = Image.open(assets / "moonrun.png").convert("RGBA")
    frames = []
    for cell in cells:
        r = cell["frame"]
        x, y = r["x"], r["y"]
        assert (r["w"], r["h"]) == (192, 54)
        frames.append(atlas.crop((x, y, x + 192, y + 54)))
    return frames


def check_image(frame, expected, index):
    assert frame.size == expected.size
    assert frame.convert("RGBA").tobytes() == expected.tobytes(), f"pixel mismatch in frame {index}"


def check_gif(path, expected, durations):
    with Image.open(path) as image:
        assert image.n_frames == len(FRAMES)
        for i, frame in enumerate(ImageSequence.Iterator(image), 1):
            assert frame.info["duration"] == durations[i-1]
            check_image(frame, expected[i-1], i)
