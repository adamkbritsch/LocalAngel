"""The arm gate. Nothing heavy runs until every hard check passes.

Contract copied from Visionary's preflight.py, deliberately, because its shape is what makes the
in-app Setup section and the CLI agree: each check is a dict with `id`, `ok`, `severity`
("fail" | "warn"), `detail` and `fix`. `fix` is a string a human or an agent can act on verbatim.

Exit codes: 0 all pass, 1 at least one hard failure, 2 warnings only.
"""

from __future__ import print_function

import argparse
import json
import os
import shutil
import subprocess
import sys

import diskroom
import models
import versions

WORKER_PY = os.path.expanduser("~/discretion/worker/.venv/bin/python")
SCRATCH = os.path.expanduser("~/expurgate-scratch")


def _check(cid, ok, detail, fix="", severity="fail"):
    return {"id": cid, "ok": bool(ok), "severity": severity, "detail": detail, "fix": fix}


def _ffmpeg_list(kind, ffmpeg=versions.FFMPEG):
    """`-filters` / `-encoders` / `-bsfs` output, or '' when ffmpeg is missing."""
    try:
        return subprocess.run([ffmpeg, "-hide_banner", "-" + kind],
                              capture_output=True, text=True, timeout=30).stdout or ""
    except (subprocess.SubprocessError, OSError):
        return ""


def check_tools():
    out = []
    for tool in versions.BREW_TOOLS:
        path = versions.tool_path(tool)   # was hardcoded /opt/homebrew/bin — every Ally tool read missing
        out.append(_check("tool:" + tool, os.path.exists(path),
                          path if os.path.exists(path) else "missing",
                          versions.BREW_INSTALL_HINT))
    whisper = versions.WHISPER_CLI
    out.append(_check("tool:whisper-cli", os.path.exists(whisper),
                      whisper if os.path.exists(whisper) else "missing",
                      "brew install whisper.cpp"))
    return out


def check_ffmpeg_features():
    """The features Discretion cannot run without. A Homebrew rebuild can silently drop one."""
    out = []
    filters = _ffmpeg_list("filters")
    if not filters:
        return [_check("ffmpeg:features", False, "ffmpeg did not run",
                       versions.BREW_INSTALL_HINT)]
    for f in versions.REQUIRED_FILTERS:
        out.append(_check("filter:" + f, (" " + f + " ") in filters,
                          "present" if (" " + f + " ") in filters else "absent",
                          "reinstall ffmpeg: " + versions.BREW_INSTALL_HINT))
    encoders = _ffmpeg_list("encoders")
    for e in versions.REQUIRED_ENCODERS:
        out.append(_check("encoder:" + e, (" " + e + " ") in encoders,
                          "present" if (" " + e + " ") in encoders else "absent",
                          "reinstall ffmpeg: " + versions.BREW_INSTALL_HINT))
    bsfs = _ffmpeg_list("bsfs")
    for b in versions.REQUIRED_BSFS:
        out.append(_check("bsf:" + b, b in bsfs,
                          "present" if b in bsfs else "absent",
                          "reinstall ffmpeg: " + versions.BREW_INSTALL_HINT))
    # libplacebo is deliberately NOT required — this build has none, which is why tonemapping is
    # CPU zimg and why the extraction decimates before it. Recorded as information, not a gate.
    out.append(_check("ffmpeg:libplacebo", True,
                      "absent (expected) — tonemapping is CPU zscale+tonemap",
                      "", severity="warn") if "libplacebo" not in filters else
               # Information either way, so warn severity either way: at the default this row
               # read as a FAILABLE check with no fix on any ffmpeg that has the filter (the
               # Ally's does; found 2026-12-27).
               _check("ffmpeg:libplacebo", True, "present (unexpected, and welcome)", "",
                      severity="warn"))
    return out


