"""Per-label floors chosen against a measured false-positive budget.

WHAT THE LIBRARY SWEEP CHANGES. Until now the only available statistic was a RATIO — the rate a
label fires on positive content over the rate it fires on clean content — because the clean set was
a dozen hand-picked titles and a dozen titles cannot measure a base rate. A ratio tells you which
of two thresholds discriminates better; it cannot tell you whether EITHER is shippable. With 319
certain-negative films the rate on clean content is a real measurement, so the question becomes the
one that was always the right one: how often does this label put a black box over nothing?

SO THE FLOOR IS CHOSEN AGAINST A BUDGET, and the budget is stated in something a person can hold:
at most one false box per N minutes of clean film. `minutes_per_false_box` does that conversion,
and it needs the SAMPLING rate, not the frame rate — a detection is per SAMPLED frame, and at 2 fps
a rate of 1.0 per 1000 sampled frames is one false box per ~8 minutes, not per 40 seconds.

AND THE FLOOR IS THE LOWEST ONE THAT MEETS THE BUDGET, not the highest. Once the budget is met,
every further increase buys nothing measurable and costs recall — and recall is the metric the plan
named as the headline. `calibrate.best_floor` takes the highest threshold that keeps enough positive
signal, which was the right answer when only a ratio existed (the ratio always improves as the
clean set goes quiet, so it had to be anchored from the other end). Given a real base rate, anchor
on the base rate.

THE THIRD VERDICT IS THE POINT OF THE WHOLE EXERCISE. A label that fires MORE on clean content than
on positive content at every threshold is not a label with a badly-chosen floor; it is a label that
has learned something other than what its name says. MALE_GENITALIA_EXPOSED measured 1.3 firings per
1000 clean frames against 0.3 on positive content — 0.4x, four times more on content certified to
contain no nudity — because loincloths, swim shorts and wrestling singlets look like what it was
trained to find. No threshold repairs that: raising the floor silences the false positives and the
true ones together, and shipping it at a floor that merely makes it quiet is worse than shipping it
off, because a quiet label still occasionally covers a child's face in a G-rated film and nobody can
tell why. `solve_label` returns "off" for it, and "off" means the label contributes nothing at all.

"review" is the middle verdict, and it exists so that a label with real signal and an unaffordable
false-positive rate is not thrown away. It still raises a moment; the moment just cannot be
auto-approved. That is exactly the disposition the plan already gives violence."""

# THE BUDGET IS REVIEW LOAD, NOT SHIPPED MASKS, and getting that wrong made this module give the
# wrong answer the first time it was run on real data. Nothing in this pipeline masks unasked: every
# moment becomes a card and a person confirms it. So a false positive does not cost a wrong black
# box, it costs two seconds of attention, while a false NEGATIVE costs a missed region that never
# becomes a card at all and that no amount of reviewing can recover. The plan says so directly —
# over-coverage is the default posture, a box slightly too large is acceptable and a box that misses
# is a failure — so the budget must be set by how many spurious cards a person will tolerate, and
# recall must dominate.
#
# DERIVATION of the default. About 15 false cards in a 115-minute film is tolerable when each takes a
# couple of seconds to reject. Sampling at 2 fps that film is ~13,800 frames, and a card groups
# several consecutive flagged frames, so 15 cards is roughly 40 flagged frames, which is ~3 per 1000.
# At 0.5 per 1000 — the value this module shipped with first — FEMALE_BREAST_EXPOSED was refused at
# 0.583 despite separating 10.5x with 34 hand-confirmed true positives behind it. Refusing the best
# label in the set is how you can tell a budget was chosen for tidiness rather than from the cost of
# being wrong.
DEFAULT_BUDGET_PER_1000 = 3.0
MIN_POSITIVE_KEPT = 70.0
MAX_FLOOR = 0.60
MIN_SEPARATION = 1.5


def minutes_per_false_box(rate_per_1000, sample_fps=2.0):
    """PURE. A clean-set firing rate restated as "one false box per N minutes of film".

    The rate is per SAMPLED frame. Dividing by the video frame rate instead of the sampling rate
    understates the interval by ~12x at 2 fps against 24000/1001, which would make every label look
    twelve times worse than it is."""
    r = float(rate_per_1000 or 0.0)
    if r <= 0:
        return None
    frames_between = 1000.0 / r
    return round(frames_between / (float(sample_fps) * 60.0), 1)


