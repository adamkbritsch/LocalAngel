"""The measured verdicts, in a form the detector actually reads.

WHY THIS FILE EXISTS. Everything in floors.py, verify.py and the library sweep produced a REPORT: a
table saying MALE_GENITALIA_EXPOSED is off, FEMALE_BREAST_EXPOSED masks at 0.60, BUTTOCKS_EXPOSED may
raise a card but not place a box. Meanwhile the live detector went on reading nudity_labels.SCORE_FLOOR
— a hand-set table derived from 6,756 clean frames and one positive episode — so none of it changed
what the app flags. A measurement that does not reach the thing it measured is a document, not a
calibration.

THE FILE IS THE SEAM, deliberately, rather than editing SCORE_FLOOR in place. Three reasons, and the
third is the one that matters most.

  1. The hand-set table is still the honest default. A machine with no calibration file must behave
     exactly as it did before, not fall back to something permissive.
  2. Re-deriving is free. Raw per-frame detections are the durable artefact, so a new calibration
     re-groups moments from cache and never re-runs inference — the same guarantee that lets a
     threshold change cost nothing.
  3. The verdicts are PROVENANCED. Each carries how it was reached and how much evidence stood
     behind it, so a floor can be argued with later. A bare number in a source file cannot be, and
     the numbers in SCORE_FLOOR are already a generation out of date with no way to tell from
     reading them.

OFF IS NOT A HIGH FLOOR. A label the evidence turned off contributes nothing: it produces no moment
at all. Expressing that as a threshold of 0.99 would leave it firing occasionally with nobody able to
say why, which is exactly the failure MALE_GENITALIA_EXPOSED demonstrated — a quiet label still
covers a child's face in a G-rated film now and then.
"""

import json
import os

# floors.py owns the posture and the ladder; this file only persists what it decided. The dependency
# runs one way and cannot cycle: floors.py imports nothing but argparse, json, os and sys, deliberately,
# so that the evidence arithmetic can never be justified by the table it is meant to replace.
import floors

SCHEMA_VERSION = 1
DEFAULT_NAME = "calibration.json"

VERDICTS = ("mask", "review", "off", "unmeasured")

# THE SCHEMA IS NOT BUMPED FOR THE MODE KEY, and that is a decision rather than an oversight. `load`
# refuses any document whose schema is not SCHEMA_VERSION, so bumping it would make the calibration
# already sitting in ~/.expurgate unreadable — and the fallback is the built-in table, which means
# Adam's machine would silently revert to floors nobody has measured against since, on the first run
# after a deploy. A missing "mode" key reads as the budget posture, which is exactly what every
# calibration written before this key existed was.
MODE_BUDGET = floors.MODE_BUDGET
MODE_RECALL = floors.MODE_RECALL


def calibration_path(state_dir):
    return os.path.join(state_dir, DEFAULT_NAME)


def derive(solution, source="", judged_total=None, mode=MODE_BUDGET):
    """PURE. A calibration from a floors.solve / floors.prefer_judged / floors.solve_judged solution.

    Keeps the WHY verbatim. A floor whose reasoning is lost cannot be revisited, and this project
    has already revised its floors twice on evidence that arrived later.

    A RECALL-FIRST CALIBRATION CONTAINING AN "off" VERDICT IS A BUG, so it raises here instead of
    being written. The posture's single guarantee is that nothing is ever dropped silently, and "off"
    is the one verdict that drops; a solver that produced both is inconsistent with itself, and the
    only way to find that out at the far end would be a film that came back clean."""
    floors.check_mode(mode)
    labels = {}
    for label, v in (solution or {}).items():
        verdict = v.get("verdict")
        if verdict not in VERDICTS:
            continue
        if mode == MODE_RECALL and verdict == "off":
            raise ValueError("%s resolved to \"off\" under the recall-first posture, which may not "
                             "drop a label: %s" % (label, v.get("why") or "no reason recorded"))
        labels[label] = {
            "verdict": verdict,
            "floor": (None if v.get("floor") is None else round(float(v["floor"]), 4)),
            "why": v.get("why") or "",
            "judged": (v.get("judged") or {}).get("why") or "",
            "rate_floor": v.get("rate_floor"),
        }
    return {"schema": SCHEMA_VERSION, "source": source, "judged_total": judged_total,
            "mode": mode, "labels": labels}


