"""Worker entry point: fill the gaps muted words leave, from the film either side of them.

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, FILLS <path>, NOTE <text>, ERR <reason>.

WHY (decided 2026-12-27: a muted word is filled in from the sound round it, and nothing that plays
at the time of the word is ever used).

THE RULE IS KEPT BY WHAT THIS WORKER IS GIVEN, not by its good behaviour. It never opens the
film. The engine decodes the sound track THROUGH THE MUTES into a file of samples (--spec
"pcm"), so the time of every muted word and every muted scene is already exact silence in
the only sound this process can read. It then:
  - finds each gap by its silence (fillcore.silent_run) and will not write one sample
    anywhere that is not already silent on every speaker;
  - separates the sound round the gap (separator.py), makes the fill (fillcore.fill_gap)
    and writes it into the gap in that same file, which the engine then encodes;
  - keeps every fill, as written, in a second file (--spec "fills") the mute gate holds the
    finished edition against.
A gap it cannot fill (no sound either side to go by, not silent where it should be) is left
as the silence it was, and says why. With --spec "cover" every silence still left in a mute at
the end, a word's or a scene's, is given room tone (roomtone.py); that needs no model, so with
"model" null it is the whole job.

A SCENE WHOSE SOUND IS MADE AGAIN is the second job (scenebed.py: the people go, the background
stays). For those stretches alone the engine hands over the film's own sound, in a file
of its own (--spec "scenes"), cut to them and decoded through the WORD mutes: a swear word
said in such a scene is silence there too. What is made of it goes into the silence the scene
has in the first file, before the words are filled, so a word inside a scene is filled from
the scene's new sound. A scene that cannot be made stays silent and says why. Nothing here is a
gate, and a failure here costs the edition nothing: the engine encodes the plain mutes instead.

A VERY VIOLENT SCENE is the same job by another road (softscene.py): its shots, blows and
screams go and the rest of it is the film's own sound. Most of them play today, because
somebody speaks ("on" in their span): the engine mutes those too in the file handed over here,
so that nothing is written over sound, and what cannot be made is given its own sound back.

Input (--spec): {"pcm": path, "rate": n, "channels": [name, ...], "gaps": [[lo, hi], ...],
"muted": [[lo, hi], ...], "model": folder, "seed": n, "slack": n, "fills": path}; gaps,
muted spans and slack in SAMPLES of the pcm file (32-bit float, interleaved). Output (--out): {"schema", "model",
"device", "rate", "channels", "fills", "gaps": [{"lo", "hi", "at": [a, b], "offset",
"filled", "why", "parts"}]}; "offset" is where a fill starts in the fills file, in frames.
With scenes, the spec has "scenes": {"pcm": path, "ranges": [[lo, hi], ...] (what of the track
that file holds, in order), "spans": [{"lo", "hi", "kind", "on", "replaced"}], "listener": CED's file,
"splitter" and "sounds": the folders softscene.py goes by}, and the answer has "scenes": [{"lo",
"hi", "kind", "on", "why", "info", "back", "holes"}] and "beds": [{"scene", "lo", "hi", "at",
"offset", "filled", "why"}], a row for each piece of new sound (PIECE_S of it at most). A kind
is "sex", "violent", "sex+violent" or "other" (the last two: its people and what is violent go). Of a scene that plays today "back" is where it has the
film's own sound, to the sample: all of it but what was changed. "holes" stay silent in either.
"sentences": {"path", "spans"} asks for the voices alone of those stretches (Sentences).
"kept": {"dir", "by"} is where each finished piece is kept for a run after a stop (kept.py).
A span of kind "line" is no scene: it is where a line is said again, and its voices go (scenebed.lift).
"""

import argparse
import json
import os
import sys

import numpy as np

import fillcore
import kept
import plotsounds
import roomtone
import scenebed
import softscene

SCHEMA = 2

# Sound handed to the model either side of a gap: the frames a fill goes by reach 3 s.
REACH_S = 4.0
# One window is separated at once; past this a run of close gaps is cut in two.
LONGEST_S = 45.0
# How far from where it was asked for a mute may really begin or end, when the spec does
# not say ("slack", in samples: the engine's number, soundfill.SLACK).
SLACK_S = 0.02


def pick_device(cuda, mps):
    """PURE. Where the model runs: a graphics card, Apple's, else the processor."""
    if cuda:
        return "cuda"
    if mps:
        return "mps"
    return "cpu"


