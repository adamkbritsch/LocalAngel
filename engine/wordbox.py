"""A black box that goes with a written word, in place of a black screen (2026-12-29). seen.py says which word stands in which
pictures; here it is found out where it is on EVERY frame of the shot, and whether anybody can still read it once it is
painted over. Where one of these cannot be had, the whole screen stays black: a box is never a guess.

  WHERE    the first look at a whole picture says roughly where the word is: it cuts off or misses up to 40 % of it.
           A closer look at that place, twice a second, says it exactly (views.near).
  FOLLOW   worker/lib/run_follow.py carries it from look to look on every frame of the shot (followcore.py), a shot at a
           time. It gives a box a frame, with room to spare, or says why nobody can. The box stays for as long as the letters
           can be known again, also where the model does not read them any more or not yet.
  PROVE    the boxes are painted into the pictures, twice a second and where the follower was least sure, and the model is
           asked again: what is written right beside the black (beside), where a piece of the word would stand, and once
           a second whether the word is anywhere in the picture. What can still be read is one more place to cover, once;
           what can be read after that is a black screen. A question without an answer is asked once more of another view.
"""

import json
import os

import cancel
import framepipe
import frames as frames_mod
import probe
import procs
import seen
import timing
import versions
import views

SWITCHED_ON = True              # proven on twelve real pieces, no frame open (CLAUDE.md); off, the whole screen is black instead
ON_BLACK = 0.8                  # so much of a line lies on black: the model points at the box it was asked about
CLOSE_S = 0.5                   # so often a word is looked at from near by, and its box; the whole picture half as often
THE_SAME = 0.3                  # so much of a place that was read lies under a box that goes with it: rough, but the same word
TRIES = 2                       # followed, and followed once more with the places that could still be read
SURE_ENOUGH = 0.8               # a picture between two looks is looked at too where the follower was less sure than this
LONGEST_S = 60.0                # a shot of a word is held on the disk whole while it is followed, 2 MB a picture
ON_S = 2.0                      # the letters are looked for this far outside of where it was read, and further while they are there
GONE_S = 0.2                    # what is left of a word when nobody knows its letters any more: a smear

NO_PLACE = "nobody could say where in the picture it is"
NOT_LOOKED = "some of its pictures could not be read"
STILL_READ = "it could still be read with a box over it"
NOT_SHOWN = "nobody looks at its shot"
NOT_CHECKED = "nobody could check whether it can still be read"


# --- what is shown, and what is painted -----------------------------------------------------------

def beside(box, w, h, times=1):
    """PURE. What is shown to see whether a piece of the word is left: its black `box` and what stands right beside it, or
    `times` as much of that."""
    tall = (box[3] - box[1]) * h
    x, y = times * max(tall, 24.0) / w, times * max(0.25 * tall, 8.0) / h
    return (max(0.0, box[0] - x), max(0.0, box[1] - y), min(1.0, box[2] + x), min(1.0, box[3] + y))


def in_film(boxes, small, size):
    """PURE. Boxes in pixels of the small picture as the film's own (framepipe.on_pixels), those that are in it."""
    kx, ky = float(size[0]) / small[0], float(size[1]) / small[1]
    out = [framepipe.on_pixels((x0 * kx, y0 * ky, x1 * kx, y1 * ky), size[0], size[1]) for x0, y0, x1, y1 in boxes]
    return [list(b) for b in out if b]


# --- what is followed ------------------------------------------------------------------------------

def _places(lines, want, lx):
    """PURE. (where the word is in one picture, is a place missing): the rows that have it or a piece of it. What is black for a
    piece alone, seen.covered decided."""
    mine = [box for text, box in lines or [] if seen.holds(text, want, lx) or seen.partly(text, want)]
    return [views.back(b, None) for b in mine if b], any(b is None for b in mine)


