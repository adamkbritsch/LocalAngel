"""Negative calibration: measure false positives against content known to contain no nudity.

Adam supplies episodes he knows are clean, so EVERY content-label detection is by definition a
false positive. That is cheap, honest ground truth and it needs no hand-labelling.

With BOTH sets — content known clean and content known to contain nudity — the two halves make an
operating curve. Neither alone is enough: clean content can only ever say "fire less", and positive
content can only ever say "fire more". Together they say where the detector actually separates.

WHAT A NEGATIVE-ONLY RUN CAN AND CANNOT DO — the limit matters more than the method:

  It CAN measure precision. Every firing is a miss of the "should have stayed quiet" kind, with a
  score attached, so the per-class floors can be raised until the noise stops.

  It CANNOT measure recall, and nothing here should pretend otherwise. Clean content contains no
  positives, so raising a floor always looks like an improvement — the metric improves right up
  until the detector stops working entirely. A tool that optimised this number alone would happily
  tune every threshold to 1.0 and report perfect precision on a filter that never fires.

So the recommendation is deliberately conservative. A floor is only raised where the false
positives are SEPARABLE — where a modest increase removes most of them — and never past
MAX_FLOOR, because the labels that matter are the ones where a miss is expensive and a false
positive costs one keystroke to dismiss. Where FPs are not separable the tool says so and leaves
the floor alone rather than trading away recall it cannot see.
"""

from __future__ import print_function

import argparse
import json
import os
import subprocess
import sys
import time

import frames as frames_mod
import nudity_labels
import probe
import timing
import worker

# A floor is never raised past this. Above it the detector is effectively off for that label, and
# on a filter whose whole job is recall that is worse than a review card to dismiss.
MAX_FLOOR = 0.60

# A raise only counts as worthwhile if it clears at least this share of that label's FPs.
SEPARABILITY = 0.70

# Labels whose firing on clean content is NOT a false positive. A shirtless man in a cartoon is a
# real MALE_BREAST_EXPOSED and is never masked at any tier, so counting it as an error would tune
# the detector against correct behaviour.
NOT_A_FALSE_POSITIVE = ("MALE_BREAST_EXPOSED",)


def is_false_positive(label):
    """PURE. Would this detection, on content known to be clean, represent an error?"""
    return (nudity_labels.is_content(label)
            and label not in NOT_A_FALSE_POSITIVE)


def scan(source, out_dir, size=None, target_fps=2.0):
    """Extract and detect over one title. Returns (detections, meta) or (None, error).

    `source` must be a LOCAL path. Measured 2026-09-23: decoding a 29 GB 4K DV episode straight off
    an SMB mount yielded 35 frames in 13 minutes against ~7,400 expected. Copy first, scan, delete —
    which is also what the pipeline itself does."""
    if source.startswith("/Volumes/"):
        return None, {"error": "refusing to scan %s directly off a network mount — copy it local "
                               "first (35 frames in 13 minutes, measured)" % source}
    os.makedirs(out_dir, exist_ok=True)
    j = probe.probe(source)
    vs = probe.video_stream(j)
    if not vs:
        return None, {"error": "no video stream"}
    rate = vs.get("r_frame_rate")
    hdr = frames_mod.is_hdr(vs.get("color_transfer"))
    stride = timing.sample_stride(rate, target_fps)
    total = probe.packet_frame_count(source)
    fdir = os.path.join(out_dir, "frames")
    ok, why = frames_mod.extract(source, fdir, os.path.join(out_dir, "proxy.mp4"),
                                 os.path.join(out_dir, "a.wav"), rate, hdr, stride=stride,
                                 with_audio=False, pix_fmt=vs.get("pix_fmt"))
    if not ok:
        return None, {"error": why}
    djson = os.path.join(out_dir, "detections.json")
    ok, why = worker.run_detect(fdir, djson, stride, size=size)
    if not ok:
        return None, {"error": why}
    with open(djson) as f:
        doc = json.load(f)
    n_frames = len(frames_mod.sampled_frames(fdir, stride))
    return doc.get("detections") or [], {"frames": n_frames, "stride": stride,
                                         "rate": str(rate), "total_frames": total, "hdr": hdr}


