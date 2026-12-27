#!/usr/bin/python3
"""Black screen with the sound on, or with the sound off? Read off what is SAID.

User-dictated 2026-12-27, three messages: "screen must either be fully blacked out or skipped,
the decision between fully blacked out and skipped depends on the subtitle transcripts attached
to the moments for those decisions"; "if the subtitle says 'moans' as an infer that they are
moaning or doing something sexual then it should skip it"; and then "actually nothing should be
all out skipped, it should just be muted fully and blacked out, or just blacked out. that'll
make the dolby vision re-application step easier."

So there is no partial cover (no tracked box) and nothing is ever removed from the film: the
edition has the source's exact frame count. A picture moment gets one of two treatments, and
which one is not a setting. It is read, per moment, from the film's own subtitles and transcript:

    a caption says the SOUND is sexual ("[moans]")  -> BLACK + MUTED  the sound is itself the
                                                       content; a black screen would still play it
    somebody speaks during it                       -> BLACK          the picture goes, the lines
                                                       stay — muting would lose dialogue
    nobody speaks                                   -> BLACK + MUTED  nothing said is lost

Everything here is PURE and total."""
import re

# A caption's description of a sound: "[gunshot]", "(Distant police sirens)", and anything sung.
_BRACKET = re.compile(r"\[([^\]]*)\]|\(([^)]*)\)")
_MUSIC = re.compile(r"[\u266a\u266b#]+[^\u266a\u266b#]*[\u266a\u266b#]+|[\u266a\u266b]+")
_WORD = re.compile(r"[A-Za-z][A-Za-z']*")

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
MIN_SPEECH_WORDS = 3      # fewer than this is a stray word (or one the transcriber imagined)
MIN_WORD_PROB = 0.35      # a transcript word below this was more guessed than heard
MAX_LINES = 3             # how many of the moment's lines ride onto its card


def split_cue(text):
    """PURE. One caption -> (spoken text, [sound descriptions]). "[man] You're not dead" is a
    speaker label and a line; "[woman moaning]" is a sound and no line; "♪ la la ♪" is neither."""
    text = str(text or "")
    sounds = [(a or b).strip().lower() for a, b in _BRACKET.findall(text)]
    spoken = _MUSIC.sub(" ", _BRACKET.sub(" ", text))
    spoken = re.sub(r"(?m)^\s*-\s*", " ", spoken)                    # "- line" of a two-person cue
    spoken = re.sub(r"(?m)^\s*[A-Z][A-Z .']{1,24}:\s*", " ", spoken)  # "JOHN: line"
    return " ".join(spoken.split()), [s for s in sounds if s]


def _speech_words(text):
    return [w for w in _WORD.findall(str(text or "")) if w.lower() not in NOISES]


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


def method(read):
    """PURE. "blackout" (black screen, sound kept) or "blackout+mute" (black screen, every
    speaker silenced) for a reading."""
    if not isinstance(read, dict):
        return SOUND_OFF
    if read.get("sexual_sounds"):
        return SOUND_OFF
    return SOUND_ON if int(read.get("speech_words") or 0) >= MIN_SPEECH_WORDS else SOUND_OFF


def why(read):
    """PURE. One plain sentence for the card: what was decided and what it was read from."""
    if not isinstance(read, dict):
        return "Black screen, muted: nothing is said during it."
    if read.get("sexual_sounds"):
        return ("Black screen, muted: the subtitles describe the sound as %s, so the sound goes too."
                % ", ".join('"%s"' % s for s in read["sexual_sounds"][:2]))
    if method(read) == SOUND_ON:
        return ("Black screen, sound kept: someone is speaking (%d words in the %s)."
                % (int(read.get("speech_words") or 0), read.get("source") or "transcript"))
    return "Black screen, muted: nobody speaks during it."


def annotate(moments, rate, cues, words):
    """Mutates. Every PICTURE moment learns what is said during it (`dialogue`) and opens
    suggesting the treatment that follows from it. Language moments are untouched, and so is a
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
        how = method(read)
        m["dialogue"] = dict(read, method=how, why=why(read))
        if m.get("category") == "onscreen":
            # A word SHOWN on screen (segmap.ONSCREEN): what is said over it is the tag itself,
            # so it opens black with the sound off whoever speaks. The reading is still kept.
            m["suggested_decision"] = SOUND_OFF
            stats[SOUND_OFF] += 1
            continue
        if m.get("suggested_decision") != "doesnt_count":
            m["suggested_decision"] = how
        stats[how] += 1
    return stats
