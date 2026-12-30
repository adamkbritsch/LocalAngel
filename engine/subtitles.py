"""Cross-reference the language pass with the film's subtitles.

Decided 2026-10-07: what was heard is checked against the subtitles, to know where a word is and to
miss none.

The audio transcript stays the primary signal; the subtitles are a second, independent reading of the
same dialogue on the same clock (both pass1's WAV and the cues count from the film's first picture:
build_extract_command, read_all). For every listed word the subtitles
carry:

  - HEARD AND READ: the transcript has the same word (same lexicon entry) in or near that cue. The
    moment keeps the transcript's word-level timing — the precise "where" — and records the cue.
  - READ, NOT HEARD: a word the transcript missed. It becomes a moment of its own, placed by aligning
    the cue's words against the transcript's around it (and, in pass1, refined by re-transcribing that
    window with the cue as a prompt). Measured on Drive (2011): 3 of 8 sampled cues carrying listed
    words had a word the transcript did not.

Words heard but not in the subtitles are left exactly as they are: ordinary subtitles routinely clean
up dialogue, so their silence proves nothing.

Everything here is pure Python on the standard library (the engine runs isolated); the OCR of image
subtitles happens in the worker (worker/lib/run_ocr.py) and arrives here as text.
"""

import difflib
import json
import os
import re
import sys

import lexicon

TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")
IMAGE_CODECS = {"hdmv_pgs_subtitle": "pgs", "dvd_subtitle": "vobsub"}
FILE_OF = {"text": ".srt", "pgs": ".sup", "vobsub": ".mks"}
ENGLISH = ("eng", "en", "en-us", "en-gb")
# Is this track in English? MEASURED 2026-12-29: these are 24 to 26% of the words of Drive's and 23%
# of Pulp Fiction's subtitles. Words other languages have too ("me", "of", "was", "for") are left out.
ENGLISH_WORDS = frozenset("the you and what that this your don't have with are they it's i'm to "
                          "that's you're can't know just he his my".split())
ENGLISH_SHARE = 0.1
# Cue edges are loose against the words they carry: measured on Drive, a cue's first word started up
# to 1.41 s before the cue and its last word ended up to 1.02 s after. 1.5 s either side covers both.
WINDOW_CS = 150
# A word read but not heard, with no anchor to interpolate from, is given this long.
EST_WORD_CS = 40
# Hits on two tracks (plain and SDH) for the same word within this are one hit.
DEDUPE_CS = 150
LINE_EDGE_CS = 50          # a line is said this much before or after it is shown, nearly always
FREE_EDGE_CS = 120         # one in a hundred comes up later: this much where nobody else is heard
NEXT_WORD_CS = 15          # the shortest the heard word after a missing one can be
NO_END_CS = 300            # a line that says no end, or one before its beginning, is up this long


# ---- which tracks ---------------------------------------------------------------------------------

def _tag(stream, key):
    return str(((stream.get("tags") or {}).get(key)) or "")


def pick_tracks(streams):
    """PURE. The English subtitle tracks worth reading, as [{index, codec, kind, role, title}].

    Every full English track is used — plain AND SDH, because SDH is usually closer to verbatim and a
    plain track sometimes catches a line the SDH one paraphrased. FORCED tracks are skipped (they only
    carry the foreign-language lines), and so are commentary tracks. Anything unknown is reported
    with kind "unsupported" so the reason is visible rather than silent.

    A film with none of those is still read where it can be (MEASURED 2026-12-29, 11 of 806 films):
    an English track that is only MARKED forced, else every track whose language nobody wrote down
    (`unnamed`: read_all keeps those that turn out to be English)."""
    full, marked, unnamed = [], [], []
    for s in streams or []:
        if s.get("codec_type") not in (None, "subtitle"):
            continue
        lang = _tag(s, "language").lower()
        title = _tag(s, "title")
        disp = s.get("disposition") or {}
        tl = title.lower()
        if lang not in ENGLISH + ("", "und") or "forced" in tl or "commentary" in tl or disp.get("comment"):
            continue
        codec = str(s.get("codec_name") or "")
        kind = "text" if codec in TEXT_CODECS else IMAGE_CODECS.get(codec, "unsupported")
        role = "sdh" if (disp.get("hearing_impaired") or "sdh" in tl or "hearing" in tl) else "full"
        t = {"index": int(s.get("index")), "codec": codec, "kind": kind, "role": role, "title": title}
        if lang not in ENGLISH:
            unnamed.append(dict(t, unnamed=True))
        else:
            (marked if disp.get("forced") else full).append(t)
    return full or marked or unnamed


def in_english(cues):
    """PURE. Whether these lines are, by how many of their words only English has."""
    words = re.findall(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)?", " ".join(c.get("text") or "" for c in cues).lower())
    return sum(w.replace("\u2019", "'") in ENGLISH_WORDS for w in words) >= max(1, ENGLISH_SHARE * len(words))


def build_extract_command(ffmpeg, src, track, out_path):
    """PURE. ffmpeg argv extracting one subtitle stream.

    THE FILE'S OWN TIMES (-copyts), and read_all takes the first picture's off them: pass1's WAV
    begins at the first picture (render.on_picture_clock). Without -copyts a cue is counted from
    whichever stream of the file starts first, which is the sound in some and the picture in
    others (MEASURED 2026-12-28, six kinds of start: this way a cue is right in every one)."""
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-copyts", "-i", src] \
        + _to_file(track, out_path)


def _to_file(track, out_path):
    """PURE. The end of an ffmpeg command: this track, into this file."""
    how = {"pgs": ["-c", "copy", "-f", "sup"], "vobsub": ["-c", "copy", "-f", "matroska"]}.get(
        track["kind"], ["-c:s", "srt", "-f", "srt"])      # ass/ssa/mov_text/webvtt all convert to SRT
    return ["-map", "0:%d" % int(track["index"])] + how + [out_path]


# Of several tracks whose language nobody wrote down, this much is looked at to tell which are
# English: a quarter of an hour from the fifteenth minute, in ONE pass over it, at most so many
# lines of each. A Star Is Born has 25 such tracks of pictures: whole, they were hours of reading.
SAMPLE_FROM_S, SAMPLE_S, SAMPLE_LINES = 900, 900, 30


