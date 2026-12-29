"""The per-movie segment map: the one durable record of what was found and what Adam decided.

Human-readable JSON, keyed by CONTENT FINGERPRINT so a rename or a move on the NAS does not
invalidate it. Diff-friendly on purpose — the arrays a human would read live here, while bulk
artifacts (review JPEGs, the proxy, raw per-frame detections, track keyframes) live in a cache
directory referenced by path.

The load-bearing requirement, from the spec: changing a threshold, padding, smoothing or word list
must NOT re-run inference. It re-derives moments from cached detections — and must PRESERVE the
decisions Adam already made wherever a moment still matches. `carry_decisions` is that, and it is
the reason a moment needs an identity independent of its exact frame bounds.
"""

import json
import os
import time

SCHEMA_VERSION = 1

# The movie state machine. Pass 1 drains the whole queue, then review opens; submitting one film's
# review moves it to ready_for_pass_2 and the Pass 2 daemon picks it up while Adam reviews the next.
STATES = ("unscanned", "pass1_queued", "pass1_running", "awaiting_review",
          "ready_for_pass_2", "pass2_queued", "pass2_running", "awaiting_mask_qc",
          "done", "failed")

_TRANSITIONS = {
    "unscanned": ("pass1_queued", "failed"),
    "pass1_queued": ("pass1_running", "unscanned", "failed"),
    "pass1_running": ("awaiting_review", "pass1_queued", "failed"),
    "awaiting_review": ("ready_for_pass_2", "pass1_queued", "failed"),
    "ready_for_pass_2": ("pass2_queued", "awaiting_review", "failed"),
    "pass2_queued": ("pass2_running", "ready_for_pass_2", "failed"),
    "pass2_running": ("awaiting_mask_qc", "done", "pass2_queued", "failed"),
    "awaiting_mask_qc": ("done", "pass2_running", "failed"),
    "done": ("pass1_queued",),          # a re-run starts over deliberately
    "failed": ("pass1_queued", "ready_for_pass_2", "unscanned"),
}

CATEGORIES = ("nudity", "violence", "sexual", "language", "seen")
BUCKETS = ("high_confidence", "review", "low_confidence")
DECISIONS = ("pending", "blackout", "blackout+mute", "mute", "bleep", "doesnt_count")
ACTIONS = ("none", "mute", "bleep", "blackout", "blackout+mute")
TIERS = ("G", "PG", "PG-13")


def can_transition(old, new):
    """PURE. Is `old -> new` a legal move? An illegal transition means a bug in the runner, and
    silently allowing it is how a film ends up rendering from an un-reviewed map."""
    if old == new:
        return True
    return new in _TRANSITIONS.get(old, ())


def new_map(fingerprint, source_name, duration_s, rate, width, height,
            time_base=None, dv_profile=None, tier="PG"):
    """PURE. A fresh map for a film. `rate` is kept as the exact rational STRING ('24000/1001'),
    never a float — every frame number downstream is derived from it."""
    return {
        "schema": SCHEMA_VERSION,
        "fingerprint": fingerprint,
        "source_name": source_name,
        "ids": {},                       # tmdb / imdb, resolved from Radarr
        "state": "unscanned",
        "state_detail": "",
        "tier": tier if tier in TIERS else "PG",
        "media": {
            "duration_s": duration_s,
            "rate": str(rate),
            "time_base": str(time_base) if time_base else None,
            "width": width,
            "height": height,
            "dv_profile": dv_profile,
            "active_area": None,         # (w, h, x, y) from accumulated cropdetect
            "total_frames": None,
        },
        "extraction": {},                # the exact chain used, so a threshold stays comparable
        "shots": [],                     # [[start_frame, end_frame], ...]
        "cuts": [],                      # [[frame, score], ...] — cached so re-thresholding is free
        "moments": [],
        "overrides": {},                 # per-movie threshold and action overrides
        "created": None,
        "updated": None,
    }


