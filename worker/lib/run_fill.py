"""Worker entry point: fill the gaps muted words leave, from the film either side of them.

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, FILLS <path>, NOTE <text>, ERR <reason>.

WHY (user, 2026-12-28: "is there an ai in it yet that fills in the sound that's muted from
swear words"; 2026-12-27: "you can use audio outside of that block to fill it in with ai,
but don't use any audio that happens at the same time as the swear word").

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
as the silence it was, and says why.

A SCENE WHOSE SOUND IS MADE AGAIN is the second job (user-dictated 2026-12-28: "with sex scene
sounds try to isolate the sex noises and remove them while keeping the background noises";
scenebed.py). For those stretches alone the engine hands over the film's own sound, in a file
of its own (--spec "scenes"), cut to them and decoded through the WORD mutes: a swear word
said in such a scene is silence there too. What is made of it goes into the silence the scene
has in the first file, before the words are filled, so a word inside a scene is filled from
the scene's new sound. A scene that cannot be made stays silent and says why. Nothing here is a gate, and a failure here costs the
edition nothing: the engine encodes the plain mutes instead.

Input (--spec): {"pcm": path, "rate": n, "channels": [name, ...], "gaps": [[lo, hi], ...],
"muted": [[lo, hi], ...], "model": folder, "seed": n, "slack": n, "fills": path}; gaps,
muted spans and slack in SAMPLES of the pcm file (32-bit float, interleaved). Output (--out): {"schema", "model",
"device", "rate", "channels", "fills", "gaps": [{"lo", "hi", "at": [a, b], "offset",
"filled", "why", "parts"}]}; "offset" is where a fill starts in the fills file, in frames.
With scenes, the spec has "scenes": {"pcm": path, "ranges": [[lo, hi], ...] (what of the track
that file holds, in order), "spans": [{"lo", "hi", "kind"}], "listener": CED's file}, and the
answer has "scenes": [{"lo", "hi", "kind", "why", "info"}] and "beds": [{"scene", "lo", "hi",
"at", "offset", "filled", "why"}], a row for each piece of new sound (PIECE_S of it at most).
"""

import argparse
import json
import os
import sys

import numpy as np

import fillcore
import scenebed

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


def fill_window(x, names, gaps, muted, rate, seed, split, origin=0):
    """PURE given `split`. [(fill [C, n] or None, parts)] for each gap of one window.

    `x` is [C, T], the window's sound with every muted span silent; `gaps` and `muted` are
    in the window's own samples; `split(x, rate, pairs)` gives (background, voice). What the
    model says of a muted span is thrown away before anything is measured: it was shown
    silence there, and whatever it makes of silence is not the film."""
    pairs, _alone, front = fillcore.pairing(names)
    bg, voice = split(x, rate, pairs)
    bg, voice = np.array(bg, dtype=np.float64), np.array(voice, dtype=np.float64)
    for a, b in muted:
        bg[:, a:b] = 0.0
        voice[:, a:b] = 0.0
    out = []
    for lo, hi in gaps:
        out.append(fillcore.fill_gap(x, bg, voice[front], lo, hi, muted, rate, seed,
                                     key=origin + lo))
    return out


# A scene is made this much at a time: every speaker of it is in memory five times over.
LONGEST_SCENE_S = 180.0


def scene_parts(lo, hi, rate):
    """PURE. [lo, hi) in as few parts as fit LONGEST_SCENE_S."""
    n = max(1, int(np.ceil((hi - lo) / float(LONGEST_SCENE_S * rate))))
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


