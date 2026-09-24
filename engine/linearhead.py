"""A linear probe over frozen image embeddings: the decision rule for violence and sexual content.

WHY A PROBE AND NOT A PROMPT. The spec's plan was to score frames against a text prompt set. On the
published evidence that is the wrong tool: zero-shot CLIP scores 53.16 AUC on UCF-Crime against a
50.00 chance line, and 17.83 AP on XD-Violence. Worse, it is unstable — the same method swings from
F=0.243 to F=0.837 on one dataset purely by swapping ViT-B/32 for ViT-B/16 — so a reworded prompt or
a different backbone would silently change which scenes get flagged. Published precedent for the
replacement (Q16) reached 0.97 F1 from roughly sixty labelled images.

So: a frozen embedder produces a vector per frame, and a small logistic-regression head per concept
is trained on frames Adam labelled from his own library. Phase 4's ground truth IS that training set,
which is the point of building the harness first — one piece of his effort feeds both.

THE EMBEDDER IS APPLE'S, and that is a measured choice rather than a compromise.
VNGenerateImageFeaturePrintRequest, revision 2, gives a 768-dimensional L2-normalised descriptor,
runs on the Neural Engine, is already installed via pyobjc, has no licence question, and needs
nothing downloaded. Measured on this machine 2026-09-23: 144.4 images/second, so a 115-minute film
at 2 fps embeds in 1.6 minutes — against 30.7 img/s for siglip2-base-224 and 2.45 for so400m, and
against ~2.5 GB of torch and transformers that would have to be fetched first.

What it costs: no text tower, so there is no zero-shot prompt ranking to choose which frames to label
first. That is a smaller loss than it sounds, because prompts were never going to be the decision
rule anyway — and the replacement is better: once any probe exists, rank by its UNCERTAINTY, which
is ordinary active learning and puts the most informative frames in front of Adam rather than the
ones a sentence happened to match.

Everything here is DETERMINISTIC. No RNG, zero initialisation, fixed iteration count, folds taken by
index rather than by shuffle. A probe that retrains to a different answer on the same data cannot be
compared against yesterday's measurement, and comparing against yesterday's measurement is the
entire purpose of Phase 4.
"""

import json
import os

try:
    import numpy as np
except ImportError:                                  # pragma: no cover - engine tests need numpy
    np = None

# Defaults chosen for the regime this actually runs in: a few hundred labelled frames against 768
# unit-norm features, where the only real risk is overfitting.
L2 = 1.0
ITERS = 400
# No default step size. The caller does not get to pick one, because the safe step is a property of
# the data (see `fit`) and a hand-picked value is either slower than it needs to be or divergent.
LR = None
FOLDS = 5


def sigmoid(z):
    """PURE. Numerically stable logistic."""
    out = np.empty_like(z, dtype=np.float64)
    pos = z >= 0
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    ez = np.exp(z[~pos])
    out[~pos] = ez / (1.0 + ez)
    return out


