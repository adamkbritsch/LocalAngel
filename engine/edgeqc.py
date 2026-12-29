"""THE EDGE GATE: the frame either side of every black screen is the film's own frame.

A black screen hides a scene. The frame just before it and the frame just after it are the
first things a viewer sees of the film around it, and twice a frame of the hidden scene was
shown there while every count and every other gate was right:

  2026-12-27  every untouched stretch began a keyframe early, so the last frames of each hidden
              scene played after its black screen (user: "at 2:35 in the video it shows blood
              for a split second before cutting away").
  2026-12-28  ffmpeg repeated one frame early in a re-encoded stretch, so everything after it
              sat one frame late and the frame after one black screen (Drive, 53:57) was the
              hidden shot's last frame. Found only by comparing a whole edition with its source
              by hand: 479 of 480 frames right.

The mask gate (maskqc) cannot see either. It asks whether the frame beside a black screen is
NOT black, and a frame of the hidden scene is not black. It also looks at eight of a film's
scenes at most; Drive has twenty. So this gate reads the frame before and the frame after
EVERY black range from the edition, reads the same frame number from the source, and refuses
the edition where the two are different pictures.

WHAT IT COMPARES. Both frames are read at 160x90, grey, averaged down (area), so film grain
and what a re-encode does to it are gone and what is left is the shot. The measure is the mean
absolute difference in 8-bit codes. MEASURED 2026-12-28 on Drive (4K HDR, the 38 edges of its
19 black screens, 79 s on the Ally): the film's own frame differs from itself re-encoded by
0.11 to 0.30; the hidden shot's last frame differed from the frame that belonged there by 40.8.

TWO WAYS TO BE WRONG, because a black screen seldom ends on a cut (VidAngel marks six-second
slots, not shots). MEASURED on those 38 edges, the source's frame against its hidden neighbour:
2 sit on a cut (40.8 and 14.5), 12 are the same shot moving (1.0 to 4.8), 24 are the same shot
still (under 1.0).
  - ANOTHER PICTURE: the edition's frame is REFUSE or more from the film's. A cut.
  - ITS NEIGHBOUR: it is SLIP_FLOOR or more from the film's frame and SLIP_RATIO times nearer
    the frame next door. A re-encode cannot do that: its noise is added to the frame it was
    made from, so it leaves a frame nearest its own. Only a picture that slipped a frame does.
    MEASURED on the same edition: every one of the 38 frames is nearer its own source frame
    than either neighbour (nearest neighbour at 1.16 to 71 times its own distance; a slip
    needs a third). Held against the source frame next door instead, as a slipped picture
    would be, the edition's real frames are refused at 13 of the 38 edges, late or early;
    with the first rule alone, at 2.

THE BLACK SIDE OF EACH EDGE (2026-12-28). The same read brings the frame just INSIDE the
black range, its first or its last, and that one must be black. Nothing else asked that of
every black screen: the mask gate reads the ends of eight at most (Pulp Fiction has 46), so
a black screen that began a frame late or ended one early would have shown a frame of its
scene with every gate passing. MEASURED that day on Pulp Fiction's first edition (92 edges):
  - the edition's frame is 97.6 to 99.5% black, the rest its writing (black reads 0, the
    writing 69 to 97 at its brightest);
  - the source's frame in the same place is anything from 0 to 100% black, the median 17%.
    The film is dark: one in ten is over half black, and at 30:46 the hidden frames are 81
    and 86% black, as black as a black screen full of writing would be. So how black the
    frame is cannot be the test;
  - whose picture it is can. The edition's frame differs from the source's by 12.8 to 105,
    except at two black screens that end where the film is black itself (0.70).
A frame is refused when it is lit (SLIP_FLOOR above black) and SLIP_RATIO times nearer one
of the film's frames around it than it is to black, or when under half of it is black
whatever the source says. A hidden frame that is itself black is let through; nobody can
see it. A range that begins or ends the film has no edge on that side and is not looked at
there.

WHAT IT DOES NOT PROVE. A frame that is one off in a shot nothing moves in reads the same as
the right one. It is the same to a viewer too.

BOTH DIRECTIONS OF ERROR ARE SEVERE (maskqc says why: a refusal deletes an hour's render).
So it refuses only on a picture it has read from both files and found different. A frame the
SOURCE will not give is counted "not compared" and said so in the report, never refused: the
source not opening is no evidence about the edition. A frame the EDITION will not give is a
refusal, as it is for the mask gate. Every read is tried twice.

The seek is `timing.seek_seconds`, the one the render's own decode of the source and the mask
gate's reads of the edition already rest on, so a file both of those agree with cannot be
refused here over where a seek lands.
"""
import subprocess

