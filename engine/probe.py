"""ffprobe wrappers, Dolby Vision classification, and the declared-rate gate.

Command builders are PURE and unit-tested on their argv; only the thin runners touch the OS.
"""

import hashlib
import json
import os
import re
import subprocess
from fractions import Fraction

import procs
import timing
import versions

FFPROBE = versions.FFPROBE

# Aliases so the allow-list below reads locally; versions.py stays the single source of truth.
DV_SUPPORTED = versions.DV_PROFILES_SUPPORTED
DV_REFUSED = versions.DV_PROFILES_REFUSED

# Rate-lie thresholds, carried over from Visionary's topaz.py with its reasoning intact.
RATE_SNAP_TOLERANCE = 2e-4     # how close a measured cadence must sit to a standard rate
RATE_MIN_SPAN_SECS = 10.0      # shorter and a millisecond of timestamp rounding outweighs the check
RATE_LIE_FRAMES = 2            # the declared rate must mispredict the count by at least this much

_DOVI = "DOVI configuration record"


# ---- pure command builders --------------------------------------------------------------

LOCAL_ONLY_REASON = ("refusing to decode %s directly off a network mount — copy it local first. "
                     "Measured 2026-09-23: extracting frames from a 29 GB 4K Dolby Vision episode "
                     "over SMB produced 35 frames in 13 MINUTES against ~7,400 expected, and the "
                     "dangerous branch is worse than the slow one — when the SMB session drops, "
                     "ffmpeg treats the truncated read as EOF and exits 0")


def require_local(path):
    """(ok, reason). ONE place, called by every entry point that decodes.

    This rule was written in two entry points and missing from the third — pass1, the very decode the
    SMB measurement was taken on (found 2026-09-23). A duplicated rule is a rule with a hole in it,
    so the check lives here and a fourth decode site cannot be added without it."""
    if str(path or "").startswith("/Volumes/"):
        return False, LOCAL_ONLY_REASON % path
    return True, "local path"


def build_probe_command(ffprobe, path):
    """PURE. Full stream+format JSON, including side data (where the DOVI record lives)."""
    return [ffprobe, "-v", "error", "-show_streams", "-show_format",
            "-show_entries", "stream_side_data", "-of", "json", path]