def build_sample_command(ffmpeg, src, tracks, outs):
    """PURE. ffmpeg argv writing a stretch of every one of `tracks` to its file in `outs`."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y",
           "-ss", str(SAMPLE_FROM_S), "-t", str(SAMPLE_S), "-i", src]
    for t, out in zip(tracks, outs):
        cmd += _to_file(t, out)
    return cmd


# ---- sidecar files ------------------------------------------------------------------------------

SIDECAR_EXT = (".srt",)
# The WHOLE tail after the film's own name must be a language (and maybe an SDH tag): "Up.mkv" must not
# take "Upgrade.en.srt", nor "X.mkv" another edition's "X {edition-Final Cut}.en.srt" (review 2026-10-07).
_SIDECAR_TAIL = re.compile(r"(\.(en|eng|english))?(\.(sdh|cc|hi))?", re.I)


def match_sidecars(film_name, names):
    """PURE. Sidecar subtitle files for `film_name` among a directory's file names, as
    [(name, role)]. Plex naming: Film.srt, Film.en.srt, Film.eng.sdh.srt — forced ones are skipped."""
    stem = os.path.splitext(film_name)[0]
    out = []
    for n in names or []:
        base, ext = os.path.splitext(n)
        if ext.lower() not in SIDECAR_EXT or not base.startswith(stem):
            continue
        tail = base[len(stem):]
        if "forced" in tail.lower():
            continue
        if _SIDECAR_TAIL.fullmatch(tail):
            role = "sdh" if re.search(r"\.(sdh|cc|hi)$", tail, re.I) else "full"
            out.append((n, role))
    return out


# ---- reading cues ---------------------------------------------------------------------------------

_SRT_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})")


def _cs(m):
    h, mi, s, frac = m.groups()
    return (int(h) * 3600 + int(mi) * 60 + int(s)) * 100 + int(frac.ljust(3, "0")[:3]) // 10


def parse_srt(text):
    """PURE. SRT text -> [{start_cs, end_cs, text}] in file order. A cue starts at every TIMING line,
    not after a blank line — a hand-edited file missing one folded the next cue into the last (review
    2026-10-07). A bare number just before a timing line is its index, not text. Tolerant of '.' for
    ',' and a BOM; markup (<i>, {\\an8}) is removed."""
    out, cur = [], None
    for l in (text or "").lstrip("\ufeff").splitlines():
        if "-->" in l:
            a, b = l.split("-->", 1)
            ma, mb = _SRT_TIME.search(a), _SRT_TIME.search(b)
            if ma and mb:
                if cur is not None and cur["lines"] and re.fullmatch(r"\s*\d+\s*", cur["lines"][-1]):
                    cur["lines"].pop()
                cur = {"start_cs": _cs(ma), "end_cs": _cs(mb), "lines": []}
                out.append(cur)
                continue
        if cur is not None and l.strip():
            cur["lines"].append(l)
    for c in out:
        c["text"] = re.sub(r"<[^>]+>|\{[^}]*\}", "", "\n".join(c.pop("lines")))
    return out


def _ended(cue):
    """PURE. The cue with an end after its beginning: a Blu-ray's last picture has none, and a file made by
    hand can say anything."""
    if cue.get("end_cs") is None or cue["end_cs"] <= cue["start_cs"]:
        return dict(cue, end_cs=cue["start_cs"] + NO_END_CS)
    return cue


def _written(path):
    """The text of a subtitle file, whatever it was written in: a file from a Windows program can be UTF-16
    or its own old alphabet."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


_ANNOT = re.compile(r"\[[^\]]*\]|\([^)]*\)")
# A digit straight after the colon: a clock time ("MEET ME AT 5:30."), not a name.
_SPEAKER = re.compile(r"^\s*[A-Z][A-Z0-9 .'\-]{1,30}:(?!\d)\s*")


def clean(text):
    """PURE. Cue text -> what was SAID: SDH annotations ([door slams], (laughs)), speaker labels
    ("DRIVER:"), dialogue dashes and music marks removed; sung words (inside the notes) are KEPT —
    Whisper is weakest on lyrics, which is exactly where the subtitles help. Common OCR misreads of
    a capital I ("l've", "|") are repaired. A '#' against a letter is a censor mask and stays."""
    out = []
    for line in (text or "").splitlines():
        line = _ANNOT.sub(" ", line)
        line = _SPEAKER.sub(" ", line)
        line = re.sub(r"^\s*[-\u2013\u2014]\s*", " ", line)
        line = line.replace("\u266a", " ").replace("|", "I")
        line = re.sub(r"(?<![A-Za-z#])#+(?![A-Za-z#])", " ", line)
        line = re.sub(r"\bl(?=['\u2019](ve|ll|m|d)\b)", "I", line)
        line = re.sub(r"(?<![\w'])l(?=\s)", "I", line)
        # No English word begins with an l and one of these: "lf", "ls", "lt's", "lrish".
        line = re.sub(r"(?<![\w'\u2019])l(?=[cdfgkmnprstvz][a-z]*\b)(?!(?:td|t\.))", "I", line)
        out.append(line)
    return lexicon.god_damn(" ".join(" ".join(out).split()))


_TOKEN = re.compile(r"[A-Za-z0-9*#@$%]+(?:(?:['\u2019]|-+|\u2014+)[A-Za-z0-9*#@$%]+)*(?:-{2,}|\u2014+)?")


def tokens(text):
    """PURE. Words of cleaned cue text, masks kept ("f***", "f--k", "f###"), apostrophes and hyphens
    inside a word kept. A trailing run of dashes stays on the word so a dash-masked word can be read;
    lexicon.match_censored decides whether that is a mask or just a line breaking off."""
    return _TOKEN.findall(text or "")


def _said(text):
    """PURE. The same words with what is written after each ("God,"): lexicon.reverent_use reads it."""
    text = text or ""
    ms = list(_TOKEN.finditer(text))
    ends = [m.start() for m in ms[1:]] + [len(text)]
    return [{"text": m.group() + text[m.end():e].strip()} for m, e in zip(ms, ends)]


# ---- the cross-reference --------------------------------------------------------------------------

def _norm(w, lexicon_mod):
    return lexicon_mod.normalize(w)


# A transcript word longer than this has impossible DTW timing (asr.MAX_WORD_CS, the cap every mute
# already applies) and must not anchor an estimate: on Drive one such word started 11 s before the cue
# it ran into and dragged an estimate 13 s out of its own line.
ANCHOR_MAX_CS = 250
# A line of the transcript, for a table that reads lines: it ends with a sentence, with a pause, or when it is as long as this.
PAUSE_CS = 100
LINE_WORDS = 60
PIECES = 2                  # this many words between two pieces of one phrase
_ENDS = re.compile(r"[.!?\u2026][\"'\u201d\u2019)]*$")


def _anchors(cue_toks, words, idxs, lexicon_mod):
    """{cue token index: transcript word index} for the runs where the two readings agree. Words with
    impossible timing take part in the alignment (so the rest still lines up) but anchor nothing."""
    a = [_norm(t, lexicon_mod) for t in cue_toks]
    b = [_norm(words[i].get("text"), lexicon_mod) for i in idxs]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            w = words[idxs[blk.b + k]]
            if a[blk.a + k] and float(w["end_cs"]) - float(w["start_cs"]) <= ANCHOR_MAX_CS:
                out[blk.a + k] = idxs[blk.b + k]
    return out


