"""Turning sparse per-frame detections into reviewable moments.

A DETECTED moment is one subject within ONE shot (`group_detections`). The other two kinds are not: a
word's mute is the word's own time (`language_moments`), and a scene VidAngel marks runs across cuts
(vidalign.visual_seeds). Nothing after the scan leans on a moment ending at a cut: the render covers
frames by their number, whichever piece of the film they are in (framepipe).

For a film whose filters were chosen before the scan, which is every film since 2026-12-27, the detector
is not asked (pass1, `detect_why`), so of this module only `language_moments` runs.

Detections arrive only on sampled frames — every 12th at 2 fps — so the grouping has to bridge the
gaps. Association is (same label) AND (same shot) AND (boxes overlap), walking forward in sampled
order. A single shot yields MULTIPLE moments when two subjects are present, which is why
association is per-track rather than per-label-per-shot.

SHOT-LEVEL PROPAGATION (user-dictated 2026-09-22) is the cheapest recall win available. At 2 fps a
body present for a whole shot is only DETECTABLE in some of its frames — which is exactly what "out
of focus" looks like to a detector. So a moment extends to its shot's bounds, with the box tracked
and interpolated through the frames where confidence dropped. The region does not flicker in and
out; only the detector's confidence does.
"""

import nudity_labels

# How many CONSECUTIVE MISSED samples a track tolerates before it is closed, even inside one shot.
# This is the out-of-focus tolerance: at 2 fps a subject that goes soft for a beat produces exactly
# this pattern, and a track that broke on every gap would yield a card per fragment.
# Two missed samples spans (2+1)*stride source frames — 36 frames, ~1.5 s at 23.976. Beyond that a
# reappearance is more likely a different subject than the same one.
MAX_MISSED_SAMPLES = 2

# Box padding, as a fraction of each side. 30-40% (user-dictated) — roughly double the spec's 15%,
# because 640m on a letterboxed 2160p frame is a ~6x downscale and its boxes are correspondingly
# coarse. A box slightly too large is acceptable; a box that misses is a failure.
PAD_FRACTION = 0.35

MIN_BOX_FRACTION = 0.02        # of the active area's shorter side; smaller is noise, not a subject

# Confidence -> bucket. A moment lands in `review` unless it is both high-scoring and high-severity.
HIGH_CONFIDENCE = 0.55
LOW_CONFIDENCE_FLOOR = 0.12    # below this a detection is not even offered