def build_span_command(ffprobe, path):
    """PURE. What the video stream's OWN timestamps cover — never derived from the declared rate,
    because that is the thing being checked."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=duration,start_time:stream_tags", "-of", "json", path]


# ---- pure parsers -----------------------------------------------------------------------

def dv_info(video_stream):
    """PURE. (profile, bl_compat_id, el_present, rpu_present) from a video stream dict, or None.

    profile 8 + compat 1 = 8.1 single-layer, the easy case.
    profile 7 + el_present = Blu-ray dual layer; masking re-encodes the base layer so the EL cannot
    survive. Dolby's own spec calls dvhe.07.06 'dual-layer Blu-ray HDR10 compatible', so the base
    layer alone is a CORRECT HDR10 picture, not a broken one — the loss is EL refinement.
    profile 5 is refused outright (see is_refused_profile)."""
    for sd in (video_stream or {}).get("side_data_list") or []:
        if sd.get("side_data_type") == _DOVI:
            return (int(sd.get("dv_profile", 0)),
                    int(sd.get("dv_bl_signal_compatibility_id", 0)),
                    bool(sd.get("el_present_flag", 0)),
                    bool(sd.get("rpu_present_flag", 0)))
    return None


def maskable_verdict(profile, compat_id, color_transfer=None):
    """(ok, reason). Can Discretion paint a black rectangle into this stream and re-ship it as 8.1?

    THE ALLOW-LIST HAS TO BE LOAD-BEARING, and it was not: only Profile 5 was refused, so a
    Profile 8.4 source sailed through (found 2026-09-23). 8.4's base layer is HLG-graded, and
    build_x265_command hardcodes `--transfer smpte2084 --colorprim bt2020` because that is what an
    8.1 stream is. So HLG luma would ship declared as PQ — a whole-film tone-curve error that looks
    like a dark, crushed, wrongly saturated copy of the movie with correctly placed black boxes.

    The ship gate could not catch it either, because it reads the DV record back out of the
    container and finds "8.1" — which is simply what x265 was told to write. A gate that verifies
    its own instruction verifies nothing.

    So: Profile 8 is accepted ONLY with bl_signal_compatibility_id 1 (that is what 8.1 means, and it
    is the only profile-8 flavour whose base layer is PQ/BT.2020). Profile 7 is accepted because its
    base layer IS an HDR10 picture and dovi_tool -m 2 converts its RPU honestly. Everything else is
    refused rather than re-tagged: Profile 5's base is IPTPQc2 (black is not black), 8.2's is SDR,
    8.4's is HLG, and Profile 9's is 8-bit BT.709."""
    if profile is None:
        # NO DOLBY VISION IS NOT THE SAME AS UNUSABLE DOLBY VISION, and treating them alike refused
        # a large part of a real library. An HDR10 file has no RPU to carry and needs none: its
        # grade lives in the mastering-display and MaxCLL metadata, which the encoder already
        # carries through. What matters is the same thing that matters for every other verdict
        # here — whether the base layer is PQ/BT.2020, because that is what build_x265_command
        # declares and what makes a black rectangle actually black.
        tx = (color_transfer or "").lower()
        if tx in ("smpte2084", "smpte-2084", "pq"):
            return True, "HDR10 without Dolby Vision — re-encoded as HDR10, no RPU to carry"
        if not tx:
            return False, ("no Dolby Vision and no colour transfer recorded — refusing rather than "
                           "guessing at the base layer's curve")
        # HLG and SDR are refused for exactly the reason Profile 8.4 is: the encoder hardcodes
        # `--transfer smpte2084 --colorprim bt2020`, so shipping either would declare the wrong
        # tone curve over correctly placed boxes — a dark, crushed copy of the film.
        return False, ("source transfer is %s, not PQ — the renderer declares smpte2084/bt2020, so "
                       "this would ship the wrong tone curve" % tx)
    profile = int(profile)
    if profile in DV_REFUSED:
        return False, ("Dolby Vision Profile %d is refused — its base layer is not PQ/BT.2020, so a "
                       "black rectangle would not be black and the stream cannot honestly be "
                       "re-tagged as 8.1" % profile)
    if profile not in DV_SUPPORTED:
        return False, ("Dolby Vision Profile %d is not supported — only 8.1 and 7 have a PQ/BT.2020 "
                       "base layer that can be masked and re-shipped as 8.1" % profile)
    if profile == 8 and int(compat_id or 0) == 6 and color_transfer == "smpte2084":
        # THE DISC'S OWN BASE LAYER, taken off a Profile 7 film with its metadata beside it: id 6 is
        # "Ultra HD Blu-ray HDR10", which is PQ/BT.2020 and says so. Refused as "not PQ" until
        # 2026-12-29; its metadata is converted like Profile 7's, since it may still be a disc's.
        return True, "Profile 8.6 (converts to 8.1), PQ base layer"
    if profile == 8 and int(compat_id or 0) != 1:
        return False, ("Dolby Vision Profile 8 with base-layer compatibility id %s is not 8.1 "
                       "(8.2 is SDR, 8.4 is HLG). Its base layer is not PQ, and the encoder would "
                       "stamp it smpte2084 anyway — refusing rather than shipping a whole-film "
                       "tone-curve error" % compat_id)
    if color_transfer is not None and str(color_transfer) != "smpte2084":
        # The hardcoded colour flags in build_x265_command are an ASSUMPTION; this is where it
        # becomes a checked one.
        return False, ("source colour transfer is %s, not smpte2084 — the encoder tags the output "
                       "PQ unconditionally, so this would ship mis-described" % color_transfer)
    return True, "Profile %d%s, PQ base layer" % (profile,
                                                  ".1" if profile == 8 else " (converts to 8.1)")


# What the encoder is told about an HDR10 or Dolby Vision picture.
PQ_COLOURS = {"primaries": "bt2020", "transfer": "smpte2084", "matrix": "bt2020nc"}
# The standard-range curves, by the one name ffprobe and x265 share for each.
SDR_TRANSFERS = frozenset(("bt709", "smpte170m", "bt470m", "bt470bg", "smpte240m"))
INTERLACED = frozenset(("tt", "bb", "tb", "bt"))


def colours_of(video_stream):
    """PURE. {"primaries", "transfer", "matrix"} as the stream names them, None where it names
    nothing."""
    def named(key):
        v = str((video_stream or {}).get(key) or "").lower()
        return None if v in ("", "unknown", "unspecified", "reserved") else v
    return {"primaries": named("color_primaries"), "transfer": named("color_transfer"),
            "matrix": named("color_space")}


# No seek in these is exact: the first has no index, the second no times. Every stretch, and every
# gate, finds its frames by seeking.
ANOTHER_COPY = "a copy in HDR10 or Dolby Vision 8.1, or a plain one without HDR, works"
NO_EXACT_SEEK = {"mpegts": "a transport stream", "avi": "an AVI"}


def picture_verdict(video_stream, container=None):
    """PURE. (ok, reason, colours). Can an edition of this picture be made, and what colours is
    the encoder to name? Asked by BOTH passes: a film Pass 2 will refuse is declined before it
    is scanned.

    WHY (2026-12-28). Adam's library held 619 Dolby Vision files, 137 HDR10 and 265 plain (SDR)
    ones, and only the first kind could be made. The plain ones were refused because the encoder
    named every picture PQ BT.2020 (maskable_verdict, which still judges those two kinds). It
    now names the film's own colours. A film that names none, as 156 of the 265 do, gets an
    edition that names none: a player assumes for it whatever it assumes for the original, and
    nothing is guessed here.

    Still refused: what the pipe cannot carry honestly. It moves 10-bit 4:2:0 limited-range
    whole frames, and its black is limited-range black. And a file its frames cannot be found in
    (`container`, ffprobe's format): none of Adam's 1,021 was one on 2026-12-28."""
    kind = NO_EXACT_SEEK.get((container or {}).get("format_name"))
    if kind:
        return False, ("the file is %s, where a frame cannot be found exactly: put it in an .mkv "
                       "first (nothing has to be encoded again)" % kind), None
    vs = video_stream or {}
    dv, colours = dv_info(vs), colours_of(vs)
    tx = colours["transfer"]
    if dv or (tx is not None and tx not in SDR_TRANSFERS):
        ok, why = maskable_verdict(dv[0] if dv else None, dv[1] if dv else None,
                                   vs.get("color_transfer"))
        if not ok:
            # maskable_verdict's own reason is for whoever reads the code; this one stands on the page.
            what = ("Dolby Vision %s" % (dv_profile_string(dv[0], dv[1]) if dv[0] == 8 else dv[0]) if dv else
                    "HLG, the HDR of television" if tx == "arib-std-b67" else "in colours the app does not know (%s)" % tx)
            if dv and maskable_verdict(dv[0], dv[1], None)[0]:      # the kind is a good one: its colours are named otherwise
                return False, ("the file says two things about its colours, %s and %s, and the app cannot tell which is "
                               "true: another copy of the film is needed" % (what, tx)), None
            return False, "the picture is %s, and its colours would come out wrong: %s" % (what, ANOTHER_COPY), None
        colours = dict(PQ_COLOURS)
    elif tx is None and (colours["primaries"] == "bt2020"
                         or str(colours["matrix"] or "").startswith("bt2020")):
        return False, ("the file says its colours are wide (bt2020) and not whether it is HDR, so an edition would "
                       "have to guess: %s" % ANOTHER_COPY), None
    else:
        why = "standard range%s" % (", %s" % tx if tx else ", no colours named (nor will the "
                                                           "edition name any)")
    fmt = str(vs.get("pix_fmt") or "")
    if vs.get("color_range") == "pc" or fmt.startswith("yuvj"):
        return False, ("the picture is full range, as a computer's is, and black would come out wrong in it: %s"
                       % ANOTHER_COPY), None
    if fmt and "420" not in fmt and fmt not in ("nv12", "p010le"):
        return False, ("the picture is %s, and the app can only write 4:2:0, which discs and streams have: %s"
                       % (fmt, ANOTHER_COPY)), None
    if vs.get("field_order") in INTERLACED:
        return False, ("the picture is interlaced, each frame woven from two, as on old television and some DVDs, and "
                       "the app needs whole frames: a copy that is not interlaced works"), None
    return True, why, colours


def copyable(video_stream):
    """PURE. Can stretches of this film be copied in between re-encoded ones? Only when they are
    what the encoder writes, 10-bit HEVC: a stream cannot change its codec or its depth partway.
    Anything else is re-encoded from end to end."""
    vs = video_stream or {}
    return vs.get("codec_name") == "hevc" and vs.get("pix_fmt") in ("yuv420p10le", "p010le")


def is_refused_profile(profile):
    """PURE. True for a DV profile Discretion must decline rather than mask wrongly.

    Profile 5's base layer is in Dolby's IPTPQc2 space, so the YUV triple that means black in
    BT.2020 is NOT black in P5 — the mask would render as a coloured rectangle. This build has no
    libplacebo to map it, so there is no correct way to draw the box (user-dictated 2026-09-22:
    refuse rather than ship a wrong-coloured mask)."""
    return profile in versions.DV_PROFILES_REFUSED


def dv_profile_string(profile, compat_id):
    """PURE. The human/ship-gate spelling, matching Visionary's remux.py mapping."""
    if profile == 8 and compat_id == 1:
        return "8.1"
    if profile == 8 and compat_id == 4:
        return "8.4"
    if profile == 8:
        return "8.%d" % compat_id
    return str(profile) if profile else None


def video_stream(probe_json):
    """PURE. The first video stream dict from a parsed probe, or {}."""
    for s in (probe_json or {}).get("streams") or []:
        if s.get("codec_type") == "video":
            return s
    return {}


def audio_streams(probe_json):
    """PURE. All audio stream dicts, in container order."""
    return [s for s in (probe_json or {}).get("streams") or []
            if s.get("codec_type") == "audio"]


def start_of(stream):
    """PURE. When a stream begins on its container's clock, exactly; 0 when nobody wrote it down."""
    from fractions import Fraction
    try:
        return Fraction(str((stream or {}).get("start_time")))
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def picture_late(probe_json):
    """PURE. How long after its file a film's picture starts, exactly: what a seek to one of its
    frames has to add (timing.seek_seconds). 0 where either start is not written down."""
    j = probe_json or {}
    vs, begins = video_stream(j) or {}, (j.get("format") or {}).get("start_time")
    try:
        return Fraction(str(vs.get("start_time"))) - Fraction(str(begins))
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def length_of(stream):
    """PURE. How long a stream says it is, in seconds, or None. A header's word, for a line in a
    report: never a gate's (render.build_audio_span_command measures)."""
    st = stream or {}
    tags = st.get("tags") or {}
    said = [st.get("duration")] + [v for k, v in sorted(tags.items())
                                   if str(k).upper().startswith("DURATION")]
    for v in said:
        try:
            parts = [float(x) for x in str(v).split(":")]
        except ValueError:
            continue
        return sum(x * 60 ** i for i, x in enumerate(reversed(parts)))
    return None


def subtitle_streams(probe_json):
    """PURE. All subtitle stream dicts, in container order."""
    return [s for s in (probe_json or {}).get("streams") or []
            if s.get("codec_type") == "subtitle"]


def pick_english_audio(streams):
    """PURE. Index of the audio track to filter, or None.

    LANGUAGE OUTRANKS THE DEFAULT FLAG, and it used not to. Preferring the default disposition first
    looks reasonable and is exactly wrong on a dual-language release, where the default flag points at
    the foreign dub: on a real film in this library it returned the ITALIAN track, Pass 1 handed that
    to whisper with language forced to "en", and the resulting transcript was Italian throughout — so
    the language filter, whose whole job is to find English profanity, was reading a language it could
    not flag. The same index also feeds the review proxy and the filtered edition's only audio track.

    So: an 'eng'/'en'-tagged track wins, preferring the default one among them. Only when NO track
    carries an English tag at all does the default flag decide — that is the untagged-release case the
    old order was really written for, and it is the only case where a guess is the best available
    answer. Commentary and descriptive tracks are rejected throughout, by disposition and by title,
    because several tracks share 'eng' and that is how the ones to avoid are distinguished."""
    def is_commentary(s):
        title = ((s.get("tags") or {}).get("title") or "").lower()
        disp = s.get("disposition") or {}
        return (disp.get("comment") == 1 or disp.get("visual_impaired") == 1
                or "comment" in title or "descri" in title)

    usable = [(i, s) for i, s in enumerate(streams) if not is_commentary(s)]
    if not usable:
        return None
    english = [(i, s) for i, s in usable
               if ((s.get("tags") or {}).get("language") or "").lower() in ("eng", "en")]
    for i, s in english:
        if (s.get("disposition") or {}).get("default") == 1:
            return i
    if english:
        return english[0][0]
    # NO ENGLISH: the film's own language, never a dub. A track marked as the original; else none
    # marked as a dub and no Italian one beside another language. Read off 666 headers, 2026-12-29:
    # about ninety films have an Italian default beside the film's own sound, and it is the dub in
    # every one; the one of them without English (Korean) was read, heard and shipped in Italian.
    own = [(i, s) for i, s in usable if (s.get("disposition") or {}).get("original") == 1]
    if not own:
        own = [(i, s) for i, s in usable if (s.get("disposition") or {}).get("dub") != 1] or usable
        own = [(i, s) for i, s in own
               if ((s.get("tags") or {}).get("language") or "").lower() not in ("ita", "it")] or own
    for i, s in own:
        if (s.get("disposition") or {}).get("default") == 1:
            return i
    return own[0][0]


def audio_language(streams, index):
    """PURE. The language tag of the chosen track, lowercased, or None when it carries none.

    The ASR stage needs this: forcing whisper to language="en" on a track that is not English does not
    fail, it produces a fluent transcript of the wrong language, and nothing downstream can tell."""
    try:
        s = streams[index]
    except (IndexError, TypeError):
        return None
    return ((s.get("tags") or {}).get("language") or "").lower() or None


def parse_span(span_json):
    """PURE. Seconds of picture from a span probe, or None. MP4/MOV publish a track duration;
    Matroska carries a DURATION statistics tag instead."""
    st = ((span_json or {}).get("streams") or [{}])[0]
    try:
        d = float(st.get("duration"))
        if d > 0:
            return d
    except (TypeError, ValueError):
        pass
    for key, val in (st.get("tags") or {}).items():
        if key.upper() == "DURATION" or key.upper().startswith("DURATION-"):
            try:
                h, m, s = str(val).split(":")
                total = int(h) * 3600 + int(m) * 60 + float(s)
                if total > 0:
                    return total
            except (ValueError, AttributeError):
                continue
    return None


def rate_verdict(declared, frames, span):
    """PURE. (declared_str, actual_str) when the frames prove the declared rate wrong, else None.

    Wrong means TWO things at once: the frames run at a different standard rate, AND the declared
    rate mispredicts the frame count by >= RATE_LIE_FRAMES. So timestamp rounding, a short clip, or
    an odd spelling of the same rate ('2997/125') never qualifies. Any doubt returns None.

    This is a HARD precondition for cut detection in Discretion, not an optional check: a container
    that lies about its rate makes every derived frame number silently wrong, drifting linearly
    with runtime. Visionary live-caught this twice (Sharkboy declaring 500/21 over 24000/1001
    frames, commit 3e5305d)."""
    d = timing.parse_rate(declared)
    if d is None or not frames or frames <= 0 or not span or span < RATE_MIN_SPAN_SECS:
        return None
    raw = Fraction(frames) / Fraction(str(span))
    actual = min((Fraction(r) for r in ("24000/1001", "24/1", "25/1", "30000/1001", "30/1",
                                        "48000/1001", "50/1", "60000/1001", "60/1")),
                 key=lambda r: abs(raw / r - 1))
    if abs(raw / actual - 1) > RATE_SNAP_TOLERANCE:
        return None                                    # no standard rate fits -> no verdict
    if abs(d / actual - 1) <= RATE_SNAP_TOLERANCE:
        return None                                    # the same rate, however it is spelled
    if abs(float(d) * span - frames) < RATE_LIE_FRAMES:
        return None                                    # too short for the difference to cost a frame
    return (str(declared), "%d/%d" % (actual.numerator, actual.denominator))


def keeps_rate(times, rate, frames):
    """PURE. True when each of the film's `frames` packets, in the order they are shown, is at the
    frame number `rate` gives its time (`times`, seconds). A right average is not enough."""
    r = timing.parse_rate(rate)
    if r is None or len(times) != frames or None in times:
        return False
    r, times = float(r), sorted(times)
    return all(round((t - times[0]) * r) == n for n, t in enumerate(times))


UNEVEN = ("the film's pictures are not evenly spaced, and every black screen and every mute is placed by "
          "counting them. Nothing was filtered")


def uneven(times, rate, frames):
    """PURE. True when a film's pictures (`times`, seconds) are two or more away from where counting puts
    them, a second before its end: pictures are missing, or it changes its pace. False in any doubt."""
    r = timing.parse_rate(rate)
    if r is None or None in times or len(times) < frames:
        return False
    r, at = float(r), frames - 2 - int(r)
    shown = sorted(times)[len(times) - frames:]      # without the opening ones nothing can decode (lead_of)
    return at > 0 and abs(round((shown[at] - shown[0]) * r) - at) >= RATE_LIE_FRAMES


# ---- runners ----------------------------------------------------------------------------

def build_times_command(ffprobe, path):
    """PURE. When every packet of the film's picture is shown; how many there are is how long it is.

    Read off the container, never decoded. Matroska never carries nb_frames and NUMBER_OF_FRAMES is an
    mkvmerge-only tag; Visionary fell through to a full decode on a 54 GB feature and timed out five
    times. This is ~0.7 s/GB. A stream with side data ends each line with a comma (parse_times)."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
            "-of", "csv=p=0", path]


def parse_times(text):
    """PURE. The seconds build_times_command and build_opening_command print; None for a packet
    without a time."""
    return [None if t[0] == "N" else float(t) for t in re.findall(r"^(?:N/A|-?\d+\.\d+)", text or "", re.M)]


def true_rate(path, declared, frames, ffprobe=FFPROBE, abort=None):
    """(the rate a film is worked at, ""), or (None, why).

    8 of 790 films say 500/21, 42 whole milliseconds a frame, and run at 24000/1001 (2026-12-28).
    Every frame number comes from the rate, so such a film was declined. It is worked at the rate
    it runs at when each of its frames proves it, which costs one more read of the file.
    So does a film with more or fewer pictures than its length has room for (`uneven`)."""
    span = video_span(path, ffprobe)
    lie, d = rate_verdict(declared, frames, span), timing.parse_rate(declared)
    if not lie and (d is None or not span or span < RATE_MIN_SPAN_SECS
                    or abs(float(d) * span - frames) < RATE_LIE_FRAMES):
        return declared, ""
    times = []
    try:
        r = procs.run_capture(build_times_command(ffprobe, path), timeout=1800, abort=abort)
        times = [] if r.aborted else parse_times(r.stdout)
    except (subprocess.SubprocessError, OSError):
        pass
    if not lie:
        return (None, UNEVEN) if uneven(times, declared, frames) else (declared, "")
    if keeps_rate(times, lie[1], frames):
        return lie[1], ""
    return None, ("container declares %s but the frames run at %s, and not every one of them: "
                  "refusing to scan until the rate is corrected" % lie)


def build_keyframe_command(ffprobe, path):
    """PURE. Integer pts of every keyframe, in display order.

    `-skip_frame nokey` is what makes this affordable: it decodes nothing but IRAPs and measured
    48.5x realtime on this machine, against a full decode. `frame=pts` asks for the INTEGER tick
    count, never `pts_time` — the float is the declared-rate lie's favourite entry point."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
            "-show_entries", "frame=pts", "-of", "csv=p=0", path]


