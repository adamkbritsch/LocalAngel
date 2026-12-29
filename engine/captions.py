"""White text on the black box, saying what was removed — so a covered scene is not a mystery.

WHY, user-dictated 2026-09-23: "on the top of black boxes, in white text, explain what's being
blocked out (whether that's being blocked out via video or audio, or both); this should clarify plot
stuff, not just saying 'breasts'".

SEMI-SMART, user-dictated: "it should just say what's happening under the black box and if anything
is muted what's muted". So the caption is composed from the evidence the pipeline already holds,
written in plain words a viewer would use, and it never claims more than the evidence supports:

  - WHAT IS UNDER THE BOX comes from the detector's own labels, mapped out of their clinical spelling
    — FEMALE_BREAST_EXPOSED becomes "bare chest", not "breasts" and certainly not the label. Several
    labels on one subject collapse to the most revealing one, because a viewer wants to know the
    degree, not the inventory.
  - HOW MANY PEOPLE comes from counting the moments that share the shot. That is real evidence
    already on the map and it is the difference between "nudity covered" and "two people, nudity
    covered", which is most of what a viewer actually wants to know.
  - WHAT WAS MUTED is named from the audio events that were actually heard — "gunshot muted", not
    "audio muted" — because naming it is what lets someone tell an edit from a fault in their system.

A LANGUAGE MUTE NEVER PRINTS THE WORD. Putting the swearword on screen in white text would defeat
the entire point of muting it, and it is the one caption mistake that would be actively worse than no
caption at all.

A moment's own `caption` still wins when somebody has written one, because a human who watched the
scene can always say it better. The composed line is what appears when nobody has.

HOW IT REACHES THE SCREEN (since 2026-12-27). This module only decides the WORDS and where a line
sits. The line is drawn once, by the worker, as a coverage map (worker/lib/run_caption.py), and
engine/framepipe.py lays it onto the black frame that replaces a covered one. It used to be
ffmpeg's `drawtext`, commanded through the same sendcmd script as a `drawbox`; framepipe's
docstring records why that went (the box filter was 8-bit, the text filter left Homebrew's
ffmpeg, and the text was drawn at the code for 10,000 nits).
"""

import os

# San Francisco ships with macOS and is a plain .ttf, so it needs no face index. A .ttc would.
FONT = "/System/Library/Fonts/SFNS.ttf"
# The last three are where a Fedora-family Linux keeps them (the Ally, 2026-12-27: with only the
# Mac's paths listed there was no font at all there, and every caption was silently dropped).
FALLBACK_FONTS = ("/System/Library/Fonts/Helvetica.ttc",
                  "/System/Library/Fonts/Supplemental/Arial.ttf",
                  "/usr/share/fonts/google-noto/NotoSans-Regular.ttf",
                  "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
                  "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf")

MIN_FONT = 20

# WRITING MUST BE READABLE IN THE TIME IT IS ON SCREEN (user-dictated 2026-12-27: "the writing on
# black screens needs to be reformatted, they need to be able to read it within the span of it
# appearing"). A reader gets 15 characters a second, the slow end of what subtitle guides allow
# (BBC about 15, Netflix 17 for children and 20 for adults), after half a second to find the
# line. Everything that decides how much a black screen says is worked out from these two: which
# form of the reason a short black screen carries (caption_for), how many words the model is
# asked for and how long its sentence stays up (describe.py).
READ_CPS = 15.0
READ_FIND_S = 0.5


MUTED_TAIL = ", sound muted"


def read_seconds(line):
    """PURE. How long a line (or a line of that many characters) must stay up to be read."""
    n = len(line) if isinstance(line, str) else int(line or 0)
    return READ_FIND_S + n / READ_CPS if n > 0 else 0.0


def chars_for(seconds):
    """PURE. The longest line that can be read in `seconds`."""
    return max(0, int((float(seconds or 0) - READ_FIND_S) * READ_CPS))


def _fps(rate):
    """PURE. Frames a second from "24000/1001" or a number; 0 when it cannot be read."""
    try:
        if isinstance(rate, str) and "/" in rate:
            num, den = rate.split("/", 1)
            return float(num) / float(den)
        return float(rate)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0