def row_separation(row):
    """PURE. positive rate / clean rate at one threshold, or None when the clean rate is 0.

    None means "fired on positive content and never on clean", which is the strongest separation
    there is and must not be read as missing data."""
    p = float((row or {}).get("positive_per_1000") or 0.0)
    c = float((row or {}).get("clean_per_1000") or 0.0)
    if c <= 0.0:
        return None if p > 0.0 else 0.0
    return p / c


def budget_floor(curve, budget_per_1000=DEFAULT_BUDGET_PER_1000, max_floor=MAX_FLOOR,
                 min_separation=MIN_SEPARATION):
    """PURE. The LOWEST row that is BOTH within budget AND actually discriminating there.

    Lowest, because once both conditions are met a higher floor buys nothing measurable and costs
    recall. None if no threshold at or below `max_floor` satisfies both.

    REQUIRING SEPARATION AT THE CHOSEN ROW, not merely somewhere on the curve, is the correction for
    a measured failure. FEMALE_GENITALIA_EXPOSED came back as a shipping label at floor 0.20, where
    it fired 0.379 times per 1000 frames on positive content against 0.365 on clean — a separation
    of 1.04, which is noise. It passed because its ABSOLUTE rate is low on both sides, so the budget
    test was satisfied trivially, and because a separation check applied to the whole curve found
    some higher threshold where the label did discriminate. A budget alone rewards a label for being
    quiet rather than for being right, and "quiet" is exactly what a useless label looks like."""
    ok = []
    for r in curve or []:
        if r.get("threshold") is None or float(r["threshold"]) > max_floor:
            continue
        if float(r.get("clean_per_1000") or 0.0) > budget_per_1000:
            continue
        sep = row_separation(r)
        if sep is None or sep >= min_separation:
            ok.append(r)
    return min(ok, key=lambda r: float(r["threshold"])) if ok else None


def separates(curve, min_separation=MIN_SEPARATION):
    """PURE. Does this label EVER fire more on positive content than on clean, by a real margin?

    Read across the whole curve rather than at one threshold: a label can be indistinguishable at a
    low floor and discriminating higher up, and judging it at a single point would discard it. A row
    whose clean rate is 0 has separation None from `operating_curve` (no division) — that is the
    strongest separation there is, so treat a non-zero positive rate there as separating."""
    for r in curve or []:
        p = float(r.get("positive_per_1000") or 0.0)
        c = float(r.get("clean_per_1000") or 0.0)
        if c <= 0.0:
            if p > 0.0:
                return True
            continue
        if p / c >= min_separation:
            return True
    return False


