"""A swear word that is SEEN (a sign, a shirt, a phone, a page) is looked for in the film's picture, and the screen is
black while it is there. Decided 2026-12-29: VidAngel marks such a word like one that is said, so it muted a second in
which nobody says it, and the word itself stayed on the screen, at G too.

Which marks are of that kind stands in the tag ("seen", written.of). About each this module finds out:

  WHEN   VidAngel's times are six-second slots and the film's offset is known to about a second, so the word is
         somewhere in a window of eight seconds or more (slotfit.slot_window).
  WHERE  the describing model is shown four pictures a second of it and asked whether that word is written there. What
         it says it read is held against the word HERE (holds): its "yes" alone is worth nothing.
  THEN   read: black while it is there and half a second more on both sides, also beyond the window.
         Not read, or nobody could look: all of the window is black. A person at VidAngel saw it there, so
         "we did not find it" does not mean that it is gone. The same for a mark that is a sentence about the writing and
         not the word: nobody can say which writing it means (844 of 2,909 such marks).

LOOK BEFORE COVERING. VidAngel marks the copy it plays, and that one has a foreign film's subtitles in its picture. Ours has
them as a track, and nothing in the picture to cover. A mark is let go for that only where the word IS in our
subtitles at that time and nobody is heard saying it (explained).

The black screen keeps its sound: what is written makes none.
"""

import hashlib
import json
import os
import re
import shutil
import unicodedata

import cancel
import card
import describe
import ffexpr
import frames as frames_mod
import probe
import procs
import shots as shots_mod
import slotfit
import timing
import versions
import vidalign
import worker
import written

CATEGORY = "seen"
LABEL = "Written word"
FILE_NAME = "seen.json"

# Scott Pilgrim puts single words on the screen for about half a second each: two looks a second miss some.
LOOKS_A_SECOND = 4
MARGIN_S = 0.5          # a person still reads what a reader has lost: turned away, blurred, half out of the picture
SCRAP_S = 1.0           # less of the picture than this is not shown between two black screens, or up to a cut
SAME_SHOT_S = 5.0       # in one shot the word was there between two looks that have it, read or not
AROUND_S = 2.0          # looked at on both sides of the window from the start...
FURTHER_S = 30.0        # ...and further out, twice as far each time, while it is still there

# The film's own picture and not the scan's small copy: the word in the palm of a hand (Drive) is a grey line there.
WIDTH = 1920
NEW_SEEK_FRAMES = 240
# ASKED FOR THE WORD, not for everything that is written. MEASURED 2026-12-29 on 60 pictures of 13 films: so it found the
# word in all 28 that show it, and in 63 questions about a word that is not there it said yes twice, both times on one
# picture with half of some red letters in it. Asked to read everything it missed 7 of 41 (on a shirt, on a door, in a
# page full of writing).
ASK = ('Is the word %s (or a longer word with it inside%s) written anywhere in this image? If it is, output the place of '
       'every such word in JSON format as [{"bbox_2d": [x1, y1, x2, y2], "text_content": "text"}, ...]. If it is not, output [].')
STANDS_FOR = {"fuck": "WTF", "god": "OMG", "ass": "LMAO"}
MAX_NEW_TOKENS = 256
CARD_ROOM_MIB = 1300    # besides what describing needs: these pictures are five times as big

NOT_READ = "it was looked for and could not be read"
NO_WORD = "VidAngel says that something is written there and not what, so there is no word to look for"
OF_THEIR_COPY = "a subtitle of the copy VidAngel plays: here it is in the subtitles, not in the picture"


# --- what is looked for -----------------------------------------------------------------------

def _looked_for(tag):
    """PURE. (words of our own list, how VidAngel wrote one that is not on it): one of them is empty, and both are for a
    sentence. That tells ABOUT the writing: one word of it found says nothing of what else is written there."""
    kind, what = slotfit.meaning(tag.get("description"))
    if kind == "word":
        ours = slotfit._written_kinds(what)
        return (ours, None) if ours else (frozenset(), what)
    if kind == "remark":
        return frozenset(), None
    return frozenset(slotfit.LEAF_WORDS.get(written.TWIN.get(tag.get("leaf_id")), ())), None


