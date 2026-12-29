"""Engine side of the worker seam. Spawns the inference venv and parses its line markers.

The engine never imports the worker's dependencies — that quarantine is the whole point. It knows
only three markers: PROGRESS <done>/<total>, DETECTIONS <path>, ERR <reason>.
"""

import functools
import os
import re
import subprocess

import cancel
import procs

WORKER_PY = os.path.expanduser("~/discretion/worker/.venv/bin/python")
RUN_DETECT = os.path.expanduser("~/discretion/worker/lib/run_detect.py")
RUN_EMBED = os.path.expanduser("~/discretion/worker/lib/run_embed.py")
RUN_AUDIO = os.path.expanduser("~/discretion/worker/lib/run_audio.py")
RUN_FACES = os.path.expanduser("~/discretion/worker/lib/run_faces.py")
RUN_OCR = os.path.expanduser("~/discretion/worker/lib/run_ocr.py")
RUN_CAPTION = os.path.expanduser("~/discretion/worker/lib/run_caption.py")
RUN_DESCRIBE = os.path.expanduser("~/discretion/worker/lib/run_describe.py")
RUN_FILL = os.path.expanduser("~/discretion/worker/lib/run_fill.py")
RUN_VOICE = os.path.expanduser("~/discretion/worker/lib/run_voice.py")
RUN_ALIGN = os.path.expanduser("~/discretion/worker/lib/run_align.py")
RUN_FOLLOW = os.path.expanduser("~/discretion/worker/lib/run_follow.py")

_PROGRESS = re.compile(r"^PROGRESS (\d+)/(\d+)")
_DETECTIONS = re.compile(r"^DETECTIONS (.+)$")
_EMBEDDINGS = re.compile(r"^EMBEDDINGS (.+)$")
_AUDIO = re.compile(r"^AUDIO_EVENTS (.+)$")
_FACES = re.compile(r"^FACES (.+)$")
_OCR = re.compile(r"^OCR (.+)$")
_CAPTIONS = re.compile(r"^CAPTIONS (.+)$")
_DESCRIPTIONS = re.compile(r"^DESCRIPTIONS (.+)$")
_FILLS = re.compile(r"^FILLS (.+)$")
_VOICES = re.compile(r"^VOICES (.+)$")
_FOLLOWED = re.compile(r"^FOLLOWED (.+)$")
_ERR = re.compile(r"^ERR (.+)$")


# A worker that has used no processor for this long, while no AI session holds it, has hung and is ended.
# The `timeout`s below are only for one that has said its last and does not go: each is read line by line
# until then, and one that hung held the film for good (bug read 2026-12-29).
STILL_SECONDS = 300.0
STILL = "the worker stopped working and was ended"


def build_detect_command(frames_dir, out_json, stride, size=None, cpu=False,
                         python=WORKER_PY, script=RUN_DETECT, detail_dir=None,
                         person_limit=None, windows=None):
    """PURE.

    `detail_dir` turns on the person-crop tier. It is a directory rather than a flag because the tier
    cannot run against the inference frames at all: cropping a person out of a 640-wide frame recovers
    no resolution, so without full-resolution frames to crop there is nothing to offer.

    `windows` is the spec string ("start-end,start-end" in SOURCE frames) for a VIDANGEL-SCOPED run
    (2026-12-26, Saw): detection only runs around the nudity VidAngel found instead of the whole
    timeline. The caller owns the spec format; this passes it through untouched."""
    cmd = [python, script, "--frames", frames_dir, "--out", out_json, "--stride", str(stride)]
    if size:
        cmd += ["--size", str(size)]
    if cpu:
        cmd += ["--cpu"]
    if detail_dir:
        cmd += ["--detail", detail_dir]
    if person_limit:
        cmd += ["--person-limit", str(person_limit)]
    if windows:
        cmd += ["--windows", windows]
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
    m = _AUDIO.match(line)
    if m:
        return ("audio_events", m.group(1))
    m = _FACES.match(line)
    if m:
        return ("faces", m.group(1))
    m = _OCR.match(line)
    if m:
        return ("ocr", m.group(1))
    m = _CAPTIONS.match(line)
    if m:
        return ("captions", m.group(1))
    m = _DESCRIPTIONS.match(line)
    if m:
        return ("descriptions", m.group(1))
    m = _FILLS.match(line)
    if m:
        return ("fills", m.group(1))
    m = _VOICES.match(line)
    if m:
        return ("voices", m.group(1))
    m = _FOLLOWED.match(line)
    if m:
        return ("followed", m.group(1))
    m = _ERR.match(line)
    if m:
        return ("error", m.group(1))
    return (None, None)


