"""Frame/time arithmetic. PURE — no I/O, no subprocess, fully unit-tested.

This module is small and load-bearing. Everything in Discretion is expressed in FRAME NUMBERS
against a rational frame rate, because three separate things measured on 2026-09-22 all fail if
you work in float seconds:

  1. ffmpeg's `fps` filter rewrites the time base (fps=2 emits pts 0,1,2,3,4), so the source frame
     index becomes unrecoverable. We sample with select='not(mod(n,N))' instead and read the
     original pts back.
  2. sendcmd applies a command to the first frame whose pts >= T. Measured: T = 0.500000,
     0.499999, 0.480000 and 0.458334 ALL landed on frame 12 at 24 fps. So targeting frame k means
     any T in (pts(k-1), pts(k)], and the midpoint is the only choice with slack on both sides.
  3. Visionary's seg_seek_seconds learned the same rule the hard way: a/fps CAN round up to frame
     a+1 and silently misalign every RPU in the segment.

The libass research reached the identity conclusion independently (midpoint, never floor — floor
hits zero slack every 240 frames at 23.976). One rule, one helper, used everywhere.
"""

from fractions import Fraction

# A frame period must be representable to this tolerance for a "standard rate" snap.
_STANDARD_RATES = (
    Fraction(24000, 1001), Fraction(24, 1), Fraction(25, 1),
    Fraction(30000, 1001), Fraction(30, 1), Fraction(50, 1),
    Fraction(60000, 1001), Fraction(60, 1),
)


def parse_rate(value):
    """PURE. '24000/1001' | '23.976' | Fraction | float -> Fraction. None on anything unusable.

    ffprobe gives rates as 'num/den' strings; a den of 0 means 'unknown' and must not become a
    ZeroDivisionError three modules away."""
    if value is None:
        return None
    if isinstance(value, Fraction):
        return value if value > 0 else None
    try:
        if isinstance(value, str) and "/" in value:
            num, den = value.split("/", 1)
            num, den = int(num), int(den)
            if den == 0 or num <= 0:
                return None
            return Fraction(num, den)
        f = Fraction(str(value))
        return f if f > 0 else None
    except (ValueError, ZeroDivisionError, TypeError):
        return None


def snap_to_standard(rate, tol=Fraction(1, 5000)):
    """PURE. Snap a measured rate to a standard broadcast rate when it is within `tol` relative.

    A rate measured from timestamps lands a hair off 24000/1001; snapping keeps the exact rational
    so downstream integer math stays exact."""
    r = parse_rate(rate)
    if r is None:
        return None
    for std in _STANDARD_RATES:
        if abs(r - std) <= std * tol:
            return std
    return r


def pts_to_frame(pts, rate, time_base, start_time=0):
    """PURE. Container pts (integer ticks) -> exact source frame index.

    Integer/rational throughout: frame = (pts * time_base - start_time) * rate. Verified
    2026-09-22 on a clip cut at frames 24/48/72/96 at 24000/1001 — pts 1001/2002/3003/4004 gave
    exactly 24.00000/48.00000/72.00000/96.00000.

    NEVER derive this from ffmpeg's float `pts_time`. The float is fine in isolation, but the same
    test with the WRONG rate (25/1 vs 24000/1001) returned frames 46 and 69 instead of 48 and 72 —
    silently wrong, drifting linearly with runtime. That is the declared-rate lie; validate the
    rate first (see probe.declared_rate_mismatch)."""
    r = parse_rate(rate)
    tb = parse_rate(time_base)
    if r is None or tb is None:
        return None
    st = Fraction(str(start_time or 0))
    exact = (Fraction(int(pts)) * tb - st) * r
    return int(round(exact))


def frame_to_pts(frame, rate, time_base, start_time=0):
    """PURE. Exact source frame index -> container pts (integer ticks). Inverse of pts_to_frame."""
    r = parse_rate(rate)
    tb = parse_rate(time_base)
    if r is None or tb is None:
        return None
    st = Fraction(str(start_time or 0))
    exact = (Fraction(int(frame)) / r + st) / tb
    return int(round(exact))


