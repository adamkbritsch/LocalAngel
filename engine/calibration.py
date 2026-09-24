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

SCHEMA_VERSION = 1
DEFAULT_NAME = "calibration.json"

VERDICTS = ("mask", "review", "off", "unmeasured")


def calibration_path(state_dir):
    return os.path.join(state_dir, DEFAULT_NAME)


def derive(solution, source="", judged_total=None):
    """PURE. A calibration from a floors.solve / floors.prefer_judged solution.

    Keeps the WHY verbatim. A floor whose reasoning is lost cannot be revisited, and this project
    has already revised its floors twice on evidence that arrived later."""
    labels = {}
    for label, v in (solution or {}).items():
        verdict = v.get("verdict")
        if verdict not in VERDICTS:
            continue
        labels[label] = {
            "verdict": verdict,
            "floor": (None if v.get("floor") is None else round(float(v["floor"]), 4)),
            "why": v.get("why") or "",
            "judged": (v.get("judged") or {}).get("why") or "",
            "rate_floor": v.get("rate_floor"),
        }
    return {"schema": SCHEMA_VERSION, "source": source, "judged_total": judged_total,
            "labels": labels}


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


def is_off(cal, label):
    """PURE. Has the evidence turned this label off entirely?

    "unmeasured" is NOT off. It is an admission that the data cannot support a claim, and disabling
    a label on that basis would silently drop whatever it was going to find."""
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


def floor_for(cal, label, default):
    """PURE. The calibrated floor, or `default` when the calibration is silent or has none."""
    e = entry(cal, label)
    if not e or e.get("floor") is None:
        return default
    return float(e["floor"])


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
    head = "calibration" + ("" if n is None else " from %d judged detection(s)" % n)
    return head + " — " + "; ".join(bits) if bits else head + " — empty"