def parse_keyframes(text, rate, time_base, start_time=0):
    """PURE. ffprobe keyframe output -> sorted, de-duplicated keyframe FRAME numbers.

    Blank lines are skipped rather than read as pts 0: with `-of csv=p=0` a frame whose pts is
    unset emits an empty line, and treating that as frame 0 would claim a keyframe that is not
    there — which for a stream copy means a segment that silently starts in the wrong place."""
    import timing
    out = set()
    for line in str(text or "").splitlines():
        field = line.split(",")[0].strip()
        if not field.lstrip("-").isdigit():
            continue
        frame = timing.pts_to_frame(int(field), rate, time_base, start_time)
        if frame is not None and frame >= 0:
            out.add(int(frame))
    return sorted(out)


def build_shown_command(ffprobe, path):
    """PURE. When every packet of the picture is shown, in the ticks build_keyframe_command counts in and
    in the order they are stored."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts", "-of", "csv=p=0", path]


def joinable(keys, shown):
    """PURE. Those of a film's keyframes a copy can begin or end at: no picture stored behind one is shown
    before it (render.KEYFRAME_NALS). `keys` and `shown` (every packet's time as stored, None where it
    has none) are ticks. The first always is one: nothing stands before it.

    2026-12-30: 4 of the 16 keyframes in ninety seconds of Back to the Future Part III are open. The look
    at two places of the film met none of them, and its render stopped at the first copied stretch that
    held one, where nothing was to be joined."""
    wanted, out, first, unknown = set(keys), set(), None, False
    for t in reversed(shown):
        if t is None:
            unknown = True                       # shown at a time nobody can say: of the keyframe before it
            continue
        if t in wanted:
            if not unknown and (first is None or t < first):
                out.add(t)
            unknown = False
        first = t if first is None else min(first, t)
    return sorted(out | ({min(wanted)} if wanted and shown else set()))


def keyframes(path, rate, time_base, start_time=0, ffprobe=FFPROBE, timeout=1800, abort=None):
    """Frame numbers of `path`'s keyframes that a copy can be joined at (`joinable`), or [] on any failure
    or a stop (`abort`). Only the first where a copy would lose pictures at an open one inside it
    (render.headers_change).

    [] must be read as "no copyable structure known", never as "no keyframes exist" — the caller
    falls back to re-encoding everything, which is always correct and merely slower."""
    try:
        r = procs.run_capture(build_keyframe_command(ffprobe, path), timeout=timeout, abort=abort)
        packets = None if r.aborted else procs.run_capture(build_shown_command(ffprobe, path), timeout=timeout,
                                                           abort=abort)
    except (subprocess.SubprocessError, OSError):
        return []
    if packets is None or packets.aborted:
        return []
    keys = [int(x) for x in re.findall(r"^-?\d+", r.stdout or "", re.M)]
    shown = [None if x == "N/A" else int(x) for x in re.findall(r"^(?:N/A|-?\d+)", packets.stdout or "", re.M)]
    ends = joinable(keys, shown)
    if 1 < len(ends) < len(set(keys)):
        import render
        if render.headers_change(path, abort=abort):
            ends = [] if abort is not None and abort.is_set() else ends[:1]
    return parse_keyframes("\n".join(map(str, ends)), rate, time_base, start_time)


# A FILE GIVES THESE THE TIME THEY ARE DECODED AT, not the one they are shown at (2026-12-30; VC-1, nine films
# and episodes of 2,959: The Notebook, Rush Hour, Star Trek). ffprobe says such a film's picture starts at 0,
# our decoder hands its first picture on one frame later, and so on to the end (MEASURED on three of them:
# from the start and after a jump every picture has the same time). Every stretch began one frame early.
SHOWN_LATER = ("vc1", "wmv3")


def first_shown(path):
    """When OUR decode shows the first picture of a file, in the container's own seconds, or None."""
    try:
        err = subprocess.run(build_first_picture_command(versions.FFMPEG, path), capture_output=True, text=True,
                             timeout=120).stderr
    except (subprocess.SubprocessError, OSError):
        return None
    said = re.search(r"pts_time:\s*(-?[\d.]+)", err or "")
    return float(said.group(1)) if said else None


