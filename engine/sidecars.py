"""The cheap sidecars: an ASS overlay for verification, and a Kodi EDL for interchange.

NONE of these is the delivery path, and that is a measured conclusion rather than a preference:

  - Plex with Burn Subtitles = Automatic treats a `\\p1` drawing as "complex ASS" and burns it in
    server-side, forcing a full transcode; set to "Only image formats" it fails SILENTLY.
  - Kodi's MUTE is not a mute. It is whole-packet discard plus an audio-sink drain and a forced
    resync — worse than the worst case, and unusable for word-level muting.
  - Kodi's CUT rewrites the reported timeline (`GetTimeWithoutCuts`), so dozens of small edits make
    the progress bar and the reported duration lie.

What the ASS file IS good for is the reason it is built first: it puts the exact mask geometry on
the exact frames in a form that renders in a second, so boundaries and coverage can be checked
frame-by-frame before spending forty minutes on an encode.

TWO THINGS TO KNOW BEFORE TRUSTING WHAT YOU SEE:

  - The overlay STEPS between keyframes where the render GLIDES. ASS cannot animate a `\\p` drawing
    (`\\t` interpolates tags, not vector paths), so each keyframe holds its box until the next one.
    Keyframes are emitted at tracks.KEYFRAME_TOLERANCE, ~15 px on a 3840-wide picture, which is far
    inside the 35% padding — so the overlay verifies coverage and boundaries exactly, and smoothness
    only approximately.
  - mpv's `--blend-subtitles` defaults to `no`, and on that path the subtitle is composited after
    the output colour transform, so "black" is not colour-safe. Verify with
    `--blend-subtitles=yes`, or burn it in with ffmpeg's `ass` filter, which is what the tests do.

Timestamps are frame-exact despite the 10 ms quantum, and the reason is worth stating precisely
because the earlier plan had the magnitude wrong. Measured over all 172,799 frames of a 2-hour
23.976 film, against the interval (pts(k-1), pts(k)] that actually selects frame k:

    k/fps, rounded to nearest cs   WRONG on 86,039 frames   (1 in 2, first failure at frame 3)
    k/fps, truncated to cs         wrong on 0
    midpoint, rounded to nearest   wrong on 0
    midpoint, truncated            wrong on 0

So the naive timestamp is wrong on HALF of all frames, not one in 240 — rounding k/fps up crosses
the interval's inclusive upper bound whenever the fractional centisecond exceeds a half. The
midpoint is the only form that is correct under BOTH rounding modes, which is why it is the shared
helper behind sendcmd, the segment seeks and this file rather than three local conventions.
"""

import os

import timing

# &HAABBGGRR. AA=00 is fully OPAQUE in ASS — the alpha channel is inverted relative to every other
# format, and getting it backwards yields an invisible mask that looks like the file did not load.
BLACK = "&H00000000"

STYLE_NAME = "Mask"

