#!/usr/bin/python3
"""What is said behind a silent black screen, SAID there, in the voice of who says it.

The user's rule of 2026-12-28: wherever a subtitle would be read without a voice, the character says
it instead, in a generated voice. Before that, of a sex scene: what matters to the story is said
again in that character's voice, at its time and without anything sexual in the way it is said,
and only while the screen is black.

So the captions of a black screen whose sound is off (pass2.spoken_for: spoken.lines on
spoken.where_silent, worded for the level by lineword.fit) are what is spoken, word for word, and
nothing else is: this module chooses no words. A caption that is spoken is no longer printed. A
line that could not be made well enough keeps its caption.

HOW. This side turns captions into lines (`utterances`: two people in one caption are two lines, a
sentence over two captions is one), decodes the film's dialogue speaker THROUGH the word mutes and
hands both to worker/lib/run_voice.py, which hears who says each line, takes a few calm seconds of
that voice from elsewhere in the film, says the line with it (worker/lib/f5.py) and hears it back:
the right words, the same person, calm, in its time. What fails is not used.

NOTHING FROM THE TIME OF A SWEAR WORD is ever used (the user's rule, 2026-12-27). The worker's copy of the film is silent there, and it is told the
times as well (`never`), so no sample touches one.

NEVER A GATE. No model, no card, a worker that fails: (None, why), and the edition has its captions
as before.

WHAT IT LEAVES, for the sound step: <edition>/voice/<level>/voices.f32, mono 48 kHz 32-bit float, the
lines one after another at the level of the dialogue speaker, and voices.json:
    {"rev", "settled", "identity", "key", "base", "level", "rate": 48000, "samples", "lines": [{"id", "kind", "captions",
     "start_frame", "end_frame", "lo", "hi", "frames", "offset", "text", "who", "ok", "why", "take", "sha256",
     "times", "shots", "turn"}]}
`lo`/`hi` are samples of the film at 48 kHz and `frames` the frames they touch, `offset` the first
sample in voices.f32 (hi - lo of them), `mute` the mute of a word that goes on beyond it (widened), `take` how it was made (sample, seed, what is heard in it),
`kind` a line, a word in its mute or a line of a long mute (LINE, WORD, LONG).
Only lines with "ok" are heard.

IT IS KEPT (docs/NEW-AUDIO.md: a picture may be made to fit it later). One folder a level, and a take that passed is used again as
it is, sample for sample, until its words, its time, the model or a word muted since says otherwise
(`keepable`)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import wave
from fractions import Fraction

import cancel
import captions
import card
import channels
import describe
import describe
import dialogue
import lastlisten
import lexicon
import models
import plan as plan_mod
import procs
import render
import soundfill
import spoken
import timing
import turns
import versions
import wordplace
import worker

# Bumped when the same lines would be said differently: a kept answer of another revision is not
# used.
VOICE_REV = 3
# Bumped when words are chosen, heard or judged differently: the takes that passed stay, every other line
# is asked again, once (standing).
SETTLED = 5

MODEL_DIR = os.path.expanduser("~/discretion/worker/voice")
FETCH_HINT = "cd ~/discretion/worker/lib && ../.venv/bin/python fetch_voice.py"
LEXICON = os.path.expanduser("~/.expurgate/lexicon.json")
DIR_NAME, FILE_NAME, SOUND_NAME = "voice", "voices.json", "voices.f32"
FILM_NAME = "film.s16"
WHO_NAME = "who.s16"            # what the voiceprint alone may hear; gone with the film's when the step ends
FOR_EVER_S = 1e6

SCHEMA = 1                      # of the worker's answer (run_voice.SCHEMA)
RATE = 48000                    # of the lines and of every sample number here
SAMPLE_RATE = 24000             # of the film as the worker hears it: what the voice model speaks at

# What a row of voices.json is: a line said behind a silent black screen, a clean word that stands
# in its mute and fills it (cleanword.py), or a line of a mute far longer than its word (longmute.py).
LINE, WORD, LONG = "line", "word", "long"

# A sentence that goes on in the next caption is said once through: the caption does not end it
# and the next is up within this long.
GOES_ON_S = 0.6
# But no longer than a breath or two: the model says a long line worse than two short ones.
JOINED_CHARS = 160
# Between one line's room and the next one's start.
BETWEEN_S = 0.08
# A sample keeps this far from a muted word: a mute ends a little before a word's last sound can.
KEEP_OFF_S = 0.25
# A clean word may be this much longer than its mute at either end: a word of the film that the mute cut in half is said
# whole, and what the film has left of it is silent then (widened; the worker's OVER_S).
OVER_S = 0.3
# A piece of the film that ends (or begins) this close to a mute stops there in mid-sentence.
TOUCHES_S = 0.5

# What the voice model wants free on the graphics card.
CARD_MIB = 5000
TRIES = 3
NOTHING = "nothing came back for it"
STOPPED, BROKE = "the voices stopped", "it could not be made"           # run_voice._try says the second
LIKE_A_LISTED_WORD = "it sounds like a muted word in the finished film"
LEARNED_FROM_A_SWEAR_WORD = "a swear word that is not muted is heard in what its voice was learned from"
YOUNG = "somebody young is in it"

_ENDS = re.compile(r"[.!?\u2026\u2014-][\"'\u201d\u2019)]*\s*$")
_TWO = re.compile(r"(?m)^\s*-\s+")
_BREAK = re.compile(r"\s*(?:\u2014|--+|\u2026|\.{2,})+\s*")
_SMALL_L = re.compile(r"\bl(?=[fnst]\b)")


# --- captions into lines ----------------------------------------------------------------

def speakable(text):
    """PURE. A caption's words as they are said: one line, a muted word's dash (spoken.MASK) and a
    sentence that breaks off as a break in it, and the subtitle reader's small l for a capital I
    ("lf they find us") put right where no English word has one. "" with no word in it."""
    text = " ".join(_TWO.sub("", str(text or "")).split())
    text = _SMALL_L.sub("I", text)
    text = _BREAK.sub("... ", text)
    text = re.sub(r"\.\.\. ([,.;:!?])",
                  lambda m: "..." if m.group(1) in ",.;:" else m.group(1), text)
    text = text.strip()
    return text if re.search(r"[A-Za-z0-9]", text) else ""


def _shouts(text):
    """PURE. Are the words of this caption all in capitals, and more than one?"""
    words = re.findall(r"[^\W\d_]{2,}", " ".join(dialogue.rows(text)))
    return len(words) > 1 and all(w == w.upper() for w in words)


def in_sentences(rows, film):
    """PURE. The captions `rows` with those written all in capitals written as sentences: the voice model
    spells capitals out, a letter at a time. `film` is every caption there is: where most are in
    capitals a "NO!" is too. A word without a vowel ("TV") stays."""
    said = [c.get("text") for c in film or [] if isinstance(c, dict)]
    said = [t for t in said if len(re.findall(r"[^\W\d_]{2,}", " ".join(dialogue.rows(t)))) > 1]
    loud = 2 * sum(_shouts(t) for t in said) > len(said)
    out = []
    for r in rows or []:
        text = str(r.get("text") or "") if isinstance(r, dict) else ""
        if text != text.upper() or not (loud or _shouts(text)):
            out.append(r)
            continue
        lines = [(m.group() if m else "", dialogue.unnamed(l)) for l in dialogue.rows(text) for m in [_TWO.match(l)]]
        text = "\n".join(dash + re.sub(
            r"[^\W\d_]+", lambda m: m.group() if len(m.group()) > 1 and not re.search(
                r"[AEIOUY\u00c0-\u00de]", m.group()) else m.group().lower(), l.strip()) for dash, l in lines)
        text = re.sub(r"(^|[.!?\u2026][\"'\u201d]?\s+|\n-\s+|^-\s+|[\"\u201c])([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), text)
        out.append(dict(r, text=re.sub(r"\bi\b", "I", text)))
    return out


def utterances(rows, quiet, rate, cues=None, words=None):
    """PURE. [{"id", "captions", "start_frame", "end_frame", "lo", "hi", "said", "text"}]: the
    lines to say. `rows` are the captions (spoken.lines, worded by lineword.fit), `quiet` the
    stretches that are black with the sound off ([{"start_frame", "end_frame"}]). `cues`, the film's own
    captions, and `words`, what the first pass heard, say whose time in a caption is whose (turns.py).

    `lo`..`hi` is the room a line has, in samples: from when its caption comes up to the next line
    or to the end of the silence, whichever is first. A line may well take longer than its caption
    was up, and never sounds where the film is heard. `said` is [a, b] seconds where the film says
    it, which is where its voice is heard, and nobody else's: "turn" has it again where the caption is two
    people's."""
    def seconds(frame):
        return float(Fraction(int(frame)) / Fraction(rate))

    spans = sorted((int(q["start_frame"]), int(q["end_frame"])) for q in quiet or [])

    def silence(frame):
        return next(((lo, hi) for lo, hi in spans if lo <= frame < hi), None)

    out = []
    for r in sorted(rows or [], key=lambda r: (r["start_frame"], r["end_frame"])):
        where = silence(r["start_frame"])
        parts = turns.people(r.get("text"))
        if where is None or not any(speakable(p) for p in parts):
            continue
        a, b = seconds(r["start_frame"]), seconds(r["end_frame"])
        for t in turns.of(parts, a, b, cues, words):
            join(out, {"captions": [r["id"]], "raw": t.text, "said": list(t.own), "from": t.begin, "where": where,
                       "until": seconds(where[1]), "alone": t.alone, "start_frame": r["start_frame"],
                       "end_frame": r["end_frame"]})
    return with_room(out, "v")


