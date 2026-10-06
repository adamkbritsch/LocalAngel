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
                      # WHICH VIEW SAW IT. A detection from the person-crop tier and one from the whole
                      # frame are different evidence about the same detector, and the judged store had
                      # no way to tell them apart — so a re-judging pass could not answer the question
                      # it exists to answer ("did the crop tier change anything?") even after somebody
                      # had done the work. worker/lib/persons.py tags every detection with its tier;
                      # this carries the tag the rest of the way. Absent means "frame", which is what
                      # every judgement made before the tier existed was.
                      "tier": d.get("tier") or "frame",
                      "box": [round(float(v), 4) for v in (d.get("box") or [])]})
    sheet.save(out_path, quality=88)
    return {"path": out_path, "cells": cells,
            "why": "%d cell(s)%s" % (len(cells), ", %d frame(s) missing" % missing if missing else "")}


# ---- zoom: judging-grade renders ----------------------------------------------------------------
#
# A CONTACT SHEET IS FOR FINDING, NOT FOR JUDGING. build_sheet crops the 640-wide INFERENCE frames
# into 160-pixel cells, so a detection a few dozen pixels across on a 3840 frame arrives as a dozen
# pixels, and a gore candidate — a whole frame — arrives as a postage stamp where a wound is two
# pixels of red. Judged 2026-10-05: six of 48 cells on one sheet could not be read at all, and male
# chest versus female breast — the exact distinction FEMALE_BREAST_EXPOSED turns on — was guesswork
# until the same cells were rendered from the native-resolution DETAIL frame. This renders those.
#
# DETAIL FIRST. A person-tier scan's boxes were computed on the detail frame ("Both tiers read the
# SAME image", run_detect), so detail is both the sharper picture and the one the box belongs to;
# the inference frame is used only when a scan wrote no detail stream.

ZOOM_WIDTH = 900
ZOOM_PER_PAGE = 12
# A box covering this much of both axes is a whole-frame candidate (propose.py writes [0,0,1,1]):
# render the frame, do not crop it.
FULL_FRAME = 0.98


def zoom_rect(box, w, h, context=3.0, min_frac=0.25):
    """PURE. (x0, y0, x1, y1) pixels: a square around `box` (frame-normalised) with context.

    Three times the box, and never under a quarter of the frame height, so the reader sees what the
    region belongs to — a crop that is all skin cannot be told apart from any other crop that is all
    skin. Clamped to the frame, so near an edge it is simply smaller."""
    bx, by, bw, bh = [float(v) for v in (box or [0, 0, 1, 1])]
    if bw >= FULL_FRAME and bh >= FULL_FRAME:
        return (0, 0, w, h)
    x0, y0, x1, y1 = bx * w, by * h, (bx + bw) * w, (by + bh) * h
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    side = max(context * max(x1 - x0, y1 - y0), min_frac * h)
    return (int(max(0, cx - side / 2)), int(max(0, cy - side / 2)),
            int(min(w, cx + side / 2)), int(min(h, cy + side / 2)))


