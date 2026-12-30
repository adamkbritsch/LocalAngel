"""Worker entry point: say the lines of a silent black screen, each in the voice of who says it,
and a clean word in every mute, in the voice of who swore.

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, VOICES <path>, NOTE <text>, ERR <reason>.

WHY (the user's rules of 2026-12-28): what would only be read on a black screen is said by the
character, and what is said again of a sex scene has nothing sexual in the way it is said. The engine (engine/voices.py)
says which lines and when; this makes them:
  1. WHO. Every line of the film is given a voice print, the prints are sorted into the film's
     voices, and each line to say goes to the one its own sound is most like (voiceprint.py).
  2. A SAMPLE of that voice: four to ten seconds of it talking calmly somewhere else, lifted from
     the music and the room (separator.py). Its words are what a listener hears IN it, not what a
     subtitle says it is: a word of the sample's text that is not in its sound is said again at the
     front of the line (live-caught 2026-12-28, f5.py).
  3. THE LINE (f5.py), a few takes at a time.
  4. PROOF, on the take itself: whisper hears exactly the line's words, its print is that person's
     and no other's in the scene, nothing strained is heard in it (CED: breathing, gasps, moans,
     shouts), and it fits its time. A line without a take that passes is not said, and says why.

A CLEAN WORD IN ITS MUTE (gapword.py; no mute is to be left empty) needs neither 1 nor 2: the sentence round the mute is the sample, and the model is
given all of it but the mute. It is heard back in that sentence, and exactly its words must be
there. It is as long as its mute, to the sample.

NOTHING FROM THE TIME OF A SWEAR WORD (user, 2026-12-27). It is silence in the only sound this
process can read: the engine decoded it through the mutes, and _Film blanks the times in "never" to
the sample. The lines said over one are not in "talk", and no sample is taken across one. "listen_to" is
the one exception to what is muted, and never to that rule: a few clean lines inside a long mute
(engine/longmute.py), silent everywhere else, that only the voiceprint gets, to tell who is speaking.

Input (--spec): engine/voices.py writes it: {"key", "film": 16-bit mono samples at "film_rate",
"rate", "lines": [{"id", "text", "said": [a, b], "lo", "hi"}], "talk": [{"a", "b", "text"}],
"sentences": [{"id", "a", "b", "line", "turns", "heard", "gaps": [{"id", "lo", "hi", "word"}]}]
(engine/cleanword.py), "never", "avoid": [[a, b]], "anew": {id: how many of its takes were refused
so far}, "turns": everything the film says, in order (whosays.Talk), "elsewhere": [ids of the gaps beside which a swear
word nobody muted is heard: nothing of their own line is used], "listen": [[a, b]] and "listen_to": such a file, or neither, "model", "separator", "listener", "whisper", "whisper_model", "sound", "work",
"prints": a file for the prints of the film's lines, so the next worker has them}. Times in seconds, "lo"/"hi" in samples at "rate".
Output (--out): {"schema", "key", "lines": [{"id", "ok", "why", "who", "lo", "hi", "offset",
"info"}]}, the lines and then every gap by its own id, and "sound": those that are ok, one after
another, 32-bit float. Both are written after every round of a line, and of a few sentences: an AI session
ends this process without a word, and may cost it only what it was at. "open" is what the lines not
settled yet have come to; the next run goes on at their next round, and makes what one run would have."""

import argparse
import base64
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import wave
import zipfile

import numpy as np

import byletters
import gapword
import run_align
import spelling
import voiceprint
import whosays

SCHEMA = 1
FILM_RATE, RATE = 24000, 48000

# --- a sample
SAMPLE_S = (4.0, 10.0)          # what the model speaks best from; a shorter one is a last resort
SAMPLE_LEAST_S = 2.5
PAUSE_S = 1.0                   # between two lines of one sample
SAMPLES = 4                     # tried for one person in one scene before giving up
SCENE_S = 60.0                  # lines closer than this are one scene: one sample, one sound
# A sample less like who says the line than this is somebody else's. MEASURED on Pulp Fiction, 6,747 pairs of a
# scene and a sample of the same voice from elsewhere and 55,168 of another's: it keeps .84 and lets .001 in,
# and .09 of a man the grouping had taken for him, whose voice 20 of his lines had.
THEIRS = 0.45
FAR_S, FAR = 900.0, 0.10        # how much a sample's distance counts against it, against its likeness

# --- a line
TAKES = 3
ROUNDS = 3                      # of takes before a line is given up on
SLOWER = (1.0, 1.15, 0.9)       # how long each round's takes are, against the first
LEAST_S = 0.55
FASTEST = 1.25                  # a line with too little room is hurried by this much,
QUICK = 20.0                    # or to this many letters a second, whichever is faster: people talk so
RUSHED = 30.0                   # nobody says a word this fast
LONG_S = 1.5                    # a mute longer than this is more than a word and its neighbours,
PACE = 12.0                     # so it is said at this many letters a second in a part of it
OWN_S = 0.3                     # so much of a line outside its mutes tells whose it is,
UP_TO_S = 0.3                   # and who speaks this close to a mute is speaking in it
ENOUGH = 0.20                   # how like the voice round it a word is good enough at once: nine in ten
                                # pieces as short of the film's own sentences are (half are .35)
TAKES_OF_A_WORD = (1, 2, 3, 2)  # each round's: most come out at once, and hearing them back is the cost
SHORTER = 2                     # from this round on only as much as there is time for, and then the word alone
PIECE_S = 0.15                  # a scrap of a sentence shorter than this has no word in it
BESIDE_S = 0.8                  # talk beside a mute that a voice can be learned from, at least
STEP_S = 256.0 / FILM_RATE      # the model's sound comes in steps of this
AT_ONCE = 8                     # sentences made ready together, and takes of them made between two saves
PRINTS_AT_ONCE = 200            # lines of the film, some four seconds

# --- the proof
SPELLED = 0.78                  # how alike the letters of a sample and of its subtitle must be
ITSELF = 0.35                   # how like the person's other lines a take must be
# AudioSet ids (mispeech/ced-base's config.json): shouts and screams, laughing and crying, sighs;
# groans, grunts, breathing, gasps, panting, coughs. NOT whispering (15) or singing.
STRAINED = tuple(range(8, 15)) + tuple(range(16, 27)) + tuple(range(38, 40)) + tuple(range(41, 51))
STRAIN = 0.30
TALK = 0.30

# How surely the aligner has to find the letters of a word (byletters.scores): CLEAR of one said in a mute, FOUND
# of one a listener hears beside it. A take less sure than WELL is said again with other seeds, and kept if none of
# them is surer.
CLEAR, FOUND, WELL = -4.0, -4.0, -2.0
# A word of up to three letters may be as mumbled as the actors' own are, beside the clean word and where a listener
# writes down all of it as asked. MEASURED on 493 of theirs: 98 in 100 are above this, 92 above CLEAR. By its letters
# alone half of the wrong words would pass too, so it is never for one that turns what is meant.
SMALL, SMALL_LETTERS = -7.0, 3
TURNS_IT = frozenset("no not nor who why how".split())
# A word of the film that a mute cut in half is said whole, and the mute goes on to its end, if that is this near.
OVER_S = 0.3
AT_THE_EDGE = 3                 # frames from the mute to its first letter: later than that it was not cut, but swallowed

# --- its sound
PEAK = 0.89                     # -1 dBFS
QUIET_DB = -38.0                # against the loudest of it: where a line begins and ends
BEFORE_S, AFTER_S = 0.03, 0.10
HEARD = 0.003                   # a film's dialogue under -50 dB is its silence

NOBODY = "it is not certain who says it"
LONG = "long"                   # engine/voices.py's: a line of a mute far longer than its word
NO_SAMPLE = "there is nothing calm enough of that voice to go by"
NO_ROOM = "it takes longer to say than there is"
WHOSE = "nobody can tell whose voice it is: all of the line is muted"
UNCLEAR = "its letters are not all to be heard"
TOO_LONG = "nobody knows where in it the word is, and it is long"
NOBODY_NEAR = "nobody is heard beside it to learn the voice from"


# --- words --------------------------------------------------------------------------------

