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

import argparse
import json
import os
import sys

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

# ---- the posture: budget-first and recall-first (user-dictated 2026-09-24) --------------------
#
# EVERYTHING ABOVE THIS LINE ANSWERS ONE QUESTION — how many spurious cards will a person tolerate
# — and that was the right question while the review queue was an evening of Adam's time. The goal
# changed, in his words: "it's semi-automatic, which means it just needs to present its findings to
# the user, which also means it needs to find every single nudity or violence moment, no mistakes,
# but it can make mistakes on whether something not graphic is graphic, it just needs to show the
# information to me (or you) so we can decide."
#
# Under that goal the two errors stop being comparable. A false positive costs one adjudication. A
# false negative ships nudity into a family's living room AND NOBODY EVER LEARNS IT HAPPENED. Of the
# four verdicts, "off" is the only one that destroys information rather than ranking it: an off label
# produces no moment, so there is no card to reject, no entry in the segment map, and nothing for the
# coverage strip to draw a hole around. It is the correct move under the old goal and the worst move
# available under the new one.
#
# SO THE MODE IS EXPLICIT AND BOTH MODES STAY. Rewriting solve_label in place would have deleted a
# calibration that is still right for a different job — measuring precision, or a run nobody is going
# to adjudicate — and left no way to reproduce the numbers already recorded in this repo. MODE_BUDGET
# reproduces every verdict above exactly; MODE_RECALL is the new posture and changes three things:
# no label may resolve to "off", a floor may never be raised past what keeps every judged true
# positive, and "mask" needs overwhelming judged evidence rather than merely affordable evidence.
#
# WHY THE TWO "off" VERDICTS ON ADAM'S MACHINE ARE STALE RATHER THAN WRONG, which is recorded nowhere
# else in this repo yet. All 363 judgements in engine/judged_labels.json were made on WHOLE FRAMES
# letterboxed to 640 px, where NudeNet downscales a 3840-wide frame about six times and a body part
# becomes a few dozen pixels. The genitalia labels really were pure noise under that condition — 0
# true of 32 and 0 of 30. A person-crop tier has since landed in worker/lib/persons.py: Apple Vision
# finds people at native resolution and NudeNet runs on each person CROP. MEASURED on 1,439 frames of
# real dense content, explicit-nudity detections by detail resolution went 640 whole-frame 3, 720p 4,
# 1080p 6, NATIVE 64, and Vision itself found 1,086 people at native against ~485 at 1080. So the
# calibration is stale RELATIVE TO THE DETECTOR: it judges a detector that no longer runs, and the
# two labels it turns off are exactly the ones whose evidence was collected under the condition the
# new tier removes. Under "miss nothing", an off label is a guaranteed miss and a stale off label is
# a guaranteed miss nobody has even measured.
MODE_BUDGET = "budget"
MODE_RECALL = "recall"
MODES = (MODE_BUDGET, MODE_RECALL)


def check_mode(mode):
    """PURE. Validate a posture, loudly.

    An unknown mode must never fall back to the budget posture. A typo in a caller would then
    silently restore the goal MODE_RECALL exists to replace, and the only symptom would be a label
    quietly turning itself off again."""
    if mode not in MODES:
        raise ValueError("unknown mode %r — one of %s" % (mode, ", ".join(MODES)))
    return mode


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


