"""The lines of a mute that is far longer than its word, to be said again with the picture showing.

VidAngel's word that nobody could place takes the sound of its whole slot, 7 to 60 s of talk, and one
clean word is no answer to that (cleanword.py stops at LONG_MUTE_S). muteword.cover has the lines
said there, worded for the level; here each gets its place, for the worker that says the lines behind
a silent black screen (voices.py, run_voice.py). Nobody known to speak: the background alone, as before.

WHAT THE FILM STILL SAYS IS NOT SAID TWICE. A line the mute cuts is said from the word where the film
stops, or up to the one where it begins again, going by what the first pass heard outside the mutes. Where
that cannot be told the line is left out.

A REMARK STAYS SILENT: there the talk is what VidAngel takes away, and a clean word for each act leaves
it what it is. So does a stretch whose mark names no word, which is a remark nobody wrote down. A row that
says "cleared" has lines made for just that (muteword.py), and those are said."""
import re

import cleanword
import spoken
import voices

LEAST_S = 0.15                  # of a line in the mute, or it is not in it
OFF_BY = 2                      # words the first pass may have more or fewer than the subtitle
APART = 0.35                    # and how far the share of words may be from the share of the time
FRAME_S = 0.06                  # two mutes this close are one silence
_WORD = re.compile(r"[^\W_][\w'\u2019-]*")


def _remarks(moments):
    """PURE. [(start, end)] frames muted for what is said there, not for one word of it."""
    out = []
    for m in moments or []:
        by = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        if m.get("category") == "language" and m.get("decision") == "mute" and (
                by.get("remark") or by.get("slot") and not str(m.get("text") or "").strip()):
            out.append((int(m["start_frame"]), int(m["end_frame"])))
    return out


def _heard_of(text, heard, share):
    """PURE. How many of the words `text`, from its beginning, are the film's own: up to the last of
    those `heard` there. None where that cannot be told. `share` is how much of its time that was."""
    n, last = 0, spoken._tokens(heard[-1]) if heard else set()
    if heard:
        fits = [k for k in range(1, len(text) + 1)
                if abs(k - len(heard)) <= OFF_BY and spoken._tokens(text[k - 1]) & last]
        if not fits:
            return None
        n = min(fits, key=lambda k: abs(k - len(heard)))
    return n if abs(n / float(len(text)) - share) <= APART else None


def _audible(a, b, never):
    """PURE. Seconds of [a, b) outside every mute."""
    return max(0.0, b - a) - sum(max(0.0, min(b, q) - max(a, p)) for p, q in never)


def _parts(line, room, words, rate, never):
    """PURE. What of one caption is said in the mute `room`: parts for voices.with_room."""
    a, b = (cleanword._seconds(line[k], rate) for k in ("start_frame", "end_frame"))
    lo, hi = room
    if min(b, hi) - max(a, lo) < LEAST_S:
        return []
    people = voices._people(line["text"])
    at = [(i, m.start(), m.end(), m.group()) for i, p in enumerate(people) for m in _WORD.finditer(p)]
    text = [w[3] for w in at]
    before = cleanword._heard(words, a, lo, never) if a < lo else []
    after = cleanword._heard(words, hi, b, never) if b > hi else []
    # A mute between the last word heard and this one has a word of the line that is said there.
    for p, q in never:
        if (p, q) != room and q - p > LEAST_S and (
                (before or [[0, 0, a]])[-1][2] - FRAME_S < p and q < lo - FRAME_S
                or hi + FRAME_S < p and q < (after or [[0, b]])[0][1] + FRAME_S):
            return []
    if not text:
        return []
    first = _heard_of(text, [w[0] for w in before], _audible(a, lo, never) / (b - a))
    last = _heard_of(text[::-1], [w[0] for w in after][::-1], _audible(hi, b, never) / (b - a))
    if first is None or last is None:
        return []
    kept, out = at[first:len(at) - last], []
    for i, (x, y, part) in enumerate(voices._shares(a, b, people)):
        mine = [w for w in kept if w[0] == i]
        if not mine or min(y, hi) - max(x, lo) < LEAST_S:
            continue
        whole = [w for w in at if w[0] == i]
        begin, late = 0 if mine[0] == whole[0] else mine[0][1], mine[-1] != whole[-1]
        out.append({"captions": [], "raw": part[begin:mine[-1][2] if late else len(part)], "said": [x, y],
                    "from": max(x, lo), "where": room, "until": hi, "late": late, "alone": len(people) == 1,
                    "start_frame": line["start_frame"], "end_frame": line["end_frame"]})
    return out


def lines(rows, moments, words, rate, never):
    """PURE. The lines to say, rows like voices.utterances' with "kind" "long" and no caption. `rows`
    are muteword.cover's, `moments` the edition's, `words` what the first pass heard, `never` the
    seconds of every mute. `said` is where the film says the line; what is audible of that tells
    whose it is. One with "late" ends where its time does: the film goes on with it."""
    never = [(float(a), float(b)) for a, b in never or []]
    silent, best = _remarks(moments), {}
    for r in rows or []:
        a, b = (cleanword._seconds(r[k], rate) for k in ("start_frame", "end_frame"))
        if not r.get("wide") or not r.get("lines") or cleanword.one_word(r, b - a):
            continue
        if not r.get("cleared") and any(p < r["end_frame"] and q > r["start_frame"] for p, q in silent):
            continue
        room = cleanword._room(a, b, never)
        for l in r["lines"]:
            much = min(cleanword._seconds(l["end_frame"], rate), room[1]) - max(
                cleanword._seconds(l["start_frame"], rate), room[0])
            key = (l["start_frame"], l["end_frame"], l["text"])
            if key not in best or much > best[key][0]:        # a caption over two mutes is said in one
                best[key] = (much, l, room)
    parts = []
    for _much, l, room in sorted(best.values(), key=lambda v: (v[1]["start_frame"], v[1]["end_frame"])):
        for p in _parts(l, room, words, rate, never):
            voices.join(parts, p)
    return [dict(u, kind=voices.LONG) for u in voices.with_room(parts, "m")]
