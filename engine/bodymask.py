"""Whole-body covers with every face cut out of them.

NO FILM GETS ONE SINCE 2026-12-27. A black screen covers the whole picture, faces included, and with the
filters chosen before the scan nobody looks for bodies or faces (pass1, `detect_why`). What is still asked
of this module is `cover_at`, by the mask gate (maskqc): for a black screen that is the whole frame. The rest
is how the covers of the maps before that day were made.

User-dictated 2026-10-06: "make sure the entire body is blacked out if nudity is detected, with the
face cut out of that blackout, literally cut out, if the black rectangle naturally overlaps the face,
the face takes priority, and gets cut out so it's not covered".

So a nudity cover is no longer the detected part padded 35%: it is the BODY of the person the
detection belongs to — Apple Vision's person rectangle on the full-resolution frame, kept by the
worker since this change — minus every face that touches it. Where the body cover and a face
overlap, the face is visible. The same holds for a nudity moment that escalates to a full-frame
blackout: the frame goes black around the faces.

BUT EXPOSED NUDITY OUTRANKS THE FACE (user-dictated 2026-10-06: "exposed nudity should never happen
in the face's priority cutout (if a nipple is visible just around the face, that should be blacked
out)") — and only the nudity itself does: "the boosted sized black boxes around the specific nudity
areas shouldn't overlap close to the face". So a detection is painted in two layers. Its PADDED box
(the 35% over-coverage this pipeline always drew) is cut by faces like the body is; its CORE — the
detection box with a small CORE_PAD — is painted on top of everything and never cut. Priority, highest
first: the detected part itself, then faces, then the padding and the rest of the body.

`drawbox` paints rectangles only, so a cover with holes is rendered as the strips that tile the body
around them (`subtract`): bands between the faces' top and bottom edges, split left and right of each
face. `expand` turns one holed track into those strip tracks for the renderer; mask QC keeps the
holed track itself, because the question it asks — "is this point approved black" — is answered by
the body and its holes, not by how the strips happen to tile them.

NO GUESSED BODIES. A detection with no person box around it (the blind spots: a far figure, a dark
frame, red light) keeps today's cover — its own padded box. Inventing a body from a part would be the
"guessed rectangle" the spec rules out.
"""

import tracks as tracks_mod

BODY_MIN_INSIDE = 0.5    # a detection belongs to the person box holding at least half of it
BODY_PAD = 0.04          # a person box is already the whole person; a small margin, not the 35%
FACE_PAD = 0.10          # Vision's face box runs brow to chin; a margin so the hairline shows too
CORE_PAD = 0.10          # the detected part itself: enough to hold it between samples, no more
FACE_MERGE_IOU = 0.2     # two boxes this close are one face (Vision returns duplicates)
FACE_LINK_IOU = 0.1      # a face in the next sample this close is the same face, moving
EPS = 1e-6


def intersect(a, b):
    """PURE. The overlap of two (x, y, w, h) boxes, or None when they do not overlap."""
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    if x1 - x0 <= EPS or y1 - y0 <= EPS:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def frac_inside(a, b):
    """PURE. Fraction of a's area lying inside b."""
    i = intersect(a, b)
    return (i[2] * i[3]) / (a[2] * a[3]) if i and a[2] * a[3] > 0 else 0.0


def _union(a, b):
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def subtract(rect, holes):
    """PURE. `rect` minus every hole, as non-overlapping rectangles sorted top to bottom, left to
    right. Horizontal bands are cut at every hole's top and bottom edge; within a band, the parts of
    the rect not under a hole are kept; bands with the same left and right edges are re-joined so a
    single face costs four strips, not more."""
    rx, ry, rw, rh = rect
    cut = [h for h in (intersect(rect, tuple(h)) for h in holes or []) if h]
    if not cut:
        return [tuple(rect)]
    ys = sorted({ry, ry + rh} | {h[1] for h in cut} | {h[1] + h[3] for h in cut})
    rows = []
    for ya, yb in zip(ys, ys[1:]):
        if yb - ya <= EPS:
            continue
        spans = sorted((h[0], h[0] + h[2]) for h in cut if h[1] < yb - EPS and h[1] + h[3] > ya + EPS)
        x = rx
        for s0, s1 in spans:
            if s0 - x > EPS:
                rows.append([x, ya, s0 - x, yb - ya])
            x = max(x, s1)
        if rx + rw - x > EPS:
            rows.append([x, ya, rx + rw - x, yb - ya])
    merged = []
    for r in rows:
        for m in merged:
            if abs(m[0] - r[0]) < EPS and abs(m[2] - r[2]) < EPS and abs(m[1] + m[3] - r[1]) < EPS:
                m[3] += r[3]
                break
        else:
            merged.append(list(r))
    return sorted((tuple(m) for m in merged), key=lambda r: (round(r[1], 6), round(r[0], 6)))