def wants(join, tags, rate, total):
    """PURE. A row for every mark that is seen: {"tag", "words" and "written" (_looked_for), "says", "first", "last"}.
    Frames, and the last one is not in it."""
    fit, pad = vidalign._placing(join)
    out = []
    for t in tags or []:
        if not isinstance(t, dict) or not t.get("seen"):
            continue
        lo, hi = slotfit.slot_window(fit, t["start"], t["end"], pad)
        first = timing.seconds_to_frames(max(0.0, lo), rate)
        last = min(int(total), timing.seconds_to_frames(max(0.0, hi), rate))
        if last <= first:
            continue
        words, spelled = _looked_for(t)
        out.append({"tag": t.get("tag_id"), "words": words, "written": spelled, "says": t.get("description") or "",
                    "first": first, "last": last})
    return out


def question(want):
    """PURE. What the model is asked of every picture for one mark, or None for a mark that names no word."""
    words = sorted(want.get("words") or ())
    if not words and want.get("written"):
        known = sorted(slotfit._known_only_there())
        words = [" ".join(next((k for k in known if slotfit._fits(w, k)), w) if "*" in w else w for w in want["written"])]
    if not words:
        return None
    short = ['"%s"' % STANDS_FOR[w] for w in words if w in STANDS_FOR]
    return ASK % (" or ".join('"%s"' % w for w in words), ", or letters that stand for it like " + short[0] if short else "")


# --- what was read, and whether it is the word ------------------------------------------------

def rows(said):
    """PURE. [(line, its box or None)] the model read in one picture, [] for none, None where that is no answer. A page
    full of text is cut off at MAX_NEW_TOKENS: the lines it got to count."""
    text = said if isinstance(said, str) else ""
    at = text.find("[")
    if at < 0:
        return None
    if re.match(r"\[\s*\]", text[at:]):
        return []
    out, decode = [], json.JSONDecoder()
    while True:
        at = text.find("{", at)
        if at < 0:
            return out or None
        try:
            row, at = decode.raw_decode(text, at)
        except ValueError:
            return out or None
        line, box = row.get("text_content"), row.get("bbox_2d")
        if isinstance(line, str):
            whole = isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)
            out.append((line, tuple(box) if whole else None))


_TOKEN = re.compile(r"[\w'*@$!|+#%\u20ac]+", re.UNICODE)
_LOOKS_LIKE = str.maketrans("013457@$!|+\u20ac", "oieastasiite")
# Letters that stand for a listed word. Not "SOB", "POS" or "BS", which stand for other things as well.
_SHORT = {"wtf": ("fuck",), "stfu": ("fuck",), "gtfo": ("fuck",), "ffs": ("fuck",), "fml": ("fuck",), "idgaf": ("fuck",),
          "omg": ("god",), "omfg": ("god", "fuck"), "lmao": ("ass",), "lmfao": ("ass", "fuck"),
          "jfc": ("jesus", "christ", "fuck")}
_SMALL = frozenset("a i am an as at be do go he hi if in is it me my no of on or so to up us we".split())
_ALSO = {"god": ("goddamn",), "damn": ("goddamn",)}


def _tokens(text):
    """PURE. The words of a written line in small letters, with the signs people put in the place of letters."""
    text = unicodedata.normalize("NFKC", text or "").replace("\u2019", "'").lower().replace("_", " ")
    return [t for t in (t.strip("!'#|+") for t in _TOKEN.findall(text)) if t]


def _spelled_out(token):
    """PURE. What a written word can be read as: "sh1t", "fvck", "fuuuck", "phuck"."""
    signs = sum(1 for c in token if not c.isalpha())
    if signs > len(token) - signs:
        return []                               # a price or a house number: "455"
    plain = token.translate(_LOOKS_LIKE)
    out = [plain, re.sub(r"(.)\1{2,}", r"\1", plain), re.sub(r"(.)\1{2,}", r"\1\1", plain)]
    if plain.startswith("ph"):
        out.append("f" + plain[2:])
    if not re.search("[aeiou]", plain):
        out.append(plain.replace("v", "u"))
    return out