def _asked_again(run):
    """A worker that holds much memory is ended when a local AI session starts (procs.KEEP_MIB) and
    asked again here: it stands still until the session is over, then does its work anew."""
    @functools.wraps(run)
    def ask(*args, **kw):
        while True:
            ok, why = run(*args, **kw)
            if ok or why != procs.GAVE_WAY:
                return ok, why
    return ask


@_asked_again
def run_detect(frames_dir, out_json, stride, size=None, cpu=False, on_progress=None, timeout=None,
               detail_dir=None, person_limit=None, abort=None, windows=None):
    """(ok, reason). Streams the worker's markers so the UI can show progress live.

    `abort` is watched by a thread rather than checked per line. Detection is the longest stage of a
    scan and prints progress only every fiftieth frame, so a check between lines would take as long
    to notice a cancellation as fifty frames of inference — and a worker still loading its models has
    printed nothing at all yet.

    THE CANCELLED CHECK COMES BEFORE THE RETURN CODE. A killed child exits -15, which reads exactly
    like a crashed one; reporting it as "worker exited -15" would mark a film failed for having been
    removed."""
    cmd = build_detect_command(frames_dir, out_json, stride, size, cpu,
                              detail_dir=detail_dir, person_limit=person_limit,
                              windows=windows)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "worker failed to start: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    err, tail = None, []
    try:
        for line in p.stdout:
            kind, value = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(value[0], value[1])
            elif kind == "error":
                err = value
            elif kind is None and line.strip():
                tail = tail[-3:] + [line.rstrip()]
        p.wait(timeout=timeout)
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if err:
        return False, err
    if p.returncode != 0:
        return False, "worker exited %d: %s" % (p.returncode, "\n".join(tail))
    return True, "detections written"


def build_embed_command(frames_dir, out_npz, revision=2, python=WORKER_PY, script=RUN_EMBED):
    """PURE. Embed a frames directory with Apple's Vision feature print.

    The revision is passed EXPLICITLY. Apple ships more than one and the default is whatever the OS
    prefers, so leaving it implicit means a system update can silently move every embedding and
    invalidate every trained probe without anything failing."""
    return [python, script, "--frames", frames_dir, "--out", out_npz,
            "--revision", str(int(revision))]


@_asked_again
def run_embed(frames_dir, out_npz, revision=2, on_progress=None, timeout=None, abort=None):
    """(ok, reason). Runs the embedding worker as a subprocess, same seam as run_detect."""
    cmd = build_embed_command(frames_dir, out_npz, revision)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the embedding worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced = None, None
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "embeddings":
                produced = payload
            elif kind == "error":
                last_err = payload
        p.wait(timeout=timeout)
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or "embedding worker exited %s" % p.returncode
    return True, produced


def build_audio_command(wav, model, out_npz, window=2.0, hop=1.0, python=WORKER_PY,
                        script=RUN_AUDIO):
    """PURE. Tag a 16 kHz mono WAV with CED.

    The window is explicit because it is a measured choice, not a default: CED's scores hold at 2 s
    and above (0.77-0.78 on the same speech at 2/3/5/10 s) and collapse below it (0.60 at 1 s, 0.21
    at 0.5 s), so a caller that shortened it would quietly get a weaker detector."""
    return [python, script, "--wav", wav, "--model", model, "--out", out_npz,
            "--window", str(window), "--hop", str(hop)]


