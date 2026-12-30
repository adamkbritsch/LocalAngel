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


def allow_files(n):
    """True when this process, and so every child it starts from here on, may have `n` files open at once. The limit
    is only ever raised. A process on a Mac begins with 256, and mkvmerge has every piece of a picture open."""
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft == resource.RLIM_INFINITY or soft >= n:
        return True
    top = n if hard == resource.RLIM_INFINITY else min(n, hard)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (top, hard))
    except (OSError, ValueError):
        return False
    return top >= n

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
_HELD = [0.0, None]         # seconds held so far, and since when it is held now


# WHAT A PAUSED CHILD KEEPS (2026-12-28). A stopped process holds every byte it held, and the
# graphics card's memory is what the AI session is paused FOR: the describing model's 9 GB of the
# Ally's 16 kept a session from loading at all, and whisper's 1.9 GB of its 15 stopped the chat's
# model mid-answer. A child that holds a model (watchdog(card=True), run_capture(card=True))
# is ENDED by the pause. Its caller sees GAVE_WAY and asks again, for what is left, once the
# session is over (card.take waits for that).
GAVE_WAY = "gave the graphics card to a local AI session"
# THE MACHINE'S OWN MEMORY IS SHORT TOO (2026-12-29). The AI's start asks for 9.5 GB of the Ally's 15
# that are free, and it was refused twice for 1.4 and 1.7 GB, held by steps that stood still. So a
# pause ends the heaviest children whose work can be asked again (watchdog(again=True), and every
# captured command), until what the others hold together is this much. What is lost is the one
# command: a minute of film, a check, a reading.
KEEP_MIB = 200

# How long one that has to go for a session may take to answer. What it had finished is on the disk already, and a
# Python worker in the middle of a long sum hears nothing until it is done with it: the session then waited out all
# of GRACE_SECONDS for its memory (2026-12-29).
AT_ONCE_SECONDS = 1.0


def gave_way(p):
    """True when freeze() ended this child to free the graphics card."""
    return bool(getattr(p, "gave_way", False))


def _let_go(p):
    return bool(_let_all_go([p]))


def _let_all_go(kids, patience=AT_ONCE_SECONDS, grace=GRACE_SECONDS):
    """End them all, asked at the same moment: the session is waiting. How many there were."""
    kids = [k for k in kids if k.poll() is None]
    for k in kids:
        k.gave_way = True
        _ask_to_end(k)
    until = time.monotonic() + patience
    for k in kids:
        _see_it_end(k, max(0.1, until - time.monotonic()), grace)
    return len(kids)


def memory_mib(pid):
    """What a process holds of the machine's memory, in MiB: its share of what it has in common with
    others where the system says so (Linux). 0 when nobody can say."""
    try:
        with open("/proc/%d/smaps_rollup" % pid) as f:
            return [int(line.split()[1]) for line in f if line.startswith("Pss:")][0] / 1024.0
    except (OSError, ValueError, IndexError):
        pass
    try:
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(int(pid))], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, timeout=10).stdout
        return int(out.strip()) / 1024.0
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def too_much(kids, held, keep):
    """PURE. Which groups have to go, heaviest first, for the rest to hold `keep` or less together.
    `kids` is [(child, its group)] and `held` {child: MiB}: a pair that works together goes together."""
    each = {}
    for k, group in kids:
        each[group] = each.get(group, 0.0) + held.get(k, 0.0)
    left, out = sum(each.values()), []
    for group in sorted(each, key=lambda g: -each[g]):
        if left <= keep:
            break
        out.append(group)
        left -= each[group]
    return out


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
        on_card = getattr(p, "on_card", False)
        # STOPPED WITH THE LOCK HELD: unfreeze() needs it too, so it wakes this one as well. With the
        # lock let go first it could run in between, and nothing woke the child (2026-12-29).
        if late and not on_card:
            _stop_one(p)
    if late and on_card:
        _let_go(p)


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


def held_seconds():
    """How long the children have been held in all, a pause that is on counted in: whoever times a
    piece of work takes the difference off."""
    with _LIVE_LOCK:
        return _HELD[0] + (time.monotonic() - _HELD[1] if _HELD[1] is not None else 0.0)


def freeze():
    """SIGSTOP every live child, freeing the GPU and CPU for whoever else wants them (an AI
    session on the same Ally, 2026-12-26), and hold every child started from now until
    unfreeze(). A child that uses the graphics card is ended instead (GAVE_WAY), and so are the
    heaviest of the others (KEEP_MIB). Returns how many were stopped or ended. SIGKILL still
    works on a stopped child; a SIGTERM stays pending until it is continued, which is why
    terminate() continues it first."""
    if not hasattr(signal, "SIGSTOP"):  # Windows has no stop signal; pause degrades to no-op here
        return 0
    with _LIVE_LOCK:
        _FROZEN[0] = True
        if _HELD[1] is None:
            _HELD[1] = time.monotonic()
        kids = [k for k in _LIVE if k.poll() is None]
    moved = _signal_live(signal.SIGSTOP)          # first of all: none of them grows any more
    go = [k for k in kids if getattr(k, "on_card", False)]
    rest = [(k, getattr(k, "group", id(k))) for k in kids if getattr(k, "again", False) and k not in go]
    heavy = too_much(rest, dict((k, memory_mib(k.pid)) for k, _g in rest), KEEP_MIB)
    _let_all_go(go + [k for k, group in rest if group in heavy])
    return moved


