"""THE FILL: what a muted word leaves is filled with the film's own background, and the
finished edition is held to that fill.

WHY (decided 2026-12-27, of muting every speaker: the gap is filled in from the sound round it,
and nothing that plays at the time of the swear word is ever used). A muted word was plain
silence on every speaker, so the room, the traffic and the score dropped out with it for a
second. Now the gap carries a steady texture with the colour of the film's background just
before the word, turning into its colour just after (worker/lib/fillcore.py). The word is as
gone as it was.

HOW THE RULE IS KEPT: BY WHAT EACH PART IS GIVEN.
  1. ffmpeg decodes the sound track THROUGH THE MUTES into a file of samples
     (build_decode_command). The same gates the plain edition is made with, so every muted
     word and every muted scene is exact silence in that file.
  2. The fill worker (worker/lib/run_fill.py) is given that file and nothing else. It never
     opens the film, so the time of a muted word is silence in the only sound it can read.
     It writes each fill into the silence it finds and nowhere else, and keeps a copy.
  3. ffmpeg encodes the file (build_encode_command). MEASURED 2026-12-28 on ffmpeg 8.1.4
     (the Mac) and 9.0.2 (the Ally): with no fill written, this track is BYTE FOR BYTE the
     track the plain command makes.

A SCENE KEEPS ITS OWN BACKGROUND (decided 2026-12-28: the people go, the rest stays). Until then every
scene whose sound goes was plain silence. For the scenes pass2.remade_scenes names, and for
those alone, the same decode writes a third file: the film's own sound of the scene and three
seconds either side, THROUGH THE WORD MUTES, so a swear word said in it is silence there too.
The worker takes the people out (worker/lib/scenebed.py) and writes what is left into the
scene's silence; what it cannot clear, and a scene it cannot make, has room tone like any
other mute. A scene that is made and cannot be proven is silent, and a word that overlaps a
scene is left to the scene (askable).

A VERY VIOLENT SCENE IS MADE MILDER the same way (decided 2026-12-28: the same mood, less violence;
worker/lib/softscene.py).
Most of them PLAY today. Such a scene ("on") is silent only in the worker's file: what need not
change comes back to the sample, and so does all of it when it cannot be made (without_sound).

AND THE GENERATED VOICES ARE SAID INTO THE RESULT (say), after the worker, with no model: a
line that is spoken is no longer printed, so it is heard whatever else could not be made.

NEVER A GATE, EVER A FALLBACK. No model on this machine, a track that is not 48 kHz, a
decode or a worker that fails: the edition is made with the plain mutes, exactly as before,
and the report says why. A gap the worker can make nothing better for gets room tone
(worker/lib/roomtone.py). And a fill is PROVEN
on the encoded track, while the plain one can still be made instead (track's `prove`, the
mute gate's own question): a gap whose fill cannot be proven there goes back to silence by
itself and the rest keep theirs. So the gate on the finished film, an hour's picture
behind it, is never where an honest fill is first found out.

AND THE MUTE GATE STILL LISTENS (muteqc.check, `fills`). A filled gap is not silent, so it
is held to something stricter than a level: the edition's own sound there must BE the fill
that was kept, and whatever is not the fill must hold none of the film's sound from that
time. The film's sound from that time is kept for this one comparison (`taken`, cut by the
same decode that made the samples, so the two line up to the sample); the engine reads it,
the worker is never given it. A scene's new sound is held to the same two questions a
second at a time: it must BE the sound that was kept, and what is not may hold none of what
was TAKEN OUT of the scene (the film's own sound less the new one). MEASURED 2026-12-28 on Drive's muted words through the real
codec (70 gaps): an honest fill comes back 41 dB clear of itself (worst 29) and what is left
has 0.0004 of the film's sound at most; the word put back 30 dB down reads 0.0316, eighty
times that.
"""

import hashlib
import json
import os
import subprocess

import cancel
import card
import channels
import describe
import ffexpr
import models
import procs
import versions
import worker

# Bumped when the fill would come out as different samples for the same film: the worker's
# numbers (fillcore, scenebed), how the model is asked (separator), or which mutes are filled.
# 2: a sex scene keeps its background (2026-12-28).
# 3: a very violent scene has milder sounds (2026-12-28).
# 4: no mute is left silent: room tone where nothing better can be made (2026-12-28).
# 5: a scene's plot sounds are kept or made, and a whole line can be said again (2026-12-28).
# 6: the room the model takes away with the people is put back, a beating is a few soft blows,
#    and a gun or glass is told only where one is surely heard (2026-12-28).
# 7: an animal the film does not have is the last of a voice and goes, and VidAngel's own words
#    say whether a gun is fired (2026-12-29).
# 8: a made scene is listened to from four beginnings a second, not one, and a word's fill has at
#    least the film's own room where nobody pauses beside it (2026-12-29).
# 9: what is left over after a scene's last whole second goes by its last window, and what is
#    heard only once a leftover is out is acted on (2026-12-29).
# 10: a mute whose sound the gate refuses is made softer round a line said in it too, instead of
#    dead silence before and after the line; and where a hit or a cry is taken out of a very violent
#    scene the film's room goes on in every speaker (2026-12-29).
# 11: every violent scene behind a black screen has milder sounds, whatever its heading and the film's rating, and
#    where no shot may be heard another sound stands for it (2026-12-29).
# 12: a shot the splitter took for a voice goes too, a short fill beside an engine joins up with it, and where no shot
#    may be heard each single second is listened to as well; and what is taken out beside a muted word stays out up to
#    the word (2026-12-29).
FILL_REV = 12

MODEL_DIR = os.path.expanduser("~/discretion/worker/separator")
# What a very violent scene's new sound is made with (worker/lib/softscene.py): the film-sound
# splitter, and the soft sounds that stand in for shots and blows.
SPLITTER_DIR = os.path.expanduser("~/discretion/worker/splitter")
SOUNDS_DIR = os.path.expanduser("~/discretion/worker/lib/softsounds")
SOUNDS_FILE = "SOUNDS.json"
SPLITTER_HINT = "cd ~/discretion/worker/lib && ../.venv/bin/python fetch_splitter.py"
FETCH_HINT = "cd ~/discretion/worker/lib && ../.venv/bin/python fetch_separator.py"

# The fill's numbers are for this rate (fillcore's frames), and it is what a film's track is.
RATE = 48000
FRAME = channels.GATE_FRAME_SAMPLES
# How far from where it was asked for a mute may begin or end, in samples: the gate is
# switched on whole 5 ms frames (channels.REGROUP; MEASURED: 240 samples late at most, on
# both machines' ffmpeg), and this is four of them. Handed to the worker; it has no number of
# its own. Under muteqc's guards (50 ms and 30 ms), so a fill always covers what is listened
# to (test_soundfill holds the two together).
SLACK = 960
# The shipped track comes back from its decoder a fixed 256 samples late (MEASURED, every
# gap, both machines). The gate looks this far either way for where a fill sits.
LAG_REACH = 2400

# What ffmpeg's E-AC3 encoder takes as it is (`ffmpeg -h encoder=eac3`, 8.1.4 and 9.0.2).
ENCODER_LAYOUTS = ("mono", "stereo", "3.0(back)", "3.0", "quad(side)", "quad", "4.0",
                   "5.0(side)", "5.0", "2.1", "3.1", "4.1", "5.1(side)", "5.1")

# THE GATE'S TWO NUMBERS, both from the measurement above.
# What is in a filled gap besides its fill, against the fill: the codec's own error and no
# more. An honest fill's worst was -28.8 dB; a gap holding something else as loud reads 0.
# This is the check that the fill is WHERE the mute is; the word itself is the next number's.
RESIDUAL_DB = -20.0
# And how loud the film's own sound from that time may be in it: a mute's own limit
# (muteqc.SILENT_DB, passed in). A filled gap is held to the same number a silent one is,
# for the one thing the gate exists to keep out.
# Which of the two a refusal names: the film's own sound, when it is this much of what is
# in the gap besides the fill. Other sound lines up with the film's by chance a little
# (MEASURED: 0.3 to 2% against a low rumble), the word put back is nearly all of it.
OF_FILM = 0.25

FILE_NAME = "fill.json"
DIR_NAME = "fill"
PCM_NAME = "audio.gated.f32"
# How often the track is encoded again: what could not be proven is made softer, then put back
# to silence. One is the rule; the last is for a neighbour the change before it disturbed.
PROOF_ROUNDS = 4
# Everything this module leaves in a film's render folder (the 8 GB of samples is gone the
# moment its track is encoded). `taken` is the film's own sound in its muted words, kept for
# the mute gate alone: it leaves with the edition (runners.render_leftovers).
WORK_FILES = ("taken.f32", "fills.f32", FILE_NAME, "spec.json", "said.json", "heard.f32",
              "scenes.f32", "lifted.f32")
# The film's own voice of each sentence a new word stands in, and the file the two make together
# beside the dry voices (keep_sentences).
LIFTED, SENTENCES = "lifted.f32", "sentences"
# Where the worker keeps each finished word and scene for the run after a stop (worker/lib/kept.py).
KEPT = "kept"
UNPROVEN = "its fill could not be proven once encoded"
UNDER_SCENE = "under a muted scene"
SWITCHED_OFF = "the fill is switched off"
STAYS_SILENT = "a scene of a kind that stays silent"
SILENT_S = 0.25                # this much silence in a mute and it is not covered
# Film either side of a scene, for the model to go by: the worker's own number
# (scenebed.CONTEXT_S; test_scenesound holds the two together).
SCENE_CONTEXT_S = 3.0
# New sound is judged this much at a time. A moment of the film's sound put back into eight
# seconds of room would read as a tenth of itself.
JUDGED_S = 1.0
NOTHING_KEPT = "nothing of its background could be kept"
# The kinds of scene (pass2.remade_scenes).
SEX, VIOLENT = ("sex", "sex+violent", "other"), ("violent",)
# And one that is no scene: a line of one that plays, said again (line_scenes).
LINE = "line"