def recall_rate_floor(curve, budget_per_1000=DEFAULT_BUDGET_PER_1000, max_floor=MAX_FLOOR,
                      min_positive_kept=100.0):
    """PURE. The cheapest floor among the rows that lose NO positive firing. Never None.

    This is budget_floor with the two anchors swapped. budget_floor asks "what is the lowest floor I
    can afford", and if nothing is affordable it returns None and the caller ends up with a label that
    does not ship. Recall-first cannot end there: the budget may choose BETWEEN floors that all keep
    the whole positive signal, but it may never be the reason a label stops firing.

    So: take the rows that keep `min_positive_kept`% of the positive firings, which at 100 means every
    threshold where nothing measured has been given up yet. Among those prefer the HIGHEST — the
    cheapest review load at no measured cost in recall — and only among the ones inside the budget. If
    none of them is inside the budget, take the lowest full-recall row anyway and let the review load
    be what it is. That is the one place where the two postures actually disagree about arithmetic
    rather than about wording.

    `positive_kept` is a share of FIRINGS on positive content, not of true positives — a rate cannot
    tell those apart, which is the whole reason the judged-evidence half of this module exists. It is
    used here as the conservative proxy: a threshold that keeps every firing cannot have dropped a
    true one."""
    rows = [r for r in (curve or []) if r.get("threshold") is not None
            and float(r["threshold"]) <= max_floor]
    if not rows:
        return None
    full = [r for r in rows if float(r.get("positive_kept") or 0.0) >= min_positive_kept]
    if not full:
        # Every row has already given something up, so the lowest one is the most recall there is.
        return min(rows, key=lambda r: float(r["threshold"]))
    afford = [r for r in full if float(r.get("clean_per_1000") or 0.0) <= budget_per_1000]
    if afford:
        return max(afford, key=lambda r: float(r["threshold"]))
    return min(full, key=lambda r: float(r["threshold"]))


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
                min_separation=MIN_SEPARATION, sample_fps=2.0, positive_sets=None,
                mode=MODE_BUDGET):
    """PURE. {label, verdict, floor, why, ...} — what to do with one detector label.

    verdict is one of:
      "mask"      a floor within budget that keeps enough of the positive signal. Ships.
      "review"    real signal, but the floor that affords it loses too much, or no affordable
                  floor exists. Raises a moment that cannot be auto-approved.
      "off"       fires as often or more on certified-clean content at every threshold. Contributes
                  nothing. This is the verdict MALE_GENITALIA_EXPOSED earns on measured data.
      "unmeasured" no positive evidence at all. Never shipped on an assumption either way.

    `mode` picks the posture. MODE_BUDGET is the ladder above, unchanged. MODE_RECALL never returns
    "off" — the floor of the ladder becomes "review" — and never returns "mask" from rate evidence
    alone, because a rate cannot tell a correct firing from an incorrect one and "mask" under
    recall-first is a claim that a black box is right with nobody looking. "unmeasured" survives in
    both modes: it is an admission, it drops nothing, and dressing it up as "review" would invent
    evidence that does not exist."""
    check_mode(mode)
    recall_first = (mode == MODE_RECALL)
    rows = list(curve or [])
    out = {"label": label, "floor": None, "verdict": "unmeasured", "why": "",
           "clean_per_1000": None, "positive_per_1000": None, "positive_kept": None,
           "minutes_per_false_box": None, "positive_sets": positive_sets, "mode": mode}
    # UNMEASURED IS NOT OFF, and the sentence saying so belongs in the calibration a person reads,
    # not only in this module's docstring. The label keeps its built-in floor and still raises a card.
    still_fires = (" — it still fires at its built-in floor and still raises a card, because "
                   "unmeasured is not off" if recall_first else "")

    if not rows:
        out["why"] = "no operating curve — the label was never scanned" + still_fires
        return out
    if not any(float(r.get("positive_per_1000") or 0.0) > 0.0 for r in rows):
        out["why"] = ("never fired on positive content at any threshold, so there is nothing to "
                      "separate from the clean rate") + still_fires
        return out

    if not separates(rows, min_separation):
        worst = max(rows, key=lambda r: float(r.get("clean_per_1000") or 0.0))
        out["clean_per_1000"] = worst.get("clean_per_1000")
        out["positive_per_1000"] = worst.get("positive_per_1000")
        if not recall_first:
            out["verdict"] = "off"
            out["why"] = ("fires as often on content certified to contain no nudity as on content "
                          "that should provoke it (never reaches %.1fx at any threshold) — no floor "
                          "repairs that, so the label contributes nothing" % min_separation)
            return out
        # RECALL-FIRST KEEPS IT ON, and deliberately does NOT raise its floor to compensate. Raising
        # a floor because a label fires on clean content is the exact trade this posture refuses:
        # it buys a shorter queue with misses nobody can see. The base rate is still true and still
        # printed, so the card can be judged in the knowledge that this label is often wrong.
        out["verdict"] = "review"
        out["floor"] = None
        out["why"] = ("fires as often on content certified to contain no nudity as on content that "
                      "should provoke it (never reaches %.1fx at any threshold), which is what turns "
                      "the label off under the budget posture — recall-first keeps it firing at its "
                      "built-in floor instead, because an off label produces no card at all and a "
                      "card nobody wanted costs one keystroke" % min_separation)
        return out

    if recall_first:
        row = recall_rate_floor(rows, budget_per_1000, max_floor)
        if row is None:
            # EVERY MEASURED THRESHOLD IS ABOVE THE CEILING. budget_floor answers this case with None
            # and the caller lands on "review" at the tightest row; recall-first cannot take a floor
            # above max_floor — above it the detector is effectively off for that label, which is the
            # whole reason the ceiling exists — so it takes NO floor and the built-in one stands.
            # Live-caught 2026-09-24 by feeding this module a curve measured only at 0.70 and 0.80:
            # the budget path returned a verdict and the recall path raised AttributeError on None.
            out["verdict"] = "review"
            out["floor"] = None
            out["why"] = ("every measured threshold is above the %.2f ceiling, where the detector is "
                          "effectively off for this label — recall-first takes no floor at all and "
                          "leaves the built-in one, rather than shipping one that quiet" % max_floor)
            return out
        out["floor"] = row.get("threshold")
        out["clean_per_1000"] = row.get("clean_per_1000")
        out["positive_per_1000"] = row.get("positive_per_1000")
        out["positive_kept"] = row.get("positive_kept")
        out["minutes_per_false_box"] = minutes_per_false_box(row.get("clean_per_1000"), sample_fps)
        # NEVER "mask" FROM A RATE. A rate says the detector speaks more often on content that should
        # provoke it; it cannot say that any individual firing is right, and "mask" pre-decides a
        # black box with nobody looking. Under recall-first that claim needs judged evidence, which
        # is what prefer_judged and solve_judged supply.
        out["verdict"] = "review"
        mins = out["minutes_per_false_box"]
        out["why"] = ("%.2f keeps %.1f%% of positive firings at %s — recall-first floors stop at the "
                      "last threshold that gives nothing up, and a rate alone may not promote a "
                      "label to mask"
                      % (float(row["threshold"]), float(row.get("positive_kept") or 0.0),
                         "no measured false positives" if mins is None
                         else "about one review card per %.1f minutes of clean film" % mins))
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
    """PURE. Labels that contribute nothing, with the reason, for the UI to state out loud.

    Read this carefully under MODE_RECALL, where "off" cannot occur and only "unmeasured" can appear
    here. An unmeasured label is NOT disabled: it fires at its built-in floor and raises a card, and
    all "unmeasured" says is that no evidence stands behind the floor it is using. A UI that prints
    this list as "not looking for" would be lying about it, which is the same failure this function
    was written to prevent, pointed the other way."""
    return sorted((k, v.get("why") or "") for k, v in (solution or {}).items()
                  if v.get("verdict") in ("off", "unmeasured"))


# ---- floors from HAND-JUDGED detections, where they exist ------------------------------------
#
# Everything above this line works from RATES, and a rate cannot distinguish "fired on positive
# content" from "fired CORRECTLY on positive content" — a film containing nudity does not contain
# nudity in most of its frames. Where individual detections have been judged by eye, that
# distinction is available and it changes the answer materially.
#
# MEASURED 2026-09-23 on FEMALE_BREAST_EXPOSED, 70 detections judged across 14 titles: true scores
# ran 0.46-0.87 and false ones 0.26-0.58, so a floor of 0.60 kept 94% of the true detections and
# admitted NONE of the false, while the rate-derived floor of 0.35 admitted 19 of 23. The rate data
# could not see that, and picked 0.35 because its clean-set firing rate was within budget.
#
# THE JUDGED SAMPLE IS NOT RANDOM, and saying so is not a disclaimer, it is the reason the functions
# below report their own support. Candidates are chosen highest-score-first (spread across the film
# so one shot cannot fill a sheet), so low-scoring detections are under-represented among the judged
# and a floor tuned here is optimistic about what it would admit below the judged range. What it is
# NOT optimistic about is the true side: a true detection that scores low is exactly the kind the
# selection favours, so the recall figure is if anything pessimistic.

MIN_JUDGED_PER_SIDE = 8
MIN_JUDGED_TITLES = 3
TARGET_RECALL = 0.90

