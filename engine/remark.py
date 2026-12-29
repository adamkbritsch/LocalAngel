#!/usr/bin/python3
"""Which sentence a tag about a REMARK means.

Under its word headings VidAngel also marks what is SAID, with no word to point at: "Somebody
talks about sex." (slotfit.meaning tells such a tag from a word).
Its time is a six-second slot, so until 2026-12-29 it took any sexual word that stood there, or muted
the slot whole. MEASURED that day on Pulp Fiction and Drive: it took "sex." and left "French fox's
speciality was ..." standing, took "pussy" from the tag that names that word, and four times silenced
eight or fourteen seconds of other talk round one line.

`find` answers with the whole sentence, from the subtitles (or the transcript where there are none).

CENSORSHIP FIRST: a slot is drawn in only to a line that can be SEEN to be sexual (`sexual`). Where
none is, or the tag says that it hides in ordinary words (an innuendo), the slot stays whole: which
line it means is then a guess, and a wrong one leaves the marked one audible. For the same reason
`sexual` is strict: "Let's do it" is in half the scenes of any film and shows nothing.

Everything here is PURE."""
import re

import lexicon
import slotfit
import subtitles

# A tag whose wording says that nothing in the line itself will show it, or that it is not said at all.
_HIDDEN = re.compile(r"innuendo|suggest|flirt|nickname|euphemi|double (?:meaning|entendre)|impl(?:y|ies)|"
                     r"allud|\bsigns?\b|poster|billboard|magazine cover|\breads?\b|written", re.I)
_INSULT = re.compile(r"insult|derogat|crude term|calls? (?:a|an|another)\b", re.I)
_SEXUAL = re.compile(r"sex|prostitut|strip|genital|breast|penis|vagina|masturbat|pleasur|orgasm|arous|nud|"
                     r"naked|porn|virgin|consummat|intercourse|grind|pant(?:y|ies)|underwear|erect|condom|"
                     r"group|hooker|whore|affair|sleep(?:s|ing)? with|implants|testic|crotch|butt", re.I)

# The strongest word as a VERB, done to somebody. As a curse it is in every other line.
_WHOM = r"(?:him|her|me|us|them|'em|each other|(?:my|your|his|their|our|a|some|one|two|every|any)\s+(?!break\b)\w+)"
_DONE = re.compile(r"\bfuck(?:s|ed|ing|in'?)?\s+%s\b(?!\s+(?:up|over|off|with|around)\b)" % _WHOM, re.I)
_DOING = re.compile(r"\b(?:to|be|been|being|get|gets|getting|got|wanna|gonna|let's|we|they|you|i|he|she|and|just)"
                    r"\s+fuck(?:ed|ing)?(?=\s*(?:[.?!,]|$|(?:like|by|for|every|all|again|tonight|today|"
                    r"together)\b))", re.I)
_PART = re.compile(r"\b(?:my|your|his|their|our|\w+'s|big|hard|small|little|suck\w*|lick\w*|touch\w*)"
                   r"\s+(?:\w+\s+)?(?:dick|cock|prick)s?\b", re.I)
# Said with no word of the list, and never about anything else: "slept with her", not "with her dog".
_STOPS = r"(?=\s*(?:[.?!,\u2026-]|$|(?:again|tonight|yet|once|twice|before|last|all|to|and|or|when|because)\b))"
_ACT = re.compile(r"\b(?:eat|eats|ate|eaten|eating)\s+(?:(?:my|your|his|her|their|some|that)\s+)?ass\b|"
                  r"\bfingers?\s+(?:in|up)\s+(?:my|your|his|her|their)\s+ass\b|"
                  r"\b(?:i|you|he|she|we|they)\s+(?:comes?|came)\s+so\s+hard\b(?!\s+(?:to|at|for|on|we|that)\b)|"
                  r"\bsloppy\s+top\b|\bdoggy[- ]style\b|\bvirginity\b|\bvirgin\b" + _STOPS + r"|"
                  r"\b(?:have|has|had|having)\s+an\s+affair\b|"
                  r"\b(?:give|gives|giving|gave|get|gets|getting|got)\s+(?:(?:me|you|him|her|them)\s+)?"
                  r"(?:(?:good|great|some)\s+)?head\b" + _STOPS + r"|"
                  r"\b(?:sleep|sleeps|slept|sleeping)\s+with\s+(?:me|you|him|her|us|them|some(?:body|one)|any(?:body|one))\b"
                  + _STOPS + r"|\bma(?:k(?:e|es|ing)|de)\s+love\b" + _STOPS, re.I)