def pieces(marks, wants, reads, shots, lx):
    """PURE. What may be a box instead of black: {"mark", "first", "last", "shot", "looks": {frame: [its places]}, "why"} for every
    shot a found word's black screen reaches into. With `why` it cannot be one, and stays black: nobody can say where the word is,
    or whether it is there. Only a shot in which it was looked for on every picture and not read has nothing to cover, and
    no row."""
    out = []
    for i, (m, want, looked) in enumerate(zip(marks, wants, reads)):
        if m["found"] is not True:
            continue
        for lo, hi in m["black"]:
            for sa, sb in shots:
                a, b = max(lo, sa), min(hi, sb)
                here = sorted(f for f in looked if a <= f < b)
                got = dict((f, _places(looked[f], want, lx)) for f in here)
                looks = dict((f, places) for f, (places, _missing) in got.items() if places)
                why = NO_PLACE if any(missing for _p, missing in got.values()) else \
                    NOT_LOOKED if not looks and any(not seen.complete(looked[f]) for f in here) else ""
                if b > a and (looks or why):
                    out.append({"mark": i, "first": a, "last": b, "shot": (sa, sb), "looks": looks, "why": why})
    return out


# --- the proof ---------------------------------------------------------------------------------------

_SHORT = seen._SMALL | frozenset("ok oh ah uh eh ha ho tv".split())        # words of two letters are no piece of another


def _letters(text):
    """PURE. The words of a written line, read as the letters they stand for."""
    return [t.translate(seen._LOOKS_LIKE) for t in seen._tokens(text)]


def spelled(lines, want, lx):
    """PURE. The marked word as it is written there: "wtf", "fuckwad"."""
    return set(t for text, _box in lines or [] for t in _letters(text) if seen.holds(t, want, lx))


def _is_piece(t, word, way):
    """PURE. Is `t` what can still be seen of the word's beginning (`way` 1) or of its end (-1)? The letter the black cuts
    through may be misread ("FL" for "FU")."""
    piece, whole = t[::way], word[::way]
    return len(t) < len(word) and (whole.startswith(piece) or (len(t) == 2 and t not in _SHORT and whole[0] == piece[0]))


def _goes_on(text, box, black, words):
    """PURE. Is a piece of one of `words` in this line, right beside a black box and going on under it? "FU" before it, "ck you"
    after it. One letter is enough, but "a" and "I" are words."""
    said = [t for t in _letters(text) if t not in ("a", "i")]
    for b in black:
        tall = b[3] - b[1]
        if max(box[0] - b[2], b[0] - box[2]) > 0.5 * tall or max(box[1] - b[3], b[1] - box[3]) > -0.2 * min(tall, box[3] - box[1]):
            continue
        if box[0] < b[0] and box[2] > b[2]:         # one line on both sides of it: nobody knows between which of its words
            starts = ends = [t for t in said if t not in seen._SMALL]
        else:
            before = box[0] + box[2] < b[0] + b[2]
            starts, ends = (said[-1:], []) if before else ([], said[:1])
        if any(_is_piece(t, w, way) for some, way in ((starts, 1), (ends, -1)) for t in some for w in words):
            return True
    return False


def still_there(lines, want, black, lx, spelled=()):
    """PURE. The places (or None for one without) where the word can still be read in a picture whose `black` boxes are painted,
    all of them in the same pixels. A line that lies on black says nothing: asked for a word, the model points at the box.
    `spelled` is the word as it was read there."""
    out, words = [], set(want.get("words") or ()) | set(want.get("written") or ()) | set(spelled)
    for text, box in lines or []:
        whole = seen.holds(text, want, lx)
        if box is None:
            out += [None] if whole else []
        elif views.on(box, black) < ON_BLACK and (whole or _goes_on(text, box, black, words)):
            out.append(box)
    return out


# --- the shot's pictures, one by one ---------------------------------------------------------------

