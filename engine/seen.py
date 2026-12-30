"""A swear word that is SEEN (a sign, a shirt, a phone, a page) is looked for in the film's picture, and the screen is
black while it is there. Decided 2026-12-29: VidAngel marks such a word like one that is said, so it muted a second in
which nobody says it, and the word itself stayed on the screen, at G too.

Which marks are of that kind stands in the tag ("seen", written.of). About each this module finds out:

  WHEN   VidAngel's times are six-second slots and the film's offset is known to about a second, so the word is
         somewhere in a window of eight seconds or more (slotfit.slot_window).
  WHERE  the describing model is shown four pictures a second of it and asked whether that word is written there. What
         it says it read is held against the word HERE (holds): its "yes" alone is worth nothing.
  SURELY the places are shown once more, from near by, and all that is written there is asked for without naming the word
         (_sure). The model now and then finds the word it is asked for in other writing, and one such place used to
         free the rest of the window, where the word itself may be: one of them has to be confirmed first.
  THEN   read: black while it is there and half a second more on both sides, also beyond the window. In place of that
         black screen stands a box that goes with the word, where wordbox.py can prove one (`ensure`'s `place`).
         Not read, or nobody could look: all of the window is black. A person at VidAngel saw it there, so
         "we did not find it" does not mean that it is gone. The same for a mark that is a sentence about the writing and
         not the word: nobody can say which writing it means (844 of 2,909 such marks).

LOOK BEFORE COVERING. VidAngel marks the copy it plays, and that one has a foreign film's subtitles in its picture. Ours has
them as a track, and nothing in the picture to cover. A mark is let go for that only where the word IS in the film's own
subtitles at that time and nobody is heard saying it, or a line for talk in another language stands there (explained). Such a
mark is looked at once a second (few), and like any other one as soon as a trace of the word is read there, or an English
line where a subtitle would stand, whatever it says (subtitled): then our copy has them in its picture too.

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
import views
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
MISREAD_S = 1.0         # so near a look that has the word, other writing in its very place is the word (misread)
IN_ITS_PLACE = 0.5      # so much of the smaller of the two places lies on the other
FEW = 4                 # one look of so many where our own subtitles say the word (explained)
AROUND_S = 2.0          # looked at on both sides of the window from the start...
FURTHER_S = 30.0        # ...and further out, twice as far each time, while it is still there

# The film's own picture and not the scan's small copy: the word in the palm of a hand (Drive) is a grey line there.
WIDTH = views.WIDTH
VIEW_WIDE = 960         # a part of a picture is shown to the model this wide, or four times its size
NEW_SEEK_FRAMES = 240
# ASKED FOR THE WORD, not for everything that is written. MEASURED 2026-12-29 on 60 pictures of 13 films: so it found the
# word in all 28 that show it, and in 63 questions about a word that is not there it said yes twice, both times on one
# picture with half of some red letters in it. Asked to read everything it missed 7 of 41 (on a shirt, on a door, in a
# page full of writing).
ASK = ('Is the word %s (or a longer word with it inside%s) written anywhere in this image? If it is, output the place of '
       'every such word in JSON format as [{"bbox_2d": [x1, y1, x2, y2], "text_content": "text"}, ...]. If it is not, output [].')
STANDS_FOR = {"fuck": "WTF", "god": "OMG", "ass": "LMAO"}
# And for all that is written, where naming the word would help it along: a place it was read at (_sure), and what is left
# beside a painted one (wordbox._prove). Asked for the word there, the model does not mention half of it. MEASURED 2026-12-29 on
# 40 places from near by: it reads the word at every one where a person can (a palm, a black shirt in the dark), and at none of the
# four that only the first question had taken for it. But of the seven looks at a small dark wallet that IS the word it got one, and
# made up another word each time else ("CANDY", "SOUTH STREET"). So what it reads instead never uncovers a place.
LETTERS = ("Output every piece of writing that can be read in this image, also single letters and parts of words, in JSON format as "
           '[{"bbox_2d": [x1, y1, x2, y2], "text_content": "text"}, ...]. If there is none, output [].')
SUBTITLES = (0.0, 0.6, 1.0, 1.0)    # where a subtitle stands in a picture
LETTER_WIDE = 30        # ...and how wide one letter of it is at the most, in thousandths of the picture
MAX_NEW_TOKENS = 512    # about twenty lines with their places; what is written beside a word on a page is seven to ten
CARD_ROOM_MIB = 1300    # besides what describing needs: these pictures are five times as big

NOT_READ = "it was looked for and could not be read"
NOT_SURE = "what was taken for the word could not be read again from near by"
NO_WORD = "the filter list says that something is written there and not what, so there is no word to look for"
OF_THEIR_COPY = "a subtitle of the copy the filters were made for: here it is in the subtitles, not in the picture"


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

BROKE_OFF = (None, None)


def rows(said):
    """PURE. [(line, its box or None)] the model read in one picture, [] for none, None where that is no answer. On a page full
    of text it is cut off at MAX_NEW_TOKENS: the lines it got to count, and BROKE_OFF behind them says that there may be more."""
    text = said if isinstance(said, str) else ""
    at = text.find("[")
    if at < 0:
        return None
    if re.match(r"\[\s*\]", text[at:]):
        return []
    out, missing, end, decode = [], False, at + 1, json.JSONDecoder()
    while True:
        at = text.find("{", end)
        if at < 0:
            break
        try:
            row, end = decode.raw_decode(text, at)
        except ValueError:
            missing, end = True, at + 1
            continue
        line, box = row.get("text_content"), row.get("bbox_2d")
        if isinstance(line, str):
            whole = isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)
            out.append((line, tuple(box) if whole else None))
    if out and (missing or not text[end:].lstrip().startswith("]")):
        out.append(BROKE_OFF)
    return out or None


def complete(read):
    """PURE. Is this (of rows()) all that is written there? Only then does it say that a word is not."""
    return read is not None and BROKE_OFF not in read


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


def few(first, last, rate, shots):
    """PURE. The same for a mark that is explained: every FEW-th of them, and one in every shot."""
    out = set(range(first, last, FEW * (timing.sample_stride(rate, LOOKS_A_SECOND) or 6)))
    for a, b in shots or []:
        a, b = max(a, first), min(b, last)
        if a < b and not any(a <= f < b for f in out):
            out.add((a + b) // 2)
    return sorted(out)


def misread(want, looked, rate, shots, lx):
    """PURE. `looked` ({frame: rows()}) with the word added where the model took it for others: it makes up a word for letters it can
    hardly see. MEASURED 2026-12-29 on a small dark wallet: three other words, half a second before it read the right one there, and on
    the film a person reads it. So what is written in the word's very place, MISREAD_S or less from a look of the same shot that has it,
    is the word. In 357 other looks at five films such an answer came only where a piece of the word was read."""
    reach, out = _frames_in(MISREAD_S, rate), dict(looked)
    have = dict((f, [r for r in rows if holds(r[0], want, lx)]) for f, rows in looked.items() if rows)
    shot = dict((f, shots_mod.shot_index_for_frame(shots, f)) for f in have)
    for f in (f for f in have if not have[f]):
        word = [r for g, some in have.items() if shot[g] == shot[f] and abs(g - f) <= reach for r in some if r[1]]
        there = [box for _text, box in looked[f] if box
                 and any(max(views.on(box, [b]), views.on(b, [box])) >= IN_ITS_PLACE for _word, b in word)]
        if there:
            x0, y0, x1, y1 = zip(*there)
            out[f] = [(word[0][0], (min(x0), min(y0), max(x1), max(y1)))] + list(looked[f])
    return out


def places(want, looked, shots, lx):
    """PURE. [(frame, where in it the word was read)] that are asked about once more: of the marked time, and of every shot in it the
    first, the middle and the last one."""
    shot = {}
    for f in sorted(looked):
        for text, box in (looked[f] or [] if want["first"] <= f < want["last"] else []):
            if box and holds(text, want, lx):
                shot.setdefault(shots_mod.shot_index_for_frame(shots, f), []).append((f, views.back(box, None)))
    return [at for some in shot.values() for at in sorted(set((some[0], some[len(some) // 2], some[-1])))]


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

def of_the_film(cues):
    """PURE. The lines of the film's own tracks. A subtitle file beside it can be another cut's."""
    return [c for c in cues or [] if not str(c.get("track") or "").startswith("sidecar:")]


def subtitled(read):
    """PURE. Are there letters where a subtitle stands? `read` is what was read in that part of the picture (SUBTITLES): a line in our
    alphabet that crosses its middle, in letters no bigger than a subtitle's, whatever it says. Nobody could look is a yes."""
    def line(text, box):
        return re.search(r"[A-Za-z]{2}", text) and (box is None or (box[0] - 50 <= 500 <= box[2] + 50
                                                                    and box[2] - box[0] <= LETTER_WIDE * len(text)))
    return not complete(read) or any(line(text or "", box) for text, box in read)