def save(cal, path):
    """Atomic. A half-written calibration read as a partial one would silently disable labels."""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as fh:
        json.dump(cal, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def load(path):
    """(cal, reason). A missing file is (None, why) and the caller keeps the built-in table.

    NOT an exception and NOT an empty calibration: an empty one would read as "every label
    unmeasured" and, depending on how a caller treats that, could disable the detector entirely on a
    machine that simply had not been calibrated yet."""
    try:
        with open(path) as fh:
            cal = json.load(fh)
    except FileNotFoundError:
        return None, "no calibration at %s — using the built-in floors" % path
    except (OSError, ValueError) as e:
        return None, "unreadable calibration (%s) — using the built-in floors" % e
    if not isinstance(cal, dict) or cal.get("schema") != SCHEMA_VERSION:
        return None, ("calibration is schema %r, not %d — using the built-in floors"
                      % ((cal or {}).get("schema") if isinstance(cal, dict) else None,
                         SCHEMA_VERSION))
    if not isinstance(cal.get("labels"), dict):
        return None, "calibration has no labels — using the built-in floors"
    return cal, "ok"


def entry(cal, label):
    """PURE. One label's verdict, or None when the calibration says nothing about it.

    A label absent from the calibration is NOT off. The calibration only speaks about labels it
    measured, and the detector has eighteen."""
    if not cal:
        return None
    e = (cal.get("labels") or {}).get(label)
    return e if isinstance(e, dict) else None


def mode_of(cal):
    """PURE. Which posture this calibration was derived under.

    A document with no "mode" key is a budget-first calibration: it was written before the key existed
    and every verdict in it was reached by asking how many spurious cards a person would tolerate."""
    m = (cal or {}).get("mode")
    return m if m in (MODE_BUDGET, MODE_RECALL) else MODE_BUDGET


def is_off(cal, label):
    """PURE. Has the evidence turned this label off entirely?

    "unmeasured" is NOT off. It is an admission that the data cannot support a claim, and disabling
    a label on that basis would silently drop whatever it was going to find.

    A RECALL-FIRST CALIBRATION CAN NEVER ANSWER YES. derive() refuses to write an "off" verdict under
    that posture, so this is belt and braces against a hand-edited file — and when the two disagree the
    MODE wins, because the mode is a guarantee about the whole document ("nothing is dropped") while a
    verdict is one datum inside it. Getting that precedence the other way round would let one edited
    line reintroduce the exact failure the posture exists to prevent, and the symptom would be a film
    that came back clean."""
    if mode_of(cal) == MODE_RECALL:
        return False
    e = entry(cal, label)
    return bool(e) and e.get("verdict") == "off"


def may_mask(cal, label):
    """PURE. May this label place a box without being asked?

    True when the calibration is silent, because the built-in table is the default and a machine
    that has never been calibrated must behave as it did before."""
    e = entry(cal, label)
    if not e:
        return True
    return e.get("verdict") == "mask"


def opens_covered(cal, label, tier_masks=True):
    """PURE. What should the card OPEN showing — a box, or "doesn't count"?

    Distinct from may_mask, which asks whether the tier may place a box with nobody looking. This asks
    what the reviewer's default answer is, and under recall-first the two come apart.

    Budget-first: the same answer as may_mask, unchanged. A "review" label opens dismissed.

    Recall-first: any label that still fires opens COVERED. A card that opens saying "doesn't count" is
    the off verdict wearing a different hat — it hands the adjudicator a pre-filled "no" on a moment the
    evidence says is often real, and a skim or a bulk accept then drops it with no trace. Measured:
    BUTTOCKS_EXPOSED is 43 true of 100 judged, and on Adam's live calibration every one of those cards
    opens pre-suggesting "doesn't count". Under a posture whose premise is that a false box costs one
    keystroke and a miss costs the whole point of the tool, the default must lean the other way."""
    if not tier_masks:
        return False
    if mode_of(cal) == MODE_RECALL:
        return not is_off(cal, label)
    return may_mask(cal, label)


def floor_for(cal, label, default):
    """PURE. The calibrated floor, or `default` when the calibration is silent or has none."""
    e = entry(cal, label)
    if not e or e.get("floor") is None:
        return default
    return float(e["floor"])


def rate_floor_for(cal, label, default=None):
    """PURE. The RATE-derived floor — the threshold at which the label stops being indistinguishable
    from how often it fires on certified-clean content.

    A DIFFERENT QUESTION TO `floor_for`, and conflating them is what cost this project its recall.
    `floor_for` returns the floor the solver chose to make a BOX safe: on Adam's live calibration
    FEMALE_BREAST_EXPOSED resolved to 0.60 with the reason "no judged false positive at or above
    this floor" — a precision threshold, by construction. The rate floor answers the weaker and
    earlier question of where the signal begins at all. Review wants the second; a box wants the
    first."""
    e = entry(cal, label)
    if not e or e.get("rate_floor") is None:
        return default
    return float(e["rate_floor"])


def summary(cal):
    """PURE. One line per verdict class, for preflight and the log."""
    if not cal:
        return "no calibration — built-in floors"
    by = {}
    for label, e in (cal.get("labels") or {}).items():
        by.setdefault(e.get("verdict"), []).append(label)
    bits = []
    for v in VERDICTS:
        if by.get(v):
            bits.append("%s: %s" % (v, ", ".join(sorted(by[v]))))
    n = cal.get("judged_total")
    # THE POSTURE IS NAMED FIRST, because "review" means two different things under the two modes and a
    # line that reports verdicts without the mode cannot be acted on. Under recall-first it also says
    # the thing a reader will otherwise assume is missing: no label is off.
    head = ("%s-first calibration" % mode_of(cal)
            + ("" if n is None else " from %d judged detection(s)" % n))
    return head + " — " + "; ".join(bits) if bits else head + " — empty"
