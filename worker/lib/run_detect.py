"""Worker entry point: detect over a directory of extracted frames, emit JSON.

Invoked by the engine as a SUBPROCESS, never imported. The engine stays Python 3.9-compatible and
free of the ML dependency tree; this side owns onnxruntime, cv2 and PyObjC. The seam is a JSON file
on disk plus line markers on stdout, the same shape Visionary uses for its Resolve subprocess.

Markers: PROGRESS <done>/<total>, DETECTIONS <path>, ERR <reason>.
"""

import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/discretion/engine"))

import cv2                      # noqa: E402
import detect_nudity as dn      # noqa: E402
import nudity_labels as nl      # noqa: E402
import persons as pp            # noqa: E402
import tiles as tl              # noqa: E402

# Vision is imported lazily: the person tier is optional, and a PyObjC import failure must degrade to
# the whole-frame tier with a warning rather than taking the whole scan down.
vp = None


def parse_windows(spec):
    """The --windows spec (2026-12-26, Saw): "start-end,start-end" in SOURCE frames, inclusive.
    Returns a sorted merged list of (lo, hi) tuples, None when no windows were asked for, or an
    error STRING on anything malformed — garbage must fail loudly here rather than silently run
    the full timeline (the exact mistake this flag exists to prevent)."""
    if spec is None or spec == "":
        return None
    out = []
    for part in str(spec).split(","):
        piece = part.strip()
        if not piece:
            continue
        if "-" not in piece:
            return "expected start-end, got %r" % piece
        a_s, _, b_s = piece.partition("-")
        try:
            lo, hi = int(a_s), int(b_s)
        except ValueError:
            return "expected integer source frames, got %r" % piece
        if lo < 0 or hi < lo:
            return "window not ordered or negative: %r" % piece
        out.append((lo, hi))
    if not out:
        return "no windows parsed from %r" % spec
    out.sort()
    merged = [list(out[0])]
    for lo, hi in out[1:]:
        # merge overlapping or touching ranges so the loop check is a single interval test
        if lo <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


