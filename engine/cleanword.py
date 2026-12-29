"""Which sentence each muted word is said again in, for the voice worker (worker/lib/gapword.py).

The user's rule of 2026-12-28, after a trial in which a clean word in the speaker's own voice stood
where the swear word was: no mute is to be left empty. muteword.cover says what the
clean word is and in which line; this says how much of the film round it is listened to: its whole
line, with every other muted word of it, and the lines beside it where one alone is too little of a
voice to learn (SPEECH_S), or the next line with a muted word where those are too little too. Never
across a mute that nothing is said in: that is silence in the only sound the worker has.

A mute wider than its word has the rest of its line said in it too, by the same way, up to
LONG_MUTE_S. A longer one is several lines, maybe of several people: longmute.py has those.

WHO SPEAKS is never asked here, only where somebody else may begin to: a line break in "line", and
when, in "turns". The worker says nothing in a mute that has taken all of what one person said."""
import hashlib
import json
import re
from fractions import Fraction

import spoken

RATE = 48000
PAD_S = 0.25                    # a subtitle comes up a little after its first word, now and then
ALONE_S = 4.0                   # either side of a word whose line nobody has
SPEECH_S = 4.0                  # of the film round a word, at least, where there is so much
NEAR_S = 1.2                    # a line this close is the same talk
LONGEST_S = 12.0
TOUCH_S = 0.005                 # times are rounded on their way here
LONG_MUTE_S = 4.5


def _seconds(frame, rate):
    return float(Fraction(int(frame)) / Fraction(rate))


def _lines(cues, words, spans):
    """[(a, b, text)] in seconds: what the film says, by the track that says the most in `spans`."""
    track = spoken.pick_track(cues, [(100 * (a - NEAR_S), 100 * (b + NEAR_S)) for a, b in spans])
    rows = [c for c in cues or [] if isinstance(c, dict) and c.get("track") == track] \
        if track is not None else spoken.from_words(words)
    out = []
    for c in rows:
        try:
            a, b = float(c["start_cs"]) / 100.0, float(c["end_cs"]) / 100.0
        except (KeyError, TypeError, ValueError):
            continue
        text = " ".join(" ".join(spoken.said(c.get("text"))).split())
        if b > a and text:                      # a dash by itself is a new speaker too, and `said` drops it
            alone = text[0] != "-" and re.match(r"\s*(<[^>]*>\s*)*[-\u2013]\s*\w", str(c.get("text")))
            out.append((a, b, "- " + text if alone else text))
    return sorted(out)


def _room(lo, hi, never):
    """The longest single mute inside [lo, hi) seconds: a row of two mutes a frame apart has the
    film's own sound between them."""
    inside = [(max(lo, a), min(hi, b)) for a, b in never if a < hi and b > lo]
    return max(inside, key=lambda s: s[1] - s[0]) if inside else (lo, hi)


def _heard(words, a, b, never):
    """PURE. [[text, a, b]] in seconds: what the first pass heard in [a, b) outside every mute. It had
    the whole film to hear it in; beside a mute there may be a third of a second of a line."""
    out = []
    for w in words or []:
        try:
            p, q = [float(t) / 100.0 for t in w.get("exact_cs") or (w["start_cs"], w["end_cs"])]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        text, mid = " ".join(str(w.get("text") or "").split()), (p + q) / 2.0
        if re.search(r"\w", text) and a <= mid < b and not any(lo <= mid < hi for lo, hi in never):
            out.append([text, round(p, 3), round(q, 3)])
    return out


def _taken_up(last, text):
    """PURE. Does who broke off in `last` go on in `text`: "...and", or the last words said once more
    ("I can't..." and "I can't stop")? One word again is as likely an answer ("Can't what?")."""
    if not re.search(r"(\.\.\.|\u2026|--|\u2014)$", last):
        return False
    a, b = [re.findall(r"[\w']+", t.lower()) for t in (last, text)]
    return bool(re.match(r"\.\.\.|\u2026", text)) or any(a[-n:] == b[:n] for n in range(2, min(len(a), len(b)) + 1))


def _turns(said):
    """PURE. [[text, [a, b]]]: the captions `said` [(a, b, text)] in a row, a new one wherever
    somebody else may begin to speak: a caption is one person's, or two people's with a dash each
    (nobody knows when the second begins: None), and goes on in the next one if it has not ended."""
    out = []
    for a, b, text in said:
        two = text.lstrip()[:1] == "-"
        parts = [" ".join(p.split()) for p in (re.split(r"(?:^|\s)-\s*(?=\S)", text) if two else [text])]
        parts = [p for p in parts if p]
        for part in parts:
            if out and not two and (re.search(r"[\w,;:]$", out[-1][0]) or _taken_up(out[-1][0], part)):
                last = out[-1]
                out[-1] = [last[0] + " " + part, [last[1][0], b] if last[1] else None]
            else:
                out.append([part, None if len(parts) > 1 else [round(a, 3), round(b, 3)]])
    return out


