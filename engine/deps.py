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


def install_command(site=ENGINE_SITE, python=PYTHON, requirements=REQUIREMENTS):
    """PURE. The argv that (re)creates the dependency directory."""
    return [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-user",
            "--target", site, "-r", requirements]


def isolated_import_command(modules, engine_dir, site=ENGINE_SITE, python=PYTHON):
    """PURE. The argv that imports `modules` exactly as the app's engine would: `-I`, an empty
    environment, the engine directory first and the dependency directory appended."""
    code = ("import sys; sys.path.insert(0, %r); sys.path.append(%r); import numpy; " % (engine_dir, site)
            + "; ".join("import %s" % m for m in modules) + "; print('ok')")
    return [python, "-I", "-c", code]


def check_isolated(modules=SCAN_MODULES, engine_dir=None, site=ENGINE_SITE, timeout=120):
    """(ok, detail): can an isolated engine import what a scan needs?"""
    engine_dir = engine_dir or os.path.dirname(os.path.abspath(__file__))
    try:
        r = subprocess.run(isolated_import_command(modules, engine_dir, site), env={"HOME": os.path.expanduser("~")},
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "could not run %s: %s" % (PYTHON, e)
    if r.returncode == 0 and r.stdout.strip().endswith("ok"):
        return True, "scan modules import under python3 -I with %s" % site
    tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["exit %d" % r.returncode]
    return False, tail[0][:300]