def solve_label(label, curve, budget_per_1000=DEFAULT_BUDGET_PER_1000,
                min_positive_kept=MIN_POSITIVE_KEPT, max_floor=MAX_FLOOR,
                min_separation=MIN_SEPARATION, sample_fps=2.0, positive_sets=None):
    """PURE. {label, verdict, floor, why, ...} — what to do with one detector label.

    verdict is one of:
      "mask"      a floor within budget that keeps enough of the positive signal. Ships.
      "review"    real signal, but the floor that affords it loses too much, or no affordable
                  floor exists. Raises a moment that cannot be auto-approved.
      "off"       fires as often or more on certified-clean content at every threshold. Contributes
                  nothing. This is the verdict MALE_GENITALIA_EXPOSED earns on measured data.
      "unmeasured" no positive evidence at all. Never shipped on an assumption either way."""
    rows = list(curve or [])
    out = {"label": label, "floor": None, "verdict": "unmeasured", "why": "",
           "clean_per_1000": None, "positive_per_1000": None, "positive_kept": None,
           "minutes_per_false_box": None, "positive_sets": positive_sets}

    if not rows:
        out["why"] = "no operating curve — the label was never scanned"
        return out
    if not any(float(r.get("positive_per_1000") or 0.0) > 0.0 for r in rows):
        out["why"] = ("never fired on positive content at any threshold, so there is nothing to "
                      "separate from the clean rate")
        return out

    if not separates(rows, min_separation):
        worst = max(rows, key=lambda r: float(r.get("clean_per_1000") or 0.0))
        out["verdict"] = "off"
        out["clean_per_1000"] = worst.get("clean_per_1000")
        out["positive_per_1000"] = worst.get("positive_per_1000")
        out["why"] = ("fires as often on content certified to contain no nudity as on content that "
                      "should provoke it (never reaches %.1fx at any threshold) — no floor repairs "
                      "that, so the label contributes nothing" % min_separation)
        return out

    row = budget_floor(rows, budget_per_1000, max_floor, min_separation)
    if row is None:
        tight = max((r for r in rows if float(r["threshold"]) <= max_floor),
                    key=lambda r: float(r["threshold"]), default=rows[-1])
        out["verdict"] = "review"
        out["floor"] = tight.get("threshold")
        out["clean_per_1000"] = tight.get("clean_per_1000")
        out["positive_per_1000"] = tight.get("positive_per_1000")
        out["positive_kept"] = tight.get("positive_kept")
        out["minutes_per_false_box"] = minutes_per_false_box(tight.get("clean_per_1000"), sample_fps)
        out["why"] = ("even at %.2f it still fires %.2f times per 1000 clean frames, over the %.2f "
                      "budget, or never discriminates there — it has real signal, so it raises a "
                      "moment, but it is not the default suggestion" % (float(tight["threshold"]),
                                       float(tight.get("clean_per_1000") or 0.0), budget_per_1000))
        return out

    kept = float(row.get("positive_kept") or 0.0)
    out["floor"] = row.get("threshold")
    out["clean_per_1000"] = row.get("clean_per_1000")
    out["positive_per_1000"] = row.get("positive_per_1000")
    out["positive_kept"] = row.get("positive_kept")
    out["minutes_per_false_box"] = minutes_per_false_box(row.get("clean_per_1000"), sample_fps)
    if kept < min_positive_kept:
        out["verdict"] = "review"
        out["why"] = ("the lowest floor within budget (%.2f) keeps only %.1f%% of its positive "
                      "firings, under the %.1f%% needed to mask unasked"
                      % (float(row["threshold"]), kept, min_positive_kept))
        return out
    out["verdict"] = "mask"
    mins = out["minutes_per_false_box"]
    out["why"] = ("%.2f keeps %.1f%% of positive firings at %s"
                  % (float(row["threshold"]), kept,
                     "no measured false positives" if mins is None
                     else "about one false box per %.1f minutes of clean film" % mins))
    return out


def solve(curves, **kw):
    """PURE. {label: verdict dict} over {label: operating curve}, worst verdict first when sorted."""
    return {k: solve_label(k, v, **kw) for k, v in (curves or {}).items()}


ORDER = {"off": 0, "unmeasured": 1, "review": 2, "mask": 3}


def format_solution(solution):
    """PURE. The table, ordered so the labels that must change come first."""
    rows = sorted((solution or {}).values(),
                  key=lambda r: (ORDER.get(r.get("verdict"), 9), r.get("label") or ""))
    if not rows:
        return "no labels measured"
    w = max(len(r.get("label") or "") for r in rows)
    out = ["%-*s  %-10s  %-6s  %-9s  %-9s  %s"
           % (w, "LABEL", "VERDICT", "FLOOR", "CLEAN/1k", "POS/1k", "WHY")]
    for r in rows:
        out.append("%-*s  %-10s  %-6s  %-9s  %-9s  %s"
                   % (w, r.get("label") or "", r.get("verdict") or "",
                      "-" if r.get("floor") is None else "%.2f" % float(r["floor"]),
                      "-" if r.get("clean_per_1000") is None else "%.3f" % float(r["clean_per_1000"]),
                      "-" if r.get("positive_per_1000") is None else "%.3f" % float(r["positive_per_1000"]),
                      r.get("why") or ""))
    return "\n".join(out)


def shipping_floors(solution, default_floor=MAX_FLOOR):
    """PURE. {label: floor} for the labels that may place a box, and nothing else.

    A "review" or "off" label is absent rather than present with a high floor. Present-but-quiet is
    how a disabled label comes back: some later caller reads the dict, finds a number, and masks
    with it."""
    return {k: float(v["floor"]) for k, v in (solution or {}).items()
            if v.get("verdict") == "mask" and v.get("floor") is not None}


def review_only(solution):
    """PURE. (label, floor) for labels that raise a moment but may not place a box."""
    return sorted((k, float(v["floor"])) for k, v in (solution or {}).items()
                  if v.get("verdict") == "review" and v.get("floor") is not None)


def disabled(solution):
    """PURE. Labels that contribute nothing, with the reason, for the UI to state out loud."""
    return sorted((k, v.get("why") or "") for k, v in (solution or {}).items()
                  if v.get("verdict") in ("off", "unmeasured"))
