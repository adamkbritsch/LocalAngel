"""The picture between the decoder and x265: a frame that stays goes through untouched, a frame a
filter covers is replaced whole.

WHY THIS EXISTS (2026-12-27). Until today the black screen was painted by ffmpeg filters on the
way to the encoder: `sendcmd` driving a `drawbox`, with a `drawtext` for the caption. Run end to
end on a real Dolby Vision clip for the first time since the app became filters-then-Start, that
turned out to be wrong in three ways at once:

  - `drawbox` ACCEPTS 8-BIT VIDEO ONLY. ffmpeg does not say so; it inserts a converter on each
    side, so every frame of every re-encoded stretch went 10-bit -> 8-bit -> 10-bit, covered or
    not. Measured on ffmpeg 8.1.4, 9.1 and the Ally's 9.0.2: a frame with 408 distinct luma codes
    came out with 103, all multiples of four, with the box switched off. The seconds of real
    picture either side of every black screen lost two bits of an HDR grade.
  - `drawtext` IS NOT IN HOMEBREW'S ffmpeg ANY MORE (the formula went slim on 2026-12-14; the
    text filter needs libfreetype). The decode died at the first covered stretch, x265 reported
    an empty input, and no film could be rendered on the Mac at all.
  - THE CAPTION WAS `fontcolor=white`, which on a PQ frame is the code for 10,000 nits: a
    television shows that at its peak, for as long as the scene lasts.

A filter is the WHOLE SCREEN since 2026-12-27, so none of that machinery is needed. The decoder
writes its frames untouched; the engine stands in the pipe and, BY FRAME NUMBER, swaps a covered
frame for one it made beforehand: limited-range black, with the caption laid in at reference
white. Nothing here is a timestamp, so there is no float to round (the old script addressed
frames by seconds), and nothing touches a frame that stays, so it reaches x265 bit for bit.

ONE COVER IS SMALLER since 2026-12-29: the black box that goes with a word somebody can read in
the picture (wordbox.py). It is painted here too, by frame number, into the frame's own ten bits
(`paint`), and every sample beside it stays what it was.

Only 10-bit 4:2:0 is spoken, because that is the only picture the renderer makes (HDR10 and
Dolby Vision; render.build_seg_decode_command pins the format). Anything else is refused rather
than guessed at: a wrong frame size here would shear every frame after the first.
"""
import re
from fractions import Fraction

Y4M_MAGIC = b"YUV4MPEG2"
FRAME_MAGIC = b"FRAME"
CHROMA = "420p10"

# Limited-range black and the neutral chroma, 10-bit. The same triple maskqc.BLACK reads back.
BLACK_Y, NEUTRAL_C = 64, 512
WHITE_Y = 940

# ITU-R BT.2408: graphics and subtitles in an HDR picture sit at "HDR reference white", 203
# nits — 58% of the PQ signal, 75% of the HLG one. Full-scale white in PQ is a specular
# highlight, not paper white.
REFERENCE_WHITE_NITS = 203.0
HLG_REFERENCE_SIGNAL = 0.75


class PipeError(Exception):
    """The decoder's stream is not what the renderer asked it for."""


def pq_signal(nits):
    """PURE. SMPTE ST 2084 inverse EOTF: the 0..1 signal that means `nits`."""
    m1, m2 = 2610.0 / 16384.0, 2523.0 / 4096.0 * 128.0
    c1, c2, c3 = 3424.0 / 4096.0, 2413.0 / 4096.0 * 32.0, 2392.0 / 4096.0 * 32.0
    y = max(0.0, min(1.0, float(nits) / 10000.0)) ** m1
    return ((c1 + c2 * y) / (1.0 + c3 * y)) ** m2


def text_level(transfer):
    """PURE. The 10-bit limited-range luma a caption is drawn at, for this transfer function."""
    t = (transfer or "").lower()
    if t == "smpte2084":
        sig = pq_signal(REFERENCE_WHITE_NITS)
    elif t == "arib-std-b67":
        sig = HLG_REFERENCE_SIGNAL
    else:
        sig = 1.0
    return int(round(BLACK_Y + sig * (WHITE_Y - BLACK_Y)))


def parse_header(line):
    """PURE. {"w", "h", "chroma"} from a YUV4MPEG2 stream header. PipeError if it is not one."""
    parts = (line or b"").strip().split()
    if not parts or parts[0] != Y4M_MAGIC:
        raise PipeError("the decoder did not send a picture stream (%r)" % (line or b"")[:40])
    info = {"w": 0, "h": 0, "chroma": "420"}
    for p in parts[1:]:
        tag, val = p[:1], p[1:].decode("ascii", "replace")
        try:
            if tag == b"W":
                info["w"] = int(val)
            elif tag == b"H":
                info["h"] = int(val)
            elif tag == b"C":
                info["chroma"] = val
        except ValueError:
            raise PipeError("unreadable picture header field %r" % p)
    if info["w"] <= 0 or info["h"] <= 0:
        raise PipeError("the picture header carries no size (%r)" % line[:60])
    return info