def _estimate(k, cue, cue_toks, anchors, words):
    """(start_cs, end_cs, how) for cue token k, which the transcript did not carry — never outside the
    cue it was read in (give or take the loose cue edges)."""
    s, e, how = _estimate_raw(k, cue, cue_toks, anchors, words)
    lo, hi = float(cue["start_cs"]) - 50, float(cue["end_cs"])
    if s < lo or s > hi:
        width = max(EST_WORD_CS, e - s)
        s = min(max(s, lo), hi - EST_WORD_CS)
        e = s + width
    return s, e, how


def _estimate_raw(k, cue, cue_toks, anchors, words):
    before = [j for j in anchors if j < k]
    after = [j for j in anchors if j > k]
    if before and after:
        j1, j2 = max(before), min(after)
        w1, w2 = words[anchors[j1]], words[anchors[j2]]
        lo, hi = float(w1["end_cs"]), float(w2["start_cs"])
        if hi < lo:
            hi = lo
        # The gap holds (j2 - j1 - 1) missing words, each given an equal share (the first version divided
        # by j2 - j1, pulling every estimate early and leaving the gap's tail uncovered).
        step = (hi - lo) / max(1, j2 - j1 - 1)
        s = lo + step * (k - j1 - 1)
        return s, max(s + EST_WORD_CS, s + step), "between heard words"
    if before:
        j1 = max(before)
        s = float(words[anchors[j1]]["end_cs"]) + 10 + 30 * (k - j1 - 1)
        return s, s + EST_WORD_CS, "after a heard word"
    if after:
        j2 = min(after)
        e = float(words[anchors[j2]]["start_cs"]) - 10 - 30 * (j2 - k - 1)
        return e - EST_WORD_CS, e, "before a heard word"
    # No anchor at all: proportional by position within the cue.
    span = max(1.0, float(cue["end_cs"]) - float(cue["start_cs"]))
    n = max(1, len(cue_toks))
    s = float(cue["start_cs"]) + span * k / n
    return s, min(float(cue["end_cs"]), s + max(EST_WORD_CS, span / n)), "position in the subtitle"


def _begins(cue, anchors, words):
    """PURE. The earliest a line can begin: LINE_EDGE_CS before it is shown, and back to FREE_EDGE_CS as far
    as nobody ELSE is heard there (its own words are its `anchors`). It takes nobody's words, and a line
    can come up a second late."""
    lo, a = float(cue["start_cs"]) - LINE_EDGE_CS, float(cue["start_cs"]) - FREE_EDGE_CS
    own = set(anchors.values())
    for i, w in enumerate(words or []):
        if i not in own and float(w["start_cs"]) < lo and float(w["end_cs"]) > a:
            a = min(float(w["end_cs"]), lo)
    return max(0.0, a)


def reach(k, cue, anchors, words):
    """PURE. [lo_cs, hi_cs]: everywhere cue token k can be, when the transcript does not carry it.
    Between the marks of the heard words either side of it, and never outside its line (_begins).
    Neighbours with no room for a word between them say nothing, and neither does a line with none:
    the line."""
    lo, hi = _begins(cue, anchors, words), float(cue["end_cs"]) + LINE_EDGE_CS
    before = [j for j in anchors if j < k]
    after = [j for j in anchors if j > k]
    a, b = lo, hi
    if before:
        w = words[anchors[max(before)]]
        a = max(lo, float(w.get("mark_cs") if w.get("mark_cs") is not None else w["start_cs"]))
    if after:
        w = words[anchors[min(after)]]
        b = min(hi, float(w["mark_cs"]) - NEXT_WORD_CS if w.get("mark_cs") is not None else float(w["end_cs"]))
    return [round(a, 1), round(b, 1)] if b - a >= EST_WORD_CS else [round(lo, 1), round(hi, 1)]


def _filtered(text, lx, thresholds):
    hit = lx.match(text)
    return bool(hit and thresholds.get(hit[0]) is not None and hit[1] >= thresholds[hit[0]])


def _joined(k, toks, words, idxs, near_cs, taken, lexicon_mod):
    """PURE. (transcript indices, cue tokens) when read token k was heard written another way: one
    word as two ("Goddamn", heard "God damn") or two as one. The nearest to `near_cs`; none -> None."""
    def norm(t):
        return _norm(t, lexicon_mod)

    def near(js):
        return abs(float(words[js[0]]["start_cs"]) - near_cs)
    here = norm(toks[k])
    if not here:
        return None
    apart = [(i, j) for i, j in zip(idxs, idxs[1:]) if j == i + 1 and i not in taken and j not in taken
             and norm(words[i].get("text")) and norm(words[j].get("text"))
             and norm(words[i].get("text")) + norm(words[j].get("text")) == here]
    if apart:
        return list(min(apart, key=near)), [k]
    if k + 1 < len(toks) and norm(toks[k + 1]):
        whole = [(i,) for i in idxs if i not in taken
                 and norm(words[i].get("text")) == here + norm(toks[k + 1])]
        if whole:
            return list(min(whole, key=near)), [k, k + 1]
    return None


def _lines_said(words):
    """PURE. [[index]]: the transcript as lines, for a table that reads one. A line ends with its sentence, or with a pause."""
    lines = []
    for i, w in enumerate(words or []):
        last = words[i - 1] if i else None
        if last is None or float(w["start_cs"]) - float(last["end_cs"]) > PAUSE_CS or len(lines[-1]) >= LINE_WORDS \
                or _ENDS.search(str(last.get("text") or "")):
            lines.append([])
        lines[-1].append(i)
    return lines


def places_unsaid(words, lx, unsaid):
    """PURE. [(first, last, severity)]: where the transcript says what no subtitle of a level does (`unsaid`:
    lineword.unsaid, the one table for both). What a listed word's own card does already is not in it."""
    out = []
    for line in _lines_said(words) if unsaid else []:
        out += [(line[a], line[b], severity) for a, b, severity in _phrases([words[i].get("text") for i in line], lx, unsaid)]
    return out


def _phrases(texts, lx, unsaid):
    """PURE. `unsaid` of one line, without what goes anyway, and with a piece that says nothing alone ("give" of "give him
    ...") as one with the piece beside it: two mutes there were two voices with "him" between them."""
    out = []
    for a, b, severity in unsaid(texts):
        if out and a - out[-1][1] <= PIECES + 1 and not (unsaid(texts[out[-1][0]:out[-1][1] + 1]) and unsaid(texts[a:b + 1])):
            out[-1] = (out[-1][0], b, max(severity, out[-1][2]))
        else:
            out.append((a, b, severity))
    return [p for p in out if not _goes_anyway(texts[p[0]:p[1] + 1], p[2], lx)]