# RECALL-FIRST KEEPS EVERY JUDGED TRUE POSITIVE, not nine in ten of them. TARGET_RECALL = 0.90 is the
# old goal speaking: at 0.90 a label may lose one judged true detection in ten and still be called
# calibrated. MEASURED on this repo's own judged store, that tenth is not hypothetical —
# FEMALE_BREAST_EXPOSED ships at 0.60 on Adam's machine while three of its 47 judged true detections
# score 0.46, 0.49 and 0.58, so those three became no card on any film scanned since, and nothing
# anywhere says they were dropped.
RECALL_TARGET = 1.0

# One grid step of headroom BELOW the lowest judged true positive. The judged sample is chosen
# highest-score-first (verify.candidates spreads it across the film, but it still takes the top
# scores), so low-scoring true detections are systematically under-represented and the lowest judged
# true score is an OPTIMISTIC estimate of the lowest true score in the wild. A floor placed exactly at
# it is calibrated to the sampling rather than to the detector. 0.05 is the judged_curve grid step; a
# finer margin would claim a resolution this evidence does not have.
RECALL_MARGIN = 0.05

# Never below this, in either direction of argument. 0.15 is the most permissive floor in
# nudity_labels.SCORE_FLOOR and it is there for the reason it is the bound here: below it the
# detector's output is dominated by boxes with no subject, and a card on every frame is not recall,
# it is noise that hides recall.
RECALL_MIN_FLOOR = 0.15

# Under recall-first "mask" means the tier pre-decides a black box with nobody looking, and the new
# goal hands that decision to Adam or to an adjudicating AI. So the bar rises from "affordable" to
# "overwhelming, on enough evidence to say so": precision at the chosen floor, no judged false
# positive admitted at all, and enough judged true detections that the claim is about the label rather
# than about a handful of frames.
# MEASURED on engine/judged_labels.json, NOTHING clears this, and that is the honest answer rather
# than a bug: FEMALE_BREAST_EXPOSED at the floor that keeps all 47 of its judged true detections
# admits 74 of its 154 judged false ones, precision 0.39. A recall-first calibration derived today
# therefore masks nothing and reviews everything.
RECALL_MASK_PRECISION = 0.98
RECALL_MASK_MIN_TRUE = 25

# Precision at the shipping floor, measured on judged detections. Below this the label may raise a
# moment but may not place a box unasked. 0.95 rather than something laxer because the cost is
# asymmetric in the OTHER direction here: an over-large box is acceptable, but a box over nothing
# teaches the reviewer to stop trusting the boxes, and then every box gets re-checked by hand and
# the tool has bought nothing. BUTTOCKS_EXPOSED measured 0.78 at its best floor (40 true, 11 false)
# — good enough to raise a card, not good enough to mask on its own.
MIN_JUDGED_PRECISION = 0.95

# Judged detections with NO true side at all. Twelve looked at across three titles, none of them
# real, is direct evidence that a label produces nothing — stronger than any rate, because a rate
# cannot tell a correct firing from an incorrect one. MALE_GENITALIA_EXPOSED and
# FEMALE_GENITALIA_EXPOSED both measured 0 true against 12 and 16 false on 2026-09-23.
MIN_JUDGED_FALSE_FOR_OFF = 12


def judged_curve(rows, floors=None):
    """PURE. Per-threshold true-kept and false-admitted over [(score, is_true)] judged detections.

    Reports COUNTS as well as rates, because a precision of 1.00 over three detections and over
    three hundred are different claims and only the counts distinguish them."""
    rows = [(float(s), bool(t)) for s, t in (rows or [])]
    tvals = [s for s, t in rows if t]
    fvals = [s for s, t in rows if not t]
    floors = floors or [round(x * 0.05, 2) for x in range(4, 19)]
    out = []
    for thr in floors:
        tk = sum(1 for s in tvals if s >= thr)
        fk = sum(1 for s in fvals if s >= thr)
        out.append({
            "threshold": thr,
            "true_kept": tk, "true_total": len(tvals),
            "false_admitted": fk, "false_total": len(fvals),
            "recall": round(tk / float(len(tvals)), 4) if tvals else None,
            "precision": round(tk / float(tk + fk), 4) if (tk + fk) else None,
        })
    return out


def floor_from_judged(rows, target_recall=TARGET_RECALL):
    """PURE. The LOWEST threshold admitting no judged false positive while keeping `target_recall`.

    Lowest, because among thresholds that admit nothing false the lowest keeps the most true — the
    same argument as budget_floor, now with the side that actually matters measurable.

    If no threshold achieves both, fall back to the one with the best precision that still meets
    the recall target, and say which of the two conditions was given up. Returning the best
    available row with a flag beats returning None here: unlike the rate data, this evidence is
    direct, and discarding it because it is imperfect would put the decision back on the statistic
    that was demonstrably wrong."""
    curve = judged_curve(rows)
    if not curve or not curve[0]["true_total"]:
        return None
    clean = [r for r in curve if r["false_admitted"] == 0
             and (r["recall"] or 0.0) >= target_recall]
    if clean:
        row = min(clean, key=lambda r: r["threshold"])
        return dict(row, basis="no judged false positive at or above this floor", compromised=None)
    keeping = [r for r in curve if (r["recall"] or 0.0) >= target_recall]
    if keeping:
        row = max(keeping, key=lambda r: (r["precision"] or 0.0, r["threshold"]))
        return dict(row, basis="best precision that still keeps the recall target",
                    compromised="admits %d judged false positive(s)" % row["false_admitted"])
    row = min((r for r in curve if r["false_admitted"] == 0),
              key=lambda r: r["threshold"], default=None)
    if row is None:
        return None
    return dict(row, basis="no judged false positive, but recall is below target",
                compromised="keeps only %.0f%% of judged true detections" % (100 * (row["recall"] or 0)))


