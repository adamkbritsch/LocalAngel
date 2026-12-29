#!/usr/bin/python3
"""The edition's own subtitles and chapters: the film's English ones, in the words of its level.

Until 2026-12-29 an edition had neither: a scene in another language lost its translation, and nobody
had ever decided that. What goes in now, as text:

  - the film's English track of only the FOREIGN LINES, default and forced, so a player shows it by
    itself as it does for the original;
  - its FULL English track, there to be switched on (the one for the hard of hearing only where there
    is no plain one). In a film whose sound is not English the full track is the one that shows by itself;
  - its chapters.

EVERY LINE IS IN THE LEVEL'S WORDS (rows): spoken.hush and lineword.fit, the same two muteword.py asks,
so a line reads what the voice in its mute says. A listed word nobody has a card for, as in a track of
foreign lines, which the scan does not read, goes by the film's switches (plan.decide).

NO LINE IS INSIDE A BLACK SCREEN, sound on or off (decided 2026-12-27: none over a black
screen that keeps its sound; with the sound off it is on the picture or spoken there already).

NEVER A GATE: no track, or one that cannot be read, is an edition without it and a line in the report.

Read off the headers of 666 films, 2026-12-29. Tracks marked as foreign lines (`_MARK`): 66 of 70 have at
most 130 lines an hour, the other four 512 and more: they have every line in them (`FOREIGN_PER_HOUR`)."""
import difflib
import hashlib
import json
import math
import os
import re

import captions
import lexicon as lexicon_mod
import lineword
import plan as plan_mod
import procs
import spoken
import subtitles
import timing

REV = 1
FOLDER = "texts"
FOREIGN_PER_HOUR = 250
MIN_SECONDS = 0.5               # what a black screen leaves of a line, or it is not shown
NOT_NAMED = (None, "", "und", "unknown", "zxx", "mis", "mul")
_MARK = re.compile(r"\bforced\b|\bforeign\b|\bnon-english\b", re.I)
_CHAPTER = "Chapter %d"
# A chapter's name that says what a black screen in it hides.
_ACT = re.compile(
    r"\b(?:kill|murder|dea(?:d|th)|die[sd]?\b|dying|sho(?:o)?t|stab|rap(?:e|ist)|attack|suicid|execut|tortur|massacre|slaughter"
    r"|hang(?:ed|ing)|behead|assassin|blood|wound|corpse|bod(?:y|ies)\b|beat(?:en|ing)|strangl|drown|sex|seduc|nak|nud|strip|undress"
    r"|shower|bath|bed\b|affair|lov(?:e scene|er|ing)|make(?:s)? love|making love|kiss|breast|orgy|prostitut|hooker|brothel"
    r"|needle|overdos|heroin|cocaine|drug|junkie|high\b)", re.I)


# ---- which tracks ---------------------------------------------------------------------------------

def marked(streams):
    """PURE. The English tracks marked as only the foreign lines, words before pictures."""
    out = []
    for s in streams or []:
        if s.get("codec_type") not in (None, "subtitle"):
            continue
        tags, disp = s.get("tags") or {}, s.get("disposition") or {}
        title, codec = str(tags.get("title") or ""), str(s.get("codec_name") or "")
        kind = "text" if codec in subtitles.TEXT_CODECS else subtitles.IMAGE_CODECS.get(codec)
        if kind and str(tags.get("language") or "").lower() in subtitles.ENGLISH \
                and (disp.get("forced") or _MARK.search(title)) \
                and not disp.get("comment") and "commentary" not in title.lower():
            out.append({"index": int(s["index"]), "codec": codec, "kind": kind, "role": "forced", "title": title})
    return sorted(out, key=lambda t: (t["kind"] != "text", t["index"]))


def sparse(n, hours):
    """PURE. So few lines that the track can only be the foreign ones?"""
    return n < FOREIGN_PER_HOUR * max(float(hours), 0.1)