def join(parts, new):
    """Add what one person says in one caption to `parts`: to the last of them where that is a sentence
    which goes on in it, else as a line of its own. `where` is the silence they are in, `from` and
    `until` the seconds a line may begin and has to end, `alone` that the caption is one person's."""
    last = parts[-1] if parts else None
    if (new["alone"] and last and last["alone"] and last["where"] == new["where"]
            and not _ENDS.search(last["raw"]) and new["said"][0] - last["said"][1] <= GOES_ON_S
            and len(last["raw"]) + len(new["raw"]) < JOINED_CHARS):
        last["raw"] += " " + new["raw"]
        last["said"][1], last["end_frame"] = new["said"][1], new["end_frame"]
        last["captions"] += new["captions"]
        last["late"] = new.get("late")
    elif speakable(new["raw"]):
        parts.append(new)


def with_room(parts, name):
    """PURE. The lines of `join`'s parts, each with the time it may take: up to the next one or to the end
    of the silence, whichever is first. A part that is "late" is the first half of what the film says
    on from there, and ends where the silence does."""
    lines = []
    for i, u in enumerate(parts):
        end = u["until"]
        if i + 1 < len(parts) and parts[i + 1]["where"] == u["where"]:
            end = min(end, parts[i + 1]["from"] - BETWEEN_S)
        lines.append({"id": "%s%04d" % (name, i + 1), "captions": u["captions"],
                      "start_frame": u["start_frame"], "end_frame": u["end_frame"],
                      "lo": int(round(u["from"] * RATE)), "hi": int(round(end * RATE)),
                      "said": [round(u["said"][0], 3), round(u["said"][1], 3)],
                      "text": speakable(u["raw"])})
        if u.get("late") and end == u["until"]:
            lines[-1]["late"] = True
        if not u["alone"]:
            lines[-1]["turn"] = lines[-1]["said"]
    return lines


def word_lines(sentences):
    """PURE. The clean words of cleanword.sentences as rows like `utterances`': one a mute."""
    return [{"id": g["id"], "kind": WORD, "captions": [], "start_frame": g["start_frame"],
             "end_frame": g["end_frame"], "lo": g["lo"], "hi": g["hi"], "text": g["word"], "of": s["of"]}
            for s in sentences or [] for g in s["gaps"]]


def _near_a_mute(a, b, never, off=KEEP_OFF_S):
    return any(a < q + off and b > p - off for p, q in never or [])


def talk(cues, words, track, never):
    """PURE. [{"a", "b", "text"}] in seconds: everything the film says, by who can be a sample of
    whose voice. The captions of the track the lines came from (spoken.lines' info; the one that says
    the most where there were none), or the transcript as captions for a film without subtitles. NOTHING within KEEP_OFF_S of a time in
    `never` (the muted words) is in it."""
    return [dict((k, t[k]) for k in ("a", "b", "text")) for t in sorted(
        everybody(cues, words, track, never), key=lambda t: (t["a"], t["b"])) if not t["near"]]