def _goes_anyway(texts, severity, lx):
    """PURE. Is there a word of the list among these that is out at every level this place is out at? Its own card does it:
    "sex" in "had sex with"; not in "oral sex", which PG-13 does not say either."""
    levels = [t for t in lexicon.TIERS.values() if severity >= t["sexual"]]
    return any(hit and all(t.get(hit[0]) is not None and hit[1] >= t[hit[0]] for t in levels) for hit in map(lx.match_any, texts))


def _is(word, base, lx):
    """PURE. Is this heard word the one a hit is for? One of the subtitles' table is on no list, and is itself."""
    text = word.get("text")
    return (lx.match_any(text) or (None, None, lexicon.normalize(text or "")))[2] == base


# Not looked for where the rest of their phrase was heard.
_SMALL = frozenset("a an the my your his her its our their me you him us them it this that in on of to with and or for".split())


def _read_another_way(ks, cue, toks, anchors, words, heard, taken):
    """PURE. ([heard place], hit or None) for a read phrase, cue tokens `ks` (places_unsaid is `heard`). A phrase heard with
    other small words is that phrase. What of it nobody heard is the hit, or what was heard and is in no heard place
    (the transcript ends a sentence there): that keeps its measured time. Mutates `taken`."""
    norm = lambda t: lexicon.normalize(str(t or ""))
    mine = set(norm(toks[k]) for k in ks) - _SMALL
    names = lambda h: set(norm(words[i].get("text")) for i in range(h[0], h[1] + 1))
    had = [h for h in heard if any(h[0] <= anchors[k] <= h[1] for k in ks if k in anchors)]
    if not had:
        at = _estimate(ks[0], cue, toks, anchors, words)[0]
        had = sorted((h for h in heard if h not in taken and mine & names(h)
                      and cue["start_cs"] - WINDOW_CS <= float(words[h[0]]["start_cs"]) <= cue["end_cs"] + 50),
                     key=lambda h: abs(float(words[h[0]]["start_cs"]) - at))[:1]
    taken.update(had)
    rest = list(ks)
    if had:
        inside = [k for k in ks if k in anchors and any(h[0] <= anchors[k] <= h[1] for h in had)]
        rest = [k for k in ks if k not in inside and not (inside and inside[0] < k < inside[-1])
                and norm(toks[k]) not in _SMALL.union(*map(names, had))]
        if not rest:
            return had, None
    loose = [k for k in rest if k not in anchors]
    if loose and (had or len(loose) == len(rest) or any(norm(toks[k]) not in _SMALL for k in loose)):
        a, b = loose[0], loose[-1]
        start, _e, how = _estimate(a, cue, toks, anchors, words)
        end = _estimate(b, cue, toks, anchors, words)[1]
        more = {"within": [reach(a, cue, anchors, words)[0], reach(b, cue, anchors, words)[1]]}
    else:
        a, b = rest[0], rest[-1]
        its = [words[anchors[k]] for k in rest if k in anchors]
        start, end, how = float(its[0]["start_cs"]), max(float(w["end_cs"]) for w in its), "heard, and the line says what it is"
        more = {"refined": True, "reheard": False, "prob": min(float(w.get("prob") or 0.0) for w in its)}
    text = " ".join(toks[a:b + 1])
    return had, dict({"text": text, "base": norm(text), "start_cs": round(start, 1), "end_cs": round(max(end, start + 1), 1),
                      "how": how}, **more)