def fit(X, y, l2=L2, iters=ITERS, lr=LR):
    """PURE (deterministic). Train a logistic head. Returns {"w": [...], "b": float, ...}.

    Full-batch gradient descent from zeros. Gradient descent rather than a solver because the inputs
    are unit-norm — the problem is already well-scaled — and because a fixed iteration count from a
    fixed start is reproducible in a way that an iterative solver's convergence criterion is not.

    The intercept is NOT regularised. With a handful of positives against many negatives the prior
    lives almost entirely in the intercept, and shrinking it toward zero would quietly assume the
    classes are balanced."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    n, d = X.shape
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    # The step comes from the problem, not from the caller. The logistic loss has
    # Hessian at most 0.25 * XtX/n + (l2/n) I, and with unit-norm rows the spectral norm of XtX/n is
    # at most 1 — so any step up to 1/(0.25 + l2/n) is guaranteed non-divergent. Without this, an
    # l2 of 1e6 at the default lr produced nan weights and scored an entire film against them
    # (caught by its own test 2026-09-23).
    safe = 1.0 / (0.25 + float(l2) / max(1, n))
    step = safe if lr is None else min(float(lr), safe)
    for _ in range(int(iters)):
        p = sigmoid(X @ w + b)
        err = p - y
        gw = X.T @ err / n + l2 * w / n
        gb = float(err.mean())
        w -= step * gw
        b -= step * gb
    if not (np.all(np.isfinite(w)) and np.isfinite(b)):
        # Belt and braces. A head with a non-finite weight scores every frame as nan, which compares
        # false against every threshold — a detector that silently finds nothing.
        return {"w": [0.0] * int(d), "b": 0.0, "dim": int(d), "n": int(n),
                "positives": int(y.sum()), "l2": float(l2), "iters": int(iters),
                "loss": None, "diverged": True}
    p = sigmoid(X @ w + b)
    eps = 1e-12
    loss = float(-(y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps)).mean())
    return {"w": [float(v) for v in w], "b": float(b), "dim": int(d),
            "n": int(n), "positives": int(y.sum()), "l2": float(l2),
            "iters": int(iters), "step": float(step), "loss": round(loss, 6),
            "diverged": False}


def score(head, X):
    """PURE. Probability per row."""
    w = np.asarray(head["w"], dtype=np.float64)
    X = np.asarray(X, dtype=np.float64)
    return sigmoid(X @ w + float(head["b"]))


def auc(scores, y):
    """PURE. Rank-based ROC AUC, ties averaged. None when one class is absent.

    None rather than 0.5: "there were no positives" and "the probe is at chance" are different facts,
    and a harness that reports the second when it means the first is lying about having measured."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    pos, neg = float(y.sum()), float((1 - y).sum())
    if pos == 0 or neg == 0:
        return None
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s), dtype=np.float64)
    ranks[order] = np.arange(1, len(s) + 1, dtype=np.float64)
    # average ranks within tied groups, or every constant-score probe scores 1.0
    sorted_s = s[order]
    i = 0
    while i < len(sorted_s):
        j = i
        while j + 1 < len(sorted_s) and sorted_s[j + 1] == sorted_s[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = ranks[order[i:j + 1]].mean()
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2.0) / (pos * neg))


def folds(n, k=FOLDS):
    """PURE. k index folds, taken by position rather than by shuffle.

    Deterministic on purpose. A shuffled split makes every re-run a slightly different measurement,
    and the whole point of the harness is that two runs are comparable."""
    return [[i for i in range(n) if i % k == f] for f in range(int(k))]


def grouped_folds(groups, k=FOLDS):
    """PURE. k folds that never split a GROUP across train and test.

    THIS IS THE DIFFERENCE BETWEEN A MEASUREMENT AND A FLATTERING NUMBER, and it is the single most
    important line in this file. When the groups are films and the rows are frames, a random frame
    split puts frames from the same film on both sides — so a probe can score near-perfectly by
    learning "this is Cast Away" and have learnt nothing that transfers to a film it has not seen.
    Holding out whole films is the only split that answers the question actually being asked.

    Groups are assigned to folds by their first appearance, round-robin, which is deterministic — the
    same data yields the same folds on every run, so two measurements are comparable."""
    order, seen = [], set()
    for g in groups:
        if g not in seen:
            seen.add(g)
            order.append(g)
    assign = {g: i % int(k) for i, g in enumerate(order)}
    out = [[] for _ in range(int(k))]
    for i, g in enumerate(groups):
        out[assign[g]].append(i)
    return out


def stratified_grouped_folds(groups, y, k=FOLDS):
    """PURE. Grouped folds that also put at least one group of EACH CLASS in every fold where possible.

    Plain round-robin over groups is not enough, and the first real run showed why: with seven clean
    titles and three positive ones, three of four folds held out clean titles only, their test side had
    a single class, AUC is undefined there, and the reported number came from ONE fold while looking
    like it came from four.

    Each class's groups are dealt round-robin SEPARATELY, so fold i gets the i-th clean title and the
    i-th positive title. Deterministic, like every other split here. A group whose rows carry both
    labels is assigned by its majority, because it has to go somewhere and the majority is the least
    surprising choice."""
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    order, seen = [], set()
    for g in groups:
        if g not in seen:
            seen.add(g)
            order.append(g)
    # each group's own class, by majority of its rows
    cls = {}
    for g in order:
        vals = [y[i] for i, gg in enumerate(groups) if gg == g]
        cls[g] = 1.0 if sum(vals) * 2 > len(vals) else 0.0
    assign = {}
    for want in (0.0, 1.0):
        members = [g for g in order if cls[g] == want]
        for i, g in enumerate(members):
            assign[g] = i % int(k)
    out = [[] for _ in range(int(k))]
    for i, g in enumerate(groups):
        out[assign[g]].append(i)
    return out