def new_moment(mid, category, label, start_frame, end_frame, shot_id,
               severity=1, confidence=0.0, bucket="review", sources=None,
               coarse_boxes=None, suggested="pending", note=""):
    """PURE. One reviewable finding. Frame bounds are inclusive-exclusive [start, end)."""
    return {
        "id": mid,
        "category": category,
        "label": label,
        "start_frame": int(start_frame),
        "end_frame": int(end_frame),
        "shot_id": shot_id,
        "severity": int(severity),
        "confidence": float(confidence),
        "bucket": bucket,
        "sources": list(sources or []),
        "coarse_boxes": list(coarse_boxes or []),   # normalised to the ACTIVE AREA, not the frame
        "review_assets": {},
        "suggested_decision": suggested,
        "decision": "pending",
        "decision_source": None,          # profile | me | bulk_rule
        "note": note,
        "tracks": None,                   # Pass 2 fills this
    }


# The keys a raw grouper moment may carry beyond new_moment's arguments. They are OPTIONAL by
# design — a language moment has `text` and no `shot_extended`, a visual one the reverse — so they
# are copied when present rather than defaulted, which would put an empty `text` on every box.
# `bodies` and `faces` (bodymask.attach, 2026-10-06) are the whole-body cover and its face cut-outs;
# dropped here they would silently shrink every cover back to the detected part.
# `vidangel` (2026-12-27): which VidAngel tags a moment answers and whether the placement is confirmed.
MOMENT_EXTRA_KEYS = ("text", "also", "observations", "character", "shot_extended", "bodies", "faces", "subtitle", "unheard",
                     "vidangel", "dialogue", "last_listen")


def shape_moment(mid, m):
    """PURE. A raw grouper/language moment -> the full moment shape, with its id.

    THE POINT OF THIS FUNCTION IS THAT IT HAS ONE CALLER SHAPE. Pass 1 built moments through
    new_moment and regroup built them by hand from the grouper's output, so a re-derived map came out
    a DIFFERENT SHAPE from a scanned one — missing `id` above all. Six separate failures followed
    from that one divergence: maskqc's track join raised KeyError and the only gate that looks at
    pixels could not run, masks.py silently skipped every caption, paired_mute_spans resolved every
    moment to the same track, and the Mac app fell back to a start_frame+label identity that collides
    for co-located same-label moments and is the key of a SwiftUI ForEach. None of them announced
    itself. Both callers now go through here."""
    mm = new_moment(
        mid, m.get("category"), m.get("label"), m["start_frame"], m["end_frame"], m.get("shot_id"),
        severity=m.get("severity", 1), confidence=m.get("confidence", 0.0),
        bucket=m.get("bucket", "review"), sources=m.get("sources"),
        coarse_boxes=m.get("coarse_boxes"), suggested=m.get("suggested_decision", "pending"))
    for k in MOMENT_EXTRA_KEYS:
        if m.get(k):
            mm[k] = m[k]
    # A PROFILE decision is policy, not review, so it carries. The grouper pre-decides every label
    # the tier does not mask as `doesnt_count`, and that verdict is re-derived from the tier on every
    # pass — dropping it does not lose Adam's work, it puts ~1,250 cards back in front of him that
    # the profile had already answered. Nothing ELSE carries: a raw moment never holds a reviewer's
    # decision, and accepting one here would let a pre-filled answer make ready_for_pass2 believe a
    # film had been reviewed when it had not.
    if m.get("decision_source") == "profile" and m.get("decision"):
        mm["decision"] = m["decision"]
        mm["decision_source"] = "profile"
    # peak_frame is the frame the review card opens on — assets.build_moment_assets snaps the
    # representative JPEG to it — and the first contributing sampled frame is the best available
    # answer, with start_frame as the honest fallback for a language moment that has no `frames`.
    #
    # It is NOT "the frame the filmstrip centres on", which this comment claimed until 2026-09-24.
    # The strip never centred on anything: it was spread evenly over start_frame..end_frame, which for
    # a shot-extended moment is the whole shot, and could miss every frame the detector fired on. What
    # is true now is stronger and is tested in test_assets: assets.filmstrip_frames takes the fired
    # frames first and _spread always keeps the first entry, so peak_frame is always IN the strip.
    mm["peak_frame"] = (m.get("frames") or [m["start_frame"]])[0]
    return mm