def frame_midpoint_seconds(frame, rate):
    """PURE. The ONE rounding rule: the timestamp that unambiguously targets `frame`.

    Returns (frame - 0.5) / rate, clamped at 0. Used for three different things that all need the
    same guarantee — an ffmpeg input seek that must decode-to-exactly-this-frame, a sendcmd
    timestamp that must apply from exactly this frame, and an ASS event boundary.

    Frame 0 returns 0.0: there is no earlier frame to be ambiguous with."""
    r = parse_rate(rate)
    if r is None:
        return None
    if frame <= 0:
        return 0.0
    return float((Fraction(int(frame)) - Fraction(1, 2)) / r)


def seek_seconds(frame, rate, late=0):
    """PURE. ffmpeg input-seek timestamp for `frame`, or None for frame 0 (no -ss at all).

    NO container start_time term: ffmpeg's input -ss is ALREADY relative to file start. Visionary
    review-caught the double-count — a start_time=2.0 render shifted every non-first segment by
    ~48 frames.

    `late` is how long after the FILE its picture starts (probe.late_of), which is not the same
    thing: frame 0 is the first picture and a seek counts from the first stream. MEASURED
    2026-12-28, the picture of 36 of 790 films starts after 0, of two by 1.9 s: every stretch of
    those two but the first would be decoded 45 frames early, and the edge gate refuse the
    edition."""
    if frame <= 0:
        return None
    at = frame_midpoint_seconds(frame, rate)
    return None if at is None else float(Fraction(at) + Fraction(late))


# FFMPEG SEEKS EARLIER THAN IT IS ASKED (live-caught 2026-12-27, user: "it shows blood for a split
# second before cutting away", then "the audio isn't aligned anymore"). fftools/ffmpeg_demux.c
# takes 3/23 of a second off an input seek whenever the container does not seek by pts and a
# stream has B-frame delay (its "dts_heuristic"). A decode seek never notices: ffmpeg lands a
# little earlier and throws frames away until the time asked for. A COPY starts at whatever
# keyframe it lands on, so a seek aimed half a frame past keyframe k landed 0.11 s BEFORE it,
# on the keyframe before. MEASURED that day:
#   - Drive (2011), keyframes 24 frames apart: every copied stretch began 24 frames early. The
#     last frames of each blacked-out scene played after its black screen, and the stretch ran
#     a second behind its sound. A cut the scan found at frame 62263 was at 62287 in the edition;
#   - Pulp Fiction, keyframes 250 apart, on the Ally (ffmpeg 9.0.2): the copy began at the
#     keyframe 250 frames back; with the 3/23 s added it began on the frame asked for and the
#     next 40 frames matched the source in order.
# The frame count could not catch it: the copy is told how many packets to take.
FFMPEG_SEEK_BACKOFF = Fraction(3, 23)


def copy_seek_seconds(frame, rate, backoff=True, late=0):
    """PURE. Input-seek timestamp for a STREAM COPY that must begin at keyframe `frame`.

    (frame + 0.5) / rate, plus the 3/23 s ffmpeg takes off (FFMPEG_SEEK_BACKOFF) — the midpoint
    AFTER the frame, not before it. This is the one place the shared midpoint rule inverts, and
    the asymmetry is real rather than stylistic:

      - a DECODE seek wants a time inside (pts(k-1), pts(k)], because ffmpeg decodes from the
        preceding keyframe and discards frames until the timestamp is reached;
      - a COPY seek wants a time inside [pts(k), pts(next keyframe)), because ffmpeg copies from the
        keyframe at or BEFORE the timestamp.

    `backoff=False` is the time for a file ffmpeg does NOT step back on (no B-frame delay, or a
    container that seeks by pts). Which of the two a file is cannot be read from outside, so
    pass2.copy_segment tries this one first and PROVES where the copy began; a keyframe fewer
    than four frames after `frame` is the one case the first try can overshoot.

    Returns None for a negative frame; frame 0 needs no seek at all and the caller omits -ss."""
    r = parse_rate(rate)
    if r is None or frame < 0:
        return None
    at = (Fraction(int(frame)) + Fraction(1, 2)) / r
    return float((at + FFMPEG_SEEK_BACKOFF if backoff else at) + Fraction(late))