# What each category is called in a caption. Plain words, not label names: a viewer is not reading
# FEMALE_BREAST_EXPOSED.
CATEGORY_WORDS = {
    "nudity": "nudity",
    "violence": "graphic violence",
    "sexual": "a sex scene",
    "language": "language",
    "seen": "offensive writing",
}

# VidAngel's own headings, in a viewer's words. A moment made from VidAngel's list carries the
# heading as its label and nothing finer (the free list names headings only), and until
# 2026-12-27 every one of them fell through to its SHELF: a kiss was captioned "Nudity", a
# medical scene "Graphic violence", and a word on a wall "Onscreen". The caption must not claim
# more than the evidence supports, so each heading says exactly what VidAngel filed it under.
VIDANGEL_WORDS = {
    "Sex": "a sex scene",
    # Not a heading: a tag under Sex whose leaf is a gesture (vidangel.GESTURE_LABEL). It was
    # "a sex scene" over two men talking in a restaurant (live-caught 2026-12-27 on Drive).
    "Crude gesture": "a crude gesture",
    # Nor is this one: a tag under Sex whose leaf marks things that are no scene
    # (vidangel.CONTENT_LABEL). MEASURED 2026-12-28 on Pulp Fiction: "A sex scene" over two men
    # talking in a bar, a skirt blown up in a diner, two men tied to chairs.
    "Sexual content": "sexual content",
    # An assault filed under Sex (vidangel.ASSAULT_LABEL). It read "A kissing scene" at G.
    "Sexual assault": "a sexual assault",
    "Nudity & Immodesty": "nudity",
    # Not a heading: the leaf of the heading above that is the immodesty
    # (vidangel.IMMODESTY_LABEL). It read "Nudity" over a woman in a T-shirt.
    "Immodesty": "immodesty",
    "Kissing": "kissing",
    "Graphic Violence": "graphic violence",
    "Non-graphic Violence": "violence",
    "Gore": "gore",
    "Medical & Body Process": "a medical or bodily scene",
    # The heading does not tell a drink from a needle, and the caption says no more than it.
    "Drugs & Alcohol": "drug or alcohol use",
    # Not a heading: a scene VidAngel marks under a category its free list never names
    # (vidangel.UNNAMED_LABEL). It read "A scene VidAngel marks", which tells a viewer nothing
    # they did not see. By VidAngel's own sentences for 36 films (2026-12-29) nearly all are somebody
    # dead or unconscious (leaf 17) or violence off screen (13); 26 is its odds and ends.
    "Marked scene": "a disturbing scene",
    # The word headings. No black screen carries one (user-dictated 2026-12-28: "the picture
    # should never black out when the only trigger is a swear word"; for one day a tag under
    # them that takes the picture was a black screen). The heading alone, never "... on
    # screen": Drive's one (31:18) is a spoken line, nothing written.
    "Profanity": "profanity",
    "Blasphemy": "blasphemy",
    "Racial & Bigoted Slurs": "a slur",
    "Sexual Reference": "a sexual reference",
    "Childish Language": "crude language",
}

# What an unnamed scene is called (above). The summary's question leaves it out: it names
# nothing the model could look for (describe.question).
UNNAMED_WORDS = VIDANGEL_WORDS["Marked scene"]

# Detector labels in the words a viewer would use, ranked by how much they reveal. The rank is what
# collapses several labels on one subject into one phrase: a moment carrying both a bare chest and
# full nudity is described by the second, because the degree is the useful fact and the inventory is
# not.
LABEL_WORDS = (
    (5, ("FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"), "full nudity"),
    (4, ("BUTTOCKS_EXPOSED",), "bare backside"),
    (4, ("FEMALE_BREAST_EXPOSED",), "bare chest"),
    (2, ("FEMALE_GENITALIA_COVERED", "ANUS_COVERED"), "partial nudity"),
    (2, ("FEMALE_BREAST_COVERED", "BUTTOCKS_COVERED"), "partial nudity"),
    (1, ("MALE_BREAST_EXPOSED",), "a bare chest"),
)

CONCEPT_WORDS = {"gore": "a graphic injury", "fighting": "fighting", "sexual_act": "a sex scene"}