def _consonants(letters):
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouy]", "", letters))


def alike(line, heard):
    """PURE. How alike the letters of two sentences are, 0 to 1. A line of one word is as often as
    not a name, which the listener spells its own way ("Fabian" for Fabienne): its consonants
    will do."""
    one, two = spelling.words(line), spelling.words(heard)
    a, b = "".join(one), "".join(two)
    c, d = _consonants(a), _consonants(b)
    if len(one) == len(two) == 1 and len(c) >= 3 and c == d:
        return 1.0
    return spelling.ratio(a, b)


def misheard(line, heard):
    """PURE. "" when what is heard is the line, or what is wrong with it: not a word may be missing,
    added or changed, however good the take sounds. How a word is spelled is the listener's own."""
    a, b = spelling.words(line), spelling.words(heard)
    if not b:
        return "no words are heard in it"
    return "other words are heard in it" if spelling.differences(a, b) else ""


# --- samples ------------------------------------------------------------------------------

def _touches(a, b, spans):
    return any(a < q and b > p for p, q in spans or [])


def samples(talk, of, voice, near, avoid, never, like=None):
    """PURE. [{"a", "b", "text", "rows"}]: stretches of this voice talking, best first. One line, or
    a few running with nobody else between them; nothing shouted; nothing across a muted word.
    `like(rows)` is how like who says the line those lines of `talk` are, and under THEIRS they are somebody
    else's; `near` is the time of the line. The scenes in `avoid` come last."""
    order = sorted(range(len(talk)), key=lambda i: talk[i]["a"])
    found = []
    for n, i in enumerate(order):
        if of[i] != voice:
            continue
        rows, a, b = [], talk[i]["a"], talk[i]["b"]
        for j in order[n:]:
            t = talk[j]
            if of[j] != voice or "!" in t["text"] or t["a"] - b > PAUSE_S \
                    or t["b"] - a > SAMPLE_S[1] or _touches(a, t["b"], never):
                break
            rows.append(j)
            b = max(b, t["b"])
        if rows and b - a >= SAMPLE_LEAST_S:
            found.append({"a": a, "b": b, "rows": rows,
                          "text": " ".join(talk[j]["text"] for j in rows)})
            if like is not None:
                found[-1]["like"] = like(rows)
                if found[-1]["like"] < THEIRS:
                    found.pop()

    def rank(s):
        far = FAR * min(1.0, abs((s["a"] + s["b"]) / 2.0 - near) / FAR_S)
        return (_touches(s["a"], s["b"], avoid), s["b"] - s["a"] < SAMPLE_S[0], far - s.get("like", 0.0), s["a"])
    out = []
    for s in sorted(found, key=rank):
        if not any(set(s["rows"]) & set(o["rows"]) for o in out):
            out.append(s)
    return out


def seconds_for(text, pace, room):
    """PURE. How long this line is, at `pace` letters a second, or None when there is no `room`
    for it however hurried. A break in it is a third of a second more."""
    letters = sum(len(w) for w in spelling.words(text))
    breaks = len(re.findall(r"\.\.\.\s+\S|[,;:]\s|[.?!]\s", text))
    want = max(LEAST_S, letters / float(pace) + breaks * 3.0 / float(pace))
    if want <= room:
        return want
    return room if room >= min(want / FASTEST, max(LEAST_S, letters / QUICK)) else None


# --- sound ----------------------------------------------------------------------------------

