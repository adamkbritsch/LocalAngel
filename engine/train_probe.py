"""Train one concept's probe head from hand-labelled frames, and report whether it is worth using.

The report is the point. A probe that scores at chance has to say so, loudly, because the whole
reason this architecture replaced zero-shot prompting is that prompting scored 53.16 AUC against a
50.00 chance line while looking like it worked. So the exit status is non-zero when the measured
cross-validated AUC does not clear a floor, and the floor is stated rather than implied.
"""

from __future__ import print_function

import argparse
import json
import os
import sys

import numpy as np

import concepts
import linearhead
import segmap
import truth as truth_mod

# Below this, the probe is not distinguishing anything and shipping it would be worse than shipping
# nothing: it would fill the review queue with noise that Adam has to dismiss, which is the exact
# failure mode that makes a filter feel broken.
MIN_AUC = 0.70
TARGET_RECALL = 0.90
MIN_POSITIVES = 20


def load_embeddings(path):
    """(matrix, frame_numbers) — rows paired with the SOURCE frame each came from.

    The pairing is by ordinal against the sampled filenames, the same authoritative rule the
    detector uses: the extracted names are k*stride and the embedder preserved sorted order."""
    d = np.load(path, allow_pickle=True)
    V = d["vectors"]
    names = [str(n) for n in d["names"]]
    frames = []
    for n in names:
        stem = os.path.splitext(n)[0]
        frames.append(int(stem) if stem.lstrip("-").isdigit() else -1)
    return V, frames


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train a concept probe from labelled frames")
    ap.add_argument("concept", choices=sorted(concepts.CONCEPTS))
    ap.add_argument("--map", required=True, help="the film's segment map (for its fingerprint)")
    ap.add_argument("--embeddings", required=True, help="the .npz from the embedding worker")
    ap.add_argument("--truth-dir", default=os.path.expanduser("~/.discretion/truth"))
    ap.add_argument("--heads-dir", default=os.path.expanduser("~/.discretion/heads"))
    ap.add_argument("--revision", type=int, default=2)
    ap.add_argument("--l2", type=float, default=linearhead.L2)
    ap.add_argument("--target-recall", type=float, default=TARGET_RECALL)
    ap.add_argument("--min-auc", type=float, default=MIN_AUC)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    sm, why = segmap.load(a.map)
    if not sm:
        print("could not load %s: %s" % (a.map, why))
        return 1
    tpath = truth_mod.truth_path(a.truth_dir, sm["fingerprint"])
    t, twhy = truth_mod.load(tpath) if os.path.exists(tpath) else (None, "no truth file")
    if not t:
        print("no usable truth for %s: %s" % (sm.get("source_name"), twhy))
        return 1

    V, frames = load_embeddings(a.embeddings)
    meta_path = a.embeddings + ".json"
    if os.path.exists(meta_path):
        with open(meta_path) as f:
            emeta = json.load(f)
        if int(emeta.get("revision", a.revision)) != a.revision:
            # A head trained in one embedding space scoring vectors from another produces confident
            # numbers about nothing, and nothing would fail.
            print("embeddings were made at revision %s but --revision is %d — refusing"
                  % (emeta.get("revision"), a.revision))
            return 1

    idx, y = concepts.training_rows(t, frames, a.concept)
    if not idx:
        print("no labelled rows for %s — tag some frames first" % a.concept)
        return 1
    X = np.asarray(V[idx], dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    pos = int(y.sum())

    report = {"concept": a.concept, "rows": len(idx), "positives": pos,
              "negatives": len(idx) - pos, "revision": a.revision,
              "examined_frames": truth_mod.examined_frames(t)}

    if pos < MIN_POSITIVES:
        report["verdict"] = ("only %d positive row(s); %d is the floor for a number worth "
                             "believing" % (pos, MIN_POSITIVES))
        print(json.dumps(report, indent=1) if a.json else
              "%s: %s" % (a.concept, report["verdict"]))
        return 1

    mean_auc, per_fold = linearhead.cross_val_auc(X, y, l2=a.l2)
    head = linearhead.fit(X, y, l2=a.l2)
    scores = linearhead.score(head, X)
    thr = linearhead.threshold_for_recall(scores, y, a.target_recall)
    prec, rec, kept = linearhead.precision_at(scores, y, thr) if thr is not None else (None, None, 0)

    report.update({"cv_auc": None if mean_auc is None else round(mean_auc, 4),
                   "cv_folds": [None if v is None else round(v, 4) for v in per_fold],
                   "train_loss": head.get("loss"),
                   "threshold": None if thr is None else round(thr, 4),
                   "precision_at_threshold": None if prec is None else round(prec, 3),
                   "recall_at_threshold": None if rec is None else round(rec, 3),
                   "frames_kept": kept})

    if mean_auc is None:
        report["verdict"] = "cross-validation could not be computed (a fold had one class only)"
        ok = False
    elif mean_auc < a.min_auc:
        # Said in these words on purpose: this is the failure that zero-shot prompting hid.
        report["verdict"] = ("cross-validated AUC %.3f is below the %.2f floor — this probe is not "
                             "distinguishing anything, and shipping it would fill the review queue "
                             "with noise. NOT SAVED." % (mean_auc, a.min_auc))
        ok = False
    else:
        head["concept"] = a.concept
        head["revision"] = a.revision
        head["threshold"] = thr
        head["cv_auc"] = round(mean_auc, 4)
        head["target_recall"] = a.target_recall
        path = concepts.head_path(a.heads_dir, a.concept, a.revision)
        linearhead.save(head, path)
        report["saved"] = path
        report["verdict"] = "cross-validated AUC %.3f clears the %.2f floor" % (mean_auc, a.min_auc)
        ok = True

    if a.json:
        print(json.dumps(report, indent=1))
    else:
        print("%s: %d row(s), %d positive, %d negative" % (a.concept, report["rows"],
                                                           report["positives"],
                                                           report["negatives"]))
        print("  cross-validated AUC %s  (folds %s)" % (report["cv_auc"], report["cv_folds"]))
        if report.get("threshold") is not None:
            print("  threshold %.4f keeps recall %.2f at precision %s (%d row(s) above)"
                  % (report["threshold"], report["recall_at_threshold"],
                     report["precision_at_threshold"], report["frames_kept"]))
        print("  %s" % report["verdict"])
        if report.get("saved"):
            print("  saved %s" % report["saved"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
