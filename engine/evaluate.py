"""Scoring Pass 1's recall and Pass 2's masks against hand-recorded truth.

The headline number is per-category RECALL, and that choice is not neutral: a false positive costs
Adam one keystroke to dismiss, while a miss puts uncovered nudity in a family copy. The report shows
precision too, because a detector that flags everything has perfect recall and is useless, but when
the two conflict recall wins and the thresholds are tuned accordingly.

WHAT MAKES A NUMBER HERE HONEST, in order of how easy it is to get wrong:

  1. Only EXAMINED frames count. Truth is always partial, and scoring a frame nobody looked at
     invents either a miss or a false positive. `truth.inside_examined` clips both sides first.
  2. Provenance is reported, never averaged. Recall measured against review-derived truth is an
     upper bound — it can only contain what the detector already surfaced — so a report whose truth
     is entirely review-provenance says "of what we found, we found most of it" and the header says
     so in those words.
  3. A truth region with no box is not a failure to localise. "Present but not localised" is exactly
     the case blackout exists for, and coverage for such a region is measured in FRAMES rather than
     in area, so answering it with a blackout scores full marks instead of zero.
  4. Over-masking is measured as a ratio against the truth area, not as an absolute. 35% padding per
     side is deliberate policy (a box slightly too large is acceptable, a box that misses is a
     failure), so the number to watch is whether it is drifting, not whether it exceeds 1.
"""

from __future__ import print_function

import argparse
import json
import os
import re
import sys
from fractions import Fraction

import nudity_labels
import segmap
import timing
import tracks
import truth as truth_mod

# A detection and a truth region are the same event if they share this fraction of the shorter
# frame span. Deliberately generous: shot propagation stretches a moment to its whole shot, so an
# exact span match would score correct behaviour as a miss.
MIN_TIME_OVERLAP = 0.25

# ...and, when both carry boxes, their boxes must touch. A different subject in the same shot is a
# different event, which is the distinction that cost a full-width mask before it was enforced.
MIN_BOX_OVERLAP = 0.05


# ---- matching ---------------------------------------------------------------------------------

# ---- timecodes ---------------------------------------------------------------------------------
#
# TRUTH IS MARKED WHILE WATCHING, and a player shows 0:41:17, not frame 59,402 (user-dictated
# 2026-10-05: an "absolute marker version" of every training title). `tag` and `examined` took only
# frame numbers, which meant every mark needed a calculator and a frame rate, and is the kind of
# friction under which a marking session simply does not happen.
#
# A BARE INTEGER IS STILL A FRAME. Every command already written against this CLI uses frames, and
# reinterpreting "1200" as twenty minutes would silently move every one of those marks. A timecode
# is recognised only by its colon or its trailing "s", so the two forms cannot be confused.
#
# Fraction, never float, for the conversion — CLAUDE.md's rule, and the reason is runtime: a float
# rate drifts by whole frames over a feature, and a mark that lands two frames off a 40-frame region
# is scored as half a miss.

_TIMECODE = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")
_SECONDS = re.compile(r"^(\d+(?:\.\d+)?)s$")
_FRAME = re.compile(r"^\d+$")
_LEGACY_SPAN = re.compile(r"^(\d+):(\d+)$")


def timecode_seconds(text):
    """PURE. "1:02:03.5" / "41:17" / "754.5s" -> exact Fraction seconds, or None.

    Minutes may exceed 59 when there is no hour field ("75:30" is 75 minutes), because a film's
    runtime is commonly read that way; with an hour field they may not, and seconds never may."""
    s = (text or "").strip()
    m = _SECONDS.match(s)
    if m:
        return Fraction(m.group(1))
    m = _TIMECODE.match(s)
    if not m:
        return None
    hours, minutes, secs = m.group(1), int(m.group(2)), Fraction(m.group(3))
    if secs >= 60:
        return None
    if hours is not None and minutes >= 60:
        return None
    return Fraction(int(hours or 0) * 3600 + minutes * 60) + secs


def parse_point(text, rate):
    """PURE. (frame, None) or (None, why). A bare integer is a frame; a timecode is converted."""
    s = (text or "").strip()
    if _FRAME.match(s):
        return int(s), None
    secs = timecode_seconds(s)
    if secs is None:
        return None, ("cannot read %r — give a frame number, a timecode like 41:17 or 1:02:03.5, "
                      "or seconds like 754.5s" % text)
    frame = timing.seconds_to_frames(secs, rate)
    if frame is None:
        return None, "this film's frame rate %r is unusable, so a timecode cannot be placed" % rate
    return frame, None


def parse_span(text, rate):
    """PURE. ((lo, hi), None) or (None, why). Frames [lo, hi).

    Three forms. "1200:3400" is the original frames form and keeps its meaning. A timecode span
    cannot use a colon as its separator, so it is written "41:17..43:02" or "41:17-43:02". A span
    that is empty or reversed is refused: it would record an examined region of nothing, and a
    reversed one is far more likely to be a typo than an intention."""
    s = (text or "").strip()
    m = _LEGACY_SPAN.match(s)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
    else:
        if ".." in s:
            parts = s.split("..", 1)
        elif "-" in s:
            parts = s.split("-", 1)
        else:
            return None, ("cannot read span %r — use frames A:B, or timecodes T1..T2 / T1-T2"
                          % text)
        lo, why = parse_point(parts[0], rate)
        if lo is None:
            return None, why
        hi, why = parse_point(parts[1], rate)
        if hi is None:
            return None, why
    if hi <= lo:
        return None, "span %r is empty or reversed (%d..%d)" % (text, lo, hi)
    return (lo, hi), None


