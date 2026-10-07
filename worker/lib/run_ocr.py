"""Worker entry point: read the text off subtitle bitmaps with Apple's Vision text recognition.

Same seam as run_embed.py — files on disk plus line markers on stdout.
Markers: PROGRESS <done>/<total>, OCR <path>, ERR <reason>.

Input: one or more manifests written by engine/pgs.write_cues ({"track", "cues": [{"cue", "start_cs",
"end_cs", "images": [{"png", ...}]}]}). Output (--out): {"schema", "revision", "results": [{"track",
"cue", "start_cs", "end_cs", "text", "confidence"}], "failures": [...], "seconds"}. Lines of one cue
are joined top to bottom with a newline; a cue with several bitmaps is read bitmap by bitmap in the
order the manifest gives (top to bottom).

Measured 2026-10-07 on Drive (2011)'s PGS: 48 ms an image warm, every sampled line read correctly at
confidence 1.0, and language correction ON changed no line against OFF — including lines carrying
profanity. Correction stays on (it repairs "l've"-style misreads), and the lexicon's forms are passed as
CUSTOM WORDS so the corrector can never "fix" a listed word into an innocent one.
"""

import argparse
import json
import os
import sys
import time

import Quartz
import Vision
from Foundation import NSURL

REVISION = 3


def recognizer(custom_words, revision=REVISION):
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRevision_(revision)
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setRecognitionLanguages_(["en-US"])
    req.setUsesLanguageCorrection_(True)
    if custom_words:
        req.setCustomWords_(list(custom_words))
    return req


def read_png(path, req):
    """(lines top-to-bottom, mean confidence) for one image."""
    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(path), None)
    if src is None:
        raise IOError("unreadable image")
    cg = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise IOError(str(err))
    rows = []
    for obs in (req.results() or []):
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        top = cand[0]
        rows.append((-float(obs.boundingBox().origin.y), str(top.string()), float(top.confidence())))
    rows.sort()                       # Vision's origin is bottom-left: higher y is higher on screen
    lines = [r[1] for r in rows]
    conf = sum(r[2] for r in rows) / len(rows) if rows else 0.0
    return lines, conf


def main(argv=None):
    ap = argparse.ArgumentParser(description="Expurgate subtitle OCR worker")
    ap.add_argument("--manifest", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--custom-words", default=None, help="a JSON list of words the corrector keeps")
    ap.add_argument("--revision", type=int, default=REVISION)
    a = ap.parse_args(argv)

    supported = []
    try:
        supported = list(Vision.VNRecognizeTextRequest.supportedRevisions())
    except Exception:
        pass
    if supported and a.revision not in supported:
        print("ERR revision %d unsupported on this OS (has %s)" % (a.revision, supported), flush=True)
        return 1
    custom = []
    if a.custom_words:
        try:
            with open(a.custom_words) as f:
                custom = [str(w) for w in json.load(f)]
        except (OSError, ValueError) as e:
            print("ERR custom words unreadable: %s" % e, flush=True)
            return 1

    jobs = []
    for mpath in a.manifest:
        try:
            with open(mpath) as f:
                m = json.load(f)
        except (OSError, ValueError) as e:
            print("ERR manifest unreadable: %s: %s" % (mpath, e), flush=True)
            return 1
        for c in m.get("cues") or []:
            jobs.append((m.get("track"), c))

    t0 = time.time()
    req = recognizer(custom, a.revision)
    results, failures = [], []
    total = len(jobs)
    for k, (track, c) in enumerate(jobs, 1):
        texts, confs = [], []
        for img in c.get("images") or []:
            try:
                lines, conf = read_png(img["png"], req)
            except Exception as e:  # noqa: BLE001 — one bad image is a failure, not a dead worker
                failures.append({"png": img.get("png"), "error": str(e)[:200]})
                continue
            texts.extend(lines)
            if lines:
                confs.append(conf)
        results.append({"track": track, "cue": c.get("cue"), "start_cs": c.get("start_cs"),
                        "end_cs": c.get("end_cs"), "text": "\n".join(texts),
                        "confidence": round(sum(confs) / len(confs), 3) if confs else 0.0})
        if k % 25 == 0 or k == total:
            print("PROGRESS %d/%d" % (k, total), flush=True)

    tmp = a.out + ".part"
    with open(tmp, "w") as f:
        json.dump({"schema": 1, "revision": a.revision, "custom_words": len(custom),
                   "results": results, "failures": failures,
                   "seconds": round(time.time() - t0, 1)}, f)
    os.replace(tmp, a.out)
    print("OCR %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