def pick_full(cues, but):
    """PURE. The name of the track that is the film's whole English dialogue: a plain one before one for
    the hard of hearing, then the one that says the most. `but`: names of tracks that are not it."""
    count, role = {}, {}
    for c in cues or []:
        name = c.get("track")
        if name is not None and name not in but and subtitles.clean(c.get("text")):
            count[name] = count.get(name, 0) + 1
            role[name] = c.get("role")
    return min(count, key=lambda n: (role[n] == "sdh", -count[n], str(n))) if count else None


# ---- what a line reads ------------------------------------------------------------------------------

class _Hush:
    """What this edition hides of a line up from `a` to `b` (cs): spoken.hush over the map's cards, and
    for a listed word none of them is about, the film's own switches."""

    def __init__(self, moments, rate, lx, tier, plan):
        # ONLY "it stays" lets a listed word be read. A bleep is rendered as silence, and a card nobody has
        # ruled on says nothing: its word goes by the switches (spoken.hush takes both for kept).
        self.moments = []
        for m in moments or []:
            if isinstance(m, dict) and m.get("category") == "language":
                if m.get("decision") in ("mute", "bleep"):
                    m = dict(m, decision="mute")
                elif m.get("decision") != "doesnt_count":
                    continue
            self.moments.append(m)
        self.rate, self.lx, self.tier, self.plan = rate, lx, tier, plan
        self.over = spoken.hush(self.moments, rate, lx)
        self.known = []
        for m in self.moments:
            if isinstance(m, dict) and m.get("category") == "language" and m.get("text"):
                lo, hi = (timing.frames_to_seconds(int(m[k]), rate) * 100.0 for k in ("start_frame", "end_frame"))
                self.known.append((lo, hi, self._bases(m["text"])))

    def _bases(self, text):
        hits = (self.lx.match(w) for w in str(text).replace("/", " ").split())
        return set(h[2] for h in hits if h)

    def at(self, a, b, text):
        """(hidden(word), how much of the line is under a mute without a word)."""
        words = subtitles._said(subtitles.clean(text))
        near = set()
        for lo, hi, bases in self.known:
            if lo < b + spoken.SLACK_CS and hi > a - spoken.SLACK_CS:
                near |= bases
        kept = []
        for i, w in enumerate(words):
            hit = self.lx.match(w["text"])
            if not hit or hit[2] in near:
                continue
            card = {"category": "language", "label": hit[0], "severity": hit[1], "text": w["text"],
                    "reverent": lexicon_mod.harmless_use(words, i, hit[0], hit[2]) or None,
                    "start_frame": timing.seconds_to_frames(a / 100.0, self.rate),
                    "end_frame": timing.seconds_to_frames(b / 100.0, self.rate)}
            plan_mod.decide([card], [], self.plan, self.lx, self.tier)
            if card.get("decision") == "doesnt_count":
                kept.append(card)
            else:
                near.add(hit[2])            # said twice in one line, once of them to be hidden: both are
                kept = [k for k in kept if not self._bases(k["text"]) & near]
        return (spoken.hush(self.moments + kept, self.rate, self.lx) if kept else self.over)(a, b)


def _outside(lo, hi, black, total, fps):
    """PURE. [(lo, hi)]: what is left of a line's frames outside the black screens and the film's end."""
    left = [(max(0, lo), min(hi, total))]
    for x, y in black:
        left = [p for a, b in left for p in ((a, min(b, x)), (max(a, y), b)) if p[1] > p[0]]
    whole = [(lo, hi)]
    return [p for p in left if p in whole or p[1] - p[0] >= MIN_SECONDS * fps]


def _black(spans):
    return spoken._stretches([{"start_frame": a, "end_frame": b} for a, b in spans or []])


def _broken_as(was, text):
    """PURE. `text`, one line of the film's in the level's words, broken where the film breaks it: `was`, its
    two rows. As it is where a half would be longer than a row may be."""
    had, has, k = " ".join(was).split(), text.split(), len(was[0].split())
    for _op, a, b, x, y in difflib.SequenceMatcher(None, had, has, autojunk=False).get_opcodes():
        if a <= k <= b:
            at = x + k - a if b - a == y - x else x if k == a else y
            rows = [" ".join(has[:at]), " ".join(has[at:])]
            return "\n".join(rows) if all(0 < len(r) <= captions.SPOKEN_WRAP + 6 for r in rows) else text
    return text