def recall_floor_from_judged(rows, margin=RECALL_MARGIN, min_floor=RECALL_MIN_FLOOR,
                             target_recall=RECALL_TARGET):
    """PURE. The floor that keeps EVERY judged true positive, with one grid step of headroom.

    The mirror image of floor_from_judged. That function anchors on "admit no judged false positive"
    and gives up recall to get there; this one anchors on "lose no judged true positive" and pays for
    it in review load. Both are honest; they answer different questions, and the question changed.

    Highest-then-step-down, rather than simply the lowest threshold available: among the thresholds
    that give nothing up, the highest admits the fewest false positives, so it is the cheapest floor
    that costs no measured recall. The step down by `margin` is the correction for the sampling bias
    — see RECALL_MARGIN — and is the only part of this that is a judgement rather than arithmetic.

    Returns a judged_curve row AT THE CHOSEN FLOOR, so `false_admitted` is what the floor actually
    costs and not what the tighter row would have cost. None when there is no true side at all: with
    nothing to protect there is no recall-first floor to place, and inventing one from false positives
    alone would be the budget posture wearing this function's name."""
    curve = judged_curve(rows)
    if not curve or not curve[0]["true_total"]:
        return None
    keeping = [r for r in curve if (r["recall"] or 0.0) >= target_recall]
    if keeping:
        tight = max(keeping, key=lambda r: float(r["threshold"]))
        want = max(float(min_floor), round(float(tight["threshold"]) - float(margin), 4))
        basis = ("the highest threshold that keeps every judged true detection, less %.2f of headroom "
                 "for the highest-score-first sampling" % float(margin))
        tight_at = float(tight["threshold"])
    else:
        # Even the lowest measured threshold has already lost one. The grid starts at 0.20, so this is
        # a label whose true detections run below the range anybody judged: drop to the bound and say
        # so, rather than reporting a floor that silently loses something.
        want = float(min_floor)
        basis = ("every measured threshold already loses a judged true detection, so the floor falls "
                 "to the %.2f bound" % float(min_floor))
        tight_at = None
    row = judged_curve(rows, floors=[round(want, 4)])[0]
    return dict(row, basis=basis, compromised=None, tight_threshold=tight_at,
                headroom=float(margin))


def judged_support(rows, titles, mode=MODE_BUDGET):
    """PURE. Is there enough judged evidence to prefer it over the rate-derived floor?

    Requires both sides AND several titles, for the reason grouped cross-validation exists: forty
    judgements from one film measure that film. The threshold is deliberately low — this evidence is
    much stronger per item than a rate — but it is not zero.

    RECALL-FIRST NEEDS ONLY THE SIDE IT PROTECTS. A recall-first floor is placed below the lowest
    judged TRUE detection, so the false side does not move it at all and only decides whether the
    label could ever be promoted to "mask". A label judged 30 true and 2 false across five titles is
    ample support for a recall-first floor and none at all for a budget one, and demanding both sides
    there would leave the floor whereever the rate happened to put it."""
    check_mode(mode)
    rows = list(rows or [])
    t = sum(1 for _s, x in rows if x)
    f = len(rows) - t
    n_titles = len(set(titles or []))
    counted = "%d true / %d false across %d title(s)" % (t, f, n_titles)
    if mode == MODE_RECALL:
        ok = (t >= MIN_JUDGED_PER_SIDE and n_titles >= MIN_JUDGED_TITLES)
        why = counted + ("" if ok else
                         " — not enough judged true detections to place a recall-first floor")
    else:
        ok = (t >= MIN_JUDGED_PER_SIDE and f >= MIN_JUDGED_PER_SIDE
              and n_titles >= MIN_JUDGED_TITLES)
        why = counted + ("" if ok else " — not enough to override the rate-derived floor")
    return {"ok": ok, "true": t, "false": f, "titles": n_titles, "why": why}


def blank_verdict(label, mode=MODE_BUDGET):
    """PURE. The verdict dict every solver in this module returns, before any evidence is read."""
    return {"label": label, "floor": None, "verdict": "unmeasured", "why": "",
            "clean_per_1000": None, "positive_per_1000": None, "positive_kept": None,
            "minutes_per_false_box": None, "positive_sets": None, "mode": mode}


