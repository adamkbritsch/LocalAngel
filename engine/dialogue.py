#!/usr/bin/python3
"""Black screen with the sound on, or with the sound off? Read off what is SAID.

Decided 2026-12-27: the screen goes fully black, never partly, and nothing is skipped: a moment is black
and muted, or just black. Which of the two is read off the film's own subtitles there; a caption that says
a sound is sexual takes the sound too. (Nothing skipped also keeps the Dolby Vision data in step.)

So a scene has no partial cover (only a WRITTEN word has a box, wordbox.py), and nothing is ever
removed from the film: the edition has the source's exact frame count. A picture moment gets one of two treatments, and
which one is not a setting. It is read, per moment, from the film's own subtitles and transcript:

    a caption says the SOUND is sexual ("[moans]")  -> BLACK + MUTED  the sound is itself the
                                                       content; a black screen would still play it
    somebody speaks during it                       -> BLACK          the picture goes, the lines
                                                       stay — muting would lose dialogue
    nobody speaks                                   -> BLACK + MUTED  nothing said is lost

WHAT THE SCENE IS COMES FIRST (decided later the same day: a sex scene's sound is muted, violence at
PG-13 level or below keeps its own):

    a sex scene                                     -> BLACK + MUTED  always, whoever speaks
    violence at PG-13 level or below                -> BLACK          always: its sound is not
                                                       what the filter is for
    everything else (nudity, a kiss, a crude gesture,
    sexual content that is no scene,
    violence above PG-13, a medical scene)          -> read off what is said, as above

"PG-13 level or below" is read from what there is to read it from: the film's own rating (a
film rated PG-13 or lower has no violence above it) and VidAngel's heading (Non-graphic Violence
is below the line in any film). VidAngel's list names headings and nothing finer, so Graphic
Violence and Gore in an R-rated film are taken as above the line.

What is said is not lost with the sound: the film's own captions are shown on every black
screen (spoken.py).

Everything here is PURE and total."""
import re

import vidangel

# A caption's description of a sound: "[gunshot]", "(Distant police sirens)", which may run over two rows.
_BRACKET = re.compile(r"\[([^\]]*)\]|\(([^)]*)\)")
# Where a song begins or ends. A # standing alone is a note too, and so is one round a whole caption.
_NOTE = re.compile(r"[\u266a\u266b]+|(?<!\S)#+(?!\S)")
_HASHED = re.compile(r"^\s*#([^\W\d#][^#]*)#\s*$")
_DASH = re.compile(r"^\s*[-\u2013\u2014]\s*")
# Who speaks, before a line: "JOHN:", "MAN 1:", "JOS\u00c9:". In capitals, or nobody's name.
_LABEL = re.compile(r"^\s*([^\W\d_][^:\n]{1,30}?)\s*:(?!\d)\s*")
_ANYBODY = re.compile(r"(?:man|woman|boy|girl|narrator|announcer)(?: ?#?\d+)?", re.I)
_WORD = re.compile(r"[A-Za-z][A-Za-z']*|\d[\d.,:]*")      # a sum, an age or a time is said too

# Says the sound is sexual wherever it appears.
SEXUAL_ALWAYS = ("moan", "orgasm", "climax", "sexual", "lovemaking", "making love",
                 "bed creak", "bed squeak", "bedspring", "bed spring", "thrust")
# Says so only inside a scene already marked as nudity or sex: "[groans]" and "[panting]" in a
# fight are pain and effort, and a fight with lines in it should keep its lines.
SEXUAL_IN_A_SEX_SCENE = ("pant", "groan", "grunt", "gasp", "breath", "kiss", "smooch", "whimper",
                         "sigh", "squeal")
SEX_CATEGORIES = ("nudity", "sexual")
# What a transcript writes down for a noise a mouth made that is not a word. Not speech: a scene
# whose only "lines" are these has nothing to lose by being muted.
NOISES = frozenset("oh ah uh um mm mmm mmmm hmm hm ooh oooh aah aaah ahh ow ha hah huh ugh oof "
                   "eh er whoa wow yeah yes ooh-ooh uh-huh mm-hmm".split())
# And the same drawn out, as every subtitler spells it differently: "Aaaargh", "Ungh", "Ooooh", "Grrr".
_NOISE = re.compile(r"[aeou]+[rwn]*g*h+|n+g+h+|o{3,}|a{3,}|h*m{2,}|h+m+|gr{2,}|(?:h[aeo]+){2,}h?", re.I)
MIN_SPEECH_WORDS = 3      # fewer than this is a stray word (or one the transcriber imagined)
MIN_WORD_PROB = 0.35      # a transcript word below this was more guessed than heard
MAX_LINES = 3             # how many of the moment's lines ride onto its card


