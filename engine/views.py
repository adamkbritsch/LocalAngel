"""What is shown of a picture, and where a box in it lies in the whole (2026-12-29). For seen.py, which asks the describing model about
a film's pictures, and wordbox.py, which paints them.

A part of a picture is (x0, y0, x1, y1), 0 to 1. The model gives its boxes as 0 to 1000 in what it was shown."""

WIDTH = 1920                    # a film's picture as it is looked at: its own size, or this wide
CLOSE_X, CLOSE_Y = 3.0, 4.0     # a closer look is so many of a word's box wide and high...
CLOSE_LEAST = (320, 180)        # ...and no smaller than this part of a picture WIDTH wide


def picture_size(size):
    """PURE. (w, h) of the pictures a film is looked at in (seen.build_stills_command), and a word is followed in."""
    w, h = int(size[0]), int(size[1])
    small = min(WIDTH, w)
    return small, (small * h + w) // (2 * w) * 2


def near(box, w, h):
    """PURE. What is shown for a closer look at `box`."""
    out = []
    for a, b, size, times, least in ((box[0], box[2], w, CLOSE_X, CLOSE_LEAST[0]), (box[1], box[3], h, CLOSE_Y, CLOSE_LEAST[1])):
        half, middle = max(times * (b - a), float(least) / size) / 2.0, (a + b) / 2.0
        out.append((max(0.0, middle - half), min(1.0, middle + half)))
    return (out[0][0], out[1][0], out[0][1], out[1][1])


def back(box, crop):
    """PURE. A model's box in `crop` (the whole picture without one), as a part of the picture."""
    x0, y0, x1, y1 = crop or (0.0, 0.0, 1.0, 1.0)
    return (x0 + box[0] / 1000.0 * (x1 - x0), y0 + box[1] / 1000.0 * (y1 - y0),
            x0 + box[2] / 1000.0 * (x1 - x0), y0 + box[3] / 1000.0 * (y1 - y0))


def within(box, crop):
    """PURE. The other way round: a part of the picture as the model would give it in `crop`."""
    x0, y0, x1, y1 = crop or (0.0, 0.0, 1.0, 1.0)
    return ((box[0] - x0) / (x1 - x0) * 1000.0, (box[1] - y0) / (y1 - y0) * 1000.0,
            (box[2] - x0) / (x1 - x0) * 1000.0, (box[3] - y0) / (y1 - y0) * 1000.0)


def rounded(box):
    """PURE. In few enough digits to be the same in the next run: an answer is kept under what was shown."""
    return tuple(round(v, 4) for v in box)


def on(box, others):
    """PURE. How much of `box` the others lie on, all of them together, 0 to 1."""
    n, hit = 24, 0
    for i in range(n):
        x = box[0] + (i + 0.5) / n * (box[2] - box[0])
        for j in range(n):
            y = box[1] + (j + 0.5) / n * (box[3] - box[1])
            hit += any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in others)
    return hit / float(n * n)