def judged_verdict(label, rows, titles, mode=MODE_BUDGET, target_recall=None, base=None):
    """PURE. What the judged detections say about one label, on top of `base` if a rate solved one.

    `base is None` means NO RATE EVIDENCE EXISTS — the caller is solving from judged detections alone.
    That distinction is load-bearing. The rule that a rate-derived "off" is never overturned by judged
    evidence only makes sense when there is a rate verdict to defend; applying it to a judged-only
    solve would pin every label at "unmeasured" for ever, which is how this module would have gone on
    being unable to reproduce the calibration the repo ships."""
    check_mode(mode)
    recall_first = (mode == MODE_RECALL)
    if target_recall is None:
        target_recall = RECALL_TARGET if recall_first else TARGET_RECALL
    rows = list(rows or [])
    sup = judged_support(rows, titles, mode)
    v = dict(base if base is not None else blank_verdict(label, mode), judged=sup)
    v["label"] = label
    v["mode"] = mode
    base_verdict = (base or {}).get("verdict")

    # ZERO TRUE IS EVIDENCE, and under the budget posture it is the strongest kind available here. A
    # label with nothing real among a dozen judged detections across three titles is producing
    # nothing, whatever its firing rate says — and the rate WILL disagree, because more positive
    # titles add more firings and every one of them counts as signal to a statistic that cannot look
    # at them. MALE_GENITALIA_EXPOSED drifted from "off" to "review" on exactly that arithmetic while
    # its judged record stayed 0 true out of 12.
    if (sup["true"] == 0 and sup["false"] >= MIN_JUDGED_FALSE_FOR_OFF
            and sup["titles"] >= MIN_JUDGED_TITLES):
        # judged_support says "not enough to override the rate-derived floor" because it is asking
        # whether there is enough to pick a FLOOR, which needs both sides. Turning the label off needs
        # only one. Leaving its message attached here reported the opposite of what had just happened.
        v["judged"] = dict(sup, why=("%d true / %d false across %d title(s) — enough to turn "
                                     "the label off, not enough to place a floor"
                                     % (sup["true"], sup["false"], sup["titles"])))
        if not recall_first:
            v["rate_floor"] = (base or {}).get("floor")
            v["floor"] = None
            v["verdict"] = "off"
            v["why"] = ("%d detection(s) judged by eye across %d title(s) and not one was real — "
                        "the label produces nothing, whatever its firing rate suggests"
                        % (sup["false"], sup["titles"]))
            return v
        # AND THE SAME EVIDENCE MEANS SOMETHING ELSE UNDER RECALL-FIRST, because of how it was
        # collected rather than because zero is arguable. Every one of these judgements was made on a
        # whole frame letterboxed to 640 px, where a 3840-wide frame is downscaled about six times and
        # a body part is a few dozen pixels. The person-crop tier in worker/lib/persons.py now runs
        # NudeNet on Vision person crops at native resolution and took explicit-nudity detections from
        # 3 to 64 on 1,439 frames of dense content. So "0 of 32 were real" is a true statement about a
        # detector that no longer runs, and an off label cannot be corrected by anybody: it produces no
        # card, so nobody learns it was wrong.
        v["judged"] = dict(v["judged"],
                           why=("%d true / %d false across %d title(s) — enough to turn the label off "
                                "under the budget posture, and collected before the person-crop tier "
                                "existed" % (sup["true"], sup["false"], sup["titles"])))
        v["verdict"] = "review"
        v["why"] = ("%d detection(s) judged by eye across %d title(s) and not one was real, which is "
                    "what turns this label off under the budget posture — recall-first keeps it firing "
                    "because every one of those judgements was made on a whole frame at 640 px, the "
                    "person-crop tier that now runs has never been judged, and an off label produces "
                    "no card for anyone to correct" % (sup["false"], sup["titles"]))
        return v

    if not sup["ok"] or (base is not None and base_verdict in ("off", "unmeasured")):
        return v

    j = (recall_floor_from_judged(rows, target_recall=target_recall) if recall_first
         else floor_from_judged(rows, target_recall))
    if j is None:
        return v
    v["rate_floor"] = (base or {}).get("floor")
    v["floor"] = j["threshold"]
    v["judged_floor"] = j
    precision = j.get("precision")
    if recall_first:
        # OVERWHELMING, OR REVIEW. See RECALL_MASK_PRECISION: "mask" pre-decides a black box with
        # nobody looking, and the new goal gives that decision to a person or to an adjudicating AI.
        overwhelming = (precision is not None and precision >= RECALL_MASK_PRECISION
                        and int(j["true_kept"] or 0) >= RECALL_MASK_MIN_TRUE
                        and int(j["false_admitted"] or 0) == 0)
        v["verdict"] = "mask" if overwhelming else "review"
        v["why"] = ("%.2f from %s: keeps %d of %d judged true detection(s) and admits %d of %d judged "
                    "false one(s), precision %s (%s) — %s"
                    % (j["threshold"], sup["why"], j["true_kept"], j["true_total"],
                       j["false_admitted"], j["false_total"],
                       "-" if precision is None else "%.2f" % precision, j["basis"],
                       "overwhelming enough to pre-decide a box"
                       if overwhelming else
                       "enough to raise a card, not enough to place a box unasked, so the "
                       "adjudicator decides"))
        return v
    # DIRECT EVIDENCE DEMOTES AS WELL AS PROMOTES. An earlier version only ever raised a label to
    # "mask" and otherwise left the rate verdict alone, so BUTTOCKS_EXPOSED shipped as a masking label
    # at a floor its own judged record showed admitting 11 false positives out of 51. Evidence that can
    # only ever improve a verdict is not evidence, it is advocacy.
    if precision is not None and precision < MIN_JUDGED_PRECISION:
        v["verdict"] = "review"
    elif j["false_admitted"] == 0:
        v["verdict"] = "mask"
    v["why"] = ("%.2f from %s: keeps %d of %d judged true detection(s) and admits %d judged "
                "false one(s), precision %s (%s)"
                % (j["threshold"], sup["why"], j["true_kept"], j["true_total"],
                   j["false_admitted"],
                   "-" if precision is None else "%.2f" % precision, j["basis"]))
    return v


def prefer_judged(solution, judged_by_label, titles_by_label, target_recall=None,
                  mode=MODE_BUDGET):
    """PURE. A solution with each label's floor replaced by the judged one where support allows.

    The rate-derived verdict is KEPT when it is "off": a label that fires as often on certified-clean
    content as on positive content is not rescued by a floor that happens to separate the handful of
    detections somebody looked at. Judged evidence refines a floor; it does not overturn a base rate.
    Under MODE_RECALL there is no "off" to defend, and the judged record's own zero-true case is
    answered in judged_verdict."""
    check_mode(mode)
    return {label: judged_verdict(label, judged_by_label.get(label) or [],
                                  titles_by_label.get(label), mode=mode,
                                  target_recall=target_recall, base=verdict)
            for label, verdict in (solution or {}).items()}


def solve_judged(judged_by_label, titles_by_label, mode=MODE_BUDGET, labels=None,
                 target_recall=None):
    """PURE. A solution from judged detections ALONE, with no rate sweep behind it.

    WHY THIS EXISTS. engine/judged_labels.json has been checked into this repo since the judging pass
    and, until now, no code read it: `floors` had no importer outside its own tests, and the live
    calibration was derived by hand from a library sweep that exists only on Adam's machine. The repo
    could not reproduce the numbers it ships, which is also why nobody could re-derive them when the
    goal changed. This path can: 363 judgements, no inference, no NAS, stdlib only.

    A label in `labels` with no judged rows is reported "unmeasured" rather than omitted. Silence and
    "measured and found nothing" are different claims, and calibration.entry reads silence as "keep the
    built-in floor", which is a third claim again."""
    check_mode(mode)
    out = {}
    for label in (labels if labels is not None else sorted(judged_by_label or {})):
        rows = (judged_by_label or {}).get(label) or []
        if not rows:
            v = blank_verdict(label, mode)
            v["judged"] = judged_support([], (titles_by_label or {}).get(label), mode)
            v["why"] = ("never judged by eye, so nothing here claims anything about it — the built-in "
                        "floor stands and the label still raises a card")
            out[label] = v
            continue
        out[label] = judged_verdict(label, rows, (titles_by_label or {}).get(label), mode=mode,
                                    target_recall=target_recall)
    return out