# Fix strings are carried on PASSING checks too, not only failing ones. Visionary learned this:
# a row whose shape changes with its outcome leaves the UI with a blank remedy the one time it is
# needed, and a test that pins "every failable check offers a fix" catches it immediately.
WORKER_FIX = ("cd ~/discretion/worker && uv venv --python %s .venv && "
              "uv pip install --python .venv/bin/python -r requirements.txt"
              % versions.WORKER_PYTHON)


# APPLE VISION IS macOS ONLY, so on Linux its absence is a fact about the machine, not a broken
# install, and no command fixes it. As a hard failure it kept the Ally's gear red for good
# (found 2026-12-27). Nothing in the filters-first pipeline needs it there: the detector, the
# checks and the faces that use Vision do not run in it, and subtitles stored as pictures are
# read by Tesseract (check_subtitle_reader). So on Linux it is not listed at all.
READER_FIX = ("this machine needs Tesseract's library with its English data: "
              "brew install tesseract")


def probe_env(environ=None):
    """PURE. The environment an import probe of the worker's python runs in: this one, with
    onnxruntime's telemetry off. Importing that library is enough to start it posting to
    Microsoft (worker/lib/quiet_ort.py, live-caught 2026-12-28), and a probe imports it
    bare, so every look at Setup sent a report."""
    env = dict(os.environ if environ is None else environ)
    env["ORT_DISABLE_TELEMETRY"] = "1"
    return env


def check_worker(platform=None):
    """The inference venv. A missing import here is the difference between a working detector and a
    stage that fails on the first film of an overnight batch."""
    linux = (platform or sys.platform) == "linux"
    if not os.path.exists(WORKER_PY):
        return [_check("worker:venv", False, "no venv at %s" % WORKER_PY, WORKER_FIX)]
    probe = ("import json;"
             "m={};"
             "exec('for n in (\"numpy\",\"onnxruntime\",\"cv2\",\"nudenet\",\"Vision\",\"PIL\"):\\n"
             " try:\\n  __import__(n); m[n]=True\\n except Exception as e:\\n  m[n]=str(e)');"
             "print(json.dumps(m))")
    try:
        r = subprocess.run([WORKER_PY, "-c", probe], capture_output=True, text=True, timeout=120,
                           env=probe_env())
        mods = json.loads(r.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return [_check("worker:venv", False, "probe failed: %s" % e, WORKER_FIX)]
    out = [_check("worker:venv", True, WORKER_PY, WORKER_FIX)]
    for name, val in sorted(mods.items()):
        if name == "Vision" and linux and val is not True:
            continue
        out.append(_check("worker:" + name, val is True,
                          "importable" if val is True else str(val)[:120],
                          "uv pip install --python %s -r ~/discretion/worker/requirements.txt"
                          % WORKER_PY))
    return out


def check_subtitle_reader(run=None, platform=None):
    """Can subtitles stored as pictures be read on this machine? Asked for real: the worker
    starts its reader and names it.

    Only where the reader is not Vision (a Mac's Vision is already a hard check above). A
    WARNING: without it a film is still filtered from its transcript and VidAngel's map, but
    the subtitle cross-check finds no word the transcript missed, and the lines on a black
    screen come from the transcript. Live-caught 2026-12-27: the Ally had no reader, said
    "0 subtitle line(s)" for every film, and nothing here mentioned it."""
    import subtitles
    import worker as worker_mod
    if subtitles.reader_name(platform) == subtitles.VISION_READER:
        return []
    cid = "worker:subtitle reader"
    if not os.path.exists(WORKER_PY):
        return []                                   # check_worker has already said so
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=120))
    try:
        r = run(worker_mod.build_ocr_probe_command())
        name, why = worker_mod.parse_reader((r.stdout or "") + "\n" + (r.stderr or ""))
    except (subprocess.SubprocessError, OSError) as e:
        name, why = None, "the reader could not be started: %s" % e
    if name:
        return [_check(cid, True, "%s reads subtitles stored as pictures" % name, READER_FIX)]
    return [_check(cid, False, "subtitles stored as pictures cannot be read on this machine: %s"
                   % (why or "the reader said nothing"), READER_FIX, severity="warn")]


