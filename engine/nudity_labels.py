"""Mapping NudeNet's 18 labels onto Discretion's categories and severities.

The 18 labels in ONNX class-id order, read from 640m.onnx's own `names` metadata (2026-09-22):
  0 FEMALE_GENITALIA_COVERED   1 FACE_FEMALE            2 BUTTOCKS_EXPOSED
  3 FEMALE_BREAST_EXPOSED      4 FEMALE_GENITALIA_EXPOSED  5 MALE_BREAST_EXPOSED
  6 ANUS_EXPOSED               7 FEET_EXPOSED            8 BELLY_COVERED
  9 FEET_COVERED              10 ARMPITS_COVERED        11 ARMPITS_EXPOSED
 12 FACE_MALE                 13 BELLY_EXPOSED          14 MALE_GENITALIA_EXPOSED
 15 ANUS_COVERED              16 FEMALE_BREAST_COVERED   17 BUTTOCKS_COVERED

Two things about this list drive the mapping. The covered/exposed pairing is INCOMPLETE — there is
no MALE_BREAST_COVERED and no MALE_GENITALIA_COVERED — so nothing may assume symmetry. And several
labels are anatomical rather than content (faces, covered bellies, covered feet); those exist to
locate a person, not to flag one, and carry severity 0 so they never become a moment.

Severity is 1-5. The tier thresholds below implement the table Adam settled on:
  exposed genitalia / breast / buttocks  -> masked at every tier
  covered or partial nudity              -> masked at G only
  male chest                             -> never masked
"""

import calibration

# The authoritative index order, matching the model's own `names` metadata. class_id indexes THIS.
ORDER = (
    "FEMALE_GENITALIA_COVERED",   # 0
    "FACE_FEMALE",                # 1
    "BUTTOCKS_EXPOSED",           # 2
    "FEMALE_BREAST_EXPOSED",      # 3
    "FEMALE_GENITALIA_EXPOSED",   # 4
    "MALE_BREAST_EXPOSED",        # 5
    "ANUS_EXPOSED",               # 6
    "FEET_EXPOSED",               # 7
    "BELLY_COVERED",              # 8
    "FEET_COVERED",               # 9
    "ARMPITS_COVERED",            # 10
    "ARMPITS_EXPOSED",            # 11
    "FACE_MALE",                  # 12
    "BELLY_EXPOSED",              # 13
    "MALE_GENITALIA_EXPOSED",     # 14
    "ANUS_COVERED",               # 15
    "FEMALE_BREAST_COVERED",      # 16
    "BUTTOCKS_COVERED",           # 17
)

# label -> severity 1-5, or 0 for "anatomical, never a moment"
SEVERITY = {
    "FEMALE_GENITALIA_EXPOSED": 5,
    "MALE_GENITALIA_EXPOSED": 5,
    "ANUS_EXPOSED": 5,
    "FEMALE_BREAST_EXPOSED": 4,
    "BUTTOCKS_EXPOSED": 4,
    "FEMALE_GENITALIA_COVERED": 3,
    "ANUS_COVERED": 3,
    "FEMALE_BREAST_COVERED": 2,
    "BUTTOCKS_COVERED": 2,
    "BELLY_EXPOSED": 1,
    "ARMPITS_EXPOSED": 1,
    "FEET_EXPOSED": 1,
    "MALE_BREAST_EXPOSED": 1,     # male chest: never masked at any tier (user-dictated)
    # anatomical, used to locate a person rather than to flag content
    "FACE_FEMALE": 0,
    "FACE_MALE": 0,
    "BELLY_COVERED": 0,
    "FEET_COVERED": 0,
    "ARMPITS_COVERED": 0,
}

# Label pairs that describe the SAME anatomy in mutually exclusive states. Per-class NMS keeps both
# — live-caught 2026-09-23, it returned FACE_FEMALE and FACE_MALE on the IDENTICAL box (128,86,70,70)
# — which would become two moments for one subject. Class-agnostic NMS (what nudenet does) avoids
# that but lets a face suppress a body label we care about, which is the reason per-class NMS exists
# at all. So: per-class NMS first, then suppress within these groups only.
MUTUALLY_EXCLUSIVE = (
    ("FACE_MALE", "FACE_FEMALE"),
    ("FEMALE_BREAST_EXPOSED", "FEMALE_BREAST_COVERED"),
    ("FEMALE_GENITALIA_EXPOSED", "FEMALE_GENITALIA_COVERED"),
    ("BUTTOCKS_EXPOSED", "BUTTOCKS_COVERED"),
    ("ANUS_EXPOSED", "ANUS_COVERED"),
    ("BELLY_EXPOSED", "BELLY_COVERED"),
    ("FEET_EXPOSED", "FEET_COVERED"),
    ("ARMPITS_EXPOSED", "ARMPITS_COVERED"),
)