def _load_vision():
    global vp
    if vp is None:
        import vision_person
        vp = vision_person
    return vp


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion nudity detection worker")
    ap.add_argument("--frames", required=True, help="directory of extracted JPEGs")
    ap.add_argument("--out", required=True, help="where to write the detections JSON")
    ap.add_argument("--stride", type=int, required=True, help="source frames between samples")
    ap.add_argument("--size", type=int, default=dn.INFERENCE_RESOLUTION)
    ap.add_argument("--cpu", action="store_true", help="force the CPU provider")
    ap.add_argument("--progress-every", type=int, default=50)
    ap.add_argument("--detail", default=None,
                    help="directory of DETAIL frames; enables the person-crop tier. Cropping the "
                         "640px inference frames would recover no resolution, so without this the "
                         "tier cannot run and is not offered.")
    ap.add_argument("--no-persons", action="store_true",
                    help="whole-frame tier only, even with --detail (for measuring the tier's "
                         "contribution against the same frames)")
    ap.add_argument("--person-limit", type=int, default=pp.MAX_PERSONS)
    ap.add_argument("--person-pad", type=float, default=pp.CROP_PAD)
    ap.add_argument("--no-tiles", action="store_true",
                    help="turn the tile tier off: ~5x faster detection, and blind to what only tiles "
                         "see (measured: 5 of 25 nudity regions) — see worker/lib/tiles.py")
    ap.add_argument("--tiles", action="store_true",
                    help="accepted for old invocations; the tile tier is on by default")
    ap.add_argument("--tiles-always", action="store_true",
                    help="accepted for old invocations; tiles run on every frame by default")
    ap.add_argument("--tile-grid", default="%dx%d" % (tl.TILE_COLS, tl.TILE_ROWS),
                    help="tile grid as COLSxROWS")
    ap.add_argument("--tile-size", type=int, default=None,
                    help="detector input size for tiles (default: --size)")
    ap.add_argument("--windows", default=None,
                    help="source-frame ranges to run on, as start-end,start-end (2026-12-26, Saw: "
                         "the full-timeline nudity pass cost 3 h; VidAngel's timestamps say where "
                         "the nudity is, so detection only runs around those and the rest is "
                         "VidAngel's to cut)")
    a = ap.parse_args(argv)
    windows = parse_windows(a.windows)
    if isinstance(windows, str):          # the error text, not a crash: strict on purpose
        print("ERR --windows must be start-end,start-end in source frames, got %r" % a.windows,
              flush=True)
        return 1

    use_persons = bool(a.detail) and not a.no_persons
    if use_persons:
        if not os.path.isdir(a.detail):
            print("ERR detail dir missing: %s" % a.detail, flush=True)
            return 1
        try:
            _load_vision()
        except Exception as e:
            print("WARN vision unavailable, whole-frame tier only: %s" % e, flush=True)
            use_persons = False

    try:
        sess = dn.make_session(coreml=not a.cpu)
    except Exception as e:                      # a silent CPU fallback costs ~5x
        print("ERR session: %s" % e, flush=True)
        return 1

    names = sorted(
        (int(n.split(".")[0]), os.path.join(a.frames, n))
        for n in os.listdir(a.frames) if n.lower().endswith((".jpg", ".jpeg"))
    )
    total = len(names)
    if not total:
        print("ERR no frames in %s" % a.frames, flush=True)
        return 1

    out, t0 = [], time.time()
    crops_run, people_seen, missing_detail = 0, 0, 0
    tiles_run, tiled_frames, face_suppressed = 0, 0, 0
    # PEOPLE AND FACES ARE KEPT, not just used. A nudity cover is the whole body of the person the
    # detection belongs to, with every face cut out of it (user-dictated 2026-10-06), and both come
    # from Vision on this full-resolution frame. Normalised to the FRAME like the detection boxes.
    people_rows, face_rows = [], []
    # The tile tier needs full-resolution frames for the same reason the crop tier does: tiling the
    # 640px inference frames would hand the detector a ninth of 640 pixels, which is worse than the
    # whole frame it is meant to improve on.
    use_tiles = use_persons and not a.no_tiles
    try:
        tcols, trows = (int(v) for v in str(a.tile_grid).lower().split("x", 1))
    except ValueError:
        print("ERR --tile-grid must look like 3x3, got %r" % a.tile_grid, flush=True)
        return 1
    # IT CONTINUES WHERE IT STOPPED (user-dictated 2026-10-07: "it should continue where it left off
    # when re-activated, not at the beginning of the step"). Every finished frame is appended to a
    # checkpoint beside the output; a run started again with the SAME frames and settings replays it and
    # carries on from the next frame. Detection is the long stage — 2 h 42 min on Drive (2011) — so a
    # deactivate or a crash an hour in costs a frame, not an hour.
    ckpt = a.out + ".progress.jsonl"
    header = {"stride": a.stride, "size": a.size, "total": total, "persons": bool(use_persons),
              "tiles": bool(use_tiles), "grid": [tcols, trows], "tile_size": a.tile_size or a.size,
              "person_limit": a.person_limit, "person_pad": a.person_pad,
              # The windows belong in the checkpoint header (2026-12-26, Saw): resuming a
              # window-scoped run with DIFFERENT windows must not replay the old progress as if
              # it were valid, any more than a stride change would.
              "windows": [list(w) for w in windows] if windows else None,
              "names": hashlib.sha1("\n".join(os.path.basename(p) for _f, p in names)
                                    .encode("utf-8")).hexdigest()}
    replay = []
    try:
        with open(ckpt) as f:
            lines = f.read().splitlines()
        if lines and json.loads(lines[0]).get("header") == header:
            for line in lines[1:]:
                try:
                    replay.append(json.loads(line))
                except ValueError:
                    break                        # a line cut off by the kill: everything before it holds
    except (OSError, ValueError):
        replay = []
    tmp = ckpt + ".tmp"
    with open(tmp, "w") as f:                    # rewritten with only the lines that parsed
        f.write(json.dumps({"header": header}) + "\n")
        for rec in replay:
            f.write(json.dumps(rec) + "\n")
    os.replace(tmp, ckpt)
    done_k = set()
    for rec in replay:
        done_k.add(int(rec["k"]))
        out.extend(rec["out"])
        people_rows.extend(rec["people"])
        face_rows.extend(rec["faces"])
        crops_run += rec["crops"]
        people_seen += rec["people_n"]
        missing_detail += rec["missing"]
        tiles_run += rec["tiles"]
        tiled_frames += rec["tiled"]
        face_suppressed += rec["fs"]
    if done_k:
        print("RESUMED %d/%d" % (len(done_k), total), flush=True)
        print("PROGRESS %d/%d" % (len(done_k), total), flush=True)
    ck = open(ckpt, "a")
    for k, (_pts, path) in enumerate(names):
        if k in done_k:
            continue
        # The ORDINAL is authoritative for the source frame index, not the filename — the
        # -frame_pts value is written in the filter graph's output timebase, which varies.
        source_frame = k * a.stride
        # VIDANGEL-SCOPED DETECTION (2026-12-26, Saw): outside the requested windows the sample is
        # skipped IN PLACE — the enumerate stays whole so ordinal k remains authoritative for every
        # detection that IS written, and PROGRESS keeps counting all k so a scoped run reports the
        # same total the engine asked it to cover.
        if windows and not any(lo <= source_frame <= hi for lo, hi in windows):
            continue
        f_people, f_faces = [], []
        d_crops = d_people = d_missing = d_tiles = d_tiled = d_fs = 0
        # Both tiers read the SAME image, because a merge needs one pixel space and because the
        # whole-frame pass is no worse from the detail frame: NudeNet letterboxes to 640 either way.
        detail_path = os.path.join(a.detail, os.path.basename(path)) if use_persons else None
        if detail_path and os.path.exists(detail_path):
            img = cv2.imread(detail_path)
        else:
            if detail_path:
                d_missing = 1
            detail_path = None
            img = cv2.imread(path)
        if img is None:
            missing_detail += d_missing
            continue
        h, w = img.shape[:2]
        found = dn.detect(sess, img, nl.ORDER, nl.score_floor, a.size,
                          exclusive_group=nl.exclusive_group)
        if detail_path:
            cgimg = vp.cgimage_from_file(detail_path)
            people = vp.detect_people(cgimg) if cgimg is not None else []
            d_people = len(people)
            for (px, py, pw, ph, pc) in people:
                f_people.append([source_frame, round(px, 5), round(py, 5), round(pw, 5),
                                 round(ph, 5), round(pc, 3)])
            for (fx, fy, fw, fh, fc) in (vp.detect_faces(cgimg) if cgimg is not None else []):
                f_faces.append([source_frame, round(fx, 5), round(fy, 5), round(fw, 5),
                                round(fh, 5), round(fc, 3)])
            crop_dets, ran = pp.detect_persons(
                sess, img, people, dn.detect, vp.crop_pixels, nl.ORDER, nl.score_floor, a.size,
                pad=a.person_pad, limit=a.person_limit, exclusive_group=nl.exclusive_group)
            d_crops = ran
            # Merge in PIXELS, then suppress across tiers: a crop can return FEMALE_BREAST_EXPOSED
            # over a region the whole frame called COVERED, and only a cross-tier pass sees the pair.
            found = pp.merge_tiers(found, crop_dets)
            # THE TILE TIER, on EVERY frame. Measured against exhaustive ground truth (Herogasm,
            # 30:00-35:00): 5 of 25 nudity regions were reached by no production tier — red-lit
            # skin, a dark blurred breast, a figure in the background — and the 3x3 tile pass
            # reached all five. No cheaper trigger kept them: tiling only frames where some tier
            # already found something reached 4 of 5, and "Vision found nobody" (this tier's first
            # trigger) is where it found nothing but faces. See worker/lib/tiles.py.
            if use_tiles:
                tile_dets, tran = tl.detect_tiles(
                    sess, img, dn.detect, nl.ORDER, nl.score_floor, a.tile_size or a.size,
                    cols=tcols, rows=trows, exclusive_group=nl.exclusive_group)
                d_tiles, d_tiled = tran, 1
                faces = [d["box"] for d in found + tile_dets if d["class"] in tl.FACE_LABELS]
                tile_dets, gone = tl.suppress_on_faces(tile_dets, faces)
                d_fs = gone
                found = pp.merge_tiers(found, tile_dets, tier="tile")
            found = dn.suppress_exclusive(found, nl.exclusive_group)
        else:
            found = [dict(d, tier="frame") for d in found]
        f_out = []
        for d in found:
            bx, by, bw, bh = d["box"]
            f_out.append({
                "frame": source_frame,
                "label": d["class"],
                "score": d["score"],
                "tier": d.get("tier") or "frame",
                # normalised to the FRAME here; the engine re-normalises to the active area, which
                # is the only place that knows the letterbox geometry.
                "box": [bx / float(w), by / float(h), bw / float(w), bh / float(h)],
            })
        out.extend(f_out)
        people_rows.extend(f_people)
        face_rows.extend(f_faces)
        crops_run += d_crops
        people_seen += d_people
        missing_detail += d_missing
        tiles_run += d_tiles
        tiled_frames += d_tiled
        face_suppressed += d_fs
        ck.write(json.dumps({"k": k, "out": f_out, "people": f_people, "faces": f_faces,
                             "crops": d_crops, "people_n": d_people, "missing": d_missing,
                             "tiles": d_tiles, "tiled": d_tiled, "fs": d_fs}) + "\n")
        ck.flush()
        if a.progress_every and (k + 1) % a.progress_every == 0:
            print("PROGRESS %d/%d" % (k + 1, total), flush=True)
    ck.close()
    if missing_detail:
        print("WARN %d of %d sampled frames had no detail frame — the person tier did not run on "
              "them" % (missing_detail, total), flush=True)

    out.sort(key=lambda d: d["frame"])
    people_rows.sort(key=lambda r: r[0])
    face_rows.sort(key=lambda r: r[0])
    # ATOMIC: a kill mid-write used to leave a truncated detections.json that looked like a file.
    with open(a.out + ".part", "w") as f:
        json.dump({"stride": a.stride, "size": a.size, "frames": total,
                   # The windows ride in the output doc (2026-12-26, Saw) so the engine's reuse
                   # gate can tell a scoped detections.json from a full-run one and never adopt
                   # the wrong one: both can have the same stride and frames count.
                   "windows": [list(w) for w in windows] if windows else None,
                   "seconds": round(time.time() - t0, 2),
                   "tiers": {"persons": bool(use_persons), "crops": crops_run,
                             "people": people_seen, "missing_detail": missing_detail,
                             "tiles": bool(use_tiles), "tiles_run": tiles_run,
                             "tiled_frames": tiled_frames, "tile_grid": [tcols, trows],
                             "tile_face_suppressed": face_suppressed,
                             "tile_size": a.tile_size or a.size,
                             "by_tier": pp.tier_counts(out)},
                   "detections": out, "people": people_rows, "faces": face_rows}, f)
    os.replace(a.out + ".part", a.out)
    try:
        os.unlink(ckpt)                          # the output is whole; the checkpoint has done its job
    except OSError:
        pass
    print("PROGRESS %d/%d" % (total, total), flush=True)
    print("DETECTIONS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
