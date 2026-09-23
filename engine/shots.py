"""Scene-cut detection, frame-exact, with no dependency on Topaz.

Visionary's segment boundaries come from `topaz_segbounds.json` — the chunk ends Topaz actually
produced. Discretion has no Topaz, so it derives its own. The DETECTION was never Topaz's anyway:
`topaz.detect_scene_cuts` is plain ffmpeg and says so in its own docstring. Only the tuning was
Topaz-shaped (90 s chunks, score > 0.4, both chosen because Proteus resets at a cut).

What changes here is the frame conversion. Visionary does `int(round(t * fps))` on the float
pts_time, which is fine when a chunk only needs to START NEAR a cut. Discretion's masks must not
bleed across a cut by even one frame, so it parses the INTEGER pts and converts exactly.

ONE detection pass, TWO thresholds. The two consumers want opposite things:
  - shot boundaries (moments, tracking) want RECALL — merging two real shots lets a mask bleed
    across a genuine cut, which is the expensive error.
  - segment boundaries (the Pass 2 encode) want PRECISION — a real cut is a free IDR; a false one
    only wastes a keyframe.
So detect once at a low threshold, keep (frame, score), and re-derive both views for free. That
also satisfies the rule that changing a threshold must never re-run inference.
"""

import re
import subprocess

import timing
import versions

FFMPEG = versions.FFMPEG

DETECT_THRESHOLD = 0.10       # low: catch everything, re-threshold later from the cached scores
SHOT_THRESHOLD = 0.25         # what counts as a shot boundary for moments and tracking
STRONG_THRESHOLD = 0.40       # what is trusted as an encode segment boundary (Visionary's value)
SEG_SECONDS = 300             # ~5-minute resumable encode segments, as dvcap.SEG_SECONDS

_PTS_RE = re.compile(r"\bpts:(\d+)")
_SCORE_RE = re.compile(r"lavfi\.scene_score=([0-9.]+)")


def build_detect_command(ffmpeg, src, threshold=DETECT_THRESHOLD):
    """PURE. Decode-only scene scan emitting one two-line record per candidate cut.

    The record looks like:
        frame:0    pts:1001    pts_time:1.001
        lavfi.scene_score=1.000000

    `frame:` is the OUTPUT index after select (0,1,2,...), NOT the source frame — reading it is
    the classic mistake. `pts:` is the source timestamp and is what we convert."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error",
            "-i", src,
            "-vf", "select='gt(scene,%s)',metadata=print:file=-" % threshold,
            "-an", "-sn", "-dn", "-f", "null", "-"]


def parse_cuts(text, rate, time_base, start_time=0):
    """PURE. metadata=print output -> [(source_frame, score)], ascending, deduplicated.

    Uses the integer pts and exact rational arithmetic. Verified 2026-09-22 against a clip built
    to cut at frames 24/48/72/96 at 24000/1001: pts 1001/2002/3003/4004 -> exactly those frames."""
    out, pending = [], None
    for line in (text or "").splitlines():
        m = _PTS_RE.search(line)
        if m:
            pending = int(m.group(1))
            continue
        s = _SCORE_RE.search(line)
        if s is not None and pending is not None:
            frame = timing.pts_to_frame(pending, rate, time_base, start_time)
            if frame is not None and frame > 0:
                out.append((frame, float(s.group(1))))
            pending = None
    seen, uniq = set(), []
    for frame, score in sorted(out):
        if frame not in seen:
            seen.add(frame)
            uniq.append((frame, score))
    return uniq


def cuts_at(cuts, threshold):
    """PURE. Frame numbers whose score meets `threshold`. The whole point of caching scores:
    re-thresholding costs nothing and never re-runs the scan."""
    return [f for f, s in (cuts or []) if s >= threshold]


def shots_from_cuts(cut_frames, total_frames):
    """PURE. Cut frames -> contiguous [(start, end)] shot ranges covering [0, total_frames).

    A cut frame is the FIRST frame of the new shot. Cuts at or past the end, and duplicates, are
    dropped rather than producing an empty or inverted range."""
    if total_frames <= 0:
        return []
    bounds = [0]
    for c in sorted({int(f) for f in (cut_frames or [])}):
        if 0 < c < total_frames and c > bounds[-1]:
            bounds.append(c)
    bounds.append(total_frames)
    return [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]


def shot_index_for_frame(shots, frame):
    """PURE. Index of the shot containing `frame`, or None. Binary search over sorted ranges."""
    lo, hi = 0, len(shots) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        a, b = shots[mid]
        if frame < a:
            hi = mid - 1
        elif frame >= b:
            lo = mid + 1
        else:
            return mid
    return None


def segment_boundaries(cuts, total_frames, rate, seg_seconds=SEG_SECONDS,
                       strong=STRONG_THRESHOLD, max_factor=2.0):
    """PURE. Encode-segment END frames, aligned to strong cuts wherever possible.

    Groups strong cuts so each segment runs at least `seg_seconds`. The INVARIANT this buys: every
    segment boundary is a shot cut, and every moment is confined to one shot, therefore no moment
    ever spans a segment boundary and each segment's sendcmd script is self-contained.

    `max_factor` is the escape hatch: a single shot longer than seg_seconds * max_factor is split
    mid-shot rather than producing one enormous unresumable segment. That is the only case where a
    box can straddle a boundary, and it is why the renderer still emits a carry-over state block."""
    r = timing.parse_rate(rate)
    if total_frames <= 0 or r is None:
        return []
    target = max(1, int(round(float(r) * seg_seconds)))
    hard_max = max(target, int(round(target * max_factor)))
    strong_cuts = sorted({int(f) for f in cuts_at(cuts, strong) if 0 < int(f) < total_frames})

    ends, last = [], 0
    for c in strong_cuts:
        if c - last >= target:
            ends.append(c)
            last = c
    # Split any stretch that ran past the hard ceiling without offering a cut.
    filled, prev = [], 0
    for e in ends + [total_frames]:
        while e - prev > hard_max:
            prev += target
            filled.append(prev)
        if e > prev:
            filled.append(e)
            prev = e
    return [e for e in filled if 0 < e <= total_frames]


def detect(src, rate, time_base, start_time=0, ffmpeg=FFMPEG,
           threshold=DETECT_THRESHOLD, timeout=None):
    """Run the scan. Returns [(frame, score)]; [] on any failure, which the caller must treat as
    'one big segment and no shot structure' rather than as success."""
    try:
        r = subprocess.run(build_detect_command(ffmpeg, src, threshold),
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError):
        return []
    return parse_cuts(r.stdout, rate, time_base, start_time)