# --- the model ---------------------------------------------------------------------------

def model_ready(model_dir=MODEL_DIR):
    """(ok, why). Is the separation model's folder whole, each file at its manifest's size?
    Sizes only, like the describing model's: the checksums are fetch_separator's to prove."""
    doc = describe.manifest(model_dir)
    if doc is None:
        return False, "the separation model is not in %s (no %s): %s" % (
            model_dir, describe.MANIFEST, FETCH_HINT)
    missing = []
    for f in doc["files"]:
        try:
            if os.path.getsize(os.path.join(model_dir, f["name"])) != int(f["bytes"]):
                missing.append(f["name"])
        except (OSError, KeyError, TypeError, ValueError):
            missing.append(str((f or {}).get("name") if isinstance(f, dict) else f))
    if missing:
        return False, "the separation model in %s is not whole (%s): %s" % (
            model_dir, ", ".join(missing[:4]), FETCH_HINT)
    return True, ""


def listener_ready():
    """(path, why). The model that names sounds (CED, models.py), which every scene's new sound
    is heard by before it is kept. None and the reason without it: no scene is made then."""
    ok, why = models.verify("ced-base", deep=False)
    return (models.model_path("ced-base"), "") if ok else (None, "the sound listener is %s" % why)


def softener_ready(splitter_dir=SPLITTER_DIR, sounds_dir=SOUNDS_DIR):
    """(ok, why). Are the film-sound splitter and the soft sounds here? Without either a very
    violent scene keeps the sound it has."""
    doc = describe.manifest(splitter_dir)
    if doc is None or not all(_whole(splitter_dir, f) for f in doc["files"]):
        return False, "the film-sound splitter is not on this machine"
    if not os.path.isfile(os.path.join(sounds_dir, SOUNDS_FILE)):
        return False, "the soft sounds are not in %s" % sounds_dir
    return True, ""


def library(sounds_dir=None):
    """Which made sounds are here (worker/lib/softsounds: shots far off, a knock, a phone), as a short
    checksum of their list, or "". A scene without them only names what its new sound lost."""
    try:
        with open(os.path.join(sounds_dir or SOUNDS_DIR, SOUNDS_FILE), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:8]
    except OSError:
        return ""


def _whole(model_dir, row):
    try:
        return os.path.getsize(os.path.join(model_dir, row["name"])) == int(row["bytes"])
    except (OSError, KeyError, TypeError, ValueError):
        return False


def unmakeable(kind):
    """Why no scene of this kind can be given a sound on this machine, or ""."""
    listener, why = listener_ready()
    if not listener:
        return why
    return softener_ready()[1] if kind in VIOLENT else ""


def identity(model_dir=MODEL_DIR, listener=""):
    """What a fill depends on besides the film: which model, this module's revision, and who
    listens to a scene (None: nobody, so scenes stay silent; "" asks this machine), and
    whether very violent scenes are softened."""
    listener = listener_ready()[0] if listener == "" else listener
    who = "/" + os.path.splitext(os.path.basename(listener))[0] if listener else ""
    if listener and softener_ready()[0]:
        who += "/" + str((describe.manifest(SPLITTER_DIR) or {}).get("name"))
    if listener and library():
        who += "/" + library()
    return "%s/r%d%s" % (describe.model_name(describe.manifest(model_dir)), FILL_REV, who)


# --- where, in samples -------------------------------------------------------------------

def pcm_layout(layout, n_channels=None):
    """PURE. (layout, names) the samples are written in and the track ships in, or None for
    a track whose speakers cannot be named. A layout the encoder takes is kept; a wider one
    is folded to 5.1 the way ffmpeg folds it for the plain edition (MEASURED: 7.1 ships as
    5.1(side))."""
    names = channels.channel_names(layout, n_channels)
    if not names:
        return None
    if layout in ENCODER_LAYOUTS and layout in channels.LAYOUTS:
        return layout, tuple(names)
    if len(names) <= channels.MAX_ENCODER_CHANNELS:
        for known in ENCODER_LAYOUTS:
            if channels.LAYOUTS.get(known) == tuple(names):
                return known, tuple(names)
    target = "5.1(side)" if "SL" in names else "5.1"
    return target, channels.LAYOUTS[target]


def sample_spans(spans, rate=RATE):
    """PURE. [(lo, hi)] in samples for [(start_s, end_s)], one for one and in the same
    order (a span with no length keeps its place and has none)."""
    out = []
    for a, b in spans or []:
        lo = int(round(float(a) * rate))
        out.append((lo, max(lo, int(round(float(b) * rate)))))
    return out


def _without(span, holes):
    """PURE. What is left of (lo, hi) once every one of `holes` is taken out of it."""
    lo, hi = span
    out = []
    for a, b in sorted(holes):
        if b <= lo or a >= hi:
            continue
        if a > lo:
            out.append((lo, a))
        lo = max(lo, b)
    if hi > lo:
        out.append((lo, hi))
    return out


def silent_spans(full, scenes):
    """PURE. The muted scenes that stay silent: `full` (seconds) without what of it is made
    again, `scenes` ([(start_s, end_s, kind)])."""
    holes = [(s[0], s[1]) for s in scenes or []]
    return [p for f in full or [] for p in _without(f, holes)]


def line_scenes(lines, scenes, full):
    """PURE. [(start_s, end_s, LINE)]: where a line is said again in a scene that plays and is not
    made again itself, so that the film's own can be taken out for it. One that is only half in
    a made or a muted scene has no stretch: nothing could be said of all of it."""
    taken = [tuple(s[:2]) for s in list(scenes or []) + list(full or [])]
    out = []
    for lo, hi in sorted((a / float(RATE), b / float(RATE)) for a, b in
                         [_over(l) for l in lines if l.get("replaces")]):
        if any(lo < b and a < hi for a, b in taken):
            continue
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(hi, out[-1][1]), LINE)
        else:
            out.append((lo, hi, LINE))
    return out


def sentence_spans(lines):
    """PURE. [(lo, hi)]: each sentence a new word stands in ("around"), once, in samples."""
    return sorted(set((int(l["around"][0]), int(l["around"][1])) for l in lines if l.get("around")
                      and 0 <= l["around"][0] < l["around"][1]))


def keep_sentences(rec, voices, lifted):
    """The whole sentence as it is heard, voice only, for each new word (docs/NEW-AUDIO.md: a later
    step that redraws a mouth listens to what comes before and after): sentences.f32 beside the
    dry voices, mono, one after another, and sentences.json, {"rate", "samples", "sentences":
    [{"lo", "hi", "offset", "lines": the new words' ids}]}. `lifted` is the film's own voice there
    (the worker's file), and the dry takes are added in their places. Without it there is no
    file: half a sentence would be taken for a whole one. A sentence none of whose new words is
    heard is left out. True when it was written."""
    import deps  # noqa: F401
    import numpy as np
    base = os.path.join(os.path.dirname(voices["sound"]), SENTENCES)
    discard(base + ".json", base + ".f32")
    spans = sentence_spans(spoken_lines(voices))
    if not spans or not lifted or not os.path.exists(lifted):
        return False
    rows, at, taken, said = [], 0, 0, [l for l in rec.get("lines") or [] if not l["why"]]
    with open(base + ".f32.part", "wb") as out:
        for lo, hi in spans:
            y = np.array(_read(lifted, 1, taken, hi - lo)[:, 0], dtype=np.float64)
            taken += hi - lo
            mine = [l for l in said if l["lo"] < hi and lo < l["hi"]]
            if not mine:
                continue
            for l in mine:
                a, b = max(lo, l["lo"]), min(hi, l["hi"])
                y[a - lo:b - lo] += _read(voices["sound"], 1, l["offset"] + a - l["lo"], b - a)[:, 0]
            out.write(np.clip(y, -1.0, 1.0).astype("<f4").tobytes())
            rows.append({"lo": lo, "hi": hi, "offset": at, "lines": [l["id"] for l in mine]})
            at += hi - lo
    os.replace(base + ".f32.part", base + ".f32")
    with open(base + ".json.part", "w") as f:
        json.dump({"rate": RATE, "samples": at, "sentences": rows}, f)
    os.replace(base + ".json.part", base + ".json")
    return True


def played(scenes, full):
    """PURE. [bool], one a scene: does it play today (nothing of it is muted)?"""
    return [not any(lo < b and a < hi for a, b in full or []) for lo, hi in
            [s[:2] for s in scenes or []]]


def without_sound(rec):
    """PURE. [(a, b)] in samples: where a scene that plays was left silent with nothing to say
    why. Its sound is off in the file the worker is given, so what is neither new sound, nor
    the film's own given back, nor a hole the worker names, nor a muted word, is a loss."""
    known = _made(rec) + [tuple(p) for s in rec.get("scenes") or []
                          for p in list(s.get("back") or []) + list(s.get("holes") or [])]
    known += [(g["lo"] - SLACK, g["hi"] + SLACK) for g in rec.get("gaps") or []]
    return [(a, b) for s in rec.get("scenes") or [] if s.get("on")
            for a, b in _without((s["lo"], s["hi"]), known) if b - a > SLACK]