def build_grey_command(ffmpeg, source, first, count, rate, late, small, hdr, out_path):
    """PURE. `count` frames of the film from `first` on, grey, one after another in one file. Counted, never timed."""
    at = timing.seek_seconds(first, rate, late=late)
    look = "scale=%d:%d:flags=area,%s,format=gray" % (small[0], small[1], frames_mod.tonemap_chain() if hdr else "format=yuv420p")
    return ([ffmpeg, "-nostdin", "-hide_banner", "-v", "error"] + ([] if at is None else ["-ss", "%.6f" % at])
            + ["-i", source, "-map", "0:v:0", "-an", "-sn", "-vf", look, "-fps_mode", "passthrough", "-frames:v", str(int(count)),
               "-f", "rawvideo", "-y", out_path])


def _worked(run, spec_path, out_path, spec, abort):
    """(what the follower wrote, "") or (None, why)."""
    seen._write(spec_path, spec)
    ok, got = run(spec_path, out_path, abort=abort)
    if not ok:
        return None, str(got)
    try:
        with open(got) as f:
            return json.load(f), ""
    except (OSError, ValueError) as e:
        return None, "the follower's answer could not be read: %s" % e


def _follow(p, first, last, reader, small, abort):
    """({frame: [boxes in small pixels]}, {frame: how sure}, why) for the pictures [first, last) of one piece's shot."""
    n, raw = last - first, os.path.join(reader.dir, "shot.raw")
    try:
        r = procs.run_capture(build_grey_command(reader.ffmpeg or versions.FFMPEG, reader.source, first, n, reader.rate,
                                                 probe.late_of(reader.source), small, reader.hdr, raw), abort=abort)
        if r.aborted or r.returncode != 0 or os.path.getsize(raw) != n * small[0] * small[1]:
            return {}, {}, "the pictures of its shot could not be decoded"
        looks = dict((str(f - first), [[b[0] * small[0], b[1] * small[1], b[2] * small[0], b[3] * small[1]] for b in some])
                     for f, some in p["looks"].items())
        doc, why = _worked(reader.follow, os.path.join(reader.dir, "shot.json"), os.path.join(reader.dir, "places.json"),
                           {"pieces": [{"id": 0, "raw": raw, "w": small[0], "h": small[1], "n": n, "looks": looks}]}, abort)
        got = ((doc or {}).get("results") or [{"why": why or "it was not followed"}])[0]
        if not got.get("why") and len(got["boxes"]) != n:
            got["why"] = "it was not followed on every frame"
        if got.get("why"):
            return {}, {}, got["why"]
        return (dict((first + i, b) for i, b in enumerate(got["boxes"]) if b),
                dict((first + i, v) for i, v in enumerate(got["sure"])), "")
    except OSError as e:
        return {}, {}, "its shot could not be followed: %s" % e
    finally:
        if os.path.exists(raw):
            os.unlink(raw)


def _stay(p, reader, small, step, abort):
    """The word on every frame of one piece: p["boxes"] and p["sure"], or p["why"]. The piece is as long as the letters are known in
    its shot (p["first"], p["last"]), and never shorter than where the word was read (p["black"]). MEASURED 2026-12-29: on a small
    dark wallet a person could read it three frames before the half second that a look is given on each side."""
    (a, b), (sa, sb), reach = p["black"], p["shot"], seen._frames_in(ON_S, reader.rate)
    longest, gone = (seen._frames_in(s, reader.rate) for s in (LONGEST_S, GONE_S))
    if b - a > longest:
        p["why"] = "its shot is too long to follow it"
        return
    while True:
        lo, hi = max(sa, a - reach), min(sb, b + reach)
        boxes, sure, p["why"] = _follow(p, lo, hi, reader, small, abort)
        known = [f for f in boxes if sure.get(f, 0.0) > 0.0]
        if p["why"] or not known:
            break
        p["first"], p["last"] = max(lo, min(a, known[0] - gone)), min(hi, max(b, known[-1] + 1 + gone))
        if hi - lo + 2 * reach > longest or not (sa < lo == p["first"] or p["last"] == hi < sb):
            break
        reach *= 2
    p["boxes"], p["sure"] = (dict((f, v) for f, v in some.items() if p["first"] <= f < p["last"]) for some in (boxes, sure))
    here = [f for f in p["looked"] if p["first"] <= f < p["last"]]
    p["frames"] = list(range(p["first"], here[0], step)) + here + list(range(here[-1] + step, p["last"], step))