COUNT_WORDS = {2: "two people", 3: "three people", 4: "four people"}


def label_phrase(labels):
    """PURE. The most revealing plain-words phrase among these detector labels, or None.

    Most revealing, not all of them: "bare chest and partial nudity and a bare backside" is an
    inventory, and nobody reads an inventory off a black box in the two seconds they have."""
    best = None
    for rank, names, phrase in LABEL_WORDS:
        if any(lb in names for lb in labels or ()):
            if best is None or rank > best[0]:
                best = (rank, phrase)
    return best[1] if best else None


def font_path(candidates=None):
    """The first font that exists. None if there is none, which the caller must treat as "no caption"
    rather than as a reason to fail a render — a missing font is a cosmetic loss, not a wrong file."""
    for p in (candidates or (FONT,) + FALLBACK_FONTS):
        if p and os.path.exists(p):
            return p
    return None


# AT G THE REASON SAYS LESS, LIKE THE SENTENCE UNDER IT (user-dictated 2026-12-27, of that
# sentence: "if the setting is set to 'g' then don't say they had sex, say they kissed, lying
# is okay or revising the statement if the plot is still maintained"). Seen 2026-12-28: a G
# black screen read "A sex scene" above "They kiss". His words, applied to the line they
# were not said of, and to nothing else: nudity, a gesture and violence are named as they are.
SOFT_TIERS = ("G",)
SOFT_SUBJECTS = {"a sex scene": "a kissing scene", "a sexual assault": "an attack",
                 "sexual content": "mature content", "a sexual reference": "a mature reference"}
# An assault is never called kissing: that lie does not keep the plot. Each level names it as
# plainly as it can, PG between the two.
PLAIN_TIERS = ("PG",)
# A level that mutes a word does not print it either (2026-12-29): "sex" and "sexual" are PG-13's.
PLAIN_SUBJECTS = {"a sexual assault": "an assault", "a sex scene": "a love scene",
                  "sexual content": "mature content", "a sexual reference": "a mature reference"}


def subject_of(moment, tier=None):
    """PURE. What a moment was filtered FOR, in a viewer's words ("graphic violence", "a sex
    scene"). The caption leads with it, and describe.py hands the same words to the model that
    says what is going on (user, 2026-12-27: "feed that model the reason the scene was cut").
    `tier` is the edition's, and only a caption gives it: the model is told the truth, it
    has to know what to soften."""
    category = moment.get("category")
    labels = [moment.get("label")] + list(moment.get("also") or [])
    words = VIDANGEL_WORDS.get(moment.get("label")) or CONCEPT_WORDS.get(moment.get("label")) \
        or label_phrase(labels) or CATEGORY_WORDS.get(category, category or "content")
    return _at_level(words, tier)


def _at_level(words, tier):
    """PURE. A reason as an edition at `tier` says it."""
    if (tier or "") in SOFT_TIERS:
        return SOFT_SUBJECTS.get(words, words)
    return PLAIN_SUBJECTS.get(words, words) if (tier or "") in PLAIN_TIERS else words


# ONE REASON LINE ON A BLACK SCREEN (2026-12-29), however many scenes it is made of. Each scene had its own, one
# above the other: "A sex scene — picture blacked out, sound muted" over "Nudity — picture blacked out". Now the
# reasons are joined, the graver first, and what happens to the picture is said once.
GRAVER_FIRST = ("a sexual assault", "graphic violence", "gore", "a sex scene", "nudity", "violence", "drug or alcohol use",
                "sexual content", "a medical or bodily scene", "kissing", "a crude gesture", "immodesty")
# What says no more than another reason beside it.
COVERS = {"a sexual assault": ("a sex scene", "sexual content", "kissing", "violence"), "graphic violence": ("gore", "violence"),
          "gore": ("violence",), "a sex scene": ("sexual content", "kissing", "immodesty"), "nudity": ("immodesty",)}
MOST_REASONS = 3