def frame_size(w, h, chroma=CHROMA):
    """PURE. Bytes in one frame. 10-bit 4:2:0 only: two bytes a sample, chroma halved both ways
    (rounded UP, as the format does for an odd dimension)."""
    if chroma != CHROMA:
        raise PipeError("the decoder sent %s frames; the renderer only handles %s"
                        % (chroma, CHROMA))
    cw, ch = (int(w) + 1) // 2, (int(h) + 1) // 2
    return 2 * (int(w) * int(h) + 2 * cw * ch)


def cover_runs(a, b, tracks, notes=None):
    """PURE. [(lo, hi, ids)] for the segment [a, b): which of its frames are covered, and by which
    moments, as frame indexes RELATIVE to `a`. Half-open, ascending, never overlapping.

    `ids` is every moment covering that run, earliest first. Two filters can cover one frame (a
    sex scene inside a violent one): the frame is black once, and it carries a line for each.

    `notes` are spans that SAY something about covered frames and cover nothing themselves (the
    "what is going on" lines, describe.py). A run is split where a note begins or ends and carries
    the note's id AFTER the moments', so the reason a screen is black always reads first. A note
    over frames no filter covers is ignored: a description must never be able to black out a
    frame, whatever its span says."""
    a, b = int(a), int(b)

    def clipped(rows):
        out = []
        for t in rows or []:
            lo, hi = max(a, int(t["start_frame"])), min(b, int(t["end_frame"]))
            if hi > lo:
                out.append((lo, hi, int(t["start_frame"]), t.get("id")))
        return out

    spans, said = clipped(tracks), clipped(notes)
    edges = sorted(set([p for lo, hi, _s, _i in spans + said for p in (lo, hi)]))
    out = []
    for lo, hi in zip(edges, edges[1:]):
        here = sorted((s, str(i), i) for slo, shi, s, i in spans if slo <= lo and shi >= hi)
        if not here:
            continue
        also = sorted((s, str(i), i) for slo, shi, s, i in said if slo <= lo and shi >= hi)
        ids = tuple(i for _s, _k, i in here) + tuple(i for _s, _k, i in also)
        if out and out[-1][1] == lo - a and out[-1][2] == ids:
            out[-1] = (out[-1][0], hi - a, ids)
        else:
            out.append((lo - a, hi - a, ids))
    return out


def read_pgm(data):
    """PURE. (w, h, bytes) from a binary greymap (P5, maxval 255): the caption worker's output,
    each byte how much of that pixel the text covers."""
    if not data.startswith(b"P5"):
        raise PipeError("not a caption image")
    fields, pos = [], 2
    while len(fields) < 3:
        while pos < len(data) and data[pos:pos + 1].isspace():
            pos += 1
        end = pos
        while end < len(data) and not data[end:end + 1].isspace():
            end += 1
        if end == pos:
            raise PipeError("truncated caption image")
        fields.append(int(data[pos:end]))
        pos = end
    w, h, maxval = fields
    pos += 1                                  # the single whitespace byte after maxval
    if maxval != 255 or w <= 0 or h <= 0 or len(data) - pos < w * h:
        raise PipeError("unusable caption image (%dx%d, max %d)" % (w, h, maxval))
    return w, h, data[pos:pos + w * h]


def compose(w, h, lines=(), level=WHITE_Y):
    """PURE. One whole frame, as bytes: black, with each caption line laid in.

    `lines` is [(cover_w, cover_h, cover_bytes, x, y)]. A line is BLENDED by its coverage, so the
    text's edges are as smooth as the font drew them; chroma is never touched, so the text is
    neutral whatever the matrix. A line that would run off the frame is clipped, not wrapped."""
    import numpy as np
    w, h = int(w), int(h)
    cw, ch = (w + 1) // 2, (h + 1) // 2
    y = np.full((h, w), BLACK_Y, dtype="<u2")
    for lw, lh, cover, x, top in lines or ():
        a = np.frombuffer(cover, dtype=np.uint8).reshape(int(lh), int(lw))
        x0, y0 = max(0, int(x)), max(0, int(top))
        x1, y1 = min(w, int(x) + int(lw)), min(h, int(top) + int(lh))
        if x1 <= x0 or y1 <= y0:
            continue
        part = a[y0 - int(top):y1 - int(top), x0 - int(x):x1 - int(x)].astype(np.float32) / 255.0
        lit = BLACK_Y + part * (int(level) - BLACK_Y)
        region = y[y0:y1, x0:x1]
        np.maximum(region, np.rint(lit).astype("<u2"), out=region)
    c = np.full(2 * cw * ch, NEUTRAL_C, dtype="<u2")
    return y.tobytes() + c.tobytes()