def left_silent(rec, full):
    """PURE. What of the muted scenes `full` (seconds) is still held to silence: all of it but
    the new sound a scene was given and the words filled inside it. What is left over at an
    edge because a mute lands a few milliseconds late (SLACK) is nothing to listen for."""
    rate = int((rec or {}).get("rate") or RATE)
    holes = _made(rec)
    out = []
    for f, (lo, hi) in zip(full or [], sample_spans(full, rate)):
        parts = _without((lo, hi), holes)
        if parts == [(lo, hi)]:
            out.append(f)
            continue
        out += [(a / float(rate), b / float(rate)) for a, b in parts if b - a > SLACK]
    return out


def frame_ranges(windows, frame=FRAME):
    """PURE. [(f0, f1)]: the whole frames of `frame` samples that cover every (lo, hi)
    window, merged and ascending. What a second output of a decode can be cut to, exactly:
    a frame has a number, a sample does not."""
    rows = sorted((max(0, int(lo)) // frame, -(-int(hi) // frame))
                  for lo, hi in windows or [] if hi > lo and hi > 0)
    out = []
    for f0, f1 in rows:
        if out and f0 <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], f1))
        else:
            out.append((f0, f1))
    return out


def offset_in(ranges, sample, frame=FRAME):
    """PURE. Where `sample` of the track sits in a file cut to `ranges`, or None when it was
    not kept."""
    at = 0
    for f0, f1 in ranges or []:
        if f0 * frame <= sample < f1 * frame:
            return at + sample - f0 * frame
        at += (f1 - f0) * frame
    return None


def kept_run(ranges, lo, hi, frame=FRAME):
    """PURE. (offset, n) of the samples [lo, hi) in a file cut to `ranges`, or None unless
    one range holds all of them."""
    for f0, f1 in ranges or []:
        if f0 * frame <= lo and hi <= f1 * frame:
            return offset_in(ranges, lo, frame), hi - lo
    return None


def leftovers(out_dir):
    """PURE. The fill's working files in a render folder."""
    return [os.path.join(out_dir, DIR_NAME, name) for name in WORK_FILES]


def askable(gaps, muted):
    """PURE. [bool], one a gap: may a fill be asked for it? Not for a gap with no length,
    and not for one that overlaps a span whose sound is off as a scene: the silence either
    side of that word is the scene's, and a fill would run on into it.

    WHY IT IS SAFE TO FILL THE REST: a fill never reaches more than SLACK outside its plan
    (the worker's silent_run), and the gate listens to a muted scene from 50 ms in to 30 ms
    short of its end (muteqc's guards, both more than SLACK). So a fill for a word that does
    not overlap a scene can never be heard where the scene is held to silence."""
    return [hi > lo and not any(lo < b and a < hi for a, b in muted or [])
            for lo, hi in gaps or []]


def wide(names):
    """PURE. The indexes of the speakers that carry the whole range. The encoder keeps only
    the bass of the LFE (MEASURED 2026-12-28: a full-range fill there came back 15 dB down),
    so whether a gap holds its fill is read off the others. The film's own sound is looked
    for on every speaker, the LFE included."""
    keep = [i for i, n in enumerate(names or []) if n != "LFE"]
    return keep or list(range(len(names or [])))


def _select(ranges):
    return ffexpr.any_of(["between(n,%d,%d)" % (f0, f1 - 1) for f0, f1 in ranges])


# --- the three commands ------------------------------------------------------------------

def build_decode_command(ffmpeg, src, audio_index, word_spans, full_spans, layout, pcm_path,
                         taken_path, ranges, silent=None, film_path=None, film_ranges=None, rate=RATE,
                         clock=None):
    """PURE. One decode, two files of 32-bit float samples in the shipping layout, on the
    picture's clock when `clock` says how (render.on_picture_clock, as the plain edition's is):
    `pcm_path`, the whole track through the mutes (the plain edition's own gates,
    channels.gate, after the same regrouping), and `taken_path`, the film's own sound in the
    frames `ranges` and nothing else, for the mute gate.

    Both come off ONE regrouped stream, so a sample's place in one is its place in the
    other. The layout is fixed FIRST: a mute zeroes every speaker for whole frames, so
    folding 7.1 to 5.1 before or after it is the same samples.

    A third file, `film_path`, when there are scenes to make again: the film's own sound in the
    frames `film_ranges` through the WORD mutes and the mutes of the scenes that stay silent
    (`silent`). It is the only place the worker can hear a scene, and a swear word said in it
    is silence there like everywhere else.

    `rate` is the track's own. Everything here is counted at RATE, so a track at another is
    brought to it first, before a sample is numbered (until 2026-12-28 it was refused, and every
    mute of such a film was dead silence)."""
    words = channels.gate(word_spans)
    gates = [g for g in (words, channels.gate(full_spans)) if g]
    outs = [("g", ",".join(gates) if gates else "anull", "gated", pcm_path)]
    if ranges:
        outs.append(("t", "aselect='%s'" % _select(ranges), "taken", taken_path))
    if film_ranges:
        outs.append(("s", ",".join([g for g in (words, channels.gate(silent)) if g]
                                   + ["aselect='%s'" % _select(film_ranges)]), "scenes", film_path))
    import render
    steady, (track,) = render.one_kind(audio_index) if clock else ([], ["[0:a:%d]" % int(audio_index or 0)])
    head = "%s%saformat=sample_fmts=flt:channel_layouts=%s,%s" % (
        track, (clock + "," if clock else "")
        + ("" if int(rate) == RATE else "aresample=%d," % RATE), layout, channels.REGROUP)
    split = ",asplit%s%s" % ("=%d" % len(outs) if len(outs) != 2 or film_ranges else "",
                             "".join("[%s]" % o[0] for o in outs))
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    cmd += (["-copyts"] if clock else []) + [
        "-i", src] + steady + ["-filter_complex", ";".join([head + split] + ["[%s]%s[%s]" % o[:3] for o in outs])]
    for _in, _chain, label, path in outs:
        cmd += ["-map", "[%s]" % label, "-c:a", "pcm_f32le", "-f", "f32le", path]
    return cmd


def build_encode_command(ffmpeg, pcm_path, layout, out_path, rate=RATE, bitrate=None):
    """PURE. The edition's one track from the file of samples: E-AC3, as the plain command
    makes it (render.build_audio_command)."""
    import render
    return [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "f32le", "-ar", str(int(rate)), "-ch_layout", layout, "-i", pcm_path,
            "-c:a", "eac3", "-b:a", bitrate or render.AUDIO_BITRATE, out_path]


def build_hear_command(ffmpeg, path, audio_index, ranges, out_path):
    """PURE. The finished edition's own sound in the frames `ranges`, as samples, for the
    gate. Cut by frame number after the same regrouping, so it lands where offset_in says."""
    chain = "aformat=sample_fmts=flt,%s,aselect='%s'" % (channels.REGROUP, _select(ranges))
    return [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", path,
            "-map", "0:a:%d" % int(audio_index or 0), "-af", chain,
            "-c:a", "pcm_f32le", "-f", "f32le", out_path]


# --- making the fills --------------------------------------------------------------------

def worker_spec(pcm_path, names, gaps, muted, fills_path, model_dir=MODEL_DIR, seed=0,
                rate=RATE, scenes=None, film=None, film_ranges=None, listener=None, sentences=None, kept=None):
    """PURE. What the fill worker is asked. No path to the film is in it. `muted` is what stays
    silent whatever the worker makes; `scenes` ([(lo, hi, kind, plays today, lines said again,
    a gun is in it, what stands for a shot where none may be heard)] in samples) is what it is to make again, from
    `film` (build_decode_command's third file).
    With no `model_dir` it is asked for room tone alone; "cover" asks for that wherever nothing
    better comes of a mute (worker/lib/roomtone.py)."""
    ask = askable(gaps, muted)
    spec = {"pcm": pcm_path, "rate": int(rate), "channels": list(names),
            "gaps": [list(g) for g, yes in zip(gaps, ask) if yes],
            "muted": [list(m) for m in muted if m[1] > m[0]],
            "model": model_dir, "seed": int(seed), "slack": SLACK, "fills": fills_path, "cover": True}
    if kept and model_dir:
        spec["kept"] = kept
    if sentences and model_dir:
        spec["sentences"] = {"path": os.path.join(os.path.dirname(fills_path), LIFTED),
                             "spans": [list(s) for s in sentences]}
    if scenes:
        spec["scenes"] = {"pcm": film, "ranges": [[a * FRAME, b * FRAME] for a, b in film_ranges or []],
                          "spans": [dict({"lo": s[0], "hi": s[1], "kind": s[2]},
                                         **dict(([("on", True)] if s[3:] and s[3] else [])
                                                + ([("replaced", s[4])] if s[4:] and s[4] else [])
                                                + ([("gun", True)] if s[5:] and s[5] else [])
                                                + ([("instead", [list(p) for p in s[6]])] if s[6:] and s[6] is not None else [])))
                                    for s in scenes],
                          "listener": listener}
        if any(s[2] in VIOLENT for s in scenes):
            spec["scenes"]["splitter"] = SPLITTER_DIR
        if library():
            spec["scenes"]["sounds"] = SOUNDS_DIR
    return spec


