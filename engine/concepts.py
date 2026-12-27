"""Violence and non-nude sexual content: what the probes are for, and what a probe score may decide.

THE POLICY IS DELIBERATELY WEAKER THAN THE NUDITY PATH, and every constraint here comes from
measurement rather than caution for its own sake.

  - NOTHING HERE IS EVER AUTO-ACCEPTED. Every moment lands in `review`. The whole WSVAD family of
    published violence detectors was rejected in Phase 0 for a reason that applies to anything
    trained on this data: on hard-normal test sets MGFN's false-alarm rate goes 3.3% -> 30% and
    VadCLIP's 2.4% -> 44.2%, which the authors attribute to severe scene overfitting. A filter
    behaving that way on ordinary dialogue would feel broken.
  - GORE DOES NOT LOCALISE, so its default action is BLACKOUT rather than a box. On SA-Co/Gold the
    best open-vocabulary detector in Meta's own table scores cgF1 24.6 against a human ceiling of
    72.8. A guessed rectangle over a wound is worse than an honest blackout.
  - VIOLENCE REQUIRES BOTH MODALITIES TO AGREE. A visual probe alone on frames sampled at 2 fps
    cannot see a muzzle flash (1-3 frames), and the audio alone cannot tell a gunshot in a film from
    a door slam. Requiring agreement is what keeps the review queue small enough to be worth using.
  - TWO THINGS ARE OUT OF SCOPE AND SAID SO. A single frame cannot carry implied sex or intense
    sensuality at all — a still of two clothed people in a bed is identical filtered or not — so
    those depend on shot-level pooling plus the audio track, and are not claimed here.

A concept's threshold is not a constant in this file. It is fitted per concept from labelled frames
by linearhead.threshold_for_recall, stored beside the head, and re-derivable without re-embedding —
the same discipline as the nudity floors.
"""

import os

import nudity_labels
import truth as truth_mod

# severity 1-5 on the same scale nudity_labels uses, so one tier threshold governs everything.
CONCEPTS = {
    "gore": {
        "category": "violence",
        "severity": 4,
        "localises": False,          # blackout, not a guessed box
        "needs_audio": False,        # blood on screen is visible without a sound
        "description": "open wounds, blood, mutilation",
    },
    "fighting": {
        "category": "violence",
        "severity": 2,
        "localises": False,
        "needs_audio": True,         # without audio agreement this fires on every action scene
        "description": "physical fighting or gunfire without visible blood",
    },
    "sexual_act": {
        "category": "sexual",
        "severity": 4,
        "localises": False,          # blackout: the spec's own instinct, and the measurements agree
        "needs_audio": False,
        "description": "sexual activity without nudity",
    },
}

# What each tier does with a concept at its severity. Reuses nudity_labels.TIER_THRESHOLD so a tier
# means one thing across the whole tool rather than two things that drift apart.
DEFAULT_ACTION_LOCALISED = "blackout"   # no partial cover since 2026-12-27
DEFAULT_ACTION_UNLOCALISED = "blackout"

# A probe span has to persist to be believed. At 2 fps a single frame above threshold is noise;
# two consecutive samples is 0.5 s of agreement.
MIN_CONSECUTIVE = 2
# ...and a gap this short inside a span does not end it, for the same reason the nudity tracker holds
# a box: the subject did not leave, the classifier wobbled.
MAX_GAP = 2


def known(name):
    """PURE."""
    return name in CONCEPTS


def severity(name):
    """PURE."""
    return int((CONCEPTS.get(name) or {}).get("severity") or 0)


def category(name):
    """PURE."""
    return (CONCEPTS.get(name) or {}).get("category")


def masked_at(name, tier):
    """PURE. Does `tier` act on this concept by default?"""
    floor = nudity_labels.TIER_THRESHOLD.get(tier, nudity_labels.TIER_THRESHOLD["PG"])
    sev = severity(name)
    return sev > 0 and sev >= floor


def suggested_decision(name, tier):
    """PURE. What the review card opens showing.

    An unlocalisable concept suggests `blackout` even though a box would look tidier, because a box
    drawn where the model cannot actually point is a lie that Adam would have to catch by eye."""
    if not masked_at(name, tier):
        return "doesnt_count"
    spec = CONCEPTS.get(name) or {}
    return DEFAULT_ACTION_LOCALISED if spec.get("localises") else DEFAULT_ACTION_UNLOCALISED


