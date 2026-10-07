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

# HOW MANY TITLES THE NUMBER HAS TO COME FROM, and this floor is the reason this module grew a
# multi-film argument. It took ONE --map and ONE --embeddings, so every AUC it ever reported was
# measured WITHIN a single title: linearhead.grouped_folds exists because "a probe can score
# near-perfectly by learning 'this is Cast Away' and have learnt nothing that transfers", and
# train_probe called the ungrouped cross_val_auc because with one film there are no groups to form.
# A head that clears 0.70 that way is a detector for one film's grade, lighting and cast, and pass1
# would then run it on every film in the library.
#
# Three, matching floors.MIN_JUDGED_TITLES, which refuses to place a nudity floor from fewer for the
# same stated reason: forty judgements from one film measure that film. It is a flag rather than a
# constant so the number is visible and arguable, exactly like --min-auc.
MIN_TITLES = 3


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


def film_rows(map_path, npz_path, concept, truth_dir, revision):
    """(indices, labels, vectors, meta). One film's labelled rows, or meta["error"] saying why not.

    Split out of main so several films can be collected and so this is testable: it is the step where a
    silent mistake is most expensive — an embedding space mismatch produces confident numbers about
    nothing, and nothing fails."""
    meta = {"map": map_path, "embeddings": npz_path, "rows": 0, "positives": 0, "negatives": 0}
    sm, why = segmap.load(map_path)
    if not sm:
        meta["error"] = "could not load %s: %s" % (map_path, why)
        return None, None, None, meta
    meta["fingerprint"] = sm.get("fingerprint")
    meta["title"] = sm.get("source_name")
    tpath = truth_mod.truth_path(truth_dir, sm["fingerprint"])
    t, twhy = truth_mod.load(tpath) if os.path.exists(tpath) else (None, "no truth file")
    if not t:
        meta["error"] = "no usable truth for %s: %s" % (sm.get("source_name"), twhy)
        return None, None, None, meta
    meta["examined_frames"] = truth_mod.examined_frames(t)
    if not os.path.exists(npz_path):
        meta["error"] = "no embeddings at %s" % npz_path
        return None, None, None, meta
    V, frames = load_embeddings(npz_path)
    side = npz_path + ".json"
    if os.path.exists(side):
        with open(side) as f:
            emeta = json.load(f)
        if int(emeta.get("revision", revision)) != int(revision):
            # A head trained in one embedding space scoring vectors from another produces confident
            # numbers about nothing, and nothing would fail.
            meta["error"] = ("%s was embedded at revision %s but --revision is %s — refusing"
                             % (npz_path, emeta.get("revision"), revision))
            return None, None, None, meta
    idx, y = concepts.training_rows(t, frames, concept)
    meta["rows"] = len(idx)
    meta["positives"] = int(sum(y))
    meta["negatives"] = len(idx) - int(sum(y))
    return idx, y, V, meta


