#!/usr/bin/python3
"""A debug reel: a finished edition cut down to the moments that were changed.

NOT A FEATURE, and nothing in the app or the pipeline calls it (user, 2026-12-27: "this isn't a
feature, it's just for me and you to bug test expurgate"). Asked for the same day, when Drive
(2011) became the first film to pass every gate: "add a debug copy that's the output copy except
it just includes the cut moments and some of the cut swearwords. it can be 1080p".

Checking an edition by eye meant scrubbing a 100-minute film for 23 black screens and 55 muted
words. The reel is those places and nothing else, each with a few seconds either side so the
change can be seen and heard arriving and leaving, and each labelled (a chapter, and a subtitle
line over its first seconds) with what it is and where it sits in the film.

IT READS THE FINISHED EDITION, never the source: what is checked is what shipped. Nothing is
cut from an edition (frame count never changes), so the map's frame numbers are the edition's.

EVERY black screen is in it, whole. Of the muted words only SOME (the request's own word), and
the choice is made by KIND rather than by chance: a word that was heard, one found on a second
listen, one only read in the subtitles, one muted as a six-second stretch because nobody could
place it. Each kind is a different path through the engine, and a sample that happened to hold
one kind would check one path.

    /usr/bin/python3 debugreel.py --map <map.json> --edition <edition.mkv> --out <reel.mkv>

The planning below is PURE; the encoding at the bottom is the only part that runs anything."""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import timing
import versions

FFMPEG = versions.FFMPEG
FFPROBE = versions.FFPROBE
MKVMERGE = versions.MKVMERGE

SCENE_DECISIONS = ("blackout", "blackout+mute")
SCENE_PAD_S = 5.0      # long enough to see the picture before it goes and after it returns
WORD_PAD_S = 4.0       # a line of dialogue either side of the word
PER_KIND = 3           # first, middle and last of each kind of mute
LABEL_S = 4.0          # how long a clip's label stays up; never past the clip's lead-in
KINDS = ("stretch", "read", "second listen", "listed", "heard")

WHY = {
    "stretch": "VidAngel marks a word here that was neither heard nor read, so the whole "
               "stretch is muted",
    "read": "read in the subtitles, not heard",
    "second listen": "found on a second listen",
    "listed": "heard, and on VidAngel's list",
    "heard": "heard; not on VidAngel's list",
}


# ---- pure: what goes in ----------------------------------------------------------------------

def mute_kind(m):
    """PURE. Which path through the engine muted this word. The order matters: a stretch is
    also "unheard", and a word found on a second listen is also on VidAngel's list."""
    va = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
    if va.get("slot"):
        return "stretch"
    if m.get("unheard"):
        return "read"
    if va.get("reheard"):
        return "second listen"
    if va.get("confirmed"):
        return "listed"
    return "heard"


def _rate(rate):
    """PURE. (num, den) of the film's frame rate; 24000/1001 when it cannot be read, which is
    wrong for some film and still better than a reel that cannot be planned."""
    r = timing.parse_rate(rate)
    return (r.numerator, r.denominator) if r else (24000, 1001)


def _span(m):
    try:
        a, b = int(m["start_frame"]), int(m["end_frame"])
    except (KeyError, TypeError, ValueError):
        return None
    return (a, b) if b > a >= 0 else None


def _at(m):
    """PURE. A moment's place in the film, for sorting and for words: (0, 0) when it has none."""
    return _span(m) or (0, 0)


def scenes(moments):
    """PURE. Every moment the edition shows as a black screen."""
    return [m for m in moments or []
            if isinstance(m, dict) and m.get("decision") in SCENE_DECISIONS and _span(m)]


def pick_words(moments, per_kind=PER_KIND):
    """PURE. Some of the muted words: up to `per_kind` of each kind, taken from the start, the
    middle and the end of that kind's run through the film, in film order. The same film gives
    the same reel every time, so two reels of one film can be compared."""
    by = {}
    for m in moments or []:
        if isinstance(m, dict) and m.get("decision") == "mute" and _span(m):
            by.setdefault(mute_kind(m), []).append(m)
    out = []
    for kind in KINDS:
        row = sorted(by.get(kind, []), key=_at)
        n = len(row)
        if n <= per_kind:
            idx = range(n)
        else:
            idx = sorted(set(round(i * (n - 1) / float(per_kind - 1)) for i in range(per_kind))) \
                if per_kind > 1 else [0]
        out.extend(row[i] for i in idx)
    return sorted(out, key=_at)


