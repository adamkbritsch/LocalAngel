"""Finding the frames worth labelling, when there is no detector to point at them.

THE NUDITY LABELS CAME FOR FREE and violence has no equivalent. NudeNet hands back a box and a
score, so a contact sheet of "what the detector thinks" writes itself. Nothing in this pipeline
proposes a violent frame: the violence path is a linear probe over frozen embeddings, and a probe
cannot be trained until somebody has labelled frames, which cannot happen until something suggests
which frames to look at. That circularity is the whole reason violence has stayed inert — pass1 has
been logging "probes: none trained yet" since the day it was written.

THE PLAN ALREADY SAYS HOW TO BREAK IT: zero-shot scoring is too weak to be a decision rule (53.16
AUC against a 50.00 chance line on UCF-Crime) but is kept "only to rank which frames he labels
first". This module is that ranking, built from two priors that cost nothing and commit to nothing.

  1. A CHEAP PIXEL PRIOR. Blood is red and saturated, and a frame's red dominance is a couple of
     hundred bytes of arithmetic on a thumbnail. It is a terrible detector — firing on sunsets,
     brick, red clothing and every warm-graded interior — and an entirely adequate way to decide
     which forty frames of a two-hour film to look at first.
  2. NEAREST NEIGHBOURS IN EMBEDDING SPACE. Once a handful of frames have been confirmed by eye,
     the 768-d feature prints already computed for every scan will find more like them, across
     titles nobody has looked at. One confirmed frame is worth more as a query than as a label.

NEITHER PRIOR REACHES THE TRAINED MODEL. The probe trains on embeddings and is validated with whole
titles held out, so a prior that favours red frames biases WHICH frames get judged, never what the
judgement says or how the result is measured. That distinction is the only thing that makes mining
by a bad detector legitimate, and it is worth stating because the opposite — training on the frames
a prior liked and reporting accuracy over the same pool — is how a useless model looks excellent.

WHAT IT COSTS, and the honest limitation: a prior selects a biased sample, so the ratio of positives
to negatives among judged frames says nothing about their ratio in the film. Base rates must come
from somewhere else, exactly as they do for nudity, where the certain-negative library sweep supplies
them.

MEASURED 2026-09-24, AND THE RED PRIOR FAILED. Ranked across six titles chosen for their violence
(Deadpool, Game of Thrones S01E01 and S03, The Boys, Requiem for a Dream, The Witcher), the 36
reddest well-spread frames contained NO gore whatsoever. What they contained was explosions and
fire, sea sunsets, a market stall, a bowling alley under warm house lights, red clothing and a
close-up of lipstick. Two reasons, and the second is the one that generalises: these samples are
ten-minute excerpts and gore is a small fraction of even a violent film, but more fundamentally a
graded feature is FULL of red that is not blood, and blood in a dark scene is not especially red at
all. The prior is kept here because it is honest about what it is and costs nothing to run, but it
should not be used for gore again. The route the plan already names — a text-aligned embedder scored
zero-shot, used ONLY to rank what gets labelled — is the one that has not been tried yet, and
`cosine_neighbours` is ready for the moment a single confirmed frame exists to query with."""

import os

THUMB = 64
DEFAULT_LIMIT = 48
MIN_GAP_FRAMES = 48


def redness(path, thumb=THUMB):
    """How red-dominant and saturated a frame is, 0..1. None when it cannot be read.

    Measured on a thumbnail because the number is a ranking prior, not a measurement: a 64-pixel
    reduction of a 4K frame preserves "is there a lot of red here" perfectly and costs about a
    thousandth of the decode.

    The score is the mean over pixels of (R - max(G, B)) clipped at zero and scaled, so a grey or
    blue frame scores 0 and a uniformly crimson one approaches 1. Deliberately NOT mean red: a white
    frame has a high red channel and no red in it."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((thumb, thumb))
            px = list(im.getdata())
    except Exception:
        return None
    if not px:
        return None
    total = 0.0
    for r, g, b in px:
        total += max(0, r - max(g, b))
    return round(min(1.0, (total / len(px)) / 96.0), 4)


def spread(items, key, limit, min_gap=MIN_GAP_FRAMES):
    """PURE. Up to `limit` items, highest first, no two within `min_gap` of each other on `key`.

    The same rule the nudity sheets use, for the same reason: the top forty frames of a film by any
    per-frame prior are routinely forty consecutive samples of one shot, which is one judgement
    repeated forty times and a wasted sheet."""
    picked, used = [], []
    for it in sorted(items or [], key=lambda x: -float(x.get("score") or 0.0)):
        k = int(it.get(key) or 0)
        if all(abs(k - u) >= min_gap for u in used):
            picked.append(it)
            used.append(k)
            if len(picked) >= limit:
                break
    return picked


def rank_by_redness(set_dir, limit=DEFAULT_LIMIT, min_gap=MIN_GAP_FRAMES, thumb=THUMB):
    """[{frame, score, path}] for the reddest frames of one scan, spread across it."""
    fdir = os.path.join(set_dir, "frames")
    rows = []
    try:
        names = os.listdir(fdir)
    except OSError:
        return []
    for n in names:
        if not n.endswith(".jpg"):
            continue
        stem = n[:-4]
        if not stem.isdigit():
            continue
        p = os.path.join(fdir, n)
        s = redness(p, thumb)
        if s is None:
            continue
        rows.append({"frame": int(stem), "score": s, "path": p})
    return spread(rows, "frame", limit, min_gap)


def cosine_neighbours(vectors, names, seed_indices, k=64, exclude_within=None):
    """PURE-ish. [(index, similarity)] most like the seeds, by mean cosine similarity.

    Mean over seeds rather than max: max chases one seed and returns forty near-duplicates of it,
    which is the same wasted-sheet failure `spread` exists to prevent, one level up.

    `exclude_within` drops candidates whose frame number is within N of a seed's, so the neighbours
    are other moments rather than the seed's own shot."""
    import numpy as np

    v = np.asarray(vectors, dtype=np.float64)
    if v.ndim != 2 or not len(seed_indices):
        return []
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    unit = v / norms
    seeds = unit[list(seed_indices)]
    sim = unit.dot(seeds.T).mean(axis=1)

    seed_frames = []
    if exclude_within:
        for i in seed_indices:
            try:
                seed_frames.append(int(str(names[i]).split(".")[0]))
            except (ValueError, IndexError):
                pass

    out = []
    for i in np.argsort(-sim):
        i = int(i)
        if i in set(seed_indices):
            continue
        if exclude_within and seed_frames:
            try:
                f = int(str(names[i]).split(".")[0])
            except (ValueError, IndexError):
                f = None
            if f is not None and any(abs(f - sf) < exclude_within for sf in seed_frames):
                continue
        out.append((i, round(float(sim[i]), 4)))
        if len(out) >= k:
            break
    return out


def label_rows(store, concept):
    """PURE. [(set, frame, y)] for a concept from a judged-frame store."""
    return sorted((v.get("set"), int(v.get("frame")), 1 if v.get("true") else 0)
                  for v in (store or {}).values() if v.get("concept") == concept)


def coverage(store, concept):
    """PURE. {"true","false","sets"} — how much has been judged, and over how many titles.

    Titles, not frames, because a probe validated with whole titles held out needs several of them
    and forty judgements from one film measure that film."""
    rows = [v for v in (store or {}).values() if v.get("concept") == concept]
    return {"true": sum(1 for v in rows if v.get("true")),
            "false": sum(1 for v in rows if not v.get("true")),
            "sets": len({v.get("set") for v in rows})}
