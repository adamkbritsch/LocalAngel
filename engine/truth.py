"""Ground truth: what is ACTUALLY in a film, recorded by hand, against which the detector is scored.

Phase 4 exists this early for one reason: every threshold, padding and grouping change after this
point is an opinion until it is measured, and the thing worth measuring is per-category RECALL —
because a false positive costs Adam one keystroke and a miss costs the whole point of the tool.

THE CENTRAL HONESTY PROBLEM, and the reason this file is not just a list of boxes. Nobody is going
to hand-tag 165,000 frames of a feature film. So truth is always PARTIAL, and a harness that does
not know which frames were examined will report every untagged frame as either a miss or a false
positive — a number that looks like a measurement and is noise. `examined` therefore records the
frame spans a human actually looked at, and every metric is computed only inside them. A film with
no examined spans scores nothing at all rather than scoring zero.

TWO PROVENANCES, kept distinct because they have different biases:

  - `hand`: someone scrubbed the proxy and marked a region. Expensive and unbiased.
  - `review`: imported from a submitted review, where each moment Adam confirmed becomes a truth
    region. Nearly free, since the review has to happen anyway — but it can only contain what the
    DETECTOR showed him, so recall measured against it is an upper bound and says nothing about what
    Pass 1 never surfaced. The report prints the split rather than averaging it away, because
    "96% recall" derived entirely from review-provenance truth means "96% of what we already found,
    we found".

Boxes are normalised to the ACTIVE PICTURE AREA, the same space moments and tracks use, so nothing
has to be converted at comparison time — and a letterboxed film's truth does not silently drift
against its detections.
"""

import json
import os

SCHEMA_VERSION = 1

CATEGORIES = ("nudity", "violence", "sexual", "language")
# `claude`: an AI reviewer went through EVERY sampled frame of an examined span and marked what is
# there (added 2026-10-05, when Adam asked for an "absolute marker version" of each training title
# and could not view the material himself). It is exhaustive like `hand` — not limited to what the
# detector surfaced, so recall against it is a real measurement rather than review's upper bound —
# but it is a model's reading, so it is never filed as `hand` and the report names it separately.
PROVENANCE = ("hand", "review", "claude")


def new_truth(fingerprint, source_name, rate, total_frames, active_area=None):
    """PURE. An empty truth file for one film."""
    return {
        "schema": SCHEMA_VERSION,
        "fingerprint": fingerprint,
        "source_name": source_name,
        "rate": str(rate),
        "total_frames": int(total_frames or 0),
        "active_area": list(active_area) if active_area else None,
        # Frame spans a human actually examined. Metrics live only inside these.
        "examined": [],
        "regions": [],
        "created": None,
        "updated": None,
    }


def new_region(rid, category, start_frame, end_frame, label=None, boxes=None,
               provenance="hand", note=""):
    """PURE. One thing that is really there, over a frame span.

    `boxes` is [[frame, x, y, w, h], ...] — sparse, in active-area coordinates, interpolated
    linearly between entries by the metrics. An empty list means "present but not localised", which
    is a legitimate and important kind of truth: it is exactly what a blackout is the right answer
    for, and scoring it as if a box had been given would punish the correct behaviour."""
    return {
        "id": rid,
        "category": category,
        "label": label,
        "start_frame": int(start_frame),
        "end_frame": int(end_frame),
        "boxes": [[int(b[0])] + [round(float(v), 5) for v in b[1:5]] for b in (boxes or [])],
        "provenance": provenance if provenance in PROVENANCE else "hand",
        "note": note or "",
    }


# ---- examined spans -------------------------------------------------------------------------

def merge_spans(spans):
    """PURE. Sorted, non-overlapping [(a, b)]. Half-open, like every frame range in the project."""
    out = []
    for a, b in sorted((int(x[0]), int(x[1])) for x in spans or []):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def add_examined(truth, a, b):
    """Mutates. Record that frames [a, b) were looked at."""
    truth["examined"] = [list(s) for s in merge_spans((truth.get("examined") or []) + [[a, b]])]
    return truth["examined"]


def examined_frames(truth):
    """PURE. How many frames a human actually examined."""
    return sum(b - a for a, b in merge_spans(truth.get("examined") or []))


def inside_examined(truth, start_frame, end_frame):
    """PURE. The part of [start, end) that was examined, as spans.

    Used to clip both truth and detections before anything is counted — a detection half outside the
    examined region is judged only on the half that can be judged."""
    out = []
    for a, b in merge_spans(truth.get("examined") or []):
        lo, hi = max(a, int(start_frame)), min(b, int(end_frame))
        if hi > lo:
            out.append((lo, hi))
    return out


def overlaps_examined(truth, start_frame, end_frame):
    """PURE. Did any examined frame fall inside this span?"""
    return bool(inside_examined(truth, start_frame, end_frame))


# ---- geometry over time ---------------------------------------------------------------------