def record(spans, gaps, result, layout, names, fills_path, taken_path, ranges, ident,
           muted=None, film=None, film_ranges=None):
    """PURE. What is kept of a film's fills (fill.json): one row a muted word span, in the
    spans' own order, with where its fill is. `result` is the worker's answer; a gap that
    was not asked for (askable) is not filled whatever the answer says. `scenes` and `beds`
    are the worker's own rows: each scene made again, and each piece of its new sound."""
    by_plan = dict(((int(g["lo"]), int(g["hi"])), g) for g in (result or {}).get("gaps") or [])
    rows = []
    for span, (lo, hi), asked in zip(spans, gaps, askable(gaps, muted)):
        g = (by_plan.get((lo, hi)) or {}) if asked else {}
        why = g.get("why") or ("" if g.get("filled") else
                               "not asked" if asked or hi <= lo else UNDER_SCENE)
        rows.append({"span": [float(span[0]), float(span[1])], "lo": lo, "hi": hi,
                     "at": g.get("at"), "offset": g.get("offset"),
                     "filled": bool(g.get("filled")), "why": why})
    return {"rev": FILL_REV, "identity": ident, "rate": RATE, "layout": layout,
            "channels": list(names), "fills": fills_path, "taken": taken_path,
            "muted": [[int(m[0]), int(m[1])] for m in muted or []],
            "taken_ranges": [list(r) for r in ranges], "gaps": rows,
            "film": film, "film_ranges": [list(r) for r in film_ranges or []],
            "scenes": [dict(s) for s in (result or {}).get("scenes") or []],
            "beds": [dict(b) for b in (result or {}).get("beds") or []],
            "device": (result or {}).get("device")}


def _rows(rec):
    """PURE. Every piece of sound that was made: the words' rows, then the scenes' beds. An
    index in a report or to unfill() is a place in this list."""
    return list((rec or {}).get("gaps") or []) + list((rec or {}).get("beds") or [])


def _made(rec):
    """PURE. [(a, b)] in samples: where there is made sound."""
    return [tuple(g["at"]) for g in _rows(rec) if g.get("filled") and g.get("at")]


def anything(rec):
    """PURE. Is there any made sound in this record?"""
    return any(g.get("filled") for g in _rows(rec))


def scene_summary(rec, kinds=SEX):
    """PURE. {"kept", "of", "silent_s", "left"} of the scenes of these kinds that were to be
    made again: how many have their new sound, how long of all of them is silent, and why the
    rest have none. A very violent scene in which nothing had to change is as it should be."""
    scenes, beds = (rec or {}).get("scenes") or [], (rec or {}).get("beds") or []
    made = _made(rec)
    kept, of, silent, left = 0, 0, 0, {}
    for i, s in enumerate(scenes):
        if s.get("kind") not in kinds:
            continue
        of += 1
        if not s.get("on"):
            silent += sum(b - a for a, b in _without((s["lo"], s["hi"]), made))
        mine = [b for b in beds if b.get("scene") == i and not b.get("cover")]
        if any(b.get("filled") for b in mine) or (s.get("on") and not mine and not s.get("why")):
            kept += 1
            continue
        why = s.get("why") or (UNPROVEN if mine else NOTHING_KEPT)
        left[why] = left.get(why, 0) + 1
    return {"kept": kept, "of": of, "left": left,
            "silent_s": round(silent / float((rec or {}).get("rate") or RATE), 2)}


def story(rec):
    """PURE. [{"at", "name", "now", "scene"}], in seconds: the sounds a scene's story needs (a shot,
    a door, a phone; plotsounds.py, softscene.py) and what the edition has of each: the film's
    "own", a "softer" or "made" one, for a shot where none may be heard an "other" one ("as" what), or none ("lost"). What of a muted scene could not be made lost
    all it had ("everything", with "to" and "why"); one that plays has its own sound. A piece the
    gate refused is told as what it became: noise (soften), silence, or the film's own."""
    rate, out = float((rec or {}).get("rate") or RATE), []
    for i, s in enumerate((rec or {}).get("scenes") or []):
        beds = [b for b in rec.get("beds") or [] if b.get("scene") == i]
        if s.get("why") and not s.get("on"):
            lo = max([s["lo"]] + [b["at"][1] for b in beds if not b.get("cover")])
            out.append({"at": round(lo / rate, 2), "to": round(s["hi"] / rate, 2),
                        "name": "everything", "now": "lost", "scene": i, "why": s["why"]})
        for e in [e for info in s.get("info") or [] for e in info.get("events") or []]:
            now = e["now"]
            for b in beds:
                if b["at"][0] <= e["at"] < b["at"][1] and (b.get("softer") or not b.get("filled")):
                    now = "own" if _films_own(s) and not b.get("filled") else "lost"
            out.append(dict({"at": round(e["at"] / rate, 2), "name": e["name"], "now": now, "scene": i},
                            **({"as": e["as"]} if now == "other" else {})))
    return sorted(out, key=lambda e: e["at"])


def _films_own(scene):
    """PURE. Is it the film's own sound that comes back where a piece of this scene goes? In one that plays, and
    where a shot may be heard: else it is silence."""
    return bool(scene.get("on")) and not scene.get("no_shots")


def voice_summary(rec):
    """PURE. {"spoken", "of", "left"} of the generated lines that were to be heard: a line is
    spoken when there is made sound from its start to its end."""
    made, spoken, left = _made(rec), 0, {}
    lines = (rec or {}).get("lines") or []
    for line in lines:
        why = line.get("why") or (UNPROVEN if any(b - a > SLACK for a, b in _without(
            (line["lo"], line["hi"]), made)) else "")
        if why:
            left[why] = left.get(why, 0) + 1
        else:
            spoken += 1
    return {"spoken": spoken, "of": len(lines), "left": left}


def mute_summary(rec):
    """PURE. {"voice", "background", "silent", "why"}: every mute of the film, a word's or a
    scene's, by what covers it (decided 2026-12-28: every mute has some sound in it). One with SILENT_S of
    nothing is silent, whoever speaks in the rest of it, and `why` counts the reasons; else one with a
    voice in it counts as that."""
    out, why, made = {"voice": 0, "background": 0, "silent": 0}, {}, _made(rec)
    rate = float((rec or {}).get("rate") or RATE)
    said = [(l["lo"], l["hi"]) for l in (rec or {}).get("lines") or [] if not l.get("why")]
    rows = [(g["lo"], g["hi"], g.get("why")) for g in (rec or {}).get("gaps") or []]
    rows = [r for r in rows if r[2] != UNDER_SCENE]
    scenes = [(s["lo"], s["hi"], s.get("why")) for s in (rec or {}).get("scenes") or [] if not s.get("on")]
    for lo, hi, reason in rows + scenes + [
            (a, b, STAYS_SILENT) for a, b in (rec or {}).get("muted") or []
            if not any(a < q and p < b for p, q, _w in scenes)]:
        if sum(b - a for a, b in _without((lo, hi), made)) >= min(SILENT_S * rate, 0.5 * (hi - lo)):
            out["silent"] += 1
            why[reason or UNPROVEN] = why.get(reason or UNPROVEN, 0) + 1
        elif any(a < hi and lo < b for a, b in said):
            out["voice"] += 1
        else:
            out["background"] += 1
    return dict(out, why=why)


def all_silent(spans, full, why):
    """PURE. mute_summary's answer for a track with plain mutes."""
    n = len(spans or []) + len(full or [])
    return {"voice": 0, "background": 0, "silent": n, "why": {why: n} if n else {}}


def filled(rec):
    """PURE. {index of a word span: its row} for the spans that carry a fill."""
    return dict((i, g) for i, g in enumerate((rec or {}).get("gaps") or []) if g.get("filled"))


def summary(rec):
    """PURE. (filled, of, {why: count}) for the report."""
    rows = (rec or {}).get("gaps") or []
    why = {}
    for g in rows:
        if not g.get("filled"):
            why[g.get("why") or "not filled"] = why.get(g.get("why") or "not filled", 0) + 1
    return sum(1 for g in rows if g.get("filled")), len(rows), why


# What the separation model wants free on the graphics card, and how long another program may
# keep the card before the fill is made on the processor: 84 MB of model, so that is slower and
# nothing worse.
CARD_MIB = 3000
CARD_PATIENCE = 600.0


