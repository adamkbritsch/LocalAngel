"""The lines of a mute that is far longer than its word, to be said again with the picture showing.

VidAngel's word that nobody could place takes the sound of its whole slot, 7 to 60 s of talk, and one
clean word is no answer to that (cleanword.py stops at LONG_MUTE_S). muteword.cover has the lines
said there, worded for the level; here each gets its place, for the worker that says the lines behind
a silent black screen (voices.py, run_voice.py). Nobody known to speak: the background alone, as before.

WHAT THE FILM STILL SAYS IS NOT SAID TWICE. A line the mute cuts is said from the word where the film
stops, or up to the one where it begins again, going by all that the first pass heard of it outside the
mutes. Where that cannot be told the line is left out, and in doubt a word is rather said twice than lost.

WHO SPEAKS is told by what is heard of the line outside the mute, and inside it by the voiceprint alone
(`listen`): nothing of that sound is ever learned from, given to the voice model or kept, and none of it
is a listed word's or within KEEP_OFF_S of one. A line with such a word nobody has placed is left alone. Where the print is not sure nobody speaks.

A REMARK STAYS SILENT: there the talk is what VidAngel takes away, and a clean word for each act leaves
it what it is. So does a stretch whose mark names no word, which is a remark nobody wrote down. A row that
says "cleared" has lines made for just that (muteword.py), and those are said."""
import difflib
import re

import cleanword
import spoken
import turns
import voices

LEAST_S = 0.15                  # of a line in the mute, or it is not in it
OFF_BY = 2                      # words the first pass may have more or fewer than the subtitle
APART = 0.35                    # and how far the share of words may be from the share of the time
BESIDE_S = 1.0                  # how far beside its caption a line may begin or end
LIKE = 0.5                      # how alike the letters of what was heard and of the line's end have to be
WIDE_S = 0.5                    # a caption's words may be said this much before or after it is up
KEEP_OFF_S = 0.25               # from a listed word, where the voiceprint listens
FRAME_S = 0.06                  # two mutes this close are one silence
_WORD = re.compile(r"[^\W_][\w'\u2019-]*")


def _remarks(moments):
    """PURE. [(start, end)] frames muted for what is said there, not for one word of it."""
    out = []
    for m in moments or []:
        by = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        if m.get("category") == "language" and m.get("decision") in ("mute", "bleep") and (
                by.get("remark") or by.get("slot") and not str(m.get("text") or "").strip()):
            out.append((int(m["start_frame"]), int(m["end_frame"])))
    return out


def _letters(text):
    """PURE. A word's letters alone, or a text's: "pawn shop" is "pawnshop"."""
    return re.sub(r"[\W_]", "", str(text or "").lower())


