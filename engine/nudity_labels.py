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
SCORE_FLOOR = {
    "FEMALE_GENITALIA_EXPOSED": 0.15,
    "MALE_GENITALIA_EXPOSED": 0.15,
    "ANUS_EXPOSED": 0.15,
    "FEMALE_BREAST_EXPOSED": 0.18,
    "BUTTOCKS_EXPOSED": 0.18,
    "FEMALE_GENITALIA_COVERED": 0.30,
    "ANUS_COVERED": 0.30,
    "FEMALE_BREAST_COVERED": 0.35,
    "BUTTOCKS_COVERED": 0.35,
}
DEFAULT_SCORE_FLOOR = 0.40      # everything else, including the anatomical labels


def severity(label):
    """PURE. 0 means the label is anatomical and must never become a moment."""
    return SEVERITY.get(label, 0)


def is_content(label):
    """PURE. Would this label ever be worth showing Adam?"""
    return severity(label) > 0


def score_floor(label):
    """PURE. The per-class confidence floor. Lower for the labels that matter, because a miss there
    is expensive and a false positive is one keystroke to dismiss."""
    return SCORE_FLOOR.get(label, DEFAULT_SCORE_FLOOR)


def masked_at(label, tier):
    """PURE. Does `tier` mask this label by default?"""
    sev = severity(label)
    floor = TIER_THRESHOLD.get(tier, TIER_THRESHOLD["PG"])
    return sev > 0 and sev >= floor


def suggested_decision(label, tier):
    """PURE. What the profile pre-fills for a moment carrying this label.

    Adam confirms or overrides in review; this only decides what the card opens showing."""
    return "black_box" if masked_at(label, tier) else "doesnt_count"