def exclusive_group(label):
    """PURE. The mutually exclusive peers of `label`, including itself, or () if it has none."""
    for group in MUTUALLY_EXCLUSIVE:
        if label in group:
            return group
    return ()


# Labels that mean "a person is here" — used to seed a crop or a fallback region, never flagged.
PERSON_CONTEXT = ("FACE_FEMALE", "FACE_MALE", "BELLY_COVERED", "BELLY_EXPOSED",
                  "ARMPITS_COVERED", "ARMPITS_EXPOSED")

# Per-tier mask threshold for the nudity category.
TIER_THRESHOLD = {"G": 2, "PG": 4, "PG-13": 4}

# Per-class detection floors. nudenet hardcodes one 0.25 score threshold for all 18 classes pooled
# into a single NMS call; a content filter needs the opposite — high recall on the few labels that
# matter and no output at all on the rest.
# MEASURED, not chosen. Every number below the first three comes from calibrate.py run on 6,756
# frames of known-clean television (Phineas and Ferb, Brooklyn Nine-Nine, Parks and Recreation) and
# 7,393 frames of a known-positive episode, 2026-09-23. The floor for each class is set just above
# the median score of that class's false positives on the clean set, which is the point where the
# bulk of them fall away.
#
# What the old floors cost, measured: 381 false positives = 56.39 per 1,000 clean frames, of which
# FEMALE_BREAST_COVERED alone was 270 — 71% of every wrong card Adam would have had to dismiss.
# Two of the worst were classes masked at EVERY tier: BUTTOCKS_EXPOSED (24) and
# MALE_GENITALIA_EXPOSED (17), both firing on fully-clothed children's television.
#
# The three classes with no measurement keep their original permissive floors deliberately. They
# never fired once on the clean set, so there is nothing to tune, and they are the highest-severity
# classes in the table — the errors worth making there are false positives, which cost a dismissed
# card, not misses, which cost the whole point of the tool.
#
# Re-derivable for free: raw per-frame detections are the durable artefact, so changing any number
# here re-groups moments from cache and never re-runs inference.
SCORE_FLOOR = {
    "FEMALE_GENITALIA_EXPOSED": 0.15,   # no clean-set firings — unmeasured, left permissive
    "ANUS_EXPOSED": 0.15,               # no clean-set firings — unmeasured, left permissive
    "ANUS_COVERED": 0.30,               # no clean-set firings — unmeasured, left permissive
    "MALE_GENITALIA_EXPOSED": 0.36,     # was 0.15; 17 FPs, median 0.345
    "BUTTOCKS_EXPOSED": 0.30,           # was 0.18; 24 FPs, median 0.285
    "FEMALE_BREAST_EXPOSED": 0.24,      # was 0.18;  3 FPs, median 0.221
    "FEMALE_GENITALIA_COVERED": 0.59,   # was 0.30;  2 FPs, median 0.574
    "FEMALE_BREAST_COVERED": 0.50,      # was 0.35; 270 FPs, median 0.479 — the dominant source
    "BUTTOCKS_COVERED": 0.43,           # was 0.35; 17 FPs, median 0.406
    "FEET_EXPOSED": 0.45,               # was 0.40; 48 FPs, median 0.429 (severity 1, never masked)
}
DEFAULT_SCORE_FLOOR = 0.40      # everything else, including the anatomical labels


def severity(label):
    """PURE. 0 means the label is anatomical and must never become a moment."""
    return SEVERITY.get(label, 0)


# EVERY FUNCTION BELOW TAKES AN OPTIONAL CALIBRATION, and `None` reproduces the behaviour that
# existed before one could be supplied. That is not politeness to old tests: the table above is the
# honest default, and a machine that has never been calibrated must behave as it did rather than
# fall back to something more permissive. See engine/calibration.py for how a calibration is
# derived and why it is a file rather than an edit to SCORE_FLOOR.


def is_content(label, cal=None):
    """PURE. Would this label ever be worth showing Adam?

    A label the evidence turned OFF produces no moment at all. Expressing that as a very high floor
    would leave it firing occasionally with nobody able to say why — which is the failure
    MALE_GENITALIA_EXPOSED demonstrated at 0 true positives out of 32 judged across 8 titles."""
    if cal is not None and calibration.is_off(cal, label):
        return False
    return severity(label) > 0