def probe(path, ffprobe=FFPROBE, timeout=120):
    """Full probe JSON as a dict, or {} on any failure. The picture's start_time is when its first picture is
    shown (SHOWN_LATER)."""
    try:
        out = subprocess.run(build_probe_command(ffprobe, path),
                             capture_output=True, text=True, timeout=timeout).stdout
        j = json.loads(out or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return {}
    vs = video_stream(j) or {}
    if vs.get("codec_name") in SHOWN_LATER:
        first = _once(_FIRST, path, lambda: first_shown(path))
        if first is not None:
            vs["start_time"] = "%.6f" % first
    return j


def _once(known, path, ask):
    """`ask()` for a file on disk, asked once while it is the same file. None for one that is not
    there, and where nobody answered: that is never remembered as an answer."""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return None
    ident = (st.st_ino, st.st_size, st.st_mtime_ns)
    if known.get(path, (None,))[0] != ident:
        got = ask()
        if got is None:
            return None
        known[path] = (ident, got)
    return known[path][1]


_LATE, _LEAD, _STRAY, _FIRST = {}, {}, {}, {}


def late_of(path):
    """picture_late of a file on disk. 0 for a file that cannot be read: whoever seeks in it next
    says so better."""
    def ask():
        j = probe(path)
        return picture_late(j) if j else None
    return _once(_LATE, path, ask) or Fraction(0)


# THE PICTURES A FILM OPENS WITH THAT NOTHING CAN DECODE (2026-12-29; about 8 of 790 films, Shrek 2
# and Baby Driver among them). A film cut at an open keyframe keeps the pictures that are shown
# before it and lean on ones that are gone. No player shows them and no decoder hands them on, but
# every count of packets has them, so such a film was refused after its scan ("the decoder produced
# 240 frames, expected 242"). They are not frames of the film: they are in no count, frame 0 is the
# first picture that decodes, and their Dolby Vision metadata and their packets are left out.
LEAD_PACKETS = 64


def leading(times, first):
    """PURE. How many of a film's opening packets (`times`, seconds, as stored) are shown before the
    `first` picture its decoder hands on. 0 when that is not known. A copy made by ffmpeg leaves
    them without a time (None): then they are the ones right behind the keyframe, and only there."""
    if first is None:
        return 0
    lost = sum(1 for t in times if t is not None and t < first - 0.002)
    run = 1
    while run < len(times) and times[run] is None:
        run += 1
    if abs(times[0] - first) < 0.002 and None not in times[run:]:
        lost += run - 1
    return lost


def build_opening_command(ffprobe, path):
    """PURE. When the film's opening packets are shown, in the order they are stored."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-read_intervals", "%%+#%d" % LEAD_PACKETS,
            "-show_entries", "packet=pts_time", "-of", "csv=p=0", path]


def build_first_picture_command(ffmpeg, path):
    """PURE. The first picture OUR decode hands on, with the container's own time (showinfo)."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "info", "-copyts", "-i", path, "-map", "0:v:0",
            "-vf", "showinfo", "-fps_mode", "passthrough", "-frames:v", "1", "-f", "null", "-"]