def assign_ids(moments):
    """Give every moment a unique id, PRESERVING the ones that already have one. Mutates and returns.

    Existing ids are kept because review state is keyed on them: the dashboard's per-moment decisions
    and its undo stacks address a moment by id, so renumbering a film mid-review would silently
    detach every decision already made. New ids continue past the highest existing ordinal, so a
    re-derivation that rebuilds the visual moments cannot collide with the language moments it left
    alone."""
    used = {m.get("id") for m in moments if m.get("id")}
    nxt = 0
    for mid in used:
        if isinstance(mid, str) and mid.startswith("m") and mid[1:].isdigit():
            nxt = max(nxt, int(mid[1:]) + 1)
    for m in moments:
        if m.get("id"):
            continue
        while ("m%04d" % nxt) in used:
            nxt += 1
        m["id"] = "m%04d" % nxt
        used.add(m["id"])
        nxt += 1
    return moments


def moment_identity(moment):
    """PURE. What makes a moment "the same moment" across a re-derivation.

    Deliberately NOT the frame bounds: changing a threshold moves them, and that is exactly when a
    decision must survive.

    AND DELIBERATELY NOT THE SHOT INDEX ANY MORE. It used to be, on the reasoning that a shot is the
    natural unit because a moment never spans one — true of a shot, and false of its INDEX. A shot
    index is a position in a list that is itself derived from cached scores, so re-deriving the shot
    list renumbers every moment in the film. Measured on the first real film: fixing the scene-cut
    threshold moved one moment from shot 0 to shot 144 and another from shot 0 to shot 1102, which
    made every old moment unrecognisable and would have discarded every decision Adam had made. The
    tool's refuse-on-loss guard caught it, which meant the honest outcome was that re-deriving shots
    was simply impossible on a reviewed film.

    Overlap does the work the shot index was pretending to do: the matcher requires a substantial
    span overlap as well, and prefers a candidate from the same shot when there is one. A shot is
    still the natural unit; it just cannot be addressed by its number."""
    return (moment.get("category"), moment.get("label"))


def overlap_fraction(a, b):
    """PURE. Overlap of two [start, end) frame ranges as a fraction of the SHORTER one.

    Shorter, not union: a re-derivation that widens a moment should still be recognised as the same
    moment, and an IoU would drop below any sane threshold when one range grows a lot."""
    a0, a1 = int(a["start_frame"]), int(a["end_frame"])
    b0, b1 = int(b["start_frame"]), int(b["end_frame"])
    inter = max(0, min(a1, b1) - max(a0, b0))
    shorter = min(max(1, a1 - a0), max(1, b1 - b0))
    return inter / float(shorter)


def carry_decisions(old_moments, new_moments, min_overlap=0.5):
    """PURE. Copy decisions from `old_moments` onto `new_moments` where they still describe the
    same finding. Returns (moments, carried_count, dropped_count).

    `dropped` is the number of DECIDED old moments that found no home — the number Adam cares about,
    because it is how much of his review a threshold change just cost him. A silent zero here would
    let a config tweak quietly discard an evening of work."""
    by_identity = {}
    for m in old_moments or []:
        if m.get("decision") in (None, "pending"):
            continue
        # A PROFILE decision is not carried. The profile is re-applied on every derivation, so
        # carrying one is at best redundant and at worst wrong: a moment the PG profile marked
        # "doesn't count" would stay marked that way after a change to the G tier, where covered
        # nudity IS masked — and it would look exactly like a decision Adam had made.
        if m.get("decision_source") == "profile":
            continue
        by_identity.setdefault(moment_identity(m), []).append(m)

    carried, used = 0, set()
    out = []
    for m in new_moments or []:
        m = dict(m)
        candidates = by_identity.get(moment_identity(m)) or []
        best, best_key = None, None
        for c in candidates:
            if id(c) in used:
                continue
            ov = overlap_fraction(m, c)
            # Same shot first, then the largest overlap. Two subjects carrying one label in one
            # region are the case this orders; either answer describes the same finding, and a
            # stable order beats whichever happened to be first in the list.
            key = (c.get("shot_id") == m.get("shot_id"), ov)
            if ov > 0 and (best_key is None or key > best_key):
                best, best_key = c, key
        best_ov = best_key[1] if best_key else 0.0
        if best is not None and best_ov >= min_overlap:
            m["decision"] = best.get("decision")
            m["decision_source"] = best.get("decision_source")
            m["note"] = best.get("note") or m.get("note") or ""
            used.add(id(best))
            carried += 1
        out.append(m)

    decided = sum(len(v) for v in by_identity.values())
    return out, carried, decided - carried