@_asked_again
def run_audio(wav, model, out_npz, window=2.0, hop=1.0, on_progress=None, timeout=None,
              abort=None):
    """(ok, reason). Runs the audio event worker as a subprocess."""
    try:
        p = subprocess.Popen(build_audio_command(wav, model, out_npz, window, hop),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the audio worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced = None, None
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "audio_events":
                produced = payload
            elif kind == "error":
                last_err = payload
        p.wait(timeout=timeout)
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or "audio worker exited %s" % p.returncode
    return True, produced


def build_faces_command(frames_dir, cast_json, model, out_json, only=None,
                        python=WORKER_PY, script=RUN_FACES):
    """PURE. Identify faces in extracted frames against a film's cast.

    `only` restricts the work to the frames that actually matter — the ones inside a masked moment —
    because identifying every face in a film is most of an hour for an answer nobody reads."""
    cmd = [python, script, "--frames", frames_dir, "--cast", cast_json,
           "--model", model, "--out", out_json]
    if only:
        cmd += ["--only", ",".join(str(int(f)) for f in only)]
    return cmd


@_asked_again
def run_faces(frames_dir, cast_json, model, out_json, only=None, on_progress=None,
              timeout=None, abort=None):
    """(ok, reason)."""
    try:
        p = subprocess.Popen(build_faces_command(frames_dir, cast_json, model, out_json, only),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the face worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced = None, None
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "faces":
                produced = payload
            elif kind == "error":
                last_err = payload
        p.wait(timeout=timeout)
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or "face worker exited %s" % p.returncode
    return True, produced


def build_ocr_command(manifests, out_json, custom_words=None, python=WORKER_PY, script=RUN_OCR):
    """PURE. The subtitle OCR worker (worker/lib/run_ocr.py): text recognition over the PNGs
    engine/pgs.write_pngs wrote, one manifest per track. The worker picks its own reader: Apple's
    Vision on a Mac, Tesseract on Linux."""
    cmd = [python, script, "--out", out_json]
    for m in manifests:
        cmd += ["--manifest", m]
    if custom_words:
        cmd += ["--custom-words", custom_words]
    return cmd


@_asked_again
def run_ocr(manifests, out_json, custom_words=None, on_progress=None, timeout=None, abort=None):
    """(ok, path or reason). Same seam as run_embed: stdout and stderr merged and read line by line
    (a worker that fills an unread stderr pipe deadlocks), watchdog on `abort`."""
    cmd = build_ocr_command(manifests, out_json, custom_words)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the OCR worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced = None, None
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "ocr":
                produced = payload
            elif kind == "error":
                last_err = payload
        p.wait(timeout=timeout)
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or "OCR worker exited %s" % p.returncode
    return True, produced


def build_ocr_probe_command(python=WORKER_PY, script=RUN_OCR):
    """PURE. Start the subtitle reader, have it say which it is, read nothing."""
    return [python, script, "--probe"]


def parse_reader(output):
    """PURE. (name, reason) from the probe's output: its "READER <name>" line, else its
    "ERR <reason>", else (None, None)."""
    err = None
    for line in str(output or "").splitlines():
        line = line.strip()
        if line.startswith("READER "):
            return line[len("READER "):].strip() or None, None
        kind, payload = parse_marker(line)
        if kind == "error":
            err = payload
    return None, err


def build_caption_command(spec_json, out_json, python=WORKER_PY, script=RUN_CAPTION):
    """PURE. The caption worker (worker/lib/run_caption.py): each line of text drawn once as a
    coverage map, for engine/framepipe.py to lay onto a black frame."""
    return [python, script, "--spec", spec_json, "--out", out_json]


@_asked_again
def run_caption(spec_json, out_json, timeout=120, abort=None):
    """(ok, path or reason). Same seam as run_ocr. Seconds of work."""
    cmd = build_caption_command(spec_json, out_json)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the caption worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced, tail = None, None, ""
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "captions":
                produced = payload
            elif kind == "error":
                last_err = payload
            elif line.strip():
                tail = line.strip()
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            return False, "the caption worker did not finish in %ds" % timeout
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or tail[:200] or "caption worker exited %s" % p.returncode
    return True, produced


def build_describe_command(spec_json, out_json, python=WORKER_PY, script=RUN_DESCRIBE):
    """PURE. The describing worker (worker/lib/run_describe.py): one sentence on what is
    happening in a few frames, for the line under a black screen's reason (engine/describe.py)."""
    return [python, script, "--spec", spec_json, "--out", out_json]


# Loading the model is half a minute on a cold disk and each span about a second on a graphics
# chip; a film is a few hundred spans.
DESCRIBE_TIMEOUT = 3600


def run_describe(spec_json, out_json, on_progress=None, timeout=DESCRIBE_TIMEOUT, abort=None):
    """(ok, path or reason). Same seam as run_ocr. It holds the graphics card while it runs, so
    a local AI session ends it: the reason is then procs.GAVE_WAY. Whatever the reason, the
    answers it had given are in `out_json` (run_describe.py writes each as it gets it)."""
    cmd = build_describe_command(spec_json, out_json)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the describing worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, card=True)
    last_err, produced, tail = None, None, ""
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "descriptions":
                produced = payload
            elif kind == "error":
                last_err = payload
            elif line.strip():
                tail = line.strip()
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            return False, "the describing worker did not finish in %ds" % timeout
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 or not produced:
        if procs.gave_way(p):
            return False, procs.GAVE_WAY
        return False, last_err or tail[:200] or "describing worker exited %s" % p.returncode
    return True, produced


def build_follow_command(spec_json, out_json, python=WORKER_PY, script=RUN_FOLLOW):
    """PURE. Following a written word and painting its pictures: files and markers, like the others."""
    return [python, script, "--spec", spec_json, "--out", out_json]


@_asked_again
def run_follow(spec_json, out_json, on_progress=None, timeout=None, abort=None):
    """(ok, path or reason). Same seam as run_ocr: it needs no graphics card, and one that a local AI session ended for
    its memory is asked again."""
    try:
        p = subprocess.Popen(build_follow_command(spec_json, out_json), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the following worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, again=True)
    last_err, produced, tail = None, None, ""
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "followed":
                produced = payload
            elif kind == "error":
                last_err = payload
            elif line.strip():
                tail = line.strip()
        p.wait(timeout=timeout)
    finally:
        stop()
        p.stdout.close()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 and procs.gave_way(p):
        return False, procs.GAVE_WAY
    if p.returncode != 0 or not produced:
        return False, last_err or tail[:200] or "following worker exited %s" % p.returncode
    return True, produced


def build_fill_command(spec_json, out_json, python=WORKER_PY, script=RUN_FILL, device=None):
    """PURE. The fill worker (worker/lib/run_fill.py): the sound that goes where a muted word
    was, made from the film either side of it (engine/soundfill.py). `device` "cpu" keeps it
    off a graphics card another program has."""
    cmd = [python, script, "--spec", spec_json, "--out", out_json]
    return cmd + ["--device", device] if device else cmd


# The model loads in seconds and a window of sound is separated in about one on a graphics
# chip; a film with five hundred muted words is some minutes.
FILL_TIMEOUT = 3600


def run_fill(spec_json, out_json, on_progress=None, timeout=FILL_TIMEOUT, abort=None,
             device=None):
    """(ok, path or reason). Same seam as run_describe, procs.GAVE_WAY included."""
    cmd = build_fill_command(spec_json, out_json, device=device)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the fill worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, card=device != "cpu", again=True)
    last_err, produced, tail = None, None, ""
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "fills":
                produced = payload
            elif kind == "error":
                last_err = payload
            elif line.strip():
                tail = line.strip()
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            return False, "the fill worker did not finish in %ds" % timeout
    finally:
        stop()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 or not produced:
        if procs.gave_way(p):
            return False, procs.GAVE_WAY
        return False, last_err or tail[:200] or "fill worker exited %s" % p.returncode
    return True, produced


