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
import sys

import nudity_labels
import segmap
import timing
import truth as truth_mod

# A detection and a truth region are the same event if they share this fraction of the shorter
# frame span. Deliberately generous: shot propagation stretches a moment to its whole shot, so an
# exact span match would score correct behaviour as a miss.
MIN_TIME_OVERLAP = 0.25

# ...and, when both carry boxes, their boxes must touch. A different subject in the same shot is a
# different event, which is the distinction that cost a full-width mask before it was enforced.
MIN_BOX_OVERLAP = 0.05


# ---- matching ---------------------------------------------------------------------------------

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
    by overlap, so two detections on one region do not both count as hits."""
    pairs = []
    for r in regions:
        for m in moments:
            if r.get("category") != m.get("category"):
                continue
            f = spans_overlap_fraction(r["start_frame"], r["end_frame"],
                                       m["start_frame"], m["end_frame"])
            if f < min_time or not boxes_touch(r, m):
                continue
            pairs.append((f, r, m))
    pairs.sort(key=lambda p: -p[0])
    used_r, used_m, matched = set(), set(), []
    for _f, r, m in pairs:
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
    """PURE. Per-category recall and precision, over examined frames only."""
    regions = [r for r in truth.get("regions") or []
               if truth_mod.overlaps_examined(truth, r["start_frame"], r["end_frame"])
               and in_tier(r, tier)]
    moments = [m for m in gating_moments(sm, tier)
               if truth_mod.overlaps_examined(truth, m["start_frame"], m["end_frame"])]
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

def format_report(name, p1, p2=None):
    """PURE. The report as text."""
    L = ["=== %s ===" % name]
    prov = p1.get("provenance") or {}
    total = sum(prov.values()) or 1
    hand_pct = 100.0 * prov.get("hand", 0) / total
    L.append("truth: %d region(s) — %d hand, %d imported from review (%.0f%% hand)"
             % (total, prov.get("hand", 0), prov.get("review", 0), hand_pct))
    if hand_pct < 50:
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
        L.append("        MISSED %s %s [%d,%d) (%s)" % (m["category"], m.get("label") or "",
                                                        m["start_frame"], m["end_frame"],
                                                        m["provenance"]))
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
    imp.add_argument("--truth-dir", default=os.path.expanduser("~/.discretion/truth"))

    tag = sub.add_parser("tag", help="record one hand-tagged region")
    tag.add_argument("map")
    tag.add_argument("--truth-dir", default=os.path.expanduser("~/.discretion/truth"))
    tag.add_argument("--category", required=True, choices=list(truth_mod.CATEGORIES))
    tag.add_argument("--start", type=int, required=True)
    tag.add_argument("--end", type=int, required=True)
    tag.add_argument("--label", default=None)
    tag.add_argument("--box", default=None,
                     help="x,y,w,h normalised to the ACTIVE area, optionally @frame; repeatable "
                          "with semicolons. Omit for a region that is present but not localised.")
    tag.add_argument("--examined", default=None, metavar="A:B",
                     help="also record that frames [A,B) were examined (defaults to the region)")
    tag.add_argument("--note", default="")

    ex = sub.add_parser("examined", help="record that a frame span was examined and was clean")
    ex.add_argument("map")
    ex.add_argument("--truth-dir", default=os.path.expanduser("~/.discretion/truth"))
    ex.add_argument("span", help="A:B")

    sc = sub.add_parser("score", help="score a film")
    sc.add_argument("map")
    sc.add_argument("--truth-dir", default=os.path.expanduser("~/.discretion/truth"))
    sc.add_argument("--tier", default=None, choices=["G", "PG", "PG-13"])
    sc.add_argument("--step", type=int, default=4, help="frame step for mask sampling")
    sc.add_argument("--json", action="store_true")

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

    if a.cmd == "examined":
        lo, hi = (int(x) for x in a.span.split(":"))
        t = existing or truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"),
                                           (sm["media"] or {}).get("rate"),
                                           (sm["media"] or {}).get("total_frames"),
                                           (sm["media"] or {}).get("active_area"))
        truth_mod.add_examined(t, lo, hi)
        truth_mod.save(t, tpath)
        print("examined now covers %d frame(s)" % truth_mod.examined_frames(t))
        return 0

    if a.cmd == "tag":
        t = existing or truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"),
                                           (sm["media"] or {}).get("rate"),
                                           (sm["media"] or {}).get("total_frames"),
                                           (sm["media"] or {}).get("active_area"))
        boxes = []
        for chunk in (a.box or "").split(";"):
            chunk = chunk.strip()
            if not chunk:
                continue
            frame = a.start
            if "@" in chunk:
                chunk, fr = chunk.split("@", 1)
                frame = int(fr)
            vals = [float(v) for v in chunk.split(",")]
            boxes.append([frame] + vals[:4])
        rid = "h%04d" % (1 + len([r for r in t["regions"] if r["id"].startswith("h")]))
        t["regions"].append(truth_mod.new_region(rid, a.category, a.start, a.end, a.label,
                                                 boxes, "hand", a.note))
        if a.examined:
            lo, hi = (int(x) for x in a.examined.split(":"))
            truth_mod.add_examined(t, lo, hi)
        else:
            truth_mod.add_examined(t, a.start, a.end)
        truth_mod.save(t, tpath)
        print("tagged %s: %s %s [%d,%d), %d box(es)"
              % (rid, a.category, a.label or "", a.start, a.end, len(boxes)))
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
    if a.json:
        print(json.dumps({"pass1": p1, "pass2": p2}, indent=1))
    else:
        print(format_report(sm.get("source_name") or a.map, p1, p2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