def told_as(sm):
    """PURE. How this edition's lines are told beside its level, as its map says, for whatever words one: {"silly",
    "wording", "mutes"} (plan.py). None is the level's own."""
    return dict((k, sm.get(k)) for k in ("silly", "wording", "mutes"))


def rows(cues, moments, rate, lx, tier, plan, black, total, how=None):
    """PURE. [{"start_frame", "end_frame", "text"}]: one track's lines as an edition at `tier` shows them.
    `black` is [(lo, hi)] frames that are black, `total` the film's frames, `how` told_as's.

    A line of nothing but "Yeah." stays: what is a noise has to be guessed only where the scene it belongs to
    is hidden. That is on a black screen, where only a scene's sound is taken, and under a mute without a word."""
    hush, said, broken = _Hush(moments, rate, lx, tier, plan), [], {}
    fps = float(timing.parse_rate(rate))
    gone = list(black or []) + [(int(m["start_frame"]), int(m["end_frame"])) for m in hush.moments
                                if isinstance(m, dict) and m.get("category") == "language" and m.get("decision") == "mute"
                                and isinstance(m.get("vidangel"), dict) and m["vidangel"].get("sound_only")]
    for i, c in enumerate(sorted(cues or [], key=lambda c: (c["start_cs"], c["end_cs"]))):
        a, b = float(c["start_cs"]), float(c["end_cs"])
        lo, hi = timing.seconds_to_frames(a / 100.0, rate), timing.seconds_to_frames(b / 100.0, rate)
        text = re.sub("[\u266a\u266b<>]", " ", str(c.get("text") or ""))
        hidden, unplaced = hush.at(a, b, text)
        muted = []
        noises = not unplaced and not any(lo < y and hi > x for x, y in gone)
        shown = spoken.said(text, hidden, muted, noises=noises) if hi > lo else []
        if shown:
            broken["txt%05d" % i] = shown
            said.append({"id": "txt%05d" % i, "start_frame": lo, "end_frame": hi, "text": "\n".join(shown), "muted": muted,
                         "under": unplaced >= spoken.HIDE_UNPLACED})
    worded, _info = lineword.fit(said, moments, rate, tier, heard=True, **(how or {}))
    dark, out = _black(black), []
    for r in worded:
        was = broken.get(r.get("id")) or []
        if len(was) == 2 and not was[0].startswith("- ") and " ".join(was) != " ".join(r["text"].split()):
            r["text"] = _broken_as(was, r["text"])
        for lo, hi in _outside(r["start_frame"], r["end_frame"], dark, total, fps):
            out.append({"start_frame": lo, "end_frame": hi, "text": r["text"]})
    out.sort(key=lambda r: (r["start_frame"], r["end_frame"]))
    return out