def build_align_command(spec_json, out_json, python=WORKER_PY, script=RUN_ALIGN):
    """PURE. The word aligner (worker/lib/run_align.py): where in a line's sound each of its known
    words is said (engine/wordplace.py, which also runs it)."""
    return [python, script, "--spec", spec_json, "--out", out_json]


def build_voice_command(spec_json, out_json, python=WORKER_PY, script=RUN_VOICE):
    """PURE. The voice worker (worker/lib/run_voice.py): the lines of a silent black screen, each
    in the voice of who says it (engine/voices.py)."""
    return [python, script, "--spec", spec_json, "--out", out_json]


# Some seconds a line on a graphics chip, and a long film has some hundred.
VOICE_TIMEOUT = 7200


def run_voice(spec_json, out_json, on_progress=None, timeout=VOICE_TIMEOUT, abort=None):
    """(ok, path or reason). Same seam as run_describe, procs.GAVE_WAY included: the lines it had
    made are in `out_json`, and it goes on from there when it is asked again."""
    cmd = build_voice_command(spec_json, out_json)
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             errors="replace", bufsize=1)
    except OSError as e:
        return False, "could not start the voice worker: %s" % e
    stop = procs.watchdog(p, abort, stuck=STILL_SECONDS, card=True)
    last_err, produced, tail = None, None, ""
    try:
        for line in p.stdout:
            kind, payload = parse_marker(line)
            if kind == "progress" and on_progress:
                on_progress(*payload)
            elif kind == "voices":
                produced = payload
            elif kind == "error":
                last_err = payload
            elif line.strip():
                tail = line.strip()
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            return False, "the voice worker did not finish in %ds" % timeout
    finally:
        stop()
        p.stdout.close()
    if cancel.stopped(abort):
        return False, cancel.REASON
    if procs.was_stuck(p):
        return False, STILL
    if p.returncode != 0 or not produced:
        if procs.gave_way(p):
            return False, procs.GAVE_WAY
        return False, last_err or tail[:200] or "voice worker exited %s" % p.returncode
    return True, produced