def reasons_of(moments, tier=None):
    """PURE. What one black screen is black for, the graver first, each thing once and MOST_REASONS at most."""
    plain = []
    for m in moments:
        words = subject_of(m)
        if words not in plain:
            plain.append(words)
    beside = [w for w in plain if w != UNNAMED_WORDS]           # "a disturbing scene" adds nothing to any of them
    plain = [w for w in beside or plain if not any(w in COVERS.get(o, ()) for o in plain)]
    plain.sort(key=lambda w: GRAVER_FIRST.index(w) if w in GRAVER_FIRST else len(GRAVER_FIRST))
    out = []
    for w in plain:
        w = _at_level(w, tier)
        if w not in out:
            out.append(w)
    return out[:MOST_REASONS]


def joined(moments, seconds=None, tier=None, muted=False):
    """PURE. The one reason line of a black screen made of several scenes, in the longest form that can be read in
    `seconds`: whole, without the picture, without the sound, then with fewer reasons."""
    reasons = reasons_of(moments, tier)
    every = ", ".join(reasons)
    forms = ["%s \u2014 picture blacked out%s" % (every, MUTED_TAIL if muted else "")] + ([every + MUTED_TAIL] if muted else []) \
        + [", ".join(reasons[:n]) for n in range(len(reasons), 0, -1)]
    line = next((f for f in forms if seconds is None or read_seconds(f) <= float(seconds)), forms[-1])
    return line[0].upper() + line[1:]


def _screens(tracks, by_id):
    """PURE. [(moments, seconds in frames or None)]: the tracks of each black screen together, by touch. A moment in
    two black screens makes one of them, since a moment has one line; the length is that of the longest."""
    known = [t for t in tracks or [] if by_id.get(t.get("id") or t.get("moment"))]
    timed = sorted((t for t in known if t.get("start_frame") is not None and t.get("end_frame") is not None),
                   key=lambda t: int(t["start_frame"]))
    runs = []
    for t in timed:
        a, b, i = int(t["start_frame"]), int(t["end_frame"]), t.get("id") or t.get("moment")
        if runs and a <= runs[-1][1]:
            runs[-1][1] = max(runs[-1][1], b)
            runs[-1][2].append(i)
        else:
            runs.append([a, b, [i]])
    screens = []
    for a, b, ids in runs + [[None, None, [t.get("id") or t.get("moment")]] for t in known if t not in timed]:
        long = None if a is None else b - a
        for old in [s for s in screens if set(s[0]) & set(ids)]:
            screens.remove(old)
            ids = old[0] + ids
            long = max((n for n in (long, old[1]) if n is not None), default=None)
        screens.append((list(dict.fromkeys(ids)), long))
    return [([by_id[i] for i in ids], long) for ids, long in screens]


def describe(moment, muted_seconds=0.0, muted_events=None, peers_in_shot=1, character=None,
             brief=False, tier=None, remade=False):
    """PURE. What is under the box and what was muted, composed from the evidence on the map.

    Never claims more than the evidence supports, and never prints a muted word.

    `brief` is the form for a black screen too short to read the whole line in (caption_for):
    what it is, and that the sound is off when it is. That the picture is black needs no words
    on a black screen. `remade`: this scene may be given a sound of its own (its background with the people taken
    out, soundfill.py). The line is drawn before that sound is made, and a scene it cannot be
    made for falls back to silence, so the line then says nothing about the sound.

    `character` is the person under THIS box, identified by matching the face attached to it against
    the film's Plex cast. It leads the caption when known, because "Lucy Whitmore — bare chest
    covered" is what a viewer actually wants and "nudity covered" is not. It is absent far more often
    than it is present, and that is deliberate: the identifier refuses an ambiguous match rather than
    naming somebody, since a wrong name over a body is a confident false claim about a real person
    and is worse than the generic line it replaced."""
    category = moment.get("category")
    decision = moment.get("decision") or moment.get("suggested_decision")

    if category == "language":
        # The whole point of muting it is that it is not heard. Printing it would be worse than
        # saying nothing at all.
        return "A word muted"

    subject = subject_of(moment, tier)

    # Only for nudity. "Two people, a sex scene" reads badly, and for a graphic injury or a fight
    # the count is not the fact anybody wants — how many people are in a fight is not why the picture
    # went black.
    people = COUNT_WORDS.get(int(peers_in_shot or 1)) if category == "nudity" else None
    if people:
        subject = "%s, %s" % (people, subject)

    if remade and decision == "blackout+mute":
        decision = "blackout"
    if brief:
        line = subject + MUTED_TAIL if decision == "blackout+mute" else subject
    elif decision == "blackout":
        line = "%s — picture blacked out" % subject
    elif decision == "blackout+mute":
        line = "%s — picture blacked out, sound muted" % subject
    else:
        line = subject

    name = (character or "").strip()
    if name:
        # The character leads, and the people-count is dropped with it: naming somebody is strictly
        # more informative than counting them, and "Two people, Lucy Whitmore, bare chest covered"
        # is worse English than either alone.
        if people and subject.startswith(people):
            subject_only = subject[len(people) + 2:]
            line = line.replace(subject, subject_only, 1)
        # One em-dash per caption. The name takes it, so the inner clause falls back to a comma —
        # "Lucy Whitmore — full nudity — picture blacked out" reads as two unrelated thoughts.
        line = line.replace(" — picture blacked out", ", picture blacked out")
        line = "%s — %s" % (name, line[0].lower() + line[1:])

    named = [n for n in (muted_events or []) if n]
    if named:
        # Name it: that is what lets somebody tell an edit from a fault in their own system.
        line += "; %s muted" % " and ".join(n.lower() for n in named[:2])
    elif muted_seconds and muted_seconds > 0.05:
        line += "; %.0fs of sound muted" % muted_seconds
    return line[0].upper() + line[1:]