def carry_assets(old_moments, new_moments, min_overlap=0.5):
    """PURE. Copy review assets onto re-derived moments. Returns (moments, carried, without).

    WHY THIS IS SEPARATE FROM carry_decisions, which it deliberately mirrors: that function only
    looks at moments somebody DECIDED, because an undecided moment has no decision worth keeping.
    Assets are the opposite — every moment has them, decided or not, and a moment with none cannot
    be reviewed at all. Its card is a grey placeholder with a label on it.

    Found by re-deriving the first real film: eight moments, eight representative frames written by
    Pass 1, and nought after regroup. The pictures were still on disk; only the mapping from moment
    to picture was gone, because re-derivation renumbers the moments it rebuilds.

    A carried asset can be STALE — the re-derived moment may start a few frames earlier or later
    than the one the frame was chosen for. That is accepted on purpose: a representative frame from
    the same shot showing the same subject is far more useful than no frame, and `without` is
    returned so a caller can say how many moments came through blind rather than discovering it on
    the review screen."""
    by_identity = {}
    for m in old_moments or []:
        if (m.get("review_assets") or {}).get("representative"):
            by_identity.setdefault(moment_identity(m), []).append(m)

    carried, used = 0, set()
    out = []
    for m in new_moments or []:
        m = dict(m)
        if not (m.get("review_assets") or {}).get("representative"):
            best, best_key = None, None
            for c in by_identity.get(moment_identity(m)) or []:
                if id(c) in used:
                    continue
                ov = overlap_fraction(m, c)
                key = (c.get("shot_id") == m.get("shot_id"), ov)
                if ov > 0 and (best_key is None or key > best_key):
                    best, best_key = c, key
            best_ov = best_key[1] if best_key else 0.0
            if best is not None and best_ov >= min_overlap:
                m["review_assets"] = best.get("review_assets")
                if best.get("character") and not m.get("character"):
                    m["character"] = best["character"]
                used.add(id(best))
                carried += 1
        out.append(m)
    without = sum(1 for m in out if not (m.get("review_assets") or {}).get("representative"))
    return out, carried, without