def rows(text):
    """PURE. The rows of one caption without the sounds it describes and without what is sung: between
    two notes, after one nobody closed (up to the next speaker), and before one nobody opened."""
    text, out, sung = _BRACKET.sub(" ", str(text or "")), [], False
    for row in _HASHED.sub("\u266a\\1\u266a", text).splitlines():
        dash = _DASH.match(row)
        parts = _NOTE.split(row[dash.end():] if dash else row)
        if dash or (len(parts) > 1 and not parts[0].strip() and "".join(parts).strip()):
            sung = False                                # somebody else, or a row with its own note
        if len(parts) > 1 and not sung and len(parts) % 2 == 0 and not parts[-1].strip():
            while out and not _DASH.match(out[-1]):     # the end of a song that began before
                out.pop()
            continue
        kept = []
        for i, part in enumerate(parts):
            sung = sung if i == 0 else not sung
            kept += [] if sung else [part]
        if "".join(kept).strip():
            out.append((dash.group() if dash else "") + " ".join(kept))
    return out


def unnamed(row):
    """PURE. A row of a caption without its dash and without the name of who speaks."""
    row = _DASH.sub("", row).lstrip(" :")               # "[man]: line"
    m = _LABEL.match(row)
    name = re.sub(r"\bMa?c(?=[A-Z])", "", m.group(1)) if m else ""
    if sum(c.isalpha() for c in name) > 1 and (name == name.upper() or _ANYBODY.fullmatch(name)):
        return row[m.end():]
    return row


def split_cue(text):
    """PURE. One caption -> (spoken text, [sound descriptions]). "[man] You're not dead" is a
    speaker label and a line; "[woman moaning]" is a sound and no line; "♪ la la ♪" is neither."""
    text = str(text or "")
    sounds = [(a or b).strip().lower() for a, b in _BRACKET.findall(text)]
    return " ".join(" ".join(unnamed(r) for r in rows(text)).split()), [s for s in sounds if s]


def _speech_words(text):
    return [w for w in _WORD.findall(str(text or "")) if w.lower() not in NOISES and not _NOISE.fullmatch(w)]


def sexual_sound(description, category):
    """PURE. Does this sound description say the sound is sexual, in a moment of `category`?"""
    d = str(description or "").lower()
    if any(k in d for k in SEXUAL_ALWAYS):
        return True
    return category in SEX_CATEGORIES and any(k in d for k in SEXUAL_IN_A_SEX_SCENE)


def reading(lo_s, hi_s, category, cues, words):
    """PURE. What is said between lo_s and hi_s (seconds on the film's sound clock):
    {speech_words, lines, sexual_sounds, noises, source}. `cues` are the subtitle lines
    ({start_cs, end_cs, text, track}); `words` the transcript ({start_cs, end_cs, text, prob}).

    Speech is counted per subtitle TRACK and the largest count kept — a film's full and SDH
    tracks carry the same lines, and adding them would count every line twice. The transcript is
    counted too and the larger of the two wins: a film with no subtitles still has lines."""
    out = {"speech_words": 0, "lines": [], "sexual_sounds": [], "noises": 0, "source": None}
    try:
        lo, hi = float(lo_s) * 100.0, float(hi_s) * 100.0
    except (TypeError, ValueError):
        return out
    if hi <= lo:
        return out
    per_track, lines = {}, []
    for c in cues or []:
        if not isinstance(c, dict):
            continue
        try:
            a = float(c.get("start_cs"))
            b = float(c.get("end_cs") if c.get("end_cs") is not None else a + 300)
        except (TypeError, ValueError):
            continue
        if b <= lo or a >= hi:
            continue
        spoken, sounds = split_cue(c.get("text"))
        for s in sounds:
            if sexual_sound(s, category) and s not in out["sexual_sounds"]:
                out["sexual_sounds"].append(s)
        n = len(_speech_words(spoken))
        if n:
            per_track[c.get("track")] = per_track.get(c.get("track"), 0) + n
            if spoken not in lines:
                lines.append(spoken)
    from_subs = max(per_track.values()) if per_track else 0
    heard, said = 0, []
    for w in words or []:
        if not isinstance(w, dict):
            continue
        try:
            a = float(w.get("start_cs"))
            prob = float(w.get("prob")) if w.get("prob") is not None else 1.0
        except (TypeError, ValueError):
            continue
        if a < lo or a >= hi:
            continue
        got = _WORD.findall(str(w.get("text") or ""))
        if not got:
            continue
        if got[0].lower() in NOISES:
            out["noises"] += 1
        elif prob >= MIN_WORD_PROB:
            heard += 1
            said.append(str(w.get("text") or "").strip())
    if from_subs >= heard and from_subs:
        out.update(speech_words=from_subs, lines=lines[:MAX_LINES], source="subtitles")
    elif heard:
        out.update(speech_words=heard, lines=[" ".join(said[:14])], source="transcript")
    return out