def check_captions(run=None, font=None):
    """Can the words on a black screen actually be drawn on this machine? Asked for real: one
    line, through the worker, read back.

    A WARNING, not a failure: a film with no captions is still a correctly filtered film
    (captions.font_path). But it is asked HERE, because the way this was last learned was a
    render dying at its first covered stretch (2026-12-27, when the caption was an ffmpeg filter
    Homebrew had stopped shipping)."""
    import tempfile
    import captions
    import framepipe
    import worker as worker_mod
    fix = ("uv pip install --python %s -r ~/discretion/worker/requirements.txt" % WORKER_PY)
    font = font or captions.font_path()
    if not font:
        return [_check("render:captions", False, "no font on this machine: black screens will "
                       "carry no words", "install a sans font (Noto Sans, Liberation Sans)",
                       severity="warn")]
    d = tempfile.mkdtemp(prefix="expurgate-caption-")
    try:
        spec = captions.worker_spec({"x": "Picture blacked out"}, font, (1920, 1080, 0, 0), d)
        spec_path, out = os.path.join(d, "spec.json"), os.path.join(d, "drawn.json")
        with open(spec_path, "w") as f:
            json.dump(spec, f)
        ok, got = (run or worker_mod.run_caption)(spec_path, out)
        if ok:
            try:
                with open(got) as f:
                    res = json.load(f)["results"][0]
                with open(res["pgm"], "rb") as f:
                    w, h, _data = framepipe.read_pgm(f.read())
                return [_check("render:captions", True,
                               "drawn with %s (%dx%d)" % (os.path.basename(font), w, h), fix,
                               severity="warn")]
            except (OSError, ValueError, KeyError, IndexError, framepipe.PipeError) as e:
                got = "the drawn line could not be read: %s" % e
        return [_check("render:captions", False, "black screens will carry no words: %s"
                       % str(got)[:160], fix, severity="warn")]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check_engine_deps():
    """The engine's own numpy, as the APP runs it: `python3 -I`, which hides the user site-packages
    (deps.py). Live-caught 2026-10-07 — a scan died at the gore probe after an hour of work."""
    import deps
    ok, detail = deps.check_isolated()
    return [_check("engine:isolated-imports", ok, detail,
                   " ".join(deps.install_command()))]


def check_models(deep=False):
    """Byte-size (and optionally hash) verification of every fetched model.

    Shallow by default so the UI can poll; `--deep` hashes, which is what catches a mirror that
    served the wrong bytes at the right length."""
    out = []
    for name, (ok, why) in sorted(models.status(deep=deep).items()):
        out.append(_check("model:" + name, ok, why,
                          "python3 -c \"import sys; sys.path.insert(0,'engine'); "
                          "import models; print(models.fetch('%s'))\"" % name))
    return out


def check_disk():
    """How much room the engine's disk has, said as the largest film that fits. NEVER a hard
    failure and never a fixed number of GB (live-caught 2026-12-27 on the Ally, the backend:
    101 GB free failed this check on "need 120", a floor taken from one MacBook, so the app's
    Setup read "broken" on a machine that had just rendered a 47 GB film's scan and the suite
    failed on the one machine films are made on). Room is asked per film, against that film's
    own size, as it starts (diskroom.py); this line only says where the disk stands."""
    free = diskroom.free_gb(SCRATCH)
    if free is None:
        return [_check("disk:scratch", False,
                       "the free space on the disk LocalAngel works on could not be read",
                       "each film is still checked against its own size as it starts",
                       severity="warn")]
    fits = diskroom.fits_gb(free)
    detail = ("%d GB free: room for a film of up to %d GB (while it is made, a film takes %d GB and %d times "
              "its size)" % (int(free), fits, diskroom.WORKING_GB, 1 + diskroom.PICTURES))
    return [_check("disk:scratch", fits >= 1, detail,
                   "free space on the disk LocalAngel works on: no film fits", severity="warn")]