# Which decisions actually DO something for each category. A decision outside its category's set is
# accepted by the schema, satisfies a naive gate, and then renders nothing — which is worse than
# leaving the moment pending, because pending is visible and this is not.
#
# live-caught 2026-09-23: `mute` written onto a nudity moment was dropped by the mask selector (not
# a mask decision) and ACCEPTED by the mute selector (which had no category filter), so 16.7 seconds
# of dialogue and score were silenced while the nudity stayed fully visible — and the film reported
# ready. The mirror case, `black_box` on a language moment, shipped the profanity unmuted.
# "cut"/"cut+mask" (VidAngel V3, docs/VIDANGEL.md): cut mode re-encodes only what survives, so
# every kept span must be encoded anyway — a cut-category mask rides on the same encode pass
# (that is "cut+mask"). Language cutting is just silence, so it never needs the mask pass.
DECISIONS_FOR_CATEGORY = {
    "language": ("mute", "bleep", "doesnt_count"),
    # TWO TREATMENTS FOR A PICTURE MOMENT, AND NOTHING ELSE (user-dictated 2026-12-27):
    #   "get rid of any selective 'black out' settings, screen must either be fully blacked out
    #    or skipped" — so no tracked rectangle (`black_box`) and no "cut + mask"; then
    #   "actually nothing should be all out skipped, it should just be muted fully and blacked
    #    out, or just blacked out. that'll make the dolby vision re-application step easier".
    # `blackout` blacks the whole screen and keeps the sound; `blackout+mute` blacks the screen
    # and silences every speaker for the span. NOTHING REMOVES FRAMES: the filtered edition has
    # exactly the source's frame count, so every Dolby Vision payload stays on the frame it was
    # made for. Which of the two a card opens with is read off what is said during it
    # (dialogue.py). `skip` had also been accepted here for months while rendering NOTHING — the
    # "decided but renders nothing" hole the gate below exists to close.
    "nudity": ("blackout", "blackout+mute", "doesnt_count"),
    "violence": ("blackout", "blackout+mute", "doesnt_count"),
    "sexual": ("blackout", "blackout+mute", "doesnt_count"),
    # A word that is WRITTEN in the picture (seen.py, 2026-12-29). Nobody says it, so nothing is muted.
    "seen": ("blackout", "doesnt_count"),
}
# A SWEAR WORD NEVER BLACKS THE PICTURE (user-dictated 2026-12-28: "the picture should never
# black out when the only trigger is a swear word"). VidAngel types every tag "audio" or
# "audiovisual" (vidangel.picture), and an audiovisual tag under Profanity, Blasphemy, Slurs or
# Sexual Reference is a word written on a wall or a line it removes with its shot. For one day
# (2026-12-27) that was a picture moment of this category, black with the sound off for the
# tag's whole stretch. Nothing makes one any more (vidalign.scene_category) and the category
# has no treatment: the name is kept only so a map written that day can be read (modernise).
ONSCREEN = "onscreen"
# What a decision made before 2026-12-27 means now. A map on disk keeps Adam's intent — the thing
# is still hidden — by the treatments that are left: a box becomes the whole screen; anything
# that REMOVED the moment becomes the black screen with the sound off (picture and sound both
# gone, as a cut made them); a word that was cut out is muted.
RETIRED_VISUAL = {"black_box": "blackout", "cut+mask": "blackout+mute", "cut": "blackout+mute",
                  "skip": "blackout+mute"}
RETIRED_LANGUAGE = {"cut": "mute", "skip": "mute", "cut+mask": "mute"}


def modernise(sm):
    """Mutates; returns how many values changed. Rewrites retired decisions (and retired
    suggestions) to what they mean today, so a map reviewed last week is not refused by the gate
    for carrying a word that no longer exists."""
    n = 0
    for m in (sm or {}).get("moments") or []:
        if not isinstance(m, dict):
            continue
        if m.get("category") == ONSCREEN:
            # The black screen goes; the silence that map decided stays, on every speaker
            # (pass2.full_mute_moments reads `sound_only`). The cautious side: the map cannot
            # say whether the word under it was ever pinned and muted on its own. A fresh scan
            # of the film makes no such moment at all and mutes the word where it is said.
            m["category"] = "language"
            for key in ("decision", "suggested_decision"):
                if m.get(key) in ("blackout", "blackout+mute"):
                    m[key] = "mute"
            va = dict(m["vidangel"]) if isinstance(m.get("vidangel"), dict) else {}
            va["sound_only"] = True
            m["vidangel"] = va
            n += 1
        table = RETIRED_LANGUAGE if m.get("category") == "language" else RETIRED_VISUAL
        for key in ("decision", "suggested_decision"):
            new = table.get(m.get(key))
            if new:
                m[key] = new
                n += 1
    return n


def decision_fits(category, decision):
    """PURE. Does `decision` render anything for a moment of `category`?

    `pending` fits nothing on purpose — it is the absence of a decision, not a decision."""
    allowed = DECISIONS_FOR_CATEGORY.get(category)
    if allowed is None:
        return decision in DECISIONS
    return decision in allowed


