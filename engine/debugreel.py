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

EVERY JUMP IS ANNOUNCED ON THE PICTURE. The first reel (Drive, 2026-12-27) went from one clip
straight to the next, and its only labels were a subtitle track Plex did not show. Watching it,
the user reported the EDITION as broken: "it looks like it is skipping things, not blacking
things out, it should black out things, never skip things". The edition skipped nothing (its
frame count was the original's, 144,683); the reel did, silently. So each clip now opens with a
card burned into the picture: that this is a debug reel and not the edition, how much unchanged
film the reel has just left out, and what the clip is about to show. The card is drawn by the
caption worker (never ffmpeg) and composed by framepipe, like a black screen's caption.

CHAPTER AND LABEL TIMES ARE MEASURED, NOT SUMMED. The first reel added up each clip's length
and drifted a frame a join (its sound is cut in 32 ms blocks): the last label was 1.08 s early.
The clips are joined first and the place of every card is read back from the joined file.

ONE PICTURE STREAM AND ONE SOUND TRACK, NEVER FILES JOINED BY A MUXER (live-caught 2026-12-27,
user, of the second reel: "at 4 minutes the audio isn't aligned anymore", then "after pause
unpause it isn't out of sync"). Each clip was its own little film with its own E-AC3 encode,
and mkvmerge laid them end to end. MEASURED on that reel: a hole in the sound at every one of
its 26 joins (14 to 82 ms, 487 ms by the fourth minute, 1.08 s by the end), and a stalled
frame in the picture at every join as well. A player plays sound straight through a hole, so
the sound crept ahead of the picture until a pause made it line up again. E-AC3 comes in
32 ms blocks and can never end where a picture does. So a part is now a raw picture stream
and its sound as PCM, exactly as many samples as its picture lasts; the pictures are joined
byte for byte and stamped at the frame rate (the way the edition itself is), the sound is
joined sample for sample and encoded ONCE, and the finished reel is refused if either track
has a hole in it.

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

import starred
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
REEL_WIDTH = 1920
CARD_S = 3.5           # a card's shortest stay: three lines read aloud
CARD_MORE_S = 1.0      # and this much longer for each moment it names past the first
CARD_MAX_S = 8.0
CARD_MEMBERS = 5       # moments named on one card; the rest are counted
CARD_FONT = 0.036      # of the reel's height: read from a sofa, and a card has the room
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
    text = starred.starred(" ".join(str(m.get("text") or "").split()))     # Plex shows these
    what = "muted stretch" if kind == "stretch" else 'muted "%s"' % (text or m.get("label") or "?")
    return "%s: %s, at %s in the film (%s)" % (what, WHY[kind], at, m.get("id"))


def chapter_name(clip, rate):
    """PURE. A clip's chapter title: its first moment, and how many more share the clip."""
    first = describe(clip["members"][0], rate)
    more = len(clip["members"]) - 1
    return first if not more else "%s  (+%d more)" % (first, more)


def chapters_text(reel_clips, reel_marks, rate):
    """PURE. mkvmerge's simple chapter file. A chapter starts on its clip's CARD, at the time
    measured in the joined reel (`marks`)."""
    lines = []
    for i, (c, m) in enumerate(zip(reel_clips, reel_marks), 1):
        lines.append("CHAPTER%02d=%s" % (i, _stamp(m[0], ".")))
        lines.append("CHAPTER%02dNAME=%s" % (i, chapter_name(c, rate)))
    return "\n".join(lines) + ("\n" if lines else "")


def srt_text(reel_clips, reel_marks, rate, label_s=LABEL_S):
    """PURE. A label over each clip's first seconds of FILM (after its card): every moment in
    the clip, one per line. It ends before the padding does, so it is never over a black
    screen's own caption."""
    out = []
    for i, (c, m) in enumerate(zip(reel_clips, reel_marks), 1):
        start, length = m[1], m[2] - m[1]
        end = start + max(0.5, min(label_s, length - 0.5))
        body = ["%d of %d" % (i, len(reel_clips))] + [describe(x, rate) for x in c["members"]]
        out.append("%d\n%s --> %s\n%s\n" % (i, _stamp(start, ","), _stamp(end, ","), "\n".join(body)))
    return "\n".join(out)


# ---- pure: the card before each clip ---------------------------------------------------------

def reel_size(width, height):
    """PURE. The reel's picture: REEL_WIDTH wide, the edition's shape, an even height."""
    w, h = int(width or 0), int(height or 0)
    if w <= 0 or h <= 0:
        return (REEL_WIDTH, 1080)
    return (REEL_WIDTH, max(2, int(round(h * REEL_WIDTH / float(w) / 2.0)) * 2))


def gap_words(seconds):
    """PURE. A length of film in words: "42 s", "11 min 42 s", "1 h 3 min"."""
    s = int(round(max(0.0, seconds)))
    if s < 60:
        return "%d s" % s
    if s < 3600:
        return "%d min %d s" % (s // 60, s % 60) if s % 60 else "%d min" % (s // 60)
    return "%d h %d min" % (s // 3600, s % 3600 // 60)


def card_lines(i, reel_clips, rate):
    """PURE. What the card before clip `i` says, top to bottom."""
    num, den = _rate(rate)
    c = reel_clips[i]
    at = clock(c["start_frame"] * den / float(num))
    lines = ["Debug reel, not the edition  \u2014  clip %d of %d" % (i + 1, len(reel_clips)),
             "Only the changed moments are in this reel. The edition plays every frame of the film."]
    if i == 0:
        lines.append("This clip starts at %s in the film" % at)
    else:
        skipped = (c["start_frame"] - reel_clips[i - 1]["end_frame"]) * den / float(num)
        lines.append("The reel now leaves out %s of unchanged film and resumes at %s"
                     % (gap_words(skipped), at))
    members = c.get("members") or []
    lines += [describe(m, rate) for m in members[:CARD_MEMBERS]]
    if len(members) > CARD_MEMBERS:
        lines.append("and %d more in this clip" % (len(members) - CARD_MEMBERS))
    return lines


def card_frames(clip, rate):
    """PURE. How many frames a clip's card stays up."""
    num, den = _rate(rate)
    named = min(CARD_MEMBERS, len(clip.get("members") or []))
    seconds = min(CARD_MAX_S, CARD_S + CARD_MORE_S * max(0, named - 1))
    return max(1, int(round(seconds * num / float(den))))


def card_layout(lines, drawn, size):
    """PURE. [(text, x, y)]: the lines centred as a block on a (w, h) picture, a wider gap
    under the two lines that say what the reel is. `drawn` is {text: (w, h, font size)}; a
    line that was not drawn is left out."""
    w, h = size
    rows = [(t, drawn[t]) for t in lines if t in (drawn or {})]
    if not rows:
        return []
    gaps = [int(round(d[2] * (1.2 if k == 1 else 0.45))) for k, (_t, d) in enumerate(rows)]
    total = sum(d[1] for _t, d in rows) + sum(gaps[:-1])
    y, out = max(0, (h - total) // 2), []
    for (t, d), gap in zip(rows, gaps):
        out.append((t, max(0, (w - int(d[0])) // 2), y))
        y += int(d[1]) + gap
    return out


def marks(counts, times):
    """PURE. [(card_start, clip_start, clip_end)] in the reel's own seconds, from what was
    MEASURED: `counts` is each part's (card frames, clip frames), `times` the joined reel's
    frame times in order. None when the reel does not hold exactly the frames planned."""
    if sum(a + b for a, b in counts) != len(times) or not times:
        return None
    step = (times[-1] - times[0]) / float(len(times) - 1) if len(times) > 1 else 0.0
    out, n = [], 0
    for card, clip in counts:
        last = n + card + clip
        out.append((times[n], times[n + card],
                    times[last] if last < len(times) else times[-1] + step))
        n = last
    return out


def summary(reel_clips, rate):
    """PURE. One line saying what the reel holds."""
    num, den = _rate(rate)
    members = [m for c in reel_clips for m in c["members"]]
    black = sum(1 for m in members if m.get("decision") in SCENE_DECISIONS)
    frames = sum(c["end_frame"] - c["start_frame"] for c in reel_clips)
    frames += sum(card_frames(c, rate) for c in reel_clips)
    return "%d clip(s): %d black screen(s) and %d muted word(s), %s long with its cards" % (
        len(reel_clips), black, len(members) - black, clock(frames * den / float(num)))


# ---- the encode -------------------------------------------------------------------------------

def video_args(encoder, pq):
    """PURE. 1080p HEVC, ten-bit. HDR10 when the edition is PQ: the Dolby Vision layer does not
    survive a resize, and its HDR10 base is the same picture without the per-scene metadata.
    The picture is written as a bare stream (no container tag to set)."""
    colour = ["-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
              "-color_range", "tv"] if pq else []
    if encoder == "hevc_videotoolbox":
        return ["-c:v", encoder, "-profile:v", "main10", "-pix_fmt", "p010le", "-b:v",
                "12M"] + colour
    x265 = "repeat-headers=1" + (":colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1"
                                 if pq else "")
    return ["-c:v", "libx265", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p10le",
            "-x265-params", x265] + colour


def sound_layout(channels, layout=None):
    """PURE. The layout the reel's sound is made in: the edition's own up to 5.1, which is as
    wide as the E-AC3 encoder goes."""
    n = int(channels or 0)
    if n >= 6:
        return "5.1"
    if layout and n and layout != "unknown":
        return layout
    return {1: "mono", 2: "stereo", 3: "2.1", 4: "quad", 5: "5.0"}.get(n, "stereo")


# What a PQ picture is, said ON the frames. The card is raw video and says nothing about its
# colour; joined to the clip, the stream took the card's silence, and the first carded reel came
# out of VideoToolbox with no transfer and no primaries: an HDR picture a player would show as
# SDR (live-caught 2026-12-27; the encoder's own -color_trc did not overrule the frames).
PQ_PARAMS = "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc:range=tv"


# A part's sound, exactly as long as its picture: PCM has no block to round up to.
PART_SOUND = ["-c:a", "pcm_s24le", "-rf64", "auto"]


def clip_filter(size, clip_frames, card_frames=0, sound=None, rate=None, pq=False, lead=0.0):
    """PURE. The filter graph for one part: the card held for `card_frames`, then the clip, as
    ONE stream with exact frame counts. Inputs: 0 the card (one raw frame), 1 the edition,
    2 silence. `sound` is {"layout", "rate"} or None for an edition with no sound. `pq` marks
    the joined picture as the HDR it is (PQ_PARAMS); it changes no pixel.

    The sound is EXACTLY as many samples as the picture lasts, padded with silence where the
    edition runs out: the parts' sound is joined sample for sample, and one that is a sample
    short would move every part after it. `lead` is how long before the clip's first frame
    the read begins (a seek aims half a frame early so the right frame is the first one
    decoded; the sound starts AT the seek), and that much sound is dropped."""
    w, h = size
    num, den = _rate(rate)
    v = ("[0:v]loop=loop=-1:size=1:start=0,trim=end_frame=%d,setpts=PTS-STARTPTS[kv];"
         "[1:v:0]scale=%d:%d:flags=bicubic,format=yuv420p10le,trim=end_frame=%d,"
         "setpts=PTS-STARTPTS[cv];[kv][cv]concat=n=2:v=1:a=0%s[v]"
         % (card_frames, w, h, clip_frames, ("," + PQ_PARAMS) if pq else ""))
    if not sound:
        return v
    hz = int(sound["rate"])
    fmt = "aformat=sample_fmts=fltp:sample_rates=%d:channel_layouts=%s" % (hz, sound["layout"])
    card_n, clip_n = card_frames * den * hz // num, clip_frames * den * hz // num
    skip = ("atrim=start=%.6f,asetpts=PTS-STARTPTS," % lead) if lead and lead > 0 else ""
    return v + (";[2:a]%s,atrim=end_sample=%d,asetpts=PTS-STARTPTS[ka];"
                "[1:a:0]%s,%sapad=whole_len=%d,atrim=end_sample=%d,asetpts=PTS-STARTPTS[ca];"
                "[ka][ca]concat=n=2:v=0:a=1[a]"
                % (fmt, card_n, fmt, skip, clip_n, clip_n))


def part_samples(clip_frames, card_frames, sound, rate):
    """PURE. How many samples a part's sound must hold: what clip_filter cuts it to."""
    num, den = _rate(rate)
    hz = int(sound["rate"])
    return card_frames * den * hz // num + clip_frames * den * hz // num


def build_clip_command(edition, clip, rate, out, encoder, pq, ffmpeg=None, size=None, card=None,
                       sound=None, sound_out=None):
    """PURE. One part of the reel: its card, then its clip of the edition, re-encoded so it
    starts and ends on the exact frame. TWO FILES: `out` is the picture as a bare HEVC stream,
    `sound_out` the sound as PCM. Neither is a film on its own; see the module's note on why
    parts are never joined by a muxer.

    `card` is {"path": one raw 10-bit frame of `size`, "frames": n}. `sound` is {"layout",
    "rate"}, or None for an edition with no sound (then there is no `sound_out`)."""
    if not card:
        raise ValueError("a part of the reel always opens with its card")
    num, den = _rate(rate)
    a, b = clip["start_frame"], clip["end_frame"]
    w, h = size
    cmd = [ffmpeg or FFMPEG, "-v", "error", "-nostdin", "-y",
           "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", "%dx%d" % (w, h),
           "-framerate", "%d/%d" % (num, den), "-i", card["path"]]
    ss = timing.seek_seconds(a, rate)
    lead = 0.0
    if ss is not None:
        cmd += ["-ss", "%.6f" % ss]
        lead = a * den / float(num) - ss
    # One frame of slack on the read: the graph counts frames, and a read that stops a hair
    # early on a rounded -t would leave the clip a frame short.
    cmd += ["-t", "%.6f" % ((b - a + 1) * den / float(num)), "-i", edition]
    if sound:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=%s:sample_rate=%d"
                % (sound["layout"], int(sound["rate"]))]
    cmd += ["-filter_complex", clip_filter((w, h), b - a, card["frames"], sound, rate, pq, lead),
            "-map", "[v]", "-sn", "-map_chapters", "-1", "-map_metadata", "-1"]
    cmd += video_args(encoder, pq) + ["-f", "hevc", out]
    if sound:
        cmd += ["-map", "[a]", "-map_chapters", "-1", "-map_metadata", "-1"] + PART_SOUND
        cmd += [sound_out]
    return cmd


def build_join_command(picture, out, rate, mkvmerge=None):
    """PURE. The joined picture stream put in a container with every frame stamped at the
    frame rate. Chapters, labels and sound go on afterwards (build_finish_command): where each
    part lands is read from this file, not predicted."""
    num, den = _rate(rate)
    return [mkvmerge or MKVMERGE, "-q", "-o", out, "--default-duration",
            "0:%d/%dfps" % (num, den), picture]


def sound_list_text(paths):
    """PURE. The parts' sound files as the list ffmpeg's concat reader takes, in order."""
    return "".join("file '%s'\n" % p.replace("'", "'\\''") for p in paths)


def build_sound_command(listing, out, ffmpeg=None):
    """PURE. Every part's sound end to end, encoded ONCE: one track with no joins in it."""
    return [ffmpeg or FFMPEG, "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0",
            "-i", listing, "-vn", "-c:a", "eac3", "-b:a", "640k", out]


def build_finish_command(joined, chapters, labels, out, mkvmerge=None, sound=None,
                         language=None):
    """PURE. The joined reel with its sound, its chapters and the label track. `language` is
    the edition's own tag for its sound: a bare track carries none, and the first reel's only
    sound was "Unknown" in Plex (2026-12-27)."""
    cmd = [mkvmerge or MKVMERGE, "-q", "-o", out, "--title", "Debug reel", "--chapters", chapters,
           joined]
    if sound:
        if language and language not in ("und", "unknown"):
            cmd += ["--language", "0:%s" % language]
        cmd += [sound]
    return cmd + ["--language", "0:eng", "--track-name", "0:Debug labels",
                  "--default-track-flag", "0:yes", labels]


# ---- is the finished reel one unbroken film? ----------------------------------------------------

STAMP_SLACK_S = 0.0015    # a container stamps whole milliseconds
SOUND_HOLE_S = 0.002
SOUND_END_S = 0.08        # one E-AC3 block (32 ms) and the encoder's lead-in, with room


def picture_verdict(times, rate):
    """PURE. None when every frame follows the one before by one frame's time, else where the
    picture stalls or jumps. `times` are the reel's frame times in order."""
    num, den = _rate(rate)
    step = den / float(num)
    for n in range(1, len(times)):
        d = times[n] - times[n - 1]
        if abs(d - step) > STAMP_SLACK_S:
            return "the reel's picture %s %.0f ms at frame %d (%s in)" % (
                "stalls for" if d > step else "jumps back", abs(d - step) * 1000.0, n,
                clock(times[n]))
    if len(times) > 1 and abs((times[-1] - times[0]) - (len(times) - 1) * step) > 2 * STAMP_SLACK_S:
        return "the reel's picture runs %.3f s for %d frames, not %.3f s" % (
            times[-1] - times[0], len(times), (len(times) - 1) * step)
    return None


def build_sound_times_command(path, ffprobe=None):
    """PURE. Every sound packet's time stamp and length, as whole ticks plus the tick length."""
    return [ffprobe or FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
            "stream=time_base:packet=pts,duration", "-of", "json", path]


def sound_spans(doc):
    """PURE. [(start, end)] of each sound packet in seconds, in order, from ffprobe's answer."""
    from fractions import Fraction
    tb = Fraction(((doc.get("streams") or [{}])[0].get("time_base") or "1/1000").replace(":", "/"))
    rows = []
    for p in doc.get("packets") or []:
        try:
            rows.append((int(p["pts"]), int(p.get("duration") or 0)))
        except (KeyError, TypeError, ValueError):
            continue
    return [(float(a * tb), float((a + d) * tb)) for a, d in sorted(rows)]


def sound_verdict(spans, picture_end):
    """PURE. None when the sound is one unbroken track as long as the picture, else why not.
    A hole is what the second reel had at every join: a player plays straight through it and
    the sound runs ahead of the picture from there on."""
    if not spans:
        return "the reel's sound cannot be read"
    for (_a, b), (a2, _b2) in zip(spans, spans[1:]):
        if abs(a2 - b) > SOUND_HOLE_S:
            return "the reel's sound %s %.0f ms at %s" % (
                "has a hole of" if a2 > b else "doubles back", abs(a2 - b) * 1000.0, clock(a2))
    if abs(spans[-1][1] - picture_end) > SOUND_END_S:
        return "the reel's sound ends at %.3f s and its picture at %.3f s" % (
            spans[-1][1], picture_end)
    return None


def colour_verdict(pq, stream):
    """PURE. None when the reel's picture says what the edition's is, else why not. An HDR
    reel with no transfer tag plays as SDR: every count right and the file still wrong."""
    if not pq:
        return None
    got = (stream or {}).get("color_transfer"), (stream or {}).get("color_primaries")
    if got != ("smpte2084", "bt2020"):
        return "the reel's picture is not marked HDR (transfer %s, primaries %s)" % got
    return None


def build_times_command(path, ffprobe=None):
    """PURE. Every picture packet's time stamp, as whole ticks plus the tick length."""
    return [ffprobe or FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
            "stream=time_base:packet=pts", "-of", "json", path]


def frame_times(doc):
    """PURE. The reel's frame times in seconds, in display order, from ffprobe's answer."""
    from fractions import Fraction
    tb = Fraction(((doc.get("streams") or [{}])[0].get("time_base") or "1/1000").replace(":", "/"))
    ticks = sorted(int(p["pts"]) for p in doc.get("packets") or [] if p.get("pts") is not None)
    return [float(t * tb) for t in ticks]


def _probe(path, entries, stream=None):
    cmd = [FFPROBE, "-v", "error"]
    if stream:
        cmd += ["-select_streams", stream]
    cmd += ["-show_entries", entries, "-of", "json", path]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout or "{}")


def _run_json(cmd, timeout=600):
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
                      or "{}")


def make_cards(plan, rate, size, transfer, work, say=print):
    """[{"path", "frames"}] for each clip: its card as one raw 10-bit frame on disk. The text is
    drawn by the caption worker and laid in at caption brightness; a card that cannot be drawn
    is plain black (it still marks the jump) and the reason is said once."""
    import deps  # noqa: F401 — numpy, from the engine's own site-packages
    import framepipe
    import pass2
    lines = [card_lines(i, plan, rate) for i in range(len(plan))]
    texts = dict(("t%05d" % k, t) for k, t in enumerate(sorted(set(t for ls in lines for t in ls))))
    drawn, why = pass2.draw_captions(texts, (size[0], size[1], 0, 0), os.path.join(work, "cards"),
                                     size=max(18, int(round(size[1] * CARD_FONT))))
    if why:
        say("  cards: %s" % why)
    level = framepipe.text_level(transfer)
    sizes = dict((t, (v[0], v[1], v[3])) for t, v in drawn.items())
    out = []
    for i, (c, ls) in enumerate(zip(plan, lines), 1):
        path = os.path.join(work, "card%03d.yuv" % i)
        placed = [(drawn[t][0], drawn[t][1], drawn[t][2], x, y)
                  for t, x, y in card_layout(ls, sizes, size)]
        with open(path + ".part", "wb") as f:
            f.write(framepipe.compose(size[0], size[1], placed, level))
        os.replace(path + ".part", path)
        out.append({"path": path, "frames": card_frames(c, rate)})
    return out


def build(map_path, edition, out, work=None, encoder=None, say=print):
    """Encode the reel. Returns (ok, why). Writes `out` only when every clip encoded and every
    part holds exactly the frames planned for it."""
    with open(map_path) as f:
        sm = json.load(f)
    rate = sm["media"]["rate"]
    plan = clips(sm.get("moments"), rate, sm["media"].get("total_frames"))
    if not plan:
        return False, "this map has no black screen and no muted word: there is nothing to show"
    v = (_probe(edition, "stream=color_transfer,width,height", "v:0").get("streams") or [{}])[0]
    pq = v.get("color_transfer") == "smpte2084"
    size = reel_size(v.get("width"), v.get("height"))
    a = (_probe(edition, "stream=channels,channel_layout,sample_rate:stream_tags=language",
                "a:0").get("streams") or [None])[0]
    language = ((a or {}).get("tags") or {}).get("language")
    sound = ({"layout": sound_layout(a.get("channels"), a.get("channel_layout")),
              "rate": int(a.get("sample_rate") or 48000)} if a else None)
    encoder = encoder or ("hevc_videotoolbox" if sys.platform == "darwin" else "libx265")
    work = work or tempfile.mkdtemp(prefix="debugreel-")
    os.makedirs(work, exist_ok=True)
    say("debug reel: %s" % summary(plan, rate))
    cards = make_cards(plan, rate, size, v.get("color_transfer"), work, say)
    import pass2
    import render
    num, den = _rate(rate)
    parts, sounds, counts = [], [], []
    for i, (c, card) in enumerate(zip(plan, cards), 1):
        part = os.path.join(work, "clip%03d.hevc" % i)
        wav = os.path.join(work, "clip%03d.wav" % i) if sound else None
        frames = c["end_frame"] - c["start_frame"]
        want = card["frames"] + frames
        r = subprocess.run(build_clip_command(edition, c, rate, part, encoder, pq, size=size,
                                              card=card, sound=sound, sound_out=wav),
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(part):
            return False, "clip %d did not encode: %s" % (i, (r.stderr or "").strip()[-300:])
        got = render.hevc_frame_count(part)
        if got != want:
            return False, "clip %d holds %d frames, not the %d planned" % (i, got, want)
        if sound:
            st = (_probe(wav, "stream=duration_ts", "a:0").get("streams") or [{}])[0]
            need = part_samples(frames, card["frames"], sound, rate)
            if st.get("duration_ts") != need:
                return False, ("clip %d's sound is %s samples, not the %d its picture lasts"
                               % (i, st.get("duration_ts"), need))
            sounds.append(wav)
        parts.append(part)
        counts.append((card["frames"], frames))
        say("  %d/%d  %s" % (i, len(plan), chapter_name(c, rate)))
    picture = pass2.concat_segments(parts, os.path.join(work, "picture.hevc"))
    joined = os.path.join(work, "joined.mkv")
    r = subprocess.run(build_join_command(picture, joined, rate), capture_output=True, text=True)
    # mkvmerge exits 1 on a warning and still writes the file; 2 is a failure.
    if r.returncode not in (0, 1) or not os.path.isfile(joined):
        return False, "the clips did not join: %s" % ((r.stdout or r.stderr or "").strip()[-300:])
    times = frame_times(_run_json(build_times_command(joined)))
    where = marks(counts, times)
    if where is None:
        return False, "the joined reel does not hold the frames its clips do"
    bad = picture_verdict(times, rate) or colour_verdict(
        pq, (_probe(joined, "stream=color_transfer,color_primaries", "v:0").get("streams")
             or [{}])[0])
    if bad:
        return False, bad
    track = None
    if sound:
        listing, track = os.path.join(work, "sound.txt"), os.path.join(work, "sound.eac3")
        with open(listing, "w") as f:
            f.write(sound_list_text(sounds))
        r = subprocess.run(build_sound_command(listing, track), capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(track):
            return False, "the reel's sound did not encode: %s" % (r.stderr or "").strip()[-300:]
    ch, srt = os.path.join(work, "chapters.txt"), os.path.join(work, "labels.srt")
    with open(ch, "w") as f:
        f.write(chapters_text(plan, where, rate))
    with open(srt, "w") as f:
        f.write(srt_text(plan, where, rate))
    r = subprocess.run(build_finish_command(joined, ch, srt, out + ".part", sound=track,
                                            language=language),
                       capture_output=True, text=True)
    if r.returncode not in (0, 1) or not os.path.isfile(out + ".part"):
        return False, "the reel was not finished: %s" % ((r.stdout or r.stderr or "").strip()[-300:])
    # THE FINISHED FILE is what is checked, both tracks: every count above was right on the
    # reel whose sound ran ahead of its picture.
    done = frame_times(_run_json(build_times_command(out + ".part")))
    bad = (None if len(done) == len(times) else "the finished reel lost frames") \
        or picture_verdict(done, rate)
    if not bad and sound:
        bad = sound_verdict(sound_spans(_run_json(build_sound_times_command(out + ".part"))),
                            done[-1] + den / float(num))
    if bad:
        try:
            os.unlink(out + ".part")
        except OSError:
            pass
        return False, bad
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