def _part(box, small):
    """PURE. Small pixels as a part of the picture, in few enough digits to be the same in the next run."""
    return tuple(round(min(1.0, max(0.0, v)), 4) for v in (box[0] / small[0], box[1] / small[1], box[2] / small[0], box[3] / small[1]))


def apart(frames, step):
    """PURE. Of these frames the first and the last, and between them as many as are `step` from each other."""
    out = []
    for f in sorted(frames):
        if not out or f - out[-1] >= step:
            out.append(f)
    return out + [max(frames)] if out and out[-1] != max(frames) else out


def checked(p, step):
    """PURE. The frames of a piece on which somebody looks whether the word can still be read: `step` from each other, and
    between two of them the one the follower was least sure of, if it was not sure."""
    out = apart([f for f in p["frames"] if f in p["boxes"]], step)
    for a, b in list(zip(out, out[1:])):
        least = min((f for f in range(a + 1, b) if f in p["boxes"]), key=lambda f: p["sure"].get(f, 0.0), default=None)
        if least is not None and p["sure"].get(least, 0.0) < SURE_ENOUGH:
            out.append(least)
    return sorted(out)


def _prove(some, reader, small, step, lx):
    """What can still be read in the painted pictures of these pieces: p["left"] {frame: [places]}, or p["why"]."""
    asks, again = {}, {}

    def black_of(p, f):
        return tuple(_part(b, small) for b in p["boxes"][f])
    for i, p in enumerate(some):
        p["left"] = {}
        for f, places in p["read"].items():
            if places and f not in p["boxes"]:
                p["why"] = "it was read where the follower has no box"
            aside = [b for b in places if views.on(b, [_part(k, small) for k in p["boxes"].get(f, [])]) < THE_SAME]
            if aside:
                p["left"][f] = aside            # a look nobody followed: that place is one more
        looked = checked(p, step)
        whole = apart(looked, 2 * step)
        for f in looked:
            for b in black_of(p, f):
                ask = (f, seen.LETTERS, (views.rounded(beside(b, *small)), black_of(p, f)))
                asks.setdefault(ask, []).append(i)
                again[ask] = (f, seen.LETTERS, (views.rounded(beside(b, small[0], small[1], 2)), black_of(p, f)))
        for f in whole:
            ask = (f, p["question"], (None, black_of(p, f)))
            asks.setdefault(ask, []).append(i)
            other = min((g for g in looked if g not in whole), key=lambda g: abs(g - f), default=None)
            again[ask] = None if other is None else (other, p["question"], (None, black_of(p, other)))

    def answers(some_asks):
        return reader.read(sorted(some_asks, key=lambda a: (a[0], a[1], str(a[2]))))
    read = answers(asks)
    # In one picture of a hundred the model has no answer (it counted from 1 to 78 where nothing is written), or a page has more on
    # it than it gets to. The same question about the same picture has the same answer, so another view is asked about.
    second = dict((ask, again[ask]) for ask in asks if not seen.complete(read.get(ask)) and again[ask])
    read.update(answers(set(second.values())))
    for ask, who in asks.items():
        for p in (some[i] for i in who):
            if not seen.complete(read.get(ask)) and not seen.complete(read.get(second.get(ask))):
                p["why"] = p["why"] or NOT_CHECKED
            for f, _q, (part, black) in (a for a in (ask, second.get(ask)) if a):
                lines = [(text, box and _pixels(views.back(box, part), small)) for text, box in read.get((f, _q, (part, black))) or []]
                for box in still_there(lines, p["want"], [_pixels(b, small) for b in black], lx, p["spelled"]):
                    if box is None:
                        p["why"] = p["why"] or STILL_READ
                    else:
                        p["left"].setdefault(f, []).append(_part(box, small))


def _pixels(box, small):
    return (box[0] * small[0], box[1] * small[1], box[2] * small[0], box[3] * small[1])