def box_at(boxes, frame):
    """PURE. The region's box on `frame`, linearly interpolated, or None if it has none.

    Before the first box and after the last, the nearest box is held — a hand-tagger marks the box
    where it is clearest, not on every frame, and extending the nearest one is the reading that
    matches what they meant."""
    rows = sorted(boxes or [], key=lambda b: int(b[0]))
    if not rows:
        return None
    if frame <= int(rows[0][0]):
        return tuple(float(v) for v in rows[0][1:5])
    if frame >= int(rows[-1][0]):
        return tuple(float(v) for v in rows[-1][1:5])
    lo = max((r for r in rows if int(r[0]) <= frame), key=lambda r: int(r[0]))
    hi = min((r for r in rows if int(r[0]) > frame), key=lambda r: int(r[0]))
    span = int(hi[0]) - int(lo[0])
    t = 0.0 if span <= 0 else (frame - int(lo[0])) / float(span)
    return tuple(float(a) + t * (float(b) - float(a))
                 for a, b in zip(lo[1:5], hi[1:5]))


def intersect_area(a, b):
    """PURE. Area of the intersection of two normalised (x, y, w, h) boxes."""
    if not a or not b:
        return 0.0
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return ix * iy


def box_area(b):
    """PURE."""
    return float(b[2]) * float(b[3]) if b else 0.0


def frame_overlap(a0, a1, b0, b1):
    """PURE. Number of frames two half-open ranges share."""
    return max(0, min(int(a1), int(b1)) - max(int(a0), int(b0)))


# ---- import from a reviewed map --------------------------------------------------------------

# Maps reviewed before 2026-12-27 carry the retired names (a box, a cut, a skip); they are read
# here as they were written, so those still count as "this was real".
REVIEW_COUNTS = ("blackout", "blackout+mute", "mute", "bleep",
                 "black_box", "cut", "cut+mask", "skip")


def from_segmap(sm, rid_prefix="r"):
    """PURE. (truth, stats) — a reviewed segment map turned into truth, provenance `review`.

    Every moment Adam decided as counting becomes a region; every moment he marked `doesnt_count`
    becomes an EXAMINED span with no region, which is just as informative — it says "a human looked
    here and there was nothing to mask", and that is what makes a false positive measurable.

    The bias is structural and is recorded rather than hidden: this can only contain what the
    detector put in front of him, so recall against it cannot see anything Pass 1 never surfaced.
    `evaluate` prints the provenance split for exactly that reason."""
    media = sm.get("media") or {}
    truth = new_truth(sm.get("fingerprint"), sm.get("source_name"), media.get("rate"),
                      media.get("total_frames"), media.get("active_area"))
    counted = ignored = 0
    for i, m in enumerate(sorted(sm.get("moments") or [],
                                 key=lambda x: (int(x["start_frame"]), str(x.get("id"))))):
        decision = m.get("decision", "pending")
        if decision == "pending":
            continue
        add_examined(truth, int(m["start_frame"]), int(m["end_frame"]))
        if decision not in REVIEW_COUNTS:
            ignored += 1
            continue
        counted += 1
        boxes = [[int(row[0])] + list(row[1:5]) for row in (m.get("observations") or [])]
        if not boxes and m.get("coarse_boxes"):
            peak = int(m.get("peak_frame", m["start_frame"]))
            boxes = [[peak] + list(m["coarse_boxes"][0])]
        truth["regions"].append(new_region(
            "%s%04d" % (rid_prefix, i), m.get("category"), m["start_frame"], m["end_frame"],
            label=m.get("label"), boxes=boxes, provenance="review",
            note="imported from a submitted review (decision %s)" % decision))
    return truth, {"counted": counted, "ignored": ignored,
                   "examined_frames": examined_frames(truth)}


# ---- persistence ----------------------------------------------------------------------------

def from_judged_frames(store, concept, set_name, stride, rid_prefix="j"):
    """PURE. (regions, examined) for one film, from a judged-FRAME store.

    The missing hop in the violence loop. The nudity path judges DETECTIONS and trains nothing from
    them directly; a concept probe trains from `truth`, and nothing converted one into the other, so
    frames judged for gore could be recorded and then not reach train_probe at all.

    EVERY JUDGED FRAME BECOMES AN EXAMINED SPAN, true or false, and that half is what makes the
    negatives legitimate. concepts.training_rows only treats a row as negative when it falls inside an
    examined span, precisely so that a frame nobody looked at is never trained on as "fine" — the
    failure that teaches a probe that whatever is in the unlooked-at frames is acceptable.

    A judged-TRUE frame becomes a region `stride` frames long, because a sample speaks for the frames
    it was drawn from: the same rule concepts.spans_above uses for its end bound, and the same reason.
    The region carries NO boxes, which is the honest encoding of a frame-level judgement — truth's own
    docstring says an empty box list means "present but not localised", and gore does not localise.

    `set_name` is REQUIRED and filters the store, because a truth file belongs to one film while the
    store spans every title anybody has judged. Folding another film's frames into this one's truth
    would put regions at frame numbers that mean nothing here, and the metrics would score them."""
    rows = []
    for v in (store or {}).values():
        if (v.get("concept") or v.get("label")) != concept:
            continue
        if v.get("set") != set_name:
            continue
        try:
            f = int(v.get("frame"))
        except (TypeError, ValueError):
            continue
        rows.append((f, bool(v.get("true")), v.get("judge") or "human"))
    rows.sort()
    step = max(1, int(stride))
    examined = merge_spans([(f, f + step) for f, _t, _j in rows])
    regions = []
    for i, (f, is_true, judge) in enumerate([r for r in rows if r[1]]):
        # WHO JUDGED IT carries through. Every region here used to be stamped "hand" and "judged by
        # eye", which stopped being true on 2026-10-05 when Claude began judging proposal sheets.
        ai = judge == "claude"
        regions.append(new_region("%s%04d" % (rid_prefix, i), category_for(concept), f, f + step,
                                  label=concept, boxes=[],
                                  provenance="claude" if ai else "hand",
                                  note=("judged by Claude on a proposal sheet" if ai
                                        else "judged by eye on a proposal sheet")))
    return regions, examined


