"""Worker entry point: draw caption lines as coverage maps the renderer lays onto a black frame.

Same seam as the other workers — files on disk plus line markers on stdout.
Markers: CAPTIONS <path>, ERR <reason>.

WHY THE WORKER DRAWS TEXT (2026-12-27). The caption used to be ffmpeg's `drawtext`, and
Homebrew's ffmpeg stopped shipping that filter on 2026-12-14 (it needs libfreetype), which broke
every render on the Mac. The engine cannot draw type itself: it runs on the system Python with
numpy and nothing else. This venv already carries Pillow on both machines, so the text is drawn
here, once per film, and the engine only has to blend bytes (engine/framepipe.py).

Input (--spec): {"font": path, "size": px, "max_width": px, "min_size": px, "dir": folder,
"items": [{"id", "text", "size"?}]}. An item's own "size" wins over the spec's: a black screen
carries its reason in one size and the sentence under it in a larger one (engine/captions.py). Output (--out): {"schema", "results": [{"id", "pgm", "w", "h",
"size"}]}. Each .pgm is a binary greymap, one byte a pixel: how much of that pixel the glyphs
cover (0 none, 255 all). COVERAGE, not a colour — what brightness a caption is drawn at depends
on the film's transfer function, and that is the engine's to know.

A line wider than `max_width` is drawn SMALLER until it fits (down to `min_size`): text that runs
off the frame cannot be read at any size.
"""

import argparse
import json
import os
import sys

SCHEMA = 1
MARGIN = 2


def fitted_size(width_at, size, max_width, min_size):
    """PURE. The largest size <= `size` at which the line is no wider than `max_width`.
    `width_at(size)` measures. Proportional first guess, then down a pixel at a time: glyph
    widths are not exactly linear in the size."""
    size, min_size = int(size), max(1, int(min_size))
    w = width_at(size)
    if not max_width or w <= max_width or size <= min_size:
        return size
    guess = max(min_size, int(size * float(max_width) / float(w)))
    while guess > min_size and width_at(guess) > max_width:
        guess -= 1
    return guess


def draw(text, font_path, size, max_width=0, min_size=12):
    """(w, h, bytes, size_used). One line of text as a coverage map."""
    from PIL import Image, ImageDraw, ImageFont

    def font(px):
        return ImageFont.truetype(font_path, int(px))

    def width_at(px):
        left, _t, right, _b = font(px).getbbox(text)
        return (right - left) + 2 * MARGIN

    used = fitted_size(width_at, size, max_width, min_size)
    f = font(used)
    left, _top, right, _bottom = f.getbbox(text)
    ascent, descent = f.getmetrics()
    w, h = (right - left) + 2 * MARGIN, ascent + descent + 2 * MARGIN
    im = Image.new("L", (max(1, w), max(1, h)), 0)
    ImageDraw.Draw(im).text((MARGIN - left, MARGIN), text, font=f, fill=255)
    return im.size[0], im.size[1], im.tobytes(), used


def write_pgm(path, w, h, data):
    part = path + ".part"
    with open(part, "wb") as f:
        f.write(("P5\n%d %d\n255\n" % (w, h)).encode("ascii"))
        f.write(data)
    os.replace(part, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="LocalAngel caption worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        print("ERR caption spec unreadable: %s" % e, flush=True)
        return 1
    font_path = spec.get("font")
    if not font_path or not os.path.exists(font_path):
        print("ERR no font at %s" % font_path, flush=True)
        return 1
    out_dir = spec.get("dir") or os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)
    results = []
    for k, item in enumerate(spec.get("items") or []):
        text = str(item.get("text") or "")
        if not text.strip():
            continue
        try:
            w, h, data, used = draw(text, font_path,
                                    int(item.get("size") or spec.get("size") or 54),
                                    int(spec.get("max_width") or 0),
                                    int(spec.get("min_size") or 12))
        except Exception as e:  # noqa: BLE001 — a caption that cannot be drawn fails the job
            print("ERR could not draw a caption: %s" % str(e)[:200], flush=True)
            return 1
        if not any(data):
            print("ERR the font drew nothing for a caption (%s)" % os.path.basename(font_path),
                  flush=True)
            return 1
        pgm = os.path.join(out_dir, "caption%04d.pgm" % k)
        write_pgm(pgm, w, h, data)
        results.append({"id": item.get("id"), "pgm": pgm, "w": w, "h": h, "size": used})
    part = a.out + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "results": results}, f)
    os.replace(part, a.out)
    print("CAPTIONS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
