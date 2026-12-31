"""What a film on the NAS is, from its first megabytes: one the app cannot make is refused before its download.

Whether an edition can be made was asked once the whole file was here: 80 GB of an .avi, and then no. A file's head
says all of it: the kind of file, the codec, the colours, whether the picture is interlaced. MEASURED 2026-12-30 on
twenty kinds of the library: 8 to 11 MB, half a second, and every answer the one the whole file gives.

ffprobe wants a file, so it gets a stand-in with the head in it. An .mp4 whose table of contents stands at its end gets
that as well, in its place: what lies between is a hole and takes no room. Any other ends with the head: as long as the
film it sent ffprobe through 25 GB of hole when the head was not enough, half a minute a film.

A file that is CUT SHORT says so itself, by naming a length it does not have. Seven of the library's are (2026-12-30).

`read(offset, length)` is handed in (transfer.unusable reads the NAS). What cannot be read is never a refusal: the
scan asks the whole file once more (probe.picture_verdict)."""
import os
import tempfile

import mkvhead
import probe

HEAD = 8 << 20
TABLE_MOST = 64 << 20                           # an .mp4's table of contents: 3 MB for an hour, never a film
BOXES_MOST = 50
TAIL = 8 << 20                                  # the last cluster, up to 5 s of film, begins in here
GONE_S = 60                                     # so much missing from a film that names no length of its own is a break
MP4 = (".mp4", ".m4v", ".mov")
# The outermost boxes such a file has. Only one of these is believed when it says it goes on past the file's end: one piece of
# noise in 290 has four letters where a box has its name, and was "cut short"; so was a film with a line of text behind it.
KINDS = frozenset(b"ftyp styp moov mdat moof mfra sidx free skip wide pnot uuid meta udta pdin".split())


def _boxes(read, head, size):
    """[(kind, where it begins, its length)] of an .mp4's outermost boxes, as far as they can be followed."""
    at, out = 0, []
    while at + 8 <= size and len(out) < BOXES_MOST:
        h = head[at:at + 16] if at + 16 <= len(head) else read(at, 16)
        n, kind = int.from_bytes(h[:4], "big"), bytes(h[4:8])
        n = int.from_bytes(h[8:16], "big") if n == 1 else size - at if n == 0 else n
        if n < 8 or not kind.isalnum() or (at + n > size and kind not in KINDS):
            break
        out.append((kind, at, n))
        at += n
    return out


def _short(size, ought):
    gb = [("%.1f" if ought >= 1e9 else "%.3f") % (x / 1e9) for x in (ought, size)]
    return ("the file on the NAS is cut short: it says of itself that it is %s GB, and %s GB are there. If it is still "
            "being copied, wait until that is done; if not, it has to be copied again" % tuple(gb))


def _clock(s):
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60)


def _broken_off(head, read, size):
    """The same for a Matroska file that names no length (it was written to a pipe): it says how long it lasts."""
    at = max(0, size - TAIL)
    lasts, goes = mkvhead.seconds(head, read(at, size - at)) or (0, 0)
    if lasts - goes < max(GONE_S, lasts / 100):
        return None
    return ("the file on the NAS is cut short: it says of itself that it lasts %s, and it ends at %s. It has to be copied "
            "again" % (_clock(lasts), _clock(goes)))


def why_not(read, size, name, folder):
    """Why no edition can be made of the file of `size` bytes that `read` reads, in words for the page, or None: it can,
    or nobody can tell from here. `folder`: where the stand-in may lie for a moment."""
    try:
        head, ext = read(0, min(HEAD, size)), os.path.splitext(name)[1].lower()
        parts, ought = [(0, head)], None
        if ext in MP4:
            boxes = _boxes(read, head, size)
            ought = max([at + n for _k, at, n in boxes] or [0])
            parts += [(at, read(at, n)) for k, at, n in boxes if k == b"moov" and at + n > len(head) and n <= min(TABLE_MOST, size - at)]
        else:
            ought = mkvhead.length(head)
        if ought and ought > size:
            return _short(size, ought)
        gone = _broken_off(head, read, size) if ext not in MP4 and not ought else None
        if gone:
            return gone
        os.makedirs(folder, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="head-", dir=folder) as d:
            stand_in = os.path.join(d, "film" + ext)
            with open(stand_in, "wb") as f:
                for at, data in parts:
                    f.seek(at)
                    f.write(data)
            j = probe.probe(stand_in)
        vs = probe.video_stream(j)
        if not vs or not vs.get("pix_fmt"):
            return None
        ok, why, _colours = probe.picture_verdict(vs, j.get("format"))
        return None if ok else why
    except Exception:  # noqa: BLE001: a head that cannot be read or understood is not a refusal, whatever the reason
        return None