import cancel
import probe
import procs
import timing
import versions

FFMPEG = versions.FFMPEG

W, H = 160, 90
# Mean absolute difference, 8-bit codes at 160x90, above which two frames are different
# pictures. See the measurements above: a re-encode of the same frame is 0.3 at most.
REFUSE = 8.0
# A frame this far from the film's own AND this many times nearer a neighbour IS the neighbour.
# The floor is three times the largest noise measured; under it the ratio is noise over noise.
SLIP_FLOOR = 1.0
SLIP_RATIO = 3.0
# A pixel at or under this is black. Black reads 0 in these frames and the dimmest writing
# measured peaks at 69; the room is for a file whose black sits at 16.
BLACK = 24
# Under this share of black pixels a frame is no black screen, whatever it is. The fullest
# black screen there can be (a reason, three lines of summary, two of captions) is 0.86.
MOSTLY = 0.5
TIMEOUT = 120


def build_read_command(ffmpeg, path, seconds, frames=1, size=(W, H)):
    """PURE. Decode `frames` consecutive frames, small and grey, to stdout.

    `-fps_mode passthrough` because the frames are counted: ffmpeg otherwise keeps a clock and
    may repeat or drop one to stay on it, which is the very fault of 2026-12-28. The filter is
    on a CHECK's decode, never the render's ("never put a filter on the picture decode" is
    about what goes into the edition)."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error"]
    if seconds is not None and float(seconds) > 0:
        cmd += ["-ss", "%.6f" % float(seconds)]
    cmd += ["-i", path, "-map", "0:v:0", "-frames:v", str(int(frames)), "-an", "-sn",
            "-fps_mode", "passthrough",
            "-vf", "scale=%d:%d:flags=area,format=gray" % size,
            "-f", "rawvideo", "-"]
    return cmd


def split_frames(raw, size=W * H):
    """PURE. The whole frames in a decode's output, in order. A cut-off last frame is dropped."""
    raw = raw or b""
    return [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]


def difference(a, b):
    """PURE. Mean absolute difference of two frames of the same size, or None."""
    if not a or not b or len(a) != len(b):
        return None
    return sum(abs(x - y) for x, y in zip(bytearray(a), bytearray(b))) / float(len(a))


def edges(spans, total):
    """PURE. [{frame, side, span, inside}] — the frame before and the frame after each black
    range, in film order. `spans` are half-open [start, end) and merged (pass2.mask_spans), so
    neither frame is black by plan. A range that begins the film has no frame before it, one
    that ends it none after. `inside` is the black frame next to it: the range's first frame
    for the frame before, its last for the frame after."""
    out = []
    total = int(total or 0)
    for a, b in spans or []:
        a, b = int(a), int(b)
        if b <= a:
            continue
        if a >= 1:
            out.append({"frame": a - 1, "side": "before", "span": (a, b), "inside": a})
        if total <= 0 or b < total:
            out.append({"frame": b, "side": "after", "span": (a, b), "inside": b - 1})
    return out