def check_visionary():
    """Coexistence, not a hard gate — and never a requirement (user-dictated 2026-10-07: LocalAngel
    must work completely without Visionary). A bare TCP probe, not /api/state: that payload is
    hundreds of KB and timed out under load."""
    import visionary
    p = visionary.presence()
    detail = ("running — LocalAngel takes a yield lease while it works" if p["running"]
              else ("installed but not running — nothing to yield to" if p["installed"]
                    else "not on this machine — LocalAngel runs on its own"))
    return [_check("visionary:presence", True, detail, "", severity="warn")]


def check_nas_config():
    """Every film comes from the NAS, so its settings are a hard requirement — and LocalAngel's OWN:
    on a Mac that never had Visionary nothing else documents them (review 2026-10-07)."""
    import transfer
    missing = transfer.config_problems()
    fix = ("cp config.example.json ~/.expurgate/config.json; chmod 600 ~/.expurgate/config.json; "
           "fill in ftp_hosts, ftp_user, ftp_pass (ftp_port if not 21)")
    if not missing:
        return [_check("nas:settings", True, "NAS host, user and password set in LocalAngel's own config", fix)]
    return [_check("nas:settings", False, "missing: %s" % ", ".join(missing), fix)]


def check_plex():
    """Cast names come from Plex. EXPURGATE'S OWN settings, so a Mac without Visionary keeps them;
    Visionary's config still works as a fallback, flagged so it can be moved."""
    import cast
    src = cast.config_source()
    if src in ("env", "expurgate"):
        return [_check("plex:settings", True, "Plex url/token in LocalAngel's own config", severity="warn")]
    fix = ('add "plex_url" and "plex_token" to ~/.expurgate/config.json (chmod 600) so cast names '
           "do not depend on Visionary")
    if src == "visionary":
        return [_check("plex:settings", False, "borrowed from Visionary's config", fix, severity="warn")]
    return [_check("plex:settings", False, "no Plex url/token — captions stay generic", fix, severity="warn")]


def check_policy():
    """The word list and the calibration — the two places where a correct-looking config can be
    enforced by nothing.

    WHY THESE ARE PREFLIGHT CHECKS AT ALL. On 2026-09-24 the lexicon's "slur" category was declared
    in CATEGORIES, mapped to severity 1 at every tier in TIERS — the strictest rule in the whole
    profile table — and contained no entries. Every slur passed through at every tier while the
    queue card reported the film filtered. Nothing failed, because nothing was wrong with the
    wiring; what was missing was underneath it. A preflight that only asks whether files and
    binaries exist cannot see that, so these ask about SUBSTANCE: does the category that must never
    be empty have anything in it, and does the calibration the detector is about to obey parse.

    The calibration check is a WARNING, not a failure. An uncalibrated machine is a supported state
    — the built-in floors are the honest default — but a calibration file that exists and cannot be
    read is not, because the detector will quietly fall back and behave differently from what the
    app's own calibration panel implies."""
    import calibration
    import lexicon

    out = []
    lx, why = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))
    # Counted off the lexicon's own built index, never off DEFAULT_ENTRIES. The first version of
    # this check fell back to the defaults when it could not find an attribute, so it reported "24
    # entries" for a lexicon containing none — a check that could not fail, which is the exact
    # failure it was written to catch.
    counts = lx.categories()
    # Not merely informational. lexicon.load falls back to the built-in defaults when a file exists
    # and cannot be parsed, which means Adam's own edits are being ignored while the app reports a
    # filtered film — the same silent-fallback shape as an unreadable calibration.
    out.append(_check("lexicon:source", not why.startswith("lexicon at"), why,
                      "fix the JSON at ~/.expurgate/lexicon.json, or delete it to use the "
                      "built-in defaults deliberately rather than by accident",
                      severity="warn"))
    for cat in ("slur", "profanity", "deity", "sexual", "crude"):
        n = counts.get(cat, 0)
        out.append(_check(
            "lexicon:" + cat, n > 0,
            "%d entr%s" % (n, "y" if n == 1 else "ies"),
            "every tier mutes this category, so an empty one is a rule enforced by nothing — add "
            "entries to ~/.expurgate/lexicon.json or restore the built-in defaults"
            if cat == "slur" else
            "add entries to ~/.expurgate/lexicon.json or restore the built-in defaults",
            severity="fail" if cat == "slur" else "warn"))

    cal_path = calibration.calibration_path(os.path.expanduser("~/.expurgate"))
    if not os.path.exists(cal_path):
        out.append(_check("calibration", True, "none — using the built-in floors", "",
                          severity="warn"))
    else:
        cal, cwhy = calibration.load(cal_path)
        out.append(_check("calibration", bool(cal),
                          calibration.summary(cal) if cal else cwhy,
                          "re-derive it, or delete %s to fall back to the built-in floors"
                          % cal_path,
                          severity="warn"))
    return out


