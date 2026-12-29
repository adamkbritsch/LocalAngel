"""THE BOX GATE: a word that is seen is under its box on every frame of the finished film.

A black box that goes with a word (wordbox.py, 2026-12-29) is painted by frame number, and the scan has shown that
the word cannot be read under it. That was on pictures of the scan. What is sent is a file, and every count in it is
right without a single box: a piece that was copied and not encoded, a picture that slipped a frame, a box painted a
moment late. And unlike a black screen, one frame of it is enough to read a word. So every frame that carries a box is
read back, and the one before and the one after:

  - UNDER THE BOX IT IS BLACK. All of it, a few pixels in from its edge, where the encoder leaves a little of what is
    beside it. Not on the average: one letter is a word somebody can read.
  - ROUND IT, IT IS THE FILM'S OWN FRAME, by the edge gate's measure and its two ways to be wrong (edgeqc: another
    picture, or the frame next door). A box is where the word is on THAT frame; over the one before it the word would
    stick out.

It asks of a frame what the plan says of it, so a frame under a black screen is left to the gates that have it.
Those hold the frame beside a black screen to the film's own, and such a frame can carry a box: they are handed the
film's frame WITH its box (`reader`), and no number of theirs moves.

BOTH DIRECTIONS OF ERROR ARE SEVERE here too. A frame the edition will not give is a refusal, one the source will not
give is counted and said; whether the word is covered needs no source.
"""
import cancel
import edgeqc
import framepipe

FFMPEG = edgeqc.FFMPEG

# The small picture both files are read as: at most so many times the edge gate's own, so its measure can be made from
# it. At 960 wide a letter of a word somebody can read is several pixels.
TIMES = 6
EDGE_PX = 4             # of the film: what the encoder may leave inside the edge of a box
CHUNK = 16              # frames held at a time, of each file, by the engine itself: nothing ends that for an AI session
TIMEOUT = 300


