"""ffprobe wrappers, Dolby Vision classification, and the declared-rate gate.

Command builders are PURE and unit-tested on their argv; only the thin runners touch the OS.
"""

import hashlib
import json
import os
import subprocess
from fractions import Fraction

import timing
import versions

FFPROBE = versions.FFPROBE

# Rate-lie thresholds, carried over from Visionary's topaz.py with its reasoning intact.
RATE_SNAP_TOLERANCE = 2e-4     # how close a measured cadence must sit to a standard rate
RATE_MIN_SPAN_SECS = 10.0      # shorter and a millisecond of timestamp rounding outweighs the check
RATE_LIE_FRAMES = 2            # the declared rate must mispredict the count by at least this much

_DOVI = "DOVI configuration record"


# ---- pure command builders --------------------------------------------------------------

def build_probe_command(ffprobe, path):
    """PURE. Full stream+format JSON, including side data (where the DOVI record lives)."""
    return [ffprobe, "-v", "error", "-show_streams", "-show_format",
            "-show_entries", "stream_side_data", "-of", "json", path]


def build_packet_count_command(ffprobe, path):
    """PURE. Exact video frame count by demux-only packet scan.

    Matroska NEVER carries nb_frames (it is an MP4/MOV field), and NUMBER_OF_FRAMES is an
    mkvmerge-only tag that bare WEBRips and DTOne remuxes lack. Visionary fell through to a full
    decode on a 54 GB feature and timed out five times, parking the item. This is ~0.7 s/GB."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets",
            "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path]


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


def subtitle_streams(probe_json):
    """PURE. All subtitle stream dicts, in container order."""
    return [s for s in (probe_json or {}).get("streams") or []
            if s.get("codec_type") == "subtitle"]


def pick_english_audio(streams):
    """PURE. Index of the audio track to filter, or None.

    Language tags alone are not enough: several tracks share 'eng', tags are sometimes absent or
    wrong, and the tracks to AVOID (commentary, descriptive) are distinguished by disposition
    flags and free-text titles. Prefers: default disposition, then an 'eng'/'en' tag, then the
    first track — and always rejects anything that looks like commentary."""
    def is_commentary(s):
        title = ((s.get("tags") or {}).get("title") or "").lower()
        disp = s.get("disposition") or {}
        return (disp.get("comment") == 1 or disp.get("visual_impaired") == 1
                or "comment" in title or "descriptive" in title)

    usable = [(i, s) for i, s in enumerate(streams) if not is_commentary(s)]
    if not usable:
        return None
    for i, s in usable:
        if (s.get("disposition") or {}).get("default") == 1:
            return i
    for i, s in usable:
        if ((s.get("tags") or {}).get("language") or "").lower() in ("eng", "en"):
            return i
    return usable[0][0]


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


# ---- runners ----------------------------------------------------------------------------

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


def keyframes(path, rate, time_base, start_time=0, ffprobe=FFPROBE, timeout=1800):
    """Keyframe frame numbers for `path`, or [] on any failure.

    [] must be read as "no copyable structure known", never as "no keyframes exist" — the caller
    falls back to re-encoding everything, which is always correct and merely slower."""
    try:
        r = subprocess.run(build_keyframe_command(ffprobe, path),
                           capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError):
        return []
    return parse_keyframes(r.stdout, rate, time_base, start_time)


def probe(path, ffprobe=FFPROBE, timeout=120):
    """Full probe JSON as a dict, or {} on any failure."""
    try:
        out = subprocess.run(build_probe_command(ffprobe, path),
                             capture_output=True, text=True, timeout=timeout).stdout
        return json.loads(out or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return {}


def first_int_field(text):
    """PURE. The first integer in a CSV-ish ffprobe line, or 0.

    live-caught 2026-09-23: with `-of csv=p=0`, a stream that also carries side data emits a
    TRAILING COMMA — a Dolby Vision file answers "1460," where a plain HDR10 file answers "1456".
    int("1460,") raises, and the old handler swallowed it and returned 0. That meant the frame count
    silently read as zero for exactly the files this app exists to process, which then produced zero
    shots, which dropped every visual detection. Pass 1 reported success the whole way."""
    for field in str(text or "").replace("\n", ",").split(","):
        field = field.strip()
        if field.isdigit():
            return int(field)
    return 0


def packet_frame_count(path, ffprobe=FFPROBE, timeout=1800):
    """Exact video frame count. 0 when unreadable."""
    try:
        r = subprocess.run(build_packet_count_command(ffprobe, path),
                           capture_output=True, text=True, timeout=timeout)
        return first_int_field(r.stdout)
    except (subprocess.SubprocessError, OSError):
        return 0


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
