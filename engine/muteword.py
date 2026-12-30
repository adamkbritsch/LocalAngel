#!/usr/bin/python3
"""What is said in each muted word's place, for the generated voices: the clean word alone, and the
whole line with it.

The user, 2026-12-28: "I want every mute covered with an audio thing". That is every muted word of an
edition, with the picture showing or not. A mute is covered by the first of these that can be made
(docs/NEW-AUDIO.md): the clean word in the voice of who said it, the whole line said again, the
film's own background. This module answers the first two in words; what can be said well enough is
voices.py's to find out.

    muteword.cover(moments, cues, words, rate, lx, tier, quiet) -> ([row], info)

one row for every stretch the edition mutes for what is said, in film order. Mutes that overlap or
touch are one stretch, so no word is said twice:

    {"ids": the moments' ids, "start_frame", "end_frame",
     "word":  what is said in the place of the muted word, or None where nobody knows the word, it
              stands in no list, or a wide stretch has its words in more than one caption,
     "wide":  the stretch is far longer than its words, so their place in it is not known and the
              talk round them is silent too: only `lines` covers it,
     "lines": [{"id", "start_frame", "end_frame", "text"}], the captions the word is in (every
              caption over a wide stretch), each worded whole for the level, on its own frames, which
              can begin before the stretch and end after it,
     "from":  "subtitles", "transcript" or None: where the word or the line was read,
     "why":   where there is neither word nor line, what is missing}

`word` changes nothing but muted words, because the rest of the line is the film's own sound. Where
several muted words are in one stretch, it is all that is said from the first to the last of them.
`lines` may change more (lineword.fit: a sexual line is worded for the level, or left out). They are
the film's subtitles; the transcript mishears, so it gives lines only to a film that has none.

THE SAME LINE HAS THE SAME WORDS EVERY TIME, in a caption, a voice and here: what they are comes from
the line and the level alone (lineword.seed), so a take that was good stays good when another filter
is switched.

WHERE VIDANGEL TAKES A STRETCH FOR WHAT IS SAID IN IT (a remark, or a mark that names no word: 25
stretches of Pulp Fiction) only what cleartalk.py leaves of its lines is said again, and the row says
"cleared": True. A line that is left out is simply not among its `lines`.

THE WORD THAT WAS MUTED IS NEVER IN THE ANSWER. PURE."""
import difflib
import re

import captions
import cleartalk
import lineword
import sillyword
import spoken
import timing

OPEN, CLOSE, BEGIN, END = sillyword.OPEN, sillyword.CLOSE, sillyword.BEGIN, sillyword.END
# A mute longer than this for its words holds talk that is not them. A word is said in 0.3 to 0.9 s
# and is muted with a margin; MEASURED on Pulp Fiction and Drive 2026-12-29: those found in the sound
# are at most 1.5 s for one word, and the next are the widened ones, from 1.8 s.
WIDE_FIRST_S = 1.7
WIDE_NEXT_S = 0.8
SLACK_CS = spoken.SLACK_CS
_NEW = re.compile("(%s+)([^%s]*)%s|%s([^%s]*)%s" % (BEGIN, END, END, OPEN, CLOSE, CLOSE))
_TRIM = " \t\n.,!?;:\u2026\u2014\"\u201c\u201d-"


def _cs(frame, rate):
    t = timing.frames_to_seconds(int(frame), rate)
    return None if t is None else float(t) * 100.0


def _bases(text, lx):
    """PURE. [set] the listed words of a phrase in order, each as the forms it may be known by."""
    out = []
    for w in spoken._WORDISH.findall(str(text or "")):
        forms = spoken._tokens(w)
        for f in list(forms):
            hit = lx.match_any(f) if lx is not None else None
            if hit:
                forms.add(hit[2])
        out.append(forms)
    return out