# Kept under the old name so nothing that imported it breaks; `describe` is the real one.
mechanical = describe


def caption_for(moment, muted_seconds=0.0, muted_events=None, peers_in_shot=1,
                character=None, seconds=None, tier=None, remade=False):
    """PURE. (text, source). `source` is "written" or "composed", so the UI can show which.

    `seconds` is how long the black screen lasts. A composed line that cannot be read in that
    time gives way to its brief form (read_seconds): "Graphic violence — picture blacked out"
    needs three seconds, "Graphic violence" a second and a half."""
    written = (moment.get("caption") or "").strip()
    if written:
        return written, "written"
    character = character or moment.get("character")
    full = describe(moment, muted_seconds, muted_events, peers_in_shot, character, tier=tier,
                    remade=remade)
    if seconds is None or read_seconds(full) <= float(seconds):
        return full, "composed"
    brief = describe(moment, muted_seconds, muted_events, peers_in_shot, character, brief=True,
                     tier=tier, remade=remade)
    if read_seconds(brief) > float(seconds) and brief.endswith(MUTED_TAIL):
        # A second and a half of black: what it is, and nothing else. The sound being off is
        # heard; a line that cannot be read tells nobody anything.
        return brief[:-len(MUTED_TAIL)], "composed"
    return brief, "composed"


def peers_in_shot(moment, moments):
    """PURE. How many approved visual moments share this one's shot — i.e. how many subjects.

    Real evidence already on the map, and the difference between "nudity covered" and "two people,
    nudity covered", which is most of what a viewer wants to know."""
    shot = moment.get("shot_id")
    if shot is None:
        return 1
    return max(1, sum(1 for m in moments or []
                      if m.get("shot_id") == shot and m.get("category") != "language"))


