"""The graphics card is shared, and an AI session comes first.

THE RULE (Adam, 2026-12-26): "an ai session should automatically pause any processing in
expurgate until the ai session is done". The pause (runners.AiSessionPause) stops the engine's
children where they stand, and a stopped child still HOLDS what it held. Found 2026-12-28, with
the Ally's local AI and the describing model on one 16 GB card: the model that says what is
behind a black screen keeps about 9 GB, the AI needs about 12, and it is asked for on 11435
only once it is LOADED. So the one step that really uses the card waited, politely stopped, for
a session it was itself keeping from ever starting.

Three things follow, and they are here:

1. A session is known from the moment it is on its way (`session_in_use`): a process in its
   unit's cgroup, which includes one still queueing for the lock below. That is seconds before
   anything answers on a port. Visionary's worker on the same machine asks the same way.
2. A child that uses the card is ENDED by a pause, not stopped (procs.watchdog(card=True)), and
   its caller asks again for what is left once the session is over. The describing worker writes
   every answer as it gets it, so nothing it said is asked twice.
3. The card is taken before it is used (`take`): the machine's shared background lock, which
   the AI's own start waits on for half a minute and Visionary's worker and the karaoke worker
   take for each piece of their work, and enough free memory for the model.

NOTHING HERE IS NEEDED ANYWHERE ELSE. No lock file, no such unit, no nvidia-smi (every Mac, and
the test machines): the card is simply taken. Nothing here is ever a reason to fail a film.
"""

import os
import subprocess
import time

import cancel
import procs

# The flock every background worker on the Ally takes for a piece of work on it. Never created
# here: a machine without the file shares its card with nobody who would look.
LOCK_PATH = os.path.expanduser("~/.local/state/ally-bg.lock")
# Who is waiting for the card, by name. The local AI keeps it for ten minutes after its last answer
# and for one where this names somebody (asked for by its chat, 2026-12-28; Visionary's worker
# writes it too). A mark over 180 s old says nothing.
WANTED_PATH = os.path.expanduser("~/.local/state/ally-bg.wanted")
WANTED_NAME = "Expurgate"
WANTED_EVERY_SECONDS = 45.0
# The local AI's systemd user unit there. Only ever read.
SESSION_UNIT = "llama-server.service"
CGROUP_ROOT = "/sys/fs/cgroup"

POLL_SECONDS = 2.0
# How long another program may keep the card before a film goes on without it. A session is not
# counted: the rule has no limit.
PATIENCE_SECONDS = 3600.0

# The film's page says the same thing whether the pause (runners.AiSessionPause) or a wait here
# put it there.
SESSION = "local AI session — paused"
BUSY = "another program is using the graphics card"
FULL = "the graphics card is full (%.1f GB free, %.1f needed)"


def session_procs_path(uid, unit=SESSION_UNIT, root=CGROUP_ROOT):
    """PURE. The file that lists what runs in the AI's unit."""
    return os.path.join(root, "user.slice", "user-%d.slice" % uid, "user@%d.service" % uid,
                        "app.slice", unit, "cgroup.procs")


def session_in_use(root=CGROUP_ROOT, uid=None):
    """True while the local AI has a process: serving, loading, or waiting for the card."""
    try:
        with open(session_procs_path(os.getuid() if uid is None else uid, root=root)) as f:
            return bool(f.read().strip())
    except (OSError, AttributeError, ValueError):
        return False


def build_free_command():
    """PURE. What the card has free, in MiB, one line a card."""
    return ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"]


def parse_free(text):
    """PURE. MiB free on the first card (the one torch calls cuda:0), or None."""
    for line in (text or "").splitlines():
        try:
            return int(line.strip())
        except ValueError:
            continue
    return None