def timecode(frame, rate):
    """PURE. A frame -> "H:MM:SS.s", for reading a report against a player's clock.

    ROUNDED AS A WHOLE, then split. Rounding only the seconds field after the minutes were taken off
    printed 1:59:60.0 for a frame at 7199.98 s (caught by its test 2026-10-05) — a time no player
    shows, on exactly the long runtimes where someone is most likely to be scrubbing for it."""
    secs = timing.frames_to_seconds(int(frame), rate)
    if secs is None:
        return "?"
    tenths = int(round(secs * 10))
    h, rem = divmod(tenths, 36000)
    m, t = divmod(rem, 600)
    return "%d:%02d:%02d.%d" % (h, m, t // 10, t % 10)


def spans_overlap_fraction(a0, a1, b0, b1):
    """PURE. Shared frames as a fraction of the SHORTER span.

    Shorter, not union: a 2,000-frame shot-propagated moment containing a 40-frame truth region is
    a hit, and dividing by the union would call it a 2% match."""
    shared = truth_mod.frame_overlap(a0, a1, b0, b1)
    shorter = min(int(a1) - int(a0), int(b1) - int(b0))
    return (shared / float(shorter)) if shorter > 0 else 0.0


def boxes_touch(region, moment, min_overlap=MIN_BOX_OVERLAP):
    """PURE. Do the two describe the same place, on a frame they share?

    True when either side has no box: a region recorded as present-but-unlocalised cannot disagree
    about position, and neither can a language moment."""
    rboxes = region.get("boxes") or []
    mobs = moment.get("observations") or []
    if not rboxes or not mobs:
        return True
    lo = max(int(region["start_frame"]), int(moment["start_frame"]))
    hi = min(int(region["end_frame"]), int(moment["end_frame"]))
    if hi <= lo:
        return False
    best = 0.0
    for row in mobs:
        frame = int(row[0])
        if not (lo <= frame < hi):
            continue
        rb = truth_mod.box_at(rboxes, frame)
        mb = tuple(float(v) for v in row[1:5])
        smaller = min(truth_mod.box_area(rb), truth_mod.box_area(mb))
        if smaller <= 0:
            continue
        best = max(best, truth_mod.intersect_area(rb, mb) / smaller)
    return best >= min_overlap


def match(regions, moments, min_time=MIN_TIME_OVERLAP):
    """PURE. (matched, missed, spurious).

    `matched` is [(region, moment)]; a region may match at most one moment and vice versa, greedily
    by overlap, so two detections on one region do not both count as hits.

    LABEL AGREEMENT OUTRANKS OVERLAP. Matching is by category, so in a scene where several subjects
    are nude at once every "nudity" region competes for every "nudity" moment, and when the truth is
    unlocalised there are no boxes to tell the subjects apart. Live-caught 2026-10-05 on Herogasm: a
    BUTTOCKS_EXPOSED moment sitting exactly on a BUTTOCKS_EXPOSED region was handed instead to a
    FEMALE_BREAST_EXPOSED region on a different person, because its overlap fraction happened to be
    higher — so a found region was reported MISSED and a possibly-missed one reported found, wrong in
    both directions at once. A moment carrying the region's own label is the better evidence of being
    the same event, so it is preferred; overlap still decides among equals."""
    pairs = []
    for r in regions:
        for m in moments:
            if r.get("category") != m.get("category"):
                continue
            f = spans_overlap_fraction(r["start_frame"], r["end_frame"],
                                       m["start_frame"], m["end_frame"])
            if f < min_time or not boxes_touch(r, m):
                continue
            same = 1 if (r.get("label") and r.get("label") == m.get("label")) else 0
            pairs.append((same, f, r, m))
    pairs.sort(key=lambda p: (-p[0], -p[1]))
    used_r, used_m, matched = set(), set(), []
    for _s, _f, r, m in pairs:
        if id(r) in used_r or id(m) in used_m:
            continue
        used_r.add(id(r))
        used_m.add(id(m))
        matched.append((r, m))
    missed = [r for r in regions if id(r) not in used_r]
    spurious = [m for m in moments if id(m) not in used_m]
    return matched, missed, spurious


def gating_moments(sm, tier=None):
    """PURE. The moments Pass 1 actually put in front of Adam.

    low_confidence is excluded on purpose: it is collapsed in review, so a detection filed there was
    not really offered, and counting it as found would score the tool on what it computed rather
    than on what it showed."""
    out = []
    for m in sm.get("moments") or []:
        if m.get("bucket") not in ("high_confidence", "review"):
            continue
        if not in_tier(m, tier):
            continue
        out.append(m)
    return out


def in_tier(item, tier):
    """PURE. Is this region or moment in scope for `tier` at all?

    Applied to BOTH sides or neither. The first run of this harness filtered the DETECTIONS by tier
    and not the TRUTH, so a PG score compared zero in-scope moments against four out-of-scope truth
    regions and reported 0% recall on a film where nothing had actually been missed. A tier is a
    statement about what counts, and it has to be the same statement on both sides of the comparison."""
    if not tier or item.get("category") != "nudity":
        return True
    label = item.get("label")
    return True if not label else nudity_labels.masked_at(label, tier)


def score_pass1(truth, sm, tier=None, min_time=MIN_TIME_OVERLAP):
    """PURE. Per-category recall and precision, over examined frames only.

    And over EXAMINED CATEGORIES only, when the truth says which were examined: a visual review
    cannot grade a language moment, so one inside its spans is neither found nor spurious. Truth
    without `examined_categories` (every hand file before it existed) examined everything."""
    cats = truth.get("examined_categories")
    regions = [r for r in truth.get("regions") or []
               if truth_mod.overlaps_examined(truth, r["start_frame"], r["end_frame"])
               and in_tier(r, tier) and (not cats or r.get("category") in cats)]
    moments = [m for m in gating_moments(sm, tier)
               if truth_mod.overlaps_examined(truth, m["start_frame"], m["end_frame"])
               and (not cats or m.get("category") in cats)]
    matched, missed, spurious = match(regions, moments, min_time)

    per = {}
    def bucket(cat):
        return per.setdefault(cat, {"truth": 0, "found": 0, "missed": 0, "spurious": 0,
                                    "hand_truth": 0, "hand_found": 0})
    for r in regions:
        b = bucket(r.get("category"))
        b["truth"] += 1
        if r.get("provenance") == "hand":
            b["hand_truth"] += 1
    for r, _m in matched:
        b = bucket(r.get("category"))
        b["found"] += 1
        if r.get("provenance") == "hand":
            b["hand_found"] += 1
    for r in missed:
        bucket(r.get("category"))["missed"] += 1
    for m in spurious:
        bucket(m.get("category"))["spurious"] += 1
    for cat, b in per.items():
        b["recall"] = round(100.0 * b["found"] / b["truth"], 1) if b["truth"] else None
        offered = b["found"] + b["spurious"]
        b["precision"] = round(100.0 * b["found"] / offered, 1) if offered else None
        b["hand_recall"] = (round(100.0 * b["hand_found"] / b["hand_truth"], 1)
                            if b["hand_truth"] else None)
    return {"per_category": per,
            "examined_frames": truth_mod.examined_frames(truth),
            "regions_scored": len(regions),
            "moments_scored": len(moments),
            "missed": [{"id": r["id"], "category": r.get("category"), "label": r.get("label"),
                        "start_frame": r["start_frame"], "end_frame": r["end_frame"],
                        "provenance": r.get("provenance")} for r in missed],
            "provenance": provenance_split(truth)}


# ---- per-tier detection reach -------------------------------------------------------------------
#
# WHICH TIER SAW IT, scored on RAW detections before grouping and floors. Three tiers now feed Pass 1
# — whole frame, person crop, and since 2026-10-05 a tile grid for frames where Vision found nobody
# — and `score_pass1` cannot say which one is pulling its weight, because pass1 drops the tier when
# it turns detections into moments. So this reads detections.json directly.
#
# IT ALSO SPLITS A MISS INTO ITS TWO CAUSES, and they need opposite fixes. A truth region that no
# tier reached is a detector blind spot — the no-face failure was exactly this. A region some tier
# DID reach that still produced no offered moment was lost inside the engine: a floor, the grouping,
# or a bucket — the 0.60 box floor that discarded 65 of 70 exposed-breast detections on Mad Men was
# exactly that. Reporting one "missed" number for both hides which half of the pipeline to work on.
#
# And a third case that is neither: a region shorter than the sampling stride may contain no
# sampled frame at all, so no detector was ever asked. That is a sampling decision, not a miss.


def sampled_inside(a, b, stride):
    """PURE. Does [a, b) contain any sampled frame? Samples are 0, stride, 2*stride, ..."""
    stride = max(1, int(stride or 1))
    first = -(-int(a) // stride) * stride        # ceil to the next multiple of stride
    return first < int(b)


def detection_rows(doc, sm, tier=None):
    """PURE. detections.json -> [(frame, label, tier, box_active, score)] for nudity content in scope.

    Boxes in detections.json are normalised to the whole FRAME; truth is normalised to the ACTIVE
    area, so they are converted with the same `tracks.to_active` pass1 uses. A detection written
    before tiers existed carries no tier and is read as "frame", which is what every detection was
    then."""
    media = sm.get("media") or {}
    w, h = media.get("width") or 0, media.get("height") or 0
    active = media.get("active_area") or (w, h, 0, 0)
    out = []
    for d in doc.get("detections") or []:
        label = d.get("label")
        if nudity_labels.severity(label) <= 0:
            continue
        if not in_tier({"category": "nudity", "label": label}, tier):
            continue
        box = None
        if d.get("box") and w and h:
            box = tracks.to_active(tuple(float(v) for v in d["box"]), w, h, tuple(active))
        out.append((int(d.get("frame", 0)), label, d.get("tier") or "frame", box,
                    float(d.get("score") or 0.0)))
    return out


def score_tiers(truth, rows, stride, tier=None, min_box=MIN_BOX_OVERLAP):
    """PURE. Which detection tier reached each in-scope nudity region, over examined frames only.

    A detection reaches a region when its frame is inside the region and, if the region carries
    boxes, its box touches the region's box on that frame — the same `MIN_BOX_OVERLAP` test `match`
    applies to moments, so the two sections of the report agree about what "the same place" means.
    No score floor is applied: this is the detector's ceiling, and the gap between it and Pass 1's
    recall is what the engine discarded."""
    regions = [r for r in truth.get("regions") or []
               if r.get("category") == "nudity"
               and truth_mod.overlaps_examined(truth, r["start_frame"], r["end_frame"])
               and in_tier(r, tier)]
    rows = sorted(rows, key=lambda x: x[0])
    frames = [x[0] for x in rows]
    import bisect
    per_region, tiers_seen = {}, set()
    for r in regions:
        a, b = int(r["start_frame"]), int(r["end_frame"])
        rboxes = r.get("boxes") or []
        reached, best = set(), {}
        for i in range(bisect.bisect_left(frames, a), bisect.bisect_left(frames, b)):
            frame, _label, tr, box, score = rows[i]
            if rboxes and box:
                rb = truth_mod.box_at(rboxes, frame)
                smaller = min(truth_mod.box_area(rb), truth_mod.box_area(box))
                if smaller <= 0 or truth_mod.intersect_area(rb, box) / smaller < min_box:
                    continue
            reached.add(tr)
            best[tr] = max(best.get(tr, 0.0), score)
        tiers_seen.update(reached)
        per_region[r["id"]] = {"tiers": sorted(reached),
                               "best_score": {k: round(v, 3) for k, v in sorted(best.items())},
                               "sampled": sampled_inside(a, b, stride)}
    summary = {"regions": len(regions), "unreached": 0, "unsampled": 0, "by_tier": {}}
    for rid, info in per_region.items():
        if not info["sampled"]:
            summary["unsampled"] += 1
        elif not info["tiers"]:
            summary["unreached"] += 1
    for tr in sorted(tiers_seen | {"frame", "person", "tile"}):
        reach = [i for i in per_region.values() if tr in i["tiers"]]
        only = [i for i in reach if i["tiers"] == [tr]]
        summary["by_tier"][tr] = {"reached": len(reach), "only": len(only)}
    return {"summary": summary, "regions": per_region, "stride": int(stride or 1)}


def find_detections(map_path, sm, scratch=None):
    """The detections.json behind a map, or None. Explicit `--detections` beats this.

    Two layouts exist: `pass1.run` writes `<out_dir>/maps/<fp>.json` beside `<out_dir>/detections.json`,
    and the supervisor scans into `~/expurgate-scratch/pass1/<source stem>/`."""
    scratch = scratch or os.path.expanduser("~/expurgate-scratch")
    stem = os.path.splitext(sm.get("source_name") or "")[0]
    candidates = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(map_path))),
                               "detections.json")]
    if stem:
        candidates.append(os.path.join(scratch, "pass1", stem, "detections.json"))
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def load_detections(path):
    """(doc, why). `why` is "loaded" on success."""
    try:
        with open(path) as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        return None, "unreadable %s: %s" % (path, e)
    if not isinstance(doc, dict) or "detections" not in doc:
        return None, "%s is not a detections file" % path
    return doc, "loaded"


