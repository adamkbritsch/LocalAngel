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
from frames import filter_path as frames_filter_path  # the scan graph's escape

FFMPEG = versions.FFMPEG

# THE THRESHOLD IS FOUND PER FILM, NOT FIXED. Measured 2026-09-23 on a 4K DV sitcom excerpt: the
# `select` filter's `scene` variable never exceeded 0.2678 on that content, so Visionary's inherited
# 0.40 "strong cut" constant found ZERO cuts and the film collapsed to 3 shots. The scale is
# content-dependent — it depends on resolution, tonemapping and how much the material moves — so any
# fixed constant is tuned to one library and wrong on the next.
#
# scdet separates far better and is what we use. On the same film its scores showed a clean
# bimodality: everything below 1.194, then a 6.047-wide gap, then the real cuts from 7.241 to 10.459.
# Taking the largest gap in the upper tail found 23 cuts = 24 shots = 2.5 s mean shot, and an
# independent check confirmed them — mean luma difference across a detected cut was 28.18 against
# 1.16 for mid-shot control pairs, a 24x separation.
SCDET_FLOOR = 0.0             # scdet emits a score for every frame; we keep them all and re-derive
TAIL_SAMPLE = 60              # how far into the upper tail to look for the natural break
MIN_GAP_RATIO = 2.0           # the break must be this many times the tail's typical step to count
FALLBACK_PERCENTILE = 0.98    # when no clean break exists (a film with dissolves, not hard cuts)
# A threshold must leave a POPULATION of cuts above it, not an outlier. Expressed as a FRACTION of
# the scored frames rather than a count, because that is what actually separates the two cases:
# Werewolf by Night's bad gap isolated 2 frames out of 75,860 (0.003%), while the sitcom excerpt
# this module was originally measured against had a perfectly good cut population of 4 frames out
# of 407 (0.98%). An absolute floor of 24 would have rejected the second, which is a real
# distribution and not a pathology.
MIN_CUT_FRACTION = 0.001
MIN_CUTS_ABSOLUTE = 3
MIN_SHOT_FRAMES = 4           # two "cuts" closer than this are one cut plus a flash

# A minute of film a resumable piece. Five (dvcap's) until 2026-12-29: MEASURED on the Ally, 4K
# encodes at 25 frames a second even where it is nearly all black, so a stop threw away five
# minutes of work and more. A piece costs 3 s of its own, 6 minutes over a two-hour film.
SEG_SECONDS = 60

_PTS_RE = re.compile(r"\bpts:(\d+)")
_SCORE_RE = re.compile(r"lavfi\.(?:scd\.score|scene_score)=([0-9.]+)")