def make(source, audio_index, stream, spans, full, out_dir, abort=None, on_progress=None,
         model_dir=MODEL_DIR, ffmpeg=None, seed=0, scenes=None, voices=None, ask=True, room=""):
    """(rec, why). Decode `source`'s track through the mutes, have the worker fill the word
    gaps and make the scenes' new sound, and return the record with "pcm" set to the file to
    encode; or (None, why) when the edition is to be made with the plain mutes. `scenes` are
    the scenes to make again, [(start_s, end_s, kind)]: each a part of `full`, or clear of all
    of it (a very violent scene that plays). Those are muted in the file too, so that the
    worker writes over silence there as everywhere, and it gives back what it does not make.
    `voices` is voices.ensure's record: its lines are said into what came of all that (say).
    With `ask` False the worker is not asked, and there are only the lines. `room` is why it is
    asked for nothing but room tone in every mute, which needs no model (without the model's
    folder that is why). Never raises; a cancel is (None, cancel.REASON)."""
    ffmpeg = ffmpeg or versions.FFMPEG
    try:
        rate = int((stream or {}).get("sample_rate") or 0)
    except (TypeError, ValueError):
        rate = 0
    if rate < 8000:
        return None, "the track's sample rate is not known"
    shape = pcm_layout((stream or {}).get("channel_layout"), (stream or {}).get("channels"))
    if shape is None:
        return None, "the track's speakers cannot be named (%r)" % (stream or {}).get("channel_layout")
    layout, names = shape
    gaps = sample_spans(spans)
    scenes, lines = [s for s in scenes or [] if s[1] > s[0]], spoken_lines(voices)
    scenes += line_scenes(lines, scenes, full)
    asked = [(lo, hi, s[2], on, bool(s[3:] and s[3]), [p + (n[2],) for n, p in zip(s[4], sample_spans([n[:2] for n in s[4]]))]
              if s[4:] else None) for s, on, (lo, hi) in
             zip(scenes, played(scenes, full), sample_spans([s[:2] for s in scenes]))]
    if not asked and not lines and not full and not any(hi > lo for lo, hi in gaps):
        return None, "no muted word to fill"
    ok, unasked = model_ready(model_dir) if ask is True else (False, ask or SWITCHED_OFF)
    if ask is True and not (ok and not room):
        ok, room, unasked = False, room or unasked, room or unasked
    if not ok and not room and not lines:
        return None, unasked
    work = os.path.join(out_dir, DIR_NAME)
    try:
        os.makedirs(work, exist_ok=True)
    except OSError as e:
        return None, "no folder for the fills: %s" % e
    pcm = os.path.join(out_dir, PCM_NAME)
    discard(os.path.join(work, LIFTED))                 # another render's: other words were muted
    taken, fills = os.path.join(work, "taken.f32"), os.path.join(work, "fills.f32")
    cannot = dict((kind, unmakeable(kind) if ok else unasked) for kind in set(s[2] for s in asked))
    listener = listener_ready()[0] if asked and ok else None
    todo = [s for s in asked if not cannot[s[2]]]
    silent = silent_spans(full, [s for s in scenes if not cannot[s[2]]])
    off = list(full or []) + [s[:2] for s, a in zip(scenes, asked) if a[3] and not cannot[s[2]]]
    muted = sample_spans(silent)
    ranges = frame_ranges([(lo - SLACK, hi + SLACK) for lo, hi in gaps
                           + [(l["lo"], l["hi"]) for l in lines] + muted if hi > lo])
    film = os.path.join(work, "scenes.f32") if todo else None
    reach = int(SCENE_CONTEXT_S * RATE)
    film_ranges = frame_ranges([(s[0] - reach, s[1] + reach) for s in todo])
    try:
        r = procs.run_capture(build_decode_command(
            ffmpeg, source, audio_index, spans, off, layout, pcm, taken, ranges, silent=silent,
            film_path=film, film_ranges=film_ranges, rate=rate,
            clock=(stream or {}).get("clock")), abort=abort)
    except (subprocess.SubprocessError, OSError) as e:
        return None, "the sound could not be decoded for filling: %s" % e
    if r.aborted:
        return None, cancel.REASON
    if r.returncode != 0:
        return None, "the sound could not be decoded for filling: %s" % (
            (r.stderr or "").strip()[-200:] or "ffmpeg failed")
    try:
        size = os.path.getsize(pcm)
    except OSError:
        size = 0
    if not size or size % (4 * len(names)):
        return None, "the decoded sound is not whole frames (%d bytes)" % size
    end = size // (4 * len(names))
    todo = [(lo, min(hi, end), kind, on, said_again(lines, lo, min(hi, end), not on) if kind in VIOLENT else [], gun, instead)
            for lo, hi, kind, on, gun, instead in todo if lo < end]
    if ok or room:
        result, why = _ask(pcm, names, gaps, muted, fills, work, model_dir if ok else None, seed, todo, film,
                           film_ranges, listener, abort, on_progress, sentence_spans(lines))
        if result is None:
            return None, why
    else:
        discard(fills)
        result = {"gaps": [{"lo": lo, "hi": hi, "why": unasked} for lo, hi in gaps]}
    result = dict(result, scenes=list(result.get("scenes") or []) + [
        {"lo": lo, "hi": hi, "kind": kind, "on": on, "why": cannot[kind], "info": [], "back": []}
        for lo, hi, kind, on, *_more in asked if cannot[kind]])
    rec = record(spans, gaps, result, layout, names, fills, taken, ranges,
                 identity(model_dir, listener or listener_ready()[0]), muted=muted, film=film,
                 film_ranges=film_ranges)
    lost = without_sound(dict(rec, scenes=[s for s in rec["scenes"] if not cannot.get(s.get("kind"))]))
    if lost:
        return None, "a scene that plays was left without its sound (%.1fs in all)" % (
            sum(b - a for a, b in lost) / float(RATE))
    if lines:
        try:
            say(pcm, rec, voices, sample_spans(full) + gaps)
        except (OSError, KeyError, TypeError, ValueError) as e:
            return None, "the voices could not be put into the sound: %s" % e
    if not anything(rec):
        left = dict(summary(rec)[2])
        for w, n in scene_summary(rec)["left"].items():
            left[w] = left.get(w, 0) + n
        return None, "no gap could be filled (%s)" % "; ".join(
            "%d %s" % (n, w) for w, n in sorted(left.items()))
    return dict(rec, pcm=pcm, path=os.path.join(work, FILE_NAME)), ""


def _ask(pcm, names, gaps, muted, fills, work, model_dir, seed, todo, film, film_ranges, listener,
         abort, on_progress, sentences=None):
    """(the worker's answer, "") or (None, why)."""
    spec_path, said = os.path.join(work, "spec.json"), os.path.join(work, "said.json")
    kept = {"dir": os.path.join(work, KEPT), "by": identity(model_dir, listener or listener_ready()[0])} \
        if model_dir else None
    try:
        with open(spec_path + ".part", "w") as f:
            json.dump(worker_spec(pcm, names, gaps, muted, fills, model_dir, seed, scenes=todo,
                                  film=film, film_ranges=film_ranges, listener=listener,
                                  sentences=sentences, kept=kept), f)
        os.replace(spec_path + ".part", spec_path)
    except OSError as e:
        return None, "the fill's request could not be written: %s" % e
    hold, why = card.take(CARD_MIB, abort=abort, patience=CARD_PATIENCE) if model_dir else (None, "")
    if hold is None and why == cancel.REASON:
        return None, cancel.REASON
    try:
        ok, got = worker.run_fill(spec_path, said, on_progress=on_progress, abort=abort,
                                  device=None if hold else "cpu")
    finally:
        if hold:
            hold.release()
    if not ok:
        return None, str(got)
    try:
        with open(got) as f:
            return json.load(f), ""
    except (OSError, ValueError) as e:
        return None, "the fills could not be read: %s" % e


def soften(pcm_path, rec, indexes):
    """Make these rows' sound again in a form the codec cannot fail to hold, and return the
    indexes of those it is not done for. What the gate refused is replaced by steady noise of its
    own colour, a little quieter and with nothing over SOFTER_HZ: no wave of the film in it, and
    no edges. Once a row: refused again, it goes (unfill). Where a line is said over a part of it the
    colour is that of the longest part without one, and the line is said over the new sound again.
    Not a voice, nor sound a line is said over from end to end: there the line covers the mute."""
    rows, left, done, again = _rows(rec), [], {}, []
    lines = [l for l in rec.get("lines") or [] if not l.get("why")]
    c_n = len(rec["channels"])
    for i in indexes:
        g = rows[i]
        a, b = g.get("at") or (0, 0)
        if (a, b) in done:
            g["softer"] = True
            continue
        over = [(l, max(l["lo"], a), min(l["hi"], b)) for l in lines if l["lo"] < b and a < l["hi"]]
        p, q = max(_without((a, b), [(m, n) for _l, m, n in over]) or [(a, a)], key=lambda s: s[1] - s[0])
        if not g.get("filled") or g.get("softer") or g.get("voice") or q - p < 2 * SOFTER_N:
            left.append(i)
            continue
        new = steady(_read(rec["fills"], c_n, int(g["offset"]) + p - a, q - p), a, b - a)
        again += over
        for path, at in ((pcm_path, a), (rec["fills"], int(g["offset"]))):
            with open(path, "r+b") as f:
                f.seek(at * c_n * 4)
                f.write(new.tobytes())
        g["softer"], done[(a, b)] = True, True
    # A second plan for the same silence is the same sound, whether it was asked about or not.
    for g in rows:
        if g.get("at") and tuple(g["at"]) in done:
            g["softer"] = True
    _put(pcm_path, rec, again)
    return left


SOFTER_N, SOFTER_HZ, SOFTER_DB = 2048, 6000.0, -3.0


def steady(x, seed, length=None):
    """PURE. Noise as long as `x` ([T, C]), or `length`, steady from end to end, with each speaker's usual
    spectrum (the median over time, brought to a mean: noise is spread as an exponential)."""
    import numpy as np
    n, hop, size = SOFTER_N, SOFTER_N // 2, length or len(x)
    win = np.hanning(n + 1)[:-1]
    starts = range(0, len(x) - n + 1, hop)
    roll = np.clip(2.0 - np.fft.rfftfreq(n, 1.0 / RATE) / SOFTER_HZ, 0.0, 1.0)
    fade = min(720, size // 4)
    env = np.ones(size)
    env[:fade] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(fade) + 0.5) / fade)
    env[-fade:] = env[:fade][::-1]
    out = np.zeros((size, x.shape[1]), dtype="<f4")
    for c in range(x.shape[1]):
        p = np.median([np.abs(np.fft.rfft(x[s:s + n, c] * win)) ** 2 for s in starts], axis=0) / np.log(2.0)
        shape = np.sqrt(p / (win ** 2).sum()) * roll
        noise = np.random.default_rng([int(seed), c, 11]).standard_normal(size + 2 * n)
        y, norm = np.zeros(len(noise)), np.zeros(len(noise))
        for s in range(0, len(noise) - n + 1, hop):
            y[s:s + n] += np.fft.irfft(np.fft.rfft(noise[s:s + n] * win) * shape, n) * win
            norm[s:s + n] += win ** 2
        out[:, c] = (y / np.maximum(norm, 1e-9))[n:n + size] * env * 10.0 ** (SOFTER_DB / 20.0)
    return out


# --- the generated voices ----------------------------------------------------------------

UNHEARD = "the film's own sound is on there"
NOT_WHOLE = "its sound is not all there"
CUT_FADE = 144                 # samples (3 ms) a line fades over where a mute cuts it short
AFTER_END = "the film's sound has ended there"