# ---- exhaustive AI review -> truth ----------------------------------------------------------------
#
# The ground-truth workflow (two independent reviewers read EVERY sampled frame of fixed spans, a third
# breaks ties) returns per-chunk findings. These turn them into a truth file. The policy is stated
# here, once, and reported every time it is applied, because each rule is a decision about what the
# film "contains" and a silent one would bend every recall number computed against it:
#
#   accepted = agreed by both reviewers, or confirmed by the tie-break reader; "unsure" is dropped
#   "artwork"  EXCLUDED — whether depicted nudity in a painting or statue counts is undecided policy
#   "screen"   INCLUDED — nudity on a TV inside the scene is nudity the viewer sees
#   "thong"    INCLUDED as BUTTOCKS_EXPOSED, note kept so the call can be audited or reversed
#   "pasties"  EXCLUDED from FEMALE_BREAST_EXPOSED — the label means nipple or areola visible, and
#              pasties cover both. Reviewers reported a topless burlesque performer in Mad Men S01E01
#              as "borderline" FEMALE_BREAST_EXPOSED; whether a PG filter should hide one is a
#              separate, undecided question, so it is counted and reported, never silently kept
#   a frame flagged as a possible minor is EXCLUDED entirely and counted

FINDING_CATEGORY = {"gore": "violence", "fighting": "violence", "sexual_act": "sexual"}
# The categories an exhaustive VISUAL review examines. Language is judged from audio and is not.
VISUAL_CATEGORIES = ("nudity", "violence")