def build_detect_command(ffmpeg, src, out_file="-"):
    """PURE. Decode-only scene scan emitting a score for EVERY frame.

    scdet rather than select='gt(scene,X)': it passes every frame through with
    `lavfi.scd.score`, so the threshold can be chosen afterwards from the distribution instead of
    being baked into the scan. It also means re-thresholding never re-decodes.

    Each record is two lines:
        frame:0    pts:1001    pts_time:1.001
        lavfi.scd.score=8.766

    `frame:` is the filter's own output index, NOT the source frame. `pts:` is the source
    timestamp and is what gets converted."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error",
            "-i", src,
            "-vf", "scdet=threshold=0,metadata=print:file=%s" % frames_filter_path(out_file),
            "-an", "-sn", "-dn", "-f", "null", "-"]


def natural_threshold(scores, tail=TAIL_SAMPLE, min_gap_ratio=MIN_GAP_RATIO,
                      fallback_percentile=FALLBACK_PERCENTILE,
                      min_fraction=MIN_CUT_FRACTION, min_cuts=MIN_CUTS_ABSOLUTE):
    """PURE. The score above which a frame is a real cut, found from THIS film's distribution.

    Hard cuts separate cleanly from motion: on a sitcom excerpt everything below 1.194, a 6.047
    gap, then cuts from 7.241 up. So take the largest gap in the upper tail and cut above it.

    A film of dissolves and pans has no such gap, and forcing one would invent cuts. When the
    largest gap is not at least `min_gap_ratio` times the tail's typical step, fall back to a
    percentile — fewer, more confident cuts rather than a fabricated boundary."""
    vals = sorted(float(v) for v in (scores or []))
    if len(vals) < 8:
        return float("inf")
    window = vals[-min(tail, len(vals)):]
    steps = [window[i + 1] - window[i] for i in range(len(window) - 1)]
    if not steps:
        return float("inf")
    biggest = max(steps)
    typical = sorted(steps)[len(steps) // 2] or 1e-9
    if biggest >= typical * min_gap_ratio:
        candidate = window[steps.index(biggest) + 1]
        # ...BUT THE BREAK MUST SEPARATE TWO POPULATIONS, not fence off an outlier. Measured on
        # Werewolf by Night (2022), 75,860 scored frames: median 0.025, p99 3.300, max 20.842. The
        # largest gap in the top 60 scores sits immediately BELOW that single maximum, so the rule
        # returned 20.242 and the film was declared to have 2 cuts and 3 shots — each seventeen
        # minutes long. Shot-level propagation would then have carried one detection across a third
        # of the film, and the invariant that a moment never spans a segment boundary would have
        # been satisfied trivially and meaninglessly.
        #
        # A real cut population is a FRACTION of the frames, not a fixed count. The floor is
        # whichever is larger of that fraction and a tiny absolute minimum, so a short clip with
        # genuinely few cuts is not forced through the percentile by arithmetic alone.
        kept = sum(1 for v in vals if v >= candidate)
        if kept >= max(min_cuts, int(len(vals) * min_fraction)):
            return candidate
    return vals[min(len(vals) - 1, int(len(vals) * fallback_percentile))]


def dedupe_cuts(cuts, min_frames=MIN_SHOT_FRAMES):
    """PURE. Collapse cuts closer together than `min_frames`, keeping the higher-scoring one.

    A camera flash or a one-frame white frame scores like a cut twice, a frame apart, and would
    otherwise produce a shot too short to hold a moment.

    Keeps the EARLIEST frame of a cluster, carrying the cluster's highest score. Earliest is the
    safe direction for a shot boundary: a mask that starts one frame late leaves the first frame of
    the new shot uncovered, which is exactly the bleed the shot structure exists to prevent."""
    out = []
    for frame, score in sorted(cuts or []):
        # A CUT AT THE VERY HEAD OF THE FILM IS NOT A CUT. scdet scores the opening frames against
        # nothing and routinely reports a change at frame 1, which made shot 0 exactly one frame
        # long — shorter than min_frames, and therefore shorter than the structure claims any shot
        # can be (seen on Werewolf by Night, 2022). The film's start is already a boundary; a cut
        # on top of it is a duplicate of it.
        if int(frame) < min_frames:
            continue
        if out and frame - out[-1][0] < min_frames:
            out[-1] = (out[-1][0], max(out[-1][1], score))
            continue
        out.append((frame, score))
    return out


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


def shot_cuts(cuts, threshold=None):
    """PURE. The frame numbers that actually bound shots, using this film's own threshold."""
    if threshold is None:
        threshold = natural_threshold([s for _f, s in (cuts or [])])
    return [f for f, _s in dedupe_cuts([(f, s) for f, s in (cuts or []) if s >= threshold])]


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


def segment_boundaries(cut_frames, total_frames, rate, seg_seconds=SEG_SECONDS,
                       max_factor=2.0):
    """PURE. Encode-segment END frames, aligned to shot cuts wherever possible.

    Takes the SAME cut frames that bound shots, not a separately-thresholded set. That is what makes
    the invariant hold by construction: every segment boundary is a shot cut, every moment lives
    inside one shot, therefore no moment ever spans a segment boundary and each segment's sendcmd
    script is self-contained.

    (This used to use a second, stricter threshold on the theory that segments want precision where
    shots want recall. With the threshold now found from each film's own distribution there is one
    confident cut set, and two knobs would only be two things to mis-tune.)

    `max_factor` is the escape hatch: a single shot longer than seg_seconds * max_factor is split
    mid-shot rather than producing one enormous unresumable segment. That is the only case where a
    box can straddle a boundary, and it is why the renderer still emits a carry-over state block."""
    r = timing.parse_rate(rate)
    if total_frames <= 0 or r is None:
        return []
    target = max(1, int(round(float(r) * seg_seconds)))
    hard_max = max(target, int(round(target * max_factor)))
    cuts = sorted({int(f) for f in (cut_frames or []) if 0 < int(f) < total_frames})

    ends, last = [], 0
    for c in cuts:
        if c - last >= target:
            ends.append(c)
            last = c
    filled, prev = [], 0
    for e in ends + [total_frames]:
        while e - prev > hard_max:
            prev += target
            filled.append(prev)
        if e > prev:
            filled.append(e)
            prev = e
    return [e for e in filled if 0 < e <= total_frames]


def detect(src, rate, time_base, start_time=0, ffmpeg=FFMPEG, timeout=None):
    """Run the scan. Returns [(frame, score)] for EVERY frame; [] on any failure, which the caller
    must treat as 'no shot structure' rather than as success."""
    try:
        r = subprocess.run(build_detect_command(ffmpeg, src),
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError):
        return []
    return parse_cuts(r.stdout, rate, time_base, start_time)