def everybody(cues, words, track, never):
    """PURE. Every turn of the film's talk in order, the muted ones too: [{"a", "b": where it is spoken, "begin", "end":
    its caption's time or its part of it, "text", "cap": which caption, "of": how many people that has, "dash",
    "near": too near a mute to learn from}]. Who says a line that is muted is told by the talk round it."""
    track = track or spoken.pick_track(cues, [(0, FOR_EVER_S * 100)])
    if track in (None, "transcript"):
        rows = spoken.from_words(words)
    else:
        rows = [c for c in cues or [] if isinstance(c, dict) and c.get("track") == track]
    out = []
    for n, c in enumerate(rows):
        try:
            a, b = float(c["start_cs"]) / 100.0, float(c["end_cs"]) / 100.0
        except (KeyError, TypeError, ValueError):
            continue
        said = spoken.said(c.get("text"))
        if b <= a or not said:
            continue
        two = turns.people("\n".join(spoken.said(c.get("text"), noises=True)))
        # A "Yes." of one of two is no line to say, but somebody says it. A part whose time is not known stays
        # in too, without any: nobody is learned from what lies on both sides of it as if they went on.
        for t in turns.of(two if len(two) == 2 else [" ".join(said)], a, b, None, words):
            if speakable(t.text):
                out.append({"a": round(t.own[0], 3), "b": round(t.own[1], 3), "text": speakable(t.text),
                            "begin": round(t.begin, 3), "end": round(t.end, 3), "cap": n, "of": len(two) if len(two) == 2 else 1,
                            "dash": str(c.get("text") or "").lstrip().startswith("-"),
                            "near": _near_a_mute(t.begin, t.end, never)})
    return sorted(out, key=lambda t: (t["begin"], t["end"]))


# --- the film's dialogue, for the worker --------------------------------------------------