def accept_findings(chunks):
    """PURE. (accepted [(frame, label, note)], report) under the policy above."""
    minor = set()
    for c in chunks or []:
        minor.update(int(f) for f in (c.get("minor") or []))
    report = {"agreed": 0, "confirmed": 0, "rejected": 0, "unsure": 0,
              "excluded_artwork": 0, "excluded_pasties": 0, "excluded_minor": 0,
              "minor_frames": len(minor),
              "failed_chunks": sum(1 for c in chunks or [] if not c.get("ok", True))}
    accepted = []
    for c in chunks or []:
        for k in ("agreed", "confirmed", "rejected", "unsure"):
            report[k] += len(c.get(k) or [])
        for f in (c.get("agreed") or []) + (c.get("confirmed") or []):
            note = (f.get("note") or "")
            if int(f["frame"]) in minor:
                report["excluded_minor"] += 1
            elif "artwork" in note.lower():
                report["excluded_artwork"] += 1
            elif f["label"] == "FEMALE_BREAST_EXPOSED" and "pasties" in note.lower():
                report["excluded_pasties"] += 1
            else:
                accepted.append((int(f["frame"]), f["label"], note))
    return accepted, report


def load_findings(paths):
    """Every chunk from every ground-truth workflow output named, in order.

    THE IMPORT REPLACES ALL CLAUDE REGIONS, so a title reviewed in more than one pass must be
    imported from ALL of its outputs at once: importing only the newest would silently delete every
    region the earlier passes found. Each file is a list of chunks or the workflow's {result: [...]}
    wrapper."""
    chunks = []
    for path in paths:
        with open(path) as fh:
            raw = json.load(fh)
        chunks.extend((raw.get("result") if isinstance(raw, dict) else raw) or [])
    return chunks