def on_pixels(box, w, h):
    """PURE. (x0, y0, x1, y1) of the picture's pixels a box is painted on, or None: every pixel it touches, inside the
    picture, and whole pairs of them, since two share a colour sample. The one place that says so: the painter and the
    gate that reads the file (boxqc.py) both ask here."""
    x0, y0, x1, y1 = box
    x0, y0 = max(0, int(x0 // 2) * 2), max(0, int(y0 // 2) * 2)
    x1, y1 = min(int(w), int(-(-x1 // 2)) * 2), min(int(h), int(-(-y1 // 2)) * 2)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def paint(frame, w, h, boxes):
    """Paint boxes into one frame's bytes: limited-range black, no colour. What is seen of a word is under them
    (wordbox.py); the rest of the frame is not touched."""
    import numpy as np
    w, h = int(w), int(h)
    cw, ch = (w + 1) // 2, (h + 1) // 2
    a = np.frombuffer(frame, dtype="<u2")
    y, c = a[:w * h].reshape(h, w), a[w * h:].reshape(2, ch, cw)
    for box in boxes:
        at = on_pixels(box, w, h)
        if at:
            x0, y0, x1, y1 = at
            y[y0:y1, x0:x1] = BLACK_Y
            c[:, y0 // 2:(y1 + 1) // 2, x0 // 2:(x1 + 1) // 2] = NEUTRAL_C


def _fill(src, view):
    """Read until `view` is full or the stream ends. A pipe returns what it has, not what was
    asked for."""
    got = 0
    while got < len(view):
        n = src.readinto(view[got:])
        if not n:
            break
        got += n
    return got


def switch(src, dst, size, runs, rate=None, boxes=None):
    """Copy a picture stream from `src` to `dst`, replacing covered frames. (frames, replaced).

    `size` is the (w, h) the renderer expects; `runs` is [(lo, hi, payload)], frame indexes
    relative to the stream's first frame, ascending and not overlapping, `payload` a whole frame
    from compose(), or what makes one: it is asked when its frames come and let go after them.
    Raises PipeError when the stream is not the one asked for. A write that fails
    because the encoder has gone raises the OSError it failed with; the caller knows which
    process to ask why.

    `rate`: what the encoder is told the frames run at. The decoder says what the container
    declares, and a container can be wrong (probe.true_rate).

    `boxes`: {frame index: [(x0, y0, x1, y1)]} painted into frames that stay (paint). A replaced
    frame has nothing left to cover."""
    head = src.readline()
    if not head:
        raise PipeError("the decoder produced no picture")
    info = parse_header(head)
    if (info["w"], info["h"]) != (int(size[0]), int(size[1])):
        raise PipeError("the decoder sent %dx%d frames, expected %dx%d"
                        % (info["w"], info["h"], int(size[0]), int(size[1])))
    nbytes = frame_size(info["w"], info["h"], info["chroma"])

    def whole(payload):
        if len(payload) != nbytes:
            raise PipeError("a replacement frame is %d bytes, the stream's are %d"
                            % (len(payload), nbytes))
        return payload
    for _lo, _hi, payload in runs or ():
        if not callable(payload):
            whole(payload)
    if rate:
        r = Fraction(str(rate))
        head = re.sub(rb" F\d+:\d+", b" F%d:%d" % (r.numerator, r.denominator), head, count=1)
    dst.write(head)
    buf = bytearray(nbytes)
    view = memoryview(buf)
    n = replaced = k = 0
    held = None                                  # the frame of run k, once it has been asked for
    runs = list(runs or ())
    while True:
        line = src.readline()
        if not line:
            break
        if not line.startswith(FRAME_MAGIC):
            raise PipeError("lost the frame boundary at frame %d" % n)
        got = _fill(src, view)
        if got != nbytes:
            raise PipeError("frame %d is cut short (%d of %d bytes)" % (n, got, nbytes))
        while k < len(runs) and n >= runs[k][1]:
            k, held = k + 1, None
        dst.write(line)
        if k < len(runs) and runs[k][0] <= n:
            if held is None:
                held = whole(runs[k][2]()) if callable(runs[k][2]) else runs[k][2]
            dst.write(held)
            replaced += 1
        else:
            if boxes and boxes.get(n):
                paint(buf, info["w"], info["h"], boxes[n])
            dst.write(view)
        n += 1
    return n, replaced
