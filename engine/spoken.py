#!/usr/bin/python3
"""What is SAID behind a black screen, shown on it: the film's own captions.

User-dictated 2026-12-27, of a sex scene that is black with its sound off: "but their captions
should appear, captions should always appear inside blacked out scenes, they appear when they
would appear if the blacked out scene didn't occur".

ONLY WHERE THE SOUND IS OFF (user-dictated later the same day, of the reel that followed: "the
subtitles shouldn't appear on blacked blocks that still have sound"). A black screen that keeps
its sound is heard: printing the line as well put subtitles on a film that has none anywhere
else. `where_silent` is the frames that are black AND under a full mute, and the render hands
`lines` those and nothing else.

So a black screen with its sound off carries three things (captions.layout): why it is black,
a sentence saying what is going on, and, at the bottom where subtitles always are, the lines
people say, each on the frames its own subtitle is up for. A muted scene loses its sound, not
its dialogue.

WHICH LINES. One subtitle track (a film's full and SDH tracks carry the same lines), taken
from the scan's `subtitles.json`; a film with no subtitles at all is read from its transcript.
Of a caption only what is SAID is shown:
  - a description of a sound ("[moans]", "(gunshot)") and anything sung is left out: on a
    black screen that is a description of exactly what was filtered;
  - a line that is only noises ("Oh! Oh!") is left out for the same reason;
  - a word the edition mutes is never printed (MASK stands in for it): the words of the mutes
    over that caption, and any listed word unless the edition demonstrably leaves that very
    utterance in (its switch is off). A line under a mute that names no word is not shown at
    all (`hush`): on Drive the list did not know a word VidAngel takes, and the caption
    printed it under the mute.
A scene's own mute hides nothing: the user's words above are about exactly that scene.

NEVER A GATE, like every other line on a black screen: no subtitles, an unreadable file or a
line that cannot be drawn leaves the screen without it and a line in the report.

Everything here is PURE except `load`."""
import json
import os
import re

import hashlib

import captions
import cleartalk
import dialogue
import lexicon
import subtitles
import timing

PREFIX = "say"               # ids: "say0001"; a moment is "m0001", a sentence "d0001"
MASK = "\u2014"                 # an em dash where a muted word was
# A caption whose time on the black is shorter than this (its tail, as the black begins) is a
# flash nobody reads.
MIN_SECONDS = 0.5
MIN_WORD_PROB = dialogue.MIN_WORD_PROB
# A subtitle is up a little before and after its words are said: a mute this close to a
# caption's time is looked at for words of that caption.
SLACK_CS = 50
# A caption this much under a mute that has no word (hush) shows only what is known to be harmless
# (cleartalk.py): on Drive one such stretch held a word the list does not know, and the caption printed it.
HIDE_UNPLACED = 0.25
# The transcript as captions (a film with no subtitles): a new line after this long a pause,
# this many characters or this many seconds, and each stays up a little past its last word.
WORD_GAP_CS = 80
WORD_LINE_CHARS = captions.SPOKEN_WRAP
WORD_LINE_CS = 500
WORD_TAIL_CS = 40
ROLE_ORDER = ("full", "forced", "sdh")
MAX_LINES = 4000                # a fence against a broken file, not a budget

_WORDISH = re.compile(r"[A-Za-z][A-Za-z'\u2019*#@$%-]*")
_DASH = re.compile(r"^\s*[-\u2013\u2014]\s*")
_OPEN, _CLOSE = "\ue000", "\ue001"      # private characters, only inside said()
_INSIDE = re.compile("%s([^%s]*)%s" % (_OPEN, _CLOSE, _CLOSE))
_RUN = re.compile("(?:%s[^%s]*%s[ -]*)*%s[^%s]*%s" % (_OPEN, _CLOSE, _CLOSE, _OPEN, _CLOSE, _CLOSE))


def _tokens(text):
    """PURE. The normalised words of a phrase, a hyphenated word also as its parts."""
    out = set()
    for w in _WORDISH.findall(str(text or "")):
        for part in [w] + w.split("-"):
            n = lexicon.normalize(part)
            if n:
                out.add(n)
    return out


