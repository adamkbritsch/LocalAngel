"""A line whose wording takes longer than a second is left out, and the film goes on (2026-12-29).

Two sentences of VidAngel's stood a film still for good: a loop that never ended, and a pattern that tried every way to
cut up a line's words. Both are mended and tests ask for more of their kind, but what the model writes tomorrow nobody has
read. Nothing in the engine can stop a pattern that is at work: it holds the whole process, and a signal reaches only
its main thread, which a film is not made in. So every line is worded once in a process of its own, which has a main
thread to itself, before the engine words it. What takes longer than LIMIT_S there, or breaks, is not worded here.

Counted in the processor's time: a machine that is busy, or a helper that stands still for an AI session, is not a slow line.

NEVER A GATE: a helper that will not run finds nothing, says so, and the lines are worded as they always were."""
import json
import os
import signal
import subprocess
import sys
import tempfile

import describe
import lexicon
import procs
import told

LIMIT_S = 1.0
WAIT_S = 600        # for all of them together


class _Late(BaseException):
    """Not an Exception: nothing on the way may take it for a line that only could not be read."""


def word(job, banned=None):
    """Everything the engine asks of one line: `job` is {"text", "reasons", "tier"} and, for a line of VidAngel's,
    "theirs"."""
    text, reasons, tier = job["text"], job["reasons"], job.get("tier")
    ways = [banned]
    if banned and describe.grade(tier) == describe.LITERAL and "sex" in text.lower():
        ways.append(lambda w: banned(w) and describe.MUTED)      # exact wording in an edition that mutes the word
    lines = []
    for one in ways:
        if job.get("theirs"):
            lines += [said for said, _why in told.lines(text, reasons, tier, one)]
        else:
            lines.append(describe.clean(text, reasons, one, tier=tier)[0])
    for one in lines:
        if one:
            for room in (24, 45, 70):
                describe.fitted(one, room)
            describe.nothing_new(one, one)
            describe.all_known(one, set())


def slow(jobs, banned=None, limit=LIMIT_S, word=word):
    """The places in `jobs` of the lines that took too long or broke. In the main thread of a process only."""
    def ring(*_a):
        raise _Late()
    before, out = signal.signal(signal.SIGVTALRM, ring), []
    try:
        for i, job in enumerate(jobs):
            try:
                signal.setitimer(signal.ITIMER_VIRTUAL, limit)
                word(job, banned)
                signal.setitimer(signal.ITIMER_VIRTUAL, 0)
            except (_Late, Exception):  # noqa: B014 - one is no Exception, on purpose
                signal.setitimer(signal.ITIMER_VIRTUAL, 0)
                out.append(i)
    finally:
        signal.setitimer(signal.ITIMER_VIRTUAL, 0)
        signal.signal(signal.SIGVTALRM, before)
    return out


def left_out(jobs, abort=None, run=procs.run_capture):
    """(set of the texts nobody should word, why it could not be asked or ""). Never raises."""
    seen, once = set(), []
    for job in jobs:
        key = json.dumps(job, sort_keys=True)
        if job.get("text") and key not in seen:
            seen.add(key)
            once.append(job)
    if not once:
        return set(), ""
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            path = f.name
            json.dump(once, f)
        got = run([sys.executable, os.path.abspath(__file__), path], abort=abort, timeout=WAIT_S)
        if got.returncode != 0:
            last = (got.stderr or "").strip().splitlines()[-1:] or ["it ended with %s" % got.returncode]
            return set(), last[0]
        return set(once[int(i)]["text"] for i in json.loads(got.stdout)), ""
    except (OSError, ValueError, TypeError, IndexError, subprocess.SubprocessError) as e:
        return set(), str(e) or type(e).__name__
    finally:
        if path and os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    with open(sys.argv[1]) as spec:
        todo = json.load(spec)
    lx, _why = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))
    print(json.dumps(slow(todo, lambda w: bool(lx.match(w)))))
