#!/usr/bin/python3
"""Checking an edition: the whole film against its source.

NOT A FEATURE, and nothing in the app or the pipeline calls it (user, 2026-12-27, of the debug
reel: "this isn't a feature, it's just for me and you to bug test expurgate"). It is the check
that found what the counts and the gates could not: run by hand on Drive on 2026-12-28 it
showed 479 of 480 frames right and one, the frame after a black screen, to be the hidden
shot's last frame (a decode that repeated a frame; "Never let ffmpeg keep a clock on a decode
that is counted in frames"). Until then it lived in a scratch folder. `edgeqc` now holds every
render to the frames beside each black screen; this still reads everywhere else, and after a
change to how the picture is made it is run on a whole edition before that change is called
good.

    /usr/bin/python3 editioncheck.py --map <map.json> --source <source.mkv> \\
        --edition <edition.mkv> [--quick]

Both files are LOCAL copies (never a path on the NAS: a decode over SMB is hours). An edition
leaves the engine's disk once it is uploaded, so link or copy it and its source first.

PICTURE. One frame at a time, small and grey, from each file, by frame number (edgeqc's own
reader). A frame outside every black range must be the source's own frame: identical where
the stretch was copied, very close where it was encoded again. A frame inside one must be
dark (black with white writing on it). Looked at: sixteen frames round every black range,
from two seconds before it to two seconds after, and 160 spread through the film (40 with
--quick). A box over a written word is looked at like a black range, against the film's own
frame with the box on it, and then every frame that has one is read (boxqc).

SOUND. The middle of every mute, on every speaker of the edition's first sound track, by its
loudest sample: a second pair of ears beside `muteqc`, which listens to the speakers a mute
was meant for.

TEXT. Every line of the edition's own subtitles and every chapter's name (`texts`): in the words
of its level, on no black screen, and each track marked as planned.

MEASURED 2026-12-28 on the Ally, Pulp Fiction (46 black ranges, 421 mutes): 896 frames in 32
minutes; 174 identical, 505 encoded again and matching, 217 black, none wrong; the loudest
sample inside any mute -102.2 dB. A frame encoded again sits 0.1 to 0.3 from its source at
this size, a leaked one 40.

The planning and the judging are PURE; the reads at the bottom are the only part that runs
anything."""
import argparse
import array
import math
import subprocess
import sys
import time

import boxqc
import edgeqc
import soundfill
import timing
import versions
import voices

FFMPEG = versions.FFMPEG
W, H = edgeqc.W, edgeqc.H

# Frames looked at round a black range, counted from its first frame and from its end (the
# first frame after it). Two seconds either side: a copy that began a keyframe early showed a
# second of the hidden scene AFTER its black screen (2026-12-27).
AROUND_START = (-48, -24, -2, -1, 0, 1)
AROUND_END = (-1, 0, 1, 2, 5, 12, 23, 24, 48)
SPREAD = 160
SPREAD_QUICK = 40

CLOSE = 1.5             # mean difference a re-encode stays far inside (0.1 to 0.3 measured)
DARK = 40               # a black screen's own pixels, with room for a 10-bit black read small
MOSTLY_DARK = 0.80      # and its writing: three lines and two of captions left 86% dark

SILENT_DB = -60.0
FLOOR_DB = -200.0
PAD_S = 0.12            # inside each end of a mute: a ramp is not a leak
TIMEOUT = 180

# What is wrong is said the moment it is found, and how things stand after every fifty: a whole edition takes
# a quarter of an hour and may be ended for a film (2026-12-29: one was, and had said nothing of what it saw).
EVERY = 50
NAMED = 25              # so many of a kind one by one; a film that is wrong everywhere is told by its count


def covered(n, spans):
    """PURE. Whether frame `n` is inside a black range (half-open [start, end))."""
    return any(int(a) <= n < int(b) for a, b in spans or [])