def build_places_command(ffprobe, path, of):
    """PURE. Where in the file the opening packets lie (`of` "packet=pos"), or the packets of the
    pictures decoded from them ("frame=pkt_pos")."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-read_intervals", "%%+#%d" % LEAD_PACKETS,
            "-show_entries", of, "-of", "csv=p=0", path]


def lost_by_place(packets, pictures):
    """PURE. How many opening packets became no picture, by where they lie in the file: those before the
    first one behind the keyframe that did. None when that cannot be said."""
    known = set(pictures)
    for i, at in enumerate(packets):
        if i and at in known:
            return sum(1 for x in packets[:i] if x not in known)
    return None


def lead_of(path, ffprobe=FFPROBE):
    """How many opening pictures of a file nothing can decode. ffprobe's start_time is already that
    of the first that can (MEASURED on 8.1.4 and 9.0.2)."""
    def ask():
        try:
            out = subprocess.run(build_opening_command(ffprobe, path), capture_output=True, text=True,
                                 timeout=60).stdout
            times = parse_times(out)
            if not times:
                return None
            said = [t for t in times if t is not None]
            if times[0] is None or len(set(said)) < len(said):
                # ITS TIMES DO NOT TELL (2026-12-30): VC-1 has hardly any, and a copy of the middle of an
                # MPEG-2 disc gives the pictures nothing can decode the first one's own.
                places = [[int(x) for x in re.findall(r"^\d+", subprocess.run(
                    build_places_command(ffprobe, path, of), capture_output=True, text=True,
                    timeout=120).stdout or "", re.M)] for of in ("packet=pos", "frame=pkt_pos")]
                return lost_by_place(*places)
            if all(t is not None and t >= times[0] for t in times):
                return 0                             # it opens with the picture shown first
        except (subprocess.SubprocessError, OSError):
            return None
        first = first_shown(path)
        return None if first is None else leading(times, first)
    return _once(_LEAD, path, ask) or 0


def packet_frame_count(path, ffprobe=FFPROBE, timeout=1800, abort=None):
    """Exact video frame count, without the opening pictures nothing can decode (lead_of) and the
    packets that hold no picture (strays). 0 when unreadable, and when stopped (`abort`): it reads
    the file from end to end, a minute or more of a film, and Deactivate used to wait for it."""
    import render
    try:
        r = procs.run_capture(build_times_command(ffprobe, path), timeout=timeout, abort=abort)
        times = [] if r.aborted else parse_times(r.stdout)
        said = [t for t in times if t is not None]
        n = len(times)
        if len(set(said)) < len(said):                 # two packets at one time: is each a picture?
            n = render.source_frame_count(path, abort=abort) or n
            if abort is not None and abort.is_set():
                return 0
        if times:
            _once(_STRAY, path, lambda: n < len(times))
        return max(0, n - lead_of(path, ffprobe)) if n else 0
    except (subprocess.SubprocessError, OSError):
        return 0


def strays(path, abort=None):
    """Whether some of an HEVC film's packets hold no picture (2026-12-30, the Back to the Future films).

    Whoever joined such a film cut each part behind its last picture and the next part's headers, and
    that picture's Dolby Vision metadata came after them, in a packet of its own: about one in ten
    seconds. The pictures are whole. But a count of packets is too high, a copy of so many packets
    holds fewer pictures, and dovi_tool takes the metadata for the next picture's and throws it away
    (render.tidied). Told by two packets at one time, and then by counting the pictures."""
    if _once(_STRAY, path, lambda: None) is None:
        packet_frame_count(path, abort=abort)
    return bool(_once(_STRAY, path, lambda: None))


def video_span(path, ffprobe=FFPROBE, timeout=60):
    """Seconds of picture, or None."""
    try:
        out = subprocess.run(build_span_command(ffprobe, path),
                             capture_output=True, text=True, timeout=timeout).stdout
        return parse_span(json.loads(out or "{}"))
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return None


def declared_rate_mismatch(path, ffprobe=FFPROBE, frames=None):
    """(declared, actual) when `path` lies about its frame rate, else None."""
    st = video_stream(probe(path, ffprobe))
    declared = st.get("r_frame_rate")
    if frames is None or frames <= 0:
        frames = packet_frame_count(path, ffprobe)
    return rate_verdict(declared, frames, video_span(path, ffprobe))


# ---- content fingerprint ----------------------------------------------------------------

FINGERPRINT_CHUNK = 1 << 20        # 1 MiB from each of three positions


def fingerprint(path, chunk=FINGERPRINT_CHUNK):
    """Content fingerprint that survives renames and moves, which is how the cache is keyed.

    Size plus three 1 MiB windows (head, middle, tail). Three seeks instead of hashing 32 GB: a
    full hash would take minutes per film over the network and buys nothing here, because the
    inputs are multi-gigabyte video files whose headers, midpoints and tails colliding by accident
    is not a failure mode that occurs. Returns None if the file cannot be read."""
    try:
        size = os.path.getsize(path)
        h = hashlib.sha256()
        h.update(str(size).encode())
        with open(path, "rb") as f:
            for pos in (0, max(0, size // 2 - chunk // 2), max(0, size - chunk)):
                f.seek(pos)
                h.update(f.read(chunk))
        return "%d-%s" % (size, h.hexdigest()[:32])
    except OSError:
        return None
