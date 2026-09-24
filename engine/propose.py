"""Which frames to label for violence, proposed by the AUDIO track.

THE CIRCLE THIS IS TRYING TO BREAK. The violence path is a linear probe over frozen embeddings, and
pass1 has logged "probes: none trained yet" since the day it was written. A probe needs labelled
frames; labelling needs something to point at frames worth looking at; and nothing in this pipeline
proposes a violent frame — NudeNet hands back a box and a score, and there is no equivalent for gore.
mine.py was the first attempt at a proposer and it recorded its own failure: ranked across six titles
chosen for their violence, the 36 reddest well-spread frames contained NO gore at all — explosions,
sunsets, a market stall, a bowling alley, red clothing, lipstick. A graded feature is full of red that
is not blood, and blood in a dark scene is not especially red.

SO PROPOSE FROM THE MODALITY THAT ALREADY WORKS. CED is integrated, measured, licence-clean and cheap
(0.0126 s per window, so a two-hour film is tagged in about 1.5 minutes), and it already scores every
AudioSet class Discretion cares about: Gunshot, Explosion, Machine gun, Shatter, Smash, Breaking,
Slap, Whip, Scream, Shout, Yell, Battle cry, Wail. Those events are where violence IS, to a far
better approximation than red pixels, and every scan that has run through pass1 with audio already
has the matrix on disk.

WHAT THIS IS NOT. It is not a detector and it must never become one. audioset.py's own rule is that
audio is the SECOND of two votes and cannot be trusted alone — it cannot tell a film's gunshot from a
door slam, and a scream is a scream in a comedy too. This module only decides which forty frames of a
film a person looks at first, which is the one job a biased, wrong-half-the-time signal is perfectly
suited to. The same argument mine.py makes: a prior that chooses WHICH frames get judged never
reaches the trained model, because the probe trains on embeddings and is validated with whole titles
held out. Selection bias in the labelling pool is legitimate; selection bias in the measurement is
not, and the two are kept apart by that held-out validation.

WHAT IT CANNOT TELL YOU, and this is the number to watch: the hit rate is UNMEASURED. Redness got 0
of 36 and was honest about it. This proposer has never been run against a real audio matrix, because
there is no film and no ced-base in this container. Its first run is a measurement, and if it returns
sheets with no gore in them either, it belongs in the same paragraph as the red prior rather than in
the pipeline. docs/VIOLENCE.md says what to do in that case.

THE WINDOW IS ASYMMETRIC FOR GORE, which is the one piece of real modelling here. The sound of an
impact and the sight of a wound are not simultaneous: the shot fires, and the consequence is on
screen for the seconds after. So a gore proposal leads the event by a second and trails it by four.
`fighting` is symmetric, because there the sound and the action are the same instant.
"""

import os

import audioset
import mine

# Frames per proposal sheet. verify.build_sheet lays out 4 columns of 320 px cells, so 48 is twelve
# rows — about as much as anybody judges in one sitting without the last row getting a worse look
# than the first.
DEFAULT_LIMIT = 48

# Seconds of video either side of an audio event to treat as candidate material. Per concept, because
# the relationship between the sound and the picture is not the same for both.
WINDOW_SECONDS = {
    "gore": (1.0, 4.0),        # the wound is the AFTERMATH of the sound
    "fighting": (1.0, 1.0),    # the blow and its sound are the same instant
}
DEFAULT_WINDOW = (1.0, 2.0)

# WHICH AUDIO EVENTS PROPOSE WHICH CONCEPT, and this is deliberately NOT audioset.CORROBORATES.
#
# That table answers a different question. Corroboration is the second of two votes on a moment that
# will go in front of Adam, so it is conservative on purpose: `gore` accepts only distress sounds,
# because a gunshot does not mean there is blood on screen. Proposal is the opposite trade — it is
# choosing which forty frames somebody LOOKS at, where a wrong guess costs a glance and a missed one
# costs the label that would have trained the probe. Most gore in a film follows gunfire or an impact
# with nobody screaming at all, so proposing gore from distress sounds alone would throw away the
# majority of the candidates before anybody looked.
#
# Kept here rather than widened in audioset.py because that table is load-bearing for the live fusion
# rule, and loosening it would quietly loosen what reaches the review queue.
PROPOSES = {
    "gore": dict(list(audioset.GUNFIRE.items()) + list(audioset.IMPACT.items())
                 + list(audioset.DISTRESS.items())),
    "fighting": dict(list(audioset.GUNFIRE.items()) + list(audioset.IMPACT.items())
                     + list(audioset.DISTRESS.items())),
}


def loud_windows(matrix, ids, threshold=audioset.THRESHOLD):
    """PURE. [(window_index, label, probability)] for every window where one of `ids` fires.

    One row per window carrying only its STRONGEST event, because the sheet caption has room for one
    reason and "Gunshot 0.74" is a reason a person can act on. `ids` is {class_id: display_name},
    the shape audioset.py's groups already have.

    `matrix` rows are PROBABILITIES despite the tensor being named `logits` — measured 2026-09-23,
    the sigmoid is already applied inside CED's graph, and applying another one turns a gunshot
    probability of 0.00003 into 0.5000."""
    out = []
    rows = [] if matrix is None else matrix
    for w, row in enumerate(rows):
        best = None
        for i, name in (ids or {}).items():
            if i < len(row):
                v = float(row[i])
                if v >= threshold and (best is None or v > best[1]):
                    best = (name, v)
        if best is not None:
            out.append((w, best[0], round(best[1], 4)))
    return out