def clock(frame, rate):
    """PURE. h:mm:ss of a frame, for a person looking for it in a player."""
    s = timing.frames_to_seconds(int(frame), rate) or 0.0
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def judge(edge, edition, source, rate=None, refuse=REFUSE):
    """PURE. One edge's row: {frame, side, verdict, difference, nearest, message}.

    `edition` is the edition's frame; `source` maps frame number -> the source's frame for the
    edge's own frame and its neighbours (missing ones absent). Verdicts: "same", "wrong",
    "unread" (the source gave nothing to compare with), "missing" (the edition gave no frame).
    """
    n = int(edge["frame"])
    a, b = edge["span"]
    row = {"frame": n, "side": edge["side"], "span": [int(a), int(b)], "difference": None,
           "nearest": None}
    # The time is the FRAME's own: where to put a player to see it.
    where = "the frame %s the black screen at %s (frame %d)" % (
        edge["side"], clock(n, rate) if rate else "frame %d" % n, n)
    if not edition:
        row.update(verdict="missing", message="%s could not be read from the edition" % where)
        return row
    own = (source or {}).get(n)
    d = difference(edition, own)
    if d is None:
        row.update(verdict="unread", message="%s could not be read from the source" % where)
        return row
    row["difference"] = round(d, 2)
    # The nearer of the two frames next door. `nearest` is in the report whatever the verdict:
    # it is what the next person tuning this gate needs to see.
    near = None
    for k in (n - 1, n + 1):
        dk = difference(edition, (source or {}).get(k))
        if dk is not None and (near is None or dk < near[1]):
            near = (k, dk)
    if near is not None:
        row["nearest"] = round(near[1], 2)
    slipped = near is not None and d >= SLIP_FLOOR and near[1] * SLIP_RATIO <= d
    if d < refuse and not slipped:
        row.update(verdict="same", message="")
        return row
    # Which frame it IS, when it is a neighbour: that is the fault's signature and it says
    # which way the picture slipped.
    told = ""
    if near is not None and near[1] < d and near[1] < refuse:
        hidden = a <= near[0] < b
        told = "; it is the film's frame %d%s" % (
            near[0], ", a frame of the scene that was to be hidden" if hidden else "")
    row.update(verdict="wrong",
               message="%s is not the film's frame %d (it differs by %.1f)%s"
                       % (where, n, d, told))
    return row


def inside(edge, edition, source, rate=None):
    """PURE. The black side of one edge: {inside, black, verdict, message}.

    `edition` is the edition's frame at `edge["inside"]`; `source` maps frame number -> the
    source's frame for whatever was read around the edge (none is fine). `black` is the share
    of the frame at or under BLACK. Verdicts: "black", "shown" (a picture is there), "missing"
    (the edition gave no frame). The module's docstring has the measurements."""
    k = int(edge["inside"])
    a, b = edge["span"]
    where = "the %s frame of the black screen at %s (frame %d)" % (
        "first" if edge["side"] == "before" else "last",
        clock(k, rate) if rate else "frame %d" % k, k)
    row = {"inside": k, "black": None}
    if not edition:
        row.update(verdict="missing", message="%s could not be read from the edition" % where)
        return row
    px = bytearray(edition)
    share = sum(1 for v in px if v <= BLACK) / float(len(px))
    lit = sum(v - BLACK for v in px if v > BLACK) / float(len(px))
    row["black"] = round(share, 3)
    # Whose picture it is nearest, its own place first: where two of the film's frames are
    # the same picture, the one named is the one that belongs nearest here.
    near = None
    for f in sorted(source or {}, key=lambda f: (abs(f - k), f)):
        d = difference(edition, source[f])
        if d is not None and (near is None or d < near[1]):
            near = (f, d)
    if near is not None and lit >= SLIP_FLOOR and near[1] * SLIP_RATIO <= lit:
        row.update(verdict="shown",
                   message="%s is not black: it is the film's frame %d%s" % (
                       where, near[0],
                       ", a frame of the scene that was to be hidden"
                       if a <= near[0] < b else ""))
    elif share < MOSTLY:
        row.update(verdict="shown",
                   message="%s is not black (%d%% of it is)" % (where, round(share * 100)))
    else:
        row.update(verdict="black", message="")
    return row