def cross_reference(words, cues, lx, lexicon_mod, tier="PG", unsaid=None):
    """PURE. The two readings compared, for every listed word the subtitles carry at this tier, and with `unsaid`
    (lineword.unsaid) for every word that they say another way at it.

    Returns {"corroborated": {word index: cue dict}, "read_only": [hit], "stats": {...}}, where a hit is
    {text, base, category, severity, start_cs, end_cs, how, reverent, censored, cue: {...}}.

    ONE HEARD WORD ANSWERS ONE READ WORD, per track (review 2026-10-07). A cue carrying a word twice
    against a transcript that heard it once is one heard-and-read and one read-not-heard — the first
    version let a single heard word "corroborate" every copy, and the second utterance got no moment.
    The fallback search for another form of the same entry is bounded to the cue, skips words with
    impossible timing, and skips words another token already took."""
    thresholds = lexicon_mod.TIERS.get(tier) or lexicon_mod.TIERS["PG"]
    corroborated, read_only = {}, []
    n_flagged = 0
    words = words or []
    heard = places_unsaid(words, lx, unsaid)
    claimed = {}                                    # track -> transcript indices already answering
    for cue in sorted(cues or [], key=lambda c: c["start_cs"]):
        cue = _ended(cue)
        toks = tokens(clean(cue.get("text")))
        if not toks:
            continue
        lo, hi = cue["start_cs"] - WINDOW_CS, cue["end_cs"] + WINDOW_CS
        idxs = [i for i, w in enumerate(words)
                if float(w["end_cs"]) >= lo and float(w["start_cs"]) <= hi]
        anchors = _anchors(toks, words, idxs, lexicon_mod) if idxs else {}
        taken = claimed.setdefault(cue.get("track"), set())
        cue_words = _said(clean(cue.get("text")))
        answered = set()                        # the second half of a word heard as one
        for k, t in enumerate(toks):
            if k in answered:
                continue
            hit = lx.match_any(t)
            if not hit:
                continue
            cat, sev, base = hit[0], hit[1], hit[2]
            floor = thresholds.get(cat)
            if floor is None or sev < floor:
                continue
            n_flagged += 1
            cue_ref = {"track": cue.get("track"), "role": cue.get("role"),
                       "start_cs": cue["start_cs"], "end_cs": cue["end_cs"],
                       "text": clean(cue.get("text"))[:300]}
            j = anchors.get(k)
            if j is not None and j in taken:
                j = None
            if j is None:
                est = _estimate(k, cue, toks, anchors, words)[0]
                other = _joined(k, toks, words, idxs, est, taken, lexicon_mod)
                if other is not None:
                    js, ks = other
                    taken.update(js)
                    answered.update(ks)
                    if all(_filtered(words[i].get("text"), lx, thresholds) for i in js):
                        for i in js:
                            corroborated.setdefault(i, cue_ref)
                        continue
                    # Its place is measured, but the words it was heard as are not all on the list.
                    read_only.append({"text": t, "base": base, "category": cat, "severity": int(sev),
                                      "start_cs": round(float(words[js[0]]["start_cs"]), 1),
                                      "end_cs": round(float(words[js[-1]]["end_cs"]), 1),
                                      "how": "heard, written apart", "refined": True, "reheard": False,
                                      "prob": min(float(words[i].get("prob") or 0.0) for i in js),
                                      "reverent": False, "censored": False, "cue": cue_ref})
                    continue
                used = taken | set(v for kk, v in anchors.items() if kk != k)
                same = [i for i in idxs
                        if i not in used
                        and float(words[i]["end_cs"]) - float(words[i]["start_cs"]) <= ANCHOR_MAX_CS
                        and cue["start_cs"] - WINDOW_CS <= float(words[i]["start_cs"]) <= cue["end_cs"] + 50
                        and (lx.match(words[i].get("text")) or (None, None, None))[2] == base]
                if same:
                    j = min(same, key=lambda i: abs(float(words[i]["start_cs"]) - est))
            if j is not None:
                taken.add(j)
                corroborated.setdefault(j, cue_ref)
                continue
            s, e, how = _estimate(k, cue, toks, anchors, words)
            reverent = lexicon_mod.harmless_use(cue_words, k, cat, base)
            read_only.append({"text": t, "base": base, "category": cat, "severity": int(sev),
                              "start_cs": round(s, 1), "end_cs": round(e, 1), "how": how,
                              "within": reach(k, cue, anchors, words),
                              "reverent": bool(reverent),
                              "censored": bool(len(hit) > 3 and hit[3]), "cue": cue_ref})
        for a, b, severity in _phrases(toks, lx, unsaid) if unsaid else []:
            if severity < thresholds["sexual"]:
                continue
            n_flagged += 1
            cue_ref = {"track": cue.get("track"), "role": cue.get("role"),
                       "start_cs": cue["start_cs"], "end_cs": cue["end_cs"], "text": clean(cue.get("text"))[:300]}
            had, hit = _read_another_way(range(a, b + 1), cue, toks, anchors, words, heard,
                                         claimed.setdefault(("unsaid", cue.get("track")), set()))
            for h in had:
                corroborated.setdefault(h[0], cue_ref)
            if hit:
                read_only.append(dict(hit, category="sexual", severity=severity, reverent=False, censored=False,
                                      unsaid=True, cue=cue_ref))
    # The same line on two TRACKS is one word; two utterances on one track are two (the first version
    # collapsed a word said twice in one line). Each hit pairs with at most one hit from another track,
    # compared against every kept hit nearby, so a different word in between cannot defeat it.
    read_only.sort(key=lambda h: h["start_cs"])
    kept, paired = [], set()
    for h in read_only:
        mate = next((n for n, p in enumerate(kept)
                     if n not in paired and p["base"] == h["base"]
                     and p["cue"]["track"] != h["cue"]["track"]
                     and abs(h["start_cs"] - p["start_cs"]) <= DEDUPE_CS), None)
        if mate is not None:
            paired.add(mate)
            p = kept[mate]
            if p.get("within") and h.get("within"):         # it can be wherever either track shows it
                p["within"] = [min(p["within"][0], h["within"][0]), max(p["within"][1], h["within"][1])]
            continue
        kept.append(h)
    return {"corroborated": corroborated, "read_only": kept,
            "stats": {"cues": len(cues or []), "flagged_in_subtitles": n_flagged,
                      "corroborated": len(corroborated), "read_only": len(kept)}}


REFINE_PAD_CS = 100        # heard with a second either side of the cue
WORD_LEAST_CS = 16         # asr's: told the line, whisper writes its word though it hears none, on no time at all
REFINE_MAX = 400           # lines per film. It was 60, and Pulp Fiction had more (2026-12-28)


# A WORD THE TRANSCRIPT MISSED IS HEARD IN SHORT CUTS (2026-12-29). In a cut of 14 to 28 s whisper passes
# over a word that it hears in one of a few seconds. MEASURED on Pulp Fiction and Drive, no line told:
# of 19 such words whose place was known, two of these three found all 19, each at that place; of 25
# nobody could place, 6. One alone is no evidence: three of four such finds are in no subtitle.
SHORT_CUTS = ((150, 150), (200, 200), (100, 100))       # this much before the line and after it
SHORT_AGREE = 2
SAME_SPOT_CS = 35
TAKEN_CS = 45


def _mark(w):
    return float(w["end_cs"] if w.get("mark_cs") is None else w["mark_cs"])


def _said_in(h, words, lx):
    """PURE. [(mark, start_cs, end_cs, prob)] of the hit's word in `words`, written as one or as two."""
    def letters(w):
        return "".join(c for c in str(w.get("text") or "").lower() if c.isalnum())
    words, whole, out = list(words or []), letters(h), []
    for i, w in enumerate(words):
        if _is(w, h["base"], lx):
            out.append((_mark(w), float(w["start_cs"]), float(w["end_cs"]), float(w.get("prob") or 0.0)))
        elif i and letters(words[i - 1]) and letters(w) and letters(words[i - 1]) + letters(w) == whole:
            out.append((_mark(w), float(words[i - 1]["start_cs"]), float(w["end_cs"]), float(w.get("prob") or 0.0)))
    return out


def _agreed(h, heard, lx, taken):
    """PURE. (start_cs, end_cs, prob): where at least SHORT_AGREE of the cuts in `heard` have this word, and
    `taken` (words heard before) has not, or None. A place in the hit's range goes first, then one while
    its line is shown: the range ends at the transcript's next word, which can be misheard (Pulp Fiction
    1:55:42). Then the most cuts win, then the one nearest to its estimate; the edges are the widest of
    those that agree. Places are whisper's marks: behind a pause a word's START takes in the pause, 1 s
    of it at Drive 0:50:03."""
    line = float(h["cue"]["start_cs"]), float(h["cue"]["end_cs"])
    lo, hi = h.get("within") or (line[0] - LINE_EDGE_CS, line[1] + LINE_EDGE_CS)
    found = sorted(r + (n,) for n, words in enumerate(heard) for r in _said_in(h, words, lx)
                   if (lo < r[0] <= hi or line[0] < r[0] <= line[1])
                   and r[2] - r[1] <= ANCHOR_MAX_CS)
    spots, before = [], [r[0] for r in _said_in(h, taken, lx)]
    for row in found:
        if spots and row[0] - spots[-1][-1][0] < SAME_SPOT_CS:
            spots[-1].append(row)
        else:
            spots.append([row])
    spots = [s for s in spots if len(set(r[4] for r in s)) >= SHORT_AGREE
             and max(r[2] for r in s) - min(r[1] for r in s) >= WORD_LEAST_CS
             and not any(s[0][0] - TAKEN_CS < t < s[-1][0] + TAKEN_CS for t in before)]
    if not spots:
        return None
    best = min(spots, key=lambda s: (not lo < s[0][0] <= hi, -len(set(r[4] for r in s)),
                                     abs(s[0][0] - float(h["start_cs"]))))
    return min(r[1] for r in best), max(r[2] for r in best), max(r[3] for r in best)