def explained(want, cues, words, rate, lx, foreign=()):
    """PURE. Is the marked word in OUR subtitles at that time, and said by nobody? Then it is a subtitle of the copy VidAngel
    plays. `foreign` are the lines for what is said in another language: of those nobody asks who says them, since the
    listener writes such talk down in English too, nor what their words are, since another translation has other words."""
    cs = 100.0 / float(timing.parse_rate(rate))
    lo, hi = want["first"] * cs, want["last"] * cs

    def then(items):
        return [x.get("text") for x in items or [] if float(x["end_cs"]) >= lo and float(x["start_cs"]) <= hi]

    def there(items):
        return any(holds(text, want, lx) for text in then(items))
    if not (want.get("words") or want.get("written")):
        return False
    return bool(then(foreign)) or (there(cues) and not there(words))


def verdict(want, frames, reads, rate, shots, lx, why="", explained=False, sure=True):
    """PURE. {"found", "black", "why"} of one mark. `reads` is {frame: rows()}, None for a look that failed, and `why` what
    stood in its way. "found" is True, False (looked, and it is not there to be read) or None (nobody could say). `explained`: it is a
    subtitle of VidAngel's copy. Without `sure` nobody could confirm a place where it was read: it stays covered, and it frees
    nothing of the time that is marked."""
    lines = dict((f, [t for t, _box in reads[f]]) for f in frames if reads.get(f) is not None)
    have = [f for f in sorted(lines) if any(holds(t, want, lx) for t in lines[f])]
    failed = [f for f in frames if f not in have and not complete(reads.get(f))]
    maybe = failed + [f for f in lines if any(partly(t, want) for t in lines[f])]
    black = covered(have, maybe, frames, rate, shots)

    def marked(some):
        return any(want["first"] <= f < want["last"] for f in some)
    if marked(have) and sure:
        return {"found": True, "black": black, "why": ""}
    all_of_it = _merged(black + [(want["first"], want["last"])])
    if marked(have):
        return {"found": None, "black": all_of_it, "why": NOT_SURE}
    if marked(failed):
        return {"found": None, "black": all_of_it, "why": why or "some of its pictures could not be read"}
    if explained:
        return {"found": False, "black": black, "why": OF_THEIR_COPY}
    return {"found": False, "black": all_of_it, "why": NOT_READ}