def spoken_lines(voices):
    """PURE. The lines of voices.ensure's record (voices.json) that are to be heard."""
    return [l for l in (voices or {}).get("lines") or [] if l.get("ok") and l["hi"] > l["lo"]]


def said_again(lines, lo, hi, muted=False):
    """PURE. [[a, b]]: what of the scene [lo, hi) the film's own lines are taken out of, because a
    generated one says them again ("replaces": where the film says it, in samples): from the
    first of the two to the last. In a scene that is `muted` that is every line: its new sound
    has the film's calm voices in it, and the words would be heard twice."""
    return [[max(lo, _over(l)[0]), min(hi, _over(l)[1])]
            for l in lines if (muted or l.get("replaces")) and l["lo"] < hi and lo < l["hi"]]


def _over(line):
    """PURE. (lo, hi): from the first of a line and what it says again to the last."""
    spans = [(line["lo"], line["hi"])] + [tuple(r) for r in line.get("replaces") or []]
    return int(min(a for a, _b in spans)), int(max(b for _a, b in spans))


def speaking(names):
    """PURE. {speaker's index: gain}: where a voice comes from. The centre; with none, the front
    left and right, 3 dB down each; a lone speaker as it is."""
    names = list(names)
    if "FC" in names:
        return {names.index("FC"): 1.0}
    pair = [i for i, n in enumerate(names) if n in ("FL", "FR")]
    return dict((i, 0.7071) for i in pair) if len(pair) == 2 else {0: 1.0}


def say(pcm_path, rec, voices, muted):
    """Say every line that has a place: added to what is in the file of samples there, silence,
    a word's fill or a scene's new sound, and into the record. A line is said only where nothing
    of the film is heard: inside one mute (`muted`, in samples: a scene's or a word's), or where
    the film's own line was taken out for it. Each is in rec["lines"] with why not, if it was not."""
    room = [(a - SLACK, b + SLACK) for a, b in muted]
    made, parts = _made(rec), []
    end = os.path.getsize(pcm_path) // (4 * len(rec["channels"]))
    rec["lines"], rec["voices"] = [], voices.get("sound")
    size = os.path.getsize(voices["sound"]) // 4
    for l in spoken_lines(voices):
        unheard = UNHEARD
        whole = l.get("offset") is not None and 0 <= l["offset"] <= size - (l["hi"] - l["lo"])
        clear = any(a <= l["lo"] and l["hi"] <= b for a, b in room) and not l.get("replaces")
        if l.get("replaces"):
            clear = all(b - a <= SLACK for a, b in _without(_over(l), made + room))
            unheard = next((s["why"] for s in rec["scenes"] if s.get("why") and s["lo"] < _over(l)[1]
                            and _over(l)[0] < s["hi"]), "") or UNHEARD
        row = {"id": l.get("id"), "lo": int(l["lo"]), "hi": int(l["hi"]), "offset": l.get("offset"),
               "over": list(_over(l)), "why": NOT_WHOLE if not whole else unheard if not clear else
               AFTER_END if l["lo"] >= end else ""}
        rec["lines"].append(row)
        if not row["why"]:
            parts.append((row, row["lo"], row["hi"]))
    _put(pcm_path, rec, parts)