_NAMED = re.compile(r"\bthe f[- ]word\b", re.I)
_INSULTS = ("dick", "prick", "cock")        # listed as sexual, and mostly just names for a man
# Each of them says a line of their own, and one may be of ordinary words.
_EACH_SAYS = re.compile(r"^\s*(?:an?\s+\w+\s+and\s+(?:an?\s+)?\w+|two|three|four|several|some|people|men|women)\b"
                        r".*\bmake\b.*\b(?:comments|remarks|jokes)\b", re.I)

_ENDS = re.compile(r"(?:[.!?\u2026]|--|\u2014)[\"'\u201d\u2019)\]]*\s*$")
GOES_ON_CS = 150                # a sentence's next caption comes this soon
# Slack either side of a caption's own time, and of a word that was heard (its end is a guess).
BEFORE_CS, AFTER_CS, AFTER_WORD_CS = 30, 30, 40
HEARD_CS = 15                   # the least of it, where another line stands right beside
NEAR_CS = 150                   # how far from its caption a line's first or last word is looked for


def can_be_seen(description, family):
    """PURE and TOTAL. Can the line this remark means be told by its words?"""
    return isinstance(description, str) and "sexual" in (family or ()) \
        and _SEXUAL.search(description) is not None and _HIDDEN.search(description) is None


def _the_act(text):
    for m in _DONE.finditer(text):
        before, after = text[:m.start()], text[m.end():]
        if re.search(r"\b(?:the|a)\s*$", before, re.I):
            continue                    # "What the ... his problem is"
        if re.search(r"[\w']\s*$", before) or re.match(r"[^.!]*\?", after):
            return True                 # not an exclamation: somebody did, or is asked about it
    return _DOING.search(text) is not None


def sexual(text, lx, insult=False):
    """PURE and TOTAL. Can this line be SEEN to be sexual, by its words alone? `insult`: names for
    a man or a woman count too."""
    import lineword
    text = subtitles.clean(str(text or "")).replace("\u2019", "'")
    said = re.findall(r"[\w'-]+", text)
    for w in said:
        hit = lx.match_any(w)
        if hit and hit[0] == "sexual" and (insult or hit[2] not in _INSULTS):
            return True
    if slotfit.marked_phrases(said, ("sexual",)) or _PART.search(text) or _NAMED.search(text) \
            or _ACT.search(text) or _the_act(text):
        return True
    # And whatever a caption would not say as it stands. Slurs and words broken off are reworded
    # for what they are.
    slurs = slotfit.marked_phrases(said, ("slur",))
    rest = " ".join(w for i, w in enumerate(said) if not any(a <= i <= b for a, b in slurs))
    if slurs or lineword._BROKEN_OFF.search(text):
        text = lineword._BROKEN_OFF.sub(" ", rest if slurs else text)
    return bool(lineword.word_turn(text, set(), lineword.PLAIN)[1] & {"reworded", "sexual"})