def spans_in(spans, lo, hi):
    """PURE. The part of every span that lies in [lo, hi), in that window's own samples."""
    return [(max(lo, a) - lo, min(hi, b) - lo) for a, b in spans if b > lo and a < hi]


def locate(frames, gaps, muted, slack):
    """([{"lo", "hi", "at"}], [(a, b)]): where each planned gap is really silent (None when it
    is not), and every muted span as the fill must keep clear of it: where it really is when
    it can be found, and its plan with the slack round it either way."""
    found = []
    clear = [(max(0, a - slack), min(len(frames), b + slack)) for a, b in muted]
    for lo, hi in gaps:
        run = fillcore.silent_run(frames, lo, hi, slack)
        # ALL of the mute, or none of it: a silence that stops short of the plan by more than
        # the slack means part of that mute did not happen, and a fill over the rest would
        # hide it from the gate that listens for exactly that.
        if run is not None and (run[0] > lo + slack or run[1] < hi - slack):
            run = None
        found.append({"lo": int(lo), "hi": int(hi), "at": None if run is None else list(run)})
        if run is not None:
            clear.append(run)
    return found, sorted(set(clear))


def fill_window(x, names, gaps, muted, rate, seed, split, origin=0, heard=None, rooms=None):
    """PURE given `split`. [(fill [C, n] or None, parts)] for each gap of one window.

    `x` is [C, T], the window's sound with every muted span silent; `gaps` and `muted` are
    in the window's own samples; `split(x, rate, pairs)` gives (background, voice). What the
    model says of a muted span is thrown away before anything is measured: it was shown
    silence there, and whatever it makes of silence is not the film. `heard(voice)` is shown
    the voices, for Sentences. `rooms`: roomtone.beside of each gap."""
    pairs, _alone, front = fillcore.pairing(names)
    bg, voice = split(x, rate, pairs)
    bg, voice = np.array(bg, dtype=np.float64), np.array(voice, dtype=np.float64)
    if heard:
        heard(voice)
    for a, b in muted:
        bg[:, a:b] = 0.0
        voice[:, a:b] = 0.0
    out = []
    for (lo, hi), room in zip(gaps, rooms or [None] * len(gaps)):
        out.append(fillcore.fill_gap(x, bg, voice[front], lo, hi, muted, rate, seed,
                                     key=origin + lo, room=room))
    return out


class Sentences(object):
    """The voices of the film alone, for each sentence a new word was put in (--spec "sentences"),
    one after another in one mono file: what the edition has of that sentence but the new word,
    which the engine puts in its place (soundfill.keep_sentences). A mute is silence in it. The
    voices were lifted for the fill already, so most cost nothing. A failure here is no file."""

    def __init__(self, job, names, mutes):
        self.mutes = mutes            # where the silence really is, to the sample
        self.path, self.spans = (job or {}).get("path"), [(int(a), int(b)) for a, b in (job or {}).get("spans") or []]
        self.share, self.todo, self.out = fillcore.speaking(names), dict(enumerate(self.spans)), None
        self.at = [sum(b - a for a, b in self.spans[:i]) for i in range(len(self.spans))]
        if self.spans:
            try:
                self.out = open(self.path + ".part", "wb")
                self.out.truncate(4 * sum(b - a for a, b in self.spans))
            except OSError as e:
                self.failed(e)

    def failed(self, e):
        print("NOTE no sentence is kept: %s" % str(e)[:200], flush=True)
        self.todo = {}
        if self.out:
            self.out.close()
            self.out = None
            os.unlink(self.path + ".part")

    def inside(self, lo, hi):
        """Those not lifted yet that lie in [lo, hi)."""
        return [i for i, (a, b) in sorted(self.todo.items()) if lo <= a and b <= hi]

    def asks(self, which, w_lo):
        """What `which` are, in samples of a window, for the name they are kept by."""
        return [[self.spans[i][0] - w_lo, self.spans[i][1] - w_lo,
                 [[p - w_lo, q - w_lo] for p, q in spans_in(self.mutes, *self.spans[i])]] for i in which]

    def take(self, voice, w_lo, which):
        """[samples] of `which`, from the voices of a window that begins at `w_lo`, written."""
        try:
            out = []
            for i in which:
                a, b = self.spans[i]
                y = np.array(sum(voice[c, a - w_lo:b - w_lo] * share for c, share in self.share.items()))
                for p, q in self.mutes:
                    y[max(0, p - a):max(0, q - a)] = 0.0
                out.append(y.astype("<f4"))
            self.put(which, out)
            return out
        except (OSError, IndexError, ValueError) as e:
            self.failed(e)
            return []

    def put(self, which, sound):
        for i, y in zip(which, sound):
            if i in self.todo and len(y) == self.spans[i][1] - self.spans[i][0]:
                self.out.seek(4 * self.at[i])
                self.out.write(y.tobytes())
                del self.todo[i]

    def finish(self, frames, names, rate, split, store):
        """The ones no window held, each on its own."""
        pairs = fillcore.pairing(names)[0]
        for i, (a, b) in sorted(self.todo.items()) if split else []:
            lo, hi = max(0, a - int(REACH_S * rate)), min(len(frames), b + int(REACH_S * rate))
            sound = np.array(frames[lo:hi])
            name = store.name("sentence", [sound], [names, rate, self.asks([i], lo)])
            old = store.get(name)
            if old:
                self.put([i], old[1])
                continue
            new = self.take(scenebed.split_long(sound.astype(np.float64).T, rate, pairs, split)[1], lo, [i])
            if new:
                store.put(name, {}, new)
        if self.out and self.todo:
            raise ValueError("%d of them could not be lifted" % len(self.todo))
        if self.out:
            self.out.close()
            os.replace(self.path + ".part", self.path)