# Top-left alignment plus \pos(0,0) is what makes drawing coordinates absolute in PlayRes space.
# With any other alignment the drawing is placed relative to a margin box and every box is offset.
_HEADER = """[Script Info]
; Discretion mask overlay - verification instrument, not a delivery format.
ScriptType: v4.00+
PlayResX: %(w)d
PlayResY: %(h)d
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: %(style)s,Arial,20,%(black)s,%(black)s,%(black)s,%(black)s,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass_timestamp(frame, rate):
    """PURE. ASS `H:MM:SS.cc` for the instant that lands inside `frame`.

    MIDPOINT, not floor: any time in (pts(frame-1), pts(frame)] selects this frame, and the midpoint
    is the only choice that stays inside that interval after rounding to the 10 ms quantum. Floor
    rounding drifts onto the previous frame roughly every 240 frames at 23.976."""
    r = timing.parse_rate(rate)
    if r is None:
        return "0:00:00.00"
    seconds = 0.0 if int(frame) <= 0 else float((int(frame) - 0.5) / r)
    cs = int(round(seconds * 100.0))
    cs = max(0, cs)
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return "%d:%02d:%02d.%02d" % (h, m, s, c)


def drawing(x, y, w, h):
    """PURE. An ASS `\\p1` path for an axis-aligned rectangle, in whole PlayRes pixels.

    `\\p1` is scale 1, i.e. one drawing unit per pixel. Higher exponents buy sub-pixel precision
    that a mask has no use for — the box is already padded by 35%."""
    x0, y0 = int(round(x)), int(round(y))
    x1, y1 = x0 + max(1, int(round(w))), y0 + max(1, int(round(h)))
    return "m %d %d l %d %d %d %d %d %d" % (x0, y0, x1, y0, x1, y1, x0, y1)


def full_frame_drawing(width, height):
    """PURE. The blackout rectangle. Whole coded frame, bars included — a blackout is a blackout."""
    return drawing(0, 0, width, height)


def events_for_track(track, active, rate, width, height, style=STYLE_NAME):
    """PURE. [(start_frame, end_frame, text)] for one mask track.

    One event per keyframe interval, plus a final interval running to the track's end. A track with
    no keyframes is a blackout and gets exactly one event covering its whole span."""
    start, end = int(track["start_frame"]), int(track["end_frame"])
    if track.get("escalated_to_blackout") or not (track.get("keyframes") or []):
        return [(start, end, "{\\p1\\pos(0,0)\\bord0\\shad0}%s{\\p0}"
                 % full_frame_drawing(width, height))]
    aw, ah, ax, ay = active
    keys = sorted(track["keyframes"], key=lambda k: int(k["frame"]))
    out = []
    for i, k in enumerate(keys):
        a = int(k["frame"])
        b = int(keys[i + 1]["frame"]) if i + 1 < len(keys) else end
        if b <= a:
            continue
        px = ax + float(k["x"]) * aw
        py = ay + float(k["y"]) * ah
        pw = float(k["w"]) * aw
        ph = float(k["h"]) * ah
        out.append((a, b, "{\\p1\\pos(0,0)\\bord0\\shad0}%s{\\p0}"
                    % drawing(px, py, pw, ph)))
    return out


def build_ass(tracks, active, rate, width, height, style=STYLE_NAME):
    """PURE. The whole overlay as a string.

    Events are sorted by start frame so the file reads in playback order; ASS itself does not care,
    but a diff of two renders does."""
    body = []
    for track in tracks or []:
        body += events_for_track(track, active, rate, width, height, style)
    lines = [_HEADER % {"w": width, "h": height, "style": style, "black": BLACK}]
    for a, b, text in sorted(body, key=lambda e: (e[0], e[1])):
        lines.append("Dialogue: 0,%s,%s,%s,,0,0,0,,%s\n"
                     % (ass_timestamp(a, rate), ass_timestamp(b, rate), style, text))
    return "".join(lines)


def write_ass(path, tracks, active, rate, width, height):
    """Atomic write — a truncated overlay looks like a mask that stops halfway through the film."""
    tmp = path + ".part"
    with open(tmp, "w") as f:
        f.write(build_ass(tracks, active, rate, width, height))
    os.replace(tmp, path)
    return path


# ---- Kodi EDL --------------------------------------------------------------------------------

EDL_CUT = 0
EDL_MUTE = 1
EDL_SCENE = 2
EDL_COMMERCIAL = 3


def build_edl(mute_moments, rate, action=EDL_MUTE):
    """PURE. Kodi EDL text: `start<TAB>end<TAB>action`, seconds with millisecond resolution.

    Emitted for interchange and for eyeballing where the mutes are, NOT as a playback path: Kodi's
    MUTE discards whole packets and forces an audio resync, which is audible and is not what a
    word-level mute needs. The rendered edition is the deliverable."""
    r = timing.parse_rate(rate)
    if r is None:
        return ""
    rows = []
    for m in sorted(mute_moments or [], key=lambda x: int(x["start_frame"])):
        lo = float(int(m["start_frame"]) / r)
        hi = float(int(m["end_frame"]) / r)
        if hi > lo:
            rows.append("%.3f\t%.3f\t%d" % (lo, hi, action))
    return "\n".join(rows) + ("\n" if rows else "")


def write_edl(path, mute_moments, rate):
    tmp = path + ".part"
    with open(tmp, "w") as f:
        f.write(build_edl(mute_moments, rate))
    os.replace(tmp, path)
    return path


def build_burn_command(ffmpeg, src, ass_path, out_path, frames=None, seek=None):
    """PURE. Burn the overlay in with libass, which is how the overlay gets VERIFIED.

    `ass` rather than `subtitles`: the `subtitles` filter re-renders through libavformat and applies
    its own scaling, while `ass` composites the script at its own PlayRes. Force_style is not used —
    the point is to see exactly what the file says."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    if seek is not None:
        # `-copyts` BEFORE the seek, and it is load-bearing. Without it, input -ss rebases output pts
        # to ~0 while the ASS events carry ABSOLUTE times — so a burn of a moment at 31:12 showed
        # whichever event sits near t=0 in the script, painted over the picture at 31:12, and showed
        # nothing where the moment under test actually was (measured 2026-09-23: a track meant for
        # frames 12..17 landed on 24..29 when seeked, and exactly on 12..17 with -copyts). Drawing
        # the wrong conclusion from the only frame-exact instrument is worse than not having one.
        cmd += ["-copyts", "-ss", "%.6f" % seek]
    cmd += ["-i", src]
    if frames:
        cmd += ["-frames:v", str(frames)]
    cmd += ["-vf", "ass=%s" % ass_path, "-c:v", "libx264", "-crf", "18", out_path]
    return cmd