def _read(path, frame, count, rate, ffmpeg, timeout, abort=None, size=(W, H)):
    """Frames `frame` .. `frame+count-1` of `path`, as many as came. Tried twice. The box gate reads a larger `size`."""
    cmd = build_read_command(ffmpeg, path,
                             timing.seek_seconds(int(frame), rate, late=probe.late_of(path)), count, size)
    for _try in (1, 2):
        try:
            r = procs.run_capture(cmd, timeout=timeout, abort=abort, text=False)
        except (OSError, subprocess.SubprocessError):
            continue
        got = split_frames(r.stdout, size[0] * size[1])
        if got:
            return got
    return []


def check(edition, source, spans, rate, total, ffmpeg=FFMPEG, abort=None, read=None,
          timeout=TIMEOUT, refuse=REFUSE, on_progress=None):
    """(ok, report). Reads the frame beside every black range from both files and compares,
    and holds the black frame next to it to black.

    `on_progress(n, total)` is called after each edge (two decodes of a 4K file each: 92
    edges on Pulp Fiction, minutes behind a page that said nothing, 2026-12-28).

    `read(path, frame, count)` -> [frame bytes] is injectable for the tests. The report:
    {ok, edges, same, unread, wrong, black, largest, failures: [message], rows,
    verdict | error}. `largest` is the biggest difference among the frames that passed;
    `black` counts the black frames that are."""
    reader = read or (lambda p, f, c: _read(p, f, c, rate, ffmpeg, timeout, abort))
    todo = edges(spans, total)
    rows = []
    for e in todo:
        if cancel.stopped(abort):
            return False, {"ok": False, "cancelled": True, "error": cancel.REASON}
        n, k = e["frame"], e["inside"]
        # The frame beside the black screen and the black one next to it: one read of two.
        lo = min(n, k)
        got = reader(edition, lo, 2)
        first = max(0, n - 1)
        src = {}
        if source:
            for i, f in enumerate(reader(source, first, n + 1 - first + 1)):
                src[first + i] = f
        if cancel.stopped(abort):        # what was cut off is no picture, and proves nothing
            return False, {"ok": False, "cancelled": True, "error": cancel.REASON}
        row = judge(e, got[n - lo] if len(got) > n - lo else None, src, rate, refuse)
        dark = inside(e, got[k - lo] if len(got) > k - lo else None, src, rate)
        row.update(inside=dark["inside"], black=dark["black"], dark=dark["verdict"])
        if dark["verdict"] != "black":
            if row["verdict"] in ("same", "unread"):
                row.update(verdict="wrong" if dark["verdict"] == "shown" else "missing",
                           message=dark["message"])
            else:
                row["message"] = "%s; %s" % (row["message"], dark["message"])
        rows.append(row)
        if on_progress:
            on_progress(len(rows), len(todo))
    wrong = [r for r in rows if r["verdict"] in ("wrong", "missing")]
    same = [r for r in rows if r["verdict"] == "same"]
    unread = [r for r in rows if r["verdict"] == "unread"]
    diffs = [r["difference"] for r in same]
    report = {"ok": not wrong, "edges": len(rows), "same": len(same), "unread": len(unread),
              "wrong": len(wrong), "largest": max(diffs) if diffs else None,
              "black": len([r for r in rows if r["dark"] == "black"]),
              "failures": [r["message"] for r in wrong],
              "rows": [{k: r[k] for k in ("frame", "side", "verdict", "difference", "nearest",
                                          "inside", "black")}
                       for r in rows]}
    if wrong:
        report["error"] = "edge QC: %s%s" % (
            wrong[0]["message"],
            "" if len(wrong) == 1 else " (and %d more)" % (len(wrong) - 1))
        return False, report
    if not rows:
        report["verdict"] = "edge QC: no black screen to check"
    elif not same:
        report["verdict"] = ("edge QC: the %d frame(s) beside the black screens could not be "
                             "compared with the source; the black frame next to each is black"
                             % len(rows))
    else:
        report["verdict"] = ("edge QC: %d frame(s) beside %d black screen(s) are the film's "
                             "own, and the black frame next to each is black"
                             % (len(same), len(spans or []))
                             + ("; %d could not be compared" % len(unread) if unread else ""))
    return True, report