def _bases(tokens, lx):
    """PURE. Every word of our list that is written in these tokens."""
    out = set()

    def take(hit):
        if hit:
            out.add(hit[2])
    for t in tokens:
        take(lx.match_any(t))
        for form in _spelled_out(t):
            take(lx.match(form))
            out.update(_SHORT.get(form, ()))
    # Painted letter by letter ("F U C K"), or read in two halves ("FU CK"). The whole run of letters is asked, so
    # "C L A S S" is no "ass", and two halves count only as exactly the word: "of UCKFIELD" holds none.
    at = 0
    while at < len(tokens):
        end = at
        while end < len(tokens) and len(tokens[end]) == 1:
            end += 1
        if end - at >= 3:
            run = "".join(tokens[at:end])
            take(lx.match(run))
            out.update(_SHORT.get(run, ()))
        at = max(end, at + 1)
    for one, two in zip(tokens, tokens[1:]):
        if len(one) > 1 and len(two) > 1 and one not in _SMALL and two not in _SMALL:
            take(lx.index.get(one + two))
    return out


def _as_written(tokens, spelled):
    """PURE. Is a word that is on no list of ours in these tokens, spelled like that? Stars stand for a word we
    know from elsewhere, never for any that fits: "sk*nk" is no "skunk"."""
    for word in spelled:
        forms = [k for k in slotfit._known_only_there() if slotfit._fits(word, k)] if "*" in word else [word]
        if not any(slotfit._fits(f, t) for f in forms for t in tokens):
            return False
    return bool(spelled)


def holds(text, want, lx):
    """PURE. Is the marked word in this written line?"""
    tokens = _tokens(text)
    if want.get("written") and _as_written(tokens, want["written"]):
        return True
    words = set(want.get("words") or ())
    for w in list(words):
        words.update(_ALSO.get(w, ()))
    return bool(words) and bool(words & _bases(tokens, lx))


def partly(text, want):
    """PURE. Is a piece of the word in this line, its beginning or its end ("FUC", "UCK")? A hand is over it or it leaves the
    picture. Next to where the word was read that is still the word; alone it proves nothing."""
    whole = [w for w in list(want.get("words") or ()) + list(want.get("written") or ()) if "*" not in w]
    for t in _tokens(text):
        t = t.translate(_LOOKS_LIKE)
        if len(t) < 2 or t in _SMALL:
            continue
        if any(len(t) < len(w) and (w.startswith(t) and 2 * len(t) >= len(w) or w.endswith(t) and len(t) > 2)
               for w in whole):
            return True
    return False


# --- which frames -----------------------------------------------------------------------------

def samples(first, last, rate, shots):
    """PURE. The frames of [first, last) that are looked at: LOOKS_A_SECOND, the last one, and the first and the last of
    every shot, since a cut ends a black screen (covered) and nobody may guess what stands beside it."""
    out = set(range(first, last, timing.sample_stride(rate, LOOKS_A_SECOND) or 6))
    out.add(last - 1)
    for a, b in shots or []:
        out.update(f for f in (a, b - 1) if first <= f < last)
    return sorted(out)


def _frames_in(seconds, rate):
    return timing.seconds_to_frames(seconds, rate)


def _merged(spans, gap=0):
    """PURE. Spans in order, those with no more than `gap` between them as one."""
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def covered(found, doubtful, frames, rate, shots):
    """PURE. [(first, last)): what is black for a word that was read at the looks `found`. `doubtful` are looks that failed or
    have a piece of it: beside one that has it they have it too."""
    margin, scrap, one_shot = (_frames_in(s, rate) for s in (MARGIN_S, SCRAP_S, SAME_SHOT_S))
    have, maybe = set(found), set(doubtful)
    for order in (sorted(frames), sorted(frames, reverse=True)):
        beside = False
        for f in order:
            beside = f in have or (beside and f in maybe)
            if beside:
                have.add(f)
    spans, before = [], None
    for f in sorted(have):
        i = shots_mod.shot_index_for_frame(shots, f)
        sa, sb = shots[i] if i is not None else (0, f + margin + 1)
        a, b = max(sa, f - margin), min(sb, f + margin + 1)
        if before is not None and before[1] == i and f - before[0] <= one_shot:
            a = min(a, before[0])
        spans.append((sa if a - sa < scrap else a, sb if sb - b < scrap else b))
        before = (f, i)
    return _merged(spans, scrap)


