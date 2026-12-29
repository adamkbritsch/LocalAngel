"""What a stopped fill had finished, so the next run goes on from there.

WHY (decided 2026-12-28: activated again, a film goes on inside the step it was stopped in, not at the
beginning of it). A fill is about 5 s a word on 421 words, and Deactivate, a deploy or a
local AI session ends this process at any moment.

A finished word, sentence or stretch of a scene is a file of its own, NAMED BY A CHECKSUM OF ALL
THAT WENT INTO IT: the sound round it to the sample, the mutes, the engine's name for the models
and the text of the code. So nothing has to be compared or cleared when the level, the film, the
library or the code changes: what is asked for then has another name. It is the same sound the
gate would have been asked about (test_run_fill.CarryOnTests: byte for byte), and is asked about
again. The engine takes the folder away when the track is finished (soundfill.track).
"""

import hashlib
import json
import os
import zipfile

import numpy as np

# Every module that makes the sound (test_kept.py follows the imports).
CODE = ("run_fill.py", "kept.py", "fillcore.py", "scenebed.py", "softscene.py", "plotsounds.py",
        "roomtone.py", "separator.py", "splitter.py", "audio_events.py", "quiet_ort.py")


def code_mark():
    """A checksum of CODE as it is on disk."""
    h = hashlib.sha256()
    for name in CODE:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


class Kept(object):
    def __init__(self, job):
        """`job`: {"dir": folder, "by": who makes the sound}, or None: nothing is kept."""
        self.dir = (job or {}).get("dir")
        self.by = "%s %s" % ((job or {}).get("by"), code_mark()) if self.dir else ""

    def name(self, what, arrays, rest):
        """The name of a piece: a checksum of the sound it is made from and of `rest` (JSON)."""
        if not self.dir:
            return ""
        h = hashlib.sha256(json.dumps([self.by, what, [[a.dtype.str, a.shape] for a in arrays], rest]).encode())
        for a in arrays:
            h.update(np.ascontiguousarray(a).tobytes())
        return h.hexdigest()

    def get(self, name):
        """(doc, arrays), or None when it was not finished."""
        if not self.dir:
            return None
        try:
            with np.load(os.path.join(self.dir, name + ".npz"), allow_pickle=False) as z:
                doc = json.loads(z["doc"].tobytes().decode())
                return doc["doc"], [z["a%d" % i] for i in range(doc["n"])]
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            return None

    def put(self, name, doc, arrays):
        if not self.dir:
            return
        path = os.path.join(self.dir, name + ".npz")
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(path + ".part", "wb") as f:
                np.savez(f, doc=np.frombuffer(json.dumps({"doc": doc, "n": len(arrays)}).encode(), dtype=np.uint8),
                         **dict(("a%d" % i, a) for i, a in enumerate(arrays)))
            os.replace(path + ".part", path)
        except OSError as e:
            print("NOTE what is finished cannot be kept for a run after a stop: %s" % str(e)[:200], flush=True)
            self.dir = None