# ---- is the calibration still true? -----------------------------------------------------------
#
# WHY THIS SECTION EXISTS. Every threshold above is consulted at DERIVATION time and never again. A
# calibration is a file on disk that outlives the evidence it came from: the judged store grows every
# time somebody judges a sheet, and until this section existed nothing re-asked whether the verdicts
# still followed from it.
#
# MEASURED on this repo's own data. FEMALE_BREAST_EXPOSED masks at 0.60. That was right when 70
# detections had been judged and 0.60 admitted none of the 23 false ones. The store now holds 154
# false on that label; 0.60 admits 16 of them and precision is 0.73 against the 0.95 a mask needs. The
# calibration says mask. Its own evidence says review. Nothing anywhere said so, and the finding sat
# in a pull request body instead of in the tool.
#
# THIS IS THE PROJECT'S STATED FAILURE MODE WEARING A DIFFERENT HAT. A calibration that silently
# disables a label is indistinguishable from a detector that looked and found nothing. A calibration
# whose verdict its own evidence no longer supports is indistinguishable from one that is still true.
# Both are invisible unless something checks, and only one of them was being checked.
#
# WHAT IT DELIBERATELY DOES NOT REPORT. "The store would now choose a different floor" is not a
# finding — re-deriving would move almost every floor a grid step, and an audit that fires on every
# calibration teaches the reader to close it. The audit fires only where the evidence REFUSES the
# verdict: a region that cannot become a card (an off label with judged true detections, a floor above
# a judged true detection), a box placed unasked that the evidence will not support (a mask verdict
# under its precision bar, or one that has never once been right), or a claim that nothing can be
# said about a label the store now says something about.

AUDIT_KINDS = ("off_with_evidence", "recall", "mask_never_right", "precision",
               "unmeasured_with_evidence", "absent_with_evidence")


def audit_verdicts(entries, judged_by_label, titles_by_label, mode=MODE_BUDGET,
                   mask_precision=None, target_recall=None):
    """PURE. [{label, verdict, floor, kind, contradicts, detail}] — where a calibration and the judged
    store now disagree.

    `entries` is the calibration's own {label: {"verdict", "floor"}} mapping, passed as plain data so
    this module keeps importing nothing: floors.py is arithmetic over evidence, and a dependency on the
    persistence layer is what would let a floor be justified by the file that stores it.

    AUDITED AGAINST ITS OWN POSTURE, which the caller reads out of the calibration. Holding a
    budget-first calibration to recall-first promises would flag every label in it, which is a
    comparison (`mode_comparison` above) and not an audit — the question here is whether the file is
    still true on the terms it was derived under.

    `contradicts` separates two different facts. True means the store REFUSES the verdict. False means
    the finding is worth printing but is not a disagreement — a floor that loses two judged detections
    inside a posture that explicitly permits losing one in ten is behaving as designed, and saying so
    is not the same as saying it is wrong.

    THE THRESHOLDS ARE NOT SYMMETRIC, and the asymmetry is the point. A verdict that can produce a
    MISS is audited with no support threshold at all: one judged true detection under an off label, or
    one above a floor, is already a region that would not become a card, could not be reviewed, and
    that nobody would ever learn about. A verdict that merely produces a WRONG BOX has to clear
    `judged_support` first, because calling a mask verdict wrong on four judgements would be the same
    sin as deriving it from four."""
    check_mode(mode)
    recall_first = (mode == MODE_RECALL)
    if mask_precision is None:
        mask_precision = RECALL_MASK_PRECISION if recall_first else MIN_JUDGED_PRECISION
    if target_recall is None:
        target_recall = RECALL_TARGET if recall_first else TARGET_RECALL
    entries = entries or {}
    judged_by_label = judged_by_label or {}
    out = []
    for label in sorted(set(entries) | set(judged_by_label)):
        entry = entries.get(label) or {}
        verdict = entry.get("verdict")
        floor = entry.get("floor")
        rows = judged_by_label.get(label) or []
        titles = (titles_by_label or {}).get(label)
        sup = judged_support(rows, titles, mode)

        def finding(kind, contradicts, detail):
            return {"label": label, "verdict": verdict, "floor": floor, "kind": kind,
                    "contradicts": bool(contradicts), "detail": detail}

        if verdict is None:
            # Silence is not a verdict: calibration.entry reads an absent label as "keep the built-in
            # floor". Worth saying when the store could now place a real one.
            if sup["ok"]:
                out.append(finding("absent_with_evidence", False,
                                   "%s is not in the calibration at all, so it runs on its built-in "
                                   "floor — and the store now holds %s" % (label, sup["why"])))
            continue

        if verdict == "off":
            # THE ONE THAT MATTERS MOST, and it needs no support threshold — see the docstring.
            if sup["true"] > 0:
                out.append(finding("off_with_evidence", True,
                                   "%s is OFF, and the store now holds %d judged TRUE detection(s) "
                                   "for it across %d title(s) — an off label produces no moment, so "
                                   "each of those is a region that would not become a card"
                                   % (label, sup["true"], sup["titles"])))
            continue

        if verdict == "unmeasured":
            if sup["ok"]:
                out.append(finding("unmeasured_with_evidence", True,
                                   "%s is UNMEASURED — the claim is that nothing can be said about "
                                   "it — and the store now holds %s, which is enough to place a floor"
                                   % (label, sup["why"])))
            continue

        if not rows:
            continue

        # A MASK VERDICT ON A LABEL THAT HAS NEVER ONCE BEEN RIGHT. Its own precision at the floor is
        # 0.00 or undefined, so the precision test below cannot reach it: judged_support needs a true
        # side and there is none. This is the same evidence MIN_JUDGED_FALSE_FOR_OFF acts on when
        # solving, read back the other way, and it is the worst state a calibration can be in short of
        # an off label with true detections — a box placed unasked, every time, on nothing.
        if (verdict == "mask" and not sup["true"]
                and sup["false"] >= MIN_JUDGED_FALSE_FOR_OFF and sup["titles"] >= MIN_JUDGED_TITLES):
            out.append(finding("mask_never_right", True,
                               "%s MASKS, and not one of the %d judged detection(s) for it across %d "
                               "title(s) was true — a box placed unasked on a label with no measured "
                               "true positive at all" % (label, sup["false"], sup["titles"])))
            continue

        if floor is None or not sup["true"]:
            continue
        at = judged_curve(rows, floors=[round(float(floor), 4)])[0]

        if (verdict == "mask" and sup["ok"] and at["precision"] is not None
                and at["precision"] < mask_precision):
            out.append(finding("precision", True,
                               "%s MASKS at %.2f, where the store's %d true / %d false judged "
                               "detections give precision %.2f at that floor — under the %.2f a "
                               "verdict that places a box unasked needs"
                               % (label, float(floor), at["true_total"], at["false_total"],
                                  at["precision"], mask_precision)))

        lost = int(at["true_total"]) - int(at["true_kept"])
        if lost:
            recall = at["recall"] or 0.0
            out.append(finding("recall", recall < target_recall,
                               "%s runs at %.2f, which is above %d of the %d judged true "
                               "detection(s) in the store — recall %.2f against the %.2f this "
                               "posture promises"
                               % (label, float(floor), lost, at["true_total"], recall,
                                  target_recall)))
    return out


