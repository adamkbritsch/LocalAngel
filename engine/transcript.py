"""The whole transcript at review time, so innuendo can be muted by whoever is reviewing.

User-dictated 2026-10-06: "the 'user' at the review step should also see the entire transcribed text
of the movie to manually remove innuendos (sexual, etc), if the user is AI it should have the right
information to be able to intelligently remove these". The lexicon only ever flags WORDS, and
innuendo is not a word: "she's got a great pair of headlights" contains nothing a word list could
catch, while the line it sits in is unmistakable to anyone reading it in context. So the reviewer —
Adam in the app, or an AI through the adjudication tools — reads the dialogue as dialogue, selects a
run of words, and that run becomes ONE language moment decided `mute`, with the reason recorded.

The words come from the scan's own transcript.json through the same steps the language moments
were built with (hallucinated loops dropped, sub-word tokens merged), so a word index here is the
word the lexicon saw. Muting a phrase covers it from the first word's padded start to the last
word's padded end, gaps included: muting an innuendo word by word would leave the pauses between
them audible, and a line with holes in it is still the line.
"""

import json
import os

import asr

SCRATCH = os.path.expanduser("~/expurgate-scratch")
LINE_GAP_CS = 80          # a pause this long starts a new line
LINE_MAX_WORDS = 40       # and no line runs longer than this, so a monologue stays readable
MUTED = ("mute", "bleep", "skip")
INNUENDO_LABEL = "innuendo"
SOURCES = ("me", "ai")


def work_dir_for(sm, scratch=None):
    """Where the scan that produced this map kept its files (runners._film_dir's rule).

    `scratch` defaults to the module's SCRATCH read AT CALL TIME, so a test that redirects it really
    does keep every read out of the live scratch directory."""
    stem = os.path.splitext(os.path.basename(sm.get("source_name") or ""))[0]
    return os.path.join(scratch or SCRATCH, "pass1", stem or "film")


def load_words(work_dir):
    """(words, reason). None when there is no usable transcript.

    The scan's FINAL words first (words.json: loop copies dropped, looped stretches heard again — see
    asr.repair_loops), so the innuendo read covers the dialogue the raw transcript lost; the raw
    transcript only for a film scanned before that file existed."""
    final = os.path.join(work_dir, "words.json")
    if os.path.exists(final):
        try:
            with open(final) as f:
                words = json.load(f)
            if isinstance(words, list) and words:
                return words, "%d word(s)" % len(words)
        except (OSError, ValueError):
            pass
    path = os.path.join(work_dir, "transcript.json")
    if not os.path.exists(path):
        return None, "no transcript at %s" % path
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable transcript: %s" % e
    # A film scanned before words.json existed keeps the loop rule it was scanned with, so the word
    # indices its innuendo mutes stored still name the same words (asr.legacy_words_from_doc).
    words, _dropped = asr.legacy_words_from_doc(doc)
    if not words:
        return None, "the transcript carries no timed words"
    return words, "%d word(s)" % len(words)


def lines(words, gap_cs=LINE_GAP_CS, max_words=LINE_MAX_WORDS):
    """PURE. Words grouped into readable lines: a new line after a pause, after sentence-ending
    punctuation, or when a line gets long. Each is {first, last, start_cs, end_cs, text}."""
    out, cur = [], None
    for i, w in enumerate(words or []):
        if cur is not None:
            prev = words[i - 1]
            ends = (prev.get("text") or "").rstrip().endswith((".", "?", "!"))
            gap = float(w["start_cs"]) - float(prev["end_cs"])
            if gap > gap_cs or ends or (i - cur["first"]) >= max_words:
                out.append(cur)
                cur = None
        if cur is None:
            cur = {"first": i, "last": i, "start_cs": float(w["start_cs"]),
                   "end_cs": float(w["end_cs"]), "text": w["text"]}
        else:
            cur["last"] = i
            cur["end_cs"] = max(cur["end_cs"], float(w["end_cs"]))
            cur["text"] += " " + w["text"]
    if cur is not None:
        out.append(cur)
    return out


def phrase_frames(words, first, last, rate):
    """PURE. (start_frame, end_frame) covering words first..last, padded like a single-word mute at
    each end, or None for an empty or inverted range."""
    if first is None or last is None or first < 0 or last >= len(words) or last < first:
        return None
    lo, _ = asr.mute_span_cs(words[first])
    hi = max(asr.mute_span_cs(words[j])[1] for j in range(first, last + 1))
    fr = asr.spans_to_frames([(lo, hi)], rate)
    if not fr:
        return None
    a, b = fr[0]
    return int(a), int(max(b, a + 1))