def build_zoom(set_dir, cells, out_path, label="", width=ZOOM_WIDTH, cols=None):
    """Render `cells` (from a .cells.json) large, from the detail stream. Returns (path, missing)."""
    from PIL import Image, ImageDraw
    full = all((c.get("box") or [0, 0, 1, 1])[2] >= FULL_FRAME and
               (c.get("box") or [0, 0, 1, 1])[3] >= FULL_FRAME for c in cells)
    cols = cols or (2 if full else 3)
    strip = 22
    tiles, missing = [], 0
    for c in cells:
        frame = int(c.get("frame", -1))
        path = os.path.join(set_dir, "detail", "%d.jpg" % frame)
        if not os.path.exists(path):
            path = os.path.join(set_dir, "frames", "%d.jpg" % frame)
        if not os.path.exists(path):
            missing += 1
            tile = Image.new("RGB", (width, width // 2), (40, 16, 16))
        else:
            with Image.open(path) as im:
                im = im.convert("RGB")
                x0, y0, x1, y1 = zoom_rect(c.get("box"), im.width, im.height)
                tile = im.crop((x0, y0, x1, y1))
                box = c.get("box") or [0, 0, 1, 1]
                if not (box[2] >= FULL_FRAME and box[3] >= FULL_FRAME):
                    d = ImageDraw.Draw(tile)
                    bx0, by0 = box[0] * im.width - x0, box[1] * im.height - y0
                    d.rectangle([bx0, by0, bx0 + box[2] * im.width, by0 + box[3] * im.height],
                                outline=(255, 230, 0), width=max(2, im.width // 900))
            s = float(width) / tile.width
            tile = tile.resize((width, max(1, int(tile.height * s))))
        canvas = Image.new("RGB", (width, tile.height + strip), (16, 16, 20))
        canvas.paste(tile, (0, 0))
        ImageDraw.Draw(canvas).text(
            (6, tile.height + 5), "%d   %.2f   %s   f%d   %s"
            % (int(c.get("index", 0)), float(c.get("score") or 0.0), c.get("tier") or "frame",
               frame, label), fill=(235, 235, 235))
        tiles.append(canvas)
    if not tiles:
        return None, missing
    row_h = []
    for r in range(0, len(tiles), cols):
        row_h.append(max(t.height for t in tiles[r:r + cols]))
    page = Image.new("RGB", (cols * width, sum(row_h)), (16, 16, 20))
    y = 0
    for ri, r in enumerate(range(0, len(tiles), cols)):
        for ci, t in enumerate(tiles[r:r + cols]):
            page.paste(t, (ci * width, y))
        y += row_h[ri]
    page.save(out_path, quality=90)
    return out_path, missing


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


def record(store, set_name, label, cells, verdicts, judge="human", title=None):
    """PURE-ish. Fold {index: bool} verdicts into `store`, returning (store, recorded, unknown).

    An index with no verdict is left ABSENT rather than written false. "Not judged" and "judged not
    nudity" are different facts, and merging them would train the veto to reject everything nobody
    got round to looking at.

    `judge` records WHO looked. Until 2026-10-05 every judgement was Adam's eyes, so the field did
    not exist; then he asked Claude to judge sheets he could not display, and a store that cannot
    tell the two apart would let a model's reading of a contact sheet pass as ground truth with no
    way to audit or exclude it later. A record without the field is read as "human", which is
    what every one of them was.

    `title` is WHICH FILM, as distinct from which scan of it (`set`). The calibration's
    several-titles rule counts these, and two scans of one episode must count once. Absent means
    the set name, which is right for every record written before the field existed."""
    by_index = {int(c["index"]): c for c in cells or []}
    recorded, unknown = 0, []
    for k, v in (verdicts or {}).items():
        i = int(k)
        c = by_index.get(i)
        if c is None:
            unknown.append(i)
            continue
        store[c["id"]] = {"true": bool(v), "set": set_name, "label": label,
                          "frame": c["frame"], "score": c["score"], "box": c.get("box") or [],
                          "tier": c.get("tier") or "frame", "judge": judge,
                          "title": title or set_name}
        recorded += 1
    return store, recorded, sorted(unknown)


def title_of(set_dir, override=None):
    """The film a scan directory is OF: its map's fingerprint, else None.

    Fingerprint rather than file name for the reason train_probe groups by it: a rename on the NAS
    must not look like a different film. A slice with no map of its own (a hand-built training
    set) has to be told with --title."""
    if override:
        return override
    d = os.path.join(set_dir, "maps")
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.endswith(".json"):
                return os.path.splitext(name)[0]
    return None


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
    """PURE. {label: {"sets": n, "true": n, "false": n, "by_tier": {...}}} — what has been judged.

    Reported per label AND per set count, because 400 judgements spread over 4 films is a different
    claim from 400 over 300, and only the second one generalises.

    AND PER TIER, because the whole reason to re-judge anything is that the detector changed. Every
    judgement in the store today came from a whole frame letterboxed to 640 px, before the person-crop
    tier existed; a count that pools the two would make the new evidence invisible inside the old."""
    out = {}
    for lab in labels:
        rows = [v for v in (store or {}).values() if v.get("label") == lab]
        by_tier = {}
        for v in rows:
            t = by_tier.setdefault(v.get("tier") or "frame", {"true": 0, "false": 0})
            t["true" if v.get("true") else "false"] += 1
        by_judge = {}
        for v in rows:
            j = by_judge.setdefault(v.get("judge") or "human", {"true": 0, "false": 0})
            j["true" if v.get("true") else "false"] += 1
        out[lab] = {"sets": len({v.get("set") for v in rows}),
                    "true": sum(1 for v in rows if v.get("true")),
                    "false": sum(1 for v in rows if not v.get("true")),
                    "by_tier": by_tier, "by_judge": by_judge}
    out["_sets_available"] = len(sets or [])
    return out


# ---- the judging loop, as a command line ------------------------------------------------------
#
# WHY THIS WAS MISSING AND WHY IT MATTERS. Everything above has been driven by hand: 363 detections
# were judged into engine/judged_labels.json and nothing in the repo could build the sheet they were
# read from or record the verdicts that came back. That is why the store had no reader either (floors.py
# only grew one on 2026-09-24), and it is the reason two separate pieces of work are blocked on the
# same missing tool:
#
#   - The nudity calibration is stale against its own detector. Every one of those 363 judgements was
#     made on whole frames at 640 px, before the person-crop tier existed, so the two labels turned
#     off were judged on a detector that no longer runs. Re-judging needs a sheet.
#   - The violence probe has never been trained because nothing proposed a frame to label. propose.py
#     now proposes them. Judging them needs the same sheet.
#
# THE STORE DEFAULTS TO THE ONE IN THIS REPO, deliberately. engine/judged_labels.json is checked in
# because it IS the project's evidence — the only frame-level ground truth there is — and a judging
# pass that lands in ~/.expurgate instead would leave the repo's copy slowly diverging from what was
# actually looked at, with every number derived from it quietly out of date. Appending here means
# `git diff` shows exactly what a session of judging added.
#
# AN INDEX WITH NO VERDICT STAYS ABSENT, and the CLI cannot be talked out of it. `--rest-false` is
# opt-in and the report always says how many cells were left unjudged, because "nobody looked at this"
# and "somebody looked and it was not nudity" are different facts and merging them would train a veto
# to reject whatever nobody got round to.

DEFAULT_STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judged_labels.json")


def cells_path(sheet_path):
    """PURE. Where a sheet's own cell index lives, beside it.

    The sheet is a JPEG of numbered cells and the verdicts come back as numbers, so something has to
    remember which detection each number was. An index into a re-read detections.json will not do it:
    re-running a scan at a different floor renumbers everything, which is the whole reason
    detection_id exists."""
    return os.path.splitext(sheet_path)[0] + ".cells.json"


def save_cells(sheet_path, set_name, label, cells, source="detections.json"):
    """Atomic. The sheet's index, written beside the image it describes."""
    doc = {"sheet": os.path.basename(sheet_path), "set": set_name, "label": label,
           "source": source, "cells": list(cells or [])}
    path = cells_path(sheet_path)
    tmp = path + ".part"
    with open(tmp, "w") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(tmp, path)
    return path


def load_cells(sheet_path):
    """(doc, why). A sheet whose index is missing can no longer be judged, and says so."""
    path = cells_path(sheet_path)
    try:
        with open(path) as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return None, ("no cell index at %s — the sheet was built by something that did not write one, "
                      "so its numbers cannot be resolved to detections" % path)
    except (OSError, ValueError) as e:
        return None, "unreadable cell index (%s)" % e
    if not isinstance(doc, dict) or not doc.get("cells"):
        return None, "the cell index at %s has no cells" % path
    return doc, "ok"


def parse_indices(text, cells=None):
    """PURE. ("1,3,5-8" , cells) -> (indices, unknown). Ranges because a sheet is read in runs.

    `unknown` is every number that is not on the sheet, reported rather than ignored: a typo'd index
    on a 48-cell sheet is otherwise a verdict recorded against nothing, and the count would still look
    right."""
    out, unknown = [], []
    known = {int(c["index"]) for c in (cells or [])} if cells else None
    for chunk in str(text or "").replace(" ", "").split(","):
        if not chunk:
            continue
        try:
            if "-" in chunk.lstrip("-"):
                a, b = chunk.split("-", 1)
                lo, hi = int(a), int(b)
                got = list(range(min(lo, hi), max(lo, hi) + 1))
            else:
                got = [int(chunk)]
        except ValueError:
            unknown.append(chunk)
            continue
        for i in got:
            if known is not None and i not in known:
                unknown.append(str(i))
            elif i not in out:
                out.append(i)
    return out, unknown


def changed_verdicts(store, cells, verdicts):
    """PURE. [(index, was, now)] for cells this pass would FLIP.

    A re-judge is legitimate — that is what a new sheet on the same title is for — but flipping forty
    verdicts silently changes the evidence every floor in this project is derived from. Naming them is
    the difference between a correction and a quiet rewrite."""
    by_index = {int(c["index"]): c for c in cells or []}
    out = []
    for k, v in (verdicts or {}).items():
        c = by_index.get(int(k))
        if not c:
            continue
        old = (store or {}).get(c.get("id"))
        if old is not None and bool(old.get("true")) != bool(v):
            out.append((int(k), bool(old.get("true")), bool(v)))
    return sorted(out)


def labels_in(set_dir, source="detections.json"):
    """PURE-ish. The distinct labels a candidate file actually contains, in frequency order.

    So one command works for a detector's output and for propose.py's, without being told which: a
    proposals file carries one concept, a scan's detections carry up to eighteen labels of which only
    five are ever worth a person's time."""
    path = os.path.join(set_dir, source)
    try:
        with open(path) as fh:
            rows = (json.load(fh) or {}).get("detections") or []
    except (OSError, ValueError):
        return []
    counts = {}
    for d in rows:
        lb = d.get("label")
        if lb:
            counts[lb] = counts.get(lb, 0) + 1
    return [lb for lb, _n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def main(argv=None):
    """sheet | record | coverage. The judging loop, with nothing hand-driven left in it."""
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="Build sheets of flagged frames and record verdicts")
    sub = ap.add_subparsers(dest="cmd")

    s = sub.add_parser("sheet", help="render contact sheets for one scan")
    s.add_argument("set_dir")
    s.add_argument("--label", action="append", default=None,
                   help="repeatable; default is every label the candidate file contains that is "
                        "worth a person's time")
    s.add_argument("--source", default="detections.json",
                   help="the candidate file inside the scan directory (propose.py writes "
                        "proposals.json)")
    s.add_argument("--out", default=None, help="where to write the sheets (default: the scan dir)")
    s.add_argument("--per-label", type=int, default=DEFAULT_PER_LABEL)
    s.add_argument("--min-score", type=float, default=0.0)
    s.add_argument("--all-labels", action="store_true",
                   help="include labels outside verify.JUDGED_LABELS, which are either irrelevant to "
                        "masking or self-evidently not nudity")

    r = sub.add_parser("record", help="record the verdicts read off one sheet")
    r.add_argument("sheet", help="the sheet image; its .cells.json must sit beside it")
    r.add_argument("--true", dest="yes", default="", help="indices that ARE real, e.g. 1,4,9-12")
    r.add_argument("--false", dest="no", default="", help="indices that are NOT")
    r.add_argument("--rest-false", action="store_true",
                   help="every cell not named above is false. Only after looking at the whole sheet: "
                        "an unjudged cell must stay unjudged, never become a negative by default.")
    r.add_argument("--store", default=DEFAULT_STORE)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--title", default=None,
                   help="the film this sheet is OF, when its set dir has no map (default: the map's "
                        "fingerprint, else the set name)")
    r.add_argument("--judge", default="human", choices=["human", "claude"],
                   help="who looked at the sheet. Recorded on every verdict so a model's reading "
                        "can always be told apart from Adam's, audited, or excluded")

    z = sub.add_parser("zoom", help="render a sheet's cells large from the detail stream, to judge")
    z.add_argument("sheet", help="the sheet image; its .cells.json must sit beside it")
    z.add_argument("--cells", default="", help="indices to render, e.g. 1,4,9-12 (default: all)")
    z.add_argument("--set-dir", default=None, help="scan dir holding detail/ (default: the sheet's)")
    z.add_argument("--per-page", type=int, default=ZOOM_PER_PAGE)
    z.add_argument("--width", type=int, default=ZOOM_WIDTH)

    c = sub.add_parser("coverage", help="what has been judged, per label and per title")
    c.add_argument("--store", default=DEFAULT_STORE)

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2

    if a.cmd == "sheet":
        set_name = os.path.basename(a.set_dir.rstrip("/"))
        out_dir = a.out or a.set_dir
        labels = a.label or labels_in(a.set_dir, a.source)
        if not a.label and not a.all_labels:
            # DROP A LABEL ONLY IF IT IS A DETECTOR LABEL NOT WORTH JUDGING. Filtering to
            # JUDGED_LABELS alone was wrong in two directions at once: a proposals file carrying
            # `gore` was emptied and only restored by a fallback, and a file carrying `gore` beside a
            # nudity label lost the gore silently. A concept is not a NudeNet label and this list has
            # nothing to say about it.
            import nudity_labels
            labels = [lb for lb in labels
                      if lb in JUDGED_LABELS or lb not in nudity_labels.ORDER]
        if not labels:
            print("no candidates in %s/%s" % (a.set_dir, a.source))
            return 1
        os.makedirs(out_dir, exist_ok=True)
        made = 0
        for lb in labels:
            out = os.path.join(out_dir, "sheet_%s_%s.jpg" % (set_name, lb))
            rep = build_sheet(a.set_dir, set_name, lb, out, per_label=a.per_label,
                              min_score=a.min_score, source=a.source)
            if not rep.get("path"):
                print("%-26s %s" % (lb, rep.get("why")))
                continue
            save_cells(out, set_name, lb, rep["cells"], a.source)
            made += 1
            print("%-26s %s -> %s" % (lb, rep["why"], out))
        if not made:
            return 1
        print("\nLook at each sheet, then record what is real:")
        print("  python3 engine/verify.py record <sheet.jpg> --true 1,4,9-12 --rest-false")
        print("An index you do not name stays UNJUDGED, which is not the same as judged false.")
        return 0

    if a.cmd == "zoom":
        doc, why = load_cells(a.sheet)
        if not doc:
            print(why)
            return 1
        cells = doc["cells"]
        if a.cells:
            want, bad = parse_indices(a.cells, cells)
            if bad:
                print("not on this sheet: %s" % ", ".join(sorted(set(bad))))
                return 1
            cells = [c for c in cells if int(c["index"]) in set(want)]
        set_dir = a.set_dir or os.path.dirname(os.path.abspath(a.sheet))
        stem = os.path.splitext(os.path.abspath(a.sheet))[0]
        per = max(1, int(a.per_page))
        for p in range(0, len(cells), per):
            out = "%s.zoom-%d.jpg" % (stem, p // per + 1)
            path, missing = build_zoom(set_dir, cells[p:p + per], out, doc.get("label") or "",
                                       a.width)
            print("%s  cells %s%s" % (path, ",".join(str(c["index"]) for c in cells[p:p + per]),
                                      "  (%d frame(s) missing)" % missing if missing else ""))
        return 0

    if a.cmd == "record":
        doc, why = load_cells(a.sheet)
        if not doc:
            print(why)
            return 1
        cells = doc["cells"]
        yes, bad_yes = parse_indices(a.yes, cells)
        no, bad_no = parse_indices(a.no, cells)
        if bad_yes or bad_no:
            # Refused rather than partially applied: a typo'd index means the person was reading a
            # different sheet, and the safe assumption is that the rest of the line is wrong too.
            print("not on this sheet: %s" % ", ".join(sorted(set(bad_yes + bad_no))))
            return 1
        overlap = sorted(set(yes) & set(no))
        if overlap:
            print("%s named both true and false" % ", ".join(str(i) for i in overlap))
            return 1
        verdicts = {i: True for i in yes}
        verdicts.update({i: False for i in no})
        if a.rest_false:
            for c in cells:
                verdicts.setdefault(int(c["index"]), False)
        if not verdicts:
            print("nothing to record — name some indices with --true / --false, or --rest-false")
            return 1
        store = load_labels(a.store)
        flips = changed_verdicts(store, cells, verdicts)
        store, recorded, unknown = record(
            store, doc["set"], doc["label"], cells, verdicts, judge=a.judge,
            title=title_of(os.path.dirname(os.path.abspath(a.sheet)), a.title))
        unjudged = len(cells) - len(verdicts)
        print("%s / %s: %d recorded (%d true, %d false), %d left unjudged"
              % (doc["set"], doc["label"], recorded, sum(1 for v in verdicts.values() if v),
                 sum(1 for v in verdicts.values() if not v), unjudged))
        for i, was, now in flips:
            print("  cell %d CHANGED: %s -> %s" % (i, was, now))
        if a.dry_run:
            print("dry run — %s not written" % a.store)
            return 0
        save_labels(a.store, store)
        print("store now holds %d judgement(s): %s" % (len(store), a.store))
        return 0

    store = load_labels(a.store)
    if not store:
        print("no judgements in %s" % a.store)
        return 1
    sets = sorted({v.get("set") for v in store.values() if v.get("set")})
    cov = coverage(store, sets)
    print("%d judgement(s) over %d set(s) in %s" % (len(store), len(sets), a.store))
    print("%-26s %6s %6s %6s  %-34s %s" % ("label", "true", "false", "sets", "by tier", "by judge"))
    for lb in JUDGED_LABELS:
        row = cov.get(lb) or {}
        print("%-26s %6d %6d %6d  %-34s %s" % (lb, row.get("true", 0), row.get("false", 0),
                                               row.get("sets", 0), _tier_text(row.get("by_tier")),
                                               _tier_text(row.get("by_judge"))))
    other = sorted({v.get("label") for v in store.values()} - set(JUDGED_LABELS) - {None})
    for lb in other:
        rows = [v for v in store.values() if v.get("label") == lb]
        sub = coverage(store, sets, labels=[lb])[lb]
        print("%-26s %6d %6d %6d  %s" % (lb, sub["true"], sub["false"], sub["sets"],
                                         _tier_text(sub["by_tier"])))
    if all((cov.get(lb) or {}).get("by_tier", {}).get("person") is None for lb in JUDGED_LABELS):
        print("\nEVERY judgement here came from a whole frame. The person-crop tier has never been "
              "judged, so nothing in this store says anything about what it finds.")
    return 0


def _tier_text(by_tier):
    """PURE. "frame 47/154, person 12/3" — true/false per tier, or a dash."""
    if not by_tier:
        return "-"
    return ", ".join("%s %d/%d" % (t, v.get("true", 0), v.get("false", 0))
                     for t, v in sorted(by_tier.items()))


if __name__ == "__main__":
    import sys
    sys.exit(main())