def collect(films, concept, truth_dir, revision):
    """(X, y, groups, per_film). Every film's labelled rows, GROUPED BY FINGERPRINT.

    The group is the fingerprint rather than the filename, because a rename or a move on the NAS must
    not look like a different film — the whole segment map is keyed that way for the same reason. A
    film that contributes no rows is still reported: "this title had nothing labelled" and "this title
    was not given to me" are different facts and only one of them is worth acting on."""
    import numpy as _np
    Xs, ys, groups, per_film = [], [], [], []
    for map_path, npz_path in films:
        idx, y, V, meta = film_rows(map_path, npz_path, concept, truth_dir, revision)
        per_film.append(meta)
        if idx is None or not idx:
            continue
        Xs.append(_np.asarray(V[idx], dtype=_np.float64))
        ys.extend(list(y))
        groups.extend([meta.get("fingerprint")] * len(idx))
    if not Xs:
        return None, None, None, per_film
    return _np.concatenate(Xs, axis=0), _np.asarray(ys, dtype=_np.float64), groups, per_film


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train a concept probe from labelled frames")
    ap.add_argument("concept", choices=sorted(concepts.CONCEPTS))
    ap.add_argument("--film", nargs=2, action="append", metavar=("MAP", "EMBEDDINGS"), default=None,
                    help="repeatable: one film's segment map and its .npz. Several are needed for the "
                         "AUC to mean anything — see MIN_TITLES.")
    ap.add_argument("--map", default=None, help="the film's segment map (for its fingerprint)")
    ap.add_argument("--embeddings", default=None, help="the .npz from the embedding worker")
    ap.add_argument("--truth-dir", default=os.path.expanduser("~/.expurgate/truth"))
    ap.add_argument("--heads-dir", default=os.path.expanduser("~/.expurgate/heads"))
    ap.add_argument("--revision", type=int, default=2)
    ap.add_argument("--l2", type=float, default=linearhead.L2)
    ap.add_argument("--target-recall", type=float, default=TARGET_RECALL)
    ap.add_argument("--min-auc", type=float, default=MIN_AUC)
    ap.add_argument("--min-titles", type=int, default=MIN_TITLES)
    ap.add_argument("--hysteresis", nargs=3, type=float, default=None,
                    metavar=("SEED", "EXTEND", "WINDOW_S"),
                    help="store two-threshold span rules in the head: spans above EXTEND are kept only "
                         "within WINDOW_S seconds of a span above SEED (concepts.spans_hysteresis). "
                         "Absent, pass1 uses the single recall threshold as before.")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    films = [tuple(f) for f in (a.film or [])]
    if a.map and a.embeddings:
        films.append((a.map, a.embeddings))
    if not films:
        print("give at least one --film MAP EMBEDDINGS (or --map with --embeddings)")
        return 2

    X, y, groups, per_film = collect(films, a.concept, a.truth_dir, a.revision)
    for m in per_film:
        if m.get("error"):
            print(m["error"])
    if X is None:
        print("no labelled rows for %s in any film given — judge some frames first" % a.concept)
        return 1
    pos = int(y.sum())
    titles = sorted({g for g in groups if g})

    report = {"concept": a.concept, "rows": int(len(y)), "positives": pos,
              "negatives": int(len(y)) - pos, "revision": a.revision,
              "titles": len(titles), "per_film": per_film,
              "examined_frames": sum(int(m.get("examined_frames") or 0) for m in per_film)}

    if pos < MIN_POSITIVES:
        report["verdict"] = ("only %d positive row(s); %d is the floor for a number worth "
                             "believing" % (pos, MIN_POSITIVES))
        print(json.dumps(report, indent=1) if a.json else
              "%s: %s" % (a.concept, report["verdict"]))
        return 1

    # GROUPED WHEN THERE IS ANYTHING TO GROUP. Holding out whole titles is the only split that answers
    # the question being asked, and the ungrouped number is kept only for the one-film case, where it
    # is labelled as what it is rather than reported as an AUC.
    if len(titles) > 1:
        mean_auc, per_fold, held = linearhead.grouped_cross_val_auc(X, y, groups, l2=a.l2)
        report["grouped"] = True
        report["held_out"] = held
    else:
        mean_auc, per_fold = linearhead.cross_val_auc(X, y, l2=a.l2)
        report["grouped"] = False
        report["held_out"] = None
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

    if len(titles) < a.min_titles:
        # REFUSED, and the reason is not the AUC. A number measured inside one title says nothing about
        # a film the probe has not seen, and pass1 would run this head on every film in the library.
        # The escape is visible (--min-titles) rather than absent, like every other floor here.
        report["verdict"] = ("%d title(s) of labelled frames; %d is the floor, because an AUC measured "
                             "within one title measures that title's grade, lighting and cast. Judge "
                             "frames in %d more and run this again. NOT SAVED."
                             % (len(titles), a.min_titles, a.min_titles - len(titles)))
        ok = False
    elif mean_auc is None:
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
        if a.hysteresis:
            seed, extend, window_s = a.hysteresis
            head["hysteresis"] = {"seed": seed, "extend": extend, "window_s": window_s}
            report["hysteresis"] = head["hysteresis"]
        path = concepts.head_path(a.heads_dir, a.concept, a.revision)
        linearhead.save(head, path)
        report["saved"] = path
        report["verdict"] = "cross-validated AUC %.3f clears the %.2f floor" % (mean_auc, a.min_auc)
        ok = True

    if a.json:
        print(json.dumps(report, indent=1))
    else:
        print("%s: %d row(s), %d positive, %d negative, over %d title(s)"
              % (a.concept, report["rows"], report["positives"], report["negatives"],
                 report["titles"]))
        for m in per_film:
            if not m.get("error"):
                print("  %-28s %4d row(s), %3d positive" % ((m.get("title") or "?")[:28],
                                                            m.get("rows", 0), m.get("positives", 0)))
        print("  cross-validated AUC %s  (folds %s)%s"
              % (report["cv_auc"], report["cv_folds"],
                 "" if report.get("grouped") else
                 "  — UNGROUPED: one title, so this measures that title and not the concept"))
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
