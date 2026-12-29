"""The part-sent editions on the NAS, and whose they are.

An upload is staged under a name nobody would recognise, at the share's root (transfer.STAGE_DIR),
and stays there when it is stopped or fails, so the next try continues from the byte it reached.
Whoever stops caring about the film has to take it away again, and nothing could: only the pass
that was sending it knew where it was, so a film paused in its upload and then removed left up to
40 GB there for good (found 2026-12-28). Every stage is written down here BEFORE its first byte
and struck off once the edition is in its place, so what is left over can always be told.

`stages.json` in the state folder: {the edition's final NAS path: the film's fingerprint}.
"""

import json
import os
import threading

_LOCK = threading.Lock()            # the supervisor's thread and the server's both write it


def path_for(state_dir):
    return os.path.join(state_dir, "stages.json")


def load(path):
    """{final: film}. Empty when it cannot be read: a stage nobody knows of is only disk."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in doc.items()} if isinstance(doc, dict) else {}


def _change(path, change):
    with _LOCK:
        doc = load(path)
        change(doc)
        with open(path + ".part", "w") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
        os.replace(path + ".part", path)


def begin(path, final, film):
    """`film`'s edition is about to be sent to `final`."""
    _change(path, lambda doc: doc.__setitem__(final, film))


def end(path, final):
    """`final` is in its place, or its stage is gone."""
    _change(path, lambda doc: doc.pop(final, None))


def left(doc, films):
    """PURE. The stages of films that are not in `films`, the fingerprints still queued."""
    return sorted(final for final, film in doc.items() if film not in films)


def others(doc, final, film):
    """PURE. What the same film began to send under another name (another level, other filters):
    this edition is the one being made now, so those will never be finished."""
    return sorted(f for f, owner in doc.items() if owner == film and f != final)


def discard(path, finals, drop=None):
    """[(final, ok, why)]. Take those stages off the NAS. One it could not reach stays written
    down, for the next time."""
    if drop is None:
        import transfer
        drop = transfer.discard_stage
    said = []
    for final in finals:
        ok, why = drop(final)
        if ok:
            end(path, final)
        said.append((final, ok, why))
    return said
