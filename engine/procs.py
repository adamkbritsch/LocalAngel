"""Interruptible subprocess helpers. The only reason this module exists is that `subprocess.run`
cannot be interrupted.

THE STAGES THAT TAKE THE TIME ARE ALL SUBPROCESSES. A Pass 1 is a 30 GB download, one ffmpeg decode
of forty minutes, whisper.cpp, and four inference workers — and every one of them was launched in a
way that gave the caller no handle on it. `subprocess.run` blocks until the child exits or its
timeout expires, so a film removed from the queue one minute into its scan kept the machine for the
remaining thirty-nine and then wrote a segment map for a film that no longer existed. Nothing here
changes what the children do; it only keeps a handle on them and polls a flag while they work.

TERMINATE, THEN KILL. ffmpeg and whisper.cpp both write files; SIGTERM lets them close what they
have open, and the outputs are discarded on cancellation anyway. SIGKILL follows after GRACE_SECONDS
so a child that ignores SIGTERM cannot hold the supervisor thread.

NO PROCESS GROUPS. Every child spawned here is a single process that forks nothing — ffmpeg,
whisper.cpp, and a Python worker whose parallelism is threads — so killing the pid is killing the
work. Putting them in their own session would make the kill broader than the thing being cancelled.
"""

import os
import signal
import subprocess
import threading
import time

# How often a blocked wait comes up for air to look at the abort flag. 0.25 s is imperceptible next
# to the stages this interrupts and costs nothing measurable.
POLL_SECONDS = 0.25
# How long a child gets between SIGTERM and SIGKILL.
GRACE_SECONDS = 5.0

# THE LIVE-CHILD REGISTRY (2026-12-26, the Ally move: pause an AI session on the same GPU). Every
# child this module starts is parked here while it works, so freeze() can SIGSTOP all of them at
# once and unfreeze() SIGCONT them back. Because run_capture and watchdog are the ONLY two doors
# children come through, this one registry covers every ffmpeg, whisper.cpp and worker the engine
# spawns — no caller has to know freezing exists. A child frozen mid-write is safe: it is stopped,
# not killed, and SIGCONT resumes the very same instruction.
_LIVE_LOCK = threading.Lock()
_LIVE = []
# True between freeze() and unfreeze(). Kept as state, not just a signal sent once (review
# 2026-12-27): a pass that is between two children when the pause lands has nothing to stop, and
# the next ffmpeg it starts would run free against the chat it was supposed to yield to.
_FROZEN = [False]


# WHAT A PAUSED CHILD KEEPS (2026-12-28). A stopped process holds every byte it held, and the
# graphics card's memory is what the AI session is paused FOR: the describing model's 9 GB of the
# Ally's 16 kept a session from loading at all, and whisper's 1.9 GB of its 15 stopped the chat's
# model mid-answer. A child that holds a model (watchdog(card=True), run_capture(card=True))
# is ENDED by the pause. Its caller sees GAVE_WAY and asks again, for what is left, once the
# session is over (card.take waits for that).
GAVE_WAY = "gave the graphics card to a local AI session"


def gave_way(p):
    """True when freeze() ended this child to free the graphics card."""
    return bool(getattr(p, "gave_way", False))


def _let_go(p):
    if p.poll() is not None:
        return False
    p.gave_way = True
    return terminate(p)


def frozen():
    """True while the engine's children are held for an AI session."""
    return _FROZEN[0]


def _stop_one(p):
    try:
        if p.poll() is None:
            os.kill(p.pid, signal.SIGSTOP)
            return True
    except (OSError, AttributeError, ValueError):
        pass
    return False


def _register(p):
    with _LIVE_LOCK:
        _LIVE.append(p)
        late = _FROZEN[0] and hasattr(signal, "SIGSTOP")
    if late:
        if getattr(p, "on_card", False):
            _let_go(p)
        else:
            _stop_one(p)


def _unregister(p):
    with _LIVE_LOCK:
        try:
            _LIVE.remove(p)
        except ValueError:
            pass


def _signal_live(sig):
    """Send `sig` to every live child that is still running. Pure plumbing for freeze/unfreeze;
    a child that has just exited raises a harmless OSError and is skipped."""
    with _LIVE_LOCK:
        kids = list(_LIVE)
    moved = 0
    for k in kids:
        if k.poll() is not None:
            continue
        try:
            os.kill(k.pid, sig)
            moved += 1
        except (OSError, AttributeError, ValueError):
            pass
    return moved