def truth_from_findings(sm, chunks, spans, existing=None):
    """PURE-ish. (truth, report): `existing` with its claude regions replaced by these findings and
    the spans recorded as examined. Hand and review regions are never touched."""
    media = sm.get("media") or {}
    stride = int((sm.get("extraction") or {}).get("stride") or 12)
    accepted, report = accept_findings(chunks)
    regions = truth_mod.regions_from_frames(
        accepted, stride, lambda lb: FINDING_CATEGORY.get(lb, "nudity"),
        rid_prefix="c", provenance="claude")
    t = existing or truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"),
                                        media.get("rate"), media.get("total_frames"),
                                        media.get("active_area"))
    t["regions"] = [r for r in (t.get("regions") or []) if r.get("provenance") != "claude"] + regions
    for s in spans or []:
        truth_mod.add_examined(t, int(s["lo"]), int(s["hi"]))
    # WHAT WAS EXAMINED, not only WHERE. The visual review looks at pictures; nobody listened for
    # profanity, so language moments inside these spans must not be graded against truth that never
    # examined them — the same error as scoring an unwatched span. Caught 2026-10-05: Mad Men's
    # clean spans reported language precision 0.0% off five language moments nobody had checked.
    if t.get("examined_categories") is None:
        t["examined_categories"] = sorted(VISUAL_CATEGORIES)
    report["regions"] = len(regions)
    report["by_label"] = {}
    for r in regions:
        report["by_label"][r["label"]] = report["by_label"].get(r["label"], 0) + 1
    report["thong_regions"] = sum(1 for r in regions if "thong" in (r.get("note") or "").lower())
    report["screen_regions"] = sum(1 for r in regions if "screen" in (r.get("note") or "").lower())
    return t, report


def provenance_split(truth):
    """PURE. {provenance: count} across the regions — the honesty line in the header."""
    out = {}
    for r in truth.get("regions") or []:
        p = r.get("provenance") or "hand"
        out[p] = out.get(p, 0) + 1
    return out


# ---- Pass 2 mask quality ----------------------------------------------------------------------

def track_box_at(track, frame):
    """PURE. What the renderer actually paints on `frame`, or None when nothing is painted.

    A blackout is reported as the full unit square, because that is what it covers."""
    if int(frame) < int(track["start_frame"]) or int(frame) >= int(track["end_frame"]):
        return None
    if track.get("escalated_to_blackout"):
        return (0.0, 0.0, 1.0, 1.0)
    keys = [[int(k["frame"]), k["x"], k["y"], k["w"], k["h"]]
            for k in (track.get("keyframes") or [])]
    return truth_mod.box_at(keys, int(frame))


def coverage(region, tracks, step=1):
    """PURE. {covered, total, frames_covered, frames_total, over} for one truth region.

    Area-based where the region has boxes, FRAME-based where it does not. A region recorded as
    present-but-unlocalised is the case blackout exists for, so measuring it by area would score the
    correct answer as a failure."""
    a, b = int(region["start_frame"]), int(region["end_frame"])
    has_box = bool(region.get("boxes"))
    covered = total = over = 0.0
    frames_covered = frames_total = 0
    for frame in range(a, b, max(1, step)):
        frames_total += 1
        painted = [bx for bx in (track_box_at(t, frame) for t in tracks or []) if bx]
        if has_box:
            rb = truth_mod.box_at(region["boxes"], frame)
            total += truth_mod.box_area(rb)
            # Union is approximated by the best single box: masks on one subject are merged upstream,
            # so overlapping instances are the exception, and summing them would overstate coverage.
            best = max((truth_mod.intersect_area(rb, bx) for bx in painted), default=0.0)
            covered += best
            over += max(0.0, sum(truth_mod.box_area(bx) for bx in painted) - best)
        if painted:
            frames_covered += 1
    return {"covered": covered, "total": total, "over": over,
            "frames_covered": frames_covered, "frames_total": frames_total,
            "localised": has_box}


def boundary_error(region, tracks):
    """PURE. (start_error, end_error) in frames — negative means the mask starts late / ends early.

    Late-start and early-end are the errors that leave real frames uncovered, so the sign matters and
    the report keeps them apart rather than reporting an absolute."""
    active = [t for t in tracks or []
              if truth_mod.frame_overlap(region["start_frame"], region["end_frame"],
                                         t["start_frame"], t["end_frame"]) > 0]
    if not active:
        return None, None
    first = min(int(t["start_frame"]) for t in active)
    last = max(int(t["end_frame"]) for t in active)
    return int(region["start_frame"]) - first, last - int(region["end_frame"])


def flicker(region, tracks, step=1):
    """PURE. How many times the mask turns OFF and back ON inside the region.

    Every one of these is visible. The tracker's hold window exists to make this zero, so a non-zero
    figure here is a tuning signal rather than a rounding artefact."""
    on = []
    for frame in range(int(region["start_frame"]), int(region["end_frame"]), max(1, step)):
        on.append(any(track_box_at(t, frame) for t in tracks or []))
    gaps = 0
    for i in range(1, len(on) - 1):
        if not on[i] and on[i - 1]:
            # a falling edge that is followed by a rising edge later in the region
            if any(on[i + 1:]):
                gaps += 1
    return gaps