def unfreeze():
    """SIGCONT every live child back. Returns how many were resumed. Safe to call when nothing
    was ever frozen."""
    with _LIVE_LOCK:
        _FROZEN[0] = False
        if _HELD[1] is not None:
            _HELD[:] = [_HELD[0] + time.monotonic() - _HELD[1], None]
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
    if p.poll() is not None or not _ask_to_end(p):
        return False
    _see_it_end(p, grace, grace)
    return True


def _ask_to_end(p):
    try:
        p.terminate()
        # A child held by freeze() cannot act on SIGTERM until it is continued; without this a
        # cancelled film waits out the whole grace period and is then killed mid-write.
        if hasattr(signal, "SIGCONT"):
            os.kill(p.pid, signal.SIGCONT)
    except OSError:
        return False
    return True


def _see_it_end(p, patience, grace):
    try:
        p.wait(timeout=patience)
    except subprocess.TimeoutExpired:
        try:
            p.kill()
        except OSError:
            pass
        try:
            p.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            pass


class _Lines(object):
    """Both pipes of a child read as they are written, so either can be heard a line at a time
    while it runs (`on_line` for stderr, `on_stdout`) and is still returned whole at the end.
    `communicate` gives the same answer the other way round: nothing until the child has exited."""

    DRAIN_SECONDS = 2.0

    def __init__(self, p, on_line, on_stdout=None, keep_stdout=True):
        self.out, self.err = [], []
        self._threads = [
            threading.Thread(target=self._drain, args=(p.stdout, self.out if keep_stdout else None, on_stdout),
                             daemon=True),
            threading.Thread(target=self._drain, args=(p.stderr, self.err, on_line), daemon=True)]
        for t in self._threads:
            t.start()

    @staticmethod
    def _drain(stream, sink, heard):
        try:
            for line in stream:
                if sink is not None:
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


def run_capture(cmd, card=False, **kw):
    """subprocess.run(capture_output=True, text=True), but it watches `abort` while it waits.

    `card`: it holds a model in memory a local AI session needs, so a pause ends it instead of
    stopping it, and the Result says `gave_way`: ask again once the session is over.
    Any other command a pause ended for its memory (KEEP_MIB) is run again here, from its
    beginning, and stands still until the session is over like every child started meanwhile. So a
    command given to this must be one that can be run twice: each writes its output anew.
    `text=False` gives the bytes it wrote, for a picture.

    Raises subprocess.TimeoutExpired on timeout, exactly as subprocess.run does, so callers that
    catch SubprocessError keep working unchanged. On abort it returns a Result with aborted=True
    rather than raising: cancellation is an expected outcome, not a failure to report.

    Retrying `communicate` after TimeoutExpired is documented not to lose output, which is what makes
    the poll loop safe on a child that writes megabytes to stderr.

    `on_line` is handed each line of the child's stderr as it is written, `on_stdout` each line
    of its stdout (a step's progress, 2026-12-27); the whole of both still comes back in the
    Result, unless `keep_stdout` is False: forty minutes of readings were 1.2 GB in the engine
    (2026-12-29). Heard from its beginning again where a pause ended it. A byte that is no text (a
    film's own title can hold one) is read as a sign for one, never a reason to fail."""
    while True:
        r = _run_once(cmd, card=card, **kw)
        if card or r.aborted or not r.gave_way:
            return r


def _run_once(cmd, timeout=None, abort=None, poll=POLL_SECONDS, grace=GRACE_SECONDS,
              on_line=None, on_stdout=None, card=False, text=True, keep_stdout=True):
    listening = on_line is not None or on_stdout is not None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=text,
                             errors="replace" if text else None, bufsize=1 if listening else -1)
    except (OSError, ValueError) as e:
        raise subprocess.SubprocessError("could not start %r: %s" % (cmd[:1], e))
    p.on_card, p.again = bool(card), True
    nothing = "" if text else b""
    _register(p)
    lines = _Lines(p, on_line, on_stdout, keep_stdout) if listening else None
    communicate = (lambda timeout=None: lines.communicate(p, timeout)) if lines else p.communicate
    deadline = None if timeout is None else time.monotonic() + timeout
    last = time.monotonic()
    try:
        while True:
            try:
                out, err = communicate(timeout=poll)
                return Result(p.returncode, out or nothing, err or nothing, aborted=False,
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
                    return Result(p.returncode, out or nothing, err or nothing, aborted=True)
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


def watchdog(p, abort, poll=POLL_SECONDS, grace=GRACE_SECONDS, card=False, stuck=None, again=False):
    """Kill `p` when `abort` sets. Returns stop() — call it once the process is done.

    `card`: it uses the graphics card, so a pause ends it instead of stopping it (GAVE_WAY).
    `again`: its caller asks for the work again when a pause ended it for its memory (gave_way).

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
        k.on_card, k.again, k.group = bool(card), bool(again), id(kids)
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