def _lines_of(cues, moments, rate, lx, spans):
    """PURE. The captions within SLACK_CS of any of `spans` (cs), as lineword.fit takes them, each
    with its time and what its muted words are."""
    over = spoken.hush(moments, rate, lx)
    out = []
    for c in cues:
        try:
            a = float(c.get("start_cs"))
            b = float(c.get("end_cs") if c.get("end_cs") is not None else a + 300)
        except (AttributeError, TypeError, ValueError):
            continue
        if b <= a or not any(a < hi + SLACK_CS and b > lo - SLACK_CS for lo, hi in spans):
            continue
        fa, fb = timing.seconds_to_frames(a / 100.0, rate), timing.seconds_to_frames(b / 100.0, rate)
        if fa is None or fb is None or int(fb) <= int(fa):
            continue
        muted = []
        shown = spoken.said(c.get("text"), over(a, b)[0], muted)
        if shown:
            out.append({"start_frame": int(fa), "end_frame": int(fb), "text": "\n".join(shown),
                        "muted": muted, "a": a, "b": b})
    out.sort(key=lambda r: (r["a"], r["b"]))
    return out


def _moved(**settings):
    """What lineword is told of the settings: nothing where the level's own holds."""
    return dict((k, v) for k, v in settings.items() if v is not None)


def _places(row, moments, tier, lx, moved):
    """PURE. (the row's text with clean words in, [{"forms", "at", "lo", "hi", "new"}]): each muted
    word in order: what it may be known by, about when it is said (cs), and where its clean word
    stands in the text ("new" is False where no list has one)."""
    text = lineword.slots(row, moments, tier, **moved)
    words = [w for x in row["muted"] for w in str(x or "").split()]
    plain, places, at, i = "", [], 0, 0
    for m in _NEW.finditer(text):
        plain += text[at:m.start()]
        at = m.end()
        known = m.group(1) is not None
        n = len(m.group(1)) if known else max(1, len(m.group(3).split()))
        lo = len(plain)
        # What no list knows is not put into the answer.
        plain += m.group(2) if known else lineword.MASK
        for w in words[i:i + n]:
            places.append({"forms": set().union(*(_bases(w, lx) or [set()])), "lo": lo,
                           "hi": len(plain), "new": known, "used": False})
        i += n
    plain += text[at:]
    for p in places:
        p["at"] = row["a"] + (row["b"] - row["a"]) * (p["lo"] + p["hi"]) / 2.0 / max(1, len(plain))
    return plain, places


def _find(want, rows, lo, hi):
    """PURE. [(row, place)], in the order they are said, for as many of the muted words `want`
    ([set]) as the captions round [lo, hi) cs have. A caption's word is given to one stretch only."""
    near = [(r, p) for r in rows if r["a"] < hi + SLACK_CS and r["b"] > lo - SLACK_CS
            for p in r["places"] if not p["used"]]
    mid, best = (lo + hi) / 2.0, None
    for i, (_r, p) in enumerate(near):
        first = next((n for n, w in enumerate(want) if w & p["forms"]), None)
        if first is None:
            continue
        got = set([i])
        for w in want[:first] + want[first + 1:]:
            others = [j for j in range(len(near)) if j not in got and near[j][1]["forms"] & w]
            if others:
                got.add(min(others, key=lambda j: (abs(j - i), j)))
        span = max(got) - min(got)
        off = abs(sum(near[j][1]["at"] for j in got) / len(got) - mid)
        if best is None or (len(got), -span, -off) > best[0]:
            best = ((len(got), -span, -off), got)
    return [near[j] for j in sorted(best[1])] if best else []


_IT = frozenset(("goddamnit", "goddammit", "goddamit", "dammit", "damnit"))