def regions_from_frames(findings, stride, category_of, rid_prefix="c", provenance="claude",
                        max_gap=1):
    """PURE. Per-frame findings -> truth regions, one per label per run of consecutive samples.

    `findings` is [(frame, label, note)] where `frame` is a SAMPLED frame (a multiple of `stride`).
    Exhaustive review happens on sampled frames, but a region is a span of the film, so each run
    ends one stride past its last sample: the content is taken to persist until the next sample
    could have seen it gone, which is the same assumption the detector's own moments make.

    A gap of up to `max_gap` missing samples is BRIDGED. Two reviewers each miss the odd frame —
    motion blur, a body half out of shot — and splitting one continuous scene into a dozen regions
    would let a detector that found the scene score as if it had found one twelfth of it, or let one
    found fragment satisfy a region that is mostly elsewhere. Bridging one sample (half a second at
    2 fps) is the smallest gap that absorbs a blink without merging separate scenes.

    `category_of(label)` maps a label to its truth category ("nudity", "violence", ...)."""
    stride = max(1, int(stride or 1))
    by_label = {}
    for frame, label, note in findings or []:
        by_label.setdefault(label, {}).setdefault(int(frame), set())
        if note:
            by_label[label][int(frame)].add(str(note))
    out, n = [], 0
    for label in sorted(by_label):
        frames = sorted(by_label[label])
        run = [frames[0]]
        runs = []
        for f in frames[1:]:
            if f - run[-1] <= (max_gap + 1) * stride:
                run.append(f)
            else:
                runs.append(run)
                run = [f]
        runs.append(run)
        for r in runs:
            n += 1
            notes = sorted({x for f in r for x in by_label[label][f]})
            out.append(new_region("%s%04d" % (rid_prefix, n), category_of(label), r[0],
                                  r[-1] + stride, label, [], provenance,
                                  "; ".join(notes)[:300]))
    return out


def category_for(concept):
    """PURE. Which truth category a concept's regions belong in.

    Read from concepts.CONCEPTS rather than assumed: `sexual_act` is a violence-adjacent concept whose
    category is `sexual`, and filing it under violence would make concepts.training_rows treat every
    violence region as a negative for it."""
    import concepts
    return concepts.category(concept) or "violence"


def truth_path(truth_dir, fingerprint):
    """PURE. Keyed by content fingerprint, so a rename or a move does not orphan it."""
    return os.path.join(truth_dir, "%s.json" % fingerprint)


def save(truth, path, now=None):
    """Atomic. A half-written truth file would silently change every number measured against it."""
    truth["schema"] = SCHEMA_VERSION
    truth["updated"] = now or truth.get("updated")
    truth["created"] = truth.get("created") or truth["updated"]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(truth, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def load(path):
    """(truth, reason). None on anything unreadable — never a partial truth."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable: %s" % e
    if not isinstance(doc, dict) or "fingerprint" not in doc:
        return None, "not a truth file"
    if doc.get("schema") != SCHEMA_VERSION:
        return doc, "schema %s (expected %s) — migrate before scoring" % (doc.get("schema"),
                                                                         SCHEMA_VERSION)
    return doc, "loaded"


def merge(base, other):
    """PURE. Two truth files for the same film, combined.

    Hand-tagging one span at a time and importing a review are both partial, and neither should
    overwrite the other. Regions are concatenated (they are observations, not assertions about what
    is absent) and examined spans are unioned."""
    if base.get("fingerprint") != other.get("fingerprint"):
        return None
    out = dict(base)
    out["examined"] = [list(s) for s in merge_spans((base.get("examined") or []) +
                                                    (other.get("examined") or []))]
    seen = {r["id"] for r in base.get("regions") or []}
    extra = [r for r in other.get("regions") or [] if r["id"] not in seen]
    out["regions"] = list(base.get("regions") or []) + extra
    return out