def points(spans, total, quick=False):
    """PURE. The frames to look at, in film order: round every black range, its middle, and
    evenly through the film."""
    total = int(total or 0)
    if total <= 0:
        return []
    out = set()
    for a, b in spans or []:
        a, b = int(a), int(b)
        out.update(a + d for d in AROUND_START)
        out.update(b + d for d in AROUND_END)
        out.add((a + b) // 2)
    step = max(1, total // (SPREAD_QUICK if quick else SPREAD))
    out.update(range(step // 2, total, step))
    return sorted(n for n in out if 0 <= n < total)


def judge(n, spans, edition, source):
    """PURE. (kind, why) for frame `n`: "same", "close" or "black" with nothing to say, or
    "wrong" with the reason. `source` is not needed for a frame inside a black range."""
    if not edition:
        return "wrong", "the edition's frame could not be read"
    if covered(n, spans):
        e = bytearray(edition)
        dark = sum(1 for v in e if v < DARK) / float(len(e))
        if dark < MOSTLY_DARK:
            return "wrong", ("inside a black range but only %d%% of it is dark"
                             % int(round(100 * dark)))
        return "black", ""
    if not source:
        return "wrong", "the source's frame could not be read"
    d = edgeqc.difference(edition, source)
    if d is None:
        return "wrong", "the two frames are not the same size"
    if d == 0:
        return "same", ""
    if d < CLOSE:
        return "close", ""
    why = "differs from the source's frame by %.1f" % d
    if spans:
        a, b = min(spans, key=lambda s: min(abs(n - int(s[0])), abs(n - int(s[1]))))
        why += " (nearest black range %d-%d)" % (int(a), int(b))
    return "wrong", why


def clock(n, rate):
    s = int(timing.frames_to_seconds(int(n), rate) or 0)
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def window(start, end, pad=PAD_S):
    """PURE. The stretch of a mute that is listened to: its middle, a ramp's length in from
    each end, a quarter of it at most. None for a mute with no length."""
    start, end = float(start), float(end)
    if end <= start:
        return None
    p = min(pad, (end - start) / 4.0)
    return round(start + p, 3), round(end - p, 3)


def build_listen_command(ffmpeg, path, start, end):
    """PURE. Every speaker of the first sound track between two times, as 32-bit floats."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-ss", "%.3f" % start,
            "-t", "%.3f" % (end - start), "-i", path, "-map", "0:a:0", "-vn", "-sn",
            "-acodec", "pcm_f32le", "-f", "f32le", "-"]


def peak_db(raw):
    """PURE. The loudest sample in a run of 32-bit floats, in dB; None when there is none."""
    raw = raw or b""
    samples = array.array("f")
    samples.frombytes(raw[:len(raw) - len(raw) % samples.itemsize])
    if sys.byteorder != "little":
        samples.byteswap()
    if not len(samples):
        return None
    peak = max(max(samples), -min(samples))
    return FLOOR_DB if not peak > 0 else max(FLOOR_DB, 20 * math.log10(peak))


def _read(path, n, rate, ffmpeg):
    got = edgeqc._read(path, n, 1, rate, ffmpeg, TIMEOUT)
    return got[0] if got else None


def _listen(path, start, end, ffmpeg):
    try:
        r = subprocess.run(build_listen_command(ffmpeg, path, start, end),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return peak_db(r.stdout)


def _count(n, noun):
    return "%d %s%s" % (n, noun, "" if n == 1 else "s")


def filled_spans(fills, word_spans):
    """PURE. (set of indexes of word spans that carry a fill, error). `fills` is the film's
    fill record (soundfill.load of the render's fill/fill.json), one row a word span."""
    rows = (fills or {}).get("gaps") or []
    if not fills:
        return set(), None
    if len(rows) != len(word_spans or []) or any(
            abs(float(g["span"][0]) - a) > 1e-6 or abs(float(g["span"][1]) - b) > 1e-6
            for g, (a, b) in zip(rows, word_spans or [])):
        return set(), "the fill record is not this edition's"
    return set(i for i, g in enumerate(rows) if g.get("filled")), None


def check(source, edition, spans, word_spans, full_spans, rate, total, quick=False,
          ffmpeg=FFMPEG, read=None, listen=None, say=print, fills=None, proof=None, boxes=None, size=None):
    """(ok, report). `spans` are the black ranges in frames (pass2.mask_spans), `word_spans`
    and `full_spans` the mutes in seconds (pass2.mute_spans). `read(path, n)` and
    `listen(path, start, end)` are injectable.

    `fills` is the film's fill record when its muted words were filled (soundfill; `--fill`).
    A filled word is not silent, so it is not listened to for silence: it is held to the
    mute gate's own question of it (`proof`, muteqc.fill_proof), all of them, quick or not.
    So is a scene that was given its own background back, and a generated voice in either; what
    of a mute has none of these is still listened to for silence (soundfill.left_silent).

    `boxes` is {frame: [(x0, y0, x1, y1)]} of a film `size` large (pass2.boxes_by_frame)."""
    read = read or (lambda path, n: _read(path, n, rate, ffmpeg))
    listen = listen or (lambda path, a, b: _listen(path, a, b, ffmpeg))
    # A word that is said in its mute may have made it longer (voices.widened): the record says which.
    word_spans = voices.made_with(word_spans or [], fills)
    carrying, fill_error = filled_spans(fills, word_spans)
    spans = [(int(a), int(b)) for a, b in spans or []]
    todo = points(spans + boxqc.runs(boxes, spans), total, quick)
    say("black ranges: %d (%d frames) | frames to compare: %d"
        % (len(spans), sum(b - a for a, b in spans), len(todo)))
    rep = {"same": 0, "close": 0, "black": 0, "wrong": [], "loud": [], "unheard": 0}
    t0 = time.time()

    def found(kind, line):
        rep[kind].append(line)
        if len(rep[kind]) <= NAMED:
            say("   " + line)
    for i, n in enumerate(todo):
        e = read(edition, n)
        s = None if (not e or covered(n, spans)) else read(source, n)
        if s and n in (boxes or {}):
            s = boxqc.expected(s, (W, H), boxes[n], size)
        kind, why = judge(n, spans, e, s)
        if kind == "wrong":
            found("wrong", "frame %d (%s): %s" % (n, clock(n, rate), why))
        else:
            rep[kind] += 1
        if (i + 1) % EVERY == 0:
            say("  ...%d of %d, %.0fs: %d identical, %d matching, %d black, %d wrong"
                % (i + 1, len(todo), time.time() - t0, rep["same"], rep["close"], rep["black"], len(rep["wrong"])))
    rep["picture"] = ("PICTURE: %d identical to the source, %d re-encoded and matching, %d "
                      "black as planned, %d WRONG (%.0fs)"
                      % (rep["same"], rep["close"], rep["black"], len(rep["wrong"]),
                         time.time() - t0))
    say(rep["picture"])

    left = (lambda s: soundfill.left_silent(fills, s)) if fills and not fill_error else (lambda s: s or [])
    mutes = [("word", a, b) for a, b in left([s for i, s in enumerate(word_spans or []) if i not in carrying])] + \
            [("scene", a, b) for a, b in left(full_spans)]
    if quick:
        mutes = mutes[::4]
    worst = None
    if fill_error:
        found("loud", fill_error)
    for i, (kind, a, b) in enumerate(mutes):
        if i and i % EVERY == 0:
            say("  ...%d of %d mutes: %d too loud" % (i, len(mutes), len(rep["loud"])))
        win = window(a, b)
        db = listen(edition, win[0], win[1]) if win else None
        if db is None:
            rep["unheard"] += 1
            continue
        worst = db if worst is None else max(worst, db)
        if db > SILENT_DB:
            found("loud", "%s mute %.2f-%.2f s: %.1f dB inside" % (kind, a, b, db))
    rep["word_mutes"] = sum(1 for m in mutes if m[0] == "word")
    rep["scene_mutes"] = sum(1 for m in mutes if m[0] == "scene")
    rep["filled"], held = len(carrying), ""
    louder = len(rep["loud"])
    scenes = soundfill.scene_summary(fills, soundfill.SEX + soundfill.VIOLENT)["kept"] if fills else 0
    if carrying or (not fill_error and soundfill.anything(fills)):
        if proof is None:
            import muteqc
            proof = lambda path, rec: muteqc.fill_proof(path, rec, ffmpeg=ffmpeg)  # noqa: E731
        heard, err = proof(edition, fills)
        if err:
            found("loud", "the filled words could not be checked: %s" % err)
        else:
            for b in heard.get("bad") or []:
                found("loud", "%s at %.2f s %s" % (
                    "filled word" if b.get("scene") is None else "scene's background", b["at"], b["why"]))
            held = ("; %s held to its fill: %s wrong, %.1f dB clear of the fill at worst, the "
                    "film's own sound under %.1f dB"
                    % (_count(len(carrying), "filled word") + (
                        " and %s with a background" % _count(scenes, "scene") if scenes else ""),
                       heard.get("bad_count") or 0,
                       heard.get("worst_residual_db") or 0.0, heard.get("worst_leak_db") or 0.0))
    rep["sound"] = ("SOUND: %s and %s listened to on every speaker; loudest inside any of "
                    "them %s; %d louder than %d dB%s%s"
                    % (_count(rep["word_mutes"], "word mute"),
                       _count(rep["scene_mutes"], "scene mute"),
                       "nothing" if worst is None else "%.1f dB" % worst, louder,
                       SILENT_DB,
                       "; %d could not be listened to" % rep["unheard"] if rep["unheard"]
                       else "", held))
    say(rep["sound"])
    return not (rep["wrong"] or rep["loud"] or rep["unheard"]), rep


def from_map(map_path):
    """What an edition made from this map must be: (spans, word_spans, full_spans, rate,
    total), or None and the reason."""
    import pass2
    import segmap
    sm, why = segmap.load(map_path)
    if not sm:
        return None, why
    rate = sm["media"]["rate"]
    stride = int((sm.get("extraction") or {}).get("stride") or 1)
    spans = pass2.mask_spans(pass2.build_tracks(sm, stride))
    return (spans, pass2.mute_spans(pass2.word_mutes(sm), rate),
            pass2.mute_spans(pass2.full_mute_moments(sm), rate), rate,
            int(sm["media"]["total_frames"])), ""


def boxes_from(map_path):
    """({frame: its boxes}, the film's size) of the words that are under a box in an edition made from this map."""
    import pass2
    import segmap
    sm, _why = segmap.load(map_path)
    return pass2.boxes_by_frame(sm), (int(sm["media"].get("width") or 0), int(sm["media"].get("height") or 0))


def texts(map_path, edition, spans, say=print):
    """Is every line of the edition's own subtitles, and every chapter's name, as its level has it, off
    the black screens, and marked as planned (texttracks.check)? An edition without any is right."""
    import lexicon
    import segmap
    import texttracks
    sm, _why = segmap.load(map_path)
    try:
        wrong, n = texttracks.check(edition, sm, sm["media"]["rate"], spans, lexicon.load(voices.LEXICON)[0], FFMPEG, versions.FFPROBE)
    except (OSError, ValueError) as e:
        wrong, n = ["the edition's subtitles could not be read: %s" % e], {"tracks": 0, "lines": 0, "chapters": 0}
    say("TEXT: %s with %s, %s; %d wrong" % (_count(n["tracks"], "subtitle track"), _count(n["lines"], "line"),
                                            _count(n["chapters"], "chapter"), len(wrong)))
    for line in wrong[:20]:
        say("   " + line)
    return not wrong


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare a finished edition with its source.")
    ap.add_argument("--map", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--edition", required=True)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--fill", help="the render's fill/fill.json, when its muted words were "
                                   "filled (its fills.f32 and taken.f32 must still be there)")
    a = ap.parse_args(argv)
    plan, why = from_map(a.map)
    if not plan:
        print("edition check failed: %s" % why)
        return 1
    fills = None
    if a.fill:
        fills = soundfill.load(a.fill)
        if fills is None:
            print("edition check failed: no fill record this version reads at %s" % a.fill)
            return 1

    def say(line):
        print(line, flush=True)
    boxes, size = boxes_from(a.map)
    ok, _rep = check(a.source, a.edition, *plan, quick=a.quick, say=say, fills=fills, boxes=boxes, size=size)
    if boxes:
        covered_up, rep = boxqc.check(a.edition, a.source, boxes, plan[0], plan[3], size, plan[4])
        say("BOX: %s" % (rep.get("verdict") or rep.get("error")))
        ok = covered_up and ok
    ok = texts(a.map, a.edition, plan[0], say=say) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