def cards(marks, shots, tags, rate):
    """PURE. A raw moment (vidalign.visual_seeds' shape) for each black screen, and for each stretch in which a word has a box
    that goes with it ("boxes": those of every one of its frames, in the film's pixels; wordbox.py). It says nothing of the word:
    the map, the black screen and the page all speak from it. A box is one mark's alone, so a word that is left in at a level
    leaves the others theirs."""
    roots = dict((t.get("tag_id"), t.get("root")) for t in tags or [] if isinstance(t, dict))
    out = []

    def card(a, b, ids, **more):
        out.append(dict({"category": CATEGORY, "label": LABEL, "start_frame": a, "end_frame": b,
                         "shot_id": shots_mod.shot_index_for_frame(shots, a), "severity": 1, "confidence": 1.0,
                         "bucket": "review", "sources": ["vidangel"], "coarse_boxes": [], "suggested_decision": "blackout",
                         "vidangel": {"tags": ids, "confirmed": True, "heading": roots.get(ids[0])},
                         "note": "Marked: a word that is written in the picture"}, **more))
    for a, b in _merged([s for m in marks for s in m["black"]], _frames_in(SCRAP_S, rate)):
        card(a, b, [t for m in marks if any(x < b and y > a for x, y in m["black"]) for t in m["tags"]])
    for m in marks:
        for run in m.get("boxes") or []:
            card(run["first"], run["first"] + len(run["boxes"]), list(m["tags"]), boxes=run["boxes"], suggested_decision="box")
    return sorted(out, key=lambda c: c["start_frame"])