def _refine_in_short_cuts(read_only, lx, hear_cuts, words):
    """The words `refine` could not place, by what short cuts round their lines agree on. Mutates them."""
    left = sorted((h for h in read_only if not h.get("refined")), key=lambda h: h["start_cs"])
    lines = sorted(set((h["cue"]["start_cs"], h["cue"]["end_cs"]) for h in left))
    if not lines:
        return
    got, _why = hear_cuts([[max(0, a - u), b + v] for a, b in lines for u, v in SHORT_CUTS])
    if got is None:
        return
    k = len(SHORT_CUTS)
    by_line = {line: got[k * n:k * (n + 1)] for n, line in enumerate(lines)}
    for h in left:
        a, b = h["cue"]["start_cs"], h["cue"]["end_cs"]
        near = [w for w in list(words or []) if a - ANCHOR_MAX_CS < w["end_cs"] and w["start_cs"] < b + ANCHOR_MAX_CS]
        placed = [x for x in read_only if x.get("refined") and x["base"] == h["base"]]
        at = _agreed(h, by_line[(a, b)], lx, near + placed)
        if at is not None:
            h["start_cs"], h["end_cs"], h["prob"] = round(at[0], 1), round(at[1], 1), at[2]
            h["how"], h["refined"], h["reheard"] = "heard in short cuts round its line", True, True


def refine(read_only, wav, work_prefix, lx, transcribe, abort=None, limit=REFINE_MAX, on_progress=None,
           hear_cuts=None, words=None):
    """Pin down each word read but not heard by hearing its cue again — a few seconds of the film's
    WAV, primed with the cue's own text, with the decoder's context reset. When the re-hearing carries
    the same lexicon entry WITH A WORD'S TIMING, the hit takes it and is marked `refined`; otherwise its
    estimate stands. `reheard` records whether the re-hearing ran at all, so the card never claims a
    second listen that did not happen. One window per cue, shared by every hit in it. What is left is
    heard in short cuts (SHORT_CUTS) by `hear_cuts(cuts)` -> (words a cut, why); `words` is the transcript,
    whose own words are no answer. Mutates and returns `read_only`."""
    by_cue = {}
    for h in read_only:
        if h.get("refined"):
            continue                    # its place is known already (_joined)
        c = h["cue"]
        by_cue.setdefault((c["start_cs"], c["end_cs"], c["text"]), []).append(h)
    items = sorted(by_cue.items())
    for n, ((a, b, text), hits) in enumerate(items[:limit]):
        if abort is not None and abort.is_set():
            break
        win_lo = a - REFINE_PAD_CS
        got, _why = transcribe(wav, win_lo, b + REFINE_PAD_CS,
                               "%s.cue%03d" % (work_prefix, n), prompt=text, max_context=0, abort=abort)
        if on_progress:
            on_progress(n + 1, min(len(items), limit))
        for h in hits:
            h["reheard"] = got is not None
            # A MEASUREMENT ONLY (review 2026-10-07): trusted when its timing is a word's — no longer than
            # an anchor may be, inside the cue give or take its loose edges, and not starting on the
            # window's first sample (a window's first word always does: an artefact of words_from_tokens
            # that once stretched a mute a second before its line and called it measured).
            same = [w for w in (got or [])
                    if _is(w, h["base"], lx)
                    and WORD_LEAST_CS <= float(w["end_cs"]) - float(w["start_cs"]) <= ANCHOR_MAX_CS
                    and a - 50 <= float(w["start_cs"]) <= b + 50
                    and float(w["start_cs"]) > win_lo + 1]
            if same:
                w = min(same, key=lambda x: abs(float(x["start_cs"]) - h["start_cs"]))
                h["start_cs"], h["end_cs"] = round(float(w["start_cs"]), 1), round(float(w["end_cs"]), 1)
                h["how"] = "heard again with the subtitle line"
                h["refined"] = True
                h["prob"] = float(w.get("prob") or 0.0)
            else:
                h["refined"] = False
    if hear_cuts is not None and not (abort is not None and abort.is_set()):
        _refine_in_short_cuts(read_only, lx, hear_cuts, words)
    return read_only


def corroborates(seg_text, seg_from_cs, seg_to_cs, cues, lexicon_mod, need=0.6):
    """PURE. Does a subtitle cue overlapping this transcript segment say the same thing?"""
    seg = [lexicon_mod.normalize(t) for t in tokens(seg_text)]
    seg = [t for t in seg if t]
    if not seg:
        return False
    for c in cues or []:
        end = c["end_cs"] if c.get("end_cs") is not None else c["start_cs"] + 300
        if end + WINDOW_CS < seg_from_cs or c["start_cs"] - WINDOW_CS > seg_to_cs:
            continue
        cue = {lexicon_mod.normalize(t) for t in tokens(clean(c.get("text")))}
        if sum(1 for t in seg if t in cue) >= need * len(seg):
            return True
    return False


def make_keep(cues, lexicon_mod):
    """A loop-filter `keep` predicate (asr.drop_hallucinated_loops) under which each cue rescues AT
    MOST ONE copy (review 2026-10-07: a line Whisper looped right after it was said sits inside its
    cue's loose window several times, every copy passed, and the duplicates merged into one over-long
    mute). Stateful: a cue that rescued a copy is spent."""
    spent = set()

    def seg_cs(seg, end=False):
        v = ((seg or {}).get("offsets") or {}).get("to" if end else "from")
        return float(v) / 10.0 if v is not None else 0.0

    def keep(seg):
        lo, hi = seg_cs(seg), seg_cs(seg, end=True)
        for n, c in enumerate(cues or []):
            if n not in spent and corroborates(seg.get("text"), lo, hi, [c], lexicon_mod):
                spent.add(n)
                return True
        return False
    return keep


def cue_words(cues):
    """PURE. A stand-in transcript from ONE track's cues (a full track if there is one), each word timed
    by its position in its cue — for a film whose transcription failed, so the innuendo read is still
    possible (review 2026-10-07: such a film reached review with subtitle cards and no transcript at
    all, and the gate let it through unread). Every word says it came from the subtitles."""
    if not cues:
        return []
    tracks = {}
    for c in cues:
        tracks.setdefault(c.get("track"), []).append(c)
    full = sorted(t for t, cs in tracks.items() if all(c.get("role") != "sdh" for c in cs))
    pick = tracks[(full or sorted(tracks, key=str))[0]]
    out = []
    for c in sorted(pick, key=lambda c: c["start_cs"]):
        toks = tokens(clean(c.get("text")))
        if not toks:
            continue
        end = c["end_cs"] if c.get("end_cs") is not None else c["start_cs"] + 300
        span = max(1.0, float(end) - float(c["start_cs"]))
        for k, t in enumerate(toks):
            st = float(c["start_cs"]) + span * k / len(toks)
            out.append({"text": t, "start_cs": round(st, 1), "end_cs": round(st + span / len(toks), 1),
                        "prob": 0.0, "from_subtitles": True})
    return out


