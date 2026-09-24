"""Turn a scan's raw detections into indexed contact sheets, so each flagged box can be JUDGED.

WHY THIS IS THE MISSING PIECE. Every calibration number so far compares a firing RATE on content
that should provoke the detector against the rate on content that should not. That measures whether
the detector distinguishes anything; it cannot measure whether any individual firing is right,
because a film containing nudity does not contain nudity in most of its frames. So a firing inside an
R-rated film is only PROBABLY true, the positive class is noisy, and every AUC computed from it is a
lower bound on something that was never quite the quantity of interest.

The clean side needs no labels — a G-rated film contains no nudity, so a firing in one is certainly
wrong. The positive side is the half that needs eyes. This module produces the artefact those eyes
read: one sheet per title, every candidate box cropped with context, scaled to a common cell,
stamped with its index and its claimed label. The verdict comes back as {index: true|false} and lands
in a label store keyed by the detection's own identity.

THE IDENTITY IS (set, frame, label, quantised box), not an index into a list. An index is only
meaningful against the exact detections.json that produced the sheet, and re-running a scan with a
different floor renumbers everything — which would silently re-point every verdict at a different
box. The box is quantised to three decimals before hashing because a re-scan at the same settings
reproduces coordinates to floating-point noise, not bit-exactly.

CANDIDATES ARE SPREAD ACROSS THE FILM, not taken in score order. The top twelve scores in a title are
routinely twelve consecutive sampled frames of one shot: one judgement repeated twelve times, which
teaches a veto nothing and wastes the whole sheet. `candidates` enforces a minimum frame gap and
falls back to filling from the remainder only when the gap cannot be satisfied.

AND THE CROP CARRIES CONTEXT. A box tight around a body part is genuinely ambiguous — swim shorts and
their absence differ mostly outside the box — so each cell is the box expanded by `MARGIN` of its
larger side and then letterboxed into a square cell, preserving aspect so nothing is judged from a
stretched image."""

import hashlib
import json
import os

CELL = 320
MARGIN = 0.9
MIN_FRAME_GAP = 48
DEFAULT_PER_LABEL = 16

# Labels worth a person's time. FACE_* and the COVERED classes are either irrelevant to masking or
# self-evidently not nudity, and putting them on a sheet spends attention to learn nothing.
JUDGED_LABELS = (
    "FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED",
    "BUTTOCKS_EXPOSED", "ANUS_EXPOSED",
)


def detection_id(set_name, det):
    """PURE. A stable 16-hex identity for one detection, independent of list position.

    Quantised to three decimals: a re-scan at the same settings reproduces box coordinates to
    floating-point noise, not bit-exactly, and an identity that changes under a re-scan silently
    re-points every verdict at a different box."""
    box = [round(float(v), 3) for v in (det.get("box") or [0, 0, 0, 0])]
    key = "%s|%s|%s|%s" % (set_name, int(det.get("frame", -1)), det.get("label") or "",
                           ",".join("%.3f" % v for v in box))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def candidates(detections, label, per_label=DEFAULT_PER_LABEL, min_score=0.0,
               min_frame_gap=MIN_FRAME_GAP):
    """PURE. Up to `per_label` detections of one label, spread across the film by frame.

    Highest score first WITHIN the spreading constraint, not globally: the top twelve scores in a
    title are routinely twelve consecutive sampled frames of one shot, which is one judgement
    repeated twelve times."""
    pool = sorted((d for d in detections or []
                   if d.get("label") == label and float(d.get("score") or 0.0) >= min_score),
                  key=lambda d: -float(d.get("score") or 0.0))
    picked, used = [], []
    for d in pool:
        f = int(d.get("frame", 0))
        if all(abs(f - u) >= min_frame_gap for u in used):
            picked.append(d)
            used.append(f)
            if len(picked) >= per_label:
                return picked
    for d in pool:                      # the gap could not be satisfied — fill rather than return
        if d not in picked:             # a half-empty sheet
            picked.append(d)
            if len(picked) >= per_label:
                break
    return picked


def crop_rect(box, width, height, margin=MARGIN):
    """PURE. (left, top, right, bottom) in pixels for a normalised [x, y, w, h] box, with context.

    Expanded by `margin` of the box's LARGER side on every edge, so a tall thin box gains real width
    instead of staying a sliver. Clamped to the frame, and never smaller than 8 px, because a box of
    a few pixels crops to nothing and the cell arrives blank with no indication why."""
    x, y, w, h = [float(v) for v in box]
    px, py = x * width, y * height
    pw, ph = max(1.0, w * width), max(1.0, h * height)
    pad = margin * max(pw, ph)
    left = max(0, int(round(px - pad)))
    top = max(0, int(round(py - pad)))
    right = min(int(width), int(round(px + pw + pad)))
    bottom = min(int(height), int(round(py + ph + pad)))
    if right - left < 8:
        right = min(int(width), left + 8)
        left = max(0, right - 8)
    if bottom - top < 8:
        bottom = min(int(height), top + 8)
        top = max(0, bottom - 8)
    return (left, top, right, bottom)


def grid_shape(n, columns=4):
    """PURE. (columns, rows) for n cells."""
    n = max(0, int(n))
    cols = min(columns, n) or 1
    return cols, (n + cols - 1) // cols