def _one(word):
    """PURE. A normalised word as one of it, near enough to know "slopes" by "slope"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _names(text, lx):
    """PURE. The words a mute's own text says are muted. Of a hyphenated one the parts count only where
    the list has them: the "up" of "fucked-up" is nobody's swear word, and it was a dash in the rest of
    the line (2026-12-29)."""
    out = set()
    for w in _WORDISH.findall(str(text or "")):
        whole = lexicon.normalize(w)
        out |= set(t for t in _tokens(w) if t == whole or lx is None or lx.match_any(t))
    return out


def hush(moments, rate, lx=None):
    """PURE. f(a_cs, b_cs) -> (hidden, unplaced) for a caption up over that time.

    `hidden(word)` says whether the word is printed as MASK:
      - it is a word of a mute over this caption, one or more of it (the mute's own text: what
        was heard, read in the subtitles or named by VidAngel there), or
      - the list names it and nothing here says this edition keeps it (a `doesnt_count`
        moment of that word over this caption).
    `unplaced` is how much of the caption's time (0..1) lies under a mute that has NO word: a
    stretch VidAngel takes for something nobody could place or name. Any word of a line under
    one may be the word, so lines() does not show it.

    Only the language lane's mutes count, never a scene's own (a sex scene is muted and its
    lines are shown, user-dictated 2026-12-27; the sound-only tags under a scene heading are
    that kind too). `lx` is the lexicon; without one only the mutes speak.

    NOT read off the transcript's word times: MEASURED on Drive 2026-12-27, a word there is
    stamped up to 1.6 s long and overlaps its neighbours, so "what was heard inside the mute"
    took "are", "you" and "do" from around one swearword."""
    def cs(frame):
        t = timing.frames_to_seconds(int(frame), rate)
        return None if t is None else float(t) * 100.0

    mutes, keeps = [], []
    for m in moments or []:
        if not isinstance(m, dict) or m.get("category") != "language":
            continue
        if isinstance(m.get("vidangel"), dict) and m["vidangel"].get("sound_only"):
            continue
        if m.get("unsaid"):             # the subtitle says it another way itself (lineword.unsaid), the whole line at once
            continue
        try:
            a, b = cs(m["start_frame"]), cs(m["end_frame"])
        except (KeyError, TypeError, ValueError):
            continue
        if a is None or b is None or b <= a:
            continue
        own = _names(m.get("text"), lx)
        if m.get("decision") in ("mute", "bleep"):          # pass2.MUTE_DECISIONS: both are silence
            mutes.append((a, b, own))
        elif lx is not None:
            bases = set(hit[2] for hit in (lx.match_any(t) for t in own) if hit)
            if bases:
                keeps.append((a, b, bases))

    def over(a_cs, b_cs):
        a_cs, b_cs = float(a_cs), float(b_cs)
        lo, hi = a_cs - SLACK_CS, b_cs + SLACK_CS
        taken, spans = set(), []
        for a, b, own in mutes:
            if a >= hi or b <= lo:
                continue
            taken |= own
            if not own and a < b_cs and b > a_cs:
                spans.append((max(a, a_cs), min(b, b_cs)))
        kept = set()
        for a, b, bases in keeps:
            if a < hi and b > lo:
                kept |= bases
        total, end = 0.0, None
        for a, b in sorted(spans):
            if end is None or a > end:
                total, end = total + (b - a), b
            elif b > end:
                total, end = total + (b - end), b
        unplaced = total / (b_cs - a_cs) if b_cs > a_cs else 0.0
        taken_bases = set()
        if lx is not None:
            taken_bases = set(hit[2] for hit in (lx.match_any(t) for t in taken) if hit)
        ones = set(_one(t) for t in taken)

        def hidden(word):
            for n in _tokens(word):
                if n in taken or _one(n) in ones:
                    return True
                hit = lx.match_any(n) if lx is not None else None
                if hit and (hit[2] in taken_bases or hit[2] not in kept):
                    return True
            return False
        return hidden, min(1.0, unplaced)
    return over


def said(text, hidden=None, words=None, noises=False):
    """PURE. One caption -> the lines of it that are shown ([] when nothing in it is said).
    Sounds, songs and speaker labels go (dialogue.rows and unnamed; subtitles.clean mends the OCR's
    capital I); a line of noises goes; a hidden word becomes MASK. Two speakers keep their dashes.
    `words`, a list, is given what each MASK of the answer stands for, in order ("" for a dash
    of the film's own), and then a line that is nothing but a hidden word stays: lineword.fit
    says what becomes of it. Those words are for lineword alone and are never shown.
    `noises`: a line of nothing but "Yeah." or "Oh!" stays (texttracks.py, where the scene is seen and heard)."""
    out = []
    for raw in dialogue.rows(text):
        line = subtitles.clean(dialogue.unnamed(raw))
        if not line or not (dialogue._WORD.findall(line) if noises else dialogue._speech_words(line)):
            continue
        if hidden:
            # Each hidden word between marks, so that a run of them, which is one MASK, is
            # still known word by word.
            line = line.replace(_OPEN, "").replace(_CLOSE, "").replace(MASK, _OPEN + _CLOSE)
            line = _WORDISH.sub(lambda m: _OPEN + m.group(0) + _CLOSE if hidden(m.group(0))
                                else m.group(0), line)
            runs = []

            def mask(m):
                runs.append(" ".join(x for x in _INSIDE.findall(m.group(0)) if x))
                return MASK
            line = _RUN.sub(mask, line)
            if words is None and not dialogue._speech_words(line.replace(MASK, " ")):
                continue                               # nothing left but what was hidden
            if words is not None:
                words.extend(runs)
        out.append((bool(_DASH.match(raw)), line))
    if len(out) >= 2 and all(d for d, _l in out):
        rows = ["- " + l for _d, l in out]
    else:
        rows = [l for _d, l in out]
    if len(rows) > captions.MAX_SPOKEN_LINES or any(len(r) > captions.SPOKEN_WRAP + 6 for r in rows):
        rows = captions.wrap(" ".join(rows), captions.SPOKEN_WRAP, captions.MAX_SPOKEN_LINES)
    return rows


def pick_track(cues, stretches_cs):
    """PURE. The ONE subtitle track whose lines are shown: the one saying the most during the
    black stretches (so a track that is only signs and songs is not chosen), the plain
    dialogue track before the SDH one where they say the same. None when no track says
    anything there."""
    score, role = {}, {}
    for c in cues or []:
        if not isinstance(c, dict) or c.get("track") is None:
            continue
        try:
            a = float(c.get("start_cs"))
            b = float(c.get("end_cs") if c.get("end_cs") is not None else a + 300)
        except (TypeError, ValueError):
            continue
        if not any(a < hi and b > lo for lo, hi in stretches_cs or []):
            continue
        if said(c.get("text")):
            score[c["track"]] = score.get(c["track"], 0) + 1
            role[c["track"]] = c.get("role")
    if not score:
        return None

    def rank(track):
        r = role.get(track)
        return (-score[track], ROLE_ORDER.index(r) if r in ROLE_ORDER else len(ROLE_ORDER),
                str(track))
    return sorted(score, key=rank)[0]


def from_words(words):
    """PURE. The transcript as captions, for a film with no subtitles: [{start_cs, end_cs,
    text, track}]. Words more guessed than heard and bare noises are not lines."""
    out, cur, timed = [], None, []
    for w in words or []:
        try:
            a = float(w.get("start_cs"))
            b = float(w.get("end_cs") if w.get("end_cs") is not None else a + 30)
            prob = float(w.get("prob")) if w.get("prob") is not None else 1.0
        except (AttributeError, TypeError, ValueError):
            continue
        timed.append((a, b, prob, w))
    for a, b, prob, w in sorted(timed, key=lambda r: r[:2]):
        text = " ".join(str(w.get("text") or "").split())
        if not text or prob < MIN_WORD_PROB or not dialogue._speech_words(text):
            continue
        if cur and (a - cur["end"] > WORD_GAP_CS or a - cur["start"] > WORD_LINE_CS
                    or len(cur["text"]) + 1 + len(text) > WORD_LINE_CHARS):
            out.append(cur)
            cur = None
        if cur is None:
            cur = {"start": a, "end": b, "text": text}
        else:
            cur["end"], cur["text"] = max(cur["end"], b), cur["text"] + " " + text
    if cur:
        out.append(cur)
    return [{"start_cs": c["start"], "end_cs": c["end"] + WORD_TAIL_CS,
             "text": c["text"][0].upper() + c["text"][1:], "track": "transcript",
             "role": "transcript"} for c in out]


def _stretches(tracks):
    """PURE. [(lo, hi)] frames that are black: the tracks' spans, merged."""
    spans = sorted((int(t["start_frame"]), int(t["end_frame"])) for t in tracks or []
                   if int(t["end_frame"]) > int(t["start_frame"]))
    out = []
    for lo, hi in spans:
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def where_silent(tracks, silent):
    """PURE. [{"start_frame", "end_frame"}]: the frames that are black AND have their sound
    off, track-shaped so `lines` takes them as it takes tracks. `silent` is [(lo, hi)] frames
    under a FULL mute (a scene decided black and muted, or a stretch VidAngel takes the sound
    of): a single muted word is a moment of quiet inside a scene that is otherwise heard, and
    is not one. A black screen that keeps its sound gives nothing: what is said there is
    heard (user-dictated 2026-12-27, the module's docstring)."""
    quiet = []
    for s in silent or []:
        try:
            lo, hi = int(s[0]), int(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        if hi > lo:
            quiet.append((lo, hi))
    merged = []
    for lo, hi in sorted(quiet):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    out = []
    for lo, hi in _stretches(tracks):
        for a, b in merged:
            x, y = max(lo, a), min(hi, b)
            if y > x:
                out.append({"start_frame": x, "end_frame": y})
    return out


def lines(tracks, cues, words, rate, over=None, limit=MAX_LINES):
    """PURE. ([{"id", "start_frame", "end_frame", "text"}], info): what is said during the
    stretches in `tracks` (the render passes where_silent's: black with the sound off), each
    line on the frames its caption is up for and never outside them. `text` is one or two lines
    joined by a line break; a row with a dash in it also carries "muted", the word each dash
    stands for (said()), which lineword.fit reads and takes away. `over` is hush()'s answer (what
    the edition mutes for a word, by time); without it nothing is hidden. `info` says where
    the lines came from ("subtitles" and the track, or "transcript"), how many are shown and how
    many carry a hidden word. A line under a mute with no word carries "under": True and the film's
    "names" in it: what may be shown of it is lineword.fit's to say (cleartalk.py)."""
    info = {"source": None, "track": None, "shown": 0, "masked": 0}
    black = _stretches(tracks)
    if not black:
        return [], info

    def cs(frame):
        t = timing.frames_to_seconds(int(frame), rate)
        return None if t is None else float(t) * 100.0

    black_cs = [(cs(lo), cs(hi)) for lo, hi in black]
    if any(a is None or b is None for a, b in black_cs):
        return [], info
    fps = captions._fps(rate)
    track = pick_track(cues, black_cs)
    if track is not None:
        rows = [c for c in cues if isinstance(c, dict) and c.get("track") == track]
        info.update(source="subtitles", track=track)
    else:
        rows = from_words(words)
        if rows:
            info.update(source="transcript", track="transcript")
    out, timed = [], []
    names = cleartalk.names_in(c.get("text") for c in rows)
    for c in rows:
        try:
            a = float(c.get("start_cs"))
            b = float(c.get("end_cs") if c.get("end_cs") is not None else a + 300)
        except (AttributeError, TypeError, ValueError):
            continue
        timed.append((a, b, c))
    for a, b, c in sorted(timed, key=lambda r: r[:2]):
        fa, fb = timing.seconds_to_frames(a / 100.0, rate), timing.seconds_to_frames(b / 100.0, rate)
        if fa is None or fb is None or int(fb) <= int(fa):
            continue
        fa, fb = int(fa), int(fb)
        shown, behind = None, []
        hidden, unplaced = over(a, b) if over else (None, 0.0)
        for lo, hi in black:
            if fa >= hi or fb <= lo:
                continue
            x, y = max(fa, lo), min(fb, hi)
            # Its tail as the black begins, or its head as the black ends: shown only if that
            # is long enough to read anything of it.
            if fps > 0 and (y - x) / fps < MIN_SECONDS and (y - x) < (fb - fa):
                continue
            if shown is None:
                shown = said(c.get("text"), hidden, behind)
                if not shown:
                    break
            out.append({"id": "%s%04d" % (PREFIX, len(out) + 1), "start_frame": x,
                        "end_frame": y, "text": "\n".join(shown)})
            if behind:
                out[-1]["muted"] = list(behind)
            if unplaced >= HIDE_UNPLACED:
                out[-1].update(under=True, names=sorted(n for n in names if n in out[-1]["text"]))
            if MASK in "\n".join(shown):
                info["masked"] += 1
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    info["shown"] = len(out)
    if not out:
        info.update(source=None, track=None)
    return out, info


def digest(rows):
    """PURE. What the picture depends on: every line and the frames it is on."""
    blob = json.dumps([[int(r["start_frame"]), int(r["end_frame"]), r["text"]] for r in rows or []])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def load(scan_dir):
    """(cues, words, why). What the scan left: subtitles.json and words.json. A file that is
    not there is not an error: a film may have no subtitles, and then the transcript speaks."""
    cues, words, why = [], [], ""
    if not scan_dir:
        return cues, words, "the film's scan folder is not known"
    doc = subtitles.load(scan_dir)
    if isinstance(doc, dict) and isinstance(doc.get("cues"), list):
        cues = doc["cues"]
    try:
        with open(os.path.join(scan_dir, "words.json")) as f:
            got = json.load(f)
        if isinstance(got, list):
            words = got
    except (OSError, ValueError):
        pass
    if not cues and not words:
        why = "the scan left no subtitles and no transcript (%s)" % scan_dir
    return cues, words, why