# FORMAT 2 (2026-12-27, the same user rule). On a black screen there is nothing else to look at,
# so the writing sits where the eyes already are, the middle, in type that reads from a sofa at
# a glance:
#   - the REASON, just above the middle;
#   - under it, larger, the sentence that says what is going on, in lines short enough to take
#     in at once (subtitle practice: about 40 characters a line, three lines at most).
# Until then each was one 2.5% line across the very top of the picture, a sentence running the
# whole width.
#
# The two are anchored and never move: reasons stack UP from REASON_BOTTOM, the sentence flows
# DOWN from SUMMARY_TOP. A reason does not jump when a sentence arrives under it or changes
# length. The rows between the anchors stay empty ON PURPOSE, and nothing is placed outside
# CLEAR_TOP..CLEAR_BOTTOM: the pixel gate reads one sample at the exact middle of every black
# screen and four at 20% and 80% of it (maskqc.interior_points), and a glyph there would fail a
# correct film. test_captions holds this layout to that gate's own points.
#
# FORMAT 3 (the same day): THE FILM'S OWN CAPTIONS, where subtitles always are, at the bottom
# (user-dictated: "captions should always appear inside blacked out scenes, they appear when
# they would appear if the blacked out scene didn't occur"; spoken.py says which lines). Two
# lines at most, under the gate's lower samples: nothing of them is placed above SPOKEN_TOP.
FORMAT = 3
REASON_FRACTION = 0.04       # of the picture's height: 64 px on a 1600-line scope picture
SUMMARY_FRACTION = 0.05      # 80 px there
SPOKEN_FRACTION = 0.04       # 64 px there: about a subtitle's size, and two lines clear the gate
REASON_BOTTOM = 0.47         # of the picture's height
SUMMARY_TOP = 0.53
CLEAR_TOP, CLEAR_BOTTOM = 0.225, 0.775
SPOKEN_TOP, SPOKEN_BOTTOM = 0.825, 0.96
WRAP_CHARS = 38
MAX_SUMMARY_LINES = 3
SPOKEN_WRAP = 42             # a subtitle line, by long convention
MAX_SPOKEN_LINES = 2
# No line is wider than this much of the picture: it is drawn smaller first (the worker).
MAX_WIDTH_FRACTION = 0.86
# Between two stacked lines, in multiples of the font size.
LINE_GAP_EM = 0.25
SUMMARY_GAP_EM = 0.15
# A line wider than the picture is drawn smaller, but never smaller than this: below it nobody
# can read it from a sofa and the frame may as well clip it.
MIN_FIT_FONT = 14


def reason_size(frame_height):
    """PURE. The reason line's type size: 64 px on a 1600-line picture, 86 on 2160."""
    return max(MIN_FONT, int(round(int(frame_height) * REASON_FRACTION)))


def summary_size(frame_height):
    """PURE. The sentence's type size: 80 px on a 1600-line picture, 108 on 2160."""
    return max(MIN_FONT, int(round(int(frame_height) * SUMMARY_FRACTION)))


def spoken_size(frame_height):
    """PURE. The film's own captions: 64 px on a 1600-line picture, 86 on 2160."""
    return max(MIN_FONT, int(round(int(frame_height) * SPOKEN_FRACTION)))


def spoken_rows(text):
    """PURE. A caption's lines as it is shown: its own line breaks, which spoken.py has
    already held to MAX_SPOKEN_LINES of about SPOKEN_WRAP characters."""
    return [r for r in (" ".join(x.split()) for x in str(text or "").split("\n")) if r]


# The name the size had while there was one size.
base_size = reason_size