def body_for(det, people):
    """PURE. The person box this detection belongs to — the smallest one holding at least
    BODY_MIN_INSIDE of it — or None when no person holds it (never a guess)."""
    best = None
    for p in people or []:
        p = tuple(p[:4])
        if frac_inside(tuple(det[:4]), p) >= BODY_MIN_INSIDE:
            if best is None or p[2] * p[3] < best[2] * best[3]:
                best = p
    return best


def merge_faces(faces):
    """PURE. Overlapping face boxes joined into one per face."""
    out = [tuple(f[:4]) for f in faces or []]
    changed = True
    while changed:
        changed = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                a, b = out[i], out[j]
                if (tracks_mod.iou(a, b) > FACE_MERGE_IOU or frac_inside(a, b) > 0.5
                        or frac_inside(b, a) > 0.5):
                    out[i] = _union(a, b)
                    del out[j]
                    changed = True
                    break
            if changed:
                break
    return out


def attach(moments, people_by_frame, faces_by_frame):
    """Mutates. Every localised nudity moment gets `bodies` — [frame, x, y, w, h] for each of its
    observations that a person box holds — and `faces` — every face in its span that touches where
    its cover can reach. Boxes are in the ACTIVE area, the space observations already use."""
    for m in moments or []:
        obs = m.get("observations") or []
        if m.get("category") != "nudity" or not obs:
            continue
        bodies, reach = [], None
        for row in obs:
            f, box = int(row[0]), tuple(float(v) for v in row[1:5])
            b = body_for(box, people_by_frame.get(f, []))
            if b is not None:
                bodies.append([f] + [round(v, 5) for v in b])
            r = b if b is not None else tracks_mod.pad(box)
            reach = r if reach is None else _union(reach, r)
        lo, hi = int(m["start_frame"]), int(m["end_frame"])
        faces = []
        for f in sorted(faces_by_frame):
            if not (lo <= int(f) < hi):
                continue
            for face in merge_faces(faces_by_frame[f]):
                if reach is not None and intersect(face, reach):
                    faces.append([int(f)] + [round(v, 5) for v in face])
        uniq = []
        for b in bodies:
            if b not in uniq:
                uniq.append(b)
        m["bodies"] = uniq
        m["faces"] = faces
    return moments