def format_audit(findings):
    """PURE. The audit as text, contradictions first, because those are the ones that are wrong."""
    rows = sorted(findings or [], key=lambda f: (not f.get("contradicts"), f.get("label") or ""))
    if not rows:
        return "the calibration still follows from the judged store"
    return "\n".join("%s %s" % (("DISAGREES" if f.get("contradicts") else "note").ljust(9),
                                f.get("detail"))
                     for f in rows)


def judged_store_rows(store):
    """PURE. (judged_by_label, titles_by_label, n) from a verify.py label store.

    The store is {detection_id: {label, score, true, set, ...}} — keyed by detection identity rather
    than by list position, which is what makes a judgement survive a re-scan (see verify.detection_id).
    """
    by, titles = {}, {}
    for row in (store or {}).values():
        label = row.get("label")
        if not label:
            continue
        by.setdefault(label, []).append((float(row.get("score") or 0.0), bool(row.get("true"))))
        # TITLE, NOT SET. A set is one scan of one film, and the same film can be scanned twice —
        # on 2026-10-05 Herogasm was judged as `train_hg2` (a stride-40 slice) AND as `herogasm` (the
        # production scan), so counting sets would let one episode supply two of the three titles
        # MIN_JUDGED_TITLES demands. A row without a `title` predates the field and was the only
        # scan of its film, so its set name is its title.
        titles.setdefault(label, []).append(row.get("title") or row.get("set"))
    return by, titles, len(store or {})


# ---- what a posture actually costs, on the judged evidence ------------------------------------
#
# "It finds more now" is not a number, and a posture change that cannot be priced is a preference
# rather than a decision. So the comparison is a first-class function: per label, per mode, the
# verdict, the floor, the judged true positives kept and lost, and the judged false positives
# admitted. THE LOSSES ARE THE POINT — a floor is honest about what it keeps and quiet about what it
# drops unless something makes it say so.
#
# WHAT THIS COMPARISON CANNOT SAY, said here rather than in a footnote. The judged store is the only
# frame-level ground truth in the project and it has two biases that both point the same way:
# candidates were taken highest-score-first, so low-scoring true detections are under-represented,
# and every judgement was made on a whole frame at 640 px, so the person-crop tier's detections are
# not in here at all. Both make the recall-first gain look SMALLER than it is and the false-positive
# cost look representative. Neither makes it look better.

def mode_comparison(judged_by_label, titles_by_label, labels=None, floor_fallback=None):
    """PURE. [{label, mode, verdict, floor, true_kept, true_lost, false_admitted, ...}] for both modes.

    `floor_fallback` is an injectable label -> floor callable, for the labels whose verdict carries no
    floor of its own ("off" and "unmeasured" both mean "this module has no number", and under
    recall-first a kept-but-unfloored label runs at its built-in floor). It is injected rather than
    imported because this module knows nothing about nudity_labels and must stay that way: floors.py is
    arithmetic over evidence, and importing the detector's table would let a floor be justified by the
    number it is supposed to be replacing. The CLI passes nudity_labels.score_floor.

    A row's counts are computed at the EFFECTIVE floor — the calibrated one, or the fallback when there
    is none — because that is the floor detections will actually be filtered at. A row with no
    effective floor reports None rather than zero, which would read as "loses everything"."""
    rows = []
    for mode in MODES:
        sol = solve_judged(judged_by_label, titles_by_label, mode=mode, labels=labels)
        for label, v in sorted(sol.items()):
            judged = (judged_by_label or {}).get(label) or []
            t_total = sum(1 for _s, x in judged if x)
            f_total = len(judged) - t_total
            floor = v.get("floor")
            fallback = None
            if floor is None and floor_fallback is not None:
                fallback = float(floor_fallback(label))
            eff = float(floor) if floor is not None else fallback
            if v.get("verdict") == "off":
                # AN OFF LABEL HAS NO FLOOR AT ALL, and filling one in from the built-in table was
                # wrong in the direction that flatters the budget posture: it credited "off" with
                # admitting 52 judged false positives it will never see, while hiding that it also
                # loses everything the label would have found. Off fires nothing, so it keeps nothing
                # and admits nothing, and every judged true detection is lost by construction.
                eff, kept, admitted = None, 0, 0
                lost = t_total
            elif eff is None:
                kept = lost = admitted = None
            else:
                kept = sum(1 for s, x in judged if x and s >= eff)
                lost = t_total - kept
                admitted = sum(1 for s, x in judged if not x and s >= eff)
            rows.append({
                "label": label, "mode": mode, "verdict": v.get("verdict"),
                "floor": floor, "effective_floor": eff, "floor_is_built_in": floor is None,
                "true_total": t_total, "true_kept": kept, "true_lost": lost,
                "false_total": f_total, "false_admitted": admitted,
                "precision": (round(kept / float(kept + admitted), 3)
                              if kept is not None and (kept + admitted) else None),
                "why": v.get("why") or "",
            })
    return rows


def mode_totals(rows):
    """PURE. {mode: {true_total, true_kept, true_lost, false_total, false_admitted}}.

    Summed over labels, which is the number that answers "what does this posture cost me" — a per-label
    table alone lets a reader add the recall up and forget to add the review load up."""
    out = {}
    for r in rows or []:
        t = out.setdefault(r["mode"], {"true_total": 0, "true_kept": 0, "true_lost": 0,
                                       "false_total": 0, "false_admitted": 0, "labels": 0,
                                       "off": 0, "review": 0, "mask": 0, "unmeasured": 0})
        t["labels"] += 1
        t[r["verdict"]] = t.get(r["verdict"], 0) + 1
        t["true_total"] += int(r["true_total"] or 0)
        t["false_total"] += int(r["false_total"] or 0)
        if r["true_kept"] is not None:
            t["true_kept"] += int(r["true_kept"])
            t["true_lost"] += int(r["true_lost"])
            t["false_admitted"] += int(r["false_admitted"])
    return out