def sendcmd_seconds(frame, rate, segment_start_frame=0):
    """PURE. sendcmd timestamp that applies from `frame`, in the seeked segment's own clock.

    THE RULE: the frame's own midpoint timestamp MINUS the timestamp we seeked by. Both are
    absolute times on the same clock, and rebasing is subtraction — nothing more.

    This looked like it should be `frame_midpoint_seconds(frame - segment_start)`, and that was
    wrong, and the way it was wrong is the reason this docstring is long. `-ss` before `-i` does not
    rebase the segment's first frame to pts 0; it rebases the SEEK TARGET to 0. The seek target is
    itself a midpoint, half a frame before the first frame, so the first frame lands at +0.5/fps and
    every frame in the segment is half a frame later than the naive formula assumes. A command aimed
    at frame k therefore landed exactly on frame k-1's pts, and `sendcmd` applies at the first frame
    whose pts >= T — so it fired ONE FRAME EARLY.

    Not always, which is what made it dangerous. Matroska stores pts on a 1 ms grid, so each frame's
    real timestamp is its exact time rounded to a millisecond, and whether the early frame's rounded
    pts landed above or below T depended on the frame number. In one render, measured 2026-09-23, a
    box mask at frame 555 was exactly right while a blackout at frame 738 began at 737 — same code,
    same helper, same film. Every frame-count gate passed. The only way to see it was to read the
    pixels.

    Measured offset windows for the firing frame, with a target 18 frames into a segment at
    24000/1001, sweeping T = (rel + offset)/fps:

        with a midpoint -ss    offset -0.5 fires EARLY; -0.25, 0.0, +0.25, +0.5 correct; +0.75 late
        with no -ss at all     offset -0.5 and 0.0 correct; +0.25 late

    The rule below returns offset 0.0 in the first case and -0.5 in the second — the centre of each
    measured window, with half a frame of slack on either side, which is what makes it immune to the
    millisecond rounding that hid the bug.

    Frame 0 of an unseeked segment returns 0.0: there is no earlier frame to be ambiguous with."""
    rel = int(frame) - int(segment_start_frame)
    if rel <= 0:
        return 0.0
    mine = frame_midpoint_seconds(int(frame), rate)
    seeked = seek_seconds(int(segment_start_frame), rate)
    if mine is None:
        return None
    return mine - (seeked or 0.0)


def frames_to_seconds(frames, rate):
    """PURE. Exact duration of `frames` frames."""
    r = parse_rate(rate)
    return None if r is None else float(Fraction(int(frames)) / r)


def seconds_to_frames(seconds, rate):
    """PURE. Duration in seconds -> whole frames, rounded to nearest."""
    r = parse_rate(rate)
    if r is None:
        return None
    return int(round(Fraction(str(seconds)) * r))


def sample_stride(rate, target_fps):
    """PURE. The N for select='not(mod(n,N))' that samples closest to `target_fps`.

    Sampling is expressed as "every Nth source frame" rather than a target fps precisely so the
    extracted frames keep recoverable source indices. At 24000/1001 and target 2.0 this is 12."""
    r = parse_rate(rate)
    if r is None or target_fps <= 0:
        return None
    return max(1, int(round(float(r) / float(target_fps))))


def pts_divisor(rate, time_base):
    """PURE. The constant D such that source_frame = pts / D for sampled frames.

    At rate 24000/1001 and time_base 1/24000 this is 1001, which is why `-frame_pts 1` filenames
    are directly convertible. Returns None when the division is not exact (then use pts_to_frame)."""
    r = parse_rate(rate)
    tb = parse_rate(time_base)
    if r is None or tb is None:
        return None
    d = 1 / (r * tb)
    return int(d) if d.denominator == 1 else None