def score_pass2(truth, tracks, step=1):
    """PURE. Mask coverage, over-mask ratio, boundary error, flicker and escalation."""
    regions = [r for r in truth.get("regions") or []
               if r.get("category") != "language"
               and truth_mod.overlaps_examined(truth, r["start_frame"], r["end_frame"])]
    rows, area_cov, area_tot, area_over = [], 0.0, 0.0, 0.0
    fr_cov = fr_tot = 0
    starts, ends, flick = [], [], 0
    for r in regions:
        c = coverage(r, tracks, step)
        s, e = boundary_error(r, tracks)
        f = flicker(r, tracks, step)
        flick += f
        if s is not None:
            starts.append(s)
            ends.append(e)
        area_cov += c["covered"]
        area_tot += c["total"]
        area_over += c["over"]
        fr_cov += c["frames_covered"]
        fr_tot += c["frames_total"]
        blacked = any(t.get("escalated_to_blackout") and
                      truth_mod.frame_overlap(r["start_frame"], r["end_frame"],
                                              t["start_frame"], t["end_frame"]) > 0
                      for t in tracks or [])
        rows.append({"id": r["id"], "label": r.get("label"), "localised": c["localised"],
                     "blacked_out": blacked,
                     "area_coverage": (round(100.0 * c["covered"] / c["total"], 1)
                                       if c["total"] else None),
                     "frame_coverage": (round(100.0 * c["frames_covered"] / c["frames_total"], 1)
                                        if c["frames_total"] else None),
                     "start_error": s, "end_error": e, "flicker": f,
                     "_over": c["over"], "_total": c["total"]})
    escalated = [t for t in tracks or [] if t.get("escalated_to_blackout")]
    # Over-masking is measured ONLY over regions answered with rectangles. A blackout over a small
    # region over-masks by twenty times or more, and reporting that as box drift would drown the
    # number this metric exists to watch — whether the 35% padding is creeping. Blackouts are a
    # deliberate policy with their own counter, so they are counted, not averaged in.
    box_over = sum(r["_over"] for r in rows if not r["blacked_out"])
    box_tot = sum(r["_total"] for r in rows if not r["blacked_out"])
    return {"regions": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
            "area_coverage": round(100.0 * area_cov / area_tot, 1) if area_tot else None,
            "frame_coverage": round(100.0 * fr_cov / fr_tot, 1) if fr_tot else None,
            "over_mask_ratio": round(box_over / box_tot, 2) if box_tot else None,
            "regions_blacked_out": sum(1 for r in rows if r["blacked_out"]),
            "worst_late_start": min(starts) if starts else None,
            "worst_early_end": min(ends) if ends else None,
            "flicker_events": flick,
            "escalation_rate": (round(100.0 * len(escalated) / len(tracks), 1)
                                if tracks else None)}


# ---- report -----------------------------------------------------------------------------------