def clips(moments, rate, total_frames=None, scene_pad_s=SCENE_PAD_S, word_pad_s=WORD_PAD_S,
          per_kind=PER_KIND):
    """PURE. The reel as [{start_frame, end_frame, members}], in film order, where `members`
    are the moments each clip was made for. A clip is a moment with its padding; clips that
    touch or overlap are one clip, so a second of film is never in the reel twice."""
    num, den = _rate(rate)
    fps = num / float(den)
    rows = []
    for m in scenes(moments):
        rows.append((m, int(round(scene_pad_s * fps))))
    for m in pick_words(moments, per_kind):
        rows.append((m, int(round(word_pad_s * fps))))
    padded = []
    for m, pad in rows:
        a, b = _at(m)
        lo, hi = max(0, a - pad), b + pad
        if total_frames:
            hi = min(int(total_frames), hi)
        if hi > lo:
            padded.append((lo, hi, m))
    padded.sort(key=lambda r: (r[0], r[1]))
    out = []
    for lo, hi, m in padded:
        if out and lo <= out[-1]["end_frame"]:
            out[-1]["end_frame"] = max(out[-1]["end_frame"], hi)
            out[-1]["members"].append(m)
        else:
            out.append({"start_frame": lo, "end_frame": hi, "members": [m]})
    for c in out:
        c["members"].sort(key=_at)
    return out


# ---- pure: what each clip is called -----------------------------------------------------------

def clock(seconds):
    """PURE. H:MM:SS, the way a player's time bar shows it."""
    s = int(max(0, seconds))
    return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)


def _stamp(seconds, sep):
    ms = int(round(max(0.0, seconds) * 1000))
    return "%02d:%02d:%02d%s%03d" % (ms // 3600000, ms % 3600000 // 60000, ms % 60000 // 1000,
                                     sep, ms % 1000)


def describe(m, rate):
    """PURE. One moment in words: what was done, why, and where it is in the FILM (the reel's
    own clock says nothing about where to look in the real edition)."""
    num, den = _rate(rate)
    a, b = _at(m)
    at = clock(a * den / float(num))
    if m.get("decision") in SCENE_DECISIONS:
        sound = "sound off" if m.get("decision") == "blackout+mute" else "sound kept"
        return "%s: black screen, %s, for %d s at %s in the film (%s)" % (
            m.get("label") or m.get("category") or "Scene", sound,
            int(round((b - a) * den / float(num))), at, m.get("id"))
    kind = mute_kind(m)
    text = " ".join(str(m.get("text") or "").split())
    what = "muted stretch" if kind == "stretch" else 'muted "%s"' % (text or m.get("label") or "?")
    return "%s: %s, at %s in the film (%s)" % (what, WHY[kind], at, m.get("id"))


def chapter_name(clip, rate):
    """PURE. A clip's chapter title: its first moment, and how many more share the clip."""
    first = describe(clip["members"][0], rate)
    more = len(clip["members"]) - 1
    return first if not more else "%s  (+%d more)" % (first, more)


def chapters_text(reel_clips, durations, rate):
    """PURE. mkvmerge's simple chapter file. `durations` are the clips' real lengths in the
    reel, in seconds, as measured after encoding (audio is cut in 32 ms blocks, so a sum of
    planned lengths would drift)."""
    lines, t = [], 0.0
    for i, (c, d) in enumerate(zip(reel_clips, durations), 1):
        lines.append("CHAPTER%02d=%s" % (i, _stamp(t, ".")))
        lines.append("CHAPTER%02dNAME=%s" % (i, chapter_name(c, rate)))
        t += d
    return "\n".join(lines) + ("\n" if lines else "")


def srt_text(reel_clips, durations, rate, label_s=LABEL_S):
    """PURE. A label over each clip's first seconds: every moment in the clip, one per line.
    It ends before the padding does, so it is never over a black screen's own caption."""
    out, t = [], 0.0
    for i, (c, d) in enumerate(zip(reel_clips, durations), 1):
        end = t + max(0.5, min(label_s, d - 0.5))
        body = ["%d of %d" % (i, len(reel_clips))] + [describe(m, rate) for m in c["members"]]
        out.append("%d\n%s --> %s\n%s\n" % (i, _stamp(t, ","), _stamp(end, ","), "\n".join(body)))
        t += d
    return "\n".join(out)


def summary(reel_clips, rate):
    """PURE. One line saying what the reel holds."""
    num, den = _rate(rate)
    members = [m for c in reel_clips for m in c["members"]]
    black = sum(1 for m in members if m.get("decision") in SCENE_DECISIONS)
    frames = sum(c["end_frame"] - c["start_frame"] for c in reel_clips)
    return "%d clip(s): %d black screen(s) and %d muted word(s), %s long" % (
        len(reel_clips), black, len(members) - black, clock(frames * den / float(num)))


# ---- the encode -------------------------------------------------------------------------------

def video_args(encoder, pq):
    """PURE. 1080p HEVC, ten-bit. HDR10 when the edition is PQ: the Dolby Vision layer does not
    survive a resize, and its HDR10 base is the same picture without the per-scene metadata."""
    colour = ["-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
              "-color_range", "tv"] if pq else []
    if encoder == "hevc_videotoolbox":
        return ["-c:v", encoder, "-profile:v", "main10", "-pix_fmt", "p010le", "-b:v", "12M",
                "-tag:v", "hvc1"] + colour
    x265 = "repeat-headers=1" + (":colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1"
                                 if pq else "")
    return ["-c:v", "libx265", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p10le",
            "-x265-params", x265] + colour


