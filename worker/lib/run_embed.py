"""Worker entry point: embed a directory of extracted frames with Apple's Vision feature print.

Same seam as run_detect.py — a file on disk plus line markers on stdout.
Markers: PROGRESS <done>/<total>, EMBEDDINGS <path>, ERR <reason>.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                  # noqa: E402
import featureprint as fp           # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion frame embedding worker")
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True, help="where to write the .npz")
    ap.add_argument("--revision", type=int, default=fp.REVISION)
    a = ap.parse_args(argv)

    revs = fp.supported_revisions()
    if revs and a.revision not in revs:
        # Refused rather than silently downgraded: a different revision is a different embedding
        # space, and every probe trained against the pinned one would score nonsense in it.
        print("ERR revision %d unsupported on this OS (has %s)" % (a.revision, revs), flush=True)
        return 1

    t0 = time.time()
    try:
        M, names, failures = fp.embed_dir(a.frames, a.revision,
                                         on_progress=lambda d, t: print("PROGRESS %d/%d" % (d, t),
                                                                        flush=True))
    except Exception as e:
        print("ERR embed: %s" % e, flush=True)
        return 1
    if M is None:
        print("ERR embed: no frames produced a vector", flush=True)
        return 1

    tmp = a.out + ".part"
    # Written through a FILE OBJECT, not a path. np.savez_compressed appends ".npz" to any path that
    # does not already end in it, so passing "out.npz.part" silently produced "out.npz.part.npz" and
    # the atomic rename then failed on a file that was never there.
    with open(tmp, "wb") as f:
        np.savez_compressed(f, vectors=M, names=np.array(names))
    os.replace(tmp, a.out)
    meta = a.out + ".json"
    tmpm = meta + ".part"
    with open(tmpm, "w") as f:
        json.dump({"count": int(M.shape[0]), "dim": int(M.shape[1]),
                   "revision": int(a.revision), "failures": failures,
                   "seconds": round(time.time() - t0, 1)}, f)
    os.replace(tmpm, meta)
    print("EMBEDDINGS %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
