"""How many bytes of a Matroska file are its picture, without the file: from its head and the place its head names.

A film's room is asked for before its first byte (diskroom.py), and what it takes is mostly its picture, twice. The
size of the whole file says that only roughly: 1917 is 62.6 GB with 58.3 of picture. mkvmerge and MakeMKV write the
bytes of every track into the tags at the file's end, and the head says where those stand. MEASURED 2026-12-30 on
three films of the library: two reads of at most a megabyte.

PURE: `read(offset, length)` is handed in (transfer.picture reads the NAS). A file that does not say, is no Matroska
file or is damaged has no answer here, never a guess."""

import struct

HEAD = 1 << 18                                  # the head's list of places and the tracks stand in its first few KB
TAGS_MOST = 1 << 20                             # and no more of the tags is read: a film's are some KB

_SEGMENT, _SEEKHEAD, _TRACKS, _TAGS = 0x18538067, 0x114D9B74, 0x1654AE6B, 0x1254C367
_SEEK, _SEEK_ID, _SEEK_AT = 0x4DBB, 0x53AB, 0x53AC
_TRACK, _TRACK_KIND, _TRACK_UID, _PICTURE = 0xAE, 0x83, 0x73C5, 1
_INFO, _SCALE, _LASTS, _CLUSTER, _AT = 0x1549A966, 0x2AD7B1, 0x4489, 0x1F43B675, 0xE7
_TAG, _TARGETS, _OF_TRACK, _SIMPLE, _NAME, _TEXT = 0x7373, 0x63C0, 0x63C5, 0x67C8, 0x45A3, 0x4487


def _number(buf, at, marked):
    """(the variable-length number at `at`, where it ends), or (None, at). `marked`: its length bit stays, as in an id."""
    if at >= len(buf) or not buf[at]:
        return None, at
    n = 9 - buf[at].bit_length()
    if at + n > len(buf):
        return None, at
    v = int.from_bytes(buf[at:at + n], "big")
    return (v if marked else v - (1 << (7 * n))), at + n


def _inside(buf, at=0, end=None):
    """(id, where its content begins, where it ends) of every element from `at`; one that is cut off ends with the buffer."""
    end = len(buf) if end is None else min(end, len(buf))
    while at < end:
        eid, at = _number(buf, at, True)
        size, at = _number(buf, at, False) if eid is not None else (None, at)
        if size is None:
            return
        yield eid, at, min(at + size, end)
        at += size


def _first(buf, eid, a, b):
    """The content of the first `eid` between `a` and `b`, as bytes, or None."""
    return next((bytes(buf[x:y]) for e, x, y in _inside(buf, a, b) if e == eid), None)


def _places(head):
    """(where the segment's content begins, {id: its place in it}, the picture's track UID or None)."""
    seg = next((a for e, a, _b in _inside(head) if e == _SEGMENT), None)
    places, uid = {}, None
    for e, a, b in _inside(head, seg) if seg is not None else ():
        if e == _SEEKHEAD:
            for s, x, y in _inside(head, a, b):
                what, at = (_first(head, _SEEK_ID, x, y), _first(head, _SEEK_AT, x, y)) if s == _SEEK else (None, None)
                if what and at:
                    places.setdefault(int.from_bytes(what, "big"), int.from_bytes(at, "big"))
        elif e == _TRACKS and uid is None:
            uid = next((_first(head, _TRACK_UID, x, y) for t, x, y in _inside(head, a, b)
                        if t == _TRACK and int.from_bytes(_first(head, _TRACK_KIND, x, y) or b"", "big") == _PICTURE), None)
    return seg, places, uid


def length(head):
    """How many bytes the Matroska file that begins with `head` says it has, or None: it does not say (written to a pipe,
    every bit of its length is set), or it is no such file."""
    at = 0
    while at < len(head):
        eid, a = _number(head, at, True)
        n, b = _number(head, a, False) if eid is not None else (None, a)
        if n is None or n == (1 << (7 * (b - a))) - 1:
            return None
        if eid == _SEGMENT:
            return b + n
        at = b + n
    return None


def seconds(head, tail):
    """(how long the film says it is, how far it goes) in seconds, from its head and its last bytes, or None: it does not
    say. How far: where the last cluster that begins in `tail` stands."""
    seg = next((a for e, a, _b in _inside(head) if e == _SEGMENT), None)
    info = next(((a, b) for e, a, b in _inside(head, seg) if e == _INFO), None) if seg is not None else None
    lasts = info and _first(head, _LASTS, *info)
    if not lasts or len(lasts) not in (4, 8):
        return None
    tick = int.from_bytes(_first(head, _SCALE, *info) or b"", "big") or 10 ** 6
    mark, at, goes = _CLUSTER.to_bytes(4, "big"), len(tail), None
    while goes is None:
        at = tail.rfind(mark, 0, at)
        if at < 0:
            return None
        n, a = _number(tail, at + 4, False)
        stamp = _first(tail, _AT, a, min(a + 32, len(tail))) if n is not None else None
        goes = int.from_bytes(stamp, "big") if stamp else None
    return struct.unpack(">f" if len(lasts) == 4 else ">d", lasts)[0] * tick / 1e9, goes * tick / 1e9


def picture_bytes(read, size):
    """The bytes of the first picture track of the file of `size` bytes that `read(offset, length)` reads, or None."""
    try:
        head = read(0, HEAD)
        seg, places, uid = _places(head)
        at = None if seg is None else places.get(_TAGS)
        if at is None or uid is None or not 0 < seg + at < size:
            return None
        tags = read(seg + at, min(TAGS_MOST, size - seg - at))
        for e, a, b in _inside(tags):
            if e != _TAGS:
                return None
            for t, x, y in _inside(tags, a, b):
                aim = _first(tags, _TARGETS, x, y) if t == _TAG else None
                if not aim or int.from_bytes(_first(aim, _OF_TRACK, 0, len(aim)) or b"", "big") != int.from_bytes(uid, "big"):
                    continue
                for s, p, q in _inside(tags, x, y):
                    if s == _SIMPLE and _first(tags, _NAME, p, q) == b"NUMBER_OF_BYTES":
                        n = int((_first(tags, _TEXT, p, q) or b"").decode("ascii"))
                        return n if 0 < n <= size else None
            return None
    except Exception:  # noqa: BLE001: a file that cannot be read this way does not say, whatever the reason
        return None
    return None
