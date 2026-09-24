"""Worker entry point: identify faces in extracted frames against a film's cast.

Markers: PROGRESS <done>/<total>, FACES <path>, ERR <reason>.

The cast side is embedded once and reused for every frame, because a headshot is the same headshot
all film.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/discretion/engine"))

import cv2                      # noqa: E402
import numpy as np              # noqa: E402
import cast as cast_mod         # noqa: E402
import faces as faces_mod       # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion face identification worker")
    ap.add_argument("--frames", required=True)
    ap.add_argument("--cast", required=True, help="JSON list of {actor, character, file}")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default=None,
                    help="comma-separated source frame numbers to look at; default is all")
    a = ap.parse_args(argv)

    try:
        sess = faces_mod.make_session(a.model)
    except Exception as e:
        print("ERR session: %s" % e, flush=True)
        return 1

    try:
        with open(a.cast) as f:
            rows = json.load(f)
    except (OSError, ValueError) as e:
        print("ERR cast: %s" % e, flush=True)
        return 1

    # The cast is embedded once — a headshot does not change between frames.
    V, names, skipped = [], [], []
    for r in rows:
        img = cv2.imread(r["file"])
        if img is None:
            skipped.append(r["actor"])
            continue
        obs = faces_mod.landmark_observations(r["file"])
        chip = faces_mod.align(img, obs[0]) if obs else None
        if chip is None:
            # A headshot Vision cannot land five points on is not usable as a reference, and a bad
            # reference is worse than a missing one: it becomes something every face can match.
            skipped.append(r["actor"])
            continue
        V.append(faces_mod.embed_chip(sess, chip))
        names.append([r["actor"], r.get("character") or ""])
    if not V:
        print("ERR cast: no usable headshots", flush=True)
        return 1
    V = np.vstack(V)

    want = None
    if a.only:
        want = {int(x) for x in a.only.split(",") if x.strip().lstrip("-").isdigit()}

    files = sorted(n for n in os.listdir(a.frames) if n.lower().endswith(".jpg"))
    out, t0 = [], time.time()
    for i, n in enumerate(files):
        stem = os.path.splitext(n)[0]
        frame = int(stem) if stem.lstrip("-").isdigit() else -1
        if want is not None and frame not in want:
            continue
        for box, vec in faces_mod.embed_image(sess, os.path.join(a.frames, n)):
            actor, character, score, why = cast_mod.identify(vec, V, names)
            out.append({"frame": frame, "box": [round(v, 5) for v in box],
                        "actor": actor, "character": character,
                        "score": round(float(score), 4), "reason": why})
        if i % 100 == 0 or i + 1 == len(files):
            print("PROGRESS %d/%d" % (i + 1, len(files)), flush=True)

    tmp = a.out + ".part"
    with open(tmp, "w") as f:
        json.dump({"faces": out, "cast": names, "skipped_headshots": skipped,
                   "seconds": round(time.time() - t0, 1)}, f)
    os.replace(tmp, a.out)
    print("FACES %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