SOUND_ON, SOUND_OFF = "blackout", "blackout+mute"

# VidAngel's heading for a sex scene (its own shelf has Sex, Nudity & Immodesty and Kissing; a
# bare body or a kiss is not a sex scene), and the detector's own category for one. A moment
# is labelled with the heading only when it IS the heading's scene: a gesture filed under Sex
# carries vidangel.GESTURE_LABEL instead (live-caught 2026-12-27 on Drive: a raised middle
# finger in a restaurant conversation cost eight seconds of dialogue as "a sex scene"), and
# the leaf that marks a bar, a blown skirt and two men tied to chairs carries
# vidangel.CONTENT_LABEL (MEASURED 2026-12-28 on Pulp Fiction: eighteen seconds of two men
# talking to a barman were silent). What is heard still decides those: a caption that says
# the sound is sexual mutes them like any scene that shows a body.
# An assault filed under the heading has a label of its own (vidangel.ASSAULT_LABEL) and is its
# scene all the same.
SEX_LABELS = ("Sex", vidangel.ASSAULT_LABEL)
SEX_CATEGORY = "sexual"
# Violence VidAngel itself files below graphic.
MILD_VIOLENCE_LABELS = ("Non-graphic Violence",)
# A film rated one of these has no violence above PG-13 level in it: that is what the rating
# says. Anything else (R, NC-17, TV-MA, NR, unrated, unknown) may.
MILD_RATINGS = ("G", "PG", "PG-13", "TV-Y", "TV-Y7", "TV-G", "TV-PG", "TV-14", "Approved")


def sex_scene(moment):
    """PURE. Is this picture moment a sex scene?"""
    return isinstance(moment, dict) and (moment.get("category") == SEX_CATEGORY
                                         or moment.get("label") in SEX_LABELS)


def violent_beside(moment):
    """PURE. Is this the hole between two black screens (edges.joined) with a violent scene beside it? Then its sound is a
    violent scene's too: a shot in it would be heard as it is, behind black. None for a moment that is no such hole."""
    tag = moment.get("vidangel") if isinstance(moment, dict) else None
    return bool(tag.get("violent")) if isinstance(tag, dict) and tag.get("between") else None


def remade(moment):
    """PURE. What sound a scene is given in place of its own, or None for one that keeps what
    it has (its own sound, or silence).
    "sex", when its sound is off: its own background with the people taken out of it
    (decided 2026-12-28; soundfill.py, worker/lib/scenebed.py). Anything
    of nudity or sex that is muted is muted for that sound, whatever its heading, and so is a
    stretch whose sound alone VidAngel takes under one.
    "violent", sound on or off: violence, with its shots, blows and screams exchanged for
    milder sounds (decided the same day; worker/lib/softscene.py). Whatever VidAngel files it
    under and whatever the film is rated (2026-12-29): until then a shotgun filed as
    non-graphic was heard behind its black screen as it is in the film. It is still not muted
    (method)."""
    if not isinstance(moment, dict):
        return None
    beside = violent_beside(moment)
    if beside and (moment.get("decision") == SOUND_ON or moment.get("category") not in SEX_CATEGORIES):
        return "violent"
    if beside is not None and moment.get("decision") == SOUND_ON:
        return None                     # a hole between two scenes of another kind: heard as it is
    if moment.get("category") == "violence":
        return "violent" if moment.get("label") not in vidangel.NOT_VIOLENCE or gun_told(moment) else None
    if moment.get("category") in SEX_CATEGORIES:
        return "sex"
    tag = moment.get("vidangel")
    if isinstance(tag, dict) and tag.get("sound_only") and moment.get("label") in SEX_LABELS:
        return "sex"
    return None


def mild_violence(moment, rating=None):
    """PURE. Is this violence at PG-13 level or below? `rating` is the film's own."""
    if not isinstance(moment, dict) or moment.get("category") != "violence":
        return False
    # A drug scene and a medical one ride in the violence bucket and are not violence
    # (2026-12-28): a film's rating says how violent it is, nothing about them.
    if moment.get("label") in vidangel.NOT_VIOLENCE:
        return False
    return moment.get("label") in MILD_VIOLENCE_LABELS \
        or str(rating or "").strip().upper() in [r.upper() for r in MILD_RATINGS]