def flagged_with_sources(words, xref, lx, tier="PG", unsaid=None):
    """PURE. lexicon.flagged() rows for the HEARD words — each marked heard-and-read when a cue agreed —
    plus a row for every word READ but not heard, ready for moments.language_moments. A read-only row
    has index None, carries `unheard`, and keeps the reverent reading the heard path would have made.
    With `unsaid` (lineword.unsaid) also a row for every place that a subtitle of this tier says another way, a phrase as
    one stretch: "unsaid" on its word, the category "sexual". What is read is what is heard (decided 2026-12-30)."""
    corr = (xref or {}).get("corroborated") or {}
    out = []
    for row in lx.flagged(words, tier):
        i, w = row[0], dict(row[1])
        cue = corr.get(i) if i in corr else corr.get(str(i))
        w["sources"] = ["asr", "subtitle"] if cue else ["asr"]
        if cue:
            w["subtitle"] = dict(cue, agreed=True)
        out.append((i, w) + tuple(row[2:]))
    floor = (lexicon.TIERS.get(tier) or lexicon.TIERS["PG"])["sexual"]
    for a, b, severity in places_unsaid(words, lx, unsaid):
        if severity < floor:
            continue
        cue = next((c for c in (corr.get(i) or corr.get(str(i)) for i in range(a, b + 1)) if c), None)
        w = dict(words[a], text=" ".join(str(words[i].get("text") or "").strip() for i in range(a, b + 1)),
                 end_cs=max(float(words[i]["end_cs"]) for i in range(a, b + 1)), unsaid=True,
                 prob=min(float(words[i].get("prob") or 0.0) for i in range(a, b + 1)),
                 sources=["asr", "subtitle"] if cue else ["asr"])
        if b > a:
            w["mark_cs"], w["placed"] = words[b].get("mark_cs"), all(words[i].get("placed") for i in range(a, b + 1))
            w["phrase"] = b - a + 1
        if cue:
            w["subtitle"] = dict(cue, agreed=True)
        out.append((a, w, "sexual", severity))
    for h in (xref or {}).get("read_only") or []:
        refined = bool(h.get("refined"))
        # CONFIDENCE is whisper's own probability when the word was heard again, and 0 otherwise —
        # never an invented number (review 2026-10-07).
        w = {"text": h["text"], "start_cs": h["start_cs"], "end_cs": h["end_cs"],
             "prob": float(h.get("prob") or 0.0) if refined else 0.0,
             "sources": ["subtitle"], "unheard": True,
             "subtitle": dict(h["cue"], how=h.get("how"), refined=refined, reheard=h.get("reheard"),
                              censored=bool(h.get("censored")), agreed=False)}
        if h.get("within") and not refined:
            w["within"] = list(h["within"])     # not a measurement: muted wherever it can be
        if h.get("unsaid"):
            w["unsaid"], w["phrase"] = True, len(str(h["text"]).split())
        row = (None, w, h["category"], int(h["severity"]))
        out.append(row + (True,) if h.get("reverent") else row)
    return out


def carry_refined(read_only, previous):
    """PURE. Re-derived hits take the timing an earlier pass1 RE-HEARD for the same word in the same
    cue — regroup has no audio, and an estimate must not replace a measurement."""
    done = {(p["base"], p["cue"]["start_cs"]): p for p in previous or [] if p.get("refined")}
    for h in read_only or []:
        p = done.get((h["base"], h["cue"]["start_cs"]))
        if p:
            h.update(start_cs=p["start_cs"], end_cs=p["end_cs"], how=p.get("how"), refined=True,
                     prob=p.get("prob"))
    return read_only


# ---- reading a film's subtitles (pass1, while the source is local) --------------------------------

def _pictures(track, path, run, abort):
    """What a track of pictures shows (pgs.cues's shape), from the file it was copied into."""
    import pgs
    import probe
    import vobsub
    if track["kind"] == "vobsub":
        r = run(vobsub.build_packets_command(probe.FFPROBE, path), abort)
        return vobsub.cues(json.loads(r.stdout))
    with open(path, "rb") as f:
        return pgs.cues(f.read())


def _worth_reading(named, source, sdir, ffmpeg, ocr, run, abort):
    """The names of the English ones among [(name, track)] nobody wrote a language down for. If none
    shows itself English, those that said nothing in the stretch looked at: that is no answer."""
    import pgs
    folder = os.path.join(sdir, "sample")
    os.makedirs(folder, exist_ok=True)
    outs = [os.path.join(folder, n + FILE_OF[t["kind"]]) for n, t in named]
    run(build_sample_command(ffmpeg, source, [t for _n, t in named], outs), abort)
    said, manifests = {}, []
    for (name, t), out in zip(named, outs):
        try:
            if t["kind"] == "text":
                said[name] = parse_srt(_written(out))
            else:
                m = pgs.write_pngs(_pictures(t, out, run, abort)[:SAMPLE_LINES], os.path.join(folder, name), name)
                manifests.append(save_json(os.path.join(folder, name + ".manifest.json"), m))
        except Exception:  # noqa: BLE001 — not known is not foreign: such a track is read whole
            continue
    if manifests and not (abort is not None and abort.is_set()):
        ok, got = ocr(manifests, os.path.join(folder, "ocr.json"), None, None, abort)
        if ok:
            with open(got) as f:
                for c in json.load(f).get("results") or []:
                    said.setdefault(c["track"], []).append(c)
    return [n for n, _t in named if in_english(said.get(n) or [])] \
        or [n for n, _t in named if not said.get(n)]


NOT_COPIED = "extraction failed"


