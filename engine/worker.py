"""Engine side of the worker seam. Spawns the inference venv and parses its line markers.

The engine never imports the worker's dependencies — that quarantine is the whole point. It knows
only three markers: PROGRESS <done>/<total>, DETECTIONS <path>, ERR <reason>.
"""

import os
import re
import subprocess

WORKER_PY = os.path.expanduser("~/discretion/worker/.venv/bin/python")
RUN_DETECT = os.path.expanduser("~/discretion/worker/lib/run_detect.py")
RUN_EMBED = os.path.expanduser("~/discretion/worker/lib/run_embed.py")

_PROGRESS = re.compile(r"^PROGRESS (\d+)/(\d+)")
_DETECTIONS = re.compile(r"^DETECTIONS (.+)$")
_EMBEDDINGS = re.compile(r"^EMBEDDINGS (.+)$")
_ERR = re.compile(r"^ERR (.+)$")


def build_detect_command(frames_dir, out_json, stride, size=None, cpu=False,
                         python=WORKER_PY, script=RUN_DETECT):
    """PURE."""
    cmd = [python, script, "--frames", frames_dir, "--out", out_json, "--stride", str(stride)]
    if size:
        cmd += ["--size", str(size)]
    if cpu:
        cmd += ["--cpu"]
    return cmd


def parse_marker(line):
    """PURE. (kind, value) for a worker line, or (None, None)."""
    line = (line or "").strip()
    m = _PROGRESS.match(line)
    if m:
        return ("progress", (int(m.group(1)), int(m.group(2))))
    m = _DETECTIONS.match(line)
    if m:
        return ("detections", m.group(1))
    m = _EMBEDDINGS.match(line)
    if m:
        return ("embeddings", m.group(1))
    m = _ERR.match(line)
    if m:
        return ("error", m.group(1))
    return (None, None)


def run_detect(frames_dir, out_json, stride, size=None, cpu=False, on_progress=None, timeout=None):
    """(ok, reason). Streams the worker's markers so the UI can show progress live."""
    cmd = build_detect_command(frames_dir, out_json, stride, size, cpu)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return False, "worker failed to start: %s" % e
    err = None
    for line in p.stdout:
        kind, value = parse_marker(line)
        if kind == "progress" and on_progress:
            on_progress(value[0], value[1])
        elif kind == "error":
            err = value
    p.wait(timeout=timeout)
    if err:
        return False, err
    if p.returncode != 0:
        tail = "\n".join((p.stderr.read() or "").splitlines()[-4:])
        return False, "worker exited %d: %s" % (p.returncode, tail)
    return True, "detections written"


def build_embed_command(frames_dir, out_npz, revision=2, python=WORKER_PY, script=RUN_EMBED):
    """PURE. Embed a frames directory with Apple's Vision feature print.

    The revision is passed EXPLICITLY. Apple ships more than one and the default is whatever the OS
    prefers, so leaving it implicit means a system update can silently move every embedding and
    invalidate every trained probe without anything failing."""
    return [python, script, "--frames", frames_dir, "--out", out_npz,
            "--revision", str(int(revision))]


def run_embed(frames_dir, out_npz, revision=2, on_progress=None, timeout=None):
    """(ok, reason). Runs the embedding worker as a subprocess, same seam as run_detect."""
    cmd = build_embed_command(frames_dir, out_npz, revision)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             bufsize=1)
    except OSError as e:
        return False, "could not start the embedding worker: %s" % e
    last_err, produced = None, None
    for line in p.stdout:
        kind, payload = parse_marker(line)
        if kind == "progress" and on_progress:
            on_progress(*payload)
        elif kind == "embeddings":
            produced = payload
        elif kind == "error":
            last_err = payload
    p.wait(timeout=timeout)
    if p.returncode != 0 or not produced:
        return False, last_err or "embedding worker exited %s" % p.returncode
    return True, produced
