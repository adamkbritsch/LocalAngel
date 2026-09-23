"""Worker entry point: detect over a directory of extracted frames, emit JSON.

Invoked by the engine as a SUBPROCESS, never imported. The engine stays Python 3.9-compatible and
free of the ML dependency tree; this side owns onnxruntime, cv2 and PyObjC. The seam is a JSON file
on disk plus line markers on stdout, the same shape Visionary uses for its Resolve subprocess.

Markers: PROGRESS <done>/<total>, DETECTIONS <path>, ERR <reason>.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/discretion/engine"))

import cv2                      # noqa: E402
import detect_nudity as dn      # noqa: E402
import nudity_labels as nl      # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion nudity detection worker")
    ap.add_argument("--frames", required=True, help="directory of extracted JPEGs")
    ap.add_argument("--out", required=True, help="where to write the detections JSON")
    ap.add_argument("--stride", type=int, required=True, help="source frames between samples")
    ap.add_argument("--size", type=int, default=dn.INFERENCE_RESOLUTION)
    ap.add_argument("--cpu", action="store_true", help="force the CPU provider")
    ap.add_argument("--progress-every", type=int, default=50)
    a = ap.parse_args(argv)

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
    for k, (_pts, path) in enumerate(names):
        # The ORDINAL is authoritative for the source frame index, not the filename — the
        # -frame_pts value is written in the filter graph's output timebase, which varies.
        source_frame = k * a.stride
        img = cv2.imread(path)
        if img is None:
            continue
        h, w = img.shape[:2]
        for d in dn.detect(sess, img, nl.ORDER, nl.score_floor, a.size,
                           exclusive_group=nl.exclusive_group):
            bx, by, bw, bh = d["box"]
            out.append({
                "frame": source_frame,
                "label": d["class"],
                "score": d["score"],
                # normalised to the FRAME here; the engine re-normalises to the active area, which
                # is the only place that knows the letterbox geometry.
                "box": [bx / float(w), by / float(h), bw / float(w), bh / float(h)],
            })
        if a.progress_every and (k + 1) % a.progress_every == 0:
            print("PROGRESS %d/%d" % (k + 1, total), flush=True)

    with open(a.out, "w") as f:
        json.dump({"stride": a.stride, "size": a.size, "frames": total,
                   "seconds": round(time.time() - t0, 2), "detections": out}, f)
    print("PROGRESS %d/%d" % (total, total), flush=True)
    print("DETECTIONS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