def summary(record):
    """PURE. What came of a film's marks, in one line of the scan's report."""
    marks = record["marks"]
    line = "%d of %d read in the picture" % (sum(1 for m in marks if m["found"]), len(marks))
    boxed = sum(1 for m in marks if m.get("boxed"))
    if boxed:
        line += ", %d with a box that goes with the word" % boxed
    for rest, what in (([m for m in marks if m["found"] and m["black"] and m["why"]], "black while it is there"),
                       ([m for m in marks if not m["found"] and not m["black"]], "nothing to cover"),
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
    """PURE. What an answer is kept under: its frame, its question, and what of the picture was shown (_Reader.read)."""
    said = ask[1] if len(ask) == 2 else ask[1] + json.dumps(ask[2])
    return "%08d-%s" % (ask[0], hashlib.sha1(said.encode("utf-8")).hexdigest()[:10])


class _Reader(object):
    """What the model reads in frames of one film. An answer is kept (seen.json) and never asked for twice."""

    def __init__(self, source, rate, hdr, work_dir, ident, seam, ffmpeg, abort, on_progress, follow=None, never=()):
        self.source, self.rate, self.hdr, self.dir, self.ffmpeg = source, rate, hdr, work_dir, ffmpeg
        self.follow, self.stills = follow or worker.run_follow, {}
        self.never = list(never or ())          # edges.unlooked: no picture of these frames, and no answer
        self.seam, self.abort, self.on_progress, self.why, self.said, self.asked = seam, abort, on_progress, "", {}, set()
        self.ident = "%s/%s/%d/%d" % (ident, describe.model_name(describe.manifest()), WIDTH, MAX_NEW_TOKENS)
        try:
            with open(os.path.join(work_dir, FILE_NAME)) as f:
                doc = json.load(f)
            self.said = doc["said"] if doc["ident"] == self.ident else {}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def read(self, asks):
        """{ask: rows()} for these, as far as it got; `self.why` is what stood in the way. An ask is (frame, question), or
        (frame, question, (part, boxes)): that part of the picture, or all of it for None, with these boxes painted black
        (parts of the picture, 0 to 1). One of a frame nobody may look at has no answer, and that stands in nobody's way."""
        may = [a for a in asks if not self.shut(a[0], a[0] + 1)]
        todo = [a for a in may if _key(a) not in self.said]
        self.asked.update(_key(a) for a in may)
        if todo and not self.why:
            self.why = self._ask(todo)
        got = dict.fromkeys(asks)
        got.update((a, rows(self.said.get(_key(a)))) for a in may)
        return got

    def shut(self, first, last):
        """Is one of the frames [first, last) one that nobody may look at?"""
        return any(a < last and first < b for a, b in self.never)

    def _ask(self, todo):
        ok, why = self.seam["ready"]()
        if not ok:
            return why
        os.makedirs(self.dir, exist_ok=True)
        pictures = self._shown(todo)
        can = [a for a in todo if a in pictures]
        spec_path, said_path = (os.path.join(self.dir, n) for n in ("spec.json", "said.json"))
        tries = 0
        while True:
            left = [a for a in can if _key(a) not in self.said]
            if cancel.stopped(self.abort):
                return cancel.REASON
            if not left:
                return "" if len(can) == len(todo) else "some of its pictures could not be decoded"
            _write(spec_path, {"model": describe.MODEL_DIR, "max_new_tokens": MAX_NEW_TOKENS,
                               "items": [{"id": _key(a), "images": [pictures[a]], "question": a[1]} for a in left]})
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

    def _shown(self, todo):
        """{ask: the picture for it} for those that could be made."""
        self.stills.update(stills(self.source, sorted(set(a[0] for a in todo) - set(self.stills)), self.rate, self.hdr, self.dir,
                                  self.ffmpeg, self.abort))
        out = dict((a, self.stills[a[0]]) for a in todo if len(a) == 2 and a[0] in self.stills)
        made = dict((_key(a), (a, os.path.join(self.dir, "v%s.jpg" % _key(a)))) for a in todo if len(a) == 3 and a[0] in self.stills)
        if made and not cancel.stopped(self.abort):
            spec_path, done_path = (os.path.join(self.dir, n) for n in ("views.json", "viewed.json"))
            _write(spec_path, {"pictures": [
                {"id": k, "image": self.stills[a[0]], "out": path, "crop": a[2][0], "boxes": a[2][1], "wide": VIEW_WIDE}
                for k, (a, path) in made.items()]})
            ok, got = self.follow(spec_path, done_path, abort=self.abort)
            try:
                with open(got if ok else os.devnull) as f:
                    out.update((made[k][0], made[k][1]) for k in json.load(f)["pictures"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return out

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


def _surely(reader, asks, shots):
    """What was read for these, and where that is no whole answer what was read in the picture beside it, of the same shot: the same
    question about the same picture has the same answer, and once in seventy that counts from 1 to 78."""
    def beside(f):
        i = shots_mod.shot_index_for_frame(shots, f)
        return f - 1 if i is not None and f + 1 >= shots[i][1] and f > shots[i][0] else f + 1
    got = reader.read(sorted(asks))
    other = dict((a, (beside(a[0]),) + tuple(a[1:])) for a in asks if not complete(got[a]))
    if other and not reader.why:
        more = reader.read(sorted(set(other.values())))
        got.update((a, more[b]) for a, b in other.items() if complete(more[b]))
    return got


def _sure(wants, reads, shots, reader, size, lx):
    """[is it the word] for each mark: at one of its places at least the word is among all that is written there, asked for from near by
    and without naming it."""
    small = views.picture_size(size)
    asks = [[(f, LETTERS, (views.rounded(views.near(at, *small)), ())) for f, at in places(w, mine, shots, lx)]
            for w, mine in zip(wants, reads)]
    read = _surely(reader, set(a for some in asks for a in some), shots)
    return [any(holds(text, w, lx) for a in some for text, _box in read[a] or []) for w, some in zip(wants, asks)]


def _model(abort=None):
    """Who is asked, and how the graphics card is had for it."""
    return {"ready": describe.model_ready, "run": worker.run_describe,
            "take": lambda: card.take(describe.card_need(describe.manifest()) + CARD_ROOM_MIB, abort=abort)}


def answers(asks, source, rate, hdr, work_dir, ident, abort=None, on_progress=None, ask=None, ffmpeg=None, never=()):
    """({(frame, question): the model's own words, or None}, what stood in the way): single pictures of a film, for whoever has a
    question of his own (edges.py). Kept in `work_dir`, a folder for nothing else, and never asked for twice."""
    reader = _Reader(source, rate, hdr, work_dir, ident, ask or _model(abort), ffmpeg, abort, on_progress, never=never)
    try:
        read = reader.read(asks)
    finally:
        reader.forget_pictures()
    return dict((a, None if read[a] is None and reader.shut(a[0], a[0] + 1) else reader.said.get(_key(a))) for a in asks), reader.why


def ensure(join, tags, source, rate, total, shots, cues, hdr, work_dir, lx, words=None, ident="", abort=None,
           on_progress=None, ask=None, ffmpeg=None, foreign=None, place=None, size=(1920, 1080), never=()):
    """([raw moment], record or None). Every mark of `tags` that is seen is looked for in the film, and what comes of it is a
    black screen, or nothing where the word is only in the subtitles. It never raises for the model's sake and never
    says "nothing there" for want of one. ([], None) for a film without such a mark, and for one that was stopped.
    `foreign()` gives the lines for what is said in another language; it is only asked for a word that `cues` do not explain.
    `place` (wordbox.place) puts a box that goes with the word where there would be black; without it all of that is black.
    `size` is the film's picture. `never` (edges.unlooked): frames nobody looks at; what is marked there is black."""
    todo = wants(join, tags, rate, total)
    if not todo:
        return [], None
    reader = _Reader(source, rate, hdr, work_dir, ident, ask or _model(abort), ffmpeg, abort, on_progress, never=never)
    around, near = _frames_in(AROUND_S, rate), _frames_in(MARGIN_S, rate)
    reach = [[max(0, w["first"] - around), min(total, w["last"] + around)] for w in todo]
    out = _frames_in(FURTHER_S, rate)
    asked, cues = [question(w) for w in todo], of_the_film(cues)
    lines = of_the_film(foreign()) if foreign and any(q and not explained(w, cues, words, rate, lx) for w, q in zip(todo, asked)) else ()
    if cancel.stopped(abort):
        return [], None
    # Parasite has 492 s of such marks, John Wick and Midsommar have them too: at four looks a second hours of looking at
    # pictures with nothing in them.
    quick = [explained(w, cues, words, rate, lx, lines) for w in todo]
    while True:
        frames = [few(w["first"], w["last"], rate, shots) if fast else samples(a, b, rate, shots)
                  for w, fast, (a, b) in zip(todo, quick, reach)]
        asks = set((f, q) for q, some in zip(asked, frames) if q for f in some)
        asks.update((f, LETTERS, (SUBTITLES, ())) for fast, some in zip(quick, frames) if fast for f in some)
        read = _surely(reader, asks, shots)
        if cancel.stopped(abort):
            return [], None
        reads = [misread(w, dict((f, read.get((f, q))) for f in some), rate, shots, lx) for w, q, some in zip(todo, asked, frames)]
        around, further = around * 2, False
        for i, (w, span, looked, mine) in enumerate(zip(todo, reach, frames, reads)):
            if quick[i]:
                quick[i] = not any(not complete(mine[f]) or any(holds(t, w, lx) or partly(t, w) for t, _box in mine[f])
                                   or subtitled(read[(f, LETTERS, (SUBTITLES, ()))]) for f in looked)
                further = further or not quick[i]
                continue
            have = [f for f in looked if any(holds(t, w, lx) for t, _box in mine[f] or [])]
            if have and have[0] - span[0] <= near and span[0] > max(0, w["first"] - out):
                span[0], further = max(0, w["first"] - out, w["first"] - around), True
            if have and span[1] - have[-1] <= near + 1 and span[1] < min(total, w["last"] + out):
                span[1], further = min(total, w["last"] + out, w["last"] + around), True
        if not further or reader.why:
            break

    sure = _sure(todo, reads, shots, reader, size, lx)
    if cancel.stopped(abort):
        return [], None
    marks = [dict(verdict(w, looked, mine, rate, shots, lx, reader.why if q else NO_WORD, fast, one), tags=[w["tag"]],
                  first=w["first"], last=w["last"]) for w, q, looked, mine, fast, one in zip(todo, asked, frames, reads, quick, sure)]
    if place:
        place(marks, todo, reads, shots, rate, reader, lx, abort=abort)
        if cancel.stopped(abort):
            return [], None
    reader.forget_pictures()
    for m in marks if never else []:            # a word found elsewhere in its time frees nothing there
        m["black"] = _merged(list(m["black"]) + [(max(a, m["first"]), min(b, m["last"])) for a, b in never if a < m["last"] and m["first"] < b])
    out = cards(marks, shots, tags, rate)
    for m in marks:                             # the cards have the boxes: a few hundred frames of them, and once is enough
        m["boxed"] = [[run["first"], run["first"] + len(run["boxes"])] for run in m.pop("boxes", [])]
    return out, {"marks": marks, "looks": len(reader.asked)}