def _between(got, asked=frozenset()):
    """PURE. What is said from the first to the last of the places found, or None where one of
    them has no clean word. `asked`: the forms of the words that were looked for."""
    if not got or not all(p["new"] for _r, p in got):
        return None
    out = []
    for r in sorted(set(id(r) for r, _p in got), key=[id(r) for r, _p in got].index):
        row = next(x for x, _p in got if id(x) == r)
        its = [p for x, p in got if id(x) == r]
        first, last = min(p["lo"] for p in its), max(p["hi"] for p in its)
        # "goddamnit" is heard as one word and written as two.
        if row["plain"][last:last + 3].lower() == " it" and _IT & asked:
            last += 3
        if len(set(id(x) for x, _p in got)) > 1:        # said on into the next caption
            last = len(row["plain"]) if row is got[0][0] else last
            first = 0 if row is not got[0][0] else first
        out.append(row["plain"][first:last])
    said = " ".join(" ".join(out).replace(" \u2026", " ").split()).strip(_TRIM)
    return None if not said or lineword.MASK in said else said


def _alone(text, tier, moved):
    """PURE. The clean words for a muted phrase nobody has the line of."""
    row = {"start_frame": 0, "end_frame": 1, "text": lineword.MASK, "muted": [str(text)]}
    new = lineword.slots(row, [], tier, **moved)
    return None if OPEN in new else sillyword.bare(new).strip(_TRIM) or None


def _as_read(text, rows, lo, hi):
    """PURE. What the caption nearest [lo, hi) cs that has the phrase `text` says in its place ("your navel" is "you" in one
    line and "stomach" in another). "" where that is nothing, too much for the time of the phrase, or not to be told from the
    words round it: then the line is said whole. None: no caption here has the phrase."""
    flat = lambda t: [re.sub(r"[^a-z0-9']", "", w.lower().replace("\u2019", "'")).strip("'") for w in str(t or "").split()]   # noqa: E731
    want, best = [w for w in flat(text) if w], None
    for r in rows:
        if r["whole"] is None or not want or not (r["a"] < hi + SLACK_CS and r["b"] > lo - SLACK_CS):
            continue
        film = lineword._mark(r["text"], r["muted"]).replace(OPEN, "").replace(CLOSE, "")
        old, new = flat(film), str(r["whole"]["text"]).split()
        for i in range(len(old) - len(want) + 1):
            if old[i:i + len(want)] == want:
                at = r["a"] + (r["b"] - r["a"]) * (i + len(want) / 2.0) / len(old)
                if best is None or abs(at - (lo + hi) / 2.0) < best[0]:
                    best = (abs(at - (lo + hi) / 2.0), i, i + len(want), old, new)
    if best is None:
        return None
    _off, first, last, old, new = best
    said = []
    for what, a, b, c, d in difflib.SequenceMatcher(None, old, flat(" ".join(new)), False).get_opcodes():
        if b <= first or a >= last:
            continue
        if what != "equal" and (a < first or b > last):
            return ""
        said += new[c:d] if what != "equal" else new[c + max(0, first - a):d - max(0, b - last)]
    fits = 0 < len(said) <= last - first + 1
    said = " ".join(said).strip(_TRIM)
    return said if fits and lineword.MASK not in said else ""


def _another_way(ms):
    """PURE. The phrase that the subtitle says another way (lineword.unsaid) and that is all of this stretch, or None: beside a
    mute of another word, or of the same ones, that one says what is looked for. "nipples" inside "your nipples" does not:
    its word was said and the "your" was gone."""
    split = lambda m: [w for w in re.sub(r"[^a-z0-9' ]", " ", _words_of(m).lower().replace("\u2019", "'")).split()]   # noqa: E731
    text = " ".join(_words_of(m) for m in ms if m.get("unsaid"))
    more, rest = [w for m in ms if m.get("unsaid") for w in split(m)], [m for m in ms if not m.get("unsaid")]
    if rest and (any(_va(m, "slot") or _va(m, "sound_only") or not split(m) for m in rest)
                 or not set(w for m in rest for w in split(m)) < set(more)):
        return None
    return text or None


def _pairs(quiet):
    """PURE. [(lo, hi)] of spoken.where_silent's rows, or of such pairs. Anything else is an error:
    read as "no mutes here", it would leave a whole film without a voice and say nothing."""
    out = []
    for q in quiet or ():
        try:
            lo, hi = (q["start_frame"], q["end_frame"]) if isinstance(q, dict) else q
            out.append((int(lo), int(hi)))
        except (KeyError, TypeError, ValueError):
            raise ValueError("not a silent stretch: %r" % (q,))
    return out