def build_clip_command(edition, clip, rate, out, encoder, pq, ffmpeg=None, language=None):
    """PURE. One clip of the edition, re-encoded so it starts and ends on the exact frame.
    `language` is the edition's own tag for its sound: a re-encoded track carries none, and the
    first reel's only sound was "Unknown" in Plex (2026-12-27)."""
    num, den = _rate(rate)
    a, b = clip["start_frame"], clip["end_frame"]
    cmd = [ffmpeg or FFMPEG, "-v", "error", "-nostdin", "-y"]
    ss = timing.seek_seconds(a, rate)
    if ss is not None:
        cmd += ["-ss", "%.6f" % ss]
    cmd += ["-i", edition, "-t", "%.6f" % ((b - a) * den / float(num)),
            "-map", "0:v:0", "-map", "0:a:0?", "-sn", "-map_chapters", "-1", "-map_metadata", "-1",
            "-vf", "scale=1920:-2:flags=bicubic"]
    cmd += video_args(encoder, pq)
    cmd += ["-c:a", "eac3", "-b:a", "640k"]
    if language and language not in ("und", "unknown"):
        cmd += ["-metadata:s:a:0", "language=%s" % language]
    return cmd + [out]


def build_join_command(parts, chapters, labels, out, mkvmerge=None):
    """PURE. The clips end to end, with their chapters and the label track."""
    cmd = [mkvmerge or MKVMERGE, "-q", "-o", out, "--title", "Debug reel", "--chapters", chapters]
    for i, p in enumerate(parts):
        cmd += ([] if i == 0 else ["+"]) + [p]
    return cmd + ["--language", "0:eng", "--track-name", "0:Debug labels",
                  "--default-track-flag", "0:yes", labels]


def _probe(path, entries, stream=None):
    cmd = [FFPROBE, "-v", "error"]
    if stream:
        cmd += ["-select_streams", stream]
    cmd += ["-show_entries", entries, "-of", "json", path]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout or "{}")


def build(map_path, edition, out, work=None, encoder=None, say=print):
    """Encode the reel. Returns (ok, why). Writes `out` only when every clip encoded."""
    with open(map_path) as f:
        sm = json.load(f)
    rate = sm["media"]["rate"]
    plan = clips(sm.get("moments"), rate, sm["media"].get("total_frames"))
    if not plan:
        return False, "this map has no black screen and no muted word: there is nothing to show"
    v = (_probe(edition, "stream=color_transfer", "v:0").get("streams") or [{}])[0]
    pq = v.get("color_transfer") == "smpte2084"
    a = (_probe(edition, "stream_tags=language", "a:0").get("streams") or [{}])[0]
    language = (a.get("tags") or {}).get("language")
    encoder = encoder or ("hevc_videotoolbox" if sys.platform == "darwin" else "libx265")
    work = work or tempfile.mkdtemp(prefix="debugreel-")
    os.makedirs(work, exist_ok=True)
    say("debug reel: %s" % summary(plan, rate))
    parts, durations = [], []
    for i, c in enumerate(plan, 1):
        part = os.path.join(work, "clip%03d.mkv" % i)
        r = subprocess.run(build_clip_command(edition, c, rate, part, encoder, pq,
                                              language=language),
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(part):
            return False, "clip %d did not encode: %s" % (i, (r.stderr or "").strip()[-300:])
        d = float((_probe(part, "format=duration").get("format") or {}).get("duration") or 0)
        if d <= 0:
            return False, "clip %d has no length" % i
        parts.append(part)
        durations.append(d)
        say("  %d/%d  %5.1fs  %s" % (i, len(plan), d, chapter_name(c, rate)))
    ch, srt = os.path.join(work, "chapters.txt"), os.path.join(work, "labels.srt")
    with open(ch, "w") as f:
        f.write(chapters_text(plan, durations, rate))
    with open(srt, "w") as f:
        f.write(srt_text(plan, durations, rate))
    r = subprocess.run(build_join_command(parts, ch, srt, out + ".part"),
                       capture_output=True, text=True)
    # mkvmerge exits 1 on a warning and still writes the file; 2 is a failure.
    if r.returncode not in (0, 1) or not os.path.isfile(out + ".part"):
        return False, "the clips did not join: %s" % ((r.stdout or r.stderr or "").strip()[-300:])
    os.replace(out + ".part", out)
    return True, summary(plan, rate)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cut a finished edition down to what was changed.")
    ap.add_argument("--map", required=True)
    ap.add_argument("--edition", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work")
    ap.add_argument("--encoder", choices=("hevc_videotoolbox", "libx265"))
    a = ap.parse_args(argv)
    ok, why = build(a.map, a.edition, a.out, a.work, a.encoder)
    print(("debug reel written: %s" if ok else "debug reel failed: %s") % why)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