def free_mib(run=subprocess.run):
    """MiB free on the card, or None on a machine that has none to ask about."""
    try:
        r = run(build_free_command(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                universal_newlines=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_free(r.stdout) if r.returncode == 0 else None


class Hold(object):
    """The card, taken. `release()` as soon as the child that used it has ended."""

    def __init__(self, fd=None):
        self._fd = fd

    def release(self):
        fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)                 # closing the only descriptor lets the flock go
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.release()


def try_lock(path=None):
    """A Hold, or None while another process has the shared lock. No lock file: nobody does.

    The descriptor is close-on-exec: a child that outlived the engine would otherwise go on
    holding the card's lock with nothing left to let it go."""
    try:
        import fcntl
        fd = os.open(path or LOCK_PATH, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    except (ImportError, OSError):
        return Hold()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return Hold(fd)


def wanted_path():
    """Where the mark goes on this machine, or None where nobody would read it."""
    return WANTED_PATH if os.path.exists(LOCK_PATH) else None


class Wanted(object):
    """The mark that this engine waits for the card. `path` None: there is nobody to read one. A
    mark that cannot be written costs the wait nothing."""

    def __init__(self, path):
        self._path, self._at = path, None

    def say(self, t):
        if self._path is None or (self._at is not None and t - self._at < WANTED_EVERY_SECONDS):
            return
        self._at = t
        part = "%s.%d" % (self._path, os.getpid())
        try:
            with open(part, "w") as f:
                f.write(WANTED_NAME + "\n")
            os.replace(part, self._path)
        except OSError:
            pass

    def take_back(self):
        if self._at is None:
            return
        self._at = None
        try:
            with open(self._path) as f:
                ours = f.readline().strip() == WANTED_NAME      # somebody else may wait by now
            if ours:
                os.unlink(self._path)
        except OSError:
            pass


def _setting_on():
    try:
        import settings
        return settings.pause_for_ai_session()
    except Exception:  # noqa: BLE001: unreadable, so keep protecting the session
        return True


def _on_page():
    """say() for the page of the film that is running."""
    import progress
    up = [None]

    def say(text):
        if text:
            progress.waiting(text)
        elif up[0]:
            progress.stop_waiting(up[0])
        up[0] = text
    return say


def take(need_mib, abort=None, patience=PATIENCE_SECONDS, say=None, sleep=None, now=None,
         in_session=None, lock=None, free=None, setting=None, wanted=None):
    """(Hold, "") once the card is ours with `need_mib` free on it, or (None, why).

    Waits for a local AI session with no limit (his rule; the Settings switch that turns the
    pause off turns this off too) and for anything else for `patience` seconds. `say(text)` is
    told what is being waited for, and "" when the wait is over (default: the film's page), and
    so is whoever has the card (`wanted`, the mark's path). A cancel is (None, cancel.REASON)."""
    if wanted is None and lock is None:
        wanted = wanted_path()
    mark = Wanted(wanted)
    try:
        return _take(need_mib, abort, patience, say, sleep, now, in_session, lock, free, setting, mark)
    finally:
        mark.take_back()


def _take(need_mib, abort, patience, say, sleep, now, in_session, lock, free, setting, mark):
    sleep, now, say = sleep or time.sleep, now or time.monotonic, say or _on_page()
    in_session, lock, free = in_session or session_in_use, lock or try_lock, free or free_mib
    setting = setting or _setting_on
    waited, last, said = 0.0, now(), None

    def tell(text):
        if text != said:
            say(text)
        return text

    while True:
        if cancel.stopped(abort):
            if said:
                tell("")
            return None, cancel.REASON
        guard = setting()
        session = guard and (procs.frozen() or in_session())
        why = SESSION if session else ""
        if not why:
            # With the switch off the session's own lock is no reason to wait for it.
            hold = lock() if guard else Hold()
            if hold is None:
                why = BUSY
            else:
                have = free()
                if have is None or have >= need_mib:
                    if said:
                        tell("")
                    return hold, ""
                hold.release()               # never sit on the lock while waiting for room
                why = FULL % (have / 1024.0, need_mib / 1024.0)
        t = now()
        if not session:
            waited += t - last
            if waited >= patience:
                if said:
                    tell("")
                return None, why
        last = t
        said = tell(why)
        mark.say(t)
        sleep(POLL_SECONDS)