def format_report(name, p1, p2=None, tiers=None, rate=None, tier_note=None):
    """PURE. The report as text. Timecodes appear when `rate` is known; tier causes when `tiers` is."""
    L = ["=== %s ===" % name]
    prov = p1.get("provenance") or {}
    # The COUNT and the DIVISOR are different numbers: `or 1` guards the percentage against a film
    # with no truth regions, and printing it made a clean title read "truth: 1 region(s)" (caught
    # scoring Mad Men 2026-10-05, whose examined spans hold none).
    total = sum(prov.values())
    review_pct = 100.0 * prov.get("review", 0) / (total or 1)
    L.append("truth: %d region(s) — %d hand, %d AI-exhaustive (claude), %d imported from review"
             % (total, prov.get("hand", 0), prov.get("claude", 0), prov.get("review", 0)))
    if prov.get("claude"):
        L.append("  NOTE: the claude regions come from an AI reviewing EVERY sampled frame of the")
        L.append("        examined spans, so recall against them is a real measurement, not an upper")
        L.append("        bound — but it is a model's reading, and it misses what it cannot see at")
        L.append("        the sampled resolution, exactly as the detector does.")
    if review_pct > 50:
        L.append("  NOTE: most of this truth came from a submitted review, so it can only contain")
        L.append("        what the detector already surfaced. Recall below is an UPPER BOUND — it")
        L.append("        says how much of what we found we found, not how much exists.")
    L.append("examined %d frame(s); scored %d region(s) against %d offered moment(s)"
             % (p1.get("examined_frames", 0), p1.get("regions_scored", 0),
                p1.get("moments_scored", 0)))
    L.append("")
    L.append("PASS 1  %-10s %6s %6s %8s %10s %12s" % ("category", "truth", "found",
                                                      "missed", "recall", "precision"))
    for cat, b in sorted(p1.get("per_category", {}).items()):
        def pct(v):
            return "n/a" if v is None else "%.1f%%" % v
        L.append("        %-10s %6d %6d %8d %10s %12s"
                 % (cat, b["truth"], b["found"], b["missed"], pct(b["recall"]),
                    pct(b["precision"])))
    for m in p1.get("missed") or []:
        when = (" %s-%s" % (timecode(m["start_frame"], rate), timecode(m["end_frame"], rate))
                if rate else "")
        cause = ""
        info = ((tiers or {}).get("regions") or {}).get(m["id"]) if tiers else None
        if info is not None:
            if not info["sampled"]:
                cause = "  -- no sampled frame inside it"
            elif info["tiers"]:
                cause = "  -- SEEN by %s, lost in the engine (floor/grouping)" % (
                    ", ".join("%s %.2f" % (t, info["best_score"].get(t, 0.0)) for t in info["tiers"]))
            else:
                cause = "  -- no tier detected it (detector blind spot)"
        L.append("        MISSED %s %s [%d,%d)%s (%s)%s"
                 % (m["category"], m.get("label") or "", m["start_frame"], m["end_frame"], when,
                    m["provenance"], cause))
    if tiers is not None:
        s = tiers["summary"]
        L.append("")
        L.append("TIERS   raw detections, no floors — %d nudity region(s) in examined frames"
                 % s["regions"])
        L.append("        %-8s %8s %16s" % ("tier", "reached", "only this tier"))
        for tr, row in sorted(s["by_tier"].items()):
            L.append("        %-8s %8d %16d" % (tr, row["reached"], row["only"]))
        L.append("        %d region(s) reached by NO tier — detector blind spots" % s["unreached"])
        if s["unsampled"]:
            L.append("        %d region(s) contain no sampled frame (stride %d) — never asked"
                     % (s["unsampled"], tiers.get("stride") or 1))
    elif tier_note:
        L.append("")
        L.append("TIERS   not scored: %s" % tier_note)
    if p2:
        L.append("")
        L.append("PASS 2  area coverage %s   frame coverage %s   box over-mask ratio %s"
                 % ("n/a" if p2.get("area_coverage") is None else "%.1f%%" % p2["area_coverage"],
                    "n/a" if p2.get("frame_coverage") is None else "%.1f%%" % p2["frame_coverage"],
                    p2.get("over_mask_ratio") if p2.get("over_mask_ratio") is not None else "n/a"))
        L.append("        %s of %d region(s) answered with a full-frame blackout"
                 % (p2.get("regions_blacked_out"), len(p2.get("regions") or [])))
        L.append("        worst late start %s frame(s)   worst early end %s frame(s)"
                 % (p2.get("worst_late_start"), p2.get("worst_early_end")))
        L.append("        flicker events %s   tracks escalated to blackout %s"
                 % (p2.get("flicker_events"),
                    "n/a" if p2.get("escalation_rate") is None
                    else "%.1f%%" % p2["escalation_rate"]))
        for r in p2.get("regions") or []:
            cov = r["area_coverage"] if r["localised"] else r["frame_coverage"]
            L.append("        %-8s %-24s %-5s coverage %6s  start %4s  end %4s  flicker %s%s"
                     % (r["id"], (r.get("label") or "")[:24],
                        "area" if r["localised"] else "frame",
                        "n/a" if cov is None else "%.1f%%" % cov,
                        "n/a" if r["start_error"] is None else "%+d" % r["start_error"],
                        "n/a" if r["end_error"] is None else "%+d" % r["end_error"],
                        r["flicker"], "  BLACKOUT" if r["blacked_out"] else ""))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score Pass 1 recall and Pass 2 masks against truth")
    sub = ap.add_subparsers(dest="cmd", required=True)

    imp = sub.add_parser("import-review",
                         help="turn a submitted review into truth (provenance `review`)")
    imp.add_argument("map")
    imp.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))

    tag = sub.add_parser("tag", help="record one hand-tagged region")
    tag.add_argument("map")
    tag.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))
    tag.add_argument("--category", required=True, choices=list(truth_mod.CATEGORIES))
    tag.add_argument("--start", required=True,
                     help="frame number, or timecode (41:17, 1:02:03.5, 754.5s)")
    tag.add_argument("--end", required=True, help="frame number or timecode; exclusive")
    tag.add_argument("--label", default=None)
    tag.add_argument("--box", default=None,
                     help="x,y,w,h normalised to the ACTIVE area, optionally @frame or @timecode; "
                          "repeatable with semicolons. Omit for a region that is present but not "
                          "localised.")
    tag.add_argument("--examined", default=None, metavar="SPAN",
                     help="also record that a span was examined (defaults to the region): frames "
                          "A:B, or timecodes T1..T2")
    tag.add_argument("--note", default="")

    ex = sub.add_parser("examined", help="record that a frame span was examined and was clean")
    ex.add_argument("map")
    ex.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))
    ex.add_argument("span", help="frames A:B, or timecodes T1..T2 / T1-T2 (e.g. 0:00..20:00)")

    fi = sub.add_parser("import-findings",
                        help="turn an exhaustive AI review of fixed spans into truth (provenance "
                             "`claude`)")
    fi.add_argument("map")
    fi.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))
    fi.add_argument("--findings", required=True, nargs="+",
                    help="EVERY ground-truth workflow output for this title (a list of chunks, or "
                         "{result: [...]}): the import replaces all claude regions, so a file left "
                         "out is a pass whose regions are deleted")
    fi.add_argument("--spans", required=True, nargs="+",
                    help="JSON list(s) of {lo, hi} frame spans reviewed")

    sc = sub.add_parser("score", help="score a film")
    sc.add_argument("map")
    sc.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))
    sc.add_argument("--tier", default=None, choices=["G", "PG", "PG-13"])
    sc.add_argument("--step", type=int, default=4, help="frame step for mask sampling")
    sc.add_argument("--json", action="store_true")
    sc.add_argument("--detections", default=None,
                    help="detections.json for the per-tier section (found beside the map, or under "
                         "~/expurgate-scratch/pass1/<stem>/, when omitted)")

    a = ap.parse_args(argv)
    sm, why = segmap.load(a.map)
    if not sm:
        print("could not load %s: %s" % (a.map, why))
        return 1
    tpath = truth_mod.truth_path(a.truth_dir, sm["fingerprint"])
    existing, _ = truth_mod.load(tpath) if os.path.exists(tpath) else (None, "")

    if a.cmd == "import-review":
        ok, gate = segmap.ready_for_pass2(sm)
        if not ok:
            print("that review is not submitted: %s" % gate)
            return 1
        fresh, stats = truth_mod.from_segmap(sm)
        merged = truth_mod.merge(existing, fresh) if existing else fresh
        truth_mod.save(merged, tpath)
        print("imported %d region(s), %d moment(s) marked as nothing to mask, %d frame(s) examined"
              % (stats["counted"], stats["ignored"], stats["examined_frames"]))
        print("  %s" % tpath)
        return 0

    rate = (sm.get("media") or {}).get("rate")

    if a.cmd == "import-findings":
        chunks = load_findings(a.findings)
        spans = []
        for path in a.spans:
            with open(path) as fh:
                spans.extend(json.load(fh))
        before = sum(1 for r in (existing or {}).get("regions") or [] if r.get("provenance") == "claude")
        t, rep = truth_from_findings(sm, chunks, spans, existing)
        truth_mod.save(t, tpath)
        print("%d chunk(s) from %d findings file(s); replaced %d earlier claude region(s)"
              % (len(chunks), len(a.findings), before))
        print("accepted from %d agreed + %d tie-break-confirmed; dropped %d rejected, %d unsure"
              % (rep["agreed"], rep["confirmed"], rep["rejected"], rep["unsure"]))
        print("excluded: %d artwork, %d pasties, %d on %d minor-flagged frame(s); failed chunks: %d"
              % (rep["excluded_artwork"], rep["excluded_pasties"], rep["excluded_minor"],
                 rep["minor_frames"], rep["failed_chunks"]))
        print("%d claude region(s) %s; %d carry 'thong', %d 'screen'"
              % (rep["regions"], json.dumps(rep["by_label"], sort_keys=True), rep["thong_regions"],
                 rep["screen_regions"]))
        print("examined now covers %d frame(s)\n  %s" % (truth_mod.examined_frames(t), tpath))
        return 0

    if a.cmd == "examined":
        span, why = parse_span(a.span, rate)
        if span is None:
            print(why)
            return 1
        lo, hi = span
        t = existing or truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"),
                                           (sm["media"] or {}).get("rate"),
                                           (sm["media"] or {}).get("total_frames"),
                                           (sm["media"] or {}).get("active_area"))
        truth_mod.add_examined(t, lo, hi)
        truth_mod.save(t, tpath)
        print("examined %s - %s [%d,%d); now covers %d frame(s)"
              % (timecode(lo, rate), timecode(hi, rate), lo, hi, truth_mod.examined_frames(t)))
        return 0

    if a.cmd == "tag":
        start, why = parse_point(a.start, rate)
        if start is None:
            print(why)
            return 1
        end, why = parse_point(a.end, rate)
        if end is None:
            print(why)
            return 1
        if end <= start:
            print("the region is empty or reversed: %s - %s [%d,%d)"
                  % (timecode(start, rate), timecode(end, rate), start, end))
            return 1
        t = existing or truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"),
                                           (sm["media"] or {}).get("rate"),
                                           (sm["media"] or {}).get("total_frames"),
                                           (sm["media"] or {}).get("active_area"))
        boxes = []
        for chunk in (a.box or "").split(";"):
            chunk = chunk.strip()
            if not chunk:
                continue
            frame = start
            if "@" in chunk:
                chunk, fr = chunk.split("@", 1)
                frame, why = parse_point(fr, rate)
                if frame is None:
                    print(why)
                    return 1
            vals = [float(v) for v in chunk.split(",")]
            boxes.append([frame] + vals[:4])
        rid = "h%04d" % (1 + len([r for r in t["regions"] if r["id"].startswith("h")]))
        t["regions"].append(truth_mod.new_region(rid, a.category, start, end, a.label,
                                                 boxes, "hand", a.note))
        if a.examined:
            span, why = parse_span(a.examined, rate)
            if span is None:
                print(why)
                return 1
            truth_mod.add_examined(t, span[0], span[1])
        else:
            truth_mod.add_examined(t, start, end)
        truth_mod.save(t, tpath)
        print("tagged %s: %s %s %s - %s [%d,%d), %d box(es)"
              % (rid, a.category, a.label or "", timecode(start, rate), timecode(end, rate),
                 start, end, len(boxes)))
        return 0

    # score
    if not existing:
        print("no truth for %s — run `import-review` or `tag` first" % sm.get("source_name"))
        return 1
    p1 = score_pass1(existing, sm, a.tier)
    tracks = []
    import pass2
    stride = int((sm.get("extraction") or {}).get("stride") or 1)
    tracks = pass2.build_tracks(sm, stride)
    p2 = score_pass2(existing, tracks, a.step) if tracks else None
    tiers, tier_note = None, None
    dpath = a.detections or find_detections(a.map, sm)
    if dpath:
        ddoc, dwhy = load_detections(dpath)
        if ddoc:
            tiers = score_tiers(existing, detection_rows(ddoc, sm, a.tier),
                                ddoc.get("stride") or 1, a.tier)
            tiers["detections"] = dpath
        else:
            tier_note = dwhy
    else:
        tier_note = "no detections.json found for this map — pass --detections PATH"
    if a.json:
        print(json.dumps({"pass1": p1, "pass2": p2, "tiers": tiers, "tiers_note": tier_note},
                         indent=1))
    else:
        print(format_report(sm.get("source_name") or a.map, p1, p2, tiers=tiers, rate=rate,
                            tier_note=tier_note))
    return 0


if __name__ == "__main__":
    sys.exit(main())