# --- what comes of a mark ----------------------------------------------------------------------

def explained(want, cues, words, rate, lx, foreign=()):
    """PURE. Is the marked word in OUR subtitles at that time, and said by nobody? Then it is a subtitle of the copy VidAngel
    plays. `foreign` are the lines for what is said in another language: of those nobody asks who says them, since the
    listener writes such talk down in English too."""
    cs = 100.0 / float(timing.parse_rate(rate))
    lo, hi = want["first"] * cs, want["last"] * cs

    def there(items):
        return any(float(x["end_cs"]) >= lo and float(x["start_cs"]) <= hi and holds(x.get("text"), want, lx)
                   for x in items or [])
    return there(foreign) or (there(cues) and not there(words))


def verdict(want, frames, reads, rate, shots, cues, words, lx, why="", foreign=()):
    """PURE. {"found", "black", "why"} of one mark. `reads` is {frame: rows()}, None for a look that failed, and `why` what
    stood in its way. "found" is True, False (looked, and it is not there to be read) or None (nobody could say)."""
    lines = dict((f, [t for t, _box in reads[f]]) for f in frames if reads.get(f) is not None)
    failed = [f for f in frames if f not in lines]
    have = [f for f in sorted(lines) if any(holds(t, want, lx) for t in lines[f])]
    maybe = failed + [f for f in lines if any(partly(t, want) for t in lines[f])]
    black = covered(have, maybe, frames, rate, shots)

    def marked(some):
        return any(want["first"] <= f < want["last"] for f in some)
    if marked(have):
        return {"found": True, "black": black, "why": ""}
    all_of_it = _merged(black + [(want["first"], want["last"])])
    if marked(failed):
        return {"found": None, "black": all_of_it, "why": why or "some of its pictures could not be read"}
    if explained(want, cues, words, rate, lx, foreign):
        return {"found": False, "black": black, "why": OF_THEIR_COPY}
    return {"found": False, "black": all_of_it, "why": NOT_READ}


def cards(marks, shots, tags, rate):
    """PURE. A raw moment (vidalign.visual_seeds' shape) for each black screen. It says nothing of the word: the map, the
    black screen and the page all speak from it."""
    roots = dict((t.get("tag_id"), t.get("root")) for t in tags or [] if isinstance(t, dict))
    out = []
    for a, b in _merged([s for m in marks for s in m["black"]], _frames_in(SCRAP_S, rate)):
        ids = [t for m in marks if any(x < b and y > a for x, y in m["black"]) for t in m["tags"]]
        out.append({"category": CATEGORY, "label": LABEL, "start_frame": a, "end_frame": b,
                    "shot_id": shots_mod.shot_index_for_frame(shots, a), "severity": 1, "confidence": 1.0,
                    "bucket": "review", "sources": ["vidangel"], "coarse_boxes": [], "suggested_decision": "blackout",
                    "vidangel": {"tags": ids, "confirmed": True, "heading": roots.get(ids[0])},
                    "note": "VidAngel: a word that is written in the picture"})
    return out


def summary(record):
    """PURE. What came of a film's marks, in one line of the scan's report."""
    marks = record["marks"]
    line = "%d of %d read in the picture" % (sum(1 for m in marks if m["found"]), len(marks))
    for rest, what in (([m for m in marks if not m["found"] and not m["black"]], "nothing to cover"),
                       ([m for m in marks if not m["found"] and m["black"]], "black for all of the marked time")):
        if rest:
            line += "; %d %s (%s)" % (len(rest), what, "; ".join(sorted(set(m["why"] for m in rest))))
    return line


# --- looking ------------------------------------------------------------------------------------

def build_stills_command(ffmpeg, source, wanted, rate, late, hdr, pattern):
    """PURE. The frames `wanted` (close together, ascending) of the film, each a JPEG. They are picked by their count from
    the frame that was sought: a frame number is never made of a timestamp. And they leave a second apart (setpts), since
    two neighbours can fall on one tick of the encoder's clock and it stops at the second of them."""
    at = timing.seek_seconds(wanted[0], rate, late=late)
    pick = ffexpr.any_of(["eq(n,%d)" % (f - wanted[0]) for f in wanted])
    return ([ffmpeg, "-nostdin", "-hide_banner", "-v", "error"] + ([] if at is None else ["-ss", "%.6f" % at])
            + ["-i", source, "-map", "0:v:0", "-an", "-sn", "-vf",
               "select='%s',setpts=N/TB,scale='min(%d,iw)':-2:flags=area,%s" % (
                   pick, WIDTH, frames_mod.tonemap_chain() if hdr else "format=yuv420p"),
               "-fps_mode", "passthrough", "-frames:v", str(len(wanted)), "-q:v", "2", "-start_number", "0", "-y", pattern])


