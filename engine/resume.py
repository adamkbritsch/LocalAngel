"""A killed or deactivated scan picks up where it stopped.

User-dictated 2026-10-07: "I killed the app and started it again and it started all the way from the
fucking beginning, fix that" — and then "it should continue where it left off when re-activated, not
at the beginning of the step". A Pass 1 is hours of work — Drive (2011): download 17 min, extract 14,
transcribe 6, detection 2 h 42 — and every stage leaves its output in the film's own scratch folder.
Nothing used to look at it: the restarted scan truncated the 47 GB source it had finished downloading
and redid every stage from frame 0.

Two levels:
  - WITHIN a step, where the step is long enough to matter: the download continues from the byte it
    reached (transfer.download, FTP REST) and detection from the last frame it finished
    (worker/lib/run_detect.py checkpoints). Pass 2's render already continues by segment.
  - BETWEEN steps: `stages.json` in the folder records each finished stage with the source's
    fingerprint and the parameters that shaped its output, and a finished stage is not run again. A
    stage about to run forgets itself and the stages BUILT ON IT first (its DEPENDENTS — re-transcribing
    must not throw away a detection that never read the transcript), so a kill mid-run can never leave
    a record vouching for half an output. A folder from before this file existed is ADOPTED stage by
    stage only when its output passes the same structural checks the scan applies to fresh output
    (see pass1).
"""

import json
import os
import time

FILE_NAME = "stages.json"
# What each stage's output is built on. Re-running a stage forgets its dependents.
# 2026-12-27: the sound is pulled by itself, before the picture, so the transcript is built on
# "audio" and no longer on "extract" — re-running the picture decode (new VidAngel windows) must
# not throw away twenty minutes of transcription. The subtitle read depends on neither.
DEPENDENTS = {"audio": ("transcribe",), "extract": ("detect",)}


def _path(out_dir):
    return os.path.join(out_dir, FILE_NAME)


def load(out_dir):
    try:
        with open(_path(out_dir)) as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(out_dir, doc):
    os.makedirs(out_dir, exist_ok=True)
    tmp = _path(out_dir) + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    os.replace(tmp, _path(out_dir))


def _plain(params):
    """JSON round-trip, so a tuple and a list compare equal after a reload."""
    return json.loads(json.dumps(params, sort_keys=True))


def reusable(out_dir, fingerprint, stage, params):
    """True when `stage` finished earlier for this fingerprint with exactly these parameters."""
    doc = load(out_dir)
    if doc.get("fingerprint") != fingerprint:
        return False
    rec = (doc.get("stages") or {}).get(stage)
    return bool(rec) and rec.get("params") == _plain(params)


def of_another_file(out_dir, fingerprint):
    """True when the folder holds the scan of a file that is not this one. What cannot be told is not."""
    was = load(out_dir).get("fingerprint")
    return bool(was and fingerprint and was != fingerprint)


def done(out_dir, fingerprint, stage, params, adopted=False):
    """Record `stage` as finished for this fingerprint and these parameters."""
    doc = load(out_dir)
    if doc.get("fingerprint") != fingerprint:
        doc = {"fingerprint": fingerprint, "stages": {}}
    doc.setdefault("stages", {})[stage] = {"params": _plain(params), "at": time.time(),
                                           "adopted": bool(adopted)}
    _save(out_dir, doc)


def forget(out_dir, stage):
    """`stage` is about to run again: it and every stage built on it are no longer finished."""
    doc = load(out_dir)
    stages = doc.get("stages") or {}
    gone = [stage] + list(DEPENDENTS.get(stage, ()))
    if any(s in stages for s in gone):
        for s in gone:
            stages.pop(s, None)
        _save(out_dir, doc)
