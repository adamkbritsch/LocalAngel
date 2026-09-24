"""Train a veto over NudeNet's detections: is this flagged frame actually nudity, or is it swimwear?

WHY THIS EXISTS, measured rather than supposed. Calibration across six clean titles and three
known-positive ones showed the detector firing FEMALE_BREAST_EXPOSED 43 times on a beach comedy and
38 times on a castaway film, while a known-positive episode fired 16 times and a known-positive film
24. A beach comedy produces more nudity detections than two of three films that actually contain
nudity. Raising the per-class floor cannot fix that — the scores overlap — so the discrimination has
to come from somewhere the detector is not looking.

THE ARCHITECTURE IS THE ONE PHASE 5 ALREADY BUILT. A frozen embedder (Apple's Vision feature print,
768 dimensions, already installed, 144 images/second) plus a linear head trained on frames from this
library. Here the head's job is narrower and easier than the violence probes': it does not have to
find anything, only to sort frames the detector has ALREADY flagged into "clothed" and "not".

TWO HONESTY CONSTRAINTS, both of which make the reported number smaller than a careless version
would produce.

  1. VALIDATION HOLDS OUT WHOLE TITLES. A random frame split puts frames of the same film on both
     sides, so a probe scores near-perfectly by learning "this is Cast Away" and has learnt nothing
     that transfers. linearhead.grouped_cross_val_auc is used for exactly this, and the folds it held
     out are printed so a reader can see which films the number was measured against.
  2. THE POSITIVE LABELS ARE NOISY AND THE NEGATIVE ONES ARE NOT. A clean title contains no nudity,
     so every firing in one is certainly a false positive. A positive title contains nudity
     somewhere, so a firing in one is only PROBABLY true — most of a film with nudity in it does not
     contain nudity. The measured AUC is therefore a LOWER bound: noise in the positive class can
     only depress it. That asymmetry is worth stating plainly because it cuts the right way.

The output that matters is not the AUC. It is the trade table: at each candidate veto threshold, how
many certain false positives disappear and how many probable true firings are lost with them.
"""

from __future__ import print_function

import argparse
import json
import os
import sys

import numpy as np

import calibrate
import concepts
import linearhead
import nudity_labels

MIN_PER_SIDE = 40
MIN_TITLES_PER_SIDE = 2


def rows_for(root, label, floor=None):
    """(X, y, groups, frames) — embedded frames on which `label` fired, labelled by TITLE KIND.

    y = 0 for a firing in a clean title (a CERTAIN false positive), 1 for one in a positive title (a
    probable true positive). Frames the detector never flagged are not here at all: the veto only
    ever sees what it would be vetoing."""
    floor = nudity_labels.score_floor(label) if floor is None else floor
    X, y, groups, frames = [], [], [], []
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        dj, npz = os.path.join(d, "detections.json"), os.path.join(d, "embeddings.npz")
        if not (os.path.exists(dj) and os.path.exists(npz)):
            continue
        kind = 1.0 if name.startswith(("pos_", "positive_")) else 0.0
        with open(dj) as f:
            dets = json.load(f).get("detections") or []
        hit = {int(dd["frame"]) for dd in dets
               if dd["label"] == label and float(dd["score"]) >= floor}
        if not hit:
            continue
        z = np.load(npz, allow_pickle=True)
        V, names = z["vectors"], [str(n) for n in z["names"]]
        for i, n in enumerate(names):
            stem = os.path.splitext(n)[0]
            if not stem.lstrip("-").isdigit():
                continue
            fr = int(stem)
            if fr in hit:
                X.append(V[i])
                y.append(kind)
                groups.append(name)
                frames.append(fr)
    if not X:
        return None, None, None, None
    return np.vstack(X).astype(np.float64), np.array(y), groups, frames