def freeze():
    """SIGSTOP every live child, freeing the GPU and CPU for whoever else wants them (an AI
    session on the same Ally, 2026-12-26), and hold every child started from now until
    unfreeze(). A child that uses the graphics card is ended instead (GAVE_WAY). Returns how
    many were stopped or ended. SIGKILL still works on a stopped child; a SIGTERM stays pending
    until it is continued, which is why terminate() continues it first."""
    if not hasattr(signal, "SIGSTOP"):  # Windows has no stop signal; pause degrades to no-op here
        return 0
    with _LIVE_LOCK:
        _FROZEN[0] = True
        users = [k for k in _LIVE if getattr(k, "on_card", False)]
    return sum([_let_go(k) for k in users]) + _signal_live(signal.SIGSTOP)


def unfreeze():
    """SIGCONT every live child back. Returns how many were resumed. Safe to call when nothing
    was ever frozen."""
    with _LIVE_LOCK:
        _FROZEN[0] = False
    if not hasattr(signal, "SIGCONT"):
        return 0
    return _signal_live(signal.SIGCONT)


class Result(object):
    """What `run_capture` returns. Shaped like subprocess.CompletedProcess plus `aborted`, and
    `gave_way` when a pause ended the child before it had finished (GAVE_WAY)."""

    def __init__(self, returncode, stdout, stderr, aborted=False, gave_way=False):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.aborted = aborted
        self.gave_way = gave_way


def terminate(p, grace=GRACE_SECONDS):
    """SIGTERM, then SIGKILL if it is still there. Safe to call on an already-dead process."""
    if p.poll() is not None:
        return False
    try:
        p.terminate()
        # A child held by freeze() cannot act on SIGTERM until it is continued; without this a
        # cancelled film waits out the whole grace period and is then killed mid-write.
        if hasattr(signal, "SIGCONT"):
            os.kill(p.pid, signal.SIGCONT)
    except OSError:
        return False
    try:
        p.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass
    return True


class _Lines(object):
    """Both pipes of a child read as they are written, so either can be heard a line at a time
    while it runs (`on_line` for stderr, `on_stdout`) and is still returned whole at the end.
    `communicate` gives the same answer the other way round: nothing until the child has exited."""

    DRAIN_SECONDS = 2.0

    def __init__(self, p, on_line, on_stdout=None):
        self.out, self.err = [], []
        self._threads = [
            threading.Thread(target=self._drain, args=(p.stdout, self.out, on_stdout), daemon=True),
            threading.Thread(target=self._drain, args=(p.stderr, self.err, on_line), daemon=True)]
        for t in self._threads:
            t.start()

    @staticmethod
    def _drain(stream, sink, heard):
        try:
            for line in stream:
                sink.append(line)
                if heard is not None:
                    try:
                        heard(line.rstrip("\r\n"))
                    except Exception:  # noqa: BLE001: a readout must never stop the child being read
                        pass
        except (OSError, ValueError):
            pass

    def communicate(self, p, timeout=None):
        """p.communicate's contract: (stdout, stderr) once the child has exited and both pipes
        are read out, or subprocess.TimeoutExpired with nothing lost."""
        p.wait(timeout=timeout)
        # The pipes end when the child does, so this returns at once. Unless the child left a
        # child of its own holding them (a killed shell's `sleep`): that one is not waited out.
        until = time.monotonic() + self.DRAIN_SECONDS
        for t in self._threads:
            t.join(timeout=max(0.0, until - time.monotonic()))
        return "".join(self.out), "".join(self.err)


def run_capture(cmd, timeout=None, abort=None, poll=POLL_SECONDS, grace=GRACE_SECONDS,
                on_line=None, on_stdout=None, card=False):
    """subprocess.run(capture_output=True, text=True), but it watches `abort` while it waits.

    `card`: it holds a model in memory a local AI session needs, so a pause ends it instead of
    stopping it, and the Result says `gave_way`: ask again once the session is over.

    Raises subprocess.TimeoutExpired on timeout, exactly as subprocess.run does, so callers that
    catch SubprocessError keep working unchanged. On abort it returns a Result with aborted=True
    rather than raising: cancellation is an expected outcome, not a failure to report.

    Retrying `communicate` after TimeoutExpired is documented not to lose output, which is what makes
    the poll loop safe on a child that writes megabytes to stderr.

    `on_line` is handed each line of the child's stderr as it is written, `on_stdout` each line
    of its stdout (a step's progress, 2026-12-27); the whole of both still comes back in the
    Result."""
    listening = on_line is not None or on_stdout is not None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             bufsize=1 if listening else -1)
    except (OSError, ValueError) as e:
        raise subprocess.SubprocessError("could not start %r: %s" % (cmd[:1], e))
    p.on_card = bool(card)
    _register(p)
    lines = _Lines(p, on_line, on_stdout) if listening else None
    communicate = (lambda timeout=None: lines.communicate(p, timeout)) if lines else p.communicate
    deadline = None if timeout is None else time.monotonic() + timeout
    last = time.monotonic()
    try:
        while True:
            try:
                out, err = communicate(timeout=poll)
                return Result(p.returncode, out or "", err or "", aborted=False,
                              gave_way=gave_way(p) and p.returncode != 0)
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if deadline is not None and _FROZEN[0]:
                    # THE CLOCK STOPS WITH THE CHILD (review 2026-12-27). A step frozen for a
                    # twenty-minute chat made no progress through no fault of its own; counting
                    # those seconds turned every pause into a "timed out" failure afterwards.
                    deadline += now - last
                last = now
                if abort is not None and abort.is_set():
                    terminate(p, grace)
                    out, err = communicate()
                    return Result(p.returncode, out or "", err or "", aborted=True)
                if deadline is not None and time.monotonic() >= deadline:
                    terminate(p, grace)
                    communicate()
                    raise subprocess.TimeoutExpired(cmd, timeout)
    finally:
        _unregister(p)