def _stretches(moments, quiet):
    """PURE. ([(lo, hi, [moment])], n): frames the edition mutes for what is said, those that
    overlap or touch as one, and how many mutes are inside `quiet` ([(lo, hi)])."""
    todo, inside = [], 0
    for m in moments or []:
        try:
            lo, hi = int(m["start_frame"]), int(m["end_frame"])
            muted = m.get("category") == "language" and m.get("decision") in ("mute", "bleep") and hi > lo
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if muted and any(a <= lo and hi <= b for a, b in quiet):
            inside += 1
        elif muted:
            todo.append((lo, hi, m))
    out = []
    for lo, hi, m in sorted(todo, key=lambda t: t[:2]):
        if out and lo <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], hi), out[-1][2] + [m])
        else:
            out.append((lo, hi, [m]))
    return out, inside


def _va(m, key):
    return bool(isinstance(m.get("vidangel"), dict) and m["vidangel"].get(key))


def _words_of(m):
    return str(m.get("text") or "")


def _unsaid(m):
    """PURE. Is this mute there for what is SAID, a remark or a mark that names no word? Then only lines
    made for that (cleartalk.py) are said in it, and its row says "cleared"."""
    return lineword.nameless(m) or lineword.said_tag(m)


def cover(moments, cues, words, rate, lx, tier, quiet=(), silly=None, wording=None, mutes=None):
    """PURE. ([row], info), as this module's docstring says. `moments` carry the edition's own
    decisions, `cues` and `words` are what spoken.load gives, `lx` the word list. A mute wholly
    inside one of `quiet` (what spoken.where_silent answers, or [(lo, hi)]: frames that are black
    with the sound off) is not answered: the lines there are pass2.spoken_for's. `info` counts the
    "stretches", those with a "word" that fits, those only a "line" can cover, those with "none",
    and the mutes left to a "black" screen. A `quiet` of another shape is a ValueError.
    `silly`: does a silly word stand in a muted one's place, or a plain one (plan.silly)? `wording`: the level that
    says how plainly a line tells what happened (plan.wording). `mutes`: the kinds of words this edition mutes any of
    (describe.words_muted), so that none stands for another. None is the level's own."""
    info, moved = {"stretches": 0, "word": 0, "line": 0, "none": 0}, _moved(
        silly=silly, wording=wording, mutes=mutes)
    fps = captions._fps(rate)
    todo, info["black"] = _stretches(moments, _pairs(quiet))
    spans = [(_cs(lo, rate), _cs(hi, rate)) for lo, hi, _ms in todo]
    if not todo or any(a is None or b is None for a, b in spans):
        return [], info

    def read(rows, name):
        """Every line of one source: its clean words, and as lineword words it whole. A line of
        the transcript ends where the talk pauses, which is not the end of a sentence."""
        for i, r in enumerate(rows):
            r["id"] = "%s%04d" % (name, i + 1)
            r["plain"], r["places"] = _places(
                r if name == "sub" else dict(r, text=r["text"] + " \u2026"), moments, tier, lx, moved)
        whole, _n = lineword.fit([dict(((k, r[k]) for k in (
            "id", "start_frame", "end_frame", "text", "muted")), under=any(
                p < r["b"] and q > r["a"] for p, q in unsaid), names=names) for r in rows],
            moments, rate, tier, heard=True, **moved)
        whole = dict((w["id"], w) for w in whole)
        for r in rows:
            r["whole"] = whole.get(r["id"])
        return rows

    unsaid = [(_cs(int(m["start_frame"]), rate), _cs(int(m["end_frame"]), rate)) for _a, _b, ms in todo for m in ms if _unsaid(m)]
    track = spoken.pick_track(cues, spans)
    names = cleartalk.names_in(c.get("text") for c in cues or [] if isinstance(c, dict) and c.get("track") == track)
    subs = read(_lines_of([c for c in cues or [] if isinstance(c, dict) and c.get("track") == track],
                          moments, rate, lx, spans), "sub") if track is not None else []
    heard = read(_lines_of(spoken.from_words(words), moments, rate, lx, spans), "asr")

    out = []
    for (lo, hi, ms), (a, b) in zip(todo, spans):
        # Only the last listening heard a word here, and both the first hearing and the subtitles have another: the mute is
        # right, a clean word in it would be a guess. The film's own background, and nothing said.
        if ms and all((m.get("last_listen") or {}).get("doubtful") for m in ms):
            info["stretches"] += 1
            info["none"] += 1
            out.append({"ids": [m.get("id") for m in ms], "start_frame": lo, "end_frame": hi, "word": None, "wide": False,
                        "lines": [], "from": None, "why": "only the last listening heard a word here"})
            continue
        # VidAngel's name for one word it does not say which ("christ / jesus") is one word.
        names = []
        for m in ms:
            if m.get("unsaid") and not all(x.get("unsaid") for x in ms):
                continue                # the mute beside it says what is looked for
            text = _words_of(m)
            names += [set().union(*_bases(text, lx))] if " / " in text else _bases(text, lx)
        wide = not names or any(_va(m, "slot") or _va(m, "sound_only")
                                or not re.search(r"\w", _words_of(m)) for m in ms)
        got, source, why, own = [], None, "", _another_way(ms)
        for rows, name in ((subs, "subtitles"), (heard, "transcript")):
            got = _find(names, rows, a, b) if names and not own else []
            if got:
                source = name
                break
        for _r, p in got:
            p["used"] = True
        wide = wide or (fps > 0 and (hi - lo) / fps
                        > WIDE_FIRST_S + WIDE_NEXT_S * (max(1, len(got)) - 1))
        word = _between(got, set().union(*names)) if got else None
        if names and not got and not any(" / " in _words_of(m) for m in ms):
            text = own or " ".join(_words_of(m) for m in ms)
            # What the subtitle says another way: the voice says what is read there.
            word = next((w for w in (_as_read(text, rows, a, b) for rows in (subs, heard)) if w is not None), None) if own else None
            word = _alone(text, tier, moved) if word is None else word or None
        lines = subs or heard
        holds = [r for i, (r, _p) in enumerate(got)
                 if any(r is x for x in lines) and all(r is not x for x, _q in got[:i])]
        under = [r for r in lines if r["a"] < b and r["b"] > a]
        if word is None and not wide and any(m.get("unsaid") for m in ms):
            holds = under               # "in my ..." has no word of its own (lineword.unsaid): the line, as it is read
        if wide and word and not under and not any(_va(m, "slot") for m in ms):
            wide = False                # nothing is said here but the word
        if wide:
            word = word if len(holds) < 2 else None
            under += [r for r in holds if all(r is not x for x in under)]
        else:
            under = holds
        said = [dict((k, r["whole"][k]) for k in ("id", "start_frame", "end_frame", "text"))
                for r in sorted(under, key=lambda r: (r["a"], r["b"])) if r["whole"] is not None
                and lineword.MASK not in r["whole"]["text"]]
        if not said and (wide or word is None) and not why:
            why = ("the subtitles have nobody speaking here" if not under else
                   "what is said here is left out at this level"
                   if all(r["whole"] is None for r in under) else
                   "a word here is in no list of clean words")
        if said and wide:
            source = "subtitles" if subs else "transcript"
        info["stretches"] += 1
        info["word" if word and not wide else "line" if said else "none"] += 1
        out.append({"ids": [m.get("id") for m in ms], "start_frame": lo, "end_frame": hi,
                    "word": word, "wide": bool(wide), "lines": said, "from": source, "why": why})
        if any(_unsaid(m) for m in ms):
            out[-1]["cleared"] = True
    return out, info