# A contradiction between a calibration and its own evidence costs one of two things, and the project
# has already decided they are not equal. Adam's brief: "it needs to find every single nudity or
# violence moment, no mistakes, but it can make mistakes on whether something not graphic is graphic."
# So the split here is not by kind, it is by WHAT REVIEW CAN RECOVER.
#
# A verdict that costs RECALL is a hard failure. An off label produces no moment; a floor above a
# judged true detection produces no moment. There is no card, so there is nothing for Adam to correct,
# and the scan about to be spent on a 33 GB film will not look. That is precisely what an arm gate is
# for, and the evidence saying so is checked into the repo.
#
# A verdict that costs a WRONG BOX, or makes a claim the store refuses, warns. A mask verdict whose
# precision has drifted still raises a card; a mask verdict on a label that has never been right still
# raises a card; an "unmeasured" label still fires at its built-in floor. Each is wrong and each is
# Adam's to see, but review recovers all of them, and refusing to scan over a recoverable fault would
# be worse than the fault.
MISS_KINDS = ("off_with_evidence", "recall")


def check_calibration_evidence(state_dir=None, store_path=None):
    """Does the calibration still FOLLOW from the judged store as it stands now?

    SEPARATE FROM check_policy's calibration check, which asks whether the file parses. This asks
    whether it is still true. The distinction is the whole point: a calibration is a file on disk that
    outlives the evidence it was derived from, the judged store grows every time somebody judges a
    sheet, and until this check existed nothing re-asked whether the verdicts still followed. Measured
    on the store in this repo, FEMALE_BREAST_EXPOSED masks at 0.60 with precision 0.73 against the 0.95
    a mask needs — right when 70 detections had been judged, wrong at 363, and silent either way.

    AUDITED AGAINST ITS OWN RECORDED POSTURE. A budget-first calibration is held to budget-first's
    promises; see floors.audit_verdicts. Note which severity the live calibration trips today: the
    warning. Its two recall findings are inside what budget-first explicitly concedes, and a check
    that went red on a correct file would be uninstalled within a week.

    Both non-passing rows carry ok=False. The passing row is ok=True at warn severity — the shape
    check_policy and the libplacebo check already use for "information, not a gate" — because a
    calibration that still follows is not something to fix, and the number it reports is worth seeing
    anyway."""
    import calibration
    import floors
    import verify

    state_dir = state_dir or os.path.expanduser("~/.expurgate")
    cal_path = calibration.calibration_path(state_dir)
    if not os.path.exists(cal_path):
        return [_check("calibration:evidence", True,
                       "no calibration — the built-in floors carry no verdicts to contradict", "",
                       severity="warn")]
    cal, _why = calibration.load(cal_path)
    if not cal:
        # check_policy already reports an unreadable calibration; saying it twice would make the same
        # fix look like two problems.
        return [_check("calibration:evidence", True,
                       "not checked — the calibration itself does not load", "", severity="warn")]

    store = verify.load_labels(store_path or verify.DEFAULT_STORE)
    if not store:
        # load_labels reads an absent and an unparseable store alike as empty, so this cannot tell
        # them apart and says only what it knows.
        return [_check("calibration:evidence", True,
                       "no judged detections are readable, so these verdicts are checked against "
                       "nothing",
                       "judge a sheet: python3 engine/verify.py sheet <scan-dir>", severity="warn")]
    by, titles, total = floors.judged_store_rows(store)
    mode = calibration.mode_of(cal)
    findings = floors.audit_verdicts(cal.get("labels") or {}, by, titles, mode=mode)
    rederive = "re-derive it: python3 engine/floors.py --mode %s --write %s" % (mode, cal_path)
    misses = [f for f in findings if f["contradicts"] and f["kind"] in MISS_KINDS]
    boxes = [f for f in findings if f["contradicts"] and f["kind"] not in MISS_KINDS]
    conceded = [f["label"] for f in findings if f["kind"] == "recall" and not f["contradicts"]]

    # THE TWO ROWS ANSWER TWO DIFFERENT QUESTIONS and neither subsumes the other, which is why the
    # passing row does not claim the whole calibration "still follows": on the live file it does not,
    # and a row that says so while the row under it reports a demoted mask verdict is a check arguing
    # with itself. `calibration:evidence` answers "can this calibration miss something". The drift row
    # answers "is anything in it placing a box its evidence will not support".
    out = []
    if misses:
        out.append(_check("calibration:evidence", False,
                          "; ".join(f["detail"] for f in misses),
                          rederive + " — or judge more frames; a miss of this kind cannot be "
                                     "corrected in review, because it produces no card at all",
                          severity="fail"))
    else:
        detail = ("no verdict here can cause a miss against the %d judged detection(s) on this machine"
                  % total)
        if conceded:
            # NOT dropped just because the posture permits it. A floor running above a judged true
            # detection is a region that will not become a card, and "the posture allows it" is a
            # reason it is not a failure, not a reason to leave it unsaid — this whole check exists
            # because a silent concession is indistinguishable from no concession.
            detail += ("; %s run(s) above a judged true detection, within what the %s posture concedes"
                       % (", ".join(sorted(set(conceded))), mode))
        out.append(_check("calibration:evidence", True, detail, "", severity="warn"))
    if boxes:
        out.append(_check("calibration:evidence:drift", False,
                          "; ".join(f["detail"] for f in boxes), rederive, severity="warn"))
    return out