def lines(cues):
    """PURE and TOTAL. What is said, a sentence a line: [{text, start_cs, end_cs, track}], each track
    by itself. A sentence that goes on in the next caption is one line."""
    out, open_ = [], {}
    rows = []
    for c in cues or []:
        try:
            a, b, text = float(c["start_cs"]), float(c["end_cs"]), subtitles.clean(str(c.get("text") or ""))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if re.search(r"\w", text):
            rows.append((a, b, " ".join(text.split()), c.get("track")))
    for a, b, text, track in sorted(rows, key=lambda r: r[:2]):
        last = open_.get(track)
        if last is not None and a - last["end_cs"] <= GOES_ON_CS and not _ENDS.search(last["text"]):
            last["text"] += " " + text
            last["end_cs"] = max(last["end_cs"], b)
            continue
        open_[track] = {"text": text, "start_cs": a, "end_cs": b, "track": track}
        out.append(open_[track])
    return out


def _edges(line, words, rows=()):
    """PURE. (start_cs, end_cs) of a line in the sound: its caption's own and a little slack, up to
    the captions beside it (`rows`), moved to its first and last word where those were HEARD. A caption
    is early or late by up to a second."""
    said = [n for n in (lexicon.normalize(w) for w in line["text"].split()) if n]
    a, b = line["start_cs"], line["end_cs"]
    near = [w for w in words or [] if a - NEAR_CS <= float(w["start_cs"]) <= b + NEAR_CS]
    heard = [lexicon.normalize(w.get("text")) for w in near]
    first = [w for i, w in enumerate(near) if heard[i] == said[0]
             and (len(said) == 1 or said[1] in heard[i + 1:i + 3])] if said else []
    last = [w for i, w in enumerate(near) if heard[i] == said[-1]
            and (len(said) == 1 or said[-2] in heard[max(0, i - 2):i])] if said else []
    beside = [r for r in rows if r is not line and r["track"] == line["track"]]
    lo = max([r["end_cs"] for r in beside if r["end_cs"] <= a] or [0.0])
    hi = min([r["start_cs"] for r in beside if r["start_cs"] >= b] or [float("inf")])
    start, end = max(lo, a - BEFORE_CS), min(hi, b + AFTER_CS)
    if first:
        said_from = float(first[0]["start_cs"])
        start = min(start, max(said_from - BEFORE_CS, min(lo, said_from - HEARD_CS)))
    if last:
        said_to = float(last[-1]["end_cs"])
        end = min(said_to + AFTER_WORD_CS, max(hi, said_to + HEARD_CS))
    return max(0.0, start), max(end, start + 1.0)


def find(row, cues, words, lx):
    """PURE. {"start_cs", "end_cs", "lines"} of what a remark's tag (a row of slotfit.assign) means,
    or None when no line shows it. Each END of the tag is a slot of its own (`ends`): it is drawn in
    to a sexual line standing in that slot, and is left as wide as it was without one."""
    if not can_be_seen(row.get("remark"), row.get("family")):
        return None
    insult = _INSULT.search(row["remark"]) is not None
    lo, hi = (x * 100.0 for x in row["window"])

    def shown(rows):
        near = [l for l in rows if l["start_cs"] < hi and l["end_cs"] > lo]
        return near, [l for l in near if sexual(l["text"], lx, insult)]
    rows = lines(cues)
    near, hits = shown(rows)
    if not near:
        import spoken
        rows = lines(spoken.from_words(words))
        near, hits = shown(rows)
    if _EACH_SAYS.search(row["remark"]) and all(sum(l["track"] == t for l in hits) < 2
                                                for t in set(l["track"] for l in hits)):
        return None
    ends = [[l for l in hits if l["start_cs"] < b * 100.0 and l["end_cs"] > a * 100.0]
            for a, b in row["ends"]]
    if not all(ends) and not (row.get("stretch") and any(ends)):
        return None
    start = min(_edges(l, words, rows)[0] for l in ends[0]) if ends[0] else lo
    end = max(_edges(l, words, rows)[1] for l in ends[-1]) if ends[-1] else hi
    return {"start_cs": start, "end_cs": end, "lines": [l["text"] for l in hits]}