def build_decode_command(ffmpeg, src, audio_index, layout, n_channels, word_spans, out_path,
                         clock=None, listen=None):
    """PURE. The track's dialogue speaker (all of it folded to one where it has none), through the
    word mutes, as 16-bit mono at SAMPLE_RATE. The mutes come BEFORE the change of rate and on the
    edition's own regrouped frames (channels.gate), so what is silent in the edition is silent
    here. `clock` (the track's own, pass2.run) puts it all on the picture's clock. `listen`, (spans,
    path), is a second file from the same reading, silent everywhere but in those spans: what the
    voiceprint alone may hear of a long mute (longmute.listen)."""
    names = channels.channel_names(layout, n_channels)
    centre = channels.CENTRE in (names or ()) and len(names) > 1

    steady, tracks = render.one_kind(audio_index, *[render.AS_IT_IS] * (2 if listen else 1)) if clock else ([], [])

    def heard_through(mutes, path, label):
        chain = [clock, channels.REGROUP, channels.gate(mutes),
                 "pan=mono|c0=%s" % channels.CENTRE if centre else "aformat=channel_layouts=mono",
                 "aresample=%d" % SAMPLE_RATE]
        chain, out = ",".join(c for c in chain if c), ["-c:a", "pcm_s16le", "-f", "s16le", path]
        if tracks:
            return ["-filter_complex", tracks.pop(0) + chain + label, "-map", label] + out
        return ["-map", "0:a:%d" % int(audio_index or 0), "-vn", "-sn", "-dn", "-af", chain] + out
    return [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + (
        ["-copyts"] if clock else []) + ["-i", src] + steady + (
            heard_through(all_but(listen[0]), listen[1], "[long]") if listen else []) + heard_through(
                word_spans, out_path, "[said]")


def all_but(spans):
    """PURE. [(start, end)] seconds: everything but `spans`, to the end of any film."""
    out, at = [], 0.0
    for a, b in sorted((float(a), float(b)) for a, b in spans):
        if a > at:
            out.append((at, a))
        at = max(at, b)
    return out + [(at, FOR_EVER_S)]


# --- the model on this machine ------------------------------------------------------------

def model_ready(model_dir=None):
    """(ok, why). Is the voice folder whole, each file at its manifest's size? Sizes only: the
    checksums are fetch_voice's to prove."""
    model_dir = model_dir or MODEL_DIR
    doc = describe.manifest(model_dir)
    if doc is None:
        return False, "the voice model is not in %s (no %s): %s" % (
            model_dir, describe.MANIFEST, FETCH_HINT)
    missing = []
    for f in doc["files"]:
        try:
            whole = os.path.getsize(os.path.join(model_dir, f["name"])) == int(f["bytes"])
        except (OSError, KeyError, TypeError, ValueError):
            whole = False
        if not whole:
            missing.append(str(f.get("name") if isinstance(f, dict) else f))
    if missing:
        return False, "the voice model in %s is not whole (%s): %s" % (
            model_dir, ", ".join(missing[:4]), FETCH_HINT)
    return True, ""


def identity(model_dir=None):
    """What a line depends on besides the film: which model, and this module's revision."""
    return "%s/r%d" % (describe.model_name(describe.manifest(model_dir or MODEL_DIR)), VOICE_REV)


def made_by():
    """What an edition with voices is known by (pass2.voicing): what made them, and the rules they were judged by. A film
    that would be asked again (standing) is no finished one."""
    return "%s/s%d" % (identity(), SETTLED)


def listener():
    """The model that names sounds (CED), which hears whether a line came out calm; None without
    it."""
    ok, _why = models.verify("ced-base", deep=False)
    return models.model_path("ced-base") if ok else None


def aligner():
    """The model that knows letters (wordplace.py): it says which words the film still says beside a mute, and
    whether a take says its own. None without it."""
    return wordplace.MODEL_DIR if os.path.exists(os.path.join(wordplace.MODEL_DIR, wordplace.WEIGHTS)) else None


# --- what came back -----------------------------------------------------------------------

def _slip(text, heard, lx):
    """PURE. Is a word of the list heard in the line that is not in its text?"""
    if lx is None:
        return False
    mine = set(lexicon.normalize(w) for w in str(text).split())
    return any(lx.match_any(w) for w in (lexicon.normalize(w) for w in str(heard or "").split())
               if w and w not in mine)


def hidden(words, never, lx):
    """PURE. [(what word it is, the seconds its mute begins and ends)]: each listed word of the film whose
    edges are measured in the sound (`placed`, wordplace.py) and lie inside the muted seconds `never`."""
    mutes = []
    for a, b in sorted(never or []):
        if mutes and a <= mutes[-1][1]:
            mutes[-1][1] = max(b, mutes[-1][1])
        else:
            mutes.append([a, b])
    return [(lx.match(w["text"])[2], a, b) for w in words or [] if w.get("placed") and lx.match(w.get("text"))
            for a, b in mutes if a <= w["start_cs"] / 100.0 and w["end_cs"] / 100.0 <= b]


def _mutes(word, lx, level, plan=None):
    """PURE. Does this edition mute the word? Asked of the plan, as the map's own cards are: what was switched by
    hand counts before the level's table."""
    return any(not (len(r) > 4 and r[4]) and lastlisten._muted(r, plan, lx, level or "PG")
               for r in lx.flagged([{"text": word}], lexicon.EVERY))


def _sworn(info, lx, level, film=(), plan=None):
    """PURE. Does the worker hear a word this edition mutes in the sound a voice was learned from: a line's
    sample, or the sentence round a word's mute? A mute there would have been silence, so nobody
    knows of it: the subtitles, VidAngel and the first pass may all miss one (Pulp Fiction, 2:18:44).
    But what stops at a mute stops in mid-sentence, and a listener ends it with the word that is muted
    there. So one of `film` (hidden) explains ONE such word, heard in a piece that reaches up to its
    mute: the last listen's rule (lastlisten.judge), measured on 58 words."""
    if lx is None:
        return False
    left, at = list(film), info.get("learned_at") or []
    for n, text in enumerate(info.get("learned") or []):
        for r in lx.flagged([{"text": w} for w in str(text).split()], lexicon.EVERY):
            if len(r) > 4 and r[4] or not lastlisten._muted(r, plan, lx, level or "PG"):
                continue
            mine = [f for f in left if n < len(at) and f[0] == lx.match(r[1]["text"])[2]
                    and min(abs(f[1] - at[n][1]), abs(at[n][0] - f[2])) <= TOUCHES_S]
            if not mine:
                return True
            left.remove(mine[0])
    return False


def settle(lines, answer, size, lx=None, level=None, film=(), plan=None):
    """PURE. The rows of voices.json: each line with what the worker made of it. `size` is how
    many samples voices.f32 holds. A line is spoken only when it is all there and inside its room,
    and when nothing in it was heard as a word of the list `lx` that is not in its text, nor a word that
    `level` with its `plan` mutes in what its voice was learned from (_sworn, which asks `film`).
    A caption is heard whole or read whole: where one of its lines cannot be said, the others that
    share it are not said either."""
    got = dict((g.get("id"), g) for g in (answer or {}).get("lines") or [] if isinstance(g, dict))
    out = []
    for u in lines:
        g = got.get(u["id"]) or {}
        row = dict((k, u[k]) for k in ("id", "captions", "start_frame", "end_frame", "text"))
        row["kind"] = u.get("kind") or LINE
        row.update((k, u[k]) for k in ("late", "turn") if u.get(k))
        info = g.get("info") or {}
        ok, why = bool(g.get("ok")), str(g.get("why") or "")
        lo, hi, at = u["lo"], u["hi"], None
        if ok:
            try:
                lo, hi, at = int(g["lo"]), int(g["hi"]), int(g["offset"])
            except (KeyError, TypeError, ValueError):
                ok, why = False, "it came back without its place"
        if ok and not _fits(u, row["kind"], lo, hi):
            ok, why = False, "it does not fit its time"
        if ok and not (0 <= at and at + hi - lo <= size):
            ok, why = False, "its sound is not all there"
        if ok and _slip(info.get("said") or u["text"], info.get("heard"), lx):
            ok, why = False, "it could be heard as a word this edition mutes"
        if ok and _sworn(info, lx, level, film, plan):
            ok, why = False, LEARNED_FROM_A_SWEAR_WORD
        if not ok:
            lo, hi, at, why = u["lo"], u["hi"], None, why or NOTHING
        row.update(lo=lo, hi=hi, offset=at, who=g.get("who"), ok=ok, why="" if ok else why,
                   take=info if ok else {})
        if ok and row["kind"] == WORD and (lo, hi) != (u["lo"], u["hi"]):
            row["mute"] = [u["lo"], u["hi"]]
        if not ok:                              # what its takes were heard as, to see why
            row["failed"] = info
        if row["kind"] == WORD:                 # and where the whole sentence it stands in is
            row.update(of=u["of"], around=info.get("around") if ok else None)
        out.append(row)
    while True:
        unsaid = set(c for r in out if not r["ok"] for c in r["captions"])
        more = [r for r in out if r["ok"] and unsaid & set(r["captions"])]
        if not more:
            return out
        for r in more:
            r.update(ok=False, offset=None, why="the other line of its caption could not be said")


def _fits(u, kind, lo, hi):
    """PURE. Is what goes from `lo` to `hi` inside the room of the line `u`? A word fills its mute, and goes on for
    OVER_S at the most."""
    if kind != WORD:
        return u["lo"] <= lo < hi <= u["hi"]
    more = int(OVER_S * RATE)
    return u["lo"] - more <= lo <= u["lo"] and u["hi"] <= hi <= u["hi"] + more


def widened(spans, rec, full=()):
    """PURE. The word mutes [(start_s, end_s)] of the sound: the map's `spans`, row for row, each as far as a word that
    is said in it goes (`rec`: ensure's). None grows up to another or to one of the `full` mutes: there it stays as it
    is, and the word, which has no room then, is not said (soundfill.say)."""
    out, hair = list(spans), 0.5 / RATE
    for r in (rec or {}).get("lines") or []:
        if not (r.get("ok") and r.get("mute")):
            continue
        (a, b), lo, hi = [t / float(RATE) for t in r["mute"]], r["lo"] / float(RATE), r["hi"] / float(RATE)
        for i, (p, q) in enumerate(out):
            if p <= a + hair and b <= q + hair:
                new = (min(p, lo) if r["lo"] < r["mute"][0] else p, max(q, hi) if r["hi"] > r["mute"][1] else q)
                if not any(x <= new[1] + hair and new[0] <= y + hair for x, y in out[:i] + out[i + 1:] + list(full)):
                    out[i] = new
                break
    return out


def _spoken_whole(fills):
    """PURE. The lines of a track's fill record that are heard from their start to their end (soundfill.voice_summary)."""
    return [l for l in (fills or {}).get("lines") or [] if soundfill.voice_summary(dict(fills, lines=[l]))["spoken"]]


def made_with(spans, fills):
    """PURE. The word mutes a track was made with, by its fill record: the map's `spans`, and where a row is longer
    its own, if a line that is heard is the reason: all that was added is said, and it is OVER_S at the most. Else the
    map's, and the record is not this edition's to whoever holds it against them. The gates go by this."""
    rows, near = [tuple(float(t) for t in g["span"]) for g in (fills or {}).get("gaps") or [] if g.get("span")], 1e-6
    said = [(l["lo"] / float(RATE), l["hi"] / float(RATE)) for l in _spoken_whole(fills)] if rows else []

    def told(lo, hi):
        return hi - lo <= near or hi - lo <= OVER_S + near and any(a <= lo + 1e-4 and hi <= b + 1e-4 for a, b in said)
    if len(rows) != len(spans) or not all(p <= a + near and b <= q + near and told(p, a) and told(b, q)
                                          for (p, q), (a, b) in zip(rows, spans)):
        return spans
    return rows


def only_spoken(rec, fills):
    """PURE. `rec` without the words that made their mutes longer and are not heard in the track with these `fills`: the
    film's half of the word beside each is to come back. `rec` itself when there is none."""
    heard = set(l.get("id") for l in _spoken_whole(fills))
    lost = [r["id"] for r in (rec or {}).get("lines") or [] if r.get("ok") and r.get("mute") and r["id"] not in heard]
    if not fills or not lost:
        return rec
    return dict(rec, lines=[dict(r, ok=False, why=soundfill.UNPROVEN) if r["id"] in lost else r for r in rec["lines"]])


def turned_down(lines, refused):
    """PURE. ({line id: how many of its takes were refused}, {line ids to be left out}). `refused` is what
    the last listen heard as a listed word in the finished sound (ensure). The text and where it
    begins say which line it was: its id counts the lines, and another mute moves them all."""
    takes, dropped = {}, set()
    for r in refused or []:
        for u in lines:
            if u["text"] == r.get("text") and r.get("lo") is not None and u["lo"] - (
                    int(OVER_S * RATE) if u.get("kind") == WORD else 0) <= r["lo"] < u["hi"]:
                takes.setdefault(u["id"], set()).add(r.get("sha256"))
                if r.get("drop"):
                    dropped.add(u["id"])
    return dict((i, len(t)) for i, t in takes.items() if i not in dropped), dropped


def _known_by(r):
    """What a line is found again by: its words, its sentence, and where it begins, or for one that
    ends with its time ("late") where that is, or for a word that is longer than its mute where that begins."""
    at = (r.get("mute") or [r.get("lo")])[0]
    return r.get("text"), r.get("hi") if r.get("late") else at, bool(r.get("late")), r.get("of")


def standing(lines, old, ident, same, dropped=(), sworn=lambda info: True):
    """PURE. {line id: {"why", "who", "info"}} of the lines that need no asking since the answer is no: the
    `dropped`, and what an earlier voices.json could not have said, with what its takes were heard as.
    All of those when it answers this `same` question, or a word whose sentence is the same; a line goes by
    the voices of the whole film. `sworn` says of what was heard whether this edition mutes a word of it: a word
    that was switched to stay is no reason any more. What only broke, was never reached, or was judged by other rules
    (SETTLED), is asked again."""
    out = {}
    if (old or {}).get("identity") == ident and old.get("settled") == SETTLED:
        had = dict((_known_by(r), r) for r in old.get("lines") or [] if not r.get("ok"))
        for u in lines:
            r = had.get(_known_by(u)) or {}
            why = r.get("why")
            if why == LEARNED_FROM_A_SWEAR_WORD and not same and not sworn(r.get("failed") or {}):
                continue
            if why and (same or u.get("of")) and not why.startswith((NOTHING, STOPPED, BROKE)):
                out[u["id"]] = {"why": why, "who": r.get("who"), "info": r.get("failed") or {}}
    out.update((i, {"why": LIKE_A_LISTED_WORD}) for i in dropped)
    return out


def keepable(lines, old, ident, never, letters=False):
    """PURE. [(line, its row in `old`)]: the takes of an earlier voices.json that are still the answer.
    The same words from the same moment by the same model, no longer than the room there is now; and
    a sample that touches no word muted since. A clean word is learned from its own sentence, so
    that has to be the same one, mutes and all ("of"); and who says the line of one of two people was asked of
    the very same stretch ("turn"). A line's sample was held against how its speaker sounds there ("theirs"),
    or it is asked for again: before that, one in four lines of a film had somebody else's voice. So is a clean word
    whose `letters` nobody asked for, where they can be, or whether the words beside it are "whole": it may have been
    asked for with a word that is not in its line, or stand beside half of one."""
    if (old or {}).get("identity") != ident:
        return []
    had = dict((_known_by(r), r) for r in old.get("lines") or [] if r.get("ok"))
    out = []
    for u in lines:
        r = had.get(_known_by(u))
        take = (r or {}).get("take") or {}
        by_these = (not letters or take.get("letters") and take.get("whole")) if (r or {}).get("kind") == WORD else "theirs" in take
        at = take.get("sample") if by_these else None
        lo, hi = (r or {}).get("mute") or ((r or {}).get("lo"), (r or {}).get("hi"))
        if at and r.get("turn") == u.get("turn") and u["lo"] <= lo and hi <= u["hi"] and (
                u.get("of") or not _near_a_mute(at[0], at[1], never)):
            out.append((u, r))
    return out


def printed(rows, lines):
    """PURE. The captions still to be drawn: those no line says."""
    said = set(c for r in lines or [] if r.get("ok") for c in r["captions"])
    return [r for r in rows or [] if r["id"] not in said]


def summary(lines):
    """PURE. {"of", "spoken", "left": {why: count}, "voices"} of the lines, and the first three of
    the clean words in "words" and of the lines of long mutes in "long"."""
    def count(rows):
        left = {}
        for r in rows:
            if not r["ok"]:
                left[r["why"]] = left.get(r["why"], 0) + 1
        return {"of": len(rows), "spoken": sum(1 for r in rows if r["ok"]), "left": left}
    mine = [r for r in lines if r["kind"] not in (WORD, LONG)]
    return dict(count(mine), voices=len(set(r["who"] for r in mine if r["ok"])),
                words=count([r for r in lines if r["kind"] == WORD]),
                long=count([r for r in lines if r["kind"] == LONG]))


def shots_of(lo, hi, shots, black):
    """PURE. [{"first", "last", "picture"}]: the shots [(start, end)) that the frames [lo, hi) touch, as far as
    they do, and whether any of it shows. `black` is [(start, end)] frames under a black screen
    (docs/NEW-AUDIO.md: a picture made to fit this sound later is made shot by shot)."""
    out = []
    for a, b in [s[:2] for s in shots or []] or [(lo, hi)]:
        a, b = max(int(a), lo), min(int(b), hi)
        if a >= b:
            continue
        at = a
        for p, q in sorted(black or []):
            if p <= at < q:
                at = q
        out.append({"first": a, "last": b - 1, "picture": at < b})
    return out


def _left(info, rest):
    left = info["of"] - info["spoken"]
    return "; %d %s (%s)" % (left, rest, "; ".join(
        "%d %s" % (n, w) for w, n in sorted(info["left"].items()))) if left else ""


def line(info):
    """PURE. The report's line."""
    words, long, out = info.get("words") or {"of": 0}, info.get("long") or {"of": 0}, []
    if info["of"] and info.get("why"):
        out.append("%d line(s) behind silent black screens are captions: %s" % (info["of"], info["why"]))
    elif info["of"]:
        out.append("%d of %d line(s) behind silent black screens are said in %d generated voice(s)%s" % (
            info["spoken"], info["of"], info["voices"], _left(info, "kept as a caption")))
    if words["of"] and info.get("why"):
        out.append("%d muted word(s) are left to the background: %s" % (words["of"], info["why"]))
    elif words["of"]:
        out.append("%d of %d muted word(s) have a clean one in the same voice%s" % (
            words["spoken"], words["of"], _left(words, "left to the background")))
    if long["of"] and info.get("why"):
        out.append("%d line(s) of long mutes are left to the background: %s" % (long["of"], info["why"]))
    elif long["of"]:
        out.append("%d of %d line(s) of long mutes are said again%s" % (
            long["spoken"], long["of"], _left(long, "left to the background")))
    return ". ".join(out)


# --- making them --------------------------------------------------------------------------

def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save(path, doc):
    with open(path + ".part", "w") as f:
        json.dump(doc, f)
    os.replace(path + ".part", path)


def _drop(*paths):
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def _samples(path):
    try:
        return os.path.getsize(path) // 4
    except OSError:
        return 0


def _start_with(takes, was, key, sound, said, no=None):
    """Leave an answer that holds the kept `takes` (keepable's) and their sound, for the worker to go
    on from (run_voice._begin), and the lines there is none for, `no` (standing). `was` is the
    sound file they are in."""
    rows, at = [], 0
    with open(sound + ".part", "wb") as f:
        for u, r in takes:
            with open(was, "rb") as g:
                g.seek(4 * r["offset"])
                y = g.read(4 * (r["hi"] - r["lo"]))
            # A run that was stopped between the two files left the next one's sound beside this list.
            if hashlib.sha256(y).hexdigest() != r.get("sha256"):
                continue
            f.write(y)
            rows.append({"id": u["id"], "ok": True, "why": "", "who": r.get("who"), "lo": r["lo"],
                         "hi": r["hi"], "offset": at, "info": r["take"]})
            at += len(y) // 4
    rows += [dict(no[i], id=i, ok=False) for i in sorted(no or {})]
    os.replace(sound + ".part", sound)
    _save(said, {"schema": SCHEMA, "key": key, "lines": rows})


def _without(ids, sound, key, said):
    """The answer so far without the lines `ids`, for the worker to be asked for them again."""
    rows = [g for g in _load(said)["lines"] if g["id"] not in ids]
    _start_with([(g, dict(g, take=g.get("info") or {}, sha256=_fingerprint(sound, g["offset"], g["hi"] - g["lo"])))
                 for g in rows if g["ok"]], sound, key, sound, said,
                dict((g["id"], {"why": g.get("why"), "who": g.get("who"), "info": g.get("info") or {}})
                     for g in rows if not g["ok"]))


def _fingerprint(path, offset, samples):
    """Which take this is: a mouth drawn for it later belongs to it and to no other."""
    with open(path, "rb") as f:
        f.seek(4 * offset)
        return hashlib.sha256(f.read(4 * samples)).hexdigest()


def _is_whole(doc, sound):
    """Is this voices.json the last word on its question? Not with a line that only broke, and not beside
    another sound than the one it was written for."""
    lines = doc.get("lines") or []
    return _samples(sound) == doc.get("samples") and not any((r.get("why") or "").startswith(BROKE) for r in lines) \
        and all(_fingerprint(sound, r["offset"], r["hi"] - r["lo"]) == r.get("sha256") for r in lines if r.get("ok"))


def when_said(rows, sound, folder, abort=None):
    """Give every row that is said and has none its "times": when each word and letter of the take is, seconds from
    its start (wordplace.times), or None where that cannot be told. Nobody hears the difference,
    so nothing waits for it and nothing fails by it."""
    said = [r for r in rows if r["ok"] and not r.get("times")]
    got = []
    try:
        import deps  # noqa: F401
        import numpy as np
        os.makedirs(folder, exist_ok=True)
        takes = []
        for r in said:
            y = np.fromfile(sound, dtype="<f4", count=r["hi"] - r["lo"], offset=4 * r["offset"])
            takes.append({"wav": os.path.join(folder, r["id"] + ".wav"), "text": r["take"].get("said") or r["text"]})
            with wave.open(takes[-1]["wav"], "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
                w.writeframes((np.clip(y, -1.0, 1.0) * 32767).astype("<i2").tobytes())
        got, _why = wordplace.times(takes, folder, abort=abort) if takes else ([], None)
    except Exception as e:  # noqa: BLE001 - a later step's convenience must never cost a voice
        print("[voices] nobody can say when the words are: %s" % e, flush=True)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    for i, r in enumerate(said):
        r["times"] = got[i] if i < len(got) else None


def _both(spans, more):
    """PURE. Two lists of [a, b] as one, in order, with what touches put together."""
    out = []
    for a, b in sorted(list(spans) + list(more)):
        if out and a <= out[-1][1]:
            out[-1] = [out[-1][0], max(out[-1][1], b)]
        else:
            out.append([a, b])
    return out


def ensure(rows, quiet, rate, source, audio_index, stream, word_spans, cues, words, track, out_dir,
           avoid=None, level=None, abort=None, on_progress=None, model_dir=None, ffmpeg=None,
           sentences=None, shots=None, black=None, refused=None, longer=None, listen=None, young=None,
           silly=None, wording=None, mutes=None, plan=None):
    """(rec, info). Have the captions `rows` said, and the clean words of `sentences`
    (cleanword.sentences) in their mutes, and the lines `longer` (longmute.lines) in theirs, whose
    speaker the voiceprint alone may listen for in the spans `listen` (longmute.listen), and leave
    voices.f32 and voices.json in <out_dir>/voice/<level>. `rec` is voices.json with "sound" and "path" (the two files), or None when the
    captions stay as they are; `info` is `summary`'s with "why" (what stood in the way, "") and
    "kept" (an earlier run of this edition had made them). `word_spans` are the seconds muted for a
    word, `avoid` the seconds of the scenes that are filtered: no sample is taken there while there
    is another. `shots` and `black` ([(start, end)] frames) are written down with each take (shots_of).
    `silly`, `wording` and `mutes` are the map's answers to which word stands in a muted one's place, how plainly a line
    says what happened and which kinds of words are muted (muteword.cover); None is the level's own. The words are in the lines already: what
    was moved off its level is another question. `plan` is the edition's, and says which words are muted (_mutes).
    `refused` is every take the last listen turned down so far, [{"sha256", "text", "lo", "drop"}] from
    its row here: that line is made with other seeds, or with "drop" left out, and all the other
    takes stay as they are. `young` are the seconds of the scenes of a body with somebody young in them
    (pass2.young_scenes): NOBODY IS GIVEN A VOICE THERE, at any level. No line and no word in one is asked for,
    and the worker's copy of the film is silent there, so nothing of its sound reaches a model for anything
    else either. Never raises; a cancel is info["why"] == cancel.REASON."""
    model_dir = model_dir or MODEL_DIR
    lines, sentences = utterances(rows, quiet, rate, [c for c in cues or [] if isinstance(c, dict) and (
        track in (None, "transcript") or c.get("track") == track)], words), list(sentences or [])
    longer = list(longer or [])
    info = {"of": len(lines), "spoken": 0, "left": {}, "voices": 0, "why": "", "kept": False,
            "words": {"of": sum(len(s["gaps"]) for s in sentences), "spoken": 0, "left": {}},
            "long": {"of": len(longer), "spoken": 0, "left": {}}}
    lines += longer
    if not lines and not sentences:
        return None, info
    ok, why = model_ready(model_dir)
    if not ok:
        return None, dict(info, why=why)
    work = os.path.join(out_dir, DIR_NAME, level or "")
    silent = [[round(float(a), 3), round(float(b), 3)] for a, b in word_spans or [] if b > a]
    young = [[round(float(a), 3), round(float(b), 3)] for a, b in young or [] if b > a]
    never = _both(silent, young) if young else silent
    left_out = set(u["id"] for u in lines if any(_near_a_mute(a, b, young, 0) for a, b in (
        (u["lo"] / float(RATE), u["hi"] / float(RATE)), u.get("said") or (0, 0))))
    left_out |= set(g["id"] for s in sentences if _near_a_mute(s["a"], s["b"], young, 0) for g in s["gaps"])
    listen = [(a, b) for a, b in listen or [] if not _near_a_mute(a, b, young, 0)]
    asked = {"lines": [u for u in lines if u["id"] not in left_out],
             "sentences": [s for s in sentences if not any(g["id"] in left_out for g in s["gaps"])],
             "talk": talk(cues, words, track, never), "never": never,
             "avoid": [[round(float(a), 3), round(float(b), 3)] for a, b in avoid or [] if b > a]}
    if asked["lines"] or asked["sentences"]:
        asked["turns"] = everybody(cues, words, track, never)
    if longer and listen:
        asked["listen"] = [[round(float(a), 3), round(float(b), 3)] for a, b in listen]
    lines = lines + word_lines(sentences)
    ident = identity(model_dir)

    def digest(*question):
        return hashlib.sha256(json.dumps(question, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    lx = lexicon.load(LEXICON)[0]
    moved = {"silly": plan_mod.silly({"set": {"silly": silly}}, level), "wording": wording or level,
             "mutes": sorted(describe.words_muted(level, mutes)),
             "words": sorted(w for w in lx.index if _mutes(w, lx, level, plan) != _mutes(w, lx, level))}
    own = {"silly": plan_mod.silly(None, level), "wording": level, "words": [],
           "mutes": sorted(describe.words_muted(level))}
    spells = aligner()
    base = digest(ident, listener(), asked, SETTLED, bool(spells), *([sorted(left_out)] if left_out else []) + (
        [moved] if moved != own else []))
    anew, dropped = turned_down(lines, refused)
    no_more = set(r.get("sha256") for r in refused or [])
    key = digest(base, anew, sorted(dropped), sorted(map(str, no_more))) if refused else base
    path, sound = os.path.join(work, FILE_NAME), os.path.join(work, SOUND_NAME)

    def ready(doc, kept):
        for r in doc["lines"]:
            if r["ok"]:
                r["shots"] = shots_of(r["frames"][0], r["frames"][1], shots, black)
        _save(path, doc)
        rec = dict(doc, path=path, sound=sound)
        info.update(summary(doc["lines"]), kept=kept)
        return rec, info

    kept = _load(path)
    kept = kept if isinstance(kept, dict) else {}
    if kept.get("key") == key and _is_whole(kept, sound):
        return ready(kept, True)
    film, spec_path, said, who, prints = (os.path.join(work, n) for n in (
        FILM_NAME, "spec.json", "said.json", WHO_NAME, "prints.npz"))
    try:
        os.makedirs(work, exist_ok=True)
        if (_load(said) or {}).get("key") != key:            # else a run of this very question stopped
            old = kept if os.path.exists(sound) else {}
            no = standing(lines, old, ident, old.get("base") == base, dropped,
                          lambda info: _sworn(info, lx, level, hidden(words, silent, lx), plan))
            no.update((i, {"why": YOUNG}) for i in left_out)
            _start_with([(u, r) for u, r in keepable(lines, old, ident, never, bool(spells))
                         if u["id"] not in no and r.get("sha256") not in no_more], sound, key, sound, said, no)
        _drop(path)
        # A round of the last listen that only leaves something out has its answer here already.
        why, answered, decoded = "", set(l["id"] for l in (_load(said) or {}).get("lines") or []), []

        def question(**more):
            """Ask the worker for every line said.json has no answer for: "" or why not, and whether that is the end."""
            if not decoded:
                r = procs.run_capture(build_decode_command(
                    ffmpeg or versions.FFMPEG, source, audio_index, (stream or {}).get("channel_layout"),
                    (stream or {}).get("channels"), never, film, clock=(stream or {}).get("clock"),
                    listen=(asked["listen"], who) if asked.get("listen") else None),
                    abort=abort)
                if r.aborted:
                    return cancel.REASON, True
                if r.returncode != 0:
                    return "the sound could not be decoded for the voices: %s" % (
                        (r.stderr or "").strip()[-200:] or "ffmpeg failed"), True
                decoded.append(film)
            _save(spec_path, dict(asked, schema=SCHEMA, key=key, film=film, film_rate=SAMPLE_RATE, rate=RATE,
                                  model=model_dir, listener=listener(), aligner=spells, anew=anew,
                                  separator=soundfill.MODEL_DIR if soundfill.model_ready()[0] else None,
                                  whisper=versions.WHISPER_CLI,
                                  whisper_model=models.model_path("whisper-large-v3-turbo"),
                                  sound=sound, work=work, prints=prints,
                                  **dict(more, **({"listen_to": who} if asked.get("listen") else {}))))
            no = _ask(spec_path, said, abort, on_progress)
            return no, bool(no) and (no == cancel.REASON or not (_load(said) or {}).get("lines"))

        def settled():
            return settle(lines, _load(said), _samples(sound), lx, level, hidden(words, silent, lx), plan)

        if any(u["id"] not in answered for u in lines):
            why, over = question()
            if over:
                return None, dict(info, why=why)
        # Beside a swear word nobody muted no voice may be learned. The same person speaks elsewhere too.
        swore = {}
        if not why:
            made = set(g["id"] for g in (_load(said) or {}).get("lines") or [] if g.get("ok"))
            swore = dict((r["id"], r["failed"]) for r in settled()
                         if r["kind"] == WORD and r["why"] == LEARNED_FROM_A_SWEAR_WORD and r["id"] in made)
        if swore:
            _without(swore, sound, key, said)
            why, over = question(elsewhere=sorted(swore))
            if over:
                return None, dict(info, why=why)
        # A worker that died has made what it had answered. The next render asks for the rest, so
        # this is not the answer to the question (`key`).
        size, got = _samples(sound), _load(said)
        for g in (got or {}).get("lines") or [] if no_more else []:
            if g.get("ok") and _fingerprint(sound, g["offset"], g["hi"] - g["lo"]) in no_more:
                g.update(ok=False, why=LIKE_A_LISTED_WORD)
        doc = {"rev": VOICE_REV, "settled": SETTLED, "identity": ident, "key": None if why else key, "base": None if why else base,
               "level": level, "rate": RATE, "samples": size,
               "lines": settle(lines, got, size, lx, level, hidden(words, silent, lx), plan)}
        for r in doc["lines"]:
            if r["id"] in swore and not r["ok"]:              # what was heard there stays its reason (standing)
                r.update(why=LEARNED_FROM_A_SWEAR_WORD, failed=dict(r["failed"], **dict(
                    (k, v) for k, v in swore[r["id"]].items() if k in ("learned", "learned_at"))))
        times = dict((r.get("sha256"), r.get("times")) for r in kept.get("lines") or [])
        for r in doc["lines"]:
            if why and r["why"] == NOTHING:
                r["why"] = "%s: %s" % (STOPPED, why)
            r["frames"] = [int(r["lo"] * Fraction(rate) // RATE), -int(-r["hi"] * Fraction(rate) // RATE)]
            if r["ok"]:
                r["sha256"] = _fingerprint(sound, r["offset"], r["hi"] - r["lo"])
                r["times"] = times.get(r["sha256"])
        when_said(doc["lines"], sound, os.path.join(work, "times"), abort)
        if cancel.stopped(abort):                             # said.json has it all: the next run measures
            return None, dict(info, why=cancel.REASON)
        _drop(said, prints)
        return ready(doc, False)
    except (subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as e:
        return None, dict(info, why="the voices could not be made: %s" % e)
    finally:
        _drop(film, who, spec_path)


def _ask(spec_path, said, abort, on_progress):
    """"" once the worker has answered, or why not. A local AI session takes the graphics card
    from it: it is asked again after the session, and has kept the lines it had made."""
    tries = 0
    while True:
        hold, why = card.take(CARD_MIB, abort=abort)
        if hold is None:
            return why
        try:
            ok, got = worker.run_voice(spec_path, said, on_progress=on_progress, abort=abort)
        finally:
            hold.release()
        if ok:
            return ""
        if got == procs.GAVE_WAY:
            continue                           # the session is waited out by card.take
        tries += 1
        if got == cancel.REASON or tries >= TRIES or not os.path.exists(said):
            return str(got)