def score_floor(label, cal=None):
    """PURE. The per-class confidence floor. Lower for the labels that matter, because a miss there
    is expensive and a false positive is one keystroke to dismiss."""
    built_in = SCORE_FLOOR.get(label, DEFAULT_SCORE_FLOOR)
    return built_in if cal is None else calibration.floor_for(cal, label, built_in)


def review_floor(label, cal=None):
    """PURE. The floor below which no moment is raised AT ALL. Not the floor that justifies a box.

    THE BUG THIS FIXES, live-caught 2026-09-24 on Mad Men S01E01. `group_detections` gated on
    `score_floor`, and on a calibrated machine that is the floor the solver picked to make a BOX
    safe — FEMALE_BREAST_EXPOSED resolved to 0.60 with the recorded reason "no judged false positive
    at or above this floor". A precision threshold was therefore deciding whether the moment EXISTED.
    Of 70 exposed-breast detections in that episode, 5 survived and 65 were discarded before anything
    could show them: 0.598 lost by two thousandths, and 0.554, 0.488, 0.447 and 0.444 with no moment
    anywhere near their frames. Meanwhile ARMPITS_EXPOSED, severity 1 and never masked, had a floor
    of 0.40 and raised fifteen cards. The app's one job is not to miss, and the number that decided
    what it showed had been chosen to make boxes clean (user-dictated: "it needs to find every single
    nudity or violence moment, no mistakes, but it can make mistakes on whether something not graphic
    is graphic").

    WHY THE BUILT-IN TABLE IS THE RECALL FLOOR, rather than something lower. Those numbers are
    themselves measured against clean content — FEMALE_BREAST_EXPOSED 0.24 is recorded as "was 0.18;
    3 FPs, median 0.221" — so they already sit just above where the label is demonstrably noise.
    Going under them would not buy recall, it would buy firings nobody can account for. Where the
    calibration's own rate floor is LOWER still, that wins: it is the same question asked with more
    evidence.

    BUDGET-FIRST IS UNCHANGED, byte for byte. A machine whose calibration predates the recall posture
    — which is every machine today, since the live file carries no `mode` at all — keeps the
    behaviour it was measured with. Lowering a floor silently under a posture nobody selected would
    be the mirror image of the bug above."""
    built_in = SCORE_FLOOR.get(label, DEFAULT_SCORE_FLOOR)
    if cal is None or calibration.mode_of(cal) != calibration.MODE_RECALL:
        return score_floor(label, cal)
    rate = calibration.rate_floor_for(cal, label)
    return built_in if rate is None else min(built_in, rate)


def masked_at(label, tier, cal=None):
    """PURE. Does `tier` mask this label by default?

    A "review" verdict does not mask unasked. BUTTOCKS_EXPOSED measured 43 true and 13 false by eye
    with EVERY false positive scoring at or above the lowest true one, so no floor separates them:
    it may raise a card, but a box it places on its own would be wrong about one time in five."""
    sev = severity(label)
    floor = TIER_THRESHOLD.get(tier, TIER_THRESHOLD["PG"])
    if sev <= 0 or sev < floor:
        return False
    return True if cal is None else calibration.may_mask(cal, label)


def suggested_decision(label, tier, cal=None):
    """PURE. What the profile pre-fills for a moment carrying this label.

    Adam confirms or overrides in review; this only decides what the card opens showing.

    TWO QUESTIONS, ASKED SEPARATELY. Whether the TIER counts this label at all is Adam's policy — a
    covered-nudity label is not a finding at PG and a card for it opens answered. Whether a label the
    tier does count opens as a box is the CALIBRATION's business, and under the recall-first posture the
    answer changed: a card that opens saying "doesn't count" on a label judged 43-true-of-100 is a
    pre-filled "no" on evidence that is often real. See calibration.opens_covered for the measurement
    and the argument. Under the budget posture this is byte-for-byte what it always was."""
    if not masked_at(label, tier, None):
        return "doesnt_count"
    # `blackout`, the whole screen: there is no partial cover since 2026-12-27. The scan then
    # turns it into Skip where nobody speaks during the moment (dialogue.annotate).
    if cal is None:
        return "blackout"
    return "blackout" if calibration.opens_covered(cal, label) else "doesnt_count"