def _envelope(x, rate):
    n = max(1, int(.02 * rate))
    k = max(1, len(x) // n)
    e = np.sqrt((np.asarray(x[:k * n], dtype=np.float64).reshape(k, -1) ** 2).mean(axis=1))
    return e, n


def edges(x, rate, quiet_db=QUIET_DB):
    """PURE. (lo, hi): where the sound in `x` begins and ends, or None when there is none."""
    if len(x) < int(.02 * rate):
        return None
    e, n = _envelope(x, rate)
    if e.max() < 1e-4:
        return None
    on = np.flatnonzero(e > e.max() * 10 ** (quiet_db / 20.0))
    return (max(0, int(on[0] * n - BEFORE_S * rate)),
            min(len(x), int((on[-1] + 1) * n + AFTER_S * rate)))


def level(x, rate):
    """PURE. How loud the talking in `x` is: the rms of the parts of it that are not pauses."""
    e, _n = _envelope(x, rate)
    on = e[e > e.max() * .1]
    return float(np.sqrt((on ** 2).mean())) if len(on) else 0.0


def resample(x, rate, to):
    import julius
    import torch
    if rate == to or not len(x):            # julius dies of no sound at all
        return np.asarray(x, dtype=np.float32)
    return julius.resample_frac(torch.as_tensor(np.asarray(x, dtype=np.float32)), rate, to).numpy()


def finish(take, loud):
    """The take as it goes into the film: the quiet round it off, as loud as `loud`, no click at
    either end, at RATE. None for a take with nothing in it."""
    at = edges(take, FILM_RATE)
    if at is None:
        return None
    x = np.asarray(take[at[0]:at[1]], dtype=np.float32)
    now = level(x, FILM_RATE)
    if now <= 0:
        return None
    y = resample(x * (loud / now), FILM_RATE, RATE).copy()
    top = float(np.abs(y).max())
    if top > PEAK:
        y *= PEAK / top
    a, b = min(len(y) // 4, int(.01 * RATE)), min(len(y) // 4, int(.05 * RATE))
    y[:a] *= np.linspace(0.0, 1.0, a, dtype=np.float32)
    y[len(y) - b:] *= np.linspace(1.0, 0.0, b, dtype=np.float32)
    return y.astype(np.float32)


# --- the work -----------------------------------------------------------------------------

def _scenes(lines):
    """PURE. The lines in order, in lists of those that belong to one scene."""
    out = []
    for u in sorted(lines, key=lambda u: u["said"][0]):
        if out and u["said"][0] - out[-1][-1]["said"][1] <= SCENE_S:
            out[-1].append(u)
        else:
            out.append([u])
    return out


class _Film(object):
    """The film's dialogue. Every time in `never` is silence here TO THE SAMPLE: the engine's own
    mutes switch in steps of 5 ms (channels.REGROUP), and nothing from the time of a swear word is
    ever used."""

    def __init__(self, path, rate, never=(), avoid=()):
        self.x, self.rate = np.memmap(path, dtype="<i2", mode="r"), int(rate)
        self.never, self.avoid = ([(int(np.floor(a * self.rate)), int(np.ceil(b * self.rate))) for a, b in some or []]
                                  for some in (never, avoid))

    def cut(self, a, b):
        lo, hi = max(0, int(a * self.rate)), max(0, int(b * self.rate))
        x = np.array(self.x[lo:hi], dtype=np.float32) / 32768.0
        for p, q in self.never:
            if p < hi and q > lo:
                x[max(0, p - lo):max(0, q - lo)] = 0
        return x

    def is_open(self, lo, hi):
        """Does no mute begin or go on from the sample `lo` to `hi`, or right beside them?"""
        near = int(run_align.FRAME_S * self.rate)
        return not any(p < hi + near and lo - near < q for p, q in self.never + self.avoid)


class _Voice(object):
    """One person in one scene: their samples in the order to try them, each made ready when it is
    wanted."""

    def __init__(self, film, kit, cast, spec, voice, a, b):
        self.film, self.kit, self.never = film, kit, spec["never"]
        self.like = cast.near(voice, a, b)              # as they sound in this scene, from `a` to `b`
        self.left = samples(spec["talk"], cast.of, voice, (a + b) / 2.0, spec.get("avoid"), spec["never"],
                            lambda rows: cast.alike(rows, self.like))[:SAMPLES]
        self.ready = []
        # As loud as they usually are, not as a sample is, which may be murmured.
        lines = [spec["talk"][i] for i in cast.members[voice]]
        self.loud = float(np.median([level(film.cut(t["a"], t["b"]), film.rate) for t in lines
                                     if not _touches(t["a"], t["b"], spec["never"])] or [0.0]))

    def sample(self, n):
        """The n-th usable sample, or None. Usable: whisper hears the subtitle's words in it, or
        near enough, and nothing strained."""
        while len(self.ready) <= n and self.left:
            s = self.left.pop(0)
            x = self.film.cut(s["a"] - .1, s["b"] + .15)
            at = edges(x, self.film.rate)
            if at is None:
                continue
            loud = self.loud or level(x[at[0]:at[1]], self.film.rate)
            x = self.kit.lift(x[at[0]:at[1]])
            y = resample(x, self.film.rate, voiceprint.RATE)
            heard = " ".join(str(self.kit.hear([y])[0]).split())
            if alike(s["text"], heard) < SPELLED or strained(self.kit.tag(y)):
                continue
            letters = sum(len(w) for w in spelling.words(heard))
            self.ready.append({"x": x, "text": heard, "loud": loud, "a": s["a"], "b": s["b"], "theirs": s["like"],
                               "pace": min(20.0, max(8.0, letters * self.film.rate / float(len(x)))),
                               "print": self.kit.prints([y])[0]})
        return self.ready[n] if n < len(self.ready) else None


def strained(tags):
    """PURE. Is a shout, a sob, a moan, a gasp or hard breathing heard in it?"""
    return float(np.max(np.asarray(tags)[list(STRAINED)])) >= STRAIN


def judge(take, u, heard, kit, cast, who, sample, theirs):
    """(y, why, how good) for one take: `y` the finished sound when it passes, None when not. `theirs` is how
    who says it sounds in this scene (_Voice.like)."""
    y = finish(take, sample["loud"])
    if y is None:
        return None, "no words are heard in it", 0.0
    why = misheard(u["text"], heard)
    if why:
        return None, why, 0.0
    if len(y) > u["hi"] - u["lo"]:
        return None, NO_ROOM, 0.0
    x = resample(y, RATE, voiceprint.RATE)
    v = kit.prints([x])[0]
    like = float(theirs @ v) if v is not None else 0.0
    if v is not None and sample["print"] is not None:
        like = max(like, float(sample["print"] @ v))
    others = [float(c @ v) for k, c in cast.centre.items() if k != who and k in cast.here] \
        if v is not None else []
    if like < ITSELF or (others and max(others) >= like):
        return None, "it does not come out in that voice", like
    if strained(kit.tag(x)):
        return None, "it does not come out calm", like
    return y, "", like + .2 * alike(u["text"], heard)


def _begin(spec):
    """The answer so far: what an earlier run of the same question had done, with the sound file
    cut back to exactly that."""
    try:
        with open(spec["out"]) as f:
            doc = json.load(f)
        if doc.get("schema") == SCHEMA and doc.get("key") == spec.get("key"):
            n = sum(l["hi"] - l["lo"] for l in doc["lines"] if l["ok"])
            if os.path.getsize(spec["sound"]) >= 4 * n:
                os.truncate(spec["sound"], 4 * n)
                return doc, n
    except (OSError, ValueError, KeyError, TypeError):
        pass
    open(spec["sound"], "wb").close()
    return {"schema": SCHEMA, "key": spec.get("key"), "lines": []}, 0


def run(spec, kit, on_progress=None):
    """The answer for this spec (see the top of the file), written to spec["out"] as it grows.
    `kit` is the models: prints(sounds), hear(sounds), tag(sound), lift(sound) at 16, 16, 16 and 24
    kHz, and say(sample, its words, text, seconds, seeds) -> [takes, samples] at 24."""
    doc, written = _begin(spec)
    asked, anew = spec.get("sentences") or [], spec.get("anew") or {}
    total = len(spec["lines"]) + sum(len(s["gaps"]) for s in asked)
    done = set(l["id"] for l in doc["lines"])
    if on_progress:
        on_progress(len(done), total)
    film = _Film(spec["film"], spec["film_rate"], spec["never"], spec.get("avoid"))
    # WHO SPEAKS IN A LONG MUTE, and nothing else: this sound is for `whose16` alone. No sample, no
    # listener and no voice model ever gets any of it.
    spans = spec.get("listen") or []
    inside = _Film(spec["listen_to"], spec["film_rate"]) if spans else None

    def whose16(u):
        """What tells who says this line: what is heard of it, and of a long mute's line also where
        it may be listened to inside."""
        a, b = u["said"]
        more = [inside.cut(max(a, p), min(b, q)) for p, q in spans if p < b and a < q] if u.get("kind") == LONG else []
        if not more:
            return at16(a, b)
        return np.concatenate([at16(a, b), resample(np.concatenate(more), film.rate, voiceprint.RATE)])

    def near16(a, b):
        """What of a turn may be listened to, to know who speaks."""
        more = [inside.cut(max(a, p), min(b, q)) for p, q in spans if p < b and a < q]
        return np.concatenate([at16(a, b)] + [resample(x, film.rate, voiceprint.RATE) for x in more])

    def at16(a, b):
        # What a swear word left of it: the silence in its place is nobody's voice.
        left, p = [], a
        for q0, q1 in sorted(q for q in spec["never"] if q[0] < b and q[1] > a):
            left.append(film.cut(p, max(p, q0)))
            p = max(p, q1)
        left.append(film.cut(p, max(p, b)))
        return resample(np.concatenate(left), film.rate, voiceprint.RATE)

    talk = spec["talk"]
    prints = _prints(spec, kit, lambda t: at16(t["a"], t["b"])) \
        if any(u["id"] not in done for u in spec["lines"] + [g for s in asked for g in s["gaps"]]) else []
    size = next((len(p) for p in prints if p is not None), 1)
    cast = voiceprint.Cast(talk if prints else [], np.array(
        [np.zeros(size) if p is None else p for p in prints]).reshape(len(prints), size))

    known = dict(((t["a"], t["b"]), p) for t, p in zip(talk, prints))

    def listen(turns):
        """What may be heard of each of these turns of the film: (its voiceprint, seconds)."""
        sounds = [near16(t["a"], t["b"]) for t in turns]
        new = [n for n, t in enumerate(turns) if (t["a"], t["b"]) not in known]
        for lo in range(0, len(new), PRINTS_AT_ONCE):
            some = new[lo:lo + PRINTS_AT_ONCE]
            known.update(((turns[n]["a"], turns[n]["b"]), p) for n, p in zip(some, kit.prints([sounds[n] for n in some])))
        return [(known[t["a"], t["b"]], len(x) / float(voiceprint.RATE)) for t, x in zip(turns, sounds)]
    chain = whosays.Talk(spec.get("turns") or [], cast, listen)

    def by_the_talk(a, b, v=None, seconds=0.0):
        """(voice, how alike, by how much, chance) of a line its own voiceprint is not enough for, or None."""
        who = chain.who(a, b, None if v is None else (v, seconds))
        return None if who is None or who[1] < whosays.SURE else (who[0], 0.0, 0.0, who[1])

    # An AI session ends this worker without a word, and costs what it is at: what is settled is written
    # down at once, and of the rest which round is next and what the ones before it came to.
    waiting = doc.pop("open", {})

    def answer(rows):
        nonlocal written
        with open(spec["sound"], "ab") as f:
            for row, y in rows:
                if y is not None:
                    row["offset"] = written
                    f.write(y.astype("<f4").tobytes())
                    written += len(y)
                doc["lines"].append(row)
        with open(spec["out"] + ".part", "w") as f:
            json.dump(dict(doc, open=waiting) if waiting else doc, f)
        os.replace(spec["out"] + ".part", spec["out"])
        if on_progress:
            on_progress(len(doc["lines"]), total)

    def save(batch, rows):
        """Write down where the lines or sentences of `batch` are, `rows(b)` for each that is settled."""
        out = []
        for b in batch:
            name = (b["u"] if "u" in b else b["s"])["id"]
            if not _settled(b):
                waiting[name] = _open(b)
            elif not b.get("told"):
                waiting.pop(name, None)
                b["told"] = True
                out += rows(b)
        answer(out)

    for scene in _scenes(spec["lines"]):
        if all(u["id"] in done for u in scene):
            continue
        # Who is in the scene, and where it is, goes by all of it, whatever is made already.
        from_, to = scene[0]["said"][0], scene[-1]["said"][1]
        people = {}
        whose, sounds = [], [whose16(u) for u in scene]
        for u, x, v in zip(scene, sounds, kit.prints(sounds)):
            w = cast.whose(v, *u["said"])
            if not voiceprint.sure(w):
                w = by_the_talk(u["said"][0], u["said"][1], v, len(x) / float(voiceprint.RATE)) or w
            whose.append(w)
        cast.here = set(w[0] for w in whose if w)
        for u, w in zip(scene, whose):
            if u["id"] in done:
                continue
            sure = voiceprint.sure(w) or bool(w) and len(w) > 3
            if sure and w[0] not in people:
                people[w[0]] = _Voice(film, kit, cast, spec, w[0], from_, to)
            b = {"u": u, "w": w, "anew": anew.get(u["id"], 0), "voice": people[w[0]] if sure else None,
                 "best": None, "why": "" if sure else NOBODY, "info": {}, "round": 0}
            _go_on(b, waiting.get(u["id"]))
            while not _settled(b):
                _try([b], lambda some: _say(some[0], kit, cast))
                b["round"] += 1
                save([b], lambda b: [_row(b)])
            if not b.get("told"):
                save([b], lambda b: [_row(b)])

    elsewhere = set(spec.get("elsewhere") or [])

    def from_elsewhere(b):
        """The mutes of a sentence that no voice can be learned for beside them: said as a line is, from a calm
        sample of whoever says it, if that is known."""
        for i, g in enumerate(b["s"]["gaps"]):
            text = (b["info"].get(i) or {}).get("said")
            if i in b["best"] or g["id"] in done or not text or not (
                    g["id"] in elsewhere or (b["all"] or b["why"].get(i)) in (WHOSE, NOBODY_NEAR)):
                continue
            a, z = b["turn"].get(i) or (g["lo"] / float(RATE), g["hi"] / float(RATE))
            who = None
            if g["id"] not in elsewhere:        # with a swear word nobody muted in it nothing listens to it
                x = near16(a, z)
                v, = kit.prints([x])
                who = cast.whose(v, a, z)
                who = who if voiceprint.sure(who) else by_the_talk(a, z, v, len(x) / float(voiceprint.RATE))
            who = who or by_the_talk(a, z)
            if who is None:
                continue
            cast.here = set([who[0]])
            u = {"id": g["id"], "text": text, "lo": g["lo"], "hi": g["hi"], "said": [a, z]}
            line = {"u": u, "w": who, "anew": b["anew"], "voice": _Voice(film, kit, cast, spec, who[0], a, z),
                    "best": None, "why": "", "info": {}, "round": 0}
            while not _settled(line):
                _say(line, kit, cast)
                line["round"] += 1
            b["who"][i] = who[0]
            b["info"][i] = dict(b["info"][i], who=[round(float(x), 3) for x in who[1:]])
            _from_a_line(b, i, line, kit)

    def rows_of(b):
        said = [i for i in b["best"] if b["turn"].get(i) and i not in b["who"]]
        for i, v in zip(said, kit.prints([at16(*b["turn"][i]) for i in said]) if said else []):
            w = cast.whose(v, *b["turn"][i])
            b["who"][i] = w[0] if voiceprint.sure(w) else None
        return [row for row in _gaps(b) if row[0]["id"] not in done]

    def finish(some):
        """Sentences with no round left, each written down before the next: what is done to it now takes seconds."""
        for b in some:
            b["done"] = True                    # a take that is kept now may be less like its speaker than ENOUGH
            _whole_words(b, film, kit)
            _try([b], lambda some: from_elsewhere(some[0]))
            save([b], rows_of)

    for lo in range(0, len(asked), AT_ONCE):
        batch = [_sentence(s, elsewhere, max(anew.get(g["id"], 0) for g in s["gaps"]))
                 for s in asked[lo:lo + AT_ONCE] if any(g["id"] not in done for g in s["gaps"])]
        if not batch:
            continue
        _try(batch, lambda some: _ready(some, film, kit))
        for b in batch:
            _go_on(b, waiting.get(b["s"]["id"]))
        finish([b for b in batch if _settled(b)])
        for turn, count in enumerate(TAKES_OF_A_WORD):
            now = [b for b in batch if not _settled(b) and b["round"] == turn]
            for n in range(0, len(now), max(1, AT_ONCE // count)):
                some = now[n:n + max(1, AT_ONCE // count)]
                _try(some, lambda some: _fill(some, turn, kit))
                for b in some:
                    b["round"] = turn + 1
                save([b for b in some if not _settled(b)], rows_of)
                finish([b for b in some if _settled(b)])
    return doc


def _prints(spec, kit, sound):
    """The print of every line of the film's talk (`sound(t)`), None for silence. They are kept in the file
    spec["prints"], if there is one, as they are made: every worker of this question needs all of them."""
    talk, path, rows = spec["talk"], spec.get("prints"), []
    try:
        with np.load(path or "") as z:
            if str(z["key"]) == str(spec.get("key")) and len(z["prints"]) <= len(talk):
                rows = [v if v.any() else None for v in z["prints"]]
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        pass
    while len(rows) < len(talk):
        rows += kit.prints([sound(t) for t in talk[len(rows):len(rows) + PRINTS_AT_ONCE]])
        if path:
            size = next((len(v) for v in rows if v is not None), 1)
            with open(path + ".part", "wb") as f:
                np.savez(f, key=str(spec.get("key")), prints=np.array(
                    [np.zeros(size) if v is None else v for v in rows], dtype=np.float32))
            os.replace(path + ".part", path)
    return rows


def _settled(b):
    """PURE. Is there nothing more to try for this line, or this sentence?"""
    if b.get("broken") or b.get("done"):
        return True
    if "u" in b:
        return b["best"] is not None or b["voice"] is None or b["round"] >= ROUNDS
    enough = -1.0 if b["round"] >= SHORTER else ENOUGH
    return bool(b["all"]) or b["round"] >= len(TAKES_OF_A_WORD) or all(
        i in b["best"] and b["best"][i][1] >= enough for i in range(len(b["s"]["gaps"])) if i not in b["left"])


def _open(b):
    """PURE. What the rounds so far have made of a line or a sentence that is not settled, for JSON."""
    out = {"round": b["round"], "why": b["why"], "info": b["info"]}
    if "s" in b:
        out.update(said=b.get("said"), why=list(b["why"].items()), info=list(b["info"].items()), best=[
            [i, base64.b64encode(np.asarray(y, dtype="<f4").tobytes()).decode("ascii"), like]
            for i, (y, like) in b["best"].items()])
    return json.loads(json.dumps(out))


def _go_on(b, was):
    """Take a line or a sentence up where _open left it."""
    if not was or b.get("broken"):
        return
    b.update(round=was["round"], why=was["why"], info=was["info"])
    if "s" in b:
        b.update(why=dict(was["why"]), info=dict(was["info"]), best=dict(
            (i, (np.frombuffer(base64.b64decode(y), dtype="<f4"), like)) for i, y, like in was["best"]))
        if was["said"] is not None:
            b["said"] = was["said"]


def _row(b):
    u, w = b["u"], b["w"]
    row = {"id": u["id"], "ok": b["best"] is not None, "why": "" if b["best"] else b["why"],
           "who": None if w is None else "voice %d" % (w[0] + 1), "lo": u["lo"], "hi": u["hi"],
           "offset": None, "info": dict(b.get("info") or {}, who=None if w is None else
                                        [round(float(x), 3) for x in w[1:]])}
    if b["best"] is None:
        return row, None
    y = b["best"][0]
    if u.get("late"):                           # the film goes on with the line where its time ends
        row["lo"] = u["hi"] - len(y)
    else:
        row["hi"] = u["lo"] + len(y)
    return row, y


# How whisper says that the card has no room for it, by the library it uses.
_FULL = re.compile(r"out ?of ?(?:device|host)? ?memory|memory allocation .*failed|failed to allocate", re.I)


def _try(batch, make):
    """make(batch), where a line that breaks something costs itself: the rest of its batch is made
    without it, and it keeps what it had. A full card is nobody's fault, and is the engine's to ask again."""
    had = [_open(b) for b in batch]
    try:
        return make(batch)
    except Exception as e:
        if "out of memory" in str(e).lower():
            raise
        print("WARN a batch of %d was not made: %s" % (len(batch), str(e)[:200] or type(e).__name__), file=sys.stderr,
              flush=True)
        for b, was in zip(batch, had):
            _go_on(b, was)
        if len(batch) == 1:
            b, = batch
            b["all" if "s" in b else "why"] = "it could not be made: %s" % (str(e)[:120] or type(e).__name__)
            b["broken"] = True
            return
    for b in batch:
        _try([b], make)


def _seeds(b, turn, count):
    """One seed makes one take. A line whose takes were refused in the finished film gets others."""
    return [10000 * b.get("anew", 0) + 1000 * turn + k for k in range(count)]


def _say(b, kit, cast):
    """One round of a line: say it and hear it back."""
    turn, u = b["round"], b["u"]
    # The last round is another sample's: some do not lend themselves.
    sample = b["voice"].sample(1 if turn == ROUNDS - 1 else 0) or b["voice"].sample(0)
    if sample is None:
        b["why"], b["voice"] = NO_SAMPLE, None
        return
    room = (u["hi"] - u["lo"]) / float(RATE) - STEP_S
    long = seconds_for(u["text"], sample["pace"], room)
    if long is None:
        b["why"], b["voice"] = NO_ROOM, None
        return
    seeds = _seeds(b, turn, TAKES)
    takes = kit.say(sample["x"], sample["text"], u["text"], min(room, long * SLOWER[turn]), seeds)
    heard = kit.hear([resample(x, FILM_RATE, voiceprint.RATE) for x in takes])
    for seed, x, text in zip(seeds, takes, heard):
        y, why, good = judge(x, u, text, kit, cast, b["w"][0], sample, b["voice"].like)
        if y is None:
            b["why"] = why
            if b["best"] is None:
                tried = b["info"].setdefault("tried", [])
                if text not in tried:
                    tried.append(text)
        elif b["best"] is None or good > b["best"][1]:
            b["best"] = (y, good)
            b["info"] = {"heard": text, "like": round(good, 3), "seed": seed, "round": turn,
                         "sample": [round(sample["a"], 2), round(sample["b"], 2)], "learned": [sample["text"]],
                         "theirs": round(sample["theirs"], 3)}


# --- a clean word in its mute (gapword.py) ------------------------------------------------

def _gaps(b):
    """The answers of one sentence, a mute each."""
    s, out = b["s"], []
    for i, g in enumerate(s["gaps"]):
        y, _good = b["best"].get(i) or (None, 0)
        row = {"id": g["id"], "ok": y is not None, "why": "" if y is not None else
               b["all"] or b["why"].get(i) or "it was not made", "who": b["who"].get(i), "lo": g["lo"],
               "hi": g["hi"], "offset": None, "info": b["info"].get(i) or {}}
        if row["ok"] and b.get("letters") is not None:      # and by them the words beside it, whether they are whole
            row["info"]["whole"] = True
        out.append((row, y))
    return out


def _first_pass(b, n):
    """What the first pass heard beside a mute (engine/cleanword.py), which had the whole film to hear it in:
    before the first for n = 0, after it for 1."""
    ends = [-np.inf] + [t for gap in b["gaps"] for t in gap] + [np.inf]
    lo, hi = [b["s"]["a"] + t / float(FILM_RATE) for t in ends[2 * n:2 * n + 2]]
    return " ".join(t for t, p, q in b["s"].get("heard") or [] if lo <= (p + q) / 2.0 < hi)


def _letters(b, p, q, logp=None):
    """What the aligner hears of the letters in a stretch of a sentence, [p, q) in samples of the film."""
    one = run_align.FRAME_S * FILM_RATE
    return (b["letters"] if logp is None else logp)[max(0, int(round(p / one))):max(0, int(round(q / one)))]


def _beside(b, n):
    """And in the n-th piece of it, with a frame of the mutes at its ends, which are silent: a letter is told where the
    aligner is sure of it. MEASURED: with it 93 in 100 words of which the most is there are found, without 83."""
    one = run_align.FRAME_S * FILM_RATE
    p, q = b["ends"][n]
    return _letters(b, p - one, q + one)


def _found(b, n, text, vocab):
    """`text`, which is heard in the n-th piece of a sentence, without the words whose letters are not there: a
    listener writes down what should be said."""
    part, words = _beside(b, n), gapword._tokens(text)
    i, j = byletters.stretch(part, words, vocab, since=n > 0, to=n < len(b["gaps"]))
    return " ".join(w for w, how in zip(words[i:j], byletters.scores(part, words[i:j], vocab)) if how >= FOUND) \
        if j > i else ""


def _is_talk(b, n, vocab):
    """Is one of the line's own words WELL to be heard in the n-th piece of a sentence? Then it is no noise."""
    if b["reach"] is None:
        return False
    i, j = b["reach"][n]
    words = gapword.sides(b["s"].get("line"), [g["word"] for g in b["s"]["gaps"]])[n][i:j]
    return bool(words) and max(byletters.scores(_beside(b, n), words, vocab)) >= WELL


def _least(word):
    """How surely a word beside the clean one has to be told by its letters at the least."""
    letters = "".join(spelling.words(word))
    return SMALL if len(letters) <= SMALL_LETTERS and letters not in TURNS_IT else CLEAR


def _unclear(b, i, words, logp, vocab, as_asked=False):
    """How surely each of the `words` said in the i-th mute is told by its letters, and whether that is too little.
    `as_asked`: a listener wrote down exactly these words."""
    p, q = b["fill"][i]
    words = gapword._tokens(words)
    if logp is None or not words:
        return None, False
    pad = int(run_align.FRAME_S * FILM_RATE)
    how = byletters.scores(_letters(b, p - pad, q + 2 * pad, logp), words, vocab)
    clean = set(spelling.words(b["s"]["gaps"][i]["word"]))
    return [round(h, 2) for h in how], any(
        h < (_least(w) if as_asked and not clean & set(spelling.words(w)) else CLEAR) for w, h in zip(words, how))


def _halves(b, film, vocab):
    """{mute: {0 for before it, 1 for after it: (samples of the film it would take more, the word, how surely that is
    told by itself)}} for the words that may be cut in half by the mutes of a sentence: the film says a piece of one,
    from the very edge of the mute on, and it is over within OVER_S. No mute grows up to another."""
    out, start, clear = {}, int(b["s"]["a"] * FILM_RATE), int(run_align.FRAME_S * FILM_RATE)
    if b["reach"] is None:
        return out
    lines, one = gapword.sides(b["s"].get("line"), [g["word"] for g in b["s"]["gaps"]]), run_align.FRAME_S * FILM_RATE
    for n, (i, j) in enumerate(b["reach"]):
        words = lines[n][i:j]
        ids, own = run_align.letters(list(words), vocab)
        got = run_align.align(_beside(b, n), ids, own, len(words), vocab[run_align.BLANK]) if words else None
        if not got:
            continue
        size = (b["ends"][n][1] - b["ends"][n][0]) / one                # a frame of the mute is before it (_beside)
        (first, end, how, _each), (begins, last, sure, _all) = got[0], got[-1]
        if n > 0 and first <= AT_THE_EDGE and end * one <= OVER_S * FILM_RATE:
            p, more = b["ends"][n][0], int(min(end, size) * one)
            if film.is_open(start + p + 2 * clear, start + p + max(more, 3 * clear)):
                out.setdefault(n - 1, {})[1] = (more, words[0], float(how))
        if n < len(b["gaps"]) and size + 2 - last <= AT_THE_EDGE \
                and (size + 2 - begins) * one <= OVER_S * FILM_RATE and (n == 0 or len(words) > 1):
            q, more = b["ends"][n][1], int(min(size + 2 - begins, size) * one)
            if film.is_open(start + q - max(more, 3 * clear), start + q - 2 * clear):
                out.setdefault(n, {})[0] = (more, words[-1], float(sure))
    return out


def _still_cut(b):
    """PURE. {mute: {0 or 1: (samples, word)}}: which mutes of a sentence that is done should take the film's half of the word
    beside them as well. The word is not told in the finished sentence either, or there is none and it is not in the film."""
    out = {}
    if b.get("broken") or b["all"] not in ("", NO_ROOM):
        return out
    for i, sides in b["half"].items():
        if i in b["left"]:
            continue
        for side, (more, word, how) in sides.items():
            near = gapword._tokens(b["said"][2 * i + 2 * side])
            near = near[0 if side else -1] if near else None
            if i in b["best"] and near == word:
                how = (b["info"][i].get("edges") or [None, None])[side]
            if how is not None and how < _least(word):
                out.setdefault(i, {})[side] = (more, word)
    return out


def _edges(b, i, logp, vocab):
    """How surely the word before the i-th mute and the one after it are told in the finished sentence."""
    if logp is None:
        return None
    parts = [gapword._tokens(p) for p in b["said"]]
    how = byletters.scores(logp, [w for p in parts for w in p], vocab)
    lo = sum(len(p) for p in parts[:2 * i + 1])
    hi = lo + len(parts[2 * i + 1])
    return [round(how[lo - 1], 2) if parts[2 * i] else None, round(how[hi], 2) if parts[2 * i + 2] else None]


def _sure(info, grown=()):
    """PURE. How surely the least sure word of a take is told, with the two its mute touches. On a side in `grown` the
    word it touched is said in it, and the one it touches now was never cut."""
    edges = [h for side, h in enumerate(info.get("edges") or ()) if h is not None and side not in grown]
    return min(list(info["letters"] or ()) + edges or [0.0])


def _sentence(s, elsewhere, anew):
    """A sentence nothing is known about yet."""
    return {"s": s, "elsewhere": elsewhere, "best": {}, "why": {}, "info": {}, "all": "", "left": set(), "turn": {},
            "who": {}, "round": 0, "anew": anew}


def _whole_words(b, film, kit):
    """A word a mute cut in half, that the voice did not finish either: the sentence is said once more, with the whole
    word in the mute and the film's half of it silent, and the surer take is kept (the hub's rule, 2026-12-29).
    Never in the rounds that say less than all: then nobody would say it.
    MEASURED on 21 places of two films: the word said whole was clearer in 5, less clear in 3."""
    more = _still_cut(b)
    if not more:
        return
    size = lambda i, side: more.get(i, {}).get(side, (0, ""))[0] * RATE // FILM_RATE
    new = _sentence(dict(b["s"], gaps=[dict(g, lo=g["lo"] - size(i, 0), hi=g["hi"] + size(i, 1))
                                       for i, g in enumerate(b["s"]["gaps"])]), b["elsewhere"], b["anew"])
    _try([new], lambda some: _ready(some, film, kit))
    while not _settled(new) and new["round"] < SHORTER:
        _try([new], lambda some: _fill(some, new["round"], kit))
        new["round"] += 1
    for i, sides in more.items():
        whole = i in new["best"] and all(set(spelling.words(w)) <= set(spelling.words(new["info"][i]["said"]))
                                         for _n, w in sides.values())
        if whole and (i not in b["best"] or _sure(new["info"][i], set(sides)) > _sure(b["info"][i])):
            b["best"][i], b["info"][i] = new["best"][i], new["info"][i]
            b["s"] = dict(b["s"], gaps=[new["s"]["gaps"][k] if k == i else g for k, g in enumerate(b["s"]["gaps"])])


def _ready(batch, film, kit):
    """What each sentence of `batch` is said in: its sound, what is heard of it beside its mutes, and what
    is to be said in each."""
    pieces = _pieces(batch, film, kit)
    for b in batch:
        b["half"] = _halves(b, film, kit.vocab)
    _lay(batch, pieces, kit)


def _pieces(batch, film, kit):
    """[(sentence, number, sound)] of what the film says beside the mutes of each, and which words of the line that is."""
    pieces = []
    for b in batch:
        s, lo = b["s"], int(b["s"]["a"] * FILM_RATE)
        x = np.array(film.cut(s["a"], s["b"]))
        b["gaps"] = [(max(0, int(round(g["lo"] * FILM_RATE / float(RATE))) - lo),
                      min(len(x), int(round(g["hi"] * FILM_RATE / float(RATE))) - lo)) for g in s["gaps"]]
        x = np.array(kit.lift(x))
        for p, q in b["gaps"]:                  # what a lift smears into the silence is not the film's
            x[p:q] = 0
        b["x"], b["at"], b["heard"], b["fill"] = x, {}, [""] * (len(b["gaps"]) + 1), list(b["gaps"])
        b["others"], b["learned"], b["learned_at"] = [("", "")] * len(b["gaps"]), [], []
        ends = [0] + [t for gap in b["gaps"] for t in gap] + [len(x)]
        b["ends"] = list(zip(ends[::2], ends[1::2]))
        for n, (p, q) in enumerate(b["ends"]):
            at = edges(x[p:q], FILM_RATE)
            if at is not None and at[1] - at[0] >= PIECE_S * FILM_RATE \
                    and _envelope(x[p:q], FILM_RATE)[0].max() >= HEARD:
                b["at"][n] = (p + at[0], p + at[1])
                pieces.append((b, n, x[p + at[0]:p + at[1]]))
    for b, logp in zip(batch, kit.letters([resample(b["x"], FILM_RATE, voiceprint.RATE) for b in batch])):
        b["letters"], lines = logp, gapword.sides(b["s"].get("line"), [g["word"] for g in b["s"]["gaps"]])
        # Which of the line's words the film still says beside each mute.
        b["reach"] = None if logp is None or lines is None else [
            byletters.stretch(_beside(b, n), words, kit.vocab, since=n > 0, to=n < len(b["gaps"]))
            if n in b["at"] else (0, 0) for n, words in enumerate(lines)]
    return pieces


def _lay(batch, pieces, kit):
    """What of each sentence is heard beside its mutes, and what is to be said in each."""
    sounds = [resample(x, FILM_RATE, voiceprint.RATE) for _b, _n, x in pieces]
    for (b, n, _x), x, text in zip(pieces, sounds, kit.hear(sounds) if pieces else []):
        # A listener makes words of music and of a scream. What the line does not have is looked at,
        # but where a subtitle is up somebody talks, and where the first pass heard a word. Of a
        # third of a second a listener hears nothing: then it is what the first pass heard there.
        b["learned"].append(text)
        b["learned_at"].append([round((int(b["s"]["a"] * FILM_RATE) + t) / float(FILM_RATE), 3) for t in b["at"][n]])
        first = _first_pass(b, n)
        if b["letters"] is not None:
            text, first = _found(b, n, text, kit.vocab), _found(b, n, first, kit.vocab)
        if len(spelling.words(first)) > len(spelling.words(text)):
            text = first
        its = _is_talk(b, n, kit.vocab)
        if first or its or set(spelling.words(text)) & set(spelling.words(b["s"].get("line"))) or kit.talks(x) \
                or any(_voiced(b, k, n) >= OWN_S for k in range(len(b["s"].get("turns") or []))):
            b["heard"][n] = text
        else:
            del b["at"][n]
            if b["reach"] is not None:
                b["reach"][n] = (0, 0)
    for b in batch:
        words = [g["word"] for g in b["s"]["gaps"]]
        if sum(q - p for p, q in b["at"].values()) < BESIDE_S * FILM_RATE:
            b["all"] = NOBODY_NEAR
        b["said"], own = gapword.lay(b["s"].get("line"), words, b["heard"], b["reach"])
        b["said"] = gapword.calls(b["said"], b["heard"], [_first_pass(b, n) for n in range(len(b["heard"]))])
        if any(len("".join(spelling.words(w))) > RUSHED * (q - p) / FILM_RATE
               for w, (p, q) in zip(words, b["gaps"])):
            b["all"] = b["all"] or NO_ROOM      # and the sentence round it could not be said either
        for i, (p, q) in enumerate(b["gaps"]):
            long = (q - p) / float(FILM_RATE)
            if own is None:                     # whose it is, is told by who speaks right up to it
                known = (i in b["at"] and p - b["at"][i][1] <= UP_TO_S * FILM_RATE) or \
                    (i + 1 in b["at"] and b["at"][i + 1][0] - q <= UP_TO_S * FILM_RATE)
            else:                               # or by the line's own time: a listener leaves words out
                known = own[i].heard or _voiced(b, own[i].turn) >= OWN_S
                b["turn"][i] = dict(enumerate(b["s"].get("turns") or [])).get(own[i].turn)
                b["others"][i] = own[i].others
            # What nobody can say in that time is beside it, if somebody talks there: then the
            # listener made nothing of it (Pulp Fiction, 0:08:44).
            before, b["said"][2 * i + 1], after = gapword.around(b["said"][2 * i + 1], words[i], RUSHED * long)
            if i in b["at"]:
                b["said"][2 * i] = " ".join(p for p in (b["said"][2 * i], before) if p)
            if i + 1 in b["at"]:
                b["said"][2 * i + 2] = " ".join(p for p in (after, b["said"][2 * i + 2]) if p)
            b["info"][i] = {"said": b["said"][2 * i + 1], "beside": b["heard"][i:i + 2], "tried": []}
            if b["s"]["gaps"][i]["id"] in b["elsewhere"]:
                b["left"], b["said"][2 * i + 1] = b["left"] | {i}, ""
            why = WHOSE if not known else TOO_LONG if long > LONG_S and own is None else ""
            if why:
                b["why"][i], b["left"], b["said"][2 * i + 1] = why, b["left"] | {i}, ""
            elif long > LONG_S:                 # right beside what its speaker is heard to say
                n = int(max(LEAST_S, gapword.length(b["said"][2 * i + 1]) / PACE) * FILM_RATE)
                after = own[i].after if own[i].heard else _voiced(b, own[i].turn, i) < _voiced(b, own[i].turn, i + 1)
                b["fill"][i] = (max(p, q - n), q) if after else (p, min(q, p + n))


def _fill(batch, turn, kit):
    """One round: say the clean words of each sentence of `batch` in its mutes and hear the sentence back."""
    takes, last = [], turn >= SHORTER
    for b in batch:
        live = [i for i in range(len(b["gaps"])) if i not in b["left"]]
        if last:
            was = list(b["said"])
            for i, (p, q) in enumerate(b["gaps"]):
                if i in b["best"] or i in b["left"]:
                    continue
                b["said"][2 * i + 1] = gapword.nearest(
                    b["said"][2 * i + 1], b["s"]["gaps"][i]["word"],
                    QUICK * (q - p) / FILM_RATE if turn == SHORTER else 0)
            if turn > SHORTER and b["said"] == was:
                continue
        seeds = _seeds(b, turn, TAKES_OF_A_WORD[turn])
        text = " ".join(p for p in b["said"] if p)
        for seed, y in zip(seeds, kit.fill(b["x"], [b["fill"][i] for i in live], text, seeds)):
            cuts = [_in_its_mute(gapword.cut(y, b["x"], b["fill"], i, _long(b, i)), b, i)
                    for i in range(len(b["gaps"]))]
            whole = resample(b["x"], FILM_RATE, voiceprint.RATE).copy()
            for (p, _q), c in zip(b["gaps"], cuts):
                c = resample(c, RATE, voiceprint.RATE)
                at = int(round(p * voiceprint.RATE / float(FILM_RATE)))
                n = min(len(c), len(whole) - at)
                whole[at:at + n] = c[:n]
            takes.append((b, seed, cuts, whole))
    if not takes:
        return
    good, again = [], []
    wholes = [w for _b, _n, _c, w in takes]
    for (b, seed, cuts, _w), text, logp in zip(takes, kit.hear(wholes), kit.letters(wholes)):
        _hear(b, seed, turn, cuts, text, logp, good, again, kit.vocab)
    # What the subtitles leave out beside a mute, or a listener makes of it, is no fault of the
    # word's: the mute alone is heard before it is refused, and has to be right by itself.
    have = set((id(q[0]), q[1]) for q in good)
    again = [q for q in again if q[1] not in q[0]["best"] and (id(q[0]), q[1]) not in have]
    for (b, i, y, info, logp), text in zip(again, kit.hear([
            resample(q[2], RATE, voiceprint.RATE) for q in again]) if again else []):
        if not gapword.alone(b["said"], 2 * i + 1, b["s"]["gaps"][i]["word"], text, info["sentence"]):
            info = dict(info, heard=text, alone=True)
            if spelling.differences(spelling.words(info["said"]), spelling.words(text)):
                info["said"] = text.strip()             # the film says the rest
            info["letters"], bad = _unclear(b, i, info["said"], logp, kit.vocab, True)
            if bad:
                b["why"][i] = UNCLEAR
            else:
                good.append((b, i, y, info))
    _likest(good, kit)


def _long(b, i):
    """How long the i-th take is, in samples of the answer."""
    g, (p, q) = b["s"]["gaps"][i], b["fill"][i]
    return g["hi"] - g["lo"] if (p, q) == b["gaps"][i] else min(g["hi"] - g["lo"], (q - p) * RATE // FILM_RATE)


def _in_its_mute(y, b, i):
    """A take that is part of its mute, with the quiet that is the rest of it."""
    g = b["s"]["gaps"][i]
    out = np.zeros(g["hi"] - g["lo"], dtype=np.float32)
    at = min(len(out) - len(y), (b["fill"][i][0] - b["gaps"][i][0]) * RATE // FILM_RATE)
    out[at:at + len(y)] = y
    return out


def _from_a_line(b, i, line, kit):
    """The i-th mute of a sentence with a take that was made as a line of its own, or why there is none."""
    g, u = b["s"]["gaps"][i], line["u"]
    b["info"][i] = dict(b["info"][i], **line["info"])
    if line["best"] is None:
        b["all"], b["why"][i] = "", line["why"]
        return
    y, like = line["best"]
    room = g["hi"] - g["lo"]
    out, at = np.zeros(room, dtype=np.float32), min(room - len(y), max(0, int(u["said"][0] * RATE) - g["lo"]))
    out[at:at + len(y)] = y
    logp, = kit.letters([resample(out, RATE, voiceprint.RATE)])
    how = None if logp is None else [round(h, 2) for h in byletters.scores(logp, gapword._tokens(u["text"]), kit.vocab)]
    if how and min(how) < CLEAR:
        b["all"], b["why"][i] = "", UNCLEAR
        return
    b["best"][i] = (out, like)
    b["info"][i].update(said=u["text"], letters=how, learned_at=[line["info"]["sample"]], around=[g["lo"], g["hi"]])


def _likest(good, kit):
    """Keep the likest of the takes that say their words, [(b, mute, sound, info)]: like who speaks
    round the mute. It ranks and never refuses: half a second has little of a voice in it. One that is not WELL to
    be heard comes after all that are, the surest first."""
    for b in {id(q[0]): q[0] for q in good}.values():
        if "print" not in b:
            beside = [b["x"][p:q] for p, q in b["at"].values()]
            b["print"], = kit.prints([resample(np.concatenate(beside), FILM_RATE, voiceprint.RATE)])
    sounds = []
    for _b, _i, y, _info in good:
        p, q = edges(y, RATE)
        sounds.append(resample(y[p:q], RATE, voiceprint.RATE))
    for (b, i, y, info), v in zip(good, kit.prints(sounds) if good else []):
        like = float(b["print"] @ v) if v is not None and b["print"] is not None else 0.0
        worst = min(info["letters"] or [0.0])
        rank = like + worst if worst < WELL else like
        if i not in b["best"] or rank > b["best"][i][1]:
            b["best"][i], b["info"][i] = (y, rank), dict(info, like=round(like, 3))


def _voiced(b, turn, piece=None):
    """The seconds somebody is heard in the time of one line of a sentence, its mutes aside, in one
    piece of what is between them or in all where there is a voice (b["at"])."""
    turns = b["s"].get("turns") or []
    at = turns[turn] if turn < len(turns) else None
    if not at:
        return 0.0
    lo, out = int(b["s"]["a"] * FILM_RATE), 0.0
    ends = [0] + [t for gap in b["gaps"] for t in gap] + [len(b["x"])]
    for n in b["at"] if piece is None else (piece,):
        p, q = max(ends[2 * n], int(at[0] * FILM_RATE) - lo), min(ends[2 * n + 1], int(at[1] * FILM_RATE) - lo)
        if q > p:
            e, k = _envelope(b["x"][p:q], FILM_RATE)
            out += float((e >= HEARD).sum()) * k / FILM_RATE
    return out


def _hear(b, seed, turn, cuts, text, logp, good, again, vocab):
    """Which mutes of a sentence this take of it is good for: [(b, mute, sound, info)] goes to
    `good`, or with its letters `logp` to `again` when the mute is to be heard alone first. A listener has a language
    model and hears what should be there, so every word said in the mute has to be told by its letters too."""
    lo = int(b["s"]["a"] * FILM_RATE)
    ends = list(b["at"].values()) + b["gaps"]
    for i, y in enumerate(cuts):
        if i in b["left"]:
            continue
        why, there = gapword.wrong(b["said"], 2 * i + 1, text, b["others"][i])
        info = {"heard": there, "said": b["said"][2 * i + 1], "sentence": text,
                "seed": seed, "round": turn, "sample": [b["s"]["a"], b["s"]["b"]], "learned": b["learned"],
                "learned_at": b["learned_at"],
                "around": [2 * (lo + min(p for p, _q in ends)), 2 * (lo + max(q for _p, q in ends))]}
        info["letters"], bad = _unclear(b, i, info["said"], logp, vocab, not why)
        info["edges"] = _edges(b, i, logp, vocab)
        if why or bad or edges(y, RATE) is None:
            if why and edges(y, RATE) is not None:
                again.append((b, i, y, info, logp))
            b["why"][i] = why or (UNCLEAR if bad else "no words are heard in it")
            if i not in b["best"]:
                b["info"][i]["tried"].append(text)
        else:
            good.append((b, i, y, info))


# --- the models ------------------------------------------------------------------------------

WHICH_CARD = "GGML_VK_VISIBLE_DEVICES"      # how whisper is told which card to use


def card_number(says, name):
    """PURE. The number whisper gives the graphics card `name`, read off what it says when it starts
    ("ggml_vulkan: 1 = NVIDIA GeForce RTX 3080 Laptop GPU (NVIDIA) | ..."), or None."""
    for line in str(says).splitlines():
        head, eq, rest = line.partition(" = ")
        number = head.replace("ggml_vulkan:", "").strip()
        if eq and name and head.startswith("ggml_vulkan:") and number.isdigit() and rest.startswith(name + " ("):
            return int(number)
    return None


class Kit(object):
    """The real ones."""

    def __init__(self, spec, device):
        import f5
        self.spec, self.child = spec, None
        self.speaker = f5.Speaker(spec["model"], device)
        self.print_ = voiceprint.Print(os.path.join(spec["model"], "speaker.onnx"), threads=1)
        self.device, self.separator, self.session = device, None, None
        self.card, self.env = None, None
        if device == "cuda":
            import torch
            self.card = torch.cuda.get_device_name(0)
        self.aligner, self.vocab = None, {}
        if spec.get("aligner"):
            self.aligner = run_align.Model(spec["aligner"], device)
            self.vocab = self.aligner.vocab
        if spec.get("listener"):
            import audio_events
            self.session = audio_events.make_session(spec["listener"])
        if spec.get("separator"):
            import separator
            self.separator = separator.Separator(spec["separator"], device)

    def prints(self, sounds):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(6) as pool:
            return list(pool.map(self.print_, sounds))

    def tag(self, x):
        if self.session is None:
            return np.zeros(527)
        import audio_events
        return audio_events.tag(self.session, np.asarray(x, dtype=np.float32))[0].max(axis=0)

    def talks(self, x):
        """Is it somebody talking? (AudioSet's first class is speech.)"""
        return self.session is None or float(self.tag(x)[0]) >= TALK

    def letters(self, sounds):
        """What the aligner hears of the letters in each ([frames, letters]), None in all without one."""
        if self.aligner is None:
            return [None] * len(sounds)
        return [self.aligner.scores(np.asarray(x, dtype=np.float32)) for x in sounds]

    def lift(self, x):
        if self.separator is None:
            return x
        _room, voice = self.separator.split(np.asarray(x, dtype=np.float64)[None], FILM_RATE, [(0, 0)])
        return voice[0].astype(np.float32)

    def say(self, sample, sample_text, text, seconds, seeds):
        # The model expects a sample about this loud, and gives a line as loud as its sample.
        now = float(np.sqrt((np.asarray(sample, dtype=np.float64) ** 2).mean()))
        return self.speaker.say(sample * (.1 / max(now, 1e-6)), sample_text, text, seconds, seeds)

    def fill(self, x, gaps, text, seeds):
        """A sentence with its `gaps` said, [takes, samples] (f5.Speaker.fill)."""
        now = gapword.outside(x, gaps)
        return self.speaker.fill(x * (.1 / max(now, 1e-6)), gaps, text, seeds)

    def _listens_on(self):
        """The environment whisper is run in: it takes the first card it finds, on the Ally the small
        one in the processor, four times slower than the one the voices are made on. As it is where
        that one is not among those it finds, or somebody has said which."""
        env = dict(os.environ)
        if self.card and WHICH_CARD not in env:
            r = subprocess.run([self.spec["whisper"], "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            n = card_number(r.stdout.decode("utf-8", "replace"), self.card)
            if n is not None:
                env[WHICH_CARD] = str(n)
        return env

    def hear(self, sounds):
        """What whisper hears in each, every file on its own."""
        self.env = self.env or self._listens_on()
        d = os.path.join(self.spec["work"], "hear")
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        paths = []
        for n, x in enumerate(sounds):
            # Quiet round it: a line of half a second is not heard at all without.
            x = np.concatenate([np.zeros(4800), np.asarray(x, dtype=np.float64), np.zeros(8000)])
            top = max(float(np.abs(x).max()), 1e-6)
            paths.append(os.path.join(d, "%04d.wav" % n))
            with wave.open(paths[-1], "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(voiceprint.RATE)
                w.writeframes((x * min(1.0, .7 / top) * 32767).astype("<i2").tobytes())
        cmd = [self.spec["whisper"], "-m", self.spec["whisper_model"], "-l", "en", "-mc", "0",
               "-np", "-oj"]
        for p in paths:
            cmd += ["-f", p]
        self.child = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=self.env)
        _out, err = self.child.communicate()
        code, self.child = self.child.returncode, None
        if code != 0:
            err = err.decode("utf-8", "replace").strip()
            raise RuntimeError("whisper could not hear the lines (%s%s)" % (
                "out of memory: " if _FULL.search(err) else "", err[-200:] or code))
        out = []
        for p in paths:
            with open(p + ".json", encoding="utf-8", errors="replace") as f:
                out.append(" ".join(s["text"].strip() for s in json.load(f)["transcription"]))
        shutil.rmtree(d, ignore_errors=True)
        return out

    def stop(self, *_signal):
        if self.child is not None:
            self.child.kill()
        os._exit(143)


def main(argv=None):
    ap = argparse.ArgumentParser(description="LocalAngel voice worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None, help="cuda | mps | cpu (default: the best there is)")
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = dict(json.load(f), out=a.out)
        for key in ("film", "film_rate", "lines", "talk", "never", "model", "whisper", "whisper_model",
                    "sound", "work"):
            if spec.get(key) is None:
                raise ValueError("no %r in it" % key)
        if spec["film_rate"] != FILM_RATE or spec.get("rate") != RATE:
            raise ValueError("it is not at %d and %d Hz" % (FILM_RATE, RATE))
    except (OSError, ValueError) as e:
        print("ERR voice spec unreadable: %s" % e, flush=True)
        return 1
    try:
        import torch
        from run_fill import pick_device
        kit = Kit(spec, a.device or pick_device(torch.cuda.is_available(),
                                                torch.backends.mps.is_available()))
    except Exception as e:  # noqa: BLE001 — whatever stops the models loading is the report
        print("ERR could not load the voice models: %s" % str(e)[:300], flush=True)
        return 1
    signal.signal(signal.SIGTERM, kit.stop)
    try:
        run(spec, kit, on_progress=lambda n, t: print("PROGRESS %d/%d" % (n, t), flush=True))
    except Exception as e:  # noqa: BLE001 — what was done before it is in --out
        print("ERR %s" % str(e)[:300], flush=True)
        return 1
    print("VOICES %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