def grouped_cross_val_auc(X, y, groups, k=FOLDS, l2=L2, iters=ITERS, lr=LR):
    """PURE (deterministic). (mean_auc, per_fold, held_out) with whole groups held out.

    `held_out` names the groups in each fold, because a reader has to be able to see WHICH films the
    number was measured against — an AUC from a fold that happened to hold out only clean titles is
    not the same claim as one from a mixed fold."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    # Stratified, so a fold's test side is not accidentally single-class — which made three of
    # four folds unusable on the first real run and left one fold's number looking like four's.
    folds_ = stratified_grouped_folds(groups, y, k)
    per, held = [], []
    for test in folds_:
        names = sorted({groups[i] for i in test})
        held.append(names)
        train = [i for i in range(len(y)) if i not in set(test)]
        if not train or not test or len(set(y[train].tolist())) < 2 \
                or len(set(y[test].tolist())) < 2:
            per.append(None)
            continue
        h = fit(X[train], y[train], l2, iters, lr)
        per.append(auc(score(h, X[test]), y[test]))
    good = [a for a in per if a is not None]
    return (float(sum(good) / len(good)) if good else None), per, held


def cross_val_auc(X, y, k=FOLDS, l2=L2, iters=ITERS, lr=LR):
    """PURE (deterministic). (mean_auc, per_fold). None where a fold has one class only."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    per = []
    for test in folds(len(y), k):
        train = [i for i in range(len(y)) if i not in set(test)]
        if not train or not test:
            per.append(None)
            continue
        if len(set(y[train].tolist())) < 2:
            per.append(None)
            continue
        h = fit(X[train], y[train], l2, iters, lr)
        per.append(auc(score(h, X[test]), y[test]))
    good = [a for a in per if a is not None]
    return (float(sum(good) / len(good)) if good else None), per


def out_of_fold_scores(X, y, groups, k=FOLDS, l2=L2, iters=ITERS, lr=LR):
    """PURE (deterministic). A score for every row, produced by a head that never saw that row's GROUP.

    This is what an operating table has to be built from. A head fitted on all the data separates it
    perfectly — 768 features against a few hundred rows will — so an in-sample trade table reports
    that a veto costs nothing, which is exactly the claim a reader most wants to be true and least
    ought to believe. Rows whose fold could not be trained (a single-class training side) come back as
    nan and the caller must drop them rather than score them."""
    X = np.asarray(X, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    out = np.full(len(y), np.nan, dtype=np.float64)
    for test in stratified_grouped_folds(groups, y, k):
        if not test:
            continue
        train = [i for i in range(len(y)) if i not in set(test)]
        if not train or len(set(y[train].tolist())) < 2:
            continue
        h = fit(X[train], y[train], l2, iters, lr)
        out[test] = score(h, X[test])
    return out


def threshold_for_recall(scores, y, target_recall=0.90):
    """PURE. The highest threshold that still catches `target_recall` of the positives.

    Highest, not lowest: among the thresholds that meet the recall requirement, the one that admits
    the fewest negatives is the one to ship. Recall is the constraint and precision is what gets
    optimised under it, which is the same asymmetry the per-class floors were set by — a false
    positive costs a keystroke, a miss costs the point of the tool."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    pos = s[y == 1]
    if len(pos) == 0:
        return None
    need = int(np.ceil(target_recall * len(pos)))
    need = max(1, min(need, len(pos)))
    # the need-th highest positive score
    return float(np.sort(pos)[::-1][need - 1])


def precision_at(scores, y, threshold):
    """PURE. (precision, recall, kept) at a threshold."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64).reshape(-1)
    kept = s >= threshold
    tp = float((kept & (y == 1)).sum())
    fp = float((kept & (y == 0)).sum())
    pos = float((y == 1).sum())
    return ((tp / (tp + fp)) if (tp + fp) else None,
            (tp / pos) if pos else None,
            int(kept.sum()))


def save(head, path):
    """Atomic. A half-written head would score a whole film against nonsense."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(head, f)
    os.replace(tmp, path)
    return path


def load(path):
    """(head, reason). None on anything that is not a usable head."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable: %s" % e
    if not isinstance(doc, dict) or "w" not in doc or "b" not in doc:
        return None, "not a probe head"
    if not doc["w"]:
        return None, "head has no weights"
    return doc, "loaded"
