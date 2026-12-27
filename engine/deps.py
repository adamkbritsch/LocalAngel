"""The engine's own third-party dependencies, kept where the ISOLATED engine can see them.

The app starts the engine as `/usr/bin/python3 -I` (2026-10-06, Visionary's lease contract: nothing
from PYTHONPATH or the user site-packages may run inside the engine that holds the lease). `-I`
hides ~/Library/Python/3.9/.../site-packages — which is exactly where numpy had always come from,
so the first scan after that change ran its download, extraction, transcription and detection and
then died at the gore probe on `import numpy` (live-caught 2026-10-07 on Drive (2011)). The test
suites run without `-I`, which is why nothing caught it.

So the engine has ONE app-owned dependency directory, pinned by engine/requirements-engine.txt and
appended (never prepended: the standard library and the engine's own modules always win) when the
server starts. It is not PYTHONPATH and not the user site; it holds only what this file lists.
"""

import os
import subprocess
import sys

ENGINE_SITE = os.path.expanduser("~/discretion/engine-site")
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements-engine.txt")
PYTHON = "/usr/bin/python3"
# The modules a scan imports that need a dependency from ENGINE_SITE. Checked under the real
# production flags by preflight and by test_isolation.
SCAN_MODULES = ("pass1", "train_probe", "train_veto", "linearhead", "cast", "propose", "subtitles", "pgs", "resume")


def activate(site=ENGINE_SITE):
    """Append the engine's dependency directory to sys.path, once. True when it exists."""
    if not os.path.isdir(site):
        return False
    if site not in sys.path:
        sys.path.append(site)
    return True


def engine_launch(platform=None, executable=None, isolated=None):
    """PURE. [interpreter, flags...]: how the engine is started on this machine.

    ON THE MAC the app starts it as `/usr/bin/python3 -I`, and that pair is pinned here because
    the suites and the build run under other interpreters and must still test the real one.

    ON LINUX THERE IS NO APP (the Ally move, 2026-12-26): the engine is a systemd user service
    run by the worker venv's interpreter, without `-I`, and numpy comes from that interpreter's
    own site-packages. The check kept asking `/usr/bin/python3 -I`, which nothing there ever
    runs: the engine scanned a whole film while its own setup check called numpy missing, and
    the app showed a red gear for it (found 2026-12-27). So on Linux the interpreter asked is
    the one doing the asking, with the flags it was itself started with."""
    if (platform or sys.platform) == "linux":
        iso = bool(sys.flags.isolated) if isolated is None else bool(isolated)
        return [executable or sys.executable] + (["-I"] if iso else [])
    return [PYTHON, "-I"]


def install_command(site=ENGINE_SITE, python=PYTHON, requirements=REQUIREMENTS, platform=None,
                    executable=None):
    """PURE. The argv that puts the engine's dependencies where its interpreter finds them: the
    dependency directory on the Mac, the service's own venv on Linux."""
    if (platform or sys.platform) == "linux":
        return ["uv", "pip", "install", "--python", executable or sys.executable,
                "-r", requirements]
    return [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-user",
            "--target", site, "-r", requirements]


def isolated_import_command(modules, engine_dir, site=ENGINE_SITE, python=PYTHON, launch=None):
    """PURE. The argv that imports `modules` exactly as the running engine would: its real
    interpreter and flags (`launch`, the Mac's `python -I` by default), an empty environment,
    the engine directory first and the dependency directory appended."""
    code = ("import sys; sys.path.insert(0, %r); sys.path.append(%r); import numpy; " % (engine_dir, site)
            + "; ".join("import %s" % m for m in modules) + "; print('ok')")
    return list(launch or [python, "-I"]) + ["-c", code]


def check_isolated(modules=SCAN_MODULES, engine_dir=None, site=ENGINE_SITE, timeout=120):
    """(ok, detail): can an isolated engine import what a scan needs?"""
    engine_dir = engine_dir or os.path.dirname(os.path.abspath(__file__))
    launch = engine_launch()
    try:
        r = subprocess.run(isolated_import_command(modules, engine_dir, site, launch=launch),
                           env={"HOME": os.path.expanduser("~")},
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "could not run %s: %s" % (launch[0], e)
    if r.returncode == 0 and r.stdout.strip().endswith("ok"):
        if launch[:2] == [PYTHON, "-I"]:
            return True, "scan modules import under python3 -I with %s" % site
        return True, "scan modules import under %s, the interpreter the engine runs on" % " ".join(launch)
    tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["exit %d" % r.returncode]
    return False, tail[0][:300]