def build_sheet(set_dir, set_name, label, out_path, per_label=DEFAULT_PER_LABEL, min_score=0.0,
                cell=CELL, columns=4, margin=MARGIN, min_frame_gap=MIN_FRAME_GAP,
                source="detections.json"):
    """Write one contact sheet. Returns {"path", "cells": [{index, id, frame, score}], "why"}.

    Cells are stamped with their index and score on an opaque strip rather than drawn over the
    image, because white text on an unknown background is exactly the case where a label becomes
    unreadable at the moment it matters.

    `source` is the file in `set_dir` holding the rows to lay out, and it exists so a sheet can be
    built from something other than the detector's own output. propose.py writes a proposals.json in
    exactly this shape — {frame, label, score, box} with a full-frame box — because violence has no
    detector to propose from and the frames still have to be judged by the same machinery, into the
    same store, keyed by the same identity. One code path, two kinds of candidate."""
    det_path = os.path.join(set_dir, source)
    if not os.path.exists(det_path):
        # Checked BEFORE PIL is imported: a missing candidate file is the common case on a machine
        # that has not scanned that title, and it should report that rather than an ImportError from
        # a dependency it never needed.
        return {"path": None, "cells": [], "why": "no %s in %s" % (source, set_dir)}
    from PIL import Image, ImageDraw

    with open(det_path) as fh:
        data = json.load(fh)
    picks = candidates(data.get("detections") or [], label, per_label, min_score, min_frame_gap)
    if not picks:
        return {"path": None, "cells": [], "why": "no %s detections at or above %.2f"
                % (label, min_score)}
    picks.sort(key=lambda d: int(d.get("frame", 0)))

    strip = 18
    cols, rows = grid_shape(len(picks), columns)
    sheet = Image.new("RGB", (cols * cell, rows * (cell + strip)), (16, 16, 20))
    draw = ImageDraw.Draw(sheet)
    cells, missing = [], 0
    for i, d in enumerate(picks):
        fpath = os.path.join(set_dir, "frames", "%d.jpg" % int(d.get("frame", -1)))
        cx, cy = (i % cols) * cell, (i // cols) * (cell + strip)
        if not os.path.exists(fpath):
            missing += 1
            draw.text((cx + 6, cy + 6), "frame %s missing" % d.get("frame"), fill=(200, 80, 80))
        else:
            with Image.open(fpath) as im:
                im = im.convert("RGB")
                chip = im.crop(crop_rect(d.get("box") or [0, 0, 1, 1], im.width, im.height, margin))
            chip.thumbnail((cell, cell))
            sheet.paste(chip, (cx + (cell - chip.width) // 2, cy + (cell - chip.height) // 2))
        draw.rectangle([cx, cy + cell, cx + cell - 1, cy + cell + strip - 1], fill=(0, 0, 0))
        draw.text((cx + 4, cy + cell + 4),
                  "%d   %.2f   f%d" % (i + 1, float(d.get("score") or 0.0), int(d.get("frame", 0))),
                  fill=(235, 235, 235))
        cells.append({"index": i + 1, "id": detection_id(set_name, d),
                      "frame": int(d.get("frame", 0)), "score": round(float(d.get("score") or 0.0), 4),
                      "box": [round(float(v), 4) for v in (d.get("box") or [])]})
    sheet.save(out_path, quality=88)
    return {"path": out_path, "cells": cells,
            "why": "%d cell(s)%s" % (len(cells), ", %d frame(s) missing" % missing if missing else "")}


# ---- the label store -------------------------------------------------------------------------

def load_labels(path):
    """{id: {"true": bool, ...}} — an absent or unreadable store is empty, never an exception.

    A verification pass that dies because its own output file is half-written would lose every
    judgement made before it."""
    try:
        with open(path) as fh:
            d = json.load(fh)
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def record(store, set_name, label, cells, verdicts):
    """PURE-ish. Fold {index: bool} verdicts into `store`, returning (store, recorded, unknown).

    An index with no verdict is left ABSENT rather than written false. "Not judged" and "judged not
    nudity" are different facts, and merging them would train the veto to reject everything nobody
    got round to looking at."""
    by_index = {int(c["index"]): c for c in cells or []}
    recorded, unknown = 0, []
    for k, v in (verdicts or {}).items():
        i = int(k)
        c = by_index.get(i)
        if c is None:
            unknown.append(i)
            continue
        store[c["id"]] = {"true": bool(v), "set": set_name, "label": label,
                          "frame": c["frame"], "score": c["score"], "box": c.get("box") or []}
        recorded += 1
    return store, recorded, sorted(unknown)


def save_labels(path, store):
    """Atomic. A truncated store is indistinguishable from an empty one on the next load."""
    tmp = path + ".part"
    with open(tmp, "w") as fh:
        json.dump(store, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def label_rows(store, label=None):
    """PURE. [(id, y)] for training — 1 for a judged-true firing, 0 for a judged-false one.

    These are the only labels in the whole pipeline that are neither weak nor inferred."""
    return sorted((k, 1 if v.get("true") else 0) for k, v in (store or {}).items()
                  if label is None or v.get("label") == label)


def coverage(store, sets, labels=JUDGED_LABELS):
    """PURE. {label: {"sets": n, "true": n, "false": n}} — what has actually been judged.

    Reported per label AND per set count, because 400 judgements spread over 4 films is a different
    claim from 400 over 300, and only the second one generalises."""
    out = {}
    for lab in labels:
        rows = [v for v in (store or {}).values() if v.get("label") == lab]
        out[lab] = {"sets": len({v.get("set") for v in rows}),
                    "true": sum(1 for v in rows if v.get("true")),
                    "false": sum(1 for v in rows if not v.get("true"))}
    out["_sets_available"] = len(sets or [])
    return out