# A scene is made this much at a time: every speaker of it is in memory five times over.
LONGEST_SCENE_S = 180.0
LONGEST_VIOLENT_S = 60.0              # and a very violent one, in its three parts, ten times
SEAM_S = 0.25


def scene_parts(lo, hi, rate, longest=LONGEST_SCENE_S):
    """PURE. [lo, hi) in as few parts as fit `longest` seconds."""
    n = max(1, int(np.ceil((hi - lo) / float(longest * rate))))
    at = [lo + (hi - lo) * k // n for k in range(n + 1)]
    return list(zip(at[:-1], at[1:]))


def held(ranges, lo, hi):
    """PURE. (shift, a, b): the kept range [a, b) that holds [lo, hi), and what to add to a
    place in the track for its place in the file. ValueError when none does."""
    at = 0
    for a, b in ranges:
        if a <= lo and hi <= b:
            return at - a, a, b
        at += b - a
    raise ValueError("the scene's own sound was not kept")


def windows_fills(frames, names, w_lo, w_hi, group, clear, rate, seed, split, lifted, store):
    """[(fill or None, parts)] for the gaps of one window, and the sentences in it lifted: from
    where a stopped run kept them, else made and kept."""
    edge, sound = int(0.5 * rate), np.array(frames[w_lo:w_hi])
    here, off = [(a - w_lo, b - w_lo) for a, b in group], spans_in(clear, w_lo, w_hi)
    which = lifted.inside(w_lo + edge, w_hi - edge)
    rooms = [roomtone.beside(frames, a, b, clear, rate) for a, b in group]
    name = store.name("words", [sound] + [np.array(r) for r in rooms if r], [names, rate, seed, w_lo, here, off, lifted.asks(which, w_lo)])
    old = store.get(name)
    if old:
        doc, arrays = old
        lifted.put(which, arrays[len(doc):])
        return [(a if there else None, parts) for (there, parts), a in zip(doc, arrays)]
    said = []
    fills = fill_window(sound.astype(np.float64).T, names, here, off, rate, seed, split, origin=w_lo,
                        heard=lambda voice: said.extend(lifted.take(voice, w_lo, which)), rooms=rooms)
    if len(said) == len(which) and all(f is None or np.isfinite(f).all() for f, _p in fills):
        store.put(name, [[f is not None, parts] for f, parts in fills],
                  [np.zeros((0, 0), "<f4") if f is None else f.astype("<f4") for f, _p in fills] + said)
    return fills


def silent_part(frames, lo, hi, slack):
    """PURE. (a, b): [lo, hi) of `frames` less the few milliseconds its mute may begin late or
    end early by, or None when any of the rest is not silent."""
    loud = np.flatnonzero(np.asarray(frames[lo:hi]).any(axis=1))
    head, tail = loud[loud < slack], loud[loud >= hi - lo - slack]
    if len(head) + len(tail) != len(loud):
        return None
    a = lo + (int(head[-1]) + 1 if len(head) else 0)
    b = lo + (int(tail[0]) if len(tail) else hi - lo)
    return (a, b) if b > a else None


def scene_part(x, here, w_lo, kind, replaced, names, rate, seed, split, listen, parts, sounds, gun=False, instead=None):
    """(sound, holes, info) for one stretch of a scene, [C, T] and in samples of its window; the
    times in `info` are the film's."""
    if kind == "violent":
        three = {}

        def stems(*asked):
            three.update(parts(*asked))
            return three
        bed, holes, info = softscene.make(x, rate, names, here, stems, listen, sounds,
                                          seed=seed, key=w_lo, replaced=replaced, gun=gun, instead=instead)
        for key in ("shouted", "unheard"):
            info[key] = [[w_lo + a, w_lo + b] for a, b in info[key]]
        # Its blows are told by now. What else the story needs is asked after only where more
        # than a blow was taken out, and of the film without them: a man thrown at a wall is a
        # knock and a door to the listener, and would come back as one.
        blows = info.pop("out")
        if info["bare"] or info["unsafe"]:
            shots = [e["at"] for e in info["events"] if e["name"] in softscene.GUNS]
            scenebed.faded(three["effects"], blows, rate)
            info["events"] += [e for e in plotsounds.bring_back(
                bed, three["effects"], rate, names, here, holes, listen, sounds,
                softscene.NEVER, key=w_lo, instead=instead, shots=shots) if e["name"] != "glass"]
    elif kind == "line":
        bed, holes, info = scenebed.lift(x, rate, names, here, split, listen)
    else:
        never = scenebed.BODY + (() if kind == "sex" else softscene.NEVER)
        in_bed = kind in ("sex", "sex+violent")
        bed, voice, holes, info = scenebed.make(
            x, rate, names, here, split, listen, seed=seed, key=w_lo, body=never, bed=in_bed)
        rest = (x - voice) * x.any(axis=0)
        info["events"] = plotsounds.bring_back(
            bed, rest, rate, names, here, holes, listen, sounds, never, bed=in_bed,
            violent=kind != "sex", key=w_lo, instead=instead)
    info["events"] = sorted((dict(e, at=w_lo + e["at"]) for e in info.get("events") or []),
                            key=lambda e: e["at"])
    if not np.isfinite(bed).all():
        raise ValueError("the scene's sound came out as no number")
    return bed, holes, info


def kept_scene_part(store, sound, here, w_lo, kind, replaced, names, rate, seed, split, listen, parts, sounds,
                    gun=False, instead=None):
    """scene_part for `sound` ([T, C]), from where a stopped run kept it, else made and kept."""
    name = store.name("scene", [sound], [names, rate, seed, w_lo, here, kind, replaced, sounds is not None, gun, instead,
                                          parts is softscene.whole])
    old = store.get(name)
    if old:
        bed = np.zeros((sound.shape[1], sound.shape[0]))
        bed[:, here[0]:here[1]] = old[1][0]
        return bed, [tuple(h) for h in old[0]["holes"]], old[0]["info"]
    bed, holes, info = scene_part(sound.astype(np.float64).T, here, w_lo, kind, replaced, names, rate, seed,
                                  split, listen, parts, sounds, gun, instead)
    store.put(name, {"holes": holes, "info": info}, [bed[:, here[0]:here[1]].astype("<f4")])
    return bed, holes, info


def make_scenes(frames, spec, names, rate, split, listen, keep, on_done=None, parts=None,
                sounds=None, store=None):
    """(scenes, beds, frames written). Every scene's new sound, put into the silence it has in
    `frames` and into `keep`. One scene's failure is its own, and what of it was not made then
    is what the scene has today: silence, or the film's own sound ("on"). Where no shot may be heard ("instead")
    the shots of one that plays go all the same, with all that is heard in their moment (softscene.whole); and with
    nobody to say where they are, a scene that one is told of is silent, a hole."""
    job = spec["scenes"]
    slack = int(spec.get("slack") or SLACK_S * rate)
    film = np.memmap(job["pcm"], dtype="<f4", mode="r").reshape(-1, len(names))
    ranges = [(int(a), int(b)) for a, b in job["ranges"]]
    context, store = int(scenebed.CONTEXT_S * rate), store or kept.Kept(None)
    scenes, beds, written = [], [], 0
    for i, s in enumerate(job["spans"]):
        row = {"lo": int(s["lo"]), "hi": int(s["hi"]), "kind": s.get("kind"),
               "on": bool(s.get("on")), "why": "", "info": [], "back": [], "holes": []}
        scenes.append(row)
        violent, made_to = row["kind"] == "violent", row["lo"]
        instead = s.get("instead")
        if instead is not None:
            row["no_shots"] = True
        must = violent and row["on"] and instead is not None
        cannot = NO_MODEL if split is None else "the %s could not be loaded" % (
            "film-sound splitter" if parts is None else "soft sounds") if violent and (parts is None or sounds is None) else ""
        try:
            if cannot and not must:
                raise ValueError(cannot)
            for lo, hi in scene_parts(row["lo"], row["hi"], rate,
                                      LONGEST_VIOLENT_S if violent else LONGEST_SCENE_S):
                run_at = silent_part(frames, lo, hi, slack)
                if run_at is None:
                    raise ValueError("the sound is not off where the scene is")
                shift, r_lo, r_hi = held(ranges, *run_at)
                w_lo, w_hi = max(r_lo, run_at[0] - context), min(r_hi, run_at[1] + context)
                here = (run_at[0] - w_lo, run_at[1] - w_lo)
                sound = np.array(film[w_lo + shift:w_hi + shift])
                one = lambda parts, sounds: kept_scene_part(
                    store, sound, here, w_lo, row["kind"],
                    [(max(0, a - w_lo), min(w_hi, b) - w_lo) for a, b in s.get("replaced") or []
                     if a < w_hi and w_lo < b], names, rate, int(spec.get("seed") or 0), split, listen, parts, sounds,
                    bool(s.get("gun")), None if instead is None else [[a - w_lo, b - w_lo, name] for a, b, name in instead
                                                                      if a < w_hi and w_lo < b])
                try:
                    if cannot:
                        raise ValueError(cannot)
                    bed, holes, info = one(parts, sounds)
                except (ValueError, RuntimeError, MemoryError, ArithmeticError) as e:
                    if not must:
                        raise
                    bed, holes, info = one(softscene.whole, sounds or softscene.Sounds({}, rate))
                    info["plain"] = str(e)[:200] or type(e).__name__
                row["info"].append(info)
                row["holes"] += [[w_lo + a, w_lo + b] for a, b in holes]
                rows = scenebed.pieces(here, holes, int(scenebed.PIECE_S * rate),
                                       1 if row["kind"] == "line" else int(scenebed.SHORTEST_S * rate))
                if row["on"] and row["kind"] != "line":
                    own = film[w_lo + shift:w_hi + shift]
                    rows, same = unlike(bed, own, here, holes, rate)
                    for a, b in same:
                        frames[w_lo + a:w_lo + b] = own[a:b]
                    row["back"] += [[w_lo + a, w_lo + b] for a, b in same]
                for a, b in rows:
                    block = np.clip(bed[:, a:b].T, -1.0, 1.0).astype("<f4")
                    frames[w_lo + a:w_lo + b] = block
                    keep.write(block.tobytes())
                    beds.append({"scene": i, "lo": w_lo + a, "hi": w_lo + b,
                                 "at": [w_lo + a, w_lo + b], "offset": written,
                                 "filled": True, "why": ""})
                    written += b - a
                made_to = hi
        except (ValueError, RuntimeError, MemoryError, ArithmeticError) as e:
            row["why"] = str(e)[:200] or type(e).__name__
            if must and s.get("gun"):
                row["holes"].append([made_to, row["hi"]])
            elif row["on"]:
                row["back"] += given_back(frames, film, ranges, made_to, row["hi"], slack)
        if on_done:
            on_done()
    return scenes, beds, written


def unlike(bed, own, here, holes, rate):
    """PURE. (changed, same): the spans of `here`, less its holes, where the new sound is not the
    film's own to the sample, in pieces, and the rest of it. Two changes closer than SEAM_S are
    one. `bed` is [C, T], `own` [T, C]."""
    lo, hi = here
    diff = np.flatnonzero((np.abs(bed[:, lo:hi].T.astype("<f4") - own[lo:hi]) > 0).any(axis=1)) + lo
    if not len(diff):
        return [], scenebed.without(here, holes)
    ends = np.flatnonzero(np.diff(diff) > int(SEAM_S * rate))
    spans = list(zip([int(diff[0])] + [int(diff[i + 1]) for i in ends],
                     [int(diff[i]) + 1 for i in ends] + [int(diff[-1]) + 1]))
    changed = [p for s in spans for p in scenebed.pieces(s, holes, int(scenebed.PIECE_S * rate), 1)]
    return changed, scenebed.without(here, scenebed.merged(changed + list(holes)))


def given_back(frames, film, ranges, lo, hi, slack):
    """[[a, b]]: the film's own sound put back into the silence of [lo, hi), or [] when it is
    not silent there or that sound was not kept (it is then as silent as it was handed over,
    which the engine sees: soundfill.make)."""
    run_at = silent_part(frames, lo, hi, slack)
    if run_at is None:
        return []
    try:
        shift, _a, _b = held(ranges, *run_at)
    except ValueError:
        return []
    a, b = run_at
    frames[a:b] = film[a + shift:b + shift]
    return [[a, b]]


def still_silent(spans, kept, words, slack):
    """PURE. What of the scenes at `spans` is silence that must stay one: all of it but the
    sound made for it, and the words muted inside it that this sound comes right up to (with
    the slack a mute is found by). A word with silence round it is part of that silence."""
    beside = [(a - slack, b + slack) for a, b in words
              if any(abs(k[0] - b) <= slack or abs(k[1] - a) <= slack for k in kept)]
    return [p for s in spans for p in scenebed.without(s, list(kept) + beside)]


NO_MODEL = "no separation model"
SHORTEST_COVER_S = 0.01              # under this a silence is the edge of a mute, not one


def owned(a, b, scenes, gaps, slack, longest):
    """PURE. [(scene or None, p, q)]: the silence [a, b) in pieces that each lie in one scene, or
    in a word's mute or outside every scene (None). The gate holds a piece against what the film
    had there, and that is kept in two places: a scene's sound in one file, with the words in it
    silent, and the sound of the words and of what stays silent in the other. An edge nearer
    than `slack` to another is the same edge."""
    edges = sorted(set(e for s in list(scenes) + list(gaps) for e in (s["lo"], s["hi"]) if a + slack < e < b - slack))
    cuts = [a]
    for e in edges:
        if e - cuts[-1] > slack:
            cuts.append(e)
    out = []
    for p, q in zip(cuts, cuts[1:] + [b]):
        mid, mine = (p + q) // 2, None
        if not any(g["lo"] <= mid < g["hi"] for g in gaps):
            mine = next((i for i, s in enumerate(scenes) if s["lo"] <= mid < s["hi"]), None)
        out += [(mine, u, v) for u, v in scenebed.pieces((p, q), [], longest, 1)]
    return out


def cover(frames, spec, names, rate, found, scenes, muted, keep, written, slack):
    """[bed]: room tone (roomtone.py) in every silence that is still in a mute when all else was
    tried, so that no mute is dead (decided 2026-12-28: every mute has some sound in it).
    A word's whole silence is that word's fill; any other is a row of beds, in pieces.
    Each says in "cover" why it is only that. What is not silent is not touched, and a word
    whose mute only half happened gets nothing: the gate has to hear that."""
    seed, beds = int(spec.get("seed") or 0), []
    # Nothing at all of a mute is measured, not even what was just made in it: a hiss made from
    # a hiss, a scene away, is not the film's room.
    # Of a scene that plays only its holes are a mute: a quiet moment in it is the film's own.
    off = [(g["lo"], g["hi"]) for g in found] + list(muted) + [
        p for s in scenes for p in (s["holes"] if s.get("on") else [(s["lo"], s["hi"])])]
    clear = scenebed.merged([(max(0, a - slack), min(len(frames), b + slack)) for a, b in off])
    broken = [(g["lo"], g["hi"]) for g in found if g["at"] is None]
    silent = roomtone.silences(frames, clear, int(SHORTEST_COVER_S * rate))
    for a, b in silent:
        words = [g for g in found if g["at"] is not None and not g["filled"] and tuple(g["at"]) == (a, b)]
        if any(p < b and a < q for p, q in broken):
            continue
        block, far = roomtone.tone(frames, names, a, b, clear, rate, seed)
        if block is None or not np.isfinite(block).all():
            continue
        frames[a:b] = block
        keep.write(block.tobytes())
        if words:
            for g in words:
                g.update(filled=True, offset=written, cover=g["why"] or NO_MODEL, far_s=round(far, 1), why="")
        else:
            for i, p, q in owned(a, b, scenes, found, slack, int(scenebed.PIECE_S * rate)):
                beds.append({"scene": i, "lo": p, "hi": q, "at": [p, q],
                             "offset": written + p - a, "filled": True, "why": "", "far_s": round(far, 1),
                             "cover": (scenes[i]["why"] if i is not None else "")
                             or "nothing else could be made there"})
        written += b - a
    return beds


def run(spec, split, on_progress=None, listen=None, parts=None, sounds=None):
    """The whole job on an open spec, given the model's `split` and, for its scenes, the
    listener's `listen`, and for the very violent ones the splitter's `parts` and the soft
    `sounds`. Returns (gaps, scenes, beds)."""
    rate, names = int(spec["rate"]), list(spec["channels"])
    c_n = len(names)
    frames = np.memmap(spec["pcm"], dtype="<f4", mode="r+")
    if len(frames) % c_n:
        raise ValueError("the sound file is not a whole number of %d-speaker frames" % c_n)
    frames = frames.reshape(-1, c_n)
    slack = int(spec.get("slack") or SLACK_S * rate)
    gaps = sorted((int(a), int(b)) for a, b in spec.get("gaps") or [] if b > a)
    muted = sorted((int(a), int(b)) for a, b in spec.get("muted") or [] if b > a)
    spans = [(int(s["lo"]), int(s["hi"])) for s in (spec.get("scenes") or {}).get("spans") or []]
    count, store = [0, len(spans) + len(gaps)], kept.Kept(spec.get("kept"))

    def one_done():
        count[0] += 1
        if on_progress:
            on_progress(min(count), count[1])

    scenes, beds, written = [], [], 0
    part = spec["fills"] + ".part"
    with open(part, "wb") as keep:
        if spans:
            if on_progress:
                on_progress(0, count[1])
            scenes, beds, written = make_scenes(frames, spec, names, rate, split, listen, keep,
                                                one_done, parts, sounds, store)
            sound = [b["at"] for b in beds] + [p for s in scenes for p in s["back"]]
            muted = sorted(muted + still_silent(spans, sound, gaps, slack))
    found, clear = locate(frames, gaps, muted + gaps, slack)
    todo, by_run, twins = [], {}, []
    for g in found:
        g.update(filled=False, offset=None, parts=None, why="")
        run_at = None if g["at"] is None else tuple(g["at"])
        if any(g["lo"] < b and a < g["hi"] for a, b in muted):
            # A word under a scene whose sound is off: that silence is the scene's, and a
            # fill would run on into it.
            g["why"] = "under a muted scene"
        elif run_at is None:
            g["why"] = "the sound is not off where the mute was asked for"
        elif run_at in by_run:
            twins.append((g, by_run[run_at]))                       # two plans, one mute
        else:
            by_run[run_at] = g
            todo.append(run_at)
    if split is None:
        for run_at in todo:
            by_run[run_at]["why"] = NO_MODEL
        todo = []
    groups = fillcore.clusters(todo, int(REACH_S * rate), len(frames), int(LONGEST_S * rate))
    count[1] = len(spans) + len(todo)
    if on_progress:
        on_progress(count[0], count[1])
    lifted = Sentences(spec.get("sentences"), names, [g["at"] for g in found if g["at"]])
    with open(part, "ab") as keep:
        for w_lo, w_hi, group in groups:
            fills = windows_fills(frames, names, w_lo, w_hi, group, clear, rate, int(spec.get("seed") or 0),
                                  split, lifted, store)
            for (a, b), (fill, parts) in zip(group, fills):
                g = by_run[(a, b)]
                g["parts"] = parts
                if fill is None:
                    g["why"] = "no sound either side of it to go by"
                elif not np.isfinite(fill).all():
                    g["why"] = "the fill came out as no number"
                elif frames[a:b].any():
                    # Looked at twice: once to find it, once with the fill in hand.
                    g["why"] = "the sound is not off where the mute was asked for"
                else:
                    block = np.clip(fill.T, -1.0, 1.0).astype("<f4")
                    frames[a:b] = block
                    keep.write(block.tobytes())
                    g.update(filled=True, offset=written)
                    written += len(block)
                one_done()
        try:
            lifted.finish(frames, names, rate, split, store)
        except (RuntimeError, MemoryError, ValueError, OSError) as e:
            lifted.failed(e)
        if spec.get("cover"):
            beds += cover(frames, spec, names, rate, found, scenes,
                          [(int(a), int(b)) for a, b in spec.get("muted") or []], keep, written, slack)
    # Two plans for one silence are one fill, and each says what became of it.
    for g, first in twins:
        g.update(filled=first["filled"], offset=first["offset"], why=first["why"])
    frames.flush()
    del frames
    os.replace(part, spec["fills"])
    return found, scenes, beds


def main(argv=None):
    ap = argparse.ArgumentParser(description="LocalAngel sound-fill worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None, help="cuda | mps | cpu (default: the best there is)")
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
        for key in ("pcm", "rate", "channels", "fills") + (() if spec.get("cover") else ("model",)):
            if not spec.get(key):
                raise ValueError("no %r in it" % key)
    except (OSError, ValueError) as e:
        print("ERR fill spec unreadable: %s" % e, flush=True)
        return 1
    if not spec.get("model"):
        return finish(a.out, spec, None, "cpu")
    if not os.path.isdir(spec["model"]):
        print("ERR no separation model at %s" % spec["model"], flush=True)
        return 1
    try:
        import torch
        import separator
        device = a.device or pick_device(torch.cuda.is_available(),
                                         torch.backends.mps.is_available())
        model = separator.Separator(spec["model"], device)
    except Exception as e:  # noqa: BLE001 — whatever stops the model loading is the report
        print("ERR could not load the separation model: %s" % str(e)[:300], flush=True)
        return 1

    def split(x, rate, pairs):
        try:
            return model.split(x, rate, pairs)
        except RuntimeError as e:
            # A graphics card another program has filled is not a reason to fill nothing
            # (run_describe.py has the same turn).
            if model.device == "cpu":
                raise
            print("NOTE %s could not run the model (%s); using the processor" % (
                model.device, str(e)[:120]), flush=True)
            model.device = "cpu"
            return model.split(x, rate, pairs)

    listen = parts = sounds = None
    if spec.get("scenes"):
        try:
            import audio_events
            session = audio_events.make_session(spec["scenes"]["listener"])

            def listen(mono, rate):
                return audio_events.tag(session, scenebed.for_listening(mono, rate))[0]

            listen.second = lambda mono, rate: audio_events.tag(session, scenebed.for_listening(mono, rate), 1.0)[0]
        except Exception as e:  # noqa: BLE001 — with nobody to listen, no scene is made
            print("NOTE no scene is made again: %s" % str(e)[:200], flush=True)

            def listen(mono, rate):
                raise ValueError("the sound listener could not be loaded")
        if spec["scenes"].get("sounds"):
            try:
                sounds = softscene.load_sounds(spec["scenes"]["sounds"], int(spec["rate"]))
            except Exception as e:  # noqa: BLE001 — what is lost of the story is then only named
                print("NOTE no sound is put in a scene: %s" % str(e)[:200], flush=True)
        if any(s.get("kind") == "violent" for s in spec["scenes"].get("spans") or []):
            try:
                import splitter
                three = splitter.Splitter(spec["scenes"]["splitter"], model.device)

                def parts(x, rate, speakers):
                    try:
                        return three.parts(x, rate, speakers)
                    except RuntimeError as e:
                        if three.device == "cpu":
                            raise
                        print("NOTE %s could not run the splitter (%s); using the processor" % (
                            three.device, str(e)[:120]), flush=True)
                        three.to("cpu")
                        return three.parts(x, rate, speakers)
            except Exception as e:  # noqa: BLE001 — a violent scene then keeps what it has
                print("NOTE no very violent scene is made again: %s" % str(e)[:200], flush=True)

    return finish(a.out, spec, split, lambda: model.device, listen, parts, sounds)


def finish(out, spec, split, device, listen=None, parts=None, sounds=None):
    """Do the job and write the answer. With no `split` there is room tone only. `device` may be
    asked for afterwards: a model can move to the processor on the way."""
    try:
        gaps, scenes, beds = run(spec, split, lambda n, total: print(
            "PROGRESS %d/%d" % (n, total), flush=True), listen, parts, sounds)
    except Exception as e:  # noqa: BLE001 — a fill that fails costs the edition nothing
        print("ERR the fill failed: %s" % str(e)[:300], flush=True)
        return 1
    part = out + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "model": os.path.basename(os.path.normpath(spec.get("model") or "")),
                   "device": device() if callable(device) else device, "rate": int(spec["rate"]),
                   "channels": list(spec["channels"]), "fills": spec["fills"], "gaps": gaps,
                   "scenes": scenes, "beds": beds}, f)
    os.replace(part, out)
    print("FILLS %s" % out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