def _closer(todo, reader, small, lx):
    """The word's exact places: each of p["new"] once more, from near by, for p["looks"]. Where it is not read there, what is
    known already stands. How it is spelled there is learned on the way."""
    asks = dict(((i, f, n), (f, p["question"], (views.rounded(views.near(b, *small)), ())))
                for i, p in enumerate(todo) for f, some in p["new"].items() for n, b in enumerate(some))
    read = reader.read(sorted(set(asks.values()), key=lambda a: (a[0], a[1], str(a[2]))))
    for (i, f, n), ask in asks.items():
        p = todo[i]
        rows = [(text, views.back(box, ask[2][0])) for text, box in read.get(ask) or [] if box
                and (seen.holds(text, p["want"], lx) or seen.partly(text, p["want"]))]
        p["spelled"] |= spelled(rows, p["want"], lx)
        p["looks"].setdefault(f, []).extend([box for _text, box in rows] or [p["new"][f][n]])


def place(marks, wants, reads, shots, rate, reader, lx, size, abort=None):
    """Each mark that was found gets "boxes", [{"first": a frame, "boxes": [the boxes of that frame and of every one after it, in
    pixels of the film]}], and keeps as "black" only what no box could be proven for, with "why". `reads` is {frame: rows()} for
    each mark. A stop leaves everything black as it was."""
    todo, small, step = pieces(marks, wants, reads, shots, lx), views.picture_size(size), seen._frames_in(CLOSE_S, rate)
    for p in todo:
        mine = dict((f, rows) for f, rows in reads[p["mark"]].items() if p["first"] <= f < p["last"])
        p.update(want=wants[p["mark"]], question=seen.question(wants[p["mark"]]), boxes={}, sure={}, left={}, black=(p["first"], p["last"]),
                 looked=sorted(reads[p["mark"]]), read=p["looks"], looks={}, new=dict((f, p["looks"][f]) for f in apart(p["looks"], step)))
        p["spelled"] = set(t for rows in mine.values() for t in spelled(rows, p["want"], lx))
        # Following a word takes pictures of its shot, on both sides of it.
        p["why"] = p["why"] or (NOT_SHOWN if reader.shut(*p["shot"]) else "")
    going = [p for p in todo if not p["why"]]
    for n in range(TRIES):
        _closer(going, reader, small, lx)
        for p in going:
            _stay(p, reader, small, step, abort)
            if cancel.stopped(abort):
                return
        going = [p for p in going if not p["why"]]
        _prove(going, reader, small, step, lx)
        if cancel.stopped(abort):
            return
        going = [p for p in going if p["left"] and not p["why"]]
        for p in going:
            p["new"] = p["left"]
            for f, places in p["left"].items():
                p["looks"].setdefault(f, []).extend(places)
    for p in going:
        p["why"] = STILL_READ
    for i in sorted(set(p["mark"] for p in todo)):
        mine = [p for p in todo if p["mark"] == i]
        marks[i]["black"] = seen._merged([(p["first"], p["last"]) for p in mine if p["why"]], seen._frames_in(seen.SCRAP_S, rate))
        marks[i]["why"] = "; ".join(sorted(set(p["why"] for p in mine if p["why"])))
        # All of them together: a word that stays past a cut is one box, not one a shot.
        boxes = {}
        for f, some in (at for p in mine if not p["why"] for at in p["boxes"].items()):
            boxes.setdefault(f, []).extend(some)
        marks[i]["boxes"] = runs(boxes, small, size)


def runs(boxes, small, size):
    """PURE. {frame: [boxes in small pixels]} as stretches of frames that all have some, in pixels of the film."""
    out = []
    for f in sorted(boxes):
        mine = in_film(boxes[f], small, size)
        if not mine:
            continue
        if out and out[-1]["first"] + len(out[-1]["boxes"]) == f:
            out[-1]["boxes"].append(mine)
        else:
            out.append({"first": f, "boxes": [mine]})
    return out