def _alike(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def _meet(a, b):
    """PURE. Are these the same word, or is one the other's end? The end is where the film stops."""
    return a == b or _alike(a, b) >= .75 or min(len(a), len(b)) >= 3 and (a.endswith(b) or b.endswith(a))


def _heard_of(text, heard, audible, long):
    """PURE. How many of the words `text`, from the line's outer end inwards, are the film's own: up to
    the last of those `heard` there, [(word, seconds outside the caption's time)]. The whole run is held
    against the line, letter by letter; what was heard first may be another caption's. None where
    it cannot be told. `audible` seconds of the line's `long` are outside the mutes."""
    best = None
    for n in range(1, len(text) + 1) if heard else ():
        if not _meet(text[n - 1], heard[-1][0]):
            continue
        for j in range(len(heard)):
            more = max(w[1] for w in heard[j:])
            like = _alike("".join(text[:n]), "".join(w[0] for w in heard[j:]))
            if abs(n - (len(heard) - j)) > OFF_BY or like < LIKE or abs(
                    n / float(len(text)) - (audible + more) / (long + more)) > APART:
                continue
            if best is None or (like, -j) > best[0]:        # of two the same the one that says more again
                best = ((like, -j), n)
    return best and best[1]


def _others(cues, a, b):
    """PURE. [(start, end, its words)] of the captions near the one from `a` to `b` that are not it."""
    out = []
    for c in cues or []:
        p, q = c["start_cs"] / 100.0, c["end_cs"] / 100.0
        if p < b + 2 * BESIDE_S and q > a - 2 * BESIDE_S and min(b, q) - max(a, p) <= min(b - a, q - p) / 2.0:
            out.append((p, q, set(_letters(w) for w in _WORD.findall(" ".join(spoken.said(c.get("text")))))))
    return out


def _films(text, own, beside, others, audible, long):
    """PURE. _heard_of for what was heard in the caption's `own` time and `beside` it, [[word, start, end,
    seconds outside]], outermost first. What another caption has is not this one's."""
    def anothers(w):
        mid = (w[1] + w[2]) / 2.0
        return any(p - WIDE_S <= mid < q + WIDE_S and any(_meet(x, w[0]) for x in has) for p, q, has in others)
    own = [w for w in own if any(_meet(x, w[0]) for x in text) or not anothers(w)]
    beside = [w for w in beside if not anothers(w)]
    n = _heard_of(text, [(w[0], w[3]) for w in beside + own], audible, long)
    if n is None and not own:
        n = 0 if audible / long <= APART else None
    return n


def _audible(a, b, never):
    """PURE. Seconds of [a, b) outside every mute."""
    return max(0.0, b - a) - sum(max(0.0, min(b, q) - max(a, p)) for p, q in never)


def _parts(line, room, words, rate, never, cues=None):
    """PURE. What of one caption is said in the mute `room`: parts for voices.with_room."""
    a, b = (cleanword._seconds(line[k], rate) for k in ("start_frame", "end_frame"))
    lo, hi = room
    if min(b, hi) - max(a, lo) < LEAST_S:
        return []
    people = turns.people(line["text"])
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
    mine, others, long = [_letters(w) for w in text], _others(cues, a, b), b - a
    first = _films(mine, [[_letters(w), p, q, 0.0] for w, p, q in before],
                   [[_letters(w), p, q, max(0.0, a - p)] for w, p, q in cleanword._heard(words, a - BESIDE_S, a, never)],
                   others, _audible(a, lo, never), long) if a < lo else 0
    # From the other end everything is read backwards, the letters too.
    others = [(p, q, [x[::-1] for x in has]) for p, q, has in others]
    last = _films([w[::-1] for w in mine[::-1]], [[_letters(w)[::-1], p, q, 0.0] for w, p, q in after[::-1]],
                  [[_letters(w)[::-1], p, q, max(0.0, q - b)] for w, p, q in
                   cleanword._heard(words, b, b + BESIDE_S, never)[::-1]],
                  others, _audible(hi, b, never), long) if b > hi else 0
    if first is None or last is None:
        return []
    kept, out = at[first:len(at) - last], []
    for i, (x, y, own, part, alone) in enumerate(turns.of(people, a, b, cues, words)):
        mine = [w for w in kept if w[0] == i]
        if not mine or min(y, hi) - max(x, lo) < LEAST_S:
            continue
        whole = [w for w in at if w[0] == i]
        begin, late = 0 if mine[0] == whole[0] else mine[0][1], mine[-1] != whole[-1]
        out.append({"captions": [], "raw": part[begin:mine[-1][2] if late else len(part)], "said": list(own),
                    "from": max(x, lo), "where": room, "until": hi, "late": late, "alone": alone,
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


def lines(rows, moments, words, rate, never, cues=None):
    """PURE. The lines to say, rows like voices.utterances' with "kind" "long" and no caption. `rows`
    are muteword.cover's, `moments` the edition's, `words` what the first pass heard, `never` the
    seconds of every mute, `cues` the film's captions. `said` is where the film says the line; what is audible of that tells
    whose it is. One with "late" ends where its time does: the film goes on with it."""
    never = [(float(a), float(b)) for a, b in never or []]
    parts = []
    for l, room in _captions(rows, moments, rate, never):
        for p in _parts(l, room, words, rate, never, cues):
            voices.join(parts, p)
    return [dict(u, kind=voices.LONG) for u in voices.with_room(parts, "m")]


def _bases(text, lx):
    """PURE. What the list `lx` calls the listed words in a text."""
    return set(hit[2] for hit in [lx.match(w) for w in [str(text or "")] + str(text or "").split()] if hit)


def _listed(moments, cues, words, rate, lx):
    """PURE. ([(start, end)], [(start, end)]) seconds the voiceprint keeps off: every mute put on a word
    and every listed word, at any level's list; and, of those, the words the first pass heard whose place
    nobody knows. A caption with a listed word is kept off whole unless each of them has its own place: the
    mute that was put on it, or its edges in the sound."""
    put, placed, lost = [], [], []
    for m in moments or []:
        by = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        if m.get("category") == "language" and not by.get("slot"):
            put.append([cleanword._seconds(m[k], rate) for k in ("start_frame", "end_frame")]
                       + [_bases(m.get("text"), lx) if m.get("decision") in ("mute", "bleep") else set()])
    left = list(put)
    for w in words or []:
        base = _bases(w.get("text"), lx)
        if not base:
            continue
        a, b = w["start_cs"] / 100.0, w["end_cs"] / 100.0
        on = [p for p in put if p[0] <= (a + b) / 2.0 < p[1] and p[2] & base]
        if w.get("placed") or on:
            placed.append((a, b, base))
            left = [p for p in left if p not in on]     # the same word, known twice
        else:
            lost.append((a, b))
    placed += [tuple(p) for p in left if p[2]]
    off = [p[:2] for p in put] + [p[:2] for p in placed] + lost
    for c in cues or []:
        a, b = c["start_cs"] / 100.0, c["end_cs"] / 100.0
        there = [p[2] for p in placed if p[0] < b + WIDE_S and p[1] > a - WIDE_S]
        for base in [_bases(w, lx) for w in _WORD.findall(str(c.get("text") or ""))]:
            if base:
                its = [p for p in there if p & base]
                if not its:
                    off.append((a, b))
                    break
                there.remove(its[0])
    return off, lost


def _only_its_listed(own, line, lx):
    """PURE. Is the `line` the caption's `own` words but for its listed ones? Another change means that
    something else in it is not for the level."""
    for op, a0, a1, _b0, _b1 in difflib.SequenceMatcher(None, own, line, autojunk=False).get_opcodes():
        if op != "equal":
            listed = [bool(_bases(w, lx)) for w in own[a0:a1]]
            if not any(listed) or not all(x or w in ("a", "an") for x, w in zip(listed, own[a0:a1])):
                return False
    return True


def listen(rows, moments, cues, words, rate, never, lx):
    """PURE. [[start, end]] seconds inside the long mutes where the voiceprint may listen for who is
    speaking: the captions of `lines`, KEEP_OFF_S away from every word of the list `lx` that a subtitle
    (`cues`) or the first pass (`words`) has. A caption with one whose place is not known is left alone,
    and so is one whose text is not the subtitle's own but for such words: it had to be worded for its
    level, so something else is in it."""
    never = [(float(a), float(b)) for a, b in never or []]
    off, lost = _listed(moments, cues, words, rate, lx)
    own = [(c["start_cs"] / 100.0, c["end_cs"] / 100.0, _plain(" ".join(spoken.said(c.get("text"))))) for c in cues or []]
    out = []
    for l, (lo, hi) in _captions(rows, moments, rate, never):
        a, b = (cleanword._seconds(l[k], rate) for k in ("start_frame", "end_frame"))
        if any(p < b and a < q for p, q in lost) or not any(
                min(b, q) - max(a, p) > (b - a) / 2.0 and _only_its_listed(text, _plain(l["text"]), lx) for p, q, text in own):
            continue
        left = [(max(a, lo), min(b, hi))]
        for p, q in off:
            left = [s for x, y in left for s in ((x, min(y, p - KEEP_OFF_S)), (max(x, q + KEEP_OFF_S), y))]
            left = [s for s in left if s[1] - s[0] >= LEAST_S]
        out += [[round(x, 3), round(y, 3)] for x, y in left]
    return sorted(out)


def _plain(text):
    """PURE. The words of a line alone, to see whether two are the same."""
    return tuple(w.lower().replace("\u2019", "'") for w in _WORD.findall(str(text or "")))
