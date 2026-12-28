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
as the silence it was, and says why. Nothing here is a gate, and a failure here costs the
edition nothing: the engine encodes the plain mutes instead.

Input (--spec): {"pcm": path, "rate": n, "channels": [name, ...], "gaps": [[lo, hi], ...],
"muted": [[lo, hi], ...], "model": folder, "seed": n, "slack": n, "fills": path}; gaps,
muted spans and slack in SAMPLES of the pcm file (32-bit float, interleaved). Output (--out): {"schema", "model",
"device", "rate", "channels", "fills", "gaps": [{"lo", "hi", "at": [a, b], "offset",
"filled", "why", "parts"}]}; "offset" is where a fill starts in the fills file, in frames.
"""

import argparse
import json
import os
import sys

import numpy as np

import fillcore

SCHEMA = 1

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


def run(spec, split, on_progress=None):
    """The whole job on an open spec, given the model's `split`. Returns the result's gaps."""
    rate, names = int(spec["rate"]), list(spec["channels"])
    c_n = len(names)
    frames = np.memmap(spec["pcm"], dtype="<f4", mode="r+")
    if len(frames) % c_n:
        raise ValueError("the sound file is not a whole number of %d-speaker frames" % c_n)
    frames = frames.reshape(-1, c_n)
    slack = int(spec.get("slack") or SLACK_S * rate)
    gaps = sorted((int(a), int(b)) for a, b in spec.get("gaps") or [] if b > a)
    muted = sorted((int(a), int(b)) for a, b in spec.get("muted") or [] if b > a)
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
    written = 0
    done = 0
    if on_progress:
        on_progress(0, len(todo))
    with open(spec["fills"] + ".part", "wb") as keep:
        for w_lo, w_hi, group in groups:
            x = np.array(frames[w_lo:w_hi], dtype=np.float64).T
            fills = fill_window(x, names, [(a - w_lo, b - w_lo) for a, b in group],
                                spans_in(clear, w_lo, w_hi), rate, int(spec.get("seed") or 0),
                                split, origin=w_lo)
            for (a, b), (fill, parts) in zip(group, fills):
                g = by_run[(a, b)]
                g["parts"] = parts
                done += 1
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
                if on_progress:
                    on_progress(done, len(todo))
    # Two plans for one silence are one fill, and each says what became of it.
    for g, first in twins:
        g.update(filled=first["filled"], offset=first["offset"], why=first["why"])
    frames.flush()
    del frames
    os.replace(spec["fills"] + ".part", spec["fills"])
    return found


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

    try:
        gaps = run(spec, split, lambda n, total: print("PROGRESS %d/%d" % (n, total), flush=True))
    except Exception as e:  # noqa: BLE001 — a fill that fails costs the edition nothing
        print("ERR the fill failed: %s" % str(e)[:300], flush=True)
        return 1
    part = a.out + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "model": os.path.basename(os.path.normpath(spec["model"])),
                   "device": model.device, "rate": int(spec["rate"]),
                   "channels": list(spec["channels"]), "fills": spec["fills"], "gaps": gaps}, f)
    os.replace(part, a.out)
    print("FILLS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