# What VidAngel's people write where something goes off. READ on 46 films' lists: a gun that is only
# named is mostly one that somebody is hit with, and a shot is a gun's unless an arrow or a bow is named.
_GOES_OFF = re.compile(r"\b(?:\w*gun ?(?:fire|fights?|shots?(?! wounds?))|gun(?:s|ned) (?:\w+ ){0,3}down|shoot\w*|"
                       r"(?<!gun )shots?|firefights?|explo(?:d|si)\w*|bombs?|blow(?:s|n) up|detonat\w*|artillery|"
                       r"opens? fire|fir(?:e|es|ed|ing) (?:\w+ ){0,4}(?:\w*guns?|rifles?|pistols?|revolvers?|weapons?|"
                       r"rockets?|cannons?|rounds?|bullets?|missiles?))\b", re.I)
_ARROW = re.compile(r"\b(?:arrows?|(?:cross)?bows?|darts?|taser)\b", re.I)


_DRINK = re.compile(r"\b(?:tak\w+|took|dr[aiu]nk\w*|pour\w*|serv\w*) (?:\w+ ){0,3}shots?\b|\bshots? of\b", re.I)


def goes_off(moment):
    """PURE. The sentences of the list that say something is fired or explodes in this violent moment. None is
    no "no": most lists tell it, an old map tells nothing. A scene under no heading at all may have one too
    (329 entries of 4,220 lists), and there a shot may be a drink."""
    label = (moment or {}).get("label") if isinstance(moment, dict) else None
    if not isinstance(moment, dict) or moment.get("category") != "violence" \
            or (label in vidangel.NOT_VIOLENCE and label != vidangel.UNNAMED_LABEL):
        return []
    said = [s for text in (moment.get("vidangel") or {}).get("descriptions") or [] if isinstance(text, str)
            for s in re.split(r"(?<=[.!?])\s+", text)]
    return [s for s in said if _GOES_OFF.search(s) and not _ARROW.search(s)
            and not (label == vidangel.UNNAMED_LABEL and _DRINK.search(s))]


def gun_told(moment):
    """PURE. Does the list say that something is fired or explodes in this moment?"""
    return bool(goes_off(moment))


def method(read, moment=None, rating=None):
    """PURE. "blackout" (black screen, sound kept) or "blackout+mute" (black screen, every
    speaker silenced). What the scene IS decides first (`moment`, and the film's `rating`);
    where that says nothing, what is said during it does (`read`)."""
    if sex_scene(moment):
        return SOUND_OFF
    if mild_violence(moment, rating):
        return SOUND_ON
    if not isinstance(read, dict):
        return SOUND_OFF
    if read.get("sexual_sounds"):
        return SOUND_OFF
    return SOUND_ON if int(read.get("speech_words") or 0) >= MIN_SPEECH_WORDS else SOUND_OFF


def why(read, moment=None, rating=None):
    """PURE. One plain sentence for the card: what was decided and what it was read from."""
    if sex_scene(moment):
        return "Black screen, muted: a sex scene's sound always goes."
    if mild_violence(moment, rating):
        if moment.get("label") in MILD_VIOLENCE_LABELS:
            return "Black screen, sound kept: this is marked as non-graphic violence."
        return ("Black screen, sound kept: the film is rated %s, so its violence is at PG-13 "
                "level or below." % str(rating).strip())
    if not isinstance(read, dict):
        return "Black screen, muted: nothing is said during it."
    if read.get("sexual_sounds"):
        return ("Black screen, muted: the subtitles describe the sound as %s, so the sound goes too."
                % ", ".join('"%s"' % s for s in read["sexual_sounds"][:2]))
    if method(read) == SOUND_ON:
        return ("Black screen, sound kept: someone is speaking (%d words in the %s)."
                % (int(read.get("speech_words") or 0), read.get("source") or "transcript"))
    return "Black screen, muted: nobody speaks during it."


def annotate(moments, rate, cues, words, rating=None):
    """Mutates. Every PICTURE moment learns what is said during it (`dialogue`) and opens
    suggesting the treatment that follows from what it is and from that (`rating` is the
    film's own, vidangel.rating_of). Language moments are untouched, and so is a
    moment that already opens as "does not count" (a dismissal is not a treatment). Returns
    {"blackout": n, "blackout+mute": n}."""
    import timing
    stats = {SOUND_ON: 0, SOUND_OFF: 0}
    for m in moments or []:
        if not isinstance(m, dict) or m.get("category") in (None, "language"):
            continue
        try:
            lo = timing.frames_to_seconds(int(m["start_frame"]), rate)
            hi = timing.frames_to_seconds(int(m["end_frame"]), rate)
        except (KeyError, TypeError, ValueError):
            continue
        if lo is None or hi is None:
            continue
        read = reading(lo, hi, m.get("category"), cues, words)
        how = method(read, m, rating)
        m["dialogue"] = dict(read, method=how, why=why(read, m, rating))
        if m.get("suggested_decision") != "doesnt_count":
            m["suggested_decision"] = how
        stats[how] += 1
    return stats