def iou(a, b):
    """PURE. Intersection over union of two normalised (x, y, w, h) boxes."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return (inter / union) if union > 0 else 0.0


def pad_box(box, fraction=PAD_FRACTION):
    """PURE. Grow a normalised box by `fraction` of its own size per side, clamped to [0, 1].

    Clamping matters: a subject at the frame edge would otherwise get a box with a negative origin,
    which drawbox silently treats as 0 and which would shift the mask."""
    x, y, w, h = box
    dx, dy = w * fraction, h * fraction
    nx, ny = max(0.0, x - dx), max(0.0, y - dy)
    nw = min(1.0 - nx, w + 2 * dx)
    nh = min(1.0 - ny, h + 2 * dy)
    return (nx, ny, nw, nh)


def union_box(boxes):
    """PURE. Smallest normalised box containing all of `boxes`."""
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return (x0, y0, x1 - x0, y1 - y0)


def big_enough(box, min_fraction=MIN_BOX_FRACTION):
    """PURE. Is the box worth masking at all? Filters detector noise, not small subjects — the
    person-crop path is what recovers those, at native resolution."""
    _x, _y, w, h = box
    return min(w, h) >= min_fraction


def bucket_for(confidence, sev, label=None, tier="PG", cal=None):
    """PURE. high_confidence | review | low_confidence | None (not offered at all).

    Only nudity at severity 4+ can be auto-accepted. Violence and non-nude sexual content never
    reach high_confidence — the spec is explicit that they land in `review` at best.

    `low_confidence` IS NEVER RETURNED FOR SOMETHING THE TIER WOULD MASK, and that clause is the
    whole reason this function takes a label. The bug it closes, found 2026-09-23: the 0.25 test
    used to be applied before severity was consulted, so a FEMALE_GENITALIA_EXPOSED detection at
    0.20 — above its deliberately permissive 0.15 floor — was filed as low_confidence.
    ready_for_pass2 only gates on high_confidence and review, and the queue card counts the same
    two, so the moment was never offered, never decided, never blocked, Submit succeeded, and the
    family copy shipped with it fully visible. Every gate green.

    The permissive floors in nudity_labels exist precisely because "the errors worth making there
    are false positives, which cost a dismissed card, not misses, which cost the whole point of the
    tool" — and the old bucketing then routed exactly those detections into the one bucket that is
    collapsed in review and does not gate. A cheap card is the intended cost; a miss is not."""
    if confidence < LOW_CONFIDENCE_FLOOR:
        return None
    if confidence >= HIGH_CONFIDENCE and sev >= 4:
        return "high_confidence"
    if confidence < 0.25:
        if label is not None and nudity_labels.masked_at(label, tier, cal):
            return "review"
        return "low_confidence"
    return "review"


def group_detections(detections, shots, stride, tier="PG", propagate_to_shot=True, cal=None):
    """PURE. Sampled detections -> moment dicts, ungrouped by category.

    `detections` is [(source_frame, label, confidence, box)] with `box` normalised to the ACTIVE
    AREA. `shots` is [(start_frame, end_frame)]. Returns a list of dicts carrying the fields
    segmap.new_moment needs, plus `frames` (the sampled frames that contributed) so the review
    assets know which frames to pull.

    Detections whose label is anatomical (severity 0) are dropped here, not earlier: the person-crop
    stage uses them to locate a subject, and only this step decides what Adam sees.

    `cal` is an optional calibration (engine/calibration.py). None reproduces the built-in floors
    exactly, so an uncalibrated machine behaves as it always did. With one, a label the evidence
    turned OFF produces no moment at all rather than a quiet one, and a label that may raise a card
    but not place a box opens as `doesnt_count` instead of `black_box`."""
    import shots as shots_mod

    tracks = []          # open tracks: {label, shot, frames[], boxes[], confs[]}
    for frame, label, conf, box in sorted(detections or [], key=lambda d: (d[0], d[1])):
        sev = nudity_labels.severity(label)
        if sev <= 0:
            continue
        # An OFF label is dropped here alongside the anatomical ones, for the same reason: the only
        # honest way to say "this contributes nothing" is to produce nothing.
        if not nudity_labels.is_content(label, cal):
            continue
        # review_floor, NOT score_floor. The latter is the floor that makes a BOX safe, and gating
        # existence on it meant a precision threshold decided what Adam ever saw — 65 of 70
        # exposed-breast detections discarded before review on Mad Men S01E01. See
        # nudity_labels.review_floor. Whether this moment opens AS a box is a separate question,
        # asked further down by suggested_decision.
        if conf < nudity_labels.review_floor(label, cal):
            continue
        if not big_enough(box):
            continue
        shot = shots_mod.shot_index_for_frame(shots, frame)
        if shot is None:
            continue

        best, best_iou = None, 0.0
        for t in tracks:
            if t["closed"] or t["label"] != label or t["shot"] != shot:
                continue
            if (frame - t["frames"][-1]) > (MAX_MISSED_SAMPLES + 1) * stride:
                t["closed"] = True
                continue
            ov = iou(box, t["boxes"][-1])
            if ov > best_iou:
                best, best_iou = t, ov
        if best is not None and best_iou > 0.0:
            best["frames"].append(frame)
            best["boxes"].append(box)
            best["confs"].append(conf)
        else:
            tracks.append({"label": label, "shot": shot, "closed": False,
                           "frames": [frame], "boxes": [box], "confs": [conf]})

    out = []
    for t in tracks:
        sev = nudity_labels.severity(t["label"])
        conf = max(t["confs"])
        bucket = bucket_for(conf, sev, t["label"], tier)
        if bucket is None:
            continue
        a, b = t["frames"][0], t["frames"][-1] + stride
        if propagate_to_shot:
            # The region is present for the whole shot; only the detector's confidence flickered.
            a, b = shots[t["shot"]]
        out.append({
            "category": "nudity",
            "label": t["label"],
            "start_frame": int(a),
            "end_frame": int(b),
            "shot_id": t["shot"],
            "severity": sev,
            "confidence": float(conf),
            "bucket": bucket,
            "sources": ["nudenet"],
            "coarse_boxes": [pad_box(union_box(t["boxes"]))],
            "suggested_decision": nudity_labels.suggested_decision(t["label"], tier, cal),
            # THE PROFILE DECIDES WHAT ITS TIER DOES NOT COUNT, rather than leaving it pending.
            #
            # A PG film's covered-nudity detections are not findings at PG — the tier table says so
            # — but every one still landed in the review bucket as `pending`, and every pending
            # moment in that bucket GATES Pass 2. One scan produced 270 FEMALE_BREAST_COVERED false
            # positives on clean television, and a 22-moment test clip opened with 13 of them: work
            # the profile had already answered, presented as work to do. The card still exists and
            # is still overridable, because a preset is a suggestion Adam confirms, but it no longer
            # stands between him and a render he has already decided the shape of.
            #
            # `profile` as the source, never `me`: bulk.is_deliberate must not mistake this for a
            # judgement he made, and segmap.carry_decisions must not carry it across a re-derivation
            # — the profile is re-applied every time, and carrying a stale one would keep a moment
            # marked "doesn't count" after a tier change that made it count.
            # NOTE the deliberate `cal=None` here, where suggested_decision above passes `cal`.
            # The two questions are different and conflating them was wrong in a dangerous
            # direction. The TIER not counting a label is POLICY — covered nudity is not a finding
            # at PG, Adam said so — and pre-deciding that is safe. A CALIBRATION verdict of
            # "review" is the opposite: it means the label is often genuinely real (BUTTOCKS_EXPOSED
            # judged 43 true out of 56) but cannot be trusted to place a box on its own. Letting
            # that pre-decide as "doesn't count" would have shipped a bare backside unmasked unless
            # Adam happened to notice a card that was already answered. Measured before the fix:
            # review load on positive titles fell 95%, which looked like a win and was a hole.
            "decision": ("pending" if nudity_labels.masked_at(t["label"], tier)
                         else "doesnt_count"),
            "decision_source": (None if nudity_labels.masked_at(t["label"], tier)
                                else "profile"),
            "frames": list(t["frames"]),
            # THE DURABLE ARTEFACT. This track's own per-frame boxes, not the union — Pass 2 builds
            # its mask from these and must never re-derive the association from label and span.
            # live-caught 2026-09-23: two subjects in one shot produce two moments with the SAME
            # label over the SAME frames, so a label+span filter handed both moments every box and
            # their union spanned the full frame width. Two people a room apart were masked as one
            # 3840-pixel band, and nothing failed — the boxes were plausible and the area was under
            # the blackout-escalation threshold.
            "observations": [[int(f), round(b[0], 5), round(b[1], 5), round(b[2], 5),
                              round(b[3], 5)] for f, b in zip(t["frames"], t["boxes"])],
            "shot_extended": bool(propagate_to_shot and
                                  (a, b) != (t["frames"][0], t["frames"][-1] + stride)),
        })
    return sorted(out, key=lambda m: (m["start_frame"], m["label"]))


def merge_same_shot_labels(moments, min_iou=0.6, tier="PG"):
    """PURE. Collapse moments in the same shot whose boxes describe the same subject.

    NudeNet fires several labels on one person — BREAST_EXPOSED and BELLY_EXPOSED and ARMPITS — and
    showing Adam three cards for one subject is how a review queue becomes unusable. Keeps the most
    severe label and records the rest in `also`."""
    out = []
    for m in sorted(moments, key=lambda x: (-x["severity"], -x["confidence"])):
        host = None
        for h in out:
            if h["shot_id"] != m["shot_id"]:
                continue
            if iou(h["coarse_boxes"][0], m["coarse_boxes"][0]) >= min_iou:
                host = h
                break
        if host is None:
            m = dict(m)
            m["also"] = []
            out.append(m)
        else:
            # Only a DIFFERENT label is worth recording: "also FEMALE_BREAST_COVERED" on a
            # FEMALE_BREAST_COVERED moment told Adam nothing and looked like a bug in review.
            if m["label"] != host["label"] and m["label"] not in host.setdefault("also", []):
                host["also"].append(m["label"])
            host["start_frame"] = min(host["start_frame"], m["start_frame"])
            host["end_frame"] = max(host["end_frame"], m["end_frame"])
            host["coarse_boxes"] = [union_box([host["coarse_boxes"][0], m["coarse_boxes"][0]])]
            host["frames"] = sorted(set(host.get("frames", []) + m.get("frames", [])))
            # The observations merge too: these two moments were judged to be one subject, so their
            # boxes belong in one track. Sorted by frame because densify assumes ascending order.
            host["observations"] = sorted((host.get("observations") or []) +
                                          (m.get("observations") or []),
                                          key=lambda o: o[0])
            # RE-BUCKET from the merged evidence. The host is chosen by severity, so a sev-4 host at
            # 0.245 could swallow a 0.85 review moment and the merged finding stayed filed as
            # low_confidence — the same hole as above, reached from the other side (found
            # 2026-09-23). Confidence is the maximum of what was merged, because that is what the
            # merged region's best evidence actually is.
            host["confidence"] = max(host["confidence"], m["confidence"])
            rebucketed = bucket_for(host["confidence"], host["severity"], host["label"], tier)
            if rebucketed is not None:
                host["bucket"] = rebucketed
    return sorted(out, key=lambda m: (m["start_frame"], m["label"]))


# A veto score below this means the probe thinks the flagged frame is clothed.
VETO_THRESHOLD = 0.35


def apply_veto(moments, veto_by_frame, threshold=VETO_THRESHOLD):
    """Mutates. Let a trained veto change what a card OPENS SHOWING — never whether it exists.

    THE CONTRACT IS DELIBERATELY WEAK, and that is the whole reason this is safe to ship. A vetoed
    moment is still created, still reaches review, and still gates. All that changes is its
    `suggested_decision`, which becomes `doesnt_count`, and a `veto` field recording why.

    Suppression was the obvious design and it is the wrong one. The veto is trained on weak labels —
    certain negatives from clean titles, noisy positives from films that contain nudity somewhere —
    so it will be wrong sometimes, and a veto that deletes detections converts its own errors into
    MISSES. A veto that only changes a default converts them into one extra keystroke. Given that a
    false positive costs a keystroke and a miss costs the whole point of the tool, there is no
    version of this worth the stronger contract.

    What it buys is still almost everything: the measured false positives arrive pre-dismissed, so
    the review queue is the same length but nearly all of it is confirmable at a glance.

    `veto_by_frame` is {source_frame: probability_it_is_real}. A moment is vetoed when the MEDIAN of
    its own frames' scores is below the threshold — median, not mean, because one confident frame
    should not rescue a moment and one uncertain frame should not condemn it."""
    for m in moments or []:
        frames = [int(f) for f in (m.get("frames") or [])]
        scores = [veto_by_frame[f] for f in frames if f in veto_by_frame]
        if not scores:
            continue
        scores.sort()
        median = scores[len(scores) // 2] if len(scores) % 2 else \
            0.5 * (scores[len(scores) // 2 - 1] + scores[len(scores) // 2])
        m["veto"] = {"score": round(float(median), 4), "frames": len(scores),
                     "threshold": float(threshold)}
        if median < threshold:
            m["suggested_decision"] = "doesnt_count"
            m["veto"]["verdict"] = "looks clothed — opens dismissed, still yours to override"
        else:
            m["veto"]["verdict"] = "looks real"
    return moments


def language_moments(flagged, rate, shots, stride=1):
    """PURE. Lexicon hits -> language moments, one per flagged word.

    Language is not localised in space, so these carry no boxes and default to `mute`. They are
    NOT shot-propagated: a word occupies its own span and nothing is gained by widening it to a cut.

    A word may carry `sources` (["asr"], ["asr", "subtitle"] — heard and read — or ["subtitle"] — read,
    not heard), `unheard` and `subtitle` (the cue it was read in); they ride onto the moment (2026-10-07,
    subtitle cross-check).

    NO VIDEO start_time IS TAKEN OFF HERE: the words and the cues are already on the picture's clock.
    pass1's WAV begins at the first picture and so does the edition's sound
    (render.on_picture_clock), so a mute's frame / rate is the same moment in all of them. Taken
    off a second time it would put every mute early by that much."""
    import asr
    import shots as shots_mod
    out = []
    for row in flagged or []:
        # lexicon.flagged yields a 4-tuple, or a 5-tuple when a deity term reads as REVERENT rather
        # than exclamatory. Unpacked tolerantly so an older lexicon and a newer one both work.
        _i, word, cat, sev = row[0], row[1], row[2], row[3]
        reverent = bool(row[4]) if len(row) > 4 else False
        lo_cs, hi_cs = asr.mute_span_cs(word)
        frames = asr.spans_to_frames([(lo_cs, hi_cs)], rate)
        if not frames:
            continue
        a, b = frames[0]
        out.append({
            "category": "language",
            "label": cat,
            "start_frame": int(a),
            "end_frame": int(max(b, a + 1)),
            "shot_id": shots_mod.shot_index_for_frame(shots, a),
            "severity": int(sev),
            "confidence": float(word.get("prob") or 0.0),
            "bucket": "review",
            "sources": list(word.get("sources") or ["asr"]),
            # How many words of this moment were READ but never heard — kept through merges so a card
            # that is partly a subtitle estimate still says so (review 2026-10-07).
            "unheard": 1 if word.get("unheard") else 0,
            "subtitle": word.get("subtitle"),
            "coarse_boxes": [],
            # A reverent "God bless you" still becomes a card, one that opens saying it does not
            # count. It is not decided here: plan.decide has the last word, and a VidAngel tag on
            # the word outweighs this reading of it.
            "suggested_decision": "doesnt_count" if reverent else "mute",
            "reverent": reverent or None,
            "text": word.get("text"),
            "frames": [],
        })
        if word.get("unsaid"):
            out[-1]["unsaid"] = True
    # A word on no list (subtitles.flagged_with_sources) is never one card with a listed one beside it: the listed word decides
    # such a card (plan), and it may be one that this edition keeps.
    return sorted(merge_overlapping_language([m for m in out if not m.get("unsaid")])
                  + merge_overlapping_language([m for m in out if m.get("unsaid")]), key=lambda m: (m["start_frame"], m["end_frame"]))


def merge_overlapping_language(ms):
    """PURE. Language moments whose PADDED spans already overlap become one moment.

    WHY ONLY OVERLAP, and not merely "close". The mute is a volume gate over a frame range, so two
    overlapping spans silence exactly the same samples as their union: merging changes nothing about
    what the audience hears. What it changes is the bookkeeping, and that was wrong in a way a
    reviewer would feel.

    "Jesus Christ" is one thing a person says. Measured on the test film, `jesus` ran to frame 74
    while `christ` began at frame 68 — two cards, for one utterance, each separately approvable. A
    reviewer who muted the first and kept the second would get neither: the approved span's padding
    silences most of the second word anyway, so the film disagrees with the decision screen. The
    same shape turned up on "fucking bastard".

    Merging on proximity rather than overlap was considered and rejected. A gap between two flagged
    words holds unflagged speech, and widening a mute across it silences dialogue nobody asked to
    lose — the exact failure that cost 16.7 seconds when a mute was written onto a nudity moment.
    Overlap is the case where the samples are already going.

    The merged moment takes the HIGHEST severity and that word's category, because a tier that mutes
    the worst word in a phrase should not be talked out of it by a milder neighbour, and the lowest
    confidence, because a phrase is only as well transcribed as its shakiest word."""
    rows = sorted(ms or [], key=lambda m: (int(m["start_frame"]), int(m["end_frame"])))
    out = []
    for m in rows:
        prev = out[-1] if out else None
        if prev is not None and int(m["start_frame"]) < int(prev["end_frame"]):
            prev["end_frame"] = max(int(prev["end_frame"]), int(m["end_frame"]))
            if int(m.get("severity") or 0) > int(prev.get("severity") or 0):
                prev["severity"] = int(m.get("severity") or 0)
                prev["label"] = m.get("label")
            prev["confidence"] = min(float(prev.get("confidence") or 0.0),
                                     float(m.get("confidence") or 0.0))
            prev["text"] = ("%s %s" % (prev.get("text") or "", m.get("text") or "")).strip()
            # A prayer only when all of it is one: a card read as a prayer is heard in the film,
            # and it took the swear word beside it along (2026-12-28).
            if not m.get("reverent"):
                prev["reverent"] = None
                prev["suggested_decision"] = m.get("suggested_decision")
            prev["merged"] = int(prev.get("merged") or 1) + 1
            prev["sources"] = sorted(set(prev.get("sources") or []) | set(m.get("sources") or []))
            prev["unheard"] = int(prev.get("unheard") or 0) + int(m.get("unheard") or 0)
            # The read-only part's cue wins: it is the one the reviewer must be warned about.
            if m.get("unheard") and m.get("subtitle"):
                prev["subtitle"] = m.get("subtitle")
            else:
                prev["subtitle"] = prev.get("subtitle") or m.get("subtitle")
            continue
        out.append(dict(m))
    return out