def _groups(frames):
    """PURE. Frames that one decode can bring, since each decode starts with a seek."""
    out = []
    for f in sorted(frames):
        if out and f - out[-1][-1] <= NEW_SEEK_FRAMES:
            out[-1].append(f)
        else:
            out.append([f])
    return out


def stills(source, frames, rate, hdr, work_dir, ffmpeg=None, abort=None, on_frames=None):
    """{frame: its JPEG} for those that came. A decode that brings another number of pictures than it was asked for
    brings none: nobody could say which frame is which."""
    out, late, done = {}, probe.late_of(source), 0
    for wanted in _groups(frames):
        part = os.path.join(work_dir, "part")
        shutil.rmtree(part, ignore_errors=True)
        os.makedirs(part)
        try:
            r = procs.run_capture(build_stills_command(ffmpeg or versions.FFMPEG, source, wanted, rate, late, hdr,
                                                       frames_mod.name_pattern(part, "%06d.jpg")), abort=abort)
        except Exception:                       # it is not looked at then, and all of its time is black
            r = None
        if cancel.stopped(abort):
            break
        got = sorted(os.listdir(part))
        if r is not None and r.returncode == 0 and len(got) == len(wanted):
            for f, name in zip(wanted, got):
                out[f] = os.path.join(work_dir, "f%08d.jpg" % f)
                os.replace(os.path.join(part, name), out[f])
        done += len(wanted)
        if on_frames:
            on_frames(done, len(frames))
    shutil.rmtree(os.path.join(work_dir, "part"), ignore_errors=True)
    return out


def _write(path, doc):
    with open(path + ".part", "w") as f:
        json.dump(doc, f)
    os.replace(path + ".part", path)


def _key(ask):
    """PURE. What an answer is kept under: its frame and its question."""
    return "%08d-%s" % (ask[0], hashlib.sha1(ask[1].encode("utf-8")).hexdigest()[:10])


