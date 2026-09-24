"""Re-derive a film's moments from cached detections, without re-running inference.

THE PLAN MAKES THIS A REQUIREMENT, in its own words: "Changing a threshold, padding, smoothing or
word list re-derives moments and masks from cached detections and never re-runs inference." Until
now there was no way to do it. Every floor in this project has been revised three times — the
hand-set table, then the library-wide rates, then the detections judged by eye — and each revision
could only reach a film by scanning it again, which for a 115-minute 4K source means a 33 GB
download and an hour and a half of detector time to re-read numbers that were already on disk.

WHAT THIS MEANS IN PRACTICE, measured: a calibration derived on 2026-09-24 turned two labels off,
moved FEMALE_BREAST_EXPOSED from 0.24 to 0.60, and let the PG profile answer the covered-nudity
detections its tier does not count. Applied to the scans already on this machine that is 1,347 cards
needing a decision falling to 93. None of it reached a single existing segment map, because the map
stores moments and the moments were derived under the old numbers.

DECISIONS ARE THE THING AT RISK, so the report leads with them. segmap.carry_decisions matches an
old decision onto a new moment by identity and overlap, and returns how many found no home — the
number that says how much of Adam's review a threshold change just cost him. This tool refuses to
write when that number is above a limit unless told to go ahead, because "re-derive and lose four
hours of review" and "re-derive and lose nothing" should not be the same keystroke.

A PROFILE DECISION IS NOT REVIEW. carry_decisions already skips them — the profile is re-applied on
every derivation, and carrying a stale one would keep a moment marked "doesn't count" after a tier
change that made it count — so they never appear in the dropped count either.

WHAT IT DOES NOT DO: language moments are not re-derived here. They come from the ASR transcript and
the lexicon, which this tool does not load, so they are carried through untouched. Saying so is
better than silently dropping them, which is what an earlier draft that rebuilt `moments` wholesale
would have done.
"""

import argparse
import json
import os
import sys

import calibration
import moments as moments_mod
import segmap
import tracks

DEFAULT_MAX_DROPPED = 0


def cached_detections(work_dir):
    """(detections, reason). The raw per-frame detections a scan left behind."""
    p = os.path.join(work_dir, "detections.json")
    try:
        with open(p) as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return None, "no cached detections at %s — this film has not been scanned" % p
    except (OSError, ValueError) as e:
        return None, "unreadable detections (%s)" % e
    rows = doc.get("detections")
    if not isinstance(rows, list):
        return None, "detections.json has no detection list"
    return doc, "ok"


def rederive(sm, doc, cal=None, tier=None):
    """PURE. (moments, stats). The film's VISUAL moments re-derived, with decisions carried.

    Language moments are passed through untouched — they are derived from the transcript and the
    lexicon, neither of which is loaded here. A version that rebuilt every moment would drop them
    silently, which is the more expensive of the two mistakes."""
    media = sm.get("media") or {}
    width = int(media.get("width") or 0)
    height = int(media.get("height") or 0)
    active = tuple(media.get("active_area") or (width, height, 0, 0))
    stride = int(doc.get("stride") or 12)
    tier = tier or sm.get("tier") or "PG"
    shot_list = [tuple(s) for s in (sm.get("shots") or [])]
    if not shot_list:
        total = int(media.get("total_frames") or 0)
        shot_list = [(0, max(1, total))]

    dets = [(d["frame"], d["label"], d["score"],
             tracks.to_active(tuple(d["box"]), width, height, active))
            for d in doc.get("detections") or []]

    old = sm.get("moments") or []
    old_visual = [m for m in old if m.get("category") != "language"]
    language = [m for m in old if m.get("category") == "language"]

    vis = moments_mod.group_detections(dets, shot_list, stride, tier, cal=cal)
    vis = moments_mod.merge_same_shot_labels(vis, tier=tier)
    vis, carried, dropped = segmap.carry_decisions(old_visual, vis)

    stats = {
        "tier": tier,
        "visual_before": len(old_visual),
        "visual_after": len(vis),
        "language_kept": len(language),
        "decisions_carried": carried,
        "decisions_dropped": dropped,
        "gating_before": _gating(old_visual),
        "gating_after": _gating(vis),
    }
    return vis + language, stats


def _gating(ms):
    """PURE. How many moments still demand a decision before Pass 2 may run."""
    return sum(1 for m in ms
               if m.get("bucket") in ("high_confidence", "review")
               and (m.get("decision") or "pending") == "pending")


def format_stats(stats, label_delta=None):
    lines = [
        "tier %s" % stats["tier"],
        "  visual moments      %4d -> %4d" % (stats["visual_before"], stats["visual_after"]),
        "  needing a decision  %4d -> %4d" % (stats["gating_before"], stats["gating_after"]),
        "  language moments    %4d (carried through, not re-derived)" % stats["language_kept"],
        "  decisions carried   %4d" % stats["decisions_carried"],
        "  decisions LOST      %4d" % stats["decisions_dropped"],
    ]
    if label_delta:
        lines.append("  per label:")
        for lb, (a, b) in sorted(label_delta.items(), key=lambda kv: -(abs(kv[1][1] - kv[1][0]))):
            if a != b:
                lines.append("    %-28s %4d -> %4d" % (lb, a, b))
    return "\n".join(lines)


def label_counts(ms):
    """PURE. {label: n} over a moment list."""
    out = {}
    for m in ms or []:
        lb = m.get("label")
        if lb:
            out[lb] = out.get(lb, 0) + 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Re-derive a film's moments from cached detections, without re-running inference")
    ap.add_argument("map", help="path to the segment map JSON")
    ap.add_argument("--work-dir", required=True, help="the scan directory holding detections.json")
    ap.add_argument("--tier", default=None, choices=["G", "PG", "PG-13"],
                    help="re-derive at a different tier (default: the map's own)")
    ap.add_argument("--state-dir", default=os.path.expanduser("~/.discretion"))
    ap.add_argument("--no-calibration", action="store_true",
                    help="use the built-in floors even if a calibration exists")
    ap.add_argument("--max-dropped", type=int, default=DEFAULT_MAX_DROPPED,
                    help="refuse to write if more than this many decisions would be lost")
    ap.add_argument("--write", action="store_true", help="actually write (default: report only)")
    a = ap.parse_args(argv)

    sm, why = segmap.load(a.map)
    if not sm:
        print(why)
        return 1
    doc, dwhy = cached_detections(a.work_dir)
    if not doc:
        print(dwhy)
        return 1

    cal = None
    if not a.no_calibration:
        cal, cwhy = calibration.load(calibration.calibration_path(a.state_dir))
        print(calibration.summary(cal) if cal else cwhy)

    before = [m for m in (sm.get("moments") or []) if m.get("category") != "language"]
    new, stats = rederive(sm, doc, cal=cal, tier=a.tier)
    after = [m for m in new if m.get("category") != "language"]

    ca, cb = label_counts(before), label_counts(after)
    delta = {lb: (ca.get(lb, 0), cb.get(lb, 0)) for lb in set(ca) | set(cb)}
    print(format_stats(stats, delta))

    if not a.write:
        print("\nreport only — pass --write to apply")
        return 0
    if stats["decisions_dropped"] > a.max_dropped:
        print("\nREFUSED: %d decision(s) would be lost, over the --max-dropped limit of %d. "
              "Nothing was written." % (stats["decisions_dropped"], a.max_dropped))
        return 2
    sm["moments"] = new
    if a.tier:
        sm["tier"] = a.tier
    segmap.save(sm, a.map)
    print("\nwrote %s" % a.map)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
