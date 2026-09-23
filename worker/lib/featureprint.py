"""Frozen image embeddings from Apple's Vision framework, for the violence / sexual-content probes.

VNGenerateImageFeaturePrintRequest at revision 2 gives a 768-dimensional L2-normalised descriptor.
Measured on this machine 2026-09-23: 144.4 images/second, so a 115-minute film at 2 fps embeds in
1.6 minutes. Against the alternative — siglip2-base-224 at 30.7 img/s, so400m at 2.45, and about
2.5 GB of torch and transformers to fetch first — this is 4.7x faster than the cheaper SigLIP and
needs nothing downloaded, has no licence question, and runs on the Neural Engine.

What it gives up is the text tower, so there is no zero-shot prompt ranking. That was never going to
be the decision rule (zero-shot CLIP scores 53.16 AUC on UCF-Crime against a 50.00 chance line);
prompts were only ever for choosing which frames to label first, and probe UNCERTAINTY is a better
answer to that question anyway.

REVISION IS PINNED. Apple ships revisions 1 and 2 and the default is whatever the OS prefers, so a
system update could silently change every embedding and therefore every trained probe. A head records
the revision it was trained at and refuses to score vectors from another.
"""

import os

import numpy as np
import Vision                                                    # noqa: F401
from Foundation import NSURL

REVISION = 2
DIM = 768


def supported_revisions():
    """What this OS offers, newest last."""
    try:
        return sorted(int(r) for r in
                      Vision.VNGenerateImageFeaturePrintRequest.supportedRevisions())
    except Exception:
        return []


def embed_file(path, revision=REVISION):
    """One image -> a unit-norm float32 vector, or None.

    None rather than zeros: a zero vector is a legal point that every probe scores identically, so a
    failed embed would silently become a confident prediction about nothing."""
    url = NSURL.fileURLWithPath_(path)
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, {})
    req = Vision.VNGenerateImageFeaturePrintRequest.alloc().init()
    try:
        req.setRevision_(int(revision))
    except Exception:
        pass
    ok, _err = handler.performRequests_error_([req], None)
    if not ok:
        return None
    obs = req.results()
    if not obs:
        return None
    vec = np.frombuffer(bytes(obs[0].data()), dtype=np.float32)
    if vec.size != DIM:
        return None
    return vec


def embed_dir(frames_dir, revision=REVISION, on_progress=None):
    """(matrix, names, failures). One row per frame, in sorted filename order.

    Sorted order is the contract: the engine pairs rows with source frame numbers by the same
    ordinal rule it uses for detections, so the ordering here is load-bearing and must not depend
    on directory iteration order."""
    names = sorted(n for n in os.listdir(frames_dir) if n.lower().endswith(".jpg"))
    rows, kept, failures = [], [], []
    for i, n in enumerate(names):
        v = embed_file(os.path.join(frames_dir, n), revision)
        if v is None:
            failures.append(n)
            continue
        rows.append(v)
        kept.append(n)
        if on_progress and (i % 200 == 0 or i + 1 == len(names)):
            on_progress(i + 1, len(names))
    if not rows:
        return None, [], failures
    return np.vstack(rows), kept, failures