def _put(pcm_path, rec, parts):
    """Add these parts [(line, a, b)] of the lines to the file of samples, keep what is there now
    (fills.f32) for every piece of made sound they fall on, and give what is left of them, where
    there was silence, a row of its own. A row says what the edition must hold, voice and all.
    NEVER ONTO THE FILM: a mute begins and ends within a few milliseconds of its plan, and a
    part that reaches past it (SLACK at most) is cut there."""
    import deps  # noqa: F401
    import numpy as np
    if not parts:
        return
    width = len(rec["channels"])
    frames = np.memmap(pcm_path, dtype="<f4", mode="r+").reshape(-1, width)
    made, asked, parts = _made(rec), parts, []
    for l, a, b in asked:
        b = min(b, len(frames))
        free = ~np.asarray(frames[a:b]).any(axis=1)
        for p, q in made:
            free[max(0, p - a):max(0, q - a)] = True
        on = np.flatnonzero(free)
        i, j = (int(on[0]), int(on[-1]) + 1) if len(on) else (0, 0)
        if j - i < len(free) - 2 * SLACK or not free[i:j].all():
            l["why"] = UNHEARD
            continue
        y = np.array(_read(rec["voices"], 1, l["offset"] + a - l["lo"], b - a)[i:j, 0], dtype=np.float64)
        if not np.isfinite(y).all():
            l["why"] = NOT_WHOLE
            continue
        k = min(CUT_FADE, len(y) // 2)
        if i and k:
            y[:k] *= np.arange(k) / float(k)
        if j < len(free) and k:
            y[-k:] *= np.arange(k, 0, -1) / float(k)
        a, b = a + i, a + j
        for col, gain in speaking(rec["channels"]).items():
            frames[a:b, col] = np.clip(frames[a:b, col] + gain * y, -1.0, 1.0)
        parts.append((l, a, b))
    with open(rec["fills"], "r+b" if os.path.exists(rec["fills"]) else "w+b") as f:
        for g in _rows(rec):
            if g.get("filled") and any(g["at"][0] < b and a < g["at"][1] for _l, a, b in parts):
                f.seek(g["offset"] * width * 4)
                f.write(frames[g["at"][0]:g["at"][1]].tobytes())
        at = f.seek(0, os.SEEK_END) // (width * 4)
        for l, a, b in parts:
            for p, q in _without((a, b), _made(rec)):
                f.write(frames[p:q].tobytes())
                rec["beds"].append({"scene": None, "voice": l["id"], "lo": p, "hi": q, "at": [p, q],
                                    "offset": at, "filled": True, "why": ""})
                at += q - p
    frames.flush()


def unfill(pcm_path, rec, indexes, why=UNPROVEN):
    """Put silence back where these rows' sound is (a word's fill, a piece of a scene's new
    sound: _rows), in the file of samples, and say so in the record. Two rows that share one
    fill (two plans for one silence) go together, and a filled word goes with the piece of a
    scene it stands beside: with silence round it, it is a lone breath of room. In a scene that
    plays today it is the film's own sound that comes back, not silence (_films_own)."""
    rows, scenes = _rows(rec), rec.get("scenes") or []
    gone = set(tuple(rows[i]["at"]) for i in indexes if rows[i].get("filled"))
    lines = [l for l in rec.get("lines") or [] if not l["why"]]
    on = set(tuple(b["at"]) for b in rec.get("beds") or [] if b.get("filled")
             and b.get("scene") is not None and _films_own(scenes[b["scene"]]))
    # Where a line of the film's comes back, the one that says it again goes, all of it, and
    # all of the film's comes back with it: also under a line looked at before it.
    before = None
    while before != len(gone):
        before = len(gone)
        for l in lines:
            mine = set(p for p in on if p[0] < l["over"][1] and l["over"][0] < p[1])
            if mine & gone:
                l["why"] = why
                gone |= mine
    plays = on & gone
    pieces = [tuple(b["at"]) for b in rec.get("beds") or [] if tuple(b["at"]) in gone - plays]
    gone |= set(tuple(g["at"]) for g in rec["gaps"] if g.get("filled")
                and any(abs(g["at"][0] - b) <= SLACK or abs(g["at"][1] - a) <= SLACK
                        for a, b in pieces))
    # A line said over any other piece that goes is said again over the silence that is left.
    again = [(l, max(l["lo"], a), min(l["hi"], b)) for l in lines if not l["why"]
             for a, b in sorted(set(tuple(g["at"]) for g in rows if g.get("filled")
                                    and tuple(g["at"]) in gone - plays and not g.get("voice")))
             if l["lo"] < b and a < l["hi"]]
    width = len(rec["channels"]) * 4
    with open(pcm_path, "r+b") as f:
        for a, b in sorted(gone):
            f.seek(a * width)
            if (a, b) in plays:
                f.write(_film_of(rec, a, b).tobytes())
            else:
                f.write(b"\0" * ((b - a) * width))
    for g in rows:
        if g.get("filled") and tuple(g["at"]) in gone:
            g["filled"], g["why"] = False, why
    _put(pcm_path, rec, again)
    # A line whose own sound went is not one that is heard.
    made = _made(rec)
    for l in lines:
        if not l["why"] and any(b - a > SLACK for a, b in _without((l["lo"], l["hi"]), made)):
            l["why"] = why
    return len(gone)


def _film_of(rec, a, b):
    """The film's own sound of the samples [a, b), as it was handed to the worker (muted words
    silent). Raises ValueError when it was not kept."""
    at = kept_run([tuple(r) for r in rec.get("film_ranges") or []], a, b)
    if at is None:
        raise ValueError("the film's own sound of a scene was not kept")
    return _read(rec["film"], len(rec["channels"]), at[0], b - a)


def track(source, audio_index, stream, spans, full, out_dir, audio_path, abort=None,
          on_progress=None, model_dir=MODEL_DIR, ffmpeg=None, seed=0, prove=None, scenes=None,
          voices=None, ask=True, keep=False):
    """(rec, why). The edition's one track WITH its muted words filled and its `scenes` (the
    parts of `full` that are made again) carrying their own background, written to
    `audio_path`; or (None, why) with nothing of it left, when the edition is to be made
    with the plain mutes (render.build_audio_command). Never raises.

    `prove(audio_path, rec)` is the mute gate's own question, asked of the encoded track
    (muteqc.fill_proof): (report, error). A gap it cannot pass goes back to silence, the
    track is encoded again and asked again; what cannot be checked at all is no track.
    The finished edition is asked the same question again by the gate (muteqc.check).

    `voices` is voices.ensure's record: the lines a character says where the film's own sound
    is off. THEY ARE HEARD WHATEVER ELSE CANNOT BE MADE: a line that is spoken is no longer
    printed. So where the words and scenes come to nothing (or `ask` is False, the fill switched
    off), the track is made once more with the mutes silent and the lines alone in them.

    `keep`: the caller may ask again for one voice more (lastlisten.py), so what is finished
    stays until it calls `forget`.

    The file of samples is 8 GB for a two-hour film and is gone when this returns."""
    # What was finished before a stop is kept for the run after it, or for the round after (`keep`).
    rec, why = _whatever_can_be(source, audio_index, stream, spans, full, out_dir, audio_path, abort,
                                on_progress, model_dir, ffmpeg, seed, prove, scenes, voices, ask)
    if why != cancel.REASON and not (keep and rec is not None):
        forget(os.path.join(out_dir, DIR_NAME, KEPT))
    return rec, why


def forget(folder):
    """The worker's kept pieces, and their folder."""
    try:
        discard(*[os.path.join(folder, n) for n in os.listdir(folder) if n.endswith((".npz", ".npz.part"))])
        os.rmdir(folder)
    except OSError:
        pass


def _whatever_can_be(source, audio_index, stream, spans, full, out_dir, audio_path, abort, on_progress,
                     model_dir, ffmpeg, seed, prove, scenes, voices, ask):
    """track: with all that is asked for, else with room tone, else with the voices alone."""
    def attempt(ask, room=""):
        return _tracked(source, audio_index, stream, spans, full, out_dir, audio_path, abort,
                        on_progress, model_dir, ffmpeg, seed, prove, scenes, voices, ask, room)
    rec, why = attempt(ask)
    # Whatever stopped the models, a mute is not left dead for it: room tone needs none of them.
    if rec is None and ask is True and why != cancel.REASON and model_ready(model_dir)[0]:
        rec, _why = attempt(True, room=why)
        why = why if rec is None and _why != cancel.REASON else _why
    if rec is None and ask is True and why != cancel.REASON and spoken_lines(voices):
        rec, _why = attempt(why)
        why = _why if rec is None else ""
    return rec, why


def _tracked(source, audio_index, stream, spans, full, out_dir, audio_path, abort, on_progress,
             model_dir, ffmpeg, seed, prove, scenes, voices, ask, room=""):
    """track, once."""
    ffmpeg = ffmpeg or versions.FFMPEG
    while True:
        rec, why = make(source, audio_index, stream, spans, full, out_dir, abort=abort,
                        on_progress=on_progress, model_dir=model_dir, ffmpeg=ffmpeg, seed=seed,
                        scenes=scenes, voices=voices, ask=ask, room=room)
        # A local AI session took the card with some gaps filled. The worker fills only what it
        # finds silent, so the track is decoded again, and the gaps it had finished are put
        # back from where it kept them (KEPT; card.take, inside, waits the session out).
        if rec is not None or why != procs.GAVE_WAY:
            break
    pcm, done = os.path.join(out_dir, PCM_NAME), False
    try:
        if rec is None:
            return None, why
        for _round in range(PROOF_ROUNDS):
            try:
                r = procs.run_capture(build_encode_command(ffmpeg, pcm, rec["layout"],
                                                           audio_path), abort=abort)
            except (subprocess.SubprocessError, OSError) as e:
                return None, "the filled sound could not be encoded: %s" % e
            if r.aborted:
                return None, cancel.REASON
            if r.returncode != 0:
                return None, "the filled sound could not be encoded: %s" % (
                    (r.stderr or "").strip()[-200:] or "ffmpeg failed")
            if prove is None:
                break
            report, err = prove(audio_path, rec)
            if err == "cancelled":
                return None, cancel.REASON
            if err:
                return None, "the filled sound could not be checked: %s" % err
            bad = report.get("bad_indexes") or []
            if not bad:
                break
            try:
                bad = soften(pcm, rec, bad)
                if bad:
                    unfill(pcm, rec, bad)
            except (OSError, KeyError, TypeError, ValueError) as e:
                return None, "an unproven fill could not be taken back: %s" % e
            if not anything(rec):
                return None, "no fill could be proven once encoded (%d gap(s))" % sum(
                    r.get("why") == UNPROVEN for r in _rows(rec))
        else:
            return None, "the filled sound could not be proven in %d tries" % PROOF_ROUNDS
        rec = dict((k, v) for k, v in rec.items() if k != "pcm")
        if voices:
            try:
                keep_sentences(rec, voices, os.path.join(os.path.dirname(rec["path"]), LIFTED))
            except (OSError, KeyError, TypeError, ValueError) as e:
                print("[soundfill] the sentences were not kept: %s" % e, flush=True)
        try:
            with open(rec["path"] + ".part", "w") as f:
                json.dump(rec, f)
            os.replace(rec["path"] + ".part", rec["path"])
        except OSError as e:
            return None, "the fills' record could not be written: %s" % e
        done = True
        return rec, ""
    finally:
        discard(pcm)
        if not done:
            discard(audio_path)


def load(path):
    """A film's fill record, or None when there is none that this version can read."""
    try:
        with open(path) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("rev") != FILL_REV or not isinstance(rec.get("gaps"), list):
        return None
    return rec


def discard(*paths):
    for p in paths:
        try:
            if p:
                os.unlink(p)
        except OSError:
            pass


# --- the gate's arithmetic ---------------------------------------------------------------

FLOOR_DB = -200.0


def _db(power):
    import math
    return max(FLOOR_DB, 10.0 * math.log10(power)) if power > 0 else FLOOR_DB


def best_lag(heard, fill, reach, wide=None):
    """PURE. (lag, sureness). How many samples late `fill` ([n, C]) sits in `heard`
    ([n + 2*reach, C], cut `reach` samples early), from -reach to +reach: where the two
    are most alike, and how alike that is (1.0 the same sound, 0 nothing in common). ALIKE,
    not loudest: beside a swell a note agrees with itself more loudly one period off.
    Over the `wide` speakers (all of them when not said)."""
    import deps  # noqa: F401 — numpy, from the engine's own site-packages
    import numpy as np
    heard = np.asarray(heard, dtype=np.float64)
    fill = np.asarray(fill, dtype=np.float64)
    if wide is not None:
        heard, fill = heard[:, wide], fill[:, wide]
    n = len(fill)
    size = 1
    while size < len(heard) + n:
        size *= 2
    total = np.zeros(2 * reach + 1)
    for c in range(fill.shape[1]):
        spec = np.fft.rfft(heard[:, c], size) * np.conj(np.fft.rfft(fill[:, c], size))
        total += np.fft.irfft(spec, size)[:2 * reach + 1]
    run = np.concatenate(([0.0], np.cumsum((heard ** 2).sum(axis=1))))
    power = np.maximum(run[n:n + 2 * reach + 1] - run[:2 * reach + 1], 0.0) * (fill ** 2).sum()
    # Where next to nothing is heard, nothing is alike.
    alike = np.where(power > 1e-9 * power.max(), total / np.sqrt(np.maximum(power, 1e-300)), 0.0)
    k = int(np.argmax(alike))
    return k - reach, float(alike[k])


# A gap says where the track sits only when it plainly holds its fill.
SURE = 0.9
# How many gaps are asked. The delay is the decoder's, one number for the whole track.
LAG_GAPS = 24


def track_lag(found):
    """PURE. The track's delay from [(lag, sureness)]: what most of the gaps that plainly
    hold their fill agree on, or None when none does."""
    votes = {}
    for lag, sure in found or []:
        if sure >= SURE:
            votes[lag] = votes.get(lag, 0) + 1
    if not votes:
        return None
    return max(sorted(votes), key=lambda lag: votes[lag])


def removed(film, new):
    """PURE. What of the film's own sound of a scene ([n, C]) is NOT in the sound made for it:
    speaker by speaker, the film less the new sound, less what of that still goes with the new
    sound. What is left is what the scene was muted for, and what a leak is looked for by."""
    import deps  # noqa: F401
    import numpy as np
    film, new = np.asarray(film, dtype=np.float64), np.asarray(new, dtype=np.float64)
    gone = film - new
    power = (new ** 2).sum(axis=0)
    share = np.divide((gone * new).sum(axis=0), power, out=np.zeros_like(power), where=power > 0)
    return gone - share * new


def gap_verdict(heard, fill, taken, lag, reach=LAG_REACH, wide=None):
    """PURE. What one filled gap of the edition holds. `fill` and `taken` are [n, C]: the
    fill that was kept and the film's own sound, for the same n samples. `heard` is the
    edition there, [n + 2*reach, C], cut `reach` early, and `lag` is the track's delay.

    THE DELAY IS THE TRACK'S, NEVER LOOKED FOR IN THE GAP BEING JUDGED: a gap that does not
    hold its fill agrees with it nowhere, and the best of nowhere is some stretch of the
    loud film beside it (found by this module's first tests, 2026-12-28).

    residual_db: what is in the gap that is not the fill, against the fill, on the `wide`
    speakers.
    leak_db: how loud the film's own sound from that time is in what is not the fill: the
    share of a speaker's own sound found there times that sound's loudest sample, for the
    speaker where that is most. SPEAKER BY SPEAKER, because a word is in the centre: pooled
    with loud music left and right, a word back in the centre alone read 20 dB under itself.
    of_film: how much of what is not the fill is the film's own sound, 0 to 1.
    peak_db / other_db: the loudest sample of the gap, and of what is not the fill (wide)."""
    import deps  # noqa: F401
    import numpy as np
    heard = np.asarray(heard, dtype=np.float64)
    fill = np.asarray(fill, dtype=np.float64)
    taken = np.asarray(taken, dtype=np.float64)
    n = len(fill)
    lag = max(-reach, min(reach, int(lag)))
    here = heard[reach + lag:reach + lag + n]
    rest = here - fill
    cols = list(range(fill.shape[1])) if wide is None else list(wide)
    f_pow, r_pow = float((fill[:, cols] ** 2).sum()), float((rest[:, cols] ** 2).sum())
    leak, share, found = 0.0, 0.0, 0.0
    for c in range(taken.shape[1]):
        t_pow = float((taken[:, c] ** 2).sum())
        if t_pow <= 0:
            continue
        dot = float((rest[:, c] * taken[:, c]).sum())
        part = abs(dot) / t_pow
        found += dot * dot / t_pow
        level = part * float(np.abs(taken[:, c]).max())
        if level > leak:
            leak, share = level, part
    all_rest = float((rest ** 2).sum())
    return {"lag": lag,
            "residual_db": round(_db(r_pow / f_pow) if f_pow > 0 else 0.0, 1),
            "share": round(share, 6),
            "of_film": round(found / all_rest, 4) if all_rest > 0 else 0.0,
            "leak_db": round(_db(leak ** 2), 1),
            "peak_db": round(_db(float(np.abs(here).max()) ** 2) if here.size else FLOOR_DB, 1),
            "other_db": round(_db(float(np.abs(rest[:, cols]).max()) ** 2)
                              if rest.size else FLOOR_DB, 1)}


def gap_ok(v, silent_db, residual_db=RESIDUAL_DB):
    """PURE. (ok, why not). A filled gap passes when it is the fill and nothing of the film:
    the film's own sound from that time is under a mute's own limit in it, and what is not
    the fill is the codec's error (or as quiet as a mute). A gap that is simply silent
    passes as any mute does."""
    if v["peak_db"] <= silent_db:
        return True, ""
    other = v["residual_db"] > residual_db and v["other_db"] > silent_db
    film = v["leak_db"] > silent_db
    # Either one refuses. The reason is the film's sound unless the gap plainly holds
    # something else, which reads as a little of the film by chance.
    if film and (not other or v.get("of_film", 1.0) >= OF_FILM):
        return False, "has the film's own sound in it (%.1f dB)" % v["leak_db"]
    if other or film:
        return False, "is not the fill made for it (%.1f dB apart)" % v["residual_db"]
    return True, ""


def _read(path, n_channels, start, count):
    """`count` frames of a float file from frame `start`, as [count, C]. Past the end of the
    file is the end of the track: silence."""
    import deps  # noqa: F401
    import numpy as np
    out = np.zeros((count, n_channels), dtype=np.float32)
    if count <= 0:
        return out
    with open(path, "rb") as f:
        f.seek(int(start) * n_channels * 4)
        got = np.frombuffer(f.read(count * n_channels * 4), dtype="<f4")
    got = got[:len(got) - len(got) % n_channels].reshape(-1, n_channels)
    out[:len(got)] = got
    return out


def _by_the_second(lo, hi, rate):
    """PURE. [lo, hi) in equal pieces of JUDGED_S at most."""
    n = max(1, int(-(-(hi - lo) // int(JUDGED_S * rate))))
    cuts = [lo + (hi - lo) * k // n for k in range(n + 1)]
    return list(zip(cuts[:-1], cuts[1:]))


def windows(rec, start_guard, end_guard, min_s):
    """PURE. ([{"index", "lo", "hi", "at"}], too_short, uncovered): where each filled gap is
    listened to, in samples, inside the same guards a silent mute is; how many are too short
    to listen inside; and the indexes of those whose fill does not reach across what is
    listened to (a fault: the rest of that mute would go unheard).

    JUDGED_S at a time, a word's gap too: a marked word nobody found is muted for its slot, 6 to
    59 s, and MEASURED 2026-12-29 0.4 s of the film's own sound back in one passed from 6 s on,
    20 dB under itself. (In one piece a minute of it was also a gigabyte in the engine.)

    Then every piece of a scene's new sound, or of a generated voice in a silent one (no
    "scene" in it), from end to end. The guards
    are kept only where the piece ends in something else; where it runs into the next piece
    there is no edge and nothing is skipped."""
    rate = int(rec.get("rate") or RATE)
    out, short, uncovered = [], 0, []
    for i, g in sorted(filled(rec).items()):
        a, b = float(g["span"][0]) + start_guard, float(g["span"][1]) - end_guard
        if b - a < min_s:
            short += 1
            continue
        lo, hi = int(round(a * rate)), int(round(b * rate))
        at = g.get("at") or [0, 0]
        if lo < at[0] or hi > at[1]:
            uncovered.append(i)
            continue
        out += [{"index": i, "lo": p, "hi": q, "at": list(at), "offset": int(g["offset"])}
                for p, q in _by_the_second(lo, hi, rate)]
    words = len(rec.get("gaps") or [])
    beds = [(words + i, b) for i, b in enumerate(rec.get("beds") or []) if b.get("filled")]
    starts, ends = set(b["at"][0] for _i, b in beds), set(b["at"][1] for _i, b in beds)
    for i, b in beds:
        lo = b["at"][0] + (0 if b["at"][0] in ends else int(round(start_guard * rate)))
        hi = b["at"][1] - (0 if b["at"][1] in starts else int(round(end_guard * rate)))
        if hi - lo < min_s * rate:
            short += 1
            continue
        out += [{"index": i, "lo": p, "hi": q, "at": list(b["at"]), "offset": int(b["offset"]),
                 "scene": b.get("scene")} for p, q in _by_the_second(lo, hi, rate)]
    return out, short, uncovered


def listen(path, rec, silent_db, start_guard, end_guard, min_s, work_dir, ffmpeg=None,
           abort=None, audio_index=0, edition_channels=None):
    """(report, error). Every filled gap of the edition at `path`, heard and judged.
    error is None, "cancelled", or why nothing could be judged (which fails the gate)."""
    ffmpeg = ffmpeg or versions.FFMPEG
    wins, short, uncovered = windows(rec, start_guard, end_guard, min_s)
    report = {"ok": True, "gaps": len(wins), "too_short": short, "bad": [], "bad_count": 0,
              "bad_indexes": [], "worst_residual_db": None, "worst_leak_db": None, "lags": []}
    if uncovered:
        return report, ("%d fill(s) do not reach across the mute they were made for"
                        % len(uncovered))
    if not wins:
        return report, None
    names = rec.get("channels") or []
    c_n, full_range = len(names), wide(names)
    if edition_channels is not None and int(edition_channels) != c_n:
        return report, ("the edition's track has %s speakers and its fills were made for %d"
                        % (edition_channels, c_n))
    taken_ranges = [tuple(r) for r in rec.get("taken_ranges") or []]
    film_ranges = [tuple(r) for r in rec.get("film_ranges") or []]
    ranges = frame_ranges([(w["lo"] - LAG_REACH, w["hi"] + LAG_REACH) for w in wins])
    heard_path = os.path.join(work_dir, "heard.f32")
    try:
        r = procs.run_capture(build_hear_command(ffmpeg, path, audio_index, ranges, heard_path),
                              abort=abort)
    except (subprocess.SubprocessError, OSError) as e:
        return report, "could not listen to the edition: %s" % e
    try:
        if r.aborted:
            return report, "cancelled"
        if r.returncode != 0:
            return report, "could not listen to the edition: %s" % (
                (r.stderr or "").strip()[-200:] or "ffmpeg failed")
        def blocks(w):
            n, scene = w["hi"] - w["lo"], w.get("scene") is not None
            where = kept_run(ranges, w["lo"] - LAG_REACH, w["hi"] + LAG_REACH)
            source = kept_run(film_ranges if scene else taken_ranges, w["lo"], w["hi"])
            if where is None or source is None:
                raise ValueError("a filled gap could not be found in what was kept of it")
            fill = _read(rec["fills"], c_n, w["offset"] + (w["lo"] - w["at"][0]), n)
            film = _read(rec["film"] if scene else rec["taken"], c_n, source[0], n)
            # Of a scene, what must not be there is what was TAKEN OUT of it: the room is in
            # the film's own sound and in the new one, and belongs in both.
            return _read(heard_path, c_n, where[0], where[1]), fill, removed(film, fill) if scene else film

        try:
            step = max(1, len(wins) // LAG_GAPS)
            lag = track_lag([best_lag(h, f, LAG_REACH, full_range)
                             for h, f, _t in (blocks(w) for w in wins[::step][:LAG_GAPS])])
            report["lags"] = [] if lag is None else [lag]
            residuals, leaks = [], []
            for w in wins:
                heard, fill, taken = blocks(w)
                # No gap says where the track sits: every one is judged where it was asked
                # for, and a gap that holds its fill nowhere near there fails as it should.
                v = gap_verdict(heard, fill, taken, lag or 0, wide=full_range)
                ok, why = gap_ok(v, silent_db)
                residuals.append(v["residual_db"])
                leaks.append(v["leak_db"])
                if not ok:
                    report["bad"].append(dict(v, index=w["index"], why=why, scene=w.get("scene"),
                                              at=round(w["lo"] / float(rec.get("rate") or RATE), 3)))
        except (OSError, ValueError, KeyError, TypeError) as e:
            return report, "a fill could not be read back: %s" % e
        report.update(ok=not report["bad"], worst_residual_db=max(residuals),
                      worst_leak_db=max(leaks))
        report["bad"].sort(key=lambda b: -b["leak_db"])
        report["bad_indexes"] = sorted(set(b["index"] for b in report["bad"]))
        report["bad_count"] = len(report["bad_indexes"])
        report["bad"] = report["bad"][:10]
        return report, None
    finally:
        discard(heard_path)