def make_scenes(frames, spec, names, rate, split, listen, keep, on_done=None):
    """(scenes, beds, frames written). Every scene's new sound, put into the silence it has in
    `frames` and into `keep`. One scene's failure is its own."""
    job = spec["scenes"]
    slack = int(spec.get("slack") or SLACK_S * rate)
    film = np.memmap(job["pcm"], dtype="<f4", mode="r").reshape(-1, len(names))
    ranges = [(int(a), int(b)) for a, b in job["ranges"]]
    context = int(scenebed.CONTEXT_S * rate)
    scenes, beds, written = [], [], 0
    for i, s in enumerate(job["spans"]):
        row = {"lo": int(s["lo"]), "hi": int(s["hi"]), "kind": s.get("kind"), "why": "", "info": []}
        scenes.append(row)
        try:
            for lo, hi in scene_parts(row["lo"], row["hi"], rate):
                run_at = silent_part(frames, lo, hi, slack)
                if run_at is None:
                    raise ValueError("the sound is not off where the scene is")
                shift, r_lo, r_hi = held(ranges, *run_at)
                w_lo, w_hi = max(r_lo, run_at[0] - context), min(r_hi, run_at[1] + context)
                x = np.array(film[w_lo + shift:w_hi + shift], dtype=np.float64).T
                here = (run_at[0] - w_lo, run_at[1] - w_lo)
                bed, _voice, holes, info = scenebed.make(
                    x, rate, names, here, split, listen, seed=int(spec.get("seed") or 0), key=w_lo)
                if not np.isfinite(bed).all():
                    raise ValueError("the scene's sound came out as no number")
                row["info"].append(info)
                for a, b in scenebed.pieces(here, holes, int(scenebed.PIECE_S * rate),
                                            int(scenebed.SHORTEST_S * rate)):
                    block = np.clip(bed[:, a:b].T, -1.0, 1.0).astype("<f4")
                    frames[w_lo + a:w_lo + b] = block
                    keep.write(block.tobytes())
                    beds.append({"scene": i, "lo": w_lo + a, "hi": w_lo + b,
                                 "at": [w_lo + a, w_lo + b], "offset": written,
                                 "filled": True, "why": ""})
                    written += b - a
        except (ValueError, RuntimeError, MemoryError, FloatingPointError) as e:
            row["why"] = str(e)[:200] or type(e).__name__
        if on_done:
            on_done()
    return scenes, beds, written


def still_silent(spans, kept, words, slack):
    """PURE. What of the scenes at `spans` is silence that must stay one: all of it but the
    sound made for it, and the words muted inside it that this sound comes right up to (with
    the slack a mute is found by). A word with silence round it is part of that silence."""
    beside = [(a - slack, b + slack) for a, b in words
              if any(abs(k[0] - b) <= slack or abs(k[1] - a) <= slack for k in kept)]
    return [p for s in spans for p in scenebed.without(s, list(kept) + beside)]


def run(spec, split, on_progress=None, listen=None):
    """The whole job on an open spec, given the model's `split` and, for its scenes, the
    listener's `listen`. Returns (gaps, scenes, beds)."""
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
    count = [0, len(spans) + len(gaps)]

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
                                                one_done)
            muted = sorted(muted + still_silent(spans, [b["at"] for b in beds], gaps, slack))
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
    groups = fillcore.clusters(todo, int(REACH_S * rate), len(frames), int(LONGEST_S * rate))
    count[1] = len(spans) + len(todo)
    if on_progress:
        on_progress(count[0], count[1])
    with open(part, "ab") as keep:
        for w_lo, w_hi, group in groups:
            x = np.array(frames[w_lo:w_hi], dtype=np.float64).T
            fills = fill_window(x, names, [(a - w_lo, b - w_lo) for a, b in group],
                                spans_in(clear, w_lo, w_hi), rate, int(spec.get("seed") or 0),
                                split, origin=w_lo)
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
    # Two plans for one silence are one fill, and each says what became of it.
    for g, first in twins:
        g.update(filled=first["filled"], offset=first["offset"], why=first["why"])
    frames.flush()
    del frames
    os.replace(part, spec["fills"])
    return found, scenes, beds


def main(argv=None):
    ap = argparse.ArgumentParser(description="Expurgate sound-fill worker")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None, help="cuda | mps | cpu (default: the best there is)")
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
        for key in ("pcm", "rate", "channels", "fills", "model"):
            if not spec.get(key):
                raise ValueError("no %r in it" % key)
    except (OSError, ValueError) as e:
        print("ERR fill spec unreadable: %s" % e, flush=True)
        return 1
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

    listen = None
    if spec.get("scenes"):
        try:
            import audio_events
            session = audio_events.make_session(spec["scenes"]["listener"])

            def listen(mono, rate):
                return audio_events.tag(session, scenebed.for_listening(mono, rate))[0]
        except Exception as e:  # noqa: BLE001 — with nobody to listen, no scene is made
            print("NOTE the scenes stay silent: %s" % str(e)[:200], flush=True)
            spec["muted"] = list(spec.get("muted") or []) + [
                [s["lo"], s["hi"]] for s in spec["scenes"].get("spans") or []]
            spec["scenes"] = None

    try:
        gaps, scenes, beds = run(spec, split, lambda n, total: print(
            "PROGRESS %d/%d" % (n, total), flush=True), listen)
    except Exception as e:  # noqa: BLE001 — a fill that fails costs the edition nothing
        print("ERR the fill failed: %s" % str(e)[:300], flush=True)
        return 1
    part = a.out + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "model": os.path.basename(os.path.normpath(spec["model"])),
                   "device": model.device, "rate": int(spec["rate"]),
                   "channels": list(spec["channels"]), "fills": spec["fills"], "gaps": gaps,
                   "scenes": scenes, "beds": beds}, f)
    os.replace(part, a.out)
    print("FILLS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
