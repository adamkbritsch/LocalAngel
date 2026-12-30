"""Room for one film on the disk the engine works on, asked before the film's first byte.

A FILM IS ON DISK SEVERAL TIMES OVER WHILE IT RENDERS. MEASURED 2026-12-27 on Drive (2011), a
44.1 GB file whose picture is 34.6 GB: the render folder held every segment of the picture
(35 GB), the joined stream (34.6 GB) and then the edition (another 35), beside the download:
149 GB, 3.4 times the file. A film whose sound is small comes to four times. Nothing asked
whether that would fit. The Setup check compared the disk with one fixed 120 GB, a number taken
from this Mac, and the engine is as often the Ally, where the same number says nothing about
whether a given film fits (2026-12-27: 196 GB free there, enough for a 49 GB film and not for a
50 GB one). So the need is worked out from the film itself and checked wherever the engine is.

PURE apart from `free_gb` (one statvfs), `held_gb` (file sizes) and `settle` (one sync).
"""
import math
import os

GIB = 1024.0 ** 3

# The download, the picture's segments, the joined stream and the edition, each at most the
# size of the file. The upper end of what was measured, so a film that is let in fits.
COPIES = 4

# Under this a failure on the disk the engine works on is a failure for lack of room, whatever the
# tool said. A piece that failed has taken its own half file away again, so it is not nothing.
FULL_GB = 2.0


def free_gb(path, statvfs=None):
    """GB this user may still write on the volume holding `path`, or None when that cannot be
    read. `path` need not exist yet (the scratch folder is made on first use): the nearest folder
    above it that does is asked."""
    statvfs = statvfs or os.statvfs
    p = os.path.abspath(path or "/")
    while p and not os.path.exists(p):
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    try:
        st = statvfs(p)
        return st.f_bavail * st.f_frsize / GIB
    except (OSError, AttributeError, ValueError):
        return None


def settle(sync=None):
    """True when the disk was asked to finish what it has been told. Never raises.

    A DELETED FILE IS NOT FREE ROOM UNTIL THE DELETION IS WRITTEN DOWN (live-caught 2026-12-27
    on the Ally, whose disk is btrfs: a 37 GB edition had just been deleted and the next film
    was refused with "101 GB free" on a disk that read 136 GB a moment later). MEASURED there:
    6 GB deleted read as 0 GB regained for 31 s, its commit interval, and as all 6 GB 0.08 s
    after a sync. A finished film is deleted the moment before the next one asks, so the
    runner calls this before it believes a "no" (runners._no_room), and only then."""
    try:
        (sync or os.sync)()
        return True
    except (OSError, AttributeError, ValueError):
        return False


def held_gb(paths, walk=None, getsize=None):
    """GB already on disk under `paths` (files, or folders counted whole); what is not there
    counts nothing. A film's own download, and a render it will carry on from, are room it has
    already taken out of the free space."""
    walk, getsize = walk or os.walk, getsize or os.path.getsize
    total = 0
    for p in paths or ():
        files = [p]
        if os.path.isdir(p):
            files = [os.path.join(d, n) for d, _dirs, names in walk(p) for n in names]
        for f in files:
            try:
                total += getsize(f)
            except (OSError, TypeError, ValueError):
                pass
    return total / GIB


def need_gb(size_bytes):
    """PURE. GB a film of `size_bytes` occupies at the most crowded moment of its render, or
    None when its size is not known."""
    if (isinstance(size_bytes, bool) or not isinstance(size_bytes, (int, float))
            or size_bytes <= 0):
        return None
    return COPIES * size_bytes / GIB


def verdict(free, size_bytes, held=0.0):
    """PURE. (ok, why). Room when the `free` GB plus what the film already `held` reach what it
    needs. A disk or a size that could not be read is not a refusal: the run's own failure would
    say more than a guess."""
    need = need_gb(size_bytes)
    if free is None or need is None:
        return True, ""
    more = need - max(0.0, held or 0.0)
    if free >= more:
        return True, ""
    # What is missing comes first: a phone shows only the start of the line.
    return False, ("needs %d GB more room on the Ally: this film is %d GB and a render holds about %d times "
                   "that, with %d GB free" % (math.ceil(more - free), round(size_bytes / GIB), COPIES, int(free)))


def full(why, free):
    """PURE. What to tell a person of a failure that was the disk filling up, or "" when it was not.
    `free` is the disk's room in GB now, or None.

    MEASURED 2026-12-29 on a disk too small for the film: ffmpeg and mkvmerge name it somewhere in
    their output, Python raises, and x265 writes half a file, says nothing and exits 0, so that
    one read "90 of 1440 frames". The disk is asked as well as the words."""
    if "no space left" not in (why or "").lower() and (free is None or free >= FULL_GB or not why):
        return ""
    return ("the disk LocalAngel works on is full%s. What is made so far is kept: make room there and "
            "start the film again" % ("" if free is None else " (%.1f GB free)" % free))
