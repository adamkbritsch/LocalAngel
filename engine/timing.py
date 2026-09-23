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


def seek_seconds(frame, rate):
    """PURE. ffmpeg input-seek timestamp for `frame`, or None for frame 0 (no -ss at all).

    NO container start_time term: ffmpeg's input -ss is ALREADY relative to file start. Visionary
    review-caught the double-count — a start_time=2.0 render shifted every non-first segment by
    ~48 frames."""
    if frame <= 0:
        return None
    return frame_midpoint_seconds(frame, rate)


def sendcmd_seconds(frame, rate, segment_start_frame=0):
    """PURE. sendcmd timestamp that applies from `frame`, expressed SEGMENT-RELATIVE.

    `-ss` before `-i` rebases output pts to ~0, so a command inside a segment must be timed from
    the segment's first frame, not from the film's."""
    rel = int(frame) - int(segment_start_frame)
    if rel <= 0:
        return 0.0
    return frame_midpoint_seconds(rel, rate)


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