def ready_for_pass2(segmap):
    """PURE. (ok, reason). A film is only ready when every gating moment has a decision.

    Gating means: in high_confidence or review, OR severe enough that this film's tier would mask it
    whatever bucket it landed in. The second clause is deliberate redundancy with moments.bucket_for
    — a bucketing change must not be able to re-open the hole where a severity-5 detection at 0.20
    confidence was filed as low_confidence and so never had to be decided at all (found 2026-09-23).

    A decision that is INERT for its category also fails the gate. "Decided but renders nothing" is
    indistinguishable in the UI from "reviewed and approved", and it is the more dangerous of the
    two: `mute` on a nudity moment left the nudity visible while silencing sixteen seconds of
    dialogue, and the gate called the film ready."""
    import nudity_labels
    tier = segmap.get("tier") or "PG"
    threshold = nudity_labels.TIER_THRESHOLD.get(tier, nudity_labels.TIER_THRESHOLD["PG"])
    pending, inert = [], []
    for m in segmap.get("moments") or []:
        decision = m.get("decision", "pending")
        severe = int(m.get("severity") or 0) >= threshold and m.get("category") != "language"
        gating = m.get("bucket") in ("high_confidence", "review") or severe
        if not gating:
            continue
        if decision == "pending":
            pending.append(m)
        elif not decision_fits(m.get("category"), decision):
            inert.append(m)
    if pending:
        return False, "%d moment(s) still undecided" % len(pending)
    if inert:
        return False, ("%d moment(s) carry a decision that does nothing for their category (e.g. %s "
                       "on a %s moment) — that reads as reviewed but renders nothing"
                       % (len(inert), inert[0].get("decision"), inert[0].get("category")))
    # THE DIALOGUE, read whole (user-dictated 2026-10-06: the reviewer "goes through the entire
    # transcript and checks for innuendos"). The lexicon only flags words; innuendo is a line, so a
    # film is not reviewed until someone — Adam in the Transcript tab, or an AI that was served every
    # line — has read all of it. Set by Pass 1 when there is a transcript; a map scanned before the
    # rule carries no flag and is not held by it.
    if segmap.get("needs_transcript_review") and not segmap.get("transcript_review"):
        return False, "the transcript has not been read for innuendo yet"
    return True, "all gating moments decided"


def counts_by_bucket(segmap):
    """PURE. {bucket: {"total": n, "decided": n}} for the queue card."""
    out = {b: {"total": 0, "decided": 0} for b in BUCKETS}
    for m in segmap.get("moments") or []:
        b = m.get("bucket")
        if b not in out:
            continue
        out[b]["total"] += 1
        if m.get("decision", "pending") != "pending":
            out[b]["decided"] += 1
    return out


def set_state(segmap, state, detail=""):
    """Mutates. (ok, reason) — refuses an illegal transition rather than corrupting the machine."""
    old = segmap.get("state", "unscanned")
    if state not in STATES:
        return False, "unknown state %r" % state
    if not can_transition(old, state):
        return False, "illegal transition %s -> %s" % (old, state)
    segmap["state"] = state
    segmap["state_detail"] = detail or ""
    return True, "%s -> %s" % (old, state)


def map_path(cache_dir, fingerprint):
    """PURE. Where a film's map lives. Fingerprint-named, so a rename cannot orphan it."""
    return os.path.join(cache_dir, "%s.json" % fingerprint)


def save(segmap, path, now=None):
    """Atomic write. A hard kill mid-save must never leave a truncated map, because the map IS the
    record of Adam's review — losing it costs him the whole film again."""
    segmap["schema"] = SCHEMA_VERSION
    stamp = now if now is not None else time.time()
    segmap["created"] = segmap.get("created") or stamp
    segmap["updated"] = stamp
    tmp = path + ".part"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(tmp, "w") as f:
        json.dump(segmap, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def load(path):
    """(segmap, reason). None on anything unreadable — never a partial map, because a caller that
    treats a half-map as authoritative would re-derive over Adam's decisions."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable: %s" % e
    if not isinstance(doc, dict) or "fingerprint" not in doc:
        return None, "not a segment map"
    if doc.get("schema") != SCHEMA_VERSION:
        return doc, "schema %s (expected %s) — migrate before writing" % (doc.get("schema"), SCHEMA_VERSION)
    modernise(doc)
    return doc, "loaded"