def word_marks(sm, words, rate):
    """PURE. {word index: {"moment", "label", "decision"}} for every word inside a language moment —
    so the transcript shows what the lexicon flagged, what is already muted, and what was waved
    through, and a reviewer reading for innuendo does not re-mute what is already handled."""
    # BY THE WORD'S MIDPOINT, not its padded span. A mute is padded 80 ms before and 120 ms after,
    # so comparing padded spans marked the neighbours of every flagged word as flagged too — "with a
    # little sex" all underlined for one word (caught on Mad Men 2026-10-06), which would send a
    # reviewer hunting for a problem in three innocent words.
    import timing
    r = timing.parse_rate(rate)
    fps = float(r) if r else 24.0
    mids = [((float(w["start_cs"]) + min(float(w["end_cs"]), float(w["start_cs"]) + asr.MAX_WORD_CS))
             / 200.0) * fps for w in words or []]
    # And by what the moment SAYS it covers, when it says: a hand or AI mute carries its exact word
    # range, and a lexicon moment carries the flagged text — so only the words that match it are
    # marked, not a short word whose midpoint happens to sit inside the padding.
    def _norm(t):
        return "".join(ch for ch in (t or "").lower() if ch.isalnum())

    out = {}
    for m in sm.get("moments") or []:
        if m.get("category") != "language":
            continue
        a, b = int(m.get("start_frame") or 0), int(m.get("end_frame") or 0)
        rng = m.get("words")
        said = {_norm(x) for x in (m.get("text") or "").split()} - {""}
        for i, mid in enumerate(mids):
            if rng and len(rng) == 2:
                hit = int(rng[0]) <= i <= int(rng[1])
            else:
                hit = a <= mid < b and (not said or _norm(words[i]["text"]) in said)
            if hit:
                prev = out.get(i)
                # A word under two moments shows the one that DOES something to it.
                if prev and prev["decision"] in MUTED and m.get("decision") not in MUTED:
                    continue
                out[i] = {"moment": m.get("id"), "label": m.get("label"),
                          "decision": m.get("decision") or "pending"}
    return out


def view(sm, words):
    """PURE. Everything a reviewer needs to read the film's dialogue and act on it."""
    rate = (sm.get("media") or {}).get("rate")
    return {"fingerprint": sm.get("fingerprint"), "source_name": sm.get("source_name"),
            "tier": sm.get("tier") or "PG", "rate": rate,
            "words": [{"t": w["text"], "s": round(float(w["start_cs"]), 1),
                       "e": round(float(w["end_cs"]), 1)} for w in words],
            "lines": lines(words),
            "marks": {str(k): v for k, v in word_marks(sm, words, rate).items()}}


def innuendo_moment(sm, words, first, last, reason, source, confidence=None):
    """(moment or None, reason). The language moment a muted phrase becomes: label `innuendo`,
    decided `mute` by `source` ("me" in the app, "ai" through the adjudication tools), the words
    and the stated reason kept on it so the call can be audited and undone."""
    if source not in SOURCES:
        return None, "source must be one of %s" % (SOURCES,)
    if not (reason or "").strip():
        return None, "a reason is required — it is how a mute nobody remembers making gets audited"
    fr = phrase_frames(words, first, last, (sm.get("media") or {}).get("rate"))
    if fr is None:
        return None, "words %s..%s are not a range in this transcript" % (first, last)
    a, b = fr
    total = int((sm.get("media") or {}).get("total_frames") or 0)
    if total:
        b = min(b, total)
    text = " ".join(w["text"] for w in words[first:last + 1])
    shot = None
    for i, (lo, hi) in enumerate(sm.get("shots") or []):
        if lo <= a < hi:
            shot = i
            break
    m = {"category": "language", "label": INNUENDO_LABEL, "start_frame": a, "end_frame": b,
         "shot_id": shot, "severity": 2,
         "confidence": float(confidence) if confidence is not None else 1.0,
         "bucket": "review", "sources": [source], "coarse_boxes": [],
         "suggested_decision": "mute", "decision": "mute", "decision_source": source,
         "text": text, "words": [int(first), int(last)], "note": reason.strip()[:500],
         "manual": True, "frames": []}
    return m, "mute %d..%d (%s)" % (a, b, text[:60])


def export_text(sm, words, start_line=0, count=None):
    """PURE. The transcript as plain numbered lines for an AI reader: timecode, word-index range,
    the text, and any existing mark. Long titles are read in pages; a page boundary falls on a line,
    never inside one."""
    import adjudicate
    rate = (sm.get("media") or {}).get("rate")
    ls = lines(words)
    marks = word_marks(sm, words, rate)
    end = len(ls) if count is None else min(len(ls), start_line + count)
    out = []
    for n in range(max(0, start_line), end):
        ln = ls[n]
        tc = adjudicate.timecode(int(float(ln["start_cs"]) * _fps(rate) / 100.0), rate)
        tags = sorted({"%s:%s" % (marks[i]["label"], marks[i]["decision"])
                       for i in range(ln["first"], ln["last"] + 1) if i in marks})
        out.append("L%d %s [w%d-%d] %s%s" % (n, tc, ln["first"], ln["last"], ln["text"],
                                             ("   {" + ", ".join(tags) + "}") if tags else ""))
    return "\n".join(out), {"lines": len(ls), "from": start_line, "to": end}


def _fps(rate):
    import timing
    r = timing.parse_rate(rate)
    return float(r) if r else 24.0