def check_summaries(on=None, model_dir=None):
    """Is the model that writes the AI summaries on THIS machine? Its weights are out of git
    (GitHub takes no file over 100 MB), so a fresh checkout has the folder and not the model.

    A WARNING, never a failure: a black screen with its reason alone is still a correctly
    filtered film. And only a question while the "AI summaries" switch is on (user-dictated
    2026-12-27: "make the ai summaries optional behind a swatch in settings"): switched off,
    the model is not needed and its absence is nothing to report."""
    import describe
    import settings
    fix = "cd ~/discretion/worker/lib && ../.venv/bin/python fetch_describer.py"
    if on is None:
        on = settings.ai_summaries()
    if not on:
        return [_check("render:summaries", True, "AI summaries are switched off in Settings",
                       "", severity="warn")]
    ok, why = describe.model_ready(model_dir) if model_dir else describe.model_ready()
    if ok:
        name = describe.model_name(describe.manifest(model_dir) if model_dir
                                   else describe.manifest())
        return [_check("render:summaries", True, "written by %s" % name, "", severity="warn")]
    return [_check("render:summaries", False, "black screens will carry their reason alone: %s"
                   % why, fix, severity="warn")]


def _fill_worker_ok():
    """(ok, why): can the worker's own python load what the fill needs?"""
    probe = "import demucs.apply, demucs.hf, julius, yaml, safetensors, numpy"
    try:
        r = subprocess.run([WORKER_PY, "-c", probe], capture_output=True, text=True, timeout=180)
    except (subprocess.SubprocessError, OSError) as e:
        return False, str(e)
    return r.returncode == 0, ((r.stderr or "").strip().splitlines() or [""])[-1][:160]


