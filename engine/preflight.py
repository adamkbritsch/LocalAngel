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

import models
import versions

WORKER_PY = os.path.expanduser("~/discretion/worker/.venv/bin/python")
SCRATCH = os.path.expanduser("~/discretion-scratch")
MIN_FREE_GB = 120          # one 4K source (~33 GB) + proxy + frames + a masked render, with slack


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
        path = os.path.join("/opt/homebrew/bin", tool)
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
               _check("ffmpeg:libplacebo", True, "present (unexpected, and welcome)", ""))
    return out


# Fix strings are carried on PASSING checks too, not only failing ones. Visionary learned this:
# a row whose shape changes with its outcome leaves the UI with a blank remedy the one time it is
# needed, and a test that pins "every failable check offers a fix" catches it immediately.
WORKER_FIX = ("cd ~/discretion/worker && uv venv --python %s .venv && "
              "uv pip install --python .venv/bin/python -r requirements.txt"
              % versions.WORKER_PYTHON)


def check_worker():
    """The inference venv. A missing import here is the difference between a working detector and a
    stage that fails on the first film of an overnight batch."""
    if not os.path.exists(WORKER_PY):
        return [_check("worker:venv", False, "no venv at %s" % WORKER_PY, WORKER_FIX)]
    probe = ("import json;"
             "m={};"
             "exec('for n in (\"numpy\",\"onnxruntime\",\"cv2\",\"nudenet\",\"Vision\"):\\n"
             " try:\\n  __import__(n); m[n]=True\\n except Exception as e:\\n  m[n]=str(e)');"
             "print(json.dumps(m))")
    try:
        r = subprocess.run([WORKER_PY, "-c", probe], capture_output=True, text=True, timeout=120)
        mods = json.loads(r.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return [_check("worker:venv", False, "probe failed: %s" % e, WORKER_FIX)]
    out = [_check("worker:venv", True, WORKER_PY, WORKER_FIX)]
    for name, val in sorted(mods.items()):
        out.append(_check("worker:" + name, val is True,
                          "importable" if val is True else str(val)[:120],
                          "uv pip install --python %s -r ~/discretion/worker/requirements.txt"
                          % WORKER_PY))
    return out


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
    try:
        st = os.statvfs(os.path.dirname(SCRATCH) or "/")
        free_gb = st.f_bavail * st.f_frsize / (1024.0 ** 3)
    except OSError as e:
        return [_check("disk:scratch", False, str(e), "")]
    return [_check("disk:scratch", free_gb >= MIN_FREE_GB,
                   "%.0f GB free (need %d)" % (free_gb, MIN_FREE_GB),
                   "free space: one film needs the source, its proxy, its frames and a render")]


def check_visionary():
    """Coexistence, not a hard gate. Discretion holds a yield lease while it works; if Visionary is
    not running there is nothing to yield and that is fine."""
    try:
        import urllib.request
        with urllib.request.urlopen(versions.VISIONARY_BASE + "/api/state", timeout=3) as r:
            live = r.status == 200
    except Exception:
        live = False
    return [_check("visionary:reachable", True,
                   "running — Discretion will take a yield lease before heavy work" if live
                   else "not running — nothing to yield to",
                   "", severity="warn")]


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
    lx, why = lexicon.load(os.path.expanduser("~/.discretion/lexicon.json"))
    # Counted off the lexicon's own built index, never off DEFAULT_ENTRIES. The first version of
    # this check fell back to the defaults when it could not find an attribute, so it reported "24
    # entries" for a lexicon containing none — a check that could not fail, which is the exact
    # failure it was written to catch.
    counts = lx.categories()
    # Not merely informational. lexicon.load falls back to the built-in defaults when a file exists
    # and cannot be parsed, which means Adam's own edits are being ignored while the app reports a
    # filtered film — the same silent-fallback shape as an unreadable calibration.
    out.append(_check("lexicon:source", not why.startswith("lexicon at"), why,
                      "fix the JSON at ~/.discretion/lexicon.json, or delete it to use the "
                      "built-in defaults deliberately rather than by accident",
                      severity="warn"))
    for cat in ("slur", "profanity", "deity", "sexual", "crude"):
        n = counts.get(cat, 0)
        out.append(_check(
            "lexicon:" + cat, n > 0,
            "%d entr%s" % (n, "y" if n == 1 else "ies"),
            "every tier mutes this category, so an empty one is a rule enforced by nothing — add "
            "entries to ~/.discretion/lexicon.json or restore the built-in defaults"
            if cat == "slur" else
            "add entries to ~/.discretion/lexicon.json or restore the built-in defaults",
            severity="fail" if cat == "slur" else "warn"))

    cal_path = calibration.calibration_path(os.path.expanduser("~/.discretion"))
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


def run_all(deep=False, network=False):
    checks = []
    checks += check_tools()
    checks += check_policy()
    checks += check_ffmpeg_features()
    checks += check_worker()
    checks += check_models(deep=deep)
    checks += check_disk()
    if network:
        checks += check_visionary()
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