def _grown(g, film, never):
    """What is listened to round the mutes of one group: ([(a, b, text)] said there, a, b, the seconds
    of it that are not muted)."""
    mine = [t["at"] for t in g["of"]]
    first, last = min(a for a, _b in mine), max(b for _a, b in mine)
    others = [s for s in never if not any(s[0] < b and s[1] > a for a, b in mine)]
    low = max([0.0] + [q for _p, q in others if q <= first])
    high = min([float("inf")] + [p for p, _q in others if p >= last])
    a, b = g["a"], g["b"]
    said = sorted(set(s for t in g["of"] for s in t["said"]))
    if not said:
        a, b = first - ALONE_S, last + ALONE_S
    beside = [c for c in film if said and low <= c[0] and c[1] <= high]
    while said and b - a - sum(q - p for p, q in mine) < SPEECH_S:
        more = [c for c in beside if (c[1] <= a + .05 and a - c[1] <= NEAR_S and b - c[0] <= LONGEST_S)
                or (c[0] >= b - .05 and c[0] - b <= NEAR_S and c[1] - a <= LONGEST_S)]
        if not more:
            break
        c = min(more, key=lambda c: max(a - c[1], c[0] - b))
        said, a, b = sorted(said + [c]), min(a, c[0]), max(b, c[1])
    return (said, round(max(low, a - PAD_S), 3), round(min(high, b + PAD_S), 3),
            b - a - sum(q - p for p, q in mine))


def one_word(row, seconds):
    """PURE. Is a mute this long covered by its clean word (`sentences`), and not by lines (longmute.py)?"""
    return bool(row.get("word")) and not (row.get("wide") and (seconds > LONG_MUTE_S or not row.get("lines")))


def sentences(rows, cues, words, rate, never):
    """PURE. [{"id", "a", "b", "line", "turns", "heard", "of", "gaps": [{"id", "lo", "hi", "word",
    "start_frame", "end_frame"}]}]. `rows` are muteword.cover's, `never` the seconds of every mute. `a`..`b` is what
    is listened to, `line` what is said there in this edition's words ("" when nobody knows), a line
    break where somebody else may begin to speak and `turns` the seconds of each (_turns), `heard`
    what the first pass heard of it (_heard), `lo`..`hi` the mute in samples. `of` names the
    question: the same one has the same answer."""
    todo = []
    for r in rows or []:
        a, b = _seconds(r["start_frame"], rate), _seconds(r["end_frame"], rate)
        if not one_word(r, b - a):
            continue
        said = [(_seconds(l["start_frame"], rate), _seconds(l["end_frame"], rate),
                 " ".join(l["text"].split())) for l in r.get("lines") or []]
        todo.append({"row": r, "at": _room(a, b, never), "said": said,
                     "a": min([a] + [s[0] for s in said]), "b": max([b] + [s[1] for s in said])})
    todo.sort(key=lambda t: t["at"])
    film = _lines(cues, words, [t["at"] for t in todo]) if todo else []

    groups = []
    for t in todo:
        g = groups[-1] if groups else None
        if g and t["a"] < g["b"] and max(g["b"], t["b"]) - g["a"] <= LONGEST_S:
            g["b"] = max(g["b"], t["b"])
            g["of"].append(t)
        else:
            groups.append({"a": t["a"], "b": t["b"], "of": [t]})
    grown = [_grown(g, film, never) for g in groups]
    n = 0
    while n + 1 < len(groups):
        g, h = groups[n], groups[n + 1]
        between = (max(t["at"][1] for t in g["of"]), min(t["at"][0] for t in h["of"]))
        if min(grown[n][3], grown[n + 1][3]) < SPEECH_S and all(t["said"] for t in g["of"] + h["of"]) \
                and h["a"] - g["b"] <= NEAR_S and max(g["b"], h["b"]) - g["a"] <= LONGEST_S \
                and not any(p < between[1] - TOUCH_S and q > between[0] + TOUCH_S for p, q in never):
            groups[n:n + 2] = [{"a": g["a"], "b": max(g["b"], h["b"]), "of": g["of"] + h["of"]}]
            grown[n:n + 2] = [_grown(groups[n], film, never)]
        else:
            n += 1
    out = []
    for n, (g, (said, a, b, _speech)) in enumerate(zip(groups, grown)):
        turns = _turns(said)
        s = {"a": a, "b": b, "line": "\n".join(t for t, _at in turns), "turns": [at for _t, at in turns],
             "heard": _heard(words, a, b, never), "gaps": []}
        for k, t in enumerate(g["of"]):
            s["gaps"].append({"id": "w%04d.%d" % (n + 1, k + 1), "word": t["row"]["word"],
                              "lo": int(round(t["at"][0] * RATE)), "hi": int(round(t["at"][1] * RATE)),
                              "start_frame": t["row"]["start_frame"], "end_frame": t["row"]["end_frame"]})
        s["of"] = hashlib.sha256(json.dumps([s["a"], s["b"], s["line"], s["heard"], [
            [p["lo"], p["hi"], p["word"]] for p in s["gaps"]]]).encode("utf-8")).hexdigest()[:16]
        s["id"] = "w%04d" % (n + 1)
        out.append(s)
    return out