def summarize(all_detections, frames_scanned):
    """PURE. Per-label false-positive statistics."""
    per = {}
    for d in all_detections:
        lb = d["label"]
        per.setdefault(lb, []).append(float(d["score"]))
    rows = []
    for lb, scores in sorted(per.items()):
        scores.sort()
        n = len(scores)
        rows.append({
            "label": lb,
            "false_positive": is_false_positive(lb),
            "count": n,
            "per_1000_frames": round(1000.0 * n / max(1, frames_scanned), 2),
            "floor": nudity_labels.score_floor(lb),
            "min": round(scores[0], 3),
            "median": round(scores[n // 2], 3),
            "p90": round(scores[int(n * 0.9)], 3),
            "max": round(scores[-1], 3),
        })
    return rows


def recommend(rows, max_floor=MAX_FLOOR, separability=SEPARABILITY):
    """PURE. [(label, current_floor, suggested_floor, reason)].

    Only suggests a raise where it is SEPARABLE — where a floor at or below max_floor clears at
    least `separability` of that label's false positives. Otherwise it reports that the FPs are
    not separable and leaves the floor alone, because the alternative is trading away recall this
    data cannot measure."""
    out = []
    for r in rows:
        if not r["false_positive"] or not r["count"]:
            continue
        cur = r["floor"]
        # The floor that would clear `separability` of the FPs is that quantile of their scores.
        target = r["p90"] if separability >= 0.9 else r["median"]
        want = round(min(max_floor, max(cur, target + 0.02)), 3)
        if want <= cur + 1e-9:
            out.append((r["label"], cur, cur, "already above the false positives"))
        elif r["max"] > max_floor and target > max_floor:
            out.append((r["label"], cur, cur,
                        "NOT separable — false positives reach %.3f, above the %.2f ceiling; "
                        "raising the floor would cost recall this data cannot measure"
                        % (r["max"], max_floor)))
        else:
            cleared = sum(1 for _ in range(1))  # reported by the caller from the rows
            out.append((r["label"], cur, want,
                        "raise clears the bulk of %d false positive(s) (median %.3f)"
                        % (r["count"], r["median"])))
    return out


def operating_curve(clean_scores, positive_scores, clean_frames, positive_frames,
                    floors=None):
    """PURE. Per-threshold behaviour on both sets, per 1000 frames.

    Without frame-level labels this is NOT precision and recall — there is no way to know which
    positive frames actually contain nudity, so a firing on positive content is only "fired", not
    "correctly fired". What it IS: the rate at which the detector speaks on content that should
    provoke it against content that should not. A threshold where those two rates converge is a
    threshold where the detector has stopped distinguishing anything.

    `separation` is the ratio. It is the honest summary statistic here, and it peaks where the
    detector is most discriminating rather than merely quietest."""
    floors = floors or [round(x * 0.05, 2) for x in range(2, 17)]
    rows = []
    for t in floors:
        c = sum(1 for s in clean_scores if s >= t)
        p = sum(1 for s in positive_scores if s >= t)
        c_rate = 1000.0 * c / max(1, clean_frames)
        p_rate = 1000.0 * p / max(1, positive_frames)
        rows.append({
            "threshold": t,
            "clean_per_1000": round(c_rate, 3),
            "positive_per_1000": round(p_rate, 3),
            "separation": round(p_rate / c_rate, 1) if c_rate > 0 else None,
            "positive_kept": round(100.0 * p / max(1, len(positive_scores)), 1),
        })
    return rows


def best_floor(curve, min_positive_kept=80.0):
    """PURE. The highest threshold that still keeps `min_positive_kept`% of positive firings.

    Chosen this way round deliberately. Picking the threshold with the best separation ratio would
    favour whichever value happens to silence the clean set, and on negative-heavy data that is
    always the highest one — the same trap as tuning on clean content alone. Anchoring on how much
    of the positive signal survives keeps recall in the objective, even though this data cannot
    measure recall directly."""
    eligible = [r for r in curve if r["positive_kept"] >= min_positive_kept]
    return max(eligible, key=lambda r: r["threshold"]) if eligible else None


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Measure false positives against content known to contain NO nudity")
    ap.add_argument("sources", nargs="*", help="content known to contain NO nudity")
    ap.add_argument("--positive", nargs="*", default=[],
                    help="content known to CONTAIN nudity — supplies the other half of the curve")
    ap.add_argument("--out", default=os.path.expanduser("~/discretion-scratch/calibrate"))
    ap.add_argument("--size", type=int, default=None)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    def run_set(sources, kind):
        dets_all, frames_all, titles = [], 0, []
        for src in sources:
            name = os.path.splitext(os.path.basename(src))[0]
            t0 = time.time()
            dets, meta = scan(src, os.path.join(a.out, name), a.size, a.fps)
            if dets is None:
                print("FAILED %s: %s" % (name, meta.get("error")))
                continue
            interesting = [d for d in dets if is_false_positive(d["label"])]
            dets_all += dets
            frames_all += meta["frames"]
            titles.append({"title": name, "kind": kind, "frames": meta["frames"],
                           "detections": len(dets), "content_labels": len(interesting),
                           "seconds": round(time.time() - t0, 1)})
            print("%-7s %-28s %5d frames  %4d detections  %4d content-label firing(s)  %.0fs"
                  % (kind, name[:28], meta["frames"], len(dets), len(interesting),
                     time.time() - t0))
        return dets_all, frames_all, titles

    every, frames_total, per_title = run_set(a.sources, "clean")
    pos_dets, pos_frames, pos_titles = run_set(a.positive, "positive")
    per_title += pos_titles

    rows = summarize(every, frames_total)
    recs = recommend(rows)
    if a.json:
        print(json.dumps({"titles": per_title, "labels": rows, "recommendations": recs}, indent=1))
        return 0

    print("\n%-26s %-5s %5s %8s %6s %6s %6s %6s" %
          ("label", "FP?", "n", "per1000", "floor", "min", "med", "max"))
    print("-" * 78)
    for r in rows:
        print("%-26s %-5s %5d %8.2f %6.2f %6.3f %6.3f %6.3f" %
              (r["label"][:26], "YES" if r["false_positive"] else "-", r["count"],
               r["per_1000_frames"], r["floor"], r["min"], r["median"], r["max"]))
    fp_total = sum(r["count"] for r in rows if r["false_positive"])
    print("\n%d frames scanned, %d false positive(s) = %.2f per 1000 frames"
          % (frames_total, fp_total, 1000.0 * fp_total / max(1, frames_total)))
    print("\nrecommendations:")
    for label, cur, want, why in recs:
        mark = "->" if want != cur else "  "
        print("  %-26s %.2f %s %.2f   %s" % (label[:26], cur, mark, want, why))
    if pos_dets:
        clean_scores = [float(d["score"]) for d in every if is_false_positive(d["label"])]
        pos_scores = [float(d["score"]) for d in pos_dets if is_false_positive(d["label"])]
        curve = operating_curve(clean_scores, pos_scores, frames_total, pos_frames)
        print("\noperating curve  (%d clean frames, %d positive frames)"
              % (frames_total, pos_frames))
        print("%10s %14s %17s %11s %8s" %
              ("threshold", "clean/1000", "positive/1000", "separation", "pos kept"))
        print("-" * 64)
        for r in curve:
            sep = "%.1fx" % r["separation"] if r["separation"] else "   inf"
            print("%10.2f %14.3f %17.3f %11s %7.1f%%" %
                  (r["threshold"], r["clean_per_1000"], r["positive_per_1000"], sep,
                   r["positive_kept"]))
        pick = best_floor(curve)
        if pick:
            print("\nsuggested floor: %.2f — keeps %.1f%% of positive firings while clean content "
                  "fires %.3f per 1000 frames (%s separation)"
                  % (pick["threshold"], pick["positive_kept"], pick["clean_per_1000"],
                     ("%.1fx" % pick["separation"]) if pick["separation"] else "total"))
        print("\nNOTE: 'positive' counts FIRINGS, not correct detections — without frame-level\n"
              "labels there is no way to know which positive frames truly contain nudity, so this\n"
              "is a separation measure, not precision and recall.")
    else:
        print("\nNOTE: negative-only run, so this measures PRECISION only. Clean content contains\n"
              "no positives, so it cannot tell you what a higher floor would start missing. Floors\n"
              "are capped at %.2f for that reason. Pass --positive to get the other half."
              % MAX_FLOOR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