# ---- turning per-frame scores into spans -----------------------------------------------------

def spans_above(frames, scores, threshold, min_consecutive=MIN_CONSECUTIVE, max_gap=MAX_GAP,
                stride=1):
    """PURE. [(start_frame, end_frame)] where the probe is above threshold, in SOURCE frames.

    `frames` are the source frame numbers of the sampled rows, ascending. A run is kept only if it
    spans `min_consecutive` samples, and a gap of up to `max_gap` samples does not break it. The end
    is exclusive and extends one stride past the last sample, because a sample speaks for the stride
    of frames it was drawn from.

    SORTED HERE, not trusted. The embedding worker stores rows in FILENAME order ("0", "10008",
    "10020" ... "12"), and pass1 passed them straight in, so runs were built between rows that are
    neighbours in the file and minutes apart in the film (live-caught 2026-10-06)."""
    pairs = sorted((int(f), s) for f, s in zip(frames, scores) if int(f) >= 0)
    frames = [f for f, _s in pairs]
    hits = [f for f, s in pairs if s >= threshold]
    if not hits:
        return []
    runs, cur = [], [hits[0], hits[0], 1]
    order = {f: i for i, f in enumerate(frames)}
    for f in hits[1:]:
        gap_samples = order[f] - order[cur[1]]
        if gap_samples <= max_gap + 1:
            cur[1] = f
            cur[2] += 1
        else:
            runs.append(cur)
            cur = [f, f, 1]
    runs.append(cur)
    return [(a, b + int(stride)) for a, b, n in runs if n >= min_consecutive]


def spans_hysteresis(frames, scores, seed, extend, window_frames, min_consecutive=MIN_CONSECUTIVE,
                     max_gap=MAX_GAP, stride=1):
    """PURE. spans_above at `extend`, kept only where a span at `seed` lies within `window_frames`.

    WHY TWO THRESHOLDS, measured 2026-10-07 against whole-film truth for five titles with the head
    for each trained on the other four. One threshold could not both find gore and stay quiet:
    at the shipped 0.0617, 21 of 144 gore regions raised no moment at all — Drive (2011) alone lost 10
    of 29, nearly all of them the SAME scene continuing (the bathroom after the garage, the spatter
    around a motel shot that did fire, the walk after the pizzeria) — and lowering the one threshold
    far enough to catch them buried every film under false moments (0.02: 1,337 false on Drive).
    Gore is a scene, not a flash: where the probe is sure of one shot, the shots beside it deserve a
    lower bar, and nowhere else does. Seed 0.10, extend 0.02, 60 s: 2 of 144 missed held out, at
    about 60% more false moments than before — a miss ships to the family, a false card costs a
    glance.

    RE-MEASURED 2026-10-07 on NINE titles with whole-film truth (each held out in turn): the old
    single threshold missed 15 of 168 regions; 0.10 / 0.02 / 60 s missed 3, and 120 s missed 1 (a
    3-second laptop photo in Barry) for about 17% more cards than 60 s. The head ships with 120 s."""
    seeds = spans_above(frames, scores, seed, min_consecutive, max_gap, stride)
    if not seeds:
        return []
    low = spans_above(frames, scores, extend, min_consecutive, max_gap, stride)
    w = int(window_frames)
    return [(a, b) for a, b in low if any(a <= sb + w and b >= sa - w for sa, sb in seeds)]


def fuse(visual_spans, audio_spans, needs_audio):
    """PURE. The spans that survive the two-modality rule.

    When a concept needs audio, only the part of a visual span that an audio event agrees with is
    kept — intersection, not union. A union would make the queue larger than either detector alone,
    which is the opposite of what fusion is for."""
    if not needs_audio:
        return list(visual_spans or [])
    out = []
    for va, vb in visual_spans or []:
        for aa, ab in audio_spans or []:
            lo, hi = max(va, aa), min(vb, ab)
            if hi > lo:
                out.append((lo, hi))
    return truth_mod.merge_spans(out)