def candidate_span(window_index, rate, lead_s, trail_s, hop_seconds=audioset.HOP_SECONDS,
                   window_seconds=audioset.WINDOW_SECONDS):
    """PURE. (start_frame, end_frame) of video worth looking at around one audio window.

    Built on audioset.window_frames so the audio and the video agree about where a window is — that
    conversion goes through the film's rational rate, and doing it twice in two places is how the two
    halves of a fusion end up a second apart."""
    fr = audioset.window_frames(window_index, rate, hop_seconds, window_seconds)
    if fr is None:
        return None
    import timing
    r = timing.parse_rate(rate)
    if r is None:
        return None
    lead = int(float(lead_s) * float(r))
    trail = int(float(trail_s) * float(r))
    return (max(0, fr[0] - lead), fr[1] + trail)


def frames_inside(sampled_frames, span):
    """PURE. The sampled frames that fall inside a [start, end) span.

    Sampled frames, not every frame: only the sampled ones exist as JPEGs on disk, and only those can
    be put on a sheet or embedded. A span with no sampled frame in it proposes nothing rather than
    proposing its nearest neighbour, which would put a frame on a sheet that the event was not
    actually about."""
    a, b = span
    return [int(f) for f in sampled_frames or [] if a <= int(f) < b]


def propose(concept, matrix, sampled_frames, rate, limit=DEFAULT_LIMIT,
            threshold=audioset.THRESHOLD, min_gap=mine.MIN_GAP_FRAMES):
    """PURE. [{frame, label, score, box, audio, at_seconds}] — the frames to judge first.

    Shaped like a detection deliberately, with a FULL-FRAME box: verify.build_sheet, verify.record
    and the judged store all already work on that shape, so a proposal sheet is judged with the same
    machinery and lands in the same store as a nudity sheet. The box is the whole frame because that
    is the truth — an audio event localises nothing in space, and a box drawn anywhere else would be
    a claim nobody can support.

    Spread across the film by mine.spread, for the reason every sheet in this project is: the loudest
    forty windows of an action film are routinely forty consecutive seconds of one sequence, which is
    one judgement repeated forty times."""
    ids = PROPOSES.get(concept) or {}
    if not ids:
        return []
    lead, trail = WINDOW_SECONDS.get(concept, DEFAULT_WINDOW)
    rows = []
    seen = set()
    for w, label, prob in loud_windows(matrix, ids, threshold):
        span = candidate_span(w, rate, lead, trail)
        if span is None:
            continue
        for f in frames_inside(sampled_frames, span):
            if f in seen:
                continue
            seen.add(f)
            rows.append({"frame": f, "label": concept, "score": prob,
                         "box": [0.0, 0.0, 1.0, 1.0], "audio": label,
                         "at_seconds": round(w * float(audioset.HOP_SECONDS), 2)})
    return sorted(mine.spread(rows, "frame", limit, min_gap), key=lambda r: r["frame"])


def proposals_document(concept, rows, set_name="", note=""):
    """PURE. The detections-shaped document verify.build_sheet can read.

    `detections` rather than `proposals` as the key, because that is the key build_sheet looks for and
    a second shape would mean a second code path through the sheet builder for no gain."""
    return {"set": set_name, "concept": concept, "proposed_by": "audio",
            "note": note or ("candidate frames for LABELLING only — an audio event is not a "
                             "detection, and this file is not evidence of anything"),
            "detections": list(rows or [])}


def main(argv=None):
    """Write one scan's proposal file. Needs numpy only for reading the audio matrix off disk."""
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(
        description="Propose frames to label for a violence concept, from the audio events")
    ap.add_argument("set_dir", help="a scan directory holding frames/ and audio_events.npz")
    ap.add_argument("--concept", default="gore", choices=sorted(PROPOSES))
    ap.add_argument("--rate", required=True, help="the film's exact rational rate, e.g. 24000/1001")
    ap.add_argument("--stride", type=int, required=True, help="the sampling stride pass1 used")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--threshold", type=float, default=audioset.THRESHOLD)
    ap.add_argument("--out", default=None, help="default: <set_dir>/proposals.json")
    a = ap.parse_args(argv)

    import numpy as np
    import frames as frames_mod
    npz = os.path.join(a.set_dir, "audio_events.npz")
    if not os.path.exists(npz):
        print("no audio_events.npz in %s — run pass1 with audio first" % a.set_dir)
        return 1
    matrix = np.load(npz)["events"]
    sampled = [f for f, _p in frames_mod.sampled_frames(os.path.join(a.set_dir, "frames"),
                                                        a.stride)]
    rows = propose(a.concept, matrix, sampled, a.rate, a.limit, a.threshold)
    out = a.out or os.path.join(a.set_dir, "proposals.json")
    doc = proposals_document(a.concept, rows, os.path.basename(a.set_dir.rstrip("/")))
    tmp = out + ".part"
    with open(tmp, "w") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(tmp, out)
    heard = {}
    for r in rows:
        heard[r["audio"]] = heard.get(r["audio"], 0) + 1
    print("%d candidate frame(s) for %s from %d audio window(s): %s"
          % (len(rows), a.concept, int(getattr(matrix, "shape", [0])[0]),
             ", ".join("%s x%d" % (k, v) for k, v in sorted(heard.items(), key=lambda kv: -kv[1]))
             or "nothing above threshold"))
    print("wrote %s" % out)
    print("NOTE: these are frames to LOOK AT, not findings. The hit rate of this proposer is "
          "unmeasured; if a sheet comes back with no %s in it, say so in docs/VIOLENCE.md the way "
          "the red prior is recorded in mine.py." % a.concept)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