def hole_tracks(face_rows, start_frame, end_frame, stride):
    """PURE. Face observations -> hole tracks, one per face followed across samples. A face is held
    half a stride either side of the samples that saw it, interpolated between them, padded by
    FACE_PAD, and clipped to the cover's own span."""
    chains = []
    for row in sorted(face_rows or [], key=lambda r: int(r[0])):
        f, box = int(row[0]), tuple(float(v) for v in row[1:5])
        home = None
        for c in chains:
            lf, lb = c[-1]
            if lf < f <= lf + 2 * int(stride) and tracks_mod.iou(lb, box) > FACE_LINK_IOU:
                home = c
                break
        if home is None:
            chains.append([(f, box)])
        else:
            home.append((f, box))
    half = max(1, int(stride) // 2)
    out = []
    for c in chains:
        a = max(int(start_frame), c[0][0] - half)
        b = min(int(end_frame), c[-1][0] + half + 1)
        if b <= a:
            continue
        dense = tracks_mod.densify([(f, tracks_mod.clamp_box(tracks_mod.pad(bx, FACE_PAD)))
                                    for f, bx in c], a, b)
        keys = tracks_mod.keyframes(dense)
        out.append({"start_frame": a, "end_frame": b,
                    "keyframes": [{"frame": f, "x": round(bx[0], 5), "y": round(bx[1], 5),
                                   "w": round(bx[2], 5), "h": round(bx[3], 5)} for f, bx in keys]})
    return out


def held(keyframes, frame):
    """PURE. The box a stepping renderer holds at `frame` (see maskqc.box_at_frame), or None."""
    out = None
    for k in sorted(keyframes or [], key=lambda k: int(k["frame"])):
        if int(k["frame"]) > int(frame):
            break
        out = k
    if out is None or out.get("hidden"):
        return None
    return (float(out["x"]), float(out["y"]), float(out["w"]), float(out["h"]))


def holes_at(track, frame):
    """PURE. The face boxes cut out of `track` at `frame`."""
    out = []
    for h in track.get("holes") or []:
        if int(h["start_frame"]) <= int(frame) < int(h["end_frame"]):
            b = held(h.get("keyframes"), frame)
            if b:
                out.append(b)
    return out


def _layer_at(track, key, frame):
    out = []
    for p in track.get(key) or []:
        if int(p["start_frame"]) <= int(frame) < int(p["end_frame"]):
            b = held(p.get("keyframes"), frame)
            if b:
                out.append(b)
    return out


def parts_at(track, frame):
    """PURE. The detected parts' PADDED boxes at `frame` — cut by faces like the body."""
    return _layer_at(track, "parts", frame)


def cores_at(track, frame):
    """PURE. The detected parts themselves at `frame` — painted over everything, never cut."""
    return _layer_at(track, "cores", frame)


def cover_at(track, frame):
    """PURE. The rectangles a track paints at `frame`: its body (the whole frame for a blackout) and
    its parts' padded boxes, each minus every face active there, then the parts' cores on top. May
    overlap; drawbox does not care, and the union is what is painted."""
    if not (int(track["start_frame"]) <= int(frame) < int(track["end_frame"])):
        return []
    body = (0.0, 0.0, 1.0, 1.0) if track.get("escalated_to_blackout") else held(track.get("keyframes"), frame)
    holes = holes_at(track, frame)
    cut = subtract(body, holes) if body is not None else []
    for p in parts_at(track, frame):
        cut += subtract(p, holes)
    return cut + cores_at(track, frame)


def paints(track, frame, point):
    """PURE. Whether `track` paints the normalised `point` at `frame`."""
    px, py = point
    return any(r[0] <= px <= r[0] + r[2] and r[1] <= py <= r[1] + r[3]
               for r in cover_at(track, frame))


def expand(tracks):
    """PURE. Holed tracks -> the strip tracks `masks` renders; tracks without holes pass through.

    The strips change only where the body or a face steps, so they are computed at exactly those
    frames. Each strip position is its own track (a drawbox slot), hidden at frames where fewer
    strips are needed. Strip 0 keeps the moment's id, so the caption stays on the cover."""
    out = []
    for t in tracks or []:
        if not t.get("holes"):
            out.append(t)
            continue
        a, b = int(t["start_frame"]), int(t["end_frame"])
        frames = {a}
        for k in t.get("keyframes") or []:
            frames.add(int(k["frame"]))
        for h in (t.get("holes") or []) + (t.get("parts") or []) + (t.get("cores") or []):
            frames.update([int(h["start_frame"]), int(h["end_frame"])])
            frames.update(int(k["frame"]) for k in h.get("keyframes") or [])
        frames = sorted(f for f in frames if a <= f < b)
        per = [(f, cover_at(t, f)) for f in frames]
        n = max([len(r) for _f, r in per] + [1])
        for i in range(n):
            keys, last = [], None
            for f, rects in per:
                if i < len(rects):
                    r = rects[i]
                    k = {"frame": f, "x": round(r[0], 5), "y": round(r[1], 5),
                         "w": round(r[2], 5), "h": round(r[3], 5)}
                else:
                    k = {"frame": f, "hidden": True}
                sig = tuple(sorted((kk, vv) for kk, vv in k.items() if kk != "frame"))
                if sig != last:
                    keys.append(k)
                    last = sig
            sub = {kk: vv for kk, vv in t.items() if kk not in ("holes", "parts", "cores", "keyframes")}
            sub.update({"id": t.get("id") if i == 0 else "%s#%d" % (t.get("id"), i),
                        "moment": t.get("id"), "keyframes": keys, "escalated_to_blackout": False})
            out.append(sub)
    return out


def boxes_by_frame(rows, convert):
    """PURE. Worker rows [frame, x, y, w, h, conf] (normalised to the FRAME) -> {frame: [box]} in
    whatever space `convert(box)` maps to (the active area, everywhere downstream)."""
    out = {}
    for r in rows or []:
        out.setdefault(int(r[0]), []).append(convert(tuple(float(v) for v in r[1:5])))
    return out


def _nearest(rows, frame, within):
    best = None
    for r in rows or []:
        d = abs(int(r[0]) - int(frame))
        if d <= within and (best is None or d < best[0]):
            best = (d, int(r[0]))
    if best is None:
        return []
    return [tuple(float(v) for v in r[1:5]) for r in rows if int(r[0]) == best[1]]


def preview_rects(moment, frame, blackout=False, stride=12):
    """PURE. What the render paints at `frame` for a moment with bodies or faces, in the ACTIVE
    area: the body (padded) or the whole picture for a blackout, minus the faces seen within a
    stride of `frame`, plus the detected parts on top. Empty when the moment has neither, so the
    caller keeps its old preview."""
    if not (moment.get("bodies") or moment.get("faces")):
        return []
    obs = _nearest(moment.get("observations"), frame, stride)
    parts = [tracks_mod.enforce_min(tracks_mod.pad(b)) for b in obs]
    cores = [tracks_mod.enforce_min(tracks_mod.pad(b, CORE_PAD)) for b in obs]
    faces = [tracks_mod.clamp_box(tracks_mod.pad(f, FACE_PAD))
             for f in merge_faces(_nearest(moment.get("faces"), frame, stride))]
    if blackout:
        return subtract((0.0, 0.0, 1.0, 1.0), faces) + cores
    bodies = [tracks_mod.clamp_box(tracks_mod.pad(b, BODY_PAD))
              for b in _nearest(moment.get("bodies"), frame, stride)]
    out = []
    for b in bodies + parts:
        out += subtract(b, faces)
    return out + cores