def _wrong(shown, moments, rate, lx, tier, plan, black):
    """PURE. [(the line's place in `shown`, what is wrong with it)] (faults)."""
    hush, dark, out = _Hush(moments, rate, lx, tier, plan), _black(black), []
    for n, r in enumerate(shown or []):
        a, b = (timing.frames_to_seconds(r[k], rate) * 100.0 for k in ("start_frame", "end_frame"))
        at = "%d:%02d:%05.2f" % (a // 360000, a // 6000 % 60, a / 100 % 60)
        hidden, _unplaced = hush.at(a, b, r["text"])
        if any(hidden(w) for w in spoken._WORDISH.findall(r["text"])):
            out.append((n, "the subtitle at %s has a word this level mutes" % at))
        if any(r["start_frame"] < y and r["end_frame"] > x for x, y in dark):
            out.append((n, "the subtitle at %s is up on a black screen" % at))
    return out


def faults(shown, moments, rate, lx, tier, plan, black):
    """PURE. What is wrong with a track's lines, in words that never name the word: a listed word this
    level hides, a line on a black screen. editioncheck asks it of the finished file (check)."""
    return [why for _n, why in _wrong(shown, moments, rate, lx, tier, plan, black)]


# ---- the files ----------------------------------------------------------------------------------------

def _clock(ms):
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def srt(shown, rate):
    """PURE. The lines as a SubRip file. Whole milliseconds, rounded INTO the line's own frames, so none
    is up for a moment of the black screen beside it."""
    r = timing.parse_rate(rate)
    out = []
    for n, row in enumerate(shown):
        lo, hi = math.ceil(row["start_frame"] * 1000 / r), math.floor(row["end_frame"] * 1000 / r)
        out.append("%d\n%s --> %s\n%s\n\n" % (n + 1, _clock(lo), _clock(hi), row["text"]))
    return "".join(out)


def build_chapters_command(ffprobe, source):
    """PURE."""
    return [ffprobe, "-v", "error", "-show_chapters", "-of", "json", source]


def chapter_rows(chapters, late, moments, rate, lx, tier, plan, total, how=None):
    """PURE. [(seconds, name)]: the film's chapters on the picture's clock (`late`: when its first picture
    is). A name goes through the level's words; one that says what a black screen in its chapter hides, or
    that cannot be said at the level, is "Chapter N"."""
    end = timing.frames_to_seconds(total, rate)
    times = []
    for c in chapters or []:
        try:
            times.append((max(0.0, float(c["start_time"]) - float(late)), " ".join(str((c.get("tags") or {}).get("title") or "").split())))
        except (KeyError, TypeError, ValueError):
            continue
    times = sorted(t for t in times if t[0] < end)
    dark = [(timing.frames_to_seconds(int(m["start_frame"]), rate), timing.frames_to_seconds(int(m["end_frame"]), rate))
            for m in moments or [] if str(m.get("decision") or "").startswith("blackout")]
    hush, out = _Hush([], rate, lx, tier, plan), []
    for i, (at, name) in enumerate(times):
        until = times[i + 1][0] if i + 1 < len(times) else end
        plain = _CHAPTER % (i + 1)
        if name and _ACT.search(name) and any(a < until and b > at for a, b in dark):
            name = ""
        if name and any(hush.at(0, 100, name)[0](w) for w in spoken._WORDISH.findall(name)):
            muted = []
            row = {"id": "c", "start_frame": 0, "end_frame": 100, "text": " ".join(spoken.said(name, hush.at(0, 100, name)[0], muted)),
                   "muted": muted}
            worded = lineword.fit([row], [], rate, tier, heard=True, **(how or {}))[0]
            name = " ".join(worded[0]["text"].split()) if worded else ""
        out.append((round(at, 3), plain if not name or lineword.MASK in name else name))
    return out


def chapter_file(named):
    """PURE. mkvmerge's plain chapter format."""
    return "".join("CHAPTER%02d=%s\nCHAPTER%02dNAME=%s\n" % (
        n + 1, _clock(int(round(t * 1000))).replace(",", "."), n + 1, name) for n, (t, name) in enumerate(named))


def _write(path, text):
    with open(path + ".part", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".part", path)
    return path


def _read(source, tracks, folder, fingerprint, reader, abort):
    """(cues, why). `reader`'s lines, kept beside the edition's files: the next run of the same film does
    not read all of it again. A track that could not be read is said, and asked again."""
    path, key = os.path.join(folder, "read.json"), [REV, fingerprint, [t["index"] for t in tracks]]
    try:
        with open(path, encoding="utf-8") as f:
            kept = json.load(f)
        if kept["key"] == key:
            return kept["cues"], ""
    except (OSError, ValueError, KeyError, TypeError):
        pass
    cues, report = reader(source, tracks, folder, abort=abort)
    why = [report.get("ocr_error")] + [t.get("skipped") for t in report.get("tracks") or []]
    why = "; ".join(str(w) for w in why if w)
    if not why and not (abort is not None and abort.is_set()):
        _write(path, json.dumps({"key": key, "cues": cues}))
    return cues, why


def make(source, streams, chapters, sm, black, rate, total, scanned, lx, sound, out_dir, reader, late=0.0, abort=None):
    """(rec, info). What the mux adds to this edition: {"tracks": [{"path", "default", "forced", "sdh",
    "name", "lines"}], "chapters": path or None, "digest"}, or None for nothing.

    `scanned` are the lines the scan read (its full tracks), `sound` the language of the edition's sound.
    `reader(source, tracks, folder, abort=)` -> (cues, report) reads what the scan did not: the track of
    foreign lines, and the full one where the scan has none."""
    info, folder = {"foreign": 0, "full": 0, "chapters": 0, "why": ""}, os.path.join(out_dir, FOLDER)
    tier, plan, moments = sm.get("tier") or "PG", sm.get("plan") or {}, sm.get("moments") or []
    hours = timing.frames_to_seconds(total, rate) / 3600.0
    english = str(sound or "").lower() in subtitles.ENGLISH or sound in NOT_NAMED
    try:
        os.makedirs(folder, exist_ok=True)
        foreign, but = marked(streams), set()
        mine = set("s%d_" % t["index"] for t in foreign)
        for c in scanned:
            if str(c.get("track")).startswith(tuple(mine)) and mine:
                but.add(c["track"])
        want = foreign[:1]
        if pick_full(scanned, but) is None:
            want = want + [t for t in subtitles.pick_tracks(streams)
                           if t["kind"] != "unsupported" and t["index"] not in [f["index"] for f in foreign]]
        cues = list(scanned)
        if want:
            got, info["why"] = _read(source, want, folder, sm.get("fingerprint"), reader, abort)
            cues = [c for c in cues if c.get("track") not in set(g["track"] for g in got)] + got
        few = []
        if foreign:
            its = "s%d_" % foreign[0]["index"]
            few = [c for c in cues if str(c.get("track")).startswith(its)]
            if few and not sparse(len(few), hours):
                few, but = [], but - set(c["track"] for c in few)       # marked so, and has every line
            else:
                but |= set(c["track"] for c in few)
        name = pick_full(cues, but)
        full = [c for c in cues if c.get("track") == name] if name is not None else []
        tracks = []
        for key, its, shows, forced in (("foreign", few if english else [], True, True), ("full", full, not english, False)):
            shown = rows(its, moments, rate, lx, tier, plan, black, total, how=told_as(sm))
            bad = set(n for n, _why in _wrong(shown, moments, rate, lx, tier, plan, black))
            shown = [r for n, r in enumerate(shown) if n not in bad]
            info["dropped"] = info.get("dropped", 0) + len(bad)
            if shown:
                info[key] = len(shown)
                tracks.append({"path": _write(os.path.join(folder, key + ".srt"), srt(shown, rate)), "default": shows, "forced": forced,
                               "sdh": key == "full" and full[0].get("role") == "sdh", "name": "Foreign lines" if forced else "",
                               "lines": len(shown)})
        named = chapter_rows(chapters, late, moments, rate, lx, tier, plan, total, how=told_as(sm))
        info["chapters"] = len(named)
        if not tracks and not named:
            return None, info
        rec = {"tracks": tracks, "chapters": _write(os.path.join(folder, "chapters.txt"), chapter_file(named)) if named else None}
        rec["digest"] = _digest(rec)
        return rec, info
    except Exception as e:  # noqa: BLE001 - subtitles must never be what fails a render
        return None, dict(info, why="the film's subtitles could not be put in: %s: %s" % (type(e).__name__, e))


def _digest(rec):
    h = hashlib.sha256(json.dumps([REV] + [[t[k] for k in ("default", "forced", "sdh", "name")] for t in rec["tracks"]]).encode())
    for path in [t["path"] for t in rec["tracks"]] + [rec["chapters"]]:
        if path:
            with open(path, "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:16]


def _of(path, ffprobe):
    """The streams and chapters of a file."""
    r = procs.run_capture([ffprobe, "-v", "error", "-show_streams", "-show_chapters", "-of", "json", path])
    if r.returncode:
        raise OSError("the file cannot be read: %s" % (r.stderr or "").strip()[-200:])
    return json.loads(r.stdout)


_CUE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d{3})\s*-->\s*(\d+):(\d+):(\d+)[,.](\d{3})[^\n]*\n(.*?)(?=\n\s*\n|\Z)", re.S)


def lines_of(text, rate):
    """PURE. A SubRip file's lines and every frame each is up on, whole or in part."""
    r, out = timing.parse_rate(rate), []
    for m in _CUE.finditer(text.replace("\r", "")):
        n = [int(x) for x in m.groups()[:8]]
        a, b = (((h * 60 + mi) * 60 + s) * 1000 + ms for h, mi, s, ms in (n[:4], n[4:]))
        out.append({"start_frame": math.floor(a * r / 1000), "end_frame": math.ceil(b * r / 1000), "text": m.group(9)})
    return out


def check(path, sm, rate, black, lx, ffmpeg, ffprobe):
    """([what is wrong], {"tracks", "lines", "chapters"}): a finished edition's own subtitles and chapters,
    read back out of the file. None in it is nothing wrong."""
    tier, plan, moments = sm.get("tier") or "PG", sm.get("plan") or {}, sm.get("moments") or []
    doc, wrong, lines = _of(path, ffprobe), [], 0
    streams = doc.get("streams") or []
    sound = [str((s.get("tags") or {}).get("language") or "").lower() for s in streams if s.get("codec_type") == "audio"]
    english = not sound or any(l in subtitles.ENGLISH or l in NOT_NAMED for l in sound)
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    for s in subs:
        flags = s.get("disposition") or {}
        shows = bool(flags.get("default"))
        if flags.get("forced"):
            if not shows or not english:
                wrong.append("the track of foreign lines is not marked as planned")
        elif shows and english:
            wrong.append("the full subtitle track shows by itself in a film with English sound")
        elif not shows and not english:
            wrong.append("the full subtitle track does not show by itself in a film without English sound")
        r = procs.run_capture([ffmpeg, "-v", "error", "-i", path, "-map", "0:%d" % s["index"], "-f", "srt", "-"])
        shown = lines_of(r.stdout or "", rate)
        if r.returncode or not shown:
            wrong.append("a subtitle track cannot be read")
        lines += len(shown)
        wrong += faults(shown, moments, rate, lx, tier, plan, black)
    chapters = doc.get("chapters") or []
    if chapters:
        end = 1 + max(int(math.ceil(float(c["start_time"]) * float(timing.parse_rate(rate)))) for c in chapters)
        end = max([end] + [int(m["end_frame"]) for m in moments])
        ought = chapter_rows(chapters, 0.0, moments, rate, lx, tier, plan, end, how=told_as(sm))
        for c, (at, name) in zip(chapters, ought):
            if " ".join(str((c.get("tags") or {}).get("title") or "").split()) != name:
                wrong.append("a chapter's name at %.1f s has a word this level mutes, or says what a black screen hides" % at)
    return wrong, {"tracks": len(subs), "lines": lines, "chapters": len(chapters)}


def mux_options(rec):
    """PURE. (mkvmerge's options for the whole file, those for its last inputs)."""
    before, after = [], []
    if rec and rec.get("chapters"):
        before = ["--chapter-language", "eng", "--chapter-charset", "UTF-8", "--chapters", rec["chapters"]]
    for t in (rec or {}).get("tracks") or []:
        after += ["--sub-charset", "0:UTF-8", "--language", "0:eng", "--default-track-flag", "0:%d" % bool(t["default"]),
                  "--forced-display-flag", "0:%d" % bool(t["forced"])]
        after += ["--hearing-impaired-flag", "0:1"] if t.get("sdh") else []
        after += ["--track-name", "0:" + t["name"]] if t.get("name") else []
        after.append(t["path"])
    return before, after