def check_sound_fill(on=None, model_dir=None, worker_ok=None):
    """Can a muted word be filled on THIS machine: is the separation model here (its weights
    are out of git like the describing model's), and can the worker load it?

    A WARNING, never a failure: without it a muted word has plain room tone (soundfill.make),
    and the film is as filtered as ever. And only a question while the fill is switched on."""
    import settings
    import soundfill
    cid = "render:sound_fill"
    if on is None:
        on = settings.sound_fill()
    if not on:
        return [_check(cid, True, "the fill is switched off in Settings", "", severity="warn")]
    ok, why = soundfill.model_ready(model_dir) if model_dir else soundfill.model_ready()
    if not ok:
        return [_check(cid, False, "muted words will have plain room tone and no better: %s" % why,
                       soundfill.FETCH_HINT, severity="warn")]
    ok, why = (worker_ok or _fill_worker_ok)()
    if not ok:
        return [_check(cid, False, "muted words will have plain room tone and no better: the worker "
                       "cannot load the separation model (%s)" % why,
                       "uv pip install --python %s -r ~/discretion/worker/requirements.txt"
                       % WORKER_PY, severity="warn")]
    rows = [_check(cid, True, "filled by %s" % (soundfill.identity(model_dir) if model_dir
                                                else soundfill.identity()), "", severity="warn")]
    why = soundfill.unmakeable(soundfill.VIOLENT[0])
    if why:
        rows.append(_check("render:violent_sound", False,
                           "very violent scenes will keep the sound they have: %s" % why,
                           soundfill.SPLITTER_HINT, severity="warn"))
    return rows


def check_voices(model_dir=None):
    """Is the model that says a line or a clean word in a character's own voice on THIS machine?
    Its weights are out of git, so a fresh checkout has the manifest and nothing it names.

    A WARNING, never a failure: a line keeps its caption and a mute the film's background. But a
    film made so has no voice in it and nothing else says why."""
    import voices
    cid, d = "render:voices", model_dir or voices.MODEL_DIR
    ok, why = voices.model_ready(d)
    if ok:
        return [_check(cid, True, "said by %s" % voices.identity(d), "", severity="warn")]
    return [_check(cid, False, "no line and no muted word is said again in a character's voice: %s" % why,
                   voices.FETCH_HINT, severity="warn")]


def run_all(deep=False, network=False):
    checks = []
    checks += check_tools()
    checks += check_policy()
    checks += check_calibration_evidence()
    checks += check_ffmpeg_features()
    checks += check_worker()
    checks += check_subtitle_reader()
    checks += check_captions()
    checks += check_summaries()
    checks += check_sound_fill()
    checks += check_voices()
    checks += check_engine_deps()
    checks += check_nas_config()
    checks += check_plex()
    checks += check_visionary()
    checks += check_models(deep=deep)
    checks += check_disk()
    return checks


def summarize(checks):
    """PURE. (hard_ok, n_fail, n_warn)."""
    fails = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    warns = [c for c in checks if not c["ok"] and c["severity"] == "warn"]
    return (not fails), len(fails), len(warns)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion preflight")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--deep", action="store_true", help="hash models as well as sizing them")
    ap.add_argument("--network", action="store_true", help="include reachability checks")
    a = ap.parse_args(argv)

    checks = run_all(deep=a.deep, network=a.network)
    hard_ok, nf, nw = summarize(checks)
    if a.json:
        print(json.dumps({"hard_ok": hard_ok, "checks": checks}, indent=1))
    else:
        for c in checks:
            mark = "ok  " if c["ok"] else ("FAIL" if c["severity"] == "fail" else "warn")
            print("%-4s %-28s %s" % (mark, c["id"], c["detail"]))
            if not c["ok"] and c["fix"]:
                print("       fix: %s" % c["fix"])
        print("\n%d check(s): %d failed, %d warned" % (len(checks), nf, nw))
    return 0 if (hard_ok and not nw) else (1 if not hard_ok else 2)


if __name__ == "__main__":
    sys.exit(main())