def read_all(source, streams, work_dir, ffmpeg, ocr, custom_words=None, run=None, abort=None,
             say=None, on_progress=None, picture_start=0, tracks=None):
    """(cues, report). Every usable English subtitle the film has: its embedded tracks (text parsed,
    pictures decoded here and read by the OCR worker) and any sidecar .srt the runner fetched into
    <work_dir>/subs/sidecar. A track that fails is reported and skipped — subtitles add recall, so
    their absence must never fail a scan. `ocr(manifests, out_json, custom_words, on_progress, abort)`
    and `run(argv, abort)` (-> object with returncode/stderr/aborted) are injected by pass1.

    A cue's times are the PICTURE's: `picture_start`, the picture stream's start_time, is taken
    off every one of them. `tracks`: these (pick_tracks's kind) and no others (texttracks.py)."""
    import pgs
    import probe
    say = say or (lambda m: None)
    sdir = os.path.join(work_dir, "subs")
    os.makedirs(sdir, exist_ok=True)
    tracks = pick_tracks(streams) if tracks is None else tracks
    report = {"tracks": [], "cues": 0, "sidecars": 0}
    cues, manifests = [], []
    unnamed = [("s%d_%s" % (t["index"], t["role"]), t) for t in tracks if t.get("unnamed") and t["kind"] != "unsupported"]
    foreign = set()
    if len(unnamed) > 1:
        keep = _worth_reading(unnamed, source, sdir, ffmpeg, ocr, run, abort)
        foreign = {n for n, _t in unnamed} - set(keep)
    for t in tracks:
        name = "s%d_%s" % (t["index"], t["role"])
        entry = dict(t, name=name)
        report["tracks"].append(entry)
        if t["kind"] == "unsupported":
            entry["skipped"] = "codec %s cannot be read" % t["codec"]
            continue
        if name in foreign:
            entry["skipped"] = "not in English"
            continue
        if abort is not None and abort.is_set():
            break
        out = os.path.join(sdir, name + FILE_OF[t["kind"]])
        r = run(build_extract_command(ffmpeg, source, t, out), abort)
        if getattr(r, "aborted", False):
            break
        if r.returncode != 0 or not os.path.exists(out):
            entry["skipped"] = NOT_COPIED + ": %s" % ((r.stderr or "").strip().splitlines()[-1:] or ["?"])[0][:200]
            continue
        if t["kind"] == "text":
            try:
                got = parse_srt(_written(out))
            except Exception as e:  # noqa: BLE001
                entry["skipped"] = "unreadable: %s" % e
                continue
            for c in got:
                c.update(track=name, role=t["role"])
            if t.get("unnamed") and not in_english(got):
                entry["skipped"] = "not in English"
                continue
            cues += got
            entry["cues"] = len(got)
        else:
            try:
                m = pgs.write_pngs(_pictures(t, out, run, abort), os.path.join(sdir, name), name)
            except Exception as e:  # noqa: BLE001 — one bad track is skipped, never the scan
                entry["skipped"] = "%s unreadable: %s: %s" % (t["codec"], type(e).__name__, e)
                continue
            mpath = os.path.join(sdir, name + ".manifest.json")
            save_json(mpath, m)
            manifests.append((mpath, name, t["role"]))
            entry["images"] = sum(len(c["images"]) for c in m["cues"])
    if manifests and not (abort is not None and abort.is_set()):
        out = os.path.join(sdir, "ocr.json")
        ok, got = ocr([m for m, _n, _r in manifests], out, custom_words, on_progress, abort)
        if ok:
            with open(got) as f:
                results = json.load(f).get("results") or []
            roles = {n: r for _m, n, r in manifests}
            for t in report["tracks"]:
                if t.get("unnamed") and t["name"] in roles \
                        and not in_english([c for c in results if c["track"] == t["name"]]):
                    foreign.add(t["name"])
                    t["skipped"] = "not in English"
            for c in results:
                if (c.get("text") or "").strip() and c["track"] not in foreign:
                    cues.append({"track": c["track"], "role": roles.get(c["track"], "full"),
                                 "start_cs": c["start_cs"], "end_cs": c["end_cs"], "text": c["text"],
                                 "confidence": c.get("confidence")})
            report["ocr_seconds"] = None
        else:
            report["ocr_error"] = got
            say("subtitles: OCR failed — %s" % got)
    side = os.path.join(sdir, "sidecar")
    if os.path.isdir(side):
        for n in sorted(os.listdir(side)):
            if n.lower().endswith(".srt"):
                got = parse_srt(_written(os.path.join(side, n)))
                role = "sdh" if re.search(r"\.(sdh|cc|hi)\.srt$", n, re.I) else "full"
                for c in got:
                    c.update(track="sidecar:" + n, role=role)
                cues += got
                report["sidecars"] += 1
    cues = [_ended(c) for c in cues]
    late = float(probe.start_of({"start_time": picture_start})) * 100.0
    if late:
        for c in cues:
            c["start_cs"], c["end_cs"] = c["start_cs"] - late, c["end_cs"] - late
        cues = [c for c in cues if c["end_cs"] > 0]
    cues.sort(key=lambda c: c["start_cs"])
    report["cues"] = len(cues)
    return cues, report


def save_json(path, doc):
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)
    return path


# ---- the cache pass1 writes and regroup / the Transcript tab read ---------------------------------

FILE_NAME = "subtitles.json"


VISION_READER, TESSERACT_READER = "vision", "tesseract"


def reader_name(platform=None):
    """PURE. Which reader the worker uses for subtitles stored as pictures on this machine:
    Apple's Vision on a Mac, Tesseract anywhere else (worker/lib/run_ocr.pick decides the same
    way; the two are held together by test_subtitles)."""
    return VISION_READER if (platform or sys.platform) == "darwin" else TESSERACT_READER


def stage_params(streams, reader=None):
    """PURE. What the subtitles step's result depends on: the tracks, and who read them.

    Vision is left unnamed because every scan made before 2026-12-27 was Vision's and is still
    good. Any other reader is named, which is also what throws away the Ally's scans from before
    it had one: they recorded "0 subtitle lines" as a finished step (live-caught that day)."""
    tracks = pick_tracks(streams)
    params = {"tracks": [[t["index"], t["codec"], t["role"]] for t in tracks]}
    if any(t["kind"] == "vobsub" for t in tracks):      # recorded as read, with nothing, until 2026-12-29
        params["pictures"] = "vobsub"
    if reader and reader != VISION_READER:
        params["reader"] = reader
    return params


def was_read(report):
    """PURE. False when the reader itself failed, or a track could not be copied out of the film (a full
    disk, a film that went away). Such a step is not finished and its result is never reused: the film
    has subtitles, this run could not read them. A film with none is a result like any other."""
    report = report or {}
    return not (report.get("ocr_error") or any(str(t.get("skipped") or "").startswith(NOT_COPIED)
                                               for t in report.get("tracks") or []))


def summary(report, n_cues):
    """PURE. How the step's line begins: the count, or why there is none."""
    err = (report or {}).get("ocr_error")
    if err:
        return "the subtitles could not be read (%s)" % str(err)[:120]
    return "%d subtitle line(s)" % int(n_cues)


def save(work_dir, doc):
    path = os.path.join(work_dir, FILE_NAME)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)
    return path


def load(work_dir):
    """The cached {"tracks": [...], "cues": [...]} for a film, or None."""
    try:
        with open(os.path.join(work_dir, FILE_NAME)) as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None