def cpu_seconds(pid):
    """Processor time a process has used, in seconds, or None when nobody can say."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            # The name in brackets may hold spaces and brackets of its own.
            fields = f.read().rpartition(")")[2].split()
        return (int(fields[11]) + int(fields[12])) / float(os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(["ps", "-o", "time=", "-p", str(int(pid))], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10).stdout
        parts = [float(x) for x in out.strip().replace("-", ":").split(":")]
        return sum(x * m for x, m in zip(reversed(parts), (1, 60, 3600, 86400))) if parts else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def was_stuck(p):
    """True when a watchdog ended this child because it had stopped working (watchdog(stuck=))."""
    return bool(getattr(p, "was_stuck", False))


class _Idle(object):
    """How long a set of children has used no processor at all. One that cannot be read counts
    as at work, and so does every second they are held for an AI session."""

    WORK = 0.05                      # seconds of processor between two looks that count as work

    def __init__(self, kids, limit, now=time.monotonic):
        self.kids, self.limit, self.now = kids, float(limit), now
        self.every, self.used, self.since = min(5.0, max(0.25, self.limit / 6)), None, now()
        self.looked = now()

    def over(self):
        """True once they have stood still for `limit` seconds."""
        t = self.now()
        if t - self.looked < self.every:
            return False
        self.looked = t
        each = [cpu_seconds(k.pid) for k in self.kids if k.poll() is None]
        used = None if _FROZEN[0] or not each or None in each else sum(each)
        if used is None or self.used is None or abs(used - self.used) > self.WORK:
            self.used, self.since = used, t
            return False
        return t - self.since >= self.limit


def watchdog(p, abort, poll=POLL_SECONDS, grace=GRACE_SECONDS, card=False, stuck=None):
    """Kill `p` when `abort` sets. Returns stop() — call it once the process is done.

    `card`: it uses the graphics card, so a pause ends it instead of stopping it (GAVE_WAY).

    `stuck`: end them all once none has used any processor for that many seconds (was_stuck).
    For children that only compute. Live-caught 2026-12-29: x265 missed the signal that its input
    was over and slept, and the render waited for it for good.

    `p` may be one process or several. Pass 2's encode is a pipe pair — ffmpeg decoding into x265 —
    and killing only one end leaves the other blocked on a pipe that will never move again. They are
    killed in the order given, so pass the READER first: x265 dying makes ffmpeg fail on EPIPE
    immediately, where the reverse order leaves x265 waiting out its input buffer.

    For the streaming workers, which are read line by line and cannot use run_capture. A watchdog
    rather than a check per line because the line cadence is the thing being cancelled: a worker
    prints progress every fifty frames, so a check-per-line would take as long to notice as fifty
    frames of inference, and a worker stalled before its first line would never notice at all."""
    done = threading.Event()
    kids = list(p) if isinstance(p, (list, tuple)) else [p]
    idle = _Idle(kids, stuck) if stuck else None

    def _watch():
        while not done.is_set():
            asleep = idle is not None and idle.over()
            if asleep or (abort is not None and abort.is_set()):
                for k in kids:
                    k.was_stuck = asleep and k.poll() is None
                for k in kids:
                    terminate(k, grace)
                return
            done.wait(poll)

    # REGISTERED EVEN WITHOUT AN ABORT FLAG (review 2026-12-27): the early return for abort=None
    # used to come first, so a worker started with no flag was invisible to freeze() and ran
    # straight through an AI session. Only the watching thread is optional.
    for k in kids:
        k.on_card = bool(card)
        _register(k)
    t = None
    if abort is not None or idle is not None:
        t = threading.Thread(target=_watch, name="procs-watchdog", daemon=True)
        t.start()

    def stop():
        done.set()
        if t is not None:
            t.join(grace)
        for k in kids:
            _unregister(k)

    return stop