def format_mode_comparison(rows):
    """PURE. The table, with both postures on adjacent lines so a label is read as one decision."""
    if not rows:
        return "no judged evidence"
    w = max(len(r["label"]) for r in rows)
    head = ("%-*s  %-7s  %-10s  %-7s  %-9s  %-6s  %-11s  %s"
            % (w, "LABEL", "MODE", "VERDICT", "FLOOR", "TRUE KEPT", "LOST", "FALSE IN", "PRECISION"))
    out = [head, "-" * len(head)]
    for label in sorted({r["label"] for r in rows}):
        for r in [x for x in rows if x["label"] == label]:
            floor = ("(none)" if r["verdict"] == "off" else
                     "-" if r["effective_floor"] is None
                     else "%.2f%s" % (r["effective_floor"], "*" if r["floor_is_built_in"] else " "))
            out.append("%-*s  %-7s  %-10s  %-7s  %-9s  %-6s  %-11s  %s"
                       % (w, label, r["mode"], r["verdict"], floor,
                          "-" if r["true_kept"] is None
                          else "%d/%d" % (r["true_kept"], r["true_total"]),
                          "-" if r["true_lost"] is None else "%d" % r["true_lost"],
                          "-" if r["false_admitted"] is None
                          else "%d/%d" % (r["false_admitted"], r["false_total"]),
                          "-" if r["precision"] is None else "%.2f" % r["precision"]))
    out.append("")
    out.append("* no calibrated floor — the built-in floor in nudity_labels.SCORE_FLOOR stands")
    totals = mode_totals(rows)
    for mode in MODES:
        t = totals.get(mode)
        if not t:
            continue
        out.append("%-7s  %d of %d judged true detection(s) kept, %d LOST  |  %d of %d judged false "
                   "admitted  |  verdicts: %d mask, %d review, %d off, %d unmeasured"
                   % (mode, t["true_kept"], t["true_total"], t["true_lost"], t["false_admitted"],
                      t["false_total"], t.get("mask", 0), t.get("review", 0), t.get("off", 0),
                      t.get("unmeasured", 0)))
    return "\n".join(out)


DEFAULT_JUDGED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judged_labels.json")


def main(argv=None):
    """The judged store, priced under both postures, and optionally written as a calibration.

    This lives in floors.py rather than in calibrate.py deliberately: calibrate.py imports probe,
    frames and worker, so it only runs on a machine with the detector venv and ffmpeg installed, while
    this report is arithmetic over a 78 KB JSON file and must run anywhere — including on whatever
    machine is reading the repo to decide whether the posture change is worth it."""
    ap = argparse.ArgumentParser(
        description="What the hand-judged detections say, under both calibration postures")
    ap.add_argument("--judged", default=DEFAULT_JUDGED,
                    help="a verify.py label store (default: engine/judged_labels.json)")
    ap.add_argument("--mode", choices=MODES, default=None,
                    help="report only this posture (default: both, side by side)")
    ap.add_argument("--labels", nargs="*", default=None,
                    help="labels to report (default: every label with a judgement, plus the five "
                         "verify.py puts on a sheet)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", metavar="PATH", default=None,
                    help="write the calibration for --mode to PATH (atomic). Requires --mode.")
    ap.add_argument("--audit", metavar="PATH", default=None,
                    help="audit an EXISTING calibration against this store and say where they now "
                         "disagree. Exits 1 if the store refuses any verdict in it. Audited against "
                         "the posture the file records, not --mode.")
    a = ap.parse_args(argv)

    try:
        with open(a.judged) as fh:
            store = json.load(fh)
    except (OSError, ValueError) as e:
        print("cannot read the judged store at %s: %s" % (a.judged, e))
        return 1
    if not isinstance(store, dict) or not store:
        print("the judged store at %s is empty — nothing to report" % a.judged)
        return 1

    by, titles, n = judged_store_rows(store)
    # verify.JUDGED_LABELS is the set a person is ever asked to look at, so a label in it with no
    # judgements is a MEASUREMENT GAP and must appear in the table saying so. ANUS_EXPOSED is exactly
    # that case and it is the one label in the group nobody has ever been able to claim anything about.
    import verify
    labels = a.labels if a.labels else sorted(set(by) | set(verify.JUDGED_LABELS))
    import nudity_labels
    rows = mode_comparison(by, titles, labels=labels, floor_fallback=nudity_labels.score_floor)
    if a.mode:
        rows = [r for r in rows if r["mode"] == a.mode]

    if a.json:
        print(json.dumps({"judged": a.judged, "judgements": n, "rows": rows,
                          "totals": mode_totals(rows)}, indent=1, sort_keys=True))
    else:
        print("%d judgement(s) over %d set(s), from %s"
              % (n, len({v.get("set") for v in store.values()}), a.judged))
        print("")
        print(format_mode_comparison(rows))
        print("")
        for r in rows:
            print("%s [%s] %s" % (r["label"], r["mode"], r["why"]))

    rc = 0
    if a.audit:
        # WHY THE CLI CARRIES THIS AT ALL, when preflight already runs it: preflight reads
        # ~/.discretion, and the question "is the calibration I am about to deploy still true" is asked
        # about a file somewhere else, often on a machine that has no ~/.discretion. Same arithmetic,
        # any path.
        import calibration
        cal, why = calibration.load(a.audit)
        if not cal:
            print("\ncannot audit %s: %s" % (a.audit, why))
            return 1
        mode = calibration.mode_of(cal)
        findings = audit_verdicts(cal.get("labels") or {}, by, titles, mode=mode)
        print("\n%s, %s posture, against %d judgement(s):" % (a.audit, mode, n))
        print(format_audit(findings))
        if any(f["contradicts"] for f in findings):
            rc = 1

    if a.write:
        if not a.mode:
            print("\n--write needs --mode: a calibration is one posture, not a comparison")
            return 2
        import calibration
        sol = solve_judged(by, titles, mode=a.mode, labels=labels)
        cal = calibration.derive(sol, source="judged:%s" % os.path.basename(a.judged),
                                 judged_total=n, mode=a.mode)
        calibration.save(cal, a.write)
        print("\nwrote %s\n%s" % (a.write, calibration.summary(cal)))
        print("NOTE: derived from judged detections ALONE — no library sweep is in this repo, so no "
              "label here carries a clean-content base rate.")
    return rc


if __name__ == "__main__":
    sys.exit(main())