class _Reader(object):
    """What the model reads in frames of one film. An answer is kept (seen.json) and never asked for twice."""

    def __init__(self, source, rate, hdr, work_dir, ident, seam, ffmpeg, abort, on_progress):
        self.source, self.rate, self.hdr, self.dir, self.ffmpeg = source, rate, hdr, work_dir, ffmpeg
        self.seam, self.abort, self.on_progress, self.why, self.said = seam, abort, on_progress, "", {}
        self.ident = "%s/%s/%d" % (ident, describe.model_name(describe.manifest()), WIDTH)
        try:
            with open(os.path.join(work_dir, FILE_NAME)) as f:
                doc = json.load(f)
            self.said = doc["said"] if doc["ident"] == self.ident else {}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def read(self, asks):
        """{(frame, question): rows()} for these, as far as it got; `self.why` is what stood in the way."""
        todo = [a for a in asks if _key(a) not in self.said]
        if todo and not self.why:
            self.why = self._ask(todo)
        return dict((a, rows(self.said.get(_key(a)))) for a in asks)

    def _ask(self, todo):
        ok, why = self.seam["ready"]()
        if not ok:
            return why
        os.makedirs(self.dir, exist_ok=True)
        pictures = stills(self.source, sorted(set(f for f, _q in todo)), self.rate, self.hdr, self.dir, self.ffmpeg, self.abort)
        can = [a for a in todo if a[0] in pictures]
        spec_path, said_path = (os.path.join(self.dir, n) for n in ("spec.json", "said.json"))
        tries = 0
        while True:
            left = [a for a in can if _key(a) not in self.said]
            if cancel.stopped(self.abort):
                return cancel.REASON
            if not left:
                return "" if len(can) == len(todo) else "some of its pictures could not be decoded"
            _write(spec_path, {"model": describe.MODEL_DIR, "max_new_tokens": MAX_NEW_TOKENS,
                               "items": [{"id": _key(a), "images": [pictures[a[0]]], "question": a[1]} for a in left]})
            if os.path.exists(said_path):
                os.unlink(said_path)
            hold, why = self.seam["take"]()
            if hold is None:
                return why
            before = len(can) - len(left)
            try:
                ok, got = self.seam["run"](spec_path, said_path, abort=self.abort, on_progress=self.on_progress and (
                    lambda n, _t: self.on_progress(before + n, len(can))))
            finally:
                hold.release()
            new = self._keep(said_path)
            if not ok and got == procs.GAVE_WAY:
                continue                        # card.take waits for the end of the session
            tries += 1
            if not new or tries >= describe.ASK_TRIES:
                return str(got) if not ok else "some of its pictures got no answer"

    def _keep(self, said_path):
        try:
            with open(said_path) as f:
                got = dict((r["id"], r["text"]) for r in json.load(f)["results"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0
        self.said.update(got)
        _write(os.path.join(self.dir, FILE_NAME), {"ident": self.ident, "said": self.said})
        return len(got)

    def forget_pictures(self):
        for name in os.listdir(self.dir) if os.path.isdir(self.dir) else []:
            if name != FILE_NAME:
                os.unlink(os.path.join(self.dir, name))


def _model(abort=None):
    """Who is asked, and how the graphics card is had for it."""
    return {"ready": describe.model_ready, "run": worker.run_describe,
            "take": lambda: card.take(describe.card_need(describe.manifest()) + CARD_ROOM_MIB, abort=abort)}


def ensure(join, tags, source, rate, total, shots, cues, hdr, work_dir, lx, words=None, ident="", abort=None,
           on_progress=None, ask=None, ffmpeg=None, foreign=None):
    """([raw moment], record or None). Every mark of `tags` that is seen is looked for in the film, and what comes of it is a
    black screen, or nothing where the word is only in the subtitles. It never raises for the model's sake and never
    says "nothing there" for want of one. ([], None) for a film without such a mark, and for one that was stopped.
    `foreign()` gives the lines for what is said in another language; it is only asked for a mark nothing else explains."""
    todo = wants(join, tags, rate, total)
    if not todo:
        return [], None
    reader = _Reader(source, rate, hdr, work_dir, ident, ask or _model(abort), ffmpeg, abort, on_progress)
    around, near = _frames_in(AROUND_S, rate), _frames_in(MARGIN_S, rate)
    reach = [[max(0, w["first"] - around), min(total, w["last"] + around)] for w in todo]
    out = _frames_in(FURTHER_S, rate)
    asked = [question(w) for w in todo]
    while True:
        frames = [samples(a, b, rate, shots) for a, b in reach]
        asks = sorted(set((f, q) for q, some in zip(asked, frames) if q for f in some))
        read = reader.read(asks)
        if cancel.stopped(abort):
            return [], None
        reads = [dict((f, read.get((f, q))) for f in some) for q, some in zip(asked, frames)]
        around, further = around * 2, False
        for w, span, looked, mine in zip(todo, reach, frames, reads):
            have = [f for f in looked if any(holds(t, w, lx) for t, _box in mine[f] or [])]
            if have and have[0] - span[0] <= near and span[0] > max(0, w["first"] - out):
                span[0], further = max(0, w["first"] - out, w["first"] - around), True
            if have and span[1] - have[-1] <= near + 1 and span[1] < min(total, w["last"] + out):
                span[1], further = min(total, w["last"] + out, w["last"] + around), True
        if not further or reader.why:
            break

    def ruled(lines=()):
        return [dict(verdict(w, looked, mine, rate, shots, cues, words, lx, reader.why if q else NO_WORD, lines), tags=[w["tag"]],
                     first=w["first"], last=w["last"]) for w, q, looked, mine in zip(todo, asked, frames, reads)]
    marks = ruled()
    if foreign and any(m["found"] is False and m["black"] for m in marks):
        marks = ruled(foreign())
        if cancel.stopped(abort):
            return [], None
    reader.forget_pictures()
    return cards(marks, shots, tags, rate), {"marks": marks, "looks": len(asks)}