def small_of(size):
    """PURE. (w, h) the films are read at: whole multiples of the edge gate's picture, never larger than the film."""
    return tuple(n * max(1, min(TIMES, int(full) // n)) for n, full in zip((edgeqc.W, edgeqc.H), size))


def _share(a, b, n, full):
    """PURE. How much of each of the `n` small pixels along a side of `full` lies between a and b."""
    import numpy as np
    at = np.arange(n + 1) * (float(full) / n)
    return np.clip(np.minimum(at[1:], b) - np.maximum(at[:-1], a), 0, None) * n / float(full)


def expected(grey, small, boxes, size):
    """PURE. A small grey frame of the film as it is once these boxes are painted on it: black, by how much of each
    pixel they cover. The very frame when there are none."""
    import numpy as np
    at = [b for b in (framepipe.on_pixels(box, *size) for box in boxes or []) if b]
    if not at:
        return grey
    left = np.frombuffer(grey, np.uint8).reshape(small[1], small[0]).astype(float)
    for x0, y0, x1, y1 in at:
        left *= 1 - np.outer(_share(y0, y1, small[1], size[1]), _share(x0, x1, small[0], size[0]))
    return np.rint(left).astype(np.uint8).tobytes()


def reader(source, boxes, size, rate, abort=None, read=None):
    """How the gates that hold a frame to the film's own (edgeqc, maskqc) read one: of the source, each frame comes with the
    boxes it has in the edition. None where no frame has any, and they read as they always did."""
    if not boxes:
        return None
    read = read or (lambda path, frame, count: edgeqc._read(path, frame, count, rate, FFMPEG, edgeqc.TIMEOUT, abort))

    def painted(path, frame, count, *_how):
        got = read(path, frame, count)
        if path != source:
            return got
        return [expected(f, (edgeqc.W, edgeqc.H), boxes.get(frame + i), size) for i, f in enumerate(got)]
    return painted


def runs(boxes, spans):
    """PURE. [(first, end)] of the frames that carry a box, one after another, less those under a black screen."""
    out = []
    for n in sorted(boxes or {}):
        if any(a <= n < b for a, b in spans or []):
            continue
        if out and out[-1][1] == n:
            out[-1][1] = n + 1
        else:
            out.append([n, n + 1])
    return [tuple(r) for r in out]


def lightest(grey, small, boxes, size):
    """PURE. The brightest pixel under these boxes, EDGE_PX in from their edges. None where one of them lies off the
    picture: nothing was painted for it, so the word has no cover."""
    import numpy as np
    a = np.frombuffer(grey, np.uint8).reshape(small[1], small[0])
    worst, at = None, [framepipe.on_pixels(box, *size) for box in boxes]
    for x0, y0, x1, y1 in at if all(at) else []:
        inside = []
        for lo, hi, n, full in ((y0, y1, small[1], size[1]), (x0, x1, small[0], size[0])):
            whole = np.flatnonzero(_share(lo + EDGE_PX, hi - EDGE_PX, n, full) > 0.999)
            inside.append(whole if len(whole) else np.array([int((lo + hi) / 2.0 * n / full)]))
        worst = max(worst or 0, int(a[np.ix_(*inside)].max()))
    return worst


def _shrunk(grey, small):
    """The edge gate's picture, made from ours."""
    import numpy as np
    a = np.frombuffer(grey, np.uint8).reshape(edgeqc.H, small[1] // edgeqc.H, edgeqc.W, small[0] // edgeqc.W)
    return a.astype(float).mean(axis=(1, 3))


def judge(n, edition, source, boxes, size, rate=None):
    """PURE. One frame's row: {frame, lightest, difference, verdict, message}. `source` maps frame -> the film's for `n` and
    its neighbours, `boxes` frame -> its boxes (none: the frame beside a run). Verdicts: "same", "shown" (the word is not
    covered), "wrong" (another picture), "missing" (the edition gave no frame), "unread" (the film gave none)."""
    import numpy as np
    small = small_of(size)
    where = "frame %d%s" % (n, " (%s)" % edgeqc.clock(n, rate) if rate else "")
    row = {"frame": n, "lightest": None, "difference": None}
    if not edition:
        return dict(row, verdict="missing", message="%s could not be read from the edition" % where)
    row["lightest"] = lightest(edition, small, boxes.get(n) or [], size)
    if boxes.get(n) and (row["lightest"] is None or row["lightest"] > edgeqc.BLACK):
        return dict(row, verdict="shown", message="the box over a written word is not black at %s" % where)
    if not (source or {}).get(n):
        return dict(row, verdict="unread", message="%s could not be read from the source" % where)
    # With THIS frame's boxes on all of them: they are painted by number, whatever picture came.
    mine = _shrunk(edition, small)
    off = dict((k, float(np.abs(mine - _shrunk(expected(f, small, boxes.get(n), size), small)).mean())) for k, f in source.items() if f)
    row["difference"] = round(off[n], 2)
    near = min((k for k in off if k != n), key=off.get, default=None)
    slipped = near is not None and off[n] >= edgeqc.SLIP_FLOOR and off[near] * edgeqc.SLIP_RATIO <= off[n]
    if off[n] < edgeqc.REFUSE and not slipped:
        return dict(row, verdict="same", message="")
    return dict(row, verdict="wrong", message="%s, with a box over a written word, is not the film's frame (it differs by %.1f)%s"
                % (where, off[n], "; it is the film's frame %d" % near if slipped else ""))


def check(edition, source, boxes, spans, rate, size, total, ffmpeg=FFMPEG, abort=None, on_progress=None):
    """(ok, report). `boxes` is {frame: [(x0, y0, x1, y1)]} (pass2.boxes_by_frame), `spans` the black ranges. Reads every
    frame of `boxes` and its neighbours from both files, `CHUNK` at a time. `on_progress(n, total)` after each. The report:
    {ok, places, frames, same, unread, wrong, lightest, largest, failures: [message], refused: [[first, end]], verdict |
    error}."""
    small, places = small_of(size), runs(boxes, spans)
    todo = [(max(0, a - 1), min(int(total), b + 1)) for a, b in places]
    of, rows, done = sum(b - a for a, b in todo), [], 0

    def read(path, a, b):
        return dict(zip(range(a, b), edgeqc._read(path, a, b - a, rate, ffmpeg, TIMEOUT, abort, small) if path else []))
    for first, end in todo:
        for a in range(first, end, CHUNK):
            b = min(end, a + CHUNK)
            mine, film = read(edition, a, b), read(source, max(0, a - 1), min(int(total), b + 1))
            if cancel.stopped(abort):        # what was cut off is no picture, and proves nothing
                return False, {"ok": False, "cancelled": True, "error": cancel.REASON}
            rows += [judge(n, mine.get(n), dict((k, film[k]) for k in (n - 1, n, n + 1) if k in film), boxes, size, rate)
                     for n in range(a, b) if not any(lo <= n < hi for lo, hi in spans or [])]
            done += b - a
            if on_progress:
                on_progress(done, of)
    wrong = [r for r in rows if r["verdict"] in ("shown", "wrong", "missing")]
    unread = sum(1 for r in rows if r["verdict"] == "unread")
    seen = [r for r in rows if r["difference"] is not None and r["verdict"] == "same"]
    report = {"ok": not wrong, "places": len(places), "frames": sum(b - a for a, b in places), "same": len(seen), "unread": unread,
              "wrong": len(wrong), "lightest": max((r["lightest"] or 0 for r in rows), default=None),
              "largest": max((r["difference"] for r in seen), default=None), "failures": [r["message"] for r in wrong[:20]],
              "refused": [list(r) for r in runs(dict.fromkeys(r["frame"] for r in wrong), [])]}
    if wrong:
        report["error"] = "box QC: %s%s" % (wrong[0]["message"], "" if len(wrong) == 1 else " (and %d more)" % (len(wrong) - 1))
        return False, report
    report["verdict"] = "box QC: no box to check" if not rows else (
        "box QC: a written word is under its box on %d frame(s), and what is round it is the film's own%s"
        % (report["frames"], "; %d could not be compared" % unread if unread else ""))
    return True, report
