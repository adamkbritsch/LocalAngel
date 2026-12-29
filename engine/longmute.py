"""The lines of a mute that is far longer than its word, to be said again with the picture showing.

VidAngel's word that nobody could place takes the sound of its whole slot, 7 to 60 s of talk, and one
clean word is no answer to that (cleanword.py stops at LONG_MUTE_S). muteword.cover has the lines
said there, worded for the level; here each gets its place, for the worker that says the lines behind
a silent black screen (voices.py, run_voice.py). Nobody known to speak: the background alone, as before.

WHAT THE FILM STILL SAYS IS NOT SAID TWICE. A line the mute cuts is said from the word where the film
stops, or up to the one where it begins again, going by what the first pass heard outside the mutes. Where
that cannot be told the line is left out.

WHO SPEAKS is told by what is heard of the line outside the mute, and inside it by the voiceprint alone
(`listen`): nothing of that sound is ever learned from, given to the voice model or kept, and none of it
is a listed word's or within KEEP_OFF_S of one. Where the print is not sure nobody speaks.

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
BESIDE_S = 0.5                  # how far beside its caption a line's first or last word may be heard
KEEP_OFF_S = 0.25               # from a listed word, where the voiceprint listens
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
    n = 0
    if heard:
        fits = [k for k in range(1, len(text) + 1)
                if abs(k - len(heard)) <= OFF_BY and _same(text[k - 1], heard[-1])]
        if not fits:
            return None
        n = min(fits, key=lambda k: abs(k - len(heard)))
    return n if abs(n / float(len(text)) - share) <= APART else None


def _same(a, b):
    return bool(spoken._tokens(a) & spoken._tokens(b))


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
    # A caption comes up late or goes early by a word, and the film's word at the edge is beside it.
    if a < lo and not before:
        before = [w for w in cleanword._heard(words, a - BESIDE_S, a, never)[-1:] if _same(w[0], text[0])]
    if b > hi and not after:
        after = [w for w in cleanword._heard(words, b, b + BESIDE_S, never)[:1] if _same(w[0], text[-1])]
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


def _captions(rows, moments, rate, never):
    """PURE. [(line, the mute it is said in)] of the long mutes among `rows`, in order."""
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
    return [(l, room) for _much, l, room in
            sorted(best.values(), key=lambda v: (v[1]["start_frame"], v[1]["end_frame"]))]


def lines(rows, moments, words, rate, never):
    """PURE. The lines to say, rows like voices.utterances' with "kind" "long" and no caption. `rows`
    are muteword.cover's, `moments` the edition's, `words` what the first pass heard, `never` the
    seconds of every mute. `said` is where the film says the line; what is audible of that tells
    whose it is. One with "late" ends where its time does: the film goes on with it."""
    never = [(float(a), float(b)) for a, b in never or []]
    parts = []
    for l, room in _captions(rows, moments, rate, never):
        for p in _parts(l, room, words, rate, never):
            voices.join(parts, p)
    return [dict(u, kind=voices.LONG) for u in voices.with_room(parts, "m")]


def _listed(moments, cues, words, rate, lx):
    """PURE. ([(start, end)], [(start, end)]) seconds: every caption, of any track, with a listed word in it
    and every mute put on a word; and every listed word the first pass heard. At any level's list."""
    def has(texts):
        return lx.flagged([{"text": t} for t in texts], "G")
    read = [(c["start_cs"] / 100.0, c["end_cs"] / 100.0) for c in cues or [] if has(str(c.get("text") or "").split())]
    for m in moments or []:
        by = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        if m.get("category") == "language" and not by.get("slot"):
            read.append(tuple(cleanword._seconds(m[k], rate) for k in ("start_frame", "end_frame")))
    return read, [(w["start_cs"] / 100.0, w["end_cs"] / 100.0) for w in words or [] if has([str(w.get("text") or "")])]


def listen(rows, moments, cues, words, rate, never, lx):
    """PURE. [[start, end]] seconds inside the long mutes where the voiceprint may listen for who is
    speaking: the captions of `lines` that neither a subtitle (`cues`) nor the first pass (`words`) has a
    word of the list `lx` in, KEEP_OFF_S away from any that has. One whose text is not the subtitle's own
    had to be worded for its level, so something is in it, and it is left alone."""
    never = [(float(a), float(b)) for a, b in never or []]
    read, heard = _listed(moments, cues, words, rate, lx)
    own = {}
    for c in cues or []:
        own.setdefault(_plain(" ".join(spoken.said(c.get("text")))), []).append((c["start_cs"] / 100.0, c["end_cs"] / 100.0))
    out = []
    for l, (lo, hi) in _captions(rows, moments, rate, never):
        a, b = (cleanword._seconds(l[k], rate) for k in ("start_frame", "end_frame"))
        if not any(min(b, q) - max(a, p) > (b - a) / 2.0 for p, q in own.get(_plain(l["text"]), [])) or any(
                p < b and a < q for p, q in heard):
            continue
        left = [(max(a, lo), min(b, hi))]
        for p, q in read + heard:
            left = [s for x, y in left for s in ((x, min(y, p - KEEP_OFF_S)), (max(x, q + KEEP_OFF_S), y))]
            left = [s for s in left if s[1] - s[0] >= LEAST_S]
        out += [[round(x, 3), round(y, 3)] for x, y in left]
    return sorted(out)


def _plain(text):
    """PURE. The words of a line alone, to see whether two are the same."""
    return tuple(w.lower().replace("\u2019", "'") for w in _WORD.findall(str(text or "")))
