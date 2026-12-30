"""Worker entry point: follow a written word through the frames of a shot, and make the pictures the reader is shown.

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, FOLLOWED <path>, ERR <reason>.

The engine (wordbox.py) decides what is looked for and what the answers mean; it has numpy and nothing else, so what needs
OpenCV or an image file is done here. Nothing here asks a model anything, and it needs no graphics card.

Input (--spec): {"pieces": [{"id", "raw", "w", "h", "n", "looks": {number of a frame: [[x0, y0, x1, y1], ...]}}],
"pictures": [{"id", "image", "out", "boxes"?, "crop"?, "wide"?}]}. `raw` holds the shot's `n` frames one after another, a
byte a pixel, grey. A picture's boxes and crop are parts of it, 0 to 1: the boxes are painted black, the crop is cut out and
made `wide` pixels wide, at most four times its size.

Output (--out): {"schema", "results": [{"id", "boxes": [a frame's boxes, ...], "sure": [...], "why"}], "pictures": [id]}.
A shot that cannot be followed has no boxes and says why (followcore.py), and one that breaks costs only itself.
"""

import argparse
import json
import os
import sys

import numpy as np

import followcore

SCHEMA = 1
LARGER = 4.0            # a picture is never blown up more than this: there is nothing more to see in it


def frames_of(piece):
    """The shot's frames, read from the disk as they are asked for."""
    w, h, n = int(piece["w"]), int(piece["h"]), int(piece["n"])
    there = os.path.getsize(piece["raw"]) // (w * h)
    if there != n:
        raise ValueError("%d of %d frames were there" % (there, n))
    return np.memmap(piece["raw"], np.uint8, "r", shape=(n, h, w))


def followed(piece):
    """The answer for one shot."""
    try:
        frames = frames_of(piece)
        got = followcore.follow(list(frames), dict((int(n), b) for n, b in (piece.get("looks") or {}).items()))
    except Exception as e:  # noqa: BLE001 — one shot that breaks is that shot's black screen
        return {"id": piece.get("id"), "boxes": [], "sure": [], "why": str(e)[:200] or type(e).__name__}
    if got["why"]:
        return {"id": piece.get("id"), "boxes": [], "sure": [], "why": got["why"]}
    n = len(frames)
    return {"id": piece.get("id"), "why": "", "sure": [round(float(got["sure"].get(i, 0.0)), 3) for i in range(n)],
            "boxes": [[[round(float(v), 2) for v in b] for b in got["boxes"].get(i, [])] for i in range(n)]}


def picture(item):
    """Paint, cut out, enlarge, save. True when it is there."""
    from PIL import Image, ImageDraw
    try:
        im = Image.open(item["image"]).convert("RGB")
        w, h = im.size
        pen = ImageDraw.Draw(im)
        for x0, y0, x1, y1 in item.get("boxes") or []:
            pen.rectangle((x0 * w, y0 * h, x1 * w - 1, y1 * h - 1), fill=(0, 0, 0))
        if item.get("crop"):
            x0, y0, x1, y1 = item["crop"]
            im = im.crop((max(0, round(x0 * w)), max(0, round(y0 * h)), min(w, round(x1 * w)), min(h, round(y1 * h))))
            k = max(1.0, min(LARGER, float(item.get("wide") or 0) / im.width))
            if k > 1.0:
                im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
        im.save(item["out"] + ".part", "JPEG", quality=93)
        os.replace(item["out"] + ".part", item["out"])
        return True
    except (OSError, ValueError):
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="LocalAngel following worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        print("ERR following spec unreadable: %s" % e, flush=True)
        return 1
    pieces, results = spec.get("pieces") or [], []
    for i, piece in enumerate(pieces):
        results.append(followed(piece))
        print("PROGRESS %d/%d" % (i + 1, len(pieces)), flush=True)
    made = [item["id"] for item in spec.get("pictures") or [] if picture(item)]
    with open(a.out + ".part", "w") as f:
        json.dump({"schema": SCHEMA, "results": results, "pictures": made}, f)
    os.replace(a.out + ".part", a.out)
    print("FOLLOWED %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