def moments_from_spans(name, spans, shots, tier, scores_by_span=None):
    """PURE. Concept spans -> moment dicts in the shape segmap.new_moment wants.

    Confined to one shot each, like every other moment, so the invariant that no moment crosses a
    segment boundary keeps holding — by SPLITTING a span at every cut it crosses, one moment per
    shot. It used to clip a span to the shot it started in and discard the rest (live-caught
    2026-10-06 against whole-film truth: gore is cut fast, so held-out frame recall was 70-80% while
    moment recall was 29-43%). `bucket` is ALWAYS review: see the module docstring."""
    import bisect
    out = []
    spec = CONCEPTS.get(name) or {}
    ends = [int(hi) for _lo, hi in shots or []]
    for i, (a, b) in enumerate(spans or []):
        conf = (scores_by_span or {}).get((a, b), 0.0)
        shot = bisect.bisect_right(ends, int(a))       # first shot that ends after `a`
        while shot < len(shots) and shots[shot][0] < b:
            lo, hi = shots[shot]
            a2, b2 = max(a, lo), min(b, hi)
            if b2 > a2:
                out.append(_concept_moment(name, spec, a2, b2, shot, conf, tier))
            shot += 1
    return out


def _concept_moment(name, spec, a2, b2, shot, conf, tier):
    """PURE. One concept moment inside one shot."""
    return {
        "category": spec.get("category"),
        "label": name,
        "start_frame": int(a2),
        "end_frame": int(b2),
        "shot_id": shot,
        "severity": severity(name),
        "confidence": float(conf),
        "bucket": "review",
        "sources": ["probe"] + (["audio"] if spec.get("needs_audio") else []),
        "coarse_boxes": [],          # unlocalisable by design; blackout is the honest answer
        "suggested_decision": suggested_decision(name, tier),
        "frames": [],
        "observations": [],
    }


# ---- training sets from Phase 4's truth -------------------------------------------------------

def training_rows(truth, frames, concept):
    """PURE. (indices, labels) — which embedded rows are positive and negative for `concept`.

    POSITIVE: the row's source frame falls inside a truth region of this concept's category whose
    label is this concept (or unlabelled, which a hand-tagger is allowed to leave).
    NEGATIVE: the row was EXAMINED and is not inside any region of the same category.

    Rows outside every examined span are returned in neither list. That is the same rule the harness
    scores by, and it matters more here: a frame nobody looked at is not a negative, and training on
    it as one teaches the probe that whatever it contains is fine."""
    cat = category(concept)
    # A truth file that says which categories were examined vouches for nothing outside them. Drive
    # (2011)'s file was written for nudity alone on 2026-10-07, before its gore had been judged, and
    # without this every one of its frames — the elevator and the motel included — would have been
    # handed to the gore probe as a certain negative. Absent means every category, which is what
    # every file written before the field existed meant.
    cats = truth.get("examined_categories")
    if cats is not None and cat not in cats:
        return [], []
    regions = [r for r in truth.get("regions") or [] if r.get("category") == cat]
    mine = [r for r in regions if not r.get("label") or r.get("label") == concept]
    idx, y = [], []
    for i, f in enumerate(frames):
        f = int(f)
        if not truth_mod.overlaps_examined(truth, f, f + 1):
            continue
        in_mine = any(int(r["start_frame"]) <= f < int(r["end_frame"]) for r in mine)
        in_cat = any(int(r["start_frame"]) <= f < int(r["end_frame"]) for r in regions)
        if in_mine:
            idx.append(i)
            y.append(1.0)
        elif not in_cat:
            idx.append(i)
            y.append(0.0)
        # in_cat but not in_mine: a different concept of the same category. Neither positive nor a
        # safe negative, so it is left out rather than guessed at.
    return idx, y


def uncertainty_order(scores):
    """PURE. Row indices ordered by how little the probe knows — closest to 0.5 first.

    This is what replaces zero-shot prompt ranking for deciding which frames Adam labels next, and
    it is a better question to ask: the most informative frame is the one the current probe cannot
    call, not the one a sentence happened to match."""
    # `scores` arrives from linearhead.score, which returns a numpy array — so this must never be
    # `scores or []`, whose truthiness raises on any array with more than one element.
    rows = [] if scores is None else list(scores)
    return [i for i, _d in sorted(((i, abs(float(s) - 0.5)) for i, s in enumerate(rows)),
                                  key=lambda p: p[1])]


def head_path(heads_dir, concept, revision):
    """PURE. Keyed by embedder revision: a head trained in one embedding space must never be used
    to score vectors from another, and Apple ships more than one revision."""
    return os.path.join(heads_dir, "%s.r%d.json" % (concept, int(revision)))