def wrap(text, width=WRAP_CHARS, most=MAX_SUMMARY_LINES):
    """PURE. `text` as the lines it is shown in: as few as hold it at about `width` characters
    each, never more than `most`, and broken so the lines are as even as they can be (one long
    line and an orphaned word reads slower than two even ones)."""
    words = (text or "").split()
    if not words:
        return []
    flat = " ".join(words)
    k = min(int(most), max(1, -(-len(flat) // int(width))), len(words))
    if k <= 1:
        return [flat]

    def rows(cuts):
        edges = [0] + list(cuts) + [len(words)]
        return [" ".join(words[a:b]) for a, b in zip(edges, edges[1:])]

    def cost(lines):
        longest = max(len(ln) for ln in lines)
        return (longest, sum((longest - len(ln)) ** 2 for ln in lines))

    best = None
    n = len(words)
    if k == 2:
        candidates = ((i,) for i in range(1, n))
    else:
        candidates = ((i, j) for i in range(1, n - 1) for j in range(i + 1, n))
    for cuts in candidates:
        lines = rows(cuts)
        c = cost(lines)
        if best is None or c < best[0]:
            best = (c, lines)
    return best[1] if best else [flat]


def _mostly(lo, hi, spans):
    """PURE. Is at least half of the frames [lo, hi) in these [(lo, hi)]?"""
    n, end = 0, lo
    for a, b in sorted((int(s[0]), int(s[1])) for s in spans or []):
        a, b = max(a, end), min(b, hi)
        if b > a:
            n, end = n + b - a, b
    return hi > lo and 2 * n >= hi - lo


def lines_for(tracks, moments, rate=None, tier=None, remade=None, voiced=None):
    """PURE. {moment id: caption text} for every black screen that has something to say. Every
    scene of one black screen has the same line (joined), so it is there once and never changes.
    With `rate`, a black screen too short to read its whole line in carries the brief one
    (caption_for). `tier` is the edition's: at G a reason says less (SOFT_SUBJECTS).
    `remade`: [(lo, hi)] frames this edition may give another sound (pass2.remade_frames); a
    muted scene mostly in them does not say it is silent. describe.plan is not told of them,
    so that switching the fill moves no span and asks the model nothing again: the reason is
    then shorter than the time the first sentence waits for it.
    `voiced`: [(lo, hi)] frames in which a made voice says a line (voices.py); a scene with
    any of them in it is not silent either."""
    by_id = dict((m.get("id"), m) for m in moments or [] if m.get("id"))
    fps = _fps(rate) if rate else 0.0
    out = {}

    def heard(mom, track):
        """May this scene be given a sound, or a voice?"""
        lo = int(mom.get("start_frame", track.get("start_frame", 0)))
        hi = int(mom.get("end_frame", track.get("end_frame", 0)))
        return _mostly(lo, hi, remade) or any(int(v[0]) < hi and int(v[1]) > lo for v in voiced or [])
    where = dict((t.get("id") or t.get("moment"), t) for t in tracks or [])
    for scenes, frames in _screens(tracks, by_id):
        seconds = frames / fps if fps > 0 and frames is not None else None
        several = [m for m in scenes if not (m.get("caption") or "").strip()]
        for mom in scenes:
            if len(several) > 1 and mom in several:
                text = joined(several, seconds, tier, all(
                    (m.get("decision") or m.get("suggested_decision")) == "blackout+mute" and not heard(m, where[m["id"]])
                    for m in several))
            else:
                text, _src = caption_for(mom, 0.0, None, peers_in_shot(mom, moments or []), mom.get("character"),
                                         seconds=seconds, tier=tier, remade=heard(mom, where[mom["id"]]))
            if text and text.strip():
                out[mom["id"]] = text.strip()
    return out


def _rows(i, text, notes, spoken):
    """PURE. The strings one id is drawn as: a reason is one, a sentence its wrapped lines, a
    caption of the film's its own lines."""
    if i in spoken:
        return spoken_rows(text)
    return wrap(text) if i in notes else [text]


def draw_list(texts, notes, active, spoken=()):
    """PURE. {string: size in px}: every distinct string a film's black screens show, at the
    size it is shown. A reason is one string; a sentence (`notes` are the ids that are
    sentences) is its wrapped lines; one of the film's own captions (`spoken`) is its lines."""
    ah = int(active[1])
    notes, spoken = set(notes or ()), set(spoken or ())
    out = {}
    # Spoken first and reasons last: where one string is wanted at two sizes (a caption that
    # happens to read the same as a reason), the reason's size is the one drawn.
    order = ((spoken, spoken_size(ah)), (notes - spoken, summary_size(ah)), (None, reason_size(ah)))
    for ids, size in order:
        for i in sorted(texts or {}, key=str):
            if not texts[i]:
                continue
            if (ids is None and i not in notes and i not in spoken) or (ids is not None and i in ids):
                for row in _rows(i, texts[i], notes, spoken):
                    out[row] = size
    return out


def shown(texts, drawn, notes=(), spoken=()):
    """PURE. {id: text} for the lines that can be shown whole: a reason that was drawn, a
    sentence or a caption EVERY line of which was. Half of one is not shown."""
    notes, spoken = set(notes or ()), set(spoken or ())
    out = {}
    for i, t in (texts or {}).items():
        if not t:
            continue
        rows = _rows(i, t, notes, spoken)
        if rows and all(r in (drawn or {}) for r in rows):
            out[i] = t
    return out


def worker_spec(texts, font, active, out_dir, size=None, sizes=None):
    """PURE. What the caption worker is asked to draw: each DISTINCT line once (a film says
    "Graphic violence — picture blacked out" forty times and needs it drawn once), no wider
    than MAX_WIDTH_FRACTION of the picture. `active` is (w, h, x, y).

    `sizes` is {string: px} (draw_list): each string at its own size. Without it every text is
    drawn at `size`, or at the reason's size for this picture (the debug reel's cards, the
    setup check)."""
    base = int(size) if size else reason_size(active[1])
    if sizes is not None:
        items = [{"id": "line%04d" % i, "text": t, "size": int(sizes[t])}
                 for i, t in enumerate(sorted(t for t in sizes if t))]
    else:
        distinct = sorted(set(t for t in (texts or {}).values() if t))
        items = [{"id": "line%04d" % i, "text": t} for i, t in enumerate(distinct)]
    return {"font": font, "size": base, "min_size": MIN_FIT_FONT,
            "max_width": max(1, int(int(active[0]) * MAX_WIDTH_FRACTION)), "dir": out_dir,
            "items": items}


def layout(ids, texts, drawn, active, notes=(), spoken=()):
    """PURE. [(string, x, y)] for the writing on one frame, inside the PICTURE (the active
    area, so it sits in the image on a letterboxed film), every line centred across it.

    Reasons, in the order the filters began, stack upward from REASON_BOTTOM with the earliest
    on top. The sentence (an id in `notes`) flows down from SUMMARY_TOP in its wrapped lines,
    all of them or none. The film's own captions (ids in `spoken`) sit at the bottom, their
    last line ending at SPOKEN_BOTTOM, MAX_SPOKEN_LINES at most. `drawn` is {string: (w, h,
    size)} from the worker; what it did not draw is left out, and so is anything that would
    leave its own rows (CLEAR_TOP..CLEAR_BOTTOM, SPOKEN_TOP..SPOKEN_BOTTOM)."""
    aw, ah, ax, ay = [int(v) for v in active]
    notes, spoken = set(notes or ()), set(spoken or ())
    drawn = drawn or {}
    reasons, said, heard, seen = [], [], [], set()
    for i in ids or ():
        text = (texts or {}).get(i)
        if not text or text in seen:
            continue
        seen.add(text)
        if i in spoken:
            rows = spoken_rows(text)
            if rows and all(r in drawn for r in rows) \
                    and len(heard) + len(rows) <= MAX_SPOKEN_LINES:
                heard.extend(rows)
        elif i in notes:
            rows = wrap(text)
            if rows and all(r in drawn for r in rows):
                said.extend(rows)
        elif text in drawn:
            reasons.append(text)

    def centred(w):
        return ax + max(0, (aw - int(w)) // 2)

    out, above = [], []
    y = ay + int(round(ah * REASON_BOTTOM))
    for text in reversed(reasons):
        w, h, used = drawn[text]
        y -= int(h)
        if y < ay + ah * CLEAR_TOP:
            break
        above.append((text, centred(w), y))
        y -= int(round(int(used or reason_size(ah)) * LINE_GAP_EM))
    out.extend(reversed(above))

    below = []
    y = ay + int(round(ah * SUMMARY_TOP))
    for text in said:
        w, h, used = drawn[text]
        below.append((text, centred(w), y))
        y += int(h)
        if y > ay + ah * CLEAR_BOTTOM:
            below = []                               # all of the sentence, or none of it
            break
        y += int(round(int(used or summary_size(ah)) * SUMMARY_GAP_EM))

    foot = []
    y = ay + int(round(ah * SPOKEN_BOTTOM))
    for text in reversed(heard):
        w, h, used = drawn[text]
        y -= int(h)
        if y < ay + ah * SPOKEN_TOP:
            foot = []                                # all of what is said, or none of it
            break
        foot.append((text, centred(w), y))
        y -= int(round(int(used or spoken_size(ah)) * SUMMARY_GAP_EM))
    return out + below + list(reversed(foot))


def digest(texts, level):
    """PURE. What the caption pixels depend on, for the segment cache's identity: a reworded
    caption, a different brightness or a different FORMAT is a different picture."""
    import hashlib
    blob = "\n".join("%s|%s" % (k, v) for k, v in sorted((texts or {}).items()))
    return hashlib.sha256(("f%d\n%d\n%s" % (FORMAT, int(level), blob)).encode("utf-8")).hexdigest()[:16]