def trade_table(scores, y, groups):
    """PURE. What each candidate veto threshold would cost and save, on OUT-OF-FOLD scores.

    Out-of-fold is not a refinement, it is the difference between a table and an advertisement. A head
    fitted on all the data separates it perfectly — 768 features against a few hundred rows will — so
    an in-sample table reports that the veto costs nothing, which is exactly the claim a reader most
    wants to be true and least ought to believe.

    Reported as counts AND as the share of each side, because the counts depend on how much of each
    kind of film happened to be scanned while the shares do not. Rows with no out-of-fold score (their
    fold could not be trained) are excluded and counted separately."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    keep = ~np.isnan(s)
    s, y = s[keep], y[keep]
    fp_total = float((y == 0).sum())
    tp_total = float((y == 1).sum())
    rows = []
    for thr in [round(x, 2) for x in np.arange(0.05, 1.0, 0.05)]:
        vetoed = s < thr
        fp_killed = float((vetoed & (y == 0)).sum())
        tp_lost = float((vetoed & (y == 1)).sum())
        rows.append({"threshold": thr,
                     "false_positives_removed": int(fp_killed),
                     "false_positives_removed_pct": round(100.0 * fp_killed / fp_total, 1)
                     if fp_total else None,
                     "true_firings_lost": int(tp_lost),
                     "true_firings_lost_pct": round(100.0 * tp_lost / tp_total, 1)
                     if tp_total else None})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train a veto over one detector label")
    ap.add_argument("label", help="the NudeNet label to learn a veto for")
    ap.add_argument("--scans", required=True, help="directory of cached scan dirs")
    ap.add_argument("--heads-dir", default=os.path.expanduser("~/.discretion/heads"))
    ap.add_argument("--revision", type=int, default=2)
    ap.add_argument("--l2", type=float, default=linearhead.L2)
    ap.add_argument("--min-auc", type=float, default=0.70)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    X, y, groups, _frames = rows_for(a.scans, a.label)
    if X is None:
        print("no flagged frames for %s in %s" % (a.label, a.scans))
        return 1
    clean_titles = sorted({g for g, v in zip(groups, y) if v == 0})
    pos_titles = sorted({g for g, v in zip(groups, y) if v == 1})
    report = {"label": a.label, "rows": int(len(y)),
              "certain_false_positives": int((y == 0).sum()),
              "probable_true_positives": int((y == 1).sum()),
              "clean_titles": clean_titles, "positive_titles": pos_titles}

    if (y == 0).sum() < MIN_PER_SIDE or (y == 1).sum() < MIN_PER_SIDE:
        report["verdict"] = ("need at least %d flagged frames per side; have %d clean and %d positive"
                             % (MIN_PER_SIDE, int((y == 0).sum()), int((y == 1).sum())))
        print(json.dumps(report, indent=1) if a.json else report["verdict"])
        return 1
    if len(clean_titles) < MIN_TITLES_PER_SIDE or len(pos_titles) < MIN_TITLES_PER_SIDE:
        # With one title per side, a held-out fold is one film against one film and the probe can
        # pass by recognising either.
        report["verdict"] = ("need at least %d titles per side for a grouped split to mean anything; "
                             "have %d clean and %d positive"
                             % (MIN_TITLES_PER_SIDE, len(clean_titles), len(pos_titles)))
        print(json.dumps(report, indent=1) if a.json else report["verdict"])
        return 1

    k = min(5, len(set(groups)))
    mean_auc, per_fold, held = linearhead.grouped_cross_val_auc(X, y, groups, k=k, l2=a.l2)
    head = linearhead.fit(X, y, l2=a.l2)
    in_sample = linearhead.score(head, X)
    oof = linearhead.out_of_fold_scores(X, y, groups, k=k, l2=a.l2)
    scored = int((~np.isnan(oof)).sum())
    report.update({"grouped_cv_auc": None if mean_auc is None else round(mean_auc, 4),
                   "folds": [{"held_out": h, "auc": None if v is None else round(v, 4)}
                             for h, v in zip(held, per_fold)],
                   "in_sample_auc": round(linearhead.auc(in_sample, y) or 0.0, 4),
                   "rows_with_an_out_of_fold_score": scored,
                   "rows_without_one": int(len(y) - scored),
                   "trade": trade_table(oof, y, groups)})

    if mean_auc is None:
        report["verdict"] = "grouped cross-validation could not be computed (a fold had one class)"
        ok = False
    elif mean_auc < a.min_auc:
        report["verdict"] = ("grouped AUC %.3f is below the %.2f floor — this veto does not transfer "
                             "to a film it has not seen. NOT SAVED." % (mean_auc, a.min_auc))
        ok = False
    else:
        head.update({"kind": "veto", "label": a.label, "revision": a.revision,
                     "grouped_cv_auc": round(mean_auc, 4),
                     "trained_on": {"clean": clean_titles, "positive": pos_titles}})
        path = os.path.join(a.heads_dir, "veto.%s.r%d.json" % (a.label, a.revision))
        linearhead.save(head, path)
        report["saved"] = path
        report["verdict"] = "grouped AUC %.3f clears the %.2f floor" % (mean_auc, a.min_auc)
        ok = True

    if a.json:
        print(json.dumps(report, indent=1))
    else:
        print("%s: %d flagged frame(s) — %d certain false positive(s) across %d clean title(s), "
              "%d probable true positive(s) across %d positive title(s)"
              % (a.label, report["rows"], report["certain_false_positives"], len(clean_titles),
                 report["probable_true_positives"], len(pos_titles)))
        print("  in-sample AUC %.3f | GROUPED (whole titles held out) AUC %s"
              % (report["in_sample_auc"], report["grouped_cv_auc"]))
        for f in report["folds"]:
            print("    fold held out %-42s auc %s" % (",".join(f["held_out"])[:42], f["auc"]))
        print("  the trade, at each candidate veto threshold — OUT OF FOLD, so every row was")
        print("  scored by a head that had never seen its film (%d of %d rows scored):"
              % (report["rows_with_an_out_of_fold_score"], report["rows"]))
        print("    %-10s %-26s %s" % ("threshold", "certain FPs removed", "probable true lost"))
        for r in report["trade"]:
            if r["false_positives_removed"] or r["true_firings_lost"]:
                print("    %-10.2f %6d (%5.1f%%)            %6d (%5.1f%%)"
                      % (r["threshold"], r["false_positives_removed"],
                         r["false_positives_removed_pct"] or 0,
                         r["true_firings_lost"], r["true_firings_lost_pct"] or 0))
        print("  %s" % report["verdict"])
        print("  NOTE: the negative side is CERTAIN (a clean title contains no nudity) and the")
        print("        positive side is NOISY (most of a film with nudity in it does not contain")
        print("        nudity), so this AUC is a LOWER bound.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
