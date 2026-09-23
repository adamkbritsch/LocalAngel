"""Worker entry point: tag a 16 kHz mono WAV with CED. Markers: PROGRESS, AUDIO_EVENTS, ERR."""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                  # noqa: E402
import audio_events as ae           # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion audio event worker")
    ap.add_argument("--wav", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", type=float, default=ae.WINDOW_SECONDS)
    ap.add_argument("--hop", type=float, default=ae.HOP_SECONDS)
    a = ap.parse_args(argv)

    try:
        sess = ae.make_session(a.model)
    except Exception as e:
        print("ERR session: %s" % e, flush=True)
        return 1
    try:
        samples, _rate = ae.read_wav(a.wav)
    except Exception as e:
        print("ERR wav: %s" % e, flush=True)
        return 1
    t0 = time.time()
    try:
        M, n = ae.tag(sess, samples, a.window, a.hop,
                      on_progress=lambda d, t: print("PROGRESS %d/%d" % (d, t), flush=True))
    except Exception as e:
        print("ERR tag: %s" % e, flush=True)
        return 1

    tmp = a.out + ".part"
    with open(tmp, "wb") as f:                 # file object: savez appends .npz to a bare path
        np.savez_compressed(f, events=M)
    os.replace(tmp, a.out)
    meta, tmpm = a.out + ".json", a.out + ".json.part"
    with open(tmpm, "w") as f:
        json.dump({"windows": int(n), "classes": int(M.shape[1]),
                   "window_seconds": a.window, "hop_seconds": a.hop,
                   "activation": "none (the tensor named `logits` is already probabilities)",
                   "seconds": round(time.time() - t0, 1)}, f)
    os.replace(tmpm, meta)
    print("AUDIO_EVENTS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
