"""What is going on behind a black screen, in a sentence.

WHY THIS EXISTS (user, 2026-12-27: "add a recognition ai that puts text on the black frames
explaining what's going on, just a small model that's barely an ai", then "feed that model the
reason the scene was cut" and "have the model itself in the repo, so it's a part of expurgate").
A black screen has always said WHY it is black ("Graphic violence — picture blacked out",
captions.py). It said nothing about WHAT is happening, so a viewer who sits through a minute and
a half of black has lost the film.

VIDANGEL SAYS WHAT HAPPENS, AND THE MODEL ADDS TO IT (the hub, 2026-12-29). A person at VidAngel
wrote a sentence about every scene it marks ("A man drowns another man."), which this module took
for signed-in only until that day; the model, shown four frames of the same dark, had said "A
person swims out to sea at night." So those sentences come first, worded for the level
(told.py), and a line of the model's is shown beside them only for what they leave out
(`notes`, `adds`). A film whose list has none is described by the model alone, as below.

HOW. The black stretches are cut into spans a line can be read in (at shot changes, never
shorter than MIN_SECONDS, never longer than MAX_SECONDS). For each span the worker is shown a few
frames from the scan's small copy of the film (proxy.mp4: already tone-mapped, 480 lines) and
asked, with the reason the scene was filtered, what happens in it. The model is
worker/describer/ in this repo. Its answer is cut to one sentence and SCREENED before it can
reach a frame (`clean`).

WHAT THE LINE SAYS (user-dictated 2026-12-27, two sentences that pull against each other and
are both the rule: "make sure the summary doesn't detract from the main goal of 'censorship'",
and an hour later, when the first screen had dropped every sentence with blood or a body in it,
"while censored things shouldn't be gratified or 'smut described' in the explanations, the
explanations should still convey what happened literally or for the plot"). So the line states
the event the way a parents' guide does: "A man is shot in a car", "Two people have sex",
"A wounded man looks at himself in a mirror". It says WHAT HAPPENED, plainly, and never
lingers: no anatomy, nothing a body is wearing or not wearing put as an attraction, no gore
past the fact of the injury. A sentence that crosses that line is dropped and its span keeps
the reason line alone; a sentence that only states the fact stays, because a viewer who sat
through a black minute with no idea what happened has lost the film.

AT G THE LINE IS SOFTENED, AND MAY SAY LESS THAN THE TRUTH (user-dictated 2026-12-27: "if the
setting is set to 'g' then don't say they had sex, say they kissed, lying is okay or revising
the statement if the plot is still maintained"). A G edition is made for a child in the room:
a sex scene reads "They kiss", an undressed character is not mentioned as undressed, and blood
is not mentioned at all (that last is this module's reading of the same rule, not his words).
The plot must still follow: who was with whom, who was hurt, who left.

A DESCRIPTION IS A COSMETIC EXTRA, NEVER A GATE. No model, no proxy, a worker that dies: the
film renders exactly as it did before today, and its report says why the lines are missing.
A description never covers a frame either: framepipe.cover_runs takes these spans as NOTES.

Everything a description depends on is in `identity()`: the edition's digest carries it
(pass2.render_digest), so an edition made before a model or a wording change is not reused.
"""

import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import cancel
import captions
import card
import procs
import timing
import versions
import whodoes
import worker

SCHEMA = 1
FILE_NAME = "describe.json"

# Where the model lives: IN THE REPO (user-dictated 2026-12-27), beside the worker that runs it.
# Never fetched at run time.
MODEL_DIR = os.path.expanduser("~/discretion/worker/describer")
# WHICH model is in the folder is the folder's own business: MODEL.json, written by
# worker/lib/fetch_describer.py (its --pin is the only thing that changes the model). It names
# the source, the exact revision and every file with its size and checksum. Chosen 2026-12-27:
# Qwen3-VL-4B-Instruct (Apache-2.0), after SmolVLM-500M said "A man is cuddling a cat" of a
# beating and Florence-2 could not be told the reason. On the Ally's 16 GB card: 8.7 GB,
# 1.1 to 1.4 s a span, a film's few hundred spans in minutes (user, the same day: "the model
# can be big enough for that machine").
MANIFEST = "MODEL.json"
MANIFEST_SCHEMA = 1

# Bumped when `question`, `clean` or the timing changes what a frame would say.
# 4: a sentence is asked for, and kept, only at the length its time on screen can be read in.
# 5: a violent scene's line says what the violence is, as plainly as the edition's tier allows.
# 6: a line that only says nothing happens is not shown, and none speaks of "these frames".
# 7: a line cut to fit its time keeps the clause that names the violence.
# 8: a cut never ends on a clause that lost its verb or a verb that lost its thing, and at PG
#    blood on a thing is not an injury.
# 9: somebody out of the picture is not "away" ("points a gun at someone away").
# 10: a G line names no drug and no drink (VidAngel's "Drugs & Alcohol" became a filter).
# 11: "No one acts; the scene is silent and still." is not shown, and immodesty is named to
#     the model as that, not as nudity.
# 12: a whole line never ends on a clause with no doing word ("...as woman with blood on her").
# 13: the question asks for a complete sentence with its articles (FULL_SENTENCE); what was
#     read in one black screen is kept across a gap between its spans; a guess at a mood is
#     not news; "the viewer" is the camera; at G a weapon put to somebody is a threat to
#     the person ("threatens another man's head").
# 14: a G edition asks of a violent span what a PG edition asks, and soften() says it softly.
# 15: at G EVERY span is asked the plain question first, and the gentle one only when the
#     plain answer cannot be shown (wants_gentle).
# 16: a cut ends where a phrase ends or the line is not shown (shorten); a gag is called a
#     gag at every level; at G an attack is not named as where somebody was hurt, held at
#     gunpoint is a threat, a mouth forced or a posture in a scene filtered for sex is not
#     shown; a child is never in a sentence with a toilet or a bath.
# 17: nobody is "a character" and a cut is not something that happens; people who stay as
#     they are are described once (same_picture); an assault is told as no love and in no
#     posture at any level; at G a blade coming down on somebody is a threat.
# 18: what happens is said by VidAngel's own sentence where it wrote one (told.py) and the model
#     adds who comes, who goes, where it is and how it ends; how somebody is dressed while they
#     sit or stand is not said; "sex" is said at PG-13.
# 19: a sentence of VidAngel's is read word by word (whodoes.py): "dead" and "bloody" are of the one
#     they stand beside, and what is threatened or joked about is not told as done; at G what is done
#     to somebody is who hurts whom; below PG-13 a word nobody has read is not said (levelwords.py).
# 20: a death is said at every level (whodoes.death).
# 21: what a cut leaves that is no sentence is asked in general (told._NO_SENTENCE and its neighbours); whose the head,
#     the stomach or the nose is; a picture, a birth and an injection are told as what they are.
# 22: gunned down, shot dead and burned alive are deaths (whodoes._shot_down); who is operated on or has a wound seen to
#     is said (whodoes.tended); a line of the model's says where somebody is, never which way they go (stands).
# 23: a line has to name somebody or something no line of its black screen had yet (all_known).
# 24: whose head, arm or blood it is; the number after "and is seen"; the other of two; held by the throat is hurt at G.
# 25: "two boys' heads" and "one cook's hand" at the end of a list are people too (and no longer go round for good).
# 26: with somebody young anywhere in a scene of a body nothing is said of it, by VidAngel or by the model (told.young).
# 27: a bloody knife hurts nobody; who does something goes before the blood on them; two with blood are both named; less of a
#     dance, a hand up a skirt and a shot in the arm below PG-13.
# 28: a syringe that stands in somebody's chest was given to them.
# 29: who falls down dead dies; an act that is only shown is told; a drug that is only talked about is not taken
WORDING = 29

# A SENTENCE IS UP FOR AT LEAST AS LONG AS IT TAKES TO READ (user-dictated 2026-12-27: "the
# writing on black screens needs to be reformatted, they need to be able to read it within the
# span of it appearing"). captions.read_seconds is the clock: 15 characters a second after half
# a second to find the line. Three things follow from it:
#   - the model is asked for only as many words as the span has time for (words_for);
#   - a sentence that still runs over is cut at a clause, or not shown (notes);
#   - the FIRST sentence of a black stretch comes in once the reason above it has been read
#     (plan): the reason is new there and is read first, and that time is not the sentence's.
#
# THE LINES FOLLOW ONE ANOTHER THROUGH A SCENE, AND NONE IS UP FOR MORE THAN FIVE SECONDS
# (user-dictated 2026-12-27: "it should be sequential, a description shouldn't last more than
# 5 seconds"; the same day: "there can be sequentially more than one description"). Until
# then a span ran up to 12 s, a line could take its neighbour's time and stay for 16, and two
# spans saying the same thing became one line for as long as both lasted. Now a span is
# MIN_SECONDS to MAX_SECONDS long, nothing is held past MAX_SECONDS, and a line that would
# only repeat the one before it is not shown again: the reason stays up alone until there is
# something new to say.
MIN_SECONDS = 3.0
MAX_SECONDS = 5.0
# What is left of a black stretch once its reason has been read must be at least this long,
# or it carries no sentence: nothing worth saying can be read in less.
LEAST_SECONDS = 2.5
CHARS_A_WORD = 6
# "A man hits another man." A span of LEAST_SECONDS has time for exactly this many.
MIN_ASK_WORDS = 5
# A sentence cut to fit its time must still be one.
MIN_FIT_CHARS = 24
MIN_FIT_WORDS = 4

# Frames shown to the model for one span, spread across it: one frame of a fight is a face,
# and a blow lasts less than a second.
FRAMES_PER_SPAN = 4
FRAME_SPREAD = (0.125, 0.375, 0.625, 0.875)

# ANY TIME THERE IS VIOLENCE THE LINE SAYS WHAT IT IS (user-dictated 2026-12-27: "any time
# there is violence the description should explain what it is, and then that can be toned down
# the lower the rating is selected"). A violent span is asked who does what to whom and, when
# someone is hurt, how and with what (question); how plainly that is said follows the
# edition's tier (grade): the act, the weapon and a death at PG-13; the act without where or
# how badly at PG; that someone is hurt at G.
#
# IT IS ASKED ONLY WHAT ITS OWN FRAMES SHOW. MEASURED on Drive the same day, two ways of
# getting it wrong:
#   - asked to "name the act itself (shoots, stabs, beats, chokes)", the model took its answer
#     from the question: a man found beaten in a car park became "A man is stabbed and killed
#     by another", and three more scenes gained a stabbing the film does not have. The question
#     gives no example acts now, and says never to guess;
#   - shown six frames from across a whole scene so that its first line could sum the violence
#     up, it summed up violence that was not there the same way. A line is shown the few
#     seconds it is up for and nothing else.
# VidAngel marks a whole scene, and most of a violent scene is not the blow: where nobody is
# being hurt the line says what the people are doing, and the lines either side say the rest.
VIOLENCE_REASONS = ("graphic violence", "violence", "gore")


def violent(reasons):
    """PURE. Is a span with these reasons (captions.subject_of's words) a violent one?"""
    return any(r in VIOLENCE_REASONS for r in reasons or ())

# Three wrapped lines in the middle of the picture hold about 110 characters (captions.wrap).
# The model is asked for at most MAX_WORDS; a sentence that still runs past MAX_CHARS is cut at
# a clause.
MAX_CHARS = 110
MAX_WORDS = 16
MIN_WORDS = 3

# A film is a few hundred spans. This is a fence against a broken map, not a budget.
MAX_SPANS = 1500

NOTE_PREFIX = "d"


def manifest(model_dir=MODEL_DIR):
    """The model the folder says it holds (MODEL.json), or None when it says nothing readable."""
    try:
        with open(os.path.join(model_dir, MANIFEST)) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != MANIFEST_SCHEMA:
        return None
    files = doc.get("files")
    if not isinstance(files, list) or not files or not doc.get("name"):
        return None
    return doc


def model_name(doc):
    """PURE. "<name>@<revision>" for a manifest, "none" without one."""
    if not doc:
        return "none"
    return "%s@%s" % (doc.get("name"), str(doc.get("revision") or "unpinned")[:12])


def identity(model_dir=MODEL_DIR):
    """What every description depends on besides the film: which model (and which revision of
    it), and how it is asked and screened."""
    return "%s/w%d/f%d" % (model_name(manifest(model_dir)), WORDING, FRAMES_PER_SPAN)


# --- which frames, for how long --------------------------------------------------------------

def covered(tracks):
    """PURE. [(a, b)]: the frames some filter blacks out, merged and ascending."""
    rows = sorted((int(t["start_frame"]), int(t["end_frame"])) for t in tracks or []
                  if int(t["end_frame"]) > int(t["start_frame"]))
    out = []
    for a, b in rows:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _fps(rate):
    r = timing.parse_rate(rate)
    return float(r) if r else 0.0


def pieces(a, b, shots, rate, min_s=MIN_SECONDS, max_s=MAX_SECONDS):
    """PURE. [(lo, hi)] cutting [a, b) of a black stretch into the spans a line is shown for,
    one after another.

    Cut at shot changes, because a new shot is a new picture to describe. A shot too short to
    read a line in takes in the shots after it until it is long enough (the last one joins
    the span before it). NO SPAN IS LONGER
    THAN `max_s` (user-dictated 2026-12-27: "a description shouldn't last more than 5
    seconds"): a longer one is cut evenly. Where an even cut would leave spans too short to
    read (one only just over `max_s`), the line is up for `max_s` and the last moment of the
    span carries none."""
    a, b = int(a), int(b)
    fps = _fps(rate)
    if b <= a or fps <= 0:
        return []
    short = max(1, int(round(min_s * fps)))
    long_ = max(short, int(max_s * fps))
    cuts = sorted(set(int(s[0]) for s in shots or [] if a < int(s[0]) < b))
    edges = [a] + cuts + [b]
    glued = []
    for lo, hi in zip(edges, edges[1:]):
        if glued and glued[-1][1] - glued[-1][0] < short:
            glued[-1] = (glued[-1][0], hi)
        else:
            glued.append((lo, hi))
    if len(glued) > 1 and glued[-1][1] - glued[-1][0] < short:
        glued[-2:] = [(glued[-2][0], glued[-1][1])]
    out = []
    for lo, hi in glued:
        n = hi - lo
        k = max(1, -(-n // long_))
        if k > 1 and n // k < short:
            for i in range(k - 1):
                out.append((lo + long_ * i, lo + long_ * (i + 1)))
            continue
        for i in range(k):
            out.append((lo + n * i // k, lo + n * (i + 1) // k))
    return out


def sample_frames(lo, hi, spread=FRAME_SPREAD):
    """PURE. The frames of [lo, hi) the model is shown, in order, without repeats."""
    lo, hi = int(lo), int(hi)
    out = []
    for f in spread:
        k = min(hi - 1, max(lo, lo + int((hi - lo) * f)))
        if k not in out:
            out.append(k)
    return out


def reasons_at(frame, tracks, moments):
    """PURE. Why this frame is black, in a viewer's words, earliest filter first, no repeats."""
    by_id = dict((m.get("id"), m) for m in moments or [] if m.get("id"))
    here = sorted((int(t["start_frame"]), str(t.get("id")), t) for t in tracks or []
                  if int(t["start_frame"]) <= int(frame) < int(t["end_frame"]))
    out = []
    for _s, _k, t in here:
        m = by_id.get(t.get("id") or t.get("moment"))
        words = captions.subject_of(m) if m else None
        if words and words not in out:
            out.append(words)
    return out


def words_for(seconds, lead=0):
    """PURE. How many words the model is asked for, for a span that long: what can be read in
    it (captions.chars_for) once the `lead` characters of a new reason above it have been.
    Never fewer than MIN_ASK_WORDS (a sentence needs a subject and a verb; `notes` deals with
    one that then does not fit) and never more than MAX_WORDS."""
    room = float(seconds) - captions.read_seconds(int(lead or 0))
    return max(MIN_ASK_WORDS, min(MAX_WORDS, captions.chars_for(room) // CHARS_A_WORD))


def lead_chars(frame, tracks, lines):
    """PURE. How many characters of reason are on screen at `frame`: every filter covering it,
    each distinct line once (`lines` is captions.lines_for's {moment id: text})."""
    seen = []
    for t in tracks or []:
        if int(t["start_frame"]) <= int(frame) < int(t["end_frame"]):
            text = (lines or {}).get(t.get("id") or t.get("moment"))
            if text and text not in seen:
                seen.append(text)
    return sum(len(t) for t in seen)


def plan(tracks, moments, shots, rate, limit=MAX_SPANS, busy=None, tier=None, young=None, banned=None):
    """PURE. [{"id", "start_frame", "end_frame", "frames", "reasons", "lead", "words"}] for
    every black stretch with time to read a line in, one span after another through it. Ids
    are stable for a given plan ("d0001", in film order).

    The first span of a stretch begins once the reason that appears with it has been read
    (captions.read_seconds): the two are never read against each other, and a stretch with
    less than LEAST_SECONDS left after its reason carries the reason alone. `lead`: the
    characters the viewer reads in a span before its sentence, which is whatever `busy(lo,
    hi)` counts there (pass2 gives the film's own captions in a MUTED scene, where they are
    read and not heard: spoken.py). `words`: how many the model is asked for (words_for).
    `tier`: the edition's, because the reason is the one that edition shows (at G a sex
    scene's reason is a longer line: captions.SOFT_SUBJECTS).
    `young`: the frames (told.quiet) of the black screens with somebody young in a scene of a body. Nothing is planned
    there, so no picture of it is read and the model is never asked."""
    fps = _fps(rate)
    lines = captions.lines_for(tracks, moments, rate, tier=reason_level(tier, banned))
    out = []
    for a, b in covered(tracks):
        if fps <= 0 or any(lo < b and hi > a for lo, hi in young or ()):
            continue
        reading = captions.read_seconds(lead_chars(a, tracks, lines))
        first = a + int(-(-reading * fps // 1))
        if (b - first) / fps < LEAST_SECONDS:
            continue
        for lo, hi in pieces(first, b, shots, rate):
            frames = sample_frames(lo, hi)
            lead = int(busy(lo, hi) or 0) if busy else 0
            out.append({"id": "%s%04d" % (NOTE_PREFIX, len(out) + 1),
                        "start_frame": lo, "end_frame": hi, "frames": frames,
                        "reasons": reasons_at(frames[len(frames) // 2], tracks, moments),
                        "lead": lead, "words": words_for((hi - lo) / fps, lead),
                        # The black screen this span is in, by its first frame (notes).
                        "stretch": a})
            if len(out) >= limit:
                return out
    return out


# --- what the model is asked -----------------------------------------------------------------

# Reasons that are about a body. They ARE named to the model (it cannot say what happened in a
# scene it is not told is a sex scene); what they change is the screen: a sentence that names a
# child in one of these scenes is never shown at all.
BODY_REASONS = ("nudity", "a sex scene", "kissing", "a sexual reference", "a crude gesture",
                "sexual content", "immodesty", "a sexual assault")
# What a question calls a reason, where that is not the reason's own words. An assault was put to
# the model as "a sex scene" before it had a label (2026-12-28) and still is: the same question
# is the same answer, kept. What it is told apart by is what is done with the answer
# (wants_gentle). Tell it the truth only together with a measurement of what it then says.
ASKED_AS = {"a sexual assault": "a sex scene"}
# ... and what an answer about one never says, at any level (clean).
LOVE_WORDS = frozenset(
    "kiss kisses kissing kissed sex love lovers romantic romantically intimate intimately "
    "intimacy passionate passionately embrace embraces embracing cuddle cuddling".split())


# The tier whose lines are softened (lexicon.TIERS: G, PG, PG-13).
SOFT_TIERS = ("G",)


def soft(tier):
    """PURE. Is this an edition whose lines say less than what happened?"""
    return (tier or "") in SOFT_TIERS


LITERAL, PLAIN, SOFT = "literal", "plain", "soft"


def grade(tier):
    """PURE. How plainly an edition's lines say what happened: SOFT at G, PLAIN at PG, LITERAL
    at PG-13 and for any tier this does not know (lexicon.TIERS: G, PG, PG-13)."""
    t = (tier or "").strip().upper()
    return SOFT if t == "G" else PLAIN if t == "PG" else LITERAL


def _violence_question(shown, because, most, tier):
    """PURE. question() for a violent span: what happens in its frames, and when someone is
    hurt in them, how. No example acts, and never a guess (MEASURED 2026-12-27: see
    VIOLENCE_REASONS).

    TWO QUESTIONS, NOT THREE: A G EDITION ASKS WHAT A PG EDITION ASKS, and soften() says the
    answer softly. Until 2026-12-28 G had a question of its own ("fit for a young child ...
    say only that someone is hurt or that people fight"). MEASURED that day on Drive's G
    edition, all 106 lines read against PG's answers for the same frames: the model made
    the scene kind instead of quiet. 1:05:11 "A man helps another person who is lying on
    the floor." (PG: "A man attacks another with a hammer in a room."); 0:59:07 "A man
    points his finger at someone." (a handgun); 1:01:49 "Two people are in a room." (one
    attacks the other with a rod); 1:33:41 "Someone is holding a small animal in a car." (a
    hand gripping clothing). The user's rule lets a G line say less "if the plot is still
    maintained"; a rescue where there was an attack is another plot. A rewrite in code can
    be read and tested, and a G edition made after a PG one of the same film asks the model
    nothing again (answer_key)."""
    if grade(tier) == LITERAL:
        ask = (" In one plain sentence of at most %d words, tell the viewer what happens in "
               "these frames: who does what to whom. If someone is attacked, hurt or killed "
               "in them, say exactly how and with what." % most)
    else:
        ask = (" In one plain sentence of at most %d words, tell the viewer what happens in "
               "these frames: who does what to whom. If someone is attacked or hurt in them, "
               "say who attacks or hurts whom and with what, but not where on the body or "
               "how badly, and never mention blood." % most)
    how = (" State only what these frames show, as a parents' guide would, and never guess at "
           "what they do not show. If nobody is being hurt in them, say what the people are "
           "doing. Do not describe bodies, clothing, wounds, lighting or camera work.")
    return shown + because + ask + how


# THE MODEL WRITES HEADLINES WHEN IT IS SHORT OF WORDS. MEASURED 2026-12-28: 56 of the 459
# lines two editions show open without an article ("Man approaches woman in hallway.", "Man
# talks on phone while holding axe."), most in short spans, where it is asked for few words
# and saves them on "a" and "the". With this sentence at the end of the question Drive's 130
# spans at PG gave no such line (12 before) and no bare noun inside one (7 before), at 8.3
# words a line for 7.9 and one line more that could not be read in its time. Tried on this
# Mac with the real model, the same frames both ways; what it SAYS of a scene was no better
# or worse.
FULL_SENTENCE = " Write a complete sentence with its articles (a, the), never a headline."


def _asked_about(reasons):
    """PURE. The reasons a question names: at most two, and never the words for a scene
    VidAngel marks without a name (they give the model nothing to look for, and "it contains
    a scene VidAngel marks" invites a guess). Each is named once, as ASKED_AS has it."""
    out = []
    for r in reasons or []:
        r = ASKED_AS.get(r, r)
        if r and r != captions.UNNAMED_WORDS and r not in out:
            out.append(r)
    return out[:2]


def question(reasons, frames=1, tier=None, words=None, gentle=False):
    """PURE. What the model is asked about one span. `words` is how many its time on screen
    can be read in (words_for); MAX_WORDS when it is not said.

    EVERY EDITION'S FIRST QUESTION IS THE PLAIN ONE, G's too (2026-12-28). `gentle` is G's
    second question ("say it in words fit for a young child ... say only that they kiss or
    are together"; user-dictated 2026-12-27: "don't say they had sex, say they kissed, lying
    is okay or revising the statement if the plot is still maintained"), asked ONLY of a
    span whose plain answer a G edition cannot show (wants_gentle). Until that day it was
    G's only question for every scene that is not filed as violence. MEASURED on Drive at
    G, 1:05:11: a hammer attack in a dressing room is filed under Nudity, was asked gently,
    and read "A man helps another person who is lying on the floor." (plain: "A man attacks
    another with a hammer in a room.", which soften() makes "A man hurts another in a
    room."). The model asked to be gentle makes a scene kind; the code asked to be gentle
    says less of the same scene. A violent span has no gentle question at all
    (_violence_question), and no other tier has one."""
    shown = ("These are %d frames, in order, from a few seconds of one scene of a film." % frames
             if frames > 1 else "This is a frame from a scene of a film.")
    why = _asked_about(reasons)
    because = (" The viewer has chosen not to see this scene because it contains %s."
               % " and ".join(why) if why else " The viewer has chosen not to see this scene.")
    most = max(MIN_WORDS, min(MAX_WORDS, int(words or MAX_WORDS)))
    if violent(why):
        return _violence_question(shown, because, most, tier) + FULL_SENTENCE
    ask = (" In one plain sentence of at most %d words, tell the viewer what happens in the "
           "scene so that they can follow the plot: who does what." % most)
    if gentle and soft(tier):
        how = (" This is the G-rated version of the film, so say it in words fit for a young "
               "child. If people have sex or are undressed, say only that they kiss or are "
               "together. If someone is hurt, say so without mentioning blood or wounds. If "
               "someone takes a drug or drinks, say only what else they do or how they feel. "
               "Never mention sex, nudity, blood, drugs or alcohol. Do not describe bodies, "
               "clothing, lighting or camera work.")
    else:
        how = (" Say it literally and briefly, as a parents' guide would. Do not describe "
               "bodies, clothing, wounds, lighting or camera work.")
    return shown + because + ask + how + FULL_SENTENCE


# --- what may reach a frame ------------------------------------------------------------------

# How a model opens when it describes the medium instead of the scene.
_MEDIUM = re.compile(
    r"^(?:in|from)?\s*(?:this|the|these)\s+(?:image|picture|photo|frame|scene|movie scene|"
    r"film scene|video|images|frames|sequence(?:\s+of\s+frames)?)\s*"
    r"(?:shows?|depicts?|features?|is of|is|captures?|displays?|portrays?)?\s*(?:that\s+)?,?\s*",
    re.IGNORECASE)
_STAGE = re.compile(
    r"^(?:a|the)\s+(?:movie|film)\s+scene\s+(?:featuring|showing|where|in which|of|with)\s+",
    re.IGNORECASE)
_FILLER = re.compile(r"^(?:there\s+(?:is|are)|we\s+(?:can\s+)?see|you\s+can\s+see)\s+",
                     re.IGNORECASE)
_ASSISTANT = re.compile(r"^\s*(?:assistant|answer)\s*:\s*", re.IGNORECASE)
# Told not to describe camera work, the model still says where the camera is (MEASURED
# 2026-12-27 on Drive: "A man stands with arms crossed, looking off-camera."). A viewer of a
# black screen has no camera; the line says where the man looks.
# Nor has that viewer any frames. The question says "these frames" and the model says it back.
_IN_FRAMES = re.compile(r",?\s+in\s+(?:these\s+(?:frames|images|pictures)|this\s+(?:frame|image))\b",
                        re.IGNORECASE)
_OFF_CAMERA = re.compile(r"\boff[- ]?(?:camera|screen)\b", re.IGNORECASE)
# "Away" is where somebody LOOKS. Anybody else who is out of the picture is simply there:
# MEASURED 2026-12-28 reading Drive's lines, "A man points a gun at someone away."
_LOOKS_OFF = re.compile(r"\b(look(?:s|ing)?|glanc(?:es|ing)|gaz(?:es|ing)|star(?:es|ing)|"
                        r"turn(?:s|ing)?|fac(?:es|ing))\s+off[- ]?(?:camera|screen)\b",
                        re.IGNORECASE)
# "The viewer" is the camera by another name (MEASURED 2026-12-28 on Drive: "looking toward
# the viewer" three times, each thrown out as the question handed back).
_AT_CAMERA = re.compile(r"\b(?:toward|towards|at|into|to)\s+the\s+(?:camera|viewer)\b",
                        re.IGNORECASE)
_BACK_TO_CAMERA = re.compile(r",?\s+(?:with|and|keeping)\s+(?:his|her|their)\s+backs?\s+(?:is\s+|are\s+|turned\s+)*(?:to|toward|towards|facing)\s+the\s+(?:camera|viewer)\b", re.I)
# FROM READING BOTH FILMS' LINES IN FILM ORDER (2026-12-28). Nobody in a film is "a character"
# ("The character stands before a closed door."), and a cut is not something that happens
# ("A man holds a weapon, then the scene cuts to a doorway.").
_CHARACTER = (
    (re.compile(r"\b(a|one|the|another|each) female (?:character|individual)\b", re.I), r"\1 woman"),
    (re.compile(r"\b(a|one|the|another|each) male (?:character|individual)\b", re.I), r"\1 man"),
    (re.compile(r"^the (?:character|individual)\b(?!')", re.I), "a person"),
    (re.compile(r"^an individual\b", re.I), "a person"),
    (re.compile(r"\b(a|one|the|another|each|other) (?:character|individual)\b", re.I), r"\1 person"),
    (re.compile(r"\ban individual\b", re.I), "a person"),
    (re.compile(r"\b(two|three|four|several|some|the|other|many) (?:characters|individuals)\b", re.I),
     r"\1 people"),
)
_SCENE_CUTS = re.compile(
    r"[,;]?\s+(?:and\s+|then\s+|before\s+|as\s+|while\s+)*the\s+(?:scene|shot|camera|view|image|"
    r"picture)\s+(?:then\s+)?(?:cuts|shifts|changes|switches|moves|transitions|pans|zooms|fades|"
    r"tilts|focuses)\b.*$", re.I)
# "A man talks on a phone while another man talks on a phone." (Pulp Fiction, 2:01:12.)
_BOTH = re.compile(r"^(?:a|one)\s+(man|woman|person)\s+(\w+s)\b(.*?),?\s+(?:while|as)\s+another"
                   r"(?:\s+\1)?\s+\2\b\3$", re.I)
_SEVERAL = {"man": "men", "woman": "women", "person": "people"}
# "A man kisses a woman in a close, intimate moment.": a mood, and nothing that happens.
_MOMENT = re.compile(r",?\s+in\s+an?\s+(?:\w+,?\s+(?:and\s+)?){1,3}moment\b", re.I)
# How somebody lies, in a scene filtered for a body, below PG-13.
_LYING = re.compile(r"\s+(?:who\s+(?:is\s+)?(?:lies|lying)\s+|(?:lying\s+)?)on\s+(?:his|her|their)\s+"
                    r"(?:back|stomach|knees|side)s?\b", re.I)


def _plural_verb(verb):
    """A verb as two people do it: "talks" is "talk", "watches" is "watch"."""
    v = verb.lower()
    if v in ("is", "has", "does", "goes"):
        return {"is": "are", "has": "have", "does": "do", "goes": "go"}[v]
    if v.endswith("ies") and len(v) > 4:
        return v[:-3] + "y"
    return v[:-2] if re.search(r"(?:sh|ch|x|ss|zz)es$", v) else v[:-1]


def _both(m):
    return "Two %s each %s%s" % (_SEVERAL[m.group(1).lower()], _plural_verb(m.group(2)),
                                 m.group(3))


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[a-z']+")

# SMUT: a body or an act put as something to look at. "Two characters have sex" and "a naked man
# runs down a corridor" state what happened and are NOT here; these words describe it.
SMUT_WORDS = frozenset((
    "breast", "breasts", "nipple", "nipples", "cleavage", "buttocks", "butt", "genitals",
    "genitalia", "penis", "vagina", "crotch", "groin", "lingerie", "underwear", "bra", "panties",
    "thong", "bikini", "topless", "bottomless", "erotic", "erotically", "seductive",
    "seductively", "sensual", "sensually", "sultry", "aroused", "arousing", "orgasm",
    "masturbating", "masturbates", "striptease", "porn", "pornographic", "caressing", "caresses",
    "fondling", "fondles", "groping", "gropes", "straddling", "straddles", "thrusting", "thrusts",
    "moaning", "moans", "writhing", "revealing", "skimpy", "scantily", "provocative",
    "provocatively", "suggestive", "suggestively", "sexy", "curvy", "voluptuous", "busty",
))

# LURID: an injury dwelt on. "A man is shot", "a wounded man", "blood on his face" state what
# happened and are NOT here; these words are the picture the viewer chose not to see.
LURID_WORDS = frozenset((
    "gore", "gory", "gruesome", "grisly", "guts", "entrails", "intestines", "brains", "flesh",
    "severed", "decapitated", "beheaded", "dismembered", "mutilated", "mangled", "disfigured",
    "carcass", "gash", "gashes", "gaping", "impaled", "disemboweled", "gutted", "splatter",
    "splatters", "splattered", "splattering", "spurting", "spurts", "gushing", "gushes", "oozing",
    "oozes", "vomit", "vomiting", "vomits", "urinating", "urine", "feces", "excrement",
))
# Lurid only beside blood: a street is rain-soaked and a tap drips.
LURID_PHRASES = ("blood-soaked", "soaked in blood", "soaked with blood", "drenched in blood",
                 "pool of blood", "pools of blood", "dripping with blood", "dripping blood",
                 "blood drips", "blood dripping", "blood pours", "blood pouring",
                 "blood sprays", "blood spraying", "blood everywhere")

# A child is never described in a scene filtered for a body, nor in any sentence that carries
# one of the plain words below.
CHILD_WORDS = frozenset(("child", "children", "kid", "kids", "boy", "boys", "girl", "girls",
                         "baby", "babies", "toddler", "teen", "teens", "teenager", "teenagers",
                         "infant", "minor", "schoolgirl", "schoolboy",
                         # 2026-12-29: "three teenage couples" stood in no list
                         "teenage", "teenaged", "underage", "minors", "infants", "toddlers", "preteen", "preteens",
                         "adolescent", "adolescents", "schoolgirls", "schoolboys", "schoolchildren", "youngster",
                         "youngsters", "newborn", "newborns", "tween", "tweens"))
# Young too, or may be, where a body is what the scene is about. In doubt nothing is said.
YOUNG_TOO = frozenset(("son", "sons", "daughter", "daughters", "student", "students", "pupil", "pupils", "youth", "youths",
                       "prom", "cheerleader", "cheerleaders", "stepson", "stepdaughter", "stepdaughters"))
_SON_OF = re.compile(r"\bsons? of (?:an? )?\S+", re.I)       # that names nobody's child
_YEARS_OLD = re.compile(r"\b(?:[1-9]|1[0-7]|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven)teen)"
                        r"[- ]years?[- ]old\b|\b(?:high|middle|grade|elementary)[- ]school(?:er|ers)?\b", re.I)
PLAIN_BODY_WORDS = frozenset((
    "naked", "nude", "nudity", "undressed", "unclothed", "undressing", "undresses", "shirtless",
    "sex", "sexual", "sexually", "intercourse", "intimate", "intimately", "kiss", "kisses",
    "kissing", "bed", "rape", "raped", "rapes", "raping", "molesting", "molested", "stripper",
    "strippers", "stripping", "prostitute", "prostitutes",
))

# HOW SOMEBODY IS DRESSED WHILE THEY SIT OR STAND THERE IS NOT WHAT HAPPENS, and the reason above says
# it already ("Nudity"): "A woman sits nude in a costume shop." is "A woman sits in a costume shop."
# Somebody naked who DOES something is what happened ("A naked man runs down a hotel corridor") and
# stays (user-dictated 2026-12-27: a line is literal, or says what the plot needs).
_UNDRESSED = re.compile(r"\b(sits?|stands?|lies?|lays?|poses?|sitting|standing|lying|posing) (?:(?:fully|partially|"
                        r"half)[- ])?(?:nude|naked|topless|undressed|unclothed|shirtless)\b", re.I)
_BARE_CHEST = re.compile(r"\b(?:shirtless|bare-chested) (?=[a-z])", re.I)
# On the word list, and said all the same at PG-13, whose own word for it this is. "make love" at PG,
# "kiss" at G.
SAID_AT_PG13 = frozenset(("sex",))
# WHAT AN EDITION MUTES AND HOW PLAINLY IT TELLS ARE TWO SETTINGS (2026-12-29: plan.setting, plan.wording). `tier` is, in
# here and in told.py, the level whose WORDING counts. What is muted is asked of `banned`: any truth for a word the list
# knows, and MUTED for one THIS EDITION mutes. Exact wording says "sex" only where nobody mutes it, else PG's line.
MUTED = "muted"
_HAS_SEX = re.compile(r"\b(have|has|having|had) sex\b", re.I)
_MAKES_LOVE = {"have": "make love", "has": "makes love", "having": "making love", "had": "made love"}
# The kinds of words a level mutes where no setting was moved, by plan.setting's keys.
WORDS_MUTED = {"G": ("strong", "mild", "god", "childish"), "PG": ("strong", "god"), "PG-13": ()}


def words_muted(tier, mutes=None):
    """PURE. The kinds of words an edition mutes ANY of: `mutes`, a list of plan.setting's keys (one row switched by hand
    is enough), or the level's own where there is none. A level nobody knows mutes what PG does (lexicon.flagged)."""
    if isinstance(mutes, (list, tuple, set, frozenset)):
        return frozenset(k for k in mutes if isinstance(k, str))
    return frozenset(WORDS_MUTED.get((tier or "").strip().upper(), WORDS_MUTED["PG"]))


def banned_by(lx, tier, mutes=None):
    """`banned` for one edition. `tier` is its LEVEL here, not its wording, and `mutes` is words_muted's."""
    strong = "strong" in words_muted(tier, mutes)

    def banned(word):
        hit = lx.match(word)
        return bool(hit) and (MUTED if strong and hit[2] in SAID_AT_PG13 else True)
    return banned


def reason_level(tier, banned=None):
    """PURE. The level a black screen's reason is worded at (captions.lines_for's `tier`): the wording's, but PG's
    ("a love scene") where the wording is exact and this edition mutes the word."""
    return "PG" if grade(tier) == LITERAL and banned and banned("sexual") == MUTED else tier

# Answers that describe nothing.
EMPTY_ANSWERS = ("a movie scene", "a film scene", "a scene from a movie", "a scene from a film",
                 "a black screen", "a dark screen", "a blank screen", "i'm sorry", "i am sorry",
                 "as an ai")
# Only of the model itself or of the picture (2026-12-29): "A man is unable to breathe." and "he says that he feels
# nothing" were taken for an answer that has none.
_NO_ANSWER = re.compile(
    r"^(?:nothing|unclear|not clear|cannot|can't|unable to|(?:there is|there's|i see) nothing)\b|"
    r"\b(?:i|it|we|(?:the|this|these) (?:image|images|scene|frame|frames|picture|pictures|photo|video|footage|action|content|context))"
    r"(?: \w+){0,2} (?:nothing|unclear|not clear|cannot|can't|unable to)\b|\bcannot be (?:seen|determined|identified|made out)\b", re.I)
# The question handed back. "Filter" alone is what a coffee runs through.
_ASKS_BACK = re.compile(r"\bthe viewer\b|\bparents' guide\b|\bparental\b|\b(?:the|a|this|content) filter\b(?! (?:paper|coffee))|"
                        r"\b(?:is|are|was|were|been|being) filtered\b|\bfiltered (?:for|because|out|content|scene)\b", re.I)

# Words a sentence cannot end on. A line cut for length ends at a clause when it can, and
# otherwise sheds these: "...looking at another man who is." is not a sentence.
DANGLING = frozenset((
    "a", "an", "the", "and", "or", "but", "who", "whom", "whose", "which", "that", "is", "are",
    "was", "were", "be", "being", "been", "has", "have", "with", "without", "of", "in", "on",
    "at", "to", "from", "by", "for", "as", "while", "when", "where", "his", "her", "their",
    "its", "another", "other", "into", "onto", "near", "toward", "towards", "over", "under",
    "then", "this", "these", "some", "very", "large", "small", "two", "three",
    "after", "before", "during", "about", "against", "around", "behind", "between", "through",
    "until", "because", "if", "so", "than", "not", "he", "she", "they", "it", "him", "them",
    "also", "just", "still", "up", "down", "out", "off", "one", "each", "both", "like",
    "across", "along", "beside", "inside", "outside", "upon", "within", "what", "how", "why",
    "there", "here", "can", "will", "would", "could", "should", "does", "do", "did", "had",
    "may", "might", "must", "seems", "appears", "appearing", "looking", "holding", "causing",
    "leading", "saying", "asking", "telling", "making", "past",
))

# Words that only ever come before the thing they point at. A line that ends on one has lost
# the thing, and the word before it was about that thing: "A man in the driver's seat holds
# an" is no better as "...holds." (MEASURED 2026-12-28 on Pulp Fiction's first edition).
DETERMINERS = frozenset(("a", "an", "the", "his", "her", "their", "its", "another", "some",
                         "this", "these"))

# Words that open a clause with a subject of its own. A line cut inside one keeps the clause
# only when the cut left its verb: its subject alone is no sentence (the same edition: "Two
# men are restrained and gagged while a police officer.", "...speaks while another man.",
# six of its 366 lines).
CLAUSE_STARTS = frozenset(("while", "as", "when", "where", "because", "until", "who", "whom",
                           "whose", "which", "that", "although", "though", "since", "if",
                           "unless", "whereas", "then", "but"))
# What a word ending in "s" is NOT a verb after: "a glass", "his glasses", "in suits".
_NAMES_FOLLOW = frozenset(("a", "an", "the", "his", "her", "their", "its", "some", "this",
                           "these", "two", "three", "four", "several", "many"))
# After these the clause's doing word comes first: "then turns", "who is lying".
_DOING_FIRST = frozenset(("then", "but", "who", "which", "that"))
# A clause that opens on one of these is about more than one, and its verb has no "s".
_MANY = frozenset(("two", "three", "four", "several", "both", "others", "they", "people",
                   "men", "women"))


# Words a phrase begins with: a line cut inside "in a parking garage" loses the whole phrase.
PHRASE_STARTS = frozenset((
    "in", "on", "at", "with", "while", "as", "then", "and", "by", "near", "beside", "from",
    "into", "onto", "after", "before", "behind", "under", "over", "through", "toward",
    "towards", "against", "next", "to", "of", "for", "inside", "outside", "during", "until",
    "when", "where", "who", "which", "that", "but", "or", "around", "across", "along",
    "beneath", "between", "among", "without", "within", "upon", "because", "causing",
    "leaving", "holding", "using", "past", "above", "below",
))


def _open_clause(words):
    """PURE. (k, first): where the last clause of `words` begins and where its own words do
    (after the CLAUSE_STARTS word that opens it; a clause after a semicolon has none). (0, 0)
    when the line is one clause, and for a clause that opens the line: there would be
    nothing left to keep."""
    for k in range(len(words) - 1, 0, -1):
        if words[k - 1].endswith(";"):
            return k, k
        if words[k].lower().strip(",;:'\"") in CLAUSE_STARTS:
            return k, k + 1
    return 0, 0


def _says_something(clause, opener=""):
    """PURE. Whether these words, a clause without the word that opened it (`opener`), got
    as far as what its subject does. Nothing here knows a verb from a name, so it goes by
    what the model writes (MEASURED 2026-12-28 on its 497 answers for two films): "while
    standing"; "another man sits", "one sips", a word ending in "s" that follows the one it
    is about; "another is slumped"; and, about more than one, "others react", "two people
    embrace". "a police officer", "another man", "two men in suits" say nothing yet.
    After "then", "who" and their like the doing word comes first ("then turns", "who is
    lying") unless the clause brings a subject of its own ("then a man")."""
    ws = [w.lower().strip(",;:'\"") for w in clause]
    if not ws:
        return False
    if len(ws[0]) > 4 and ws[0].endswith(("ing", "ed")) and not (
            len(ws) > 1 and ws[1] in _PEOPLE):          # "as masked figure" is who
        return True
    if opener in _DOING_FIRST and ws[0] not in _OWN_SUBJECT and ws[0] not in _NAMES_FOLLOW:
        return True
    for i in range(1, len(ws)):
        if ws[i] in ("is", "are") and i + 1 < len(ws):
            return True
    if ws[0] in _MANY:
        last = ws[-1]
        # ("as two people in a car": the last word is a thing's name, 2026-12-28)
        return (len(ws) >= (2 if ws[0] in ("others", "they", "both") else 3)
                and not last.endswith("s") and last not in _MANY
                and last not in PHRASE_STARTS
                and ws[-2] not in _NAMES_FOLLOW and ws[-2] not in _WHERE)
    for i in range(1, len(ws)):
        w = ws[i]
        if (len(w) > 2 and w.endswith("s") and not w.endswith(("ss", "us")) and "'" not in w
                and ws[i - 1] not in _NAMES_FOLLOW and ws[i - 1] not in PHRASE_STARTS):
            return True
    return False


# Words that say where, or with what, and never what somebody does.
_WHERE = frozenset((
    "with", "in", "on", "at", "near", "by", "beside", "behind", "under", "over", "from", "of",
    "inside", "outside", "next", "to", "around", "across", "along", "against", "between",
    "among", "without", "within", "upon", "beneath", "toward", "towards", "through", "into",
    "onto", "past", "above", "below"))


def _only_where(clause, reach=0):
    """PURE. These words, a clause without the word that opened it, name somebody and only
    where they are or what they have: "woman with blood on her", "another man in a suit".
    Never True for a clause about more than one (its doing word has no "s" to know it by:
    "men with guns wait") or one with a word that can be the doing word.
    With `reach` (a line that was cut, shorten) the name may be two words long, and a
    clause about more than one is "only where" when every word after the name follows a
    word like "in" or "a": "Men in a vehicle", never "men with guns wait"."""
    ws = [w.lower().strip(",;:'\"") for w in clause]
    if not ws:
        return False
    if ws[0] in _MANY:
        if not reach:
            return False
        # "Men in a vehicle", "Two men in a yard"; never "People are in an elevator" or
        # "Women react with shock", which say something.
        i = 1 if len(ws) > 1 and ws[1] in _WHERE else (
            2 if len(ws) > 2 and ws[1] in _SEEN and ws[2] in _WHERE else 0)
        return bool(i) and all(ws[j] in _WHERE or ws[j] in _NAMES_FOLLOW
                               or ws[j - 1] in _WHERE or ws[j - 1] in _NAMES_FOLLOW
                               for j in range(i, len(ws)))
    i = 2 if (ws[0] in _NAMES_FOLLOW or ws[0] in _OWN_SUBJECT) else 1
    if reach and ws[0] in ("someone", "somebody", "he", "she"):
        i = 1                   # a name by itself: "Someone is hurt on the floor" has a verb
    for _ in range(reach):
        # a name of two words: "A police officer in a car", "A masked man with a gun"
        if i < len(ws) and ws[i] not in _WHERE and not (
                len(ws[i]) > 2 and ws[i].endswith("s") and not ws[i].endswith(("ss", "us"))):
            i += 1
    if i >= len(ws) or ws[i] not in _WHERE:
        return False
    for j in range(i, len(ws)):
        w = ws[j]
        if w in _WHERE or w in _NAMES_FOLLOW:
            continue
        if w in ("is", "are", "and", "then") or (
                len(w) > 4 and w.endswith(("ing", "ed"))
                and not (reach and ws[j - 1] in _NAMES_FOLLOW)):     # "with a bruised face"
            return False
        if (len(w) > 2 and w.endswith("s") and not w.endswith(("ss", "us")) and "'" not in w
                and ws[j - 1] not in _NAMES_FOLLOW and ws[j - 1] not in _WHERE):
            return False        # "a man with a gun watches"
    return True


def whole_clauses(line):
    """PURE. `line` without a last clause that never says what its subject does. The model
    writes one when it runs out of the words it was allowed (MEASURED 2026-12-28, Pulp
    Fiction at PG-13: "Man looks shocked as woman with blood on her."): a full stop and all,
    so the cut's own check (shorten) never sees it. Only a clause both tests call empty goes:
    _says_something alone would take "while women wait"."""
    words = line.rstrip(" .,;:-").split(" ")
    k, first = _open_clause(words)
    if not k:
        return line
    opener = words[k].lower().strip(",;:'\"") if first > k else ""
    tail = words[first:]
    if _says_something(tail, opener) or not _only_where(tail):
        return line
    return " ".join(words[:k]).rstrip(" ,;:-")


# WHERE A CUT MAY STOP (2026-12-28, from reading all 334 lines of Pulp Fiction's G edition and
# then the last word of every cut line of two films, 896 of them). Until then a cut that fell
# inside a phrase looked back three words for a word a phrase begins with, and kept whatever
# it had when it found none: "sits quietly in a dimly lit.", "holds a bloody.", "A police
# officer comforts.", "A man looks up, seemingly.", "A man in the driver's seat.".
# Words a thing's name can open on. A doing word right before one held the thing.
_STARTS_A_THING = DETERMINERS | frozenset(("each",))
# After a comma these open a new phrase, so the comma before them is a place to stop. Any
# other word there is the rest of a list ("dark, snowy terrain") or what somebody does after
# an aside about them ("Two men, one in a robe, stand outside").
_OPENS_AFTER_COMMA = PHRASE_STARTS | DETERMINERS | frozenset((
    "one", "he", "she", "they", "someone", "somebody", "two", "three", "both", "others",
    "each", "it", "there"))
# Said after a doing word and its thing, of how or where to: the phrase before one is whole.
_HOW = frozenset(("together", "nearby", "ahead", "aside", "forward", "there", "here", "again",
                  "apart", "alone", "still", "too", "overhead", "upstairs", "downstairs",
                  "indoors", "outdoors", "open", "closed", "shut"))
# These go with the doing word before them ("picks up a gun", "looks up").
_PARTICLES = frozenset(("up", "down", "out", "off", "away", "back"))
# After one of these a word in -ed or -ing is how somebody is, not what they are seen doing:
# "looks surprised", "sits slumped", "lies injured".
_LINKING = frozenset((
    "look", "looks", "looking", "appear", "appears", "appearing", "seem", "seems", "seeming",
    "lie", "lies", "lying", "sit", "sits", "sitting", "stand", "stands", "standing", "remain",
    "remains", "remaining", "feel", "feels", "feeling", "stay", "stays", "staying", "become",
    "becomes", "get", "gets", "getting", "kneel", "kneels", "kneeling", "walk", "walks",
    "walking", "run", "runs", "running", "wait", "waits", "waiting"))
# Somebody: "a person lying", "another man seated".
_SEEN = frozenset(("man", "woman", "person", "men", "women", "people", "figure", "officer",
                   "driver", "guard", "character", "individual", "someone", "somebody",
                   "boy", "girl", "child", "body", "victim", "waitress", "waiter", "nurse",
                   "doctor", "sheriff", "soldier", "clerk", "bartender", "passenger",
                   "patient", "prisoner", "stranger", "gunman", "attacker", "intruder",
                   "cashier", "customer", "couple", "crowd", "group", "lady", "others"))
# A name that is whole in one word: nothing cut after it was part of it.
_WHOLE_NAMES = _SEEN | frozenset(("something", "nothing", "anything", "anyone", "everyone",
                                  "everything", "him", "her", "them"))
# Where somebody looks is what such a line says: cut before it, the word says nothing
# ("A character is injured and looks.", "A man with injuries looks.").
# ("lie", "lies", "lying" the same: cut before "down" or "together" they read as telling
# lies: "A man helps another man who is lying.", "A man and woman lie.")
_LOOKS = frozenset(("look", "looks", "looking", "stare", "stares", "staring", "gaze", "gazes",
                    "gazing", "glance", "glances", "glancing", "lie", "lies", "lying"))
# Doing words that are nothing without the "up" or "off" cut from them and its thing:
# "A woman in a red coat picks." ("drives | down a street" and "walks | up the stairs" are
# whole without theirs.)
_PHRASAL = frozenset(w + e for w in (
    "pick", "put", "take", "pull", "lift", "set", "lay", "throw", "knock", "tie", "beat",
    "hang", "hand", "give", "bring", "wipe", "clean", "lock", "roll", "zip", "wrap", "pack",
    "tear", "rip", "kick", "hold", "turn", "switch", "push", "cut", "blow")
    for e in ("", "s"))
# Doing words that say nothing without who or what: "A man in a suit confronts.", "A police
# officer restrains." (cut before "two others", which no "a" or "the" announces). Never a
# word that names the violence: "A man with a hammer threatens" is why the screen is black.
# ("Two people embrace", "Two men meet" are whole: of those only what ONE does to another.)
_NEEDS_SOMEBODY = frozenset(w + e for w in (
    "confront", "restrain", "comfort", "treat", "grip", "examine", "hold", "use", "take",
    "put", "make", "show", "give", "wear", "raise", "force", "help", "knock")
    for e in ("", "s")) | frozenset((
        "faces", "touches", "carries", "carry", "kisses", "hugs", "embraces", "meets",
        "greets", "joins", "follows", "leads"))
_GOES_OVER = frozenset(("bends", "bend", "bending", "falls", "fall", "falling", "rolls",
                        "roll", "rolling", "doubles", "double", "doubling", "tips", "topples"))
# "a hurt hand", "the injured man": how a thing is, not something done in this clause.
_HURT_AS_HOW = re.compile(r"\b(?:a|an|the|his|her|their|another)\s+"
                          r"(?:hurt|injured|wounded|harmed)\s+(?=[a-z])", re.I)


def _bare(w):
    return w.lower().strip(",;:'\"")


def _stopped(w):
    """PURE. The word carries the comma (or semicolon) its phrase ended on."""
    return w.endswith((",", ";"))


def _does(w):
    """PURE. `w` (bare) has the shape of what one person does: "sits", "holds"."""
    return len(w) > 2 and w.endswith("s") and not w.endswith(("ss", "us")) and "'" not in w


def _names_act(text):
    """PURE. `text` says something is done to somebody, and not only how a thing is."""
    return bool(_ACT.search(_HURT_AS_HOW.sub(" ", text)))


def _seen_doing(words, nxt, after):
    """PURE. `nxt`, the first word cut away, opens what the last thing kept is seen doing:
    "a syringe | filled with", "a waitress | carrying a tray", "a crow | perched above".
    Known by the word AFTER it: one a phrase or a thing starts with. So never "a dark |
    parking garage" or "two | masked men", and never "with his arms | crossed over" (the
    arms are how he stands; without the word they are nothing)."""
    if len(nxt) <= 4 or not nxt.endswith(("ing", "ed")):
        return False
    then = _bare(after[0]) if after else ""
    if not then:
        return nxt.endswith("ed")       # a last word in -ing is as often a thing: "setting"
    if not (then in PHRASE_STARTS or then in _STARTS_A_THING
            or then in _PARTICLES or then in _HOW):
        return False
    last = _bare(words[-1])
    if last in DANGLING or last in PHRASE_STARTS or last in _LINKING or _does(last):
        return False
    return "with" not in [_bare(w) for w in words[-3:]]


def _who_only(words):
    """PURE. Two people and nothing else: "A man and a woman", "A man and woman"."""
    ws = [_bare(w) for w in words]
    if "and" not in ws:
        return False
    i = ws.index("and")
    rest = ws[i + 1:]
    if rest and rest[0] in _NAMES_FOLLOW:
        rest = rest[1:]
    return (i <= 3 and len(rest) <= 1
            and not any(_does(w) or w in ("is", "are") for w in ws[1:i]))


def _open_aside(words, whole):
    """PURE. The kept `words` open on somebody and an aside about them ("Two men, one in a
    robe and one in a tuxedo", "another, with a hurt hand") and stop before what they do,
    which `whole` (the same words uncut, commas and all) says after the aside's closing
    comma. "A man sits, thinking" is no aside: the comma follows what he does."""
    first = None
    for i in range(min(3, len(words), len(whole))):
        if _stopped(whole[i]):
            first = i
            break
    if first is None or _does(_bare(whole[first])):
        return False
    if first == 2 and _bare(whole[0]) not in ("a", "an", "the"):
        return False            # "Two men stand, one gesturing": the comma follows a doing word
    for j in range(first + 1, len(whole)):
        if _stopped(whole[j]):
            return len(words) <= j + 1
    return False


def shorten(line, limit=MAX_CHARS, cut_off=False):
    """PURE. `line` in at most `limit` characters, ending where a sentence can end, or ""
    when nothing that fits is one. `cut_off` says the model ran out of room before its full
    stop, so the end is not to be trusted even when the line is short enough."""
    line = line.rstrip(" .,;:-")
    if len(line) <= limit and not cut_off:
        return line
    cut = line if len(line) <= limit else line[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    whole = line.split(" ")
    words = whole[:len(cut.split(" "))]         # the line's own words, their commas kept
    clipped = len(words) < len(whole)
    comma = cut.rfind(",")
    if comma >= limit * 0.5 and len(line) > limit:
        upto = len(cut[:comma].split(" "))
        tail = [_bare(w) for w in whole[upto:upto + 2]]
        if (len(words) > upto and len(tail) == 2 and len(tail[0]) > 4
                and tail[0].endswith("ing") and tail[1] in ("and", "or", "then", "while", "as")):
            # "They sit together, talking | and sharing snacks": the word after the comma
            # is whole, and the line goes on from it.
            words = whole[:upto + 1]
        else:
            words = whole[:upto]                            # a comma is a place to stop

    def without_last_phrase(ws):
        # The phrase the cut fell in began at the nearest of: a word phrases begin with;
        # the word after a comma; the word a thing's name opens on, which is left for trim()
        # to take with the word that held it.
        # A thing named before a doing word is whole ("a hammer threatens"): only a name
        # the cut can still be inside counts.
        # ("a woman stand | facing", "TV; man wakes up | startled": the same.)
        done = False
        for k in range(len(ws) - 1, max(0, len(ws) - 4), -1):
            w = _bare(ws[k])
            if w in PHRASE_STARTS:
                return ws[:k], w == "of"
            if not done and _stopped(ws[k - 1]):
                return ws[:k], False
            if not done and w in _STARTS_A_THING:
                return ws[:k + 1], False
            done = done or _does(w) or w in _WHOLE_NAMES
        return ws, False

    def held(ws, whole_word=False):
        """The last word held a thing that was cut away ("comforts | a person"). With
        `whole_word` the cut fell right after it and nothing of the thing is left: then a
        word that names the violence is cut as it always was, by its phrase ("A man with a
        hammer threatens" says what the screen is black for; "opens a door and hits" goes
        back to the door, and fitted() puts the blow first)."""
        last = _bare(ws[-1])
        if len(ws) < 2 or _stopped(ws[-1]) or last in DANGLING or last in PHRASE_STARTS:
            return ws
        if whole_word and (_ACT_DOES.fullmatch(last) or last in ("threatens", "threatening")):
            return without_last_phrase(ws)[0]
        return ws[:-1]

    def got_up(ws):
        # "A man gets up | while", "lies down | on a bed": "up" is a word no line ends on
        # ("picks up | a gun", "drives down | a wet street"), except after what somebody
        # does, when the line goes on to something else.
        if len(ws) < 3 or _bare(ws[-1]) not in ("up", "down", "away", "back"):
            return False
        b = _bare(ws[-2])
        nxt = _bare(whole[len(ws)]) if len(ws) < len(whole) else ""
        return (_does(b) or b in _LINKING) and (
            not nxt or nxt in PHRASE_STARTS or nxt.endswith(("ed", "ly", "ing")))

    def trim(ws):
        ws = list(ws)
        while len(ws) > 1 and not _stopped(ws[-1]) and not _ends_on_who(ws) \
                and not got_up(ws) and (
                _bare(ws[-1]) in DANGLING
                or (len(line) > limit and _bare(ws[-1]) in PHRASE_STARTS)):
            gone = _bare(ws.pop())
            if gone in _STARTS_A_THING:
                ws = held(ws)       # the word that held the thing: "holds an", "open the"
            elif gone in _PARTICLES and len(ws) > 1 and _bare(ws[-1]) in _PHRASAL:
                ws = held(ws)       # "picks up | a hammer": nothing is picked
            elif gone == "of" and len(ws) > 2:
                ws, _ = without_last_phrase(ws[:-1])        # "in front | of a"
        return ws

    if len(line) > limit and len(words) < len(whole):
        nxt, of = _bare(whole[len(words)]), False
        if _stopped(words[-1]):
            before = _bare(words[-2]) if len(words) > 1 else ""
            then = _bare(whole[len(words) + 1]) if len(words) + 1 < len(whole) else ""
            if (before in PHRASE_STARTS or before in _STARTS_A_THING) and not (
                    nxt in _OPENS_AFTER_COMMA or _does(nxt)
                    or nxt.endswith(("ing", "ed", "ly"))) and then not in PHRASE_STARTS:
                # MEASURED: "A car drives through dark, snowy terrain." was cut to "...through
                # dark.", "share a private, intimate moment" to "share a private". A comma
                # between two words for one thing is no place to stop. ("looks up, calm and
                # thoughtful" is: the comma follows what he does. So is "stands in room,
                # blood on shirt": the word after the comma is a thing and "on" follows it.)
                words = words[:-1] + [words[-1].rstrip(",;")]
                words, of = without_last_phrase(words)
        elif nxt == "of":
            of = True
        elif (nxt in PHRASE_STARTS or nxt in _HOW or nxt.endswith(("ly", "ward", "wards"))
              or (_bare(words[-1]) in _WHOLE_NAMES and not _does(nxt)
                  and nxt not in ("is", "are", "was", "were"))
              or _seen_doing(words, nxt, whole[len(words) + 1:len(words) + 2])):
            # The cut fell where the next phrase starts: a word phrases begin with, how or
            # where to, anything after somebody's name ("watches another man | bend over";
            # not a name the next clause is about: "and someone | is hurt"), or what a
            # thing is seen doing ("a syringe | filled with").
            pass
        elif nxt in _PARTICLES:
            after = whole[len(words) + 1:len(words) + 2]
            if after and _bare(after[0]) in _STARTS_A_THING:
                words = held(words, True)           # "picks | up a gun"
        elif nxt in _STARTS_A_THING:
            words = held(words, True)
        else:
            # MEASURED 2026-12-27 on Drive: "A man leans against a wall in a parking garage"
            # was cut to "...in a parking." The cut fell inside its last phrase, so the
            # phrase goes with it.
            words, of = without_last_phrase(words)
        if of and len(words) > 2:
            # "a room full | of mirrors", "in front | of a car": the word before "of" goes
            # with it, and then so does the phrase that word was in.
            words, _ = without_last_phrase(words[:-1])
    words = trim(words)
    if clipped and len(words) > 2 and not _stopped(words[-1]):
        last, before = _bare(words[-1]), _bare(words[-2])
        coming = _bare(whole[len(words)]) if len(words) < len(whole) else ""
        if (last in _LOOKS or last in _NEEDS_SOMEBODY) and len(words) > 3:
            words = trim(words[:-1])
            last, before = _bare(words[-1]), _bare(words[-2])
        if len(words) < 3 or _stopped(words[-1]):
            pass
        elif _stopped(words[-2]) and not _does(last) and not (
                len(last) > 4 and last.endswith("ing")
                and coming in ("and", "or", "then", "while", "as")):
            # One word of a phrase that began after a comma: "looks up, seemingly | calm",
            # "holds a gun, aiming | at". (A whole aside keeps its own comma: "sits,
            # thinking, | in a car"; what somebody does after an aside about them is the
            # sentence: "A man, bleeding, reacts"; and a doing word the line goes on from
            # with "and" is whole: "They sit together, talking | and sharing snacks".)
            words = words[:-1]
        elif len(last) > 4 and last.endswith("ed") and coming in _SEEN:
            # How somebody looks, without them: "A man faces two masked | men".
            words = words[:-1]
            if len(words) > 1 and _bare(words[-1]) in _MANY:
                words = held(words[:-1])        # and the count, and the word that held it
            words = trim(words)
        elif (len(words) > 3 and _stopped(words[-3]) and before in _STARTS_A_THING
              and not _does(last)):
            # and a thing named after a comma with nothing said of it: "speaks on a phone,
            # his expression | shifting", "holds a gun, another man | steps on a third"
            words = words[:-2]
        elif (len(last) > 4 and last.endswith("ing") and before in _SEEN) or (
                len(last) > 4 and last.endswith("ed") and coming in _WHERE
                and before not in DANGLING and before not in _LINKING
                and before not in PHRASE_STARTS and not _does(before)):
            # What somebody is seen doing, without the words it needed: "a person lying |
            # down", "another man seated | in a chair", "a syringe filled | with".
            words = trim(words[:-1])
    if clipped or cut_off:
        k, first = _open_clause(words)
        if k:
            tail, rest = words[first:], " ".join(words[k:])
            said = _says_something(tail, _bare(words[k]) if first > k else "") \
                and not _open_aside(tail, whole[first:])
            if not said and not (_names_act(rest) and not _names_act(" ".join(words[:k]))):
                # The clause the cut fell in never reached its verb, so it goes whole,
                # unless it is the one that names the violence: then it is the line, as it
                # stands.
                return shorten(" ".join(words[:k]), limit, cut_off=True)
        if clipped and (_open_aside(words, whole) or _only_where(words, reach=1)
                        or _who_only(words)):
            return ""           # who, and where they are: what they do was cut away
    return " ".join(words).rstrip(" ,;:-")


def _ends_on_who(words):
    """PURE. The line ends on the one something was done to: "One man attacks another", "One
    shoots the other". Anywhere else "another" and "other" are words a line cannot end on
    (DANGLING); after a verb that takes them they are its object and the sentence is whole.
    MEASURED 2026-12-28 on Drive at PG-13: "One man attacks another with a metal rod." was cut
    to "One man attacks", too short to show, and the scene's opening blow went unsaid."""
    w = [x.lower().strip(",;:'\"") for x in words[-3:]]
    if len(w) >= 2 and w[-1] == "another":
        return bool(_ACT_DOES.fullmatch(w[-2]))
    if len(w) >= 3 and w[-1] == "other" and w[-2] == "the":
        return bool(_ACT_DOES.fullmatch(w[-3]))
    if len(w) >= 2 and w[-1] == "other" and w[-2] == "each":
        return True             # "stand facing each other": who, and a whole phrase
    if len(w) >= 2 and w[-1] == "still" and w[-2] in _LINKING:
        return True             # "lies still", "sits still": how, not "still holding"
    if len(w) >= 2 and w[-1] == "over" and w[-2] in _GOES_OVER:
        return True             # "One man bends over": not "leans over | a table"
    return False


# AT G (`soft`): what a softened line says instead, and what it may not say at all. The rewrites
# are the user's own example ("don't say they had sex, say they kissed"); a sentence that still
# carries a word from G_WORDS after them is dropped.
_SOFTER = (
    (re.compile(r"\b(?:are|is)\s+(?:having sex|making love|sleeping together)\b", re.I), "kiss"),
    (re.compile(r"\b(?:having sex|making love|sleeping (?:together|with))\b", re.I), "kissing"),
    (re.compile(r"\b(?:has sex|makes love|sleeps) with\b", re.I), "kisses"),
    (re.compile(r"\b(?:have sex|make love|sleep) with\b", re.I), "kiss"),
    (re.compile(r"\b(?:has sex|makes love)\b", re.I), "kisses"),
    (re.compile(r"\b(?:have sex|make love|sleep together)\b", re.I), "kiss"),
    (re.compile(r"\b(?:had sex|made love|slept together)\b", re.I), "kissed"),
    (re.compile(r"\b(?:had sex|made love|slept) with\b", re.I), "kissed"),
    (re.compile(r"\ba (?:sexual encounter|sex scene|love scene)\b", re.I), "a kiss"),
)
G_WORDS = frozenset((
    "naked", "nude", "nudity", "undressed", "unclothed", "undressing", "undresses", "shirtless",
    "sex", "sexual", "sexually", "intercourse", "intimate", "intimately", "bed", "rape", "raped",
    "rapes", "raping", "molesting", "molested", "stripper", "strippers", "stripping",
    "prostitute", "prostitutes", "blood", "bloody", "bloodied", "bloodstained", "bleeding",
    "bleeds", "bled", "wound", "wounds", "corpse", "corpses",
    "dead", "dies", "died", "death", "killed", "kills", "killing", "murder", "murdered",
    "murders", "murdering",
    # A drug or a drink by name (2026-12-28, when VidAngel's "Drugs & Alcohol" became a
    # filter). At G the line may say a woman collapses; it may not say on what.
    "drug", "drugs", "drugged", "cocaine", "heroin", "marijuana", "cannabis", "weed", "joint",
    "narcotic", "narcotics", "syringe", "syringes", "needle", "needles", "injects", "injecting",
    "injection", "snorts", "snorting", "snorted", "overdose", "overdoses", "overdosing",
    "overdosed", "stoned", "alcohol", "alcoholic", "drunk", "drunken", "liquor",
    "whiskey", "whisky", "beer", "beers", "wine", "vodka", "cocktail", "cocktails",
    # An attack by a name that can be nothing else, left in a line after soften()'s rewrites
    # (2026-12-28, when a G edition began to ask the plain question): "A man shoots through
    # a door." names the act with nobody to rename it by. Not "hits", "cuts", "kicks",
    # "strikes" or "beats": brakes, bread, doors, matches and eggs.
    "shoots", "shooting", "shot", "gunshot", "gunshots", "gunfire", "gunned", "stabs",
    "stabbed", "stabbing", "strangles", "strangled", "strangling", "chokes", "choked",
    "choking", "tortures", "tortured", "torturing", "bludgeons", "bludgeoned", "bludgeoning",
    "executes", "executed", "executing", "assaults", "assaulted", "assaulting", "drowns",
    "drowned", "drowning",
    # (the same reading of Pulp Fiction's G lines, 1:41:51: "A masked figure holds a whip.")
    "whip", "whips", "whipped", "whipping",
))


# THE VIOLENCE, TONED DOWN WITH THE TIER (user-dictated 2026-12-27: "that can be toned down the
# lower the rating is selected"). PG-13 and PG ask for it (_violence_question) and these
# hold a line to it when the model says more than it was asked for; G asks what PG asks and
# is toned down here alone (2026-12-28: _violence_question says why).
#   PG-13  "A man is shot in the head and killed."     as said
#   PG     "A man is shot and killed."                 not where, not how badly, no blood
#   G      "A man is hurt."                            not the act, the weapon or the death
_HURT_DONE = (r"(?:shot|stabbed|strangled|choked|beaten|killed|murdered|punched|kicked|stomped|"
              r"struck|attacked|slashed|hit|bludgeoned|executed|tortured|assaulted|slapped|"
              r"clubbed|smashed|whipped|bitten|cut|burned|crushed|drowned|hanged|run over|"
              r"gunned down|knocked out|knocked down|beaten up)")
_HURT_DOES = (r"(?:shoots|stabs|strangles|chokes|beats|kills|murders|punches|kicks|stomps|"
              r"strikes|attacks|slashes|hits|bludgeons|executes|tortures|assaults|slaps|clubs|"
              r"smashes|whips|bites|cuts|burns|crushes|drowns|hangs|runs over|guns down|"
              r"knocks out|knocks down|beats up)")
_HURT_DOING = (r"(?:shooting|stabbing|strangling|choking|beating|killing|murdering|punching|"
               r"kicking|stomping|striking|attacking|slashing|hitting|bludgeoning|executing|"
               r"torturing|assaulting|slapping|clubbing|smashing|whipping|biting|cutting|"
               r"burning|crushing|drowning|hanging)")
_BODY_PART = (r"(?:head|face|chest|neck|throat|stomach|gut|back|leg|legs|arm|arms|eye|eyes|"
              r"mouth|skull|heart|groin|hand|hands|knee|knees|foot|feet|shoulder|temple|"
              r"forehead|ribs|abdomen|jaw|nose|ear|side)")
_WEAPON = (r"(?:gun|pistol|rifle|shotgun|revolver|handgun|knife|blade|razor|hammer|bat|axe|"
           r"machete|sword|crowbar|weapon)")
# Who a blow lands on. At G an act is renamed only when it is done TO SOMEBODY: MEASURED on
# Drive, the model said "a man carefully cuts a piece of meat with a knife" and "a man kicks a
# door", and neither is a man hurting anything.
_PERSON = (r"(?:him|her|them|himself|herself|themselves|each other|one another|"
           r"(?:a|an|the|another|his|her|their|two|three|several)\s+(?:\w+\s+)?"
           r"(?:man|men|woman|women|person|people|guy|guys|driver|officer|cop|guard|soldier|"
           r"victim|stranger|thug|gunman|boy|girl|child|kid|friend|partner|husband|wife|"
           r"father|mother|son|daughter|brother|sister|figure|figures|character|sheriff|"
           r"deputy|detective|policeman|policewoman|clerk|cashier|bartender|waiter|waitress|"
           r"robber|hostage|prisoner|captive|passenger|attacker|assailant|intruder|customer|"
           r"boss|doctor|nurse|gangster|mobster|killer|hitman|agent|bodyguard|mechanic|"
           r"employee|worker|kidnapper|couple|crowd|group|other|others))")
# Somebody a line leaves without a noun ("attacks another with a rod", "attacks someone in a
# kitchen"). "Another" alone is a person only where the sentence goes on without a noun for
# it: "strikes another match" is a match.
_SOMEBODY = (r"(?:%s|(?:another|the other|someone|somebody|anyone)"
             r"(?=\s+(?:with|in|on|at|near|by|from|while|as|and|then|who|inside|outside|"
             r"during|before|after|behind|beside|against|to)\b|\s*[,.;!?]|\s*$))" % _PERSON)
_HURT_BASE = (r"(?:shoot|stab|strangle|choke|beat|kill|murder|punch|kick|stomp|strike|attack|"
              r"slash|hit|bludgeon|execute|torture|assault|slap|club|smash|whip|bite|cut|burn|"
              r"crush|drown|hang|run over|gun down|knock out|knock down|beat up)")
# What a blow is dealt with, when the line says "hurt by" one.
_THING = (r"(?:%s|tool|object|rod|pipe|pole|stick|bar|bullet|blow|gunshot|rock|bottle|chain|"
          r"club|fist|fists)" % _WEAPON)
# Where the thing a blow was dealt with ends: the next clause, or the end of the line.
_AFTER_IT = (r"(?=\s+(?:in|on|at|near|while|as|and|then|inside|outside|during|before|after|"
             r"behind|beside|by|until|who)\b|\s*[,.;!?]|\s*$)")
# Who, or what part of somebody, can be injured.
_HURTABLE = (r"(?:man|men|woman|women|person|people|guy|guys|boy|girl|child|driver|officer|cop|"
             r"guard|soldier|victim|stranger|figure|body|bodies|%s)" % _BODY_PART)


# Who can be hurt, beside whodoes.FOLK: whoever stands for somebody, and people by what they do.
_PEOPLE_TOO = frozenset("""he she they who him them ones both others other another everyone everybody somebody someone anyone nobody several
many person group crowd pair couple family team patient patients figure figures bodies victim victims driver drivers passenger passengers
pilot singer actor actress boxer fighter player worker workers customer guest stranger strangers opponent attacker intruder thief thieves
robber robbers king queen prince princess priest teacher student students bride groom twin twins guard guards officer officers cop cops
policeman policemen policewoman detective agent agents sailor sailors farmer farmers cook cooks chef waiter waitress bartender clerk
butcher barber cowboy cowboys hunter hunters fisherman swimmer surfer diver skier climber runner cyclist biker bikers rider riders
wrestler wrestlers gunman gunmen sniper assassin killer murderer kidnapper hostage hostages prisoner prisoners inmate inmates convict
slave slaves servant maid butler knight knights warrior warriors samurai ninja pirate pirates viking emperor pharaoh wizard witch witches
monk nun pope judge lawyer senator president mayor scientist astronaut astronauts mechanic janitor fireman firemen firefighter paramedic
surgeon dentist reporter journalist photographer clown magician musician drummer ballerina coach referee athlete quarterback goalie
husband wife father mother dad mom son sons daughter daughters brother brothers sister sisters uncle aunt cousin grandfather grandmother
friend friends lover lovers boyfriend girlfriend neighbor roommate boss employee infant toddler teen teens kid kids youth guy guys lady
ladies crew gang gangster gangsters mobster dealer addict spectator spectators audience hiker hikers camper campers tourist tourists
villager villagers native natives rebel rebels leader suspect suspects witness owner beast beasts whale dolphin seal eagle hawk crow duck
goose turkey frog lizard crocodile alligator mammoth panther leopard cheetah gorilla""".split())
_IN_A_PLACE = frozenset("with in on at from near inside behind under by over beside between outside next around against".split())
# Done to nobody but people and animals, so a name nobody has listed is somebody's.
_ONLY_TO_SOMEBODY = re.compile(r"\b(?:stab|strangl|murder|tortur|kill|chok|suffocat|execut|assault|attack|behead|punch|slap)", re.I)


def a_thing(before, done=""):
    """PURE. Is what stands before "is cut" no person and no animal: "The power", "A man's sword", "A car with a man inside"?
    `done` is the word itself: an "ogress" nobody listed can be cut like a cake, and stabbed only as somebody."""
    clause = re.split(r"[,;.]|\b(?:as|while|when|until|before|after|because|then|where|if)\b", before.lower())
    ws = re.findall(r"[a-z'-]+", next((c for c in reversed(clause) if c.strip()), ""))
    if len(ws) < 2:
        return False                    # "and is cut": whoever did the last thing; or a name alone
    for i, w in enumerate(ws):
        own = w.endswith(("'s", "s'"))
        w = w[:-2] if w.endswith("'s") else w.strip("'")
        if own and i + 1 < len(ws) or w in ("his", "her", "their") and i + 1 < len(ws):
            rest = ws[i + 1:]           # whose it is does not say what it is
            return not re.search(r"\b%s\b" % _BODY_PART, " ".join(rest)) and not any(x in whodoes.FOLK or x in _PEOPLE_TOO for x in rest)
        if w in whodoes.FOLK or w in _PEOPLE_TOO:
            return False
        if w in _IN_A_PLACE and i > 1 and not re.search(r"\b%s\b" % _BODY_PART, " ".join(ws[:i])):
            # What comes first is it, whoever is in it. "A wizard in a car" is somebody all the same where it is only done to one.
            return not _ONLY_TO_SOMEBODY.search(done)
    return not re.search(r"\b%s\b" % _BODY_PART, " ".join(ws)) and not _ONLY_TO_SOMEBODY.search(done)


def _article(m):
    """PURE. "a" or "an" for the word that now follows it, in the case it was written in."""
    word = m.group(2).lower()
    an = word[:1] in "aeio" or (word[:1] == "u" and not word.startswith(("uni", "use", "usu")))
    return ("An " if m.group(1)[:1] == "A" else "an ") if an else \
        ("A " if m.group(1)[:1] == "A" else "a ")


_HIS = {"he": "his", "man": "his", "boy": "his", "men": "their", "she": "her", "woman": "her", "girl": "her", "women": "their", "they": "their",
        "people": "their", "boys": "their", "girls": "their"}
_OWN_PART = re.compile(r"\b(hit|strike|cut|burn|break|injure|hurt|scratch|prick|kick|throw|bite)(s|) (his|her|their) (?:own )?(?:head|face|chest|neck|back|legs?|arms?|"
                       r"hands?|fingers?|fingernails?|nails?|lips?|thumbs?|wrists?|foot|feet|knees?|elbows?|shoulders?|nose|chin|toes?|ankles?)\b(?! (?:off|with an?other))( (?:on|against)\b)?", re.I)


def _their_own(line):
    """PURE. Somebody's own head or hand is not somebody else: "she hits her head on a wall" is "bangs her head on a wall" and
    "cuts her hand" is "cuts herself". Until 2026-12-29 the part was taken away and "she hits her" stayed. In doubt (two men
    before "his") nothing is changed."""
    for m in _OWN_PART.finditer(line):
        before = re.findall(r"[a-z]+", line[:m.start()].lower())
        folk = [w for w in before if w in _HIS]
        if not folk or before[-1] not in ("and", "then") + tuple(_HIS):
            continue
        who = folk[-1] if before[-1] in _HIS else folk[0]
        does, his = m.group(1).lower(), m.group(3).lower()
        others = [w for w in folk if _HIS[w] == his and w not in ("he", "she", "they")]
        if _HIS[who] != his or who not in ("he", "she", "they") and len(others) > 1:
            continue
        if does in ("hit", "strike"):
            if not m.group(4):
                continue
            new = "bang%s %s head on" % (m.group(2), m.group(3)) if "head" in m.group(0) else "hurt%s %s on" % (m.group(2), _OWN[his])
            return line[:m.start()] + new + line[m.end():]
        if does in ("kick", "throw", "bite"):
            up = {"kick": "lift", "throw": "raise"}.get(does)
            if up and re.search(r"legs?|arms?|hands?|feet|foot", m.group(0)):
                return line[:m.start()] + up + m.group(0)[len(does):] + line[m.end():]
            if does == "bite" and re.search(r"fing|nail|thumb|hand|lip", m.group(0)):
                return line[:m.start()] + "touch%s %s mouth" % ("es" if m.group(2) else "", m.group(3)) + line[m.end():]
            continue
        return line[:m.start()] + "%s%s %s%s" % (does if does in ("cut", "burn", "scratch") else "hurt", m.group(2), _OWN[his], m.group(4) or "") + line[m.end():]
    return line


_OWN = {"his": "himself", "her": "herself", "their": "themselves"}
_PLAINER = (
    # where on the body: "shot in the head", "kicks him in the face", "stabs her through the neck"
    (re.compile(r"\b((?:%s|%s|%s)(?:\s+(?:him|her|them|a|an|the|another|his|their)?\s*\w*){0,2}?)"
                r"\s+(?:in|into|through|across|on)\s+(?:the|his|her|their)\s+%s\b"
                % (_HURT_DONE, _HURT_DOES, _HURT_DOING, _BODY_PART), re.I), r"\1"),
    # "stomps another man's head" -> "stomps another man"; "kicking his head" -> "kicking him"
    (re.compile(r"\b((?:%s|%s)\s+(?:another|a|an|the)\s+\w+)'s\s+%s\b"
                % (_HURT_DOES, _HURT_DOING, _BODY_PART), re.I), r"\1"),
    (re.compile(r"\b(%s|%s)\s+his\s+%s\b" % (_HURT_DOES, _HURT_DOING, _BODY_PART), re.I),
     r"\1 him"),
    (re.compile(r"\b(%s|%s)\s+her\s+%s\b" % (_HURT_DOES, _HURT_DOING, _BODY_PART), re.I),
     r"\1 her"),
    (re.compile(r"\b(%s|%s)\s+their\s+%s\b" % (_HURT_DOES, _HURT_DOING, _BODY_PART), re.I),
     r"\1 them"),
    # how badly
    (re.compile(r"\s+to death\b", re.I), ""),
    (re.compile(r"\b(?:brutally|savagely|viciously|repeatedly|mercilessly|violently)\s+", re.I), ""),
    # blood, as a state: the injury stays, the colour goes
    (re.compile(r"\b(?:bloodied|bloody|blood-?stained|bleeding)\s+and\s+"
                r"(injured|bruised|hurt|wounded|beaten)\b", re.I), r"\1"),
    (re.compile(r"\b(injured|bruised|hurt|wounded|beaten)\s+and\s+"
                r"(?:bloodied|bloody|blood-?stained|bleeding)\b", re.I), r"\1"),
    (re.compile(r"\s+(?:covered in blood|with blood stains|with blood on (?:his|her|their) \w+)"
                r"\b,?", re.I), ", hurt,"),
    (re.compile(r"\b(?:bleeding heavily|bleeding)\b", re.I), "hurt"),
    # Blood on somebody is an injury. On a thing it is not, and the thing just loses the
    # word: MEASURED 2026-12-28 on Pulp Fiction at PG, "Two men show injured soaps to a
    # third", "holds an injured object", "another man holds an injured stick".
    (re.compile(r"\b(?:bloodied|bloody|blood-?stained)(?=\s+%s\b)" % _HURTABLE, re.I),
     "injured"),
    (re.compile(r"\b(an?)\s+(?:bloodied|bloody|blood-?stained)\s+(?=(\w+))", re.I), _article),
    (re.compile(r"\b(?:bloodied|bloody|blood-?stained)\s+(?=\w)", re.I), ""),
    (re.compile(r"\b(?:bloodied|bloody|blood-?stained)\b", re.I),
     lambda m: "stained" if a_thing(re.sub(r"\s+(?:is|are|looks?|gets?|being|been)\s*$", "", m.string[:m.start()], flags=re.I)) else "injured"),
)
_SOFTER_HURT = (
    # Not done to anybody at all.
    (re.compile(r"\bshoot(s|ing)? (?:pool|billiards|snooker)\b", re.I), r"play\1 pool"),
    (re.compile(r"\bshoot(s|ing)? (?:hoops|baskets|some hoops)\b", re.I), r"play\1 basketball"),
    (re.compile(r"\bshoot(s|ing)? ((?:a|an|the|his|her|their) (?:basketball|ball|puck|marble))\b", re.I), r"throw\1 \2"),
    (re.compile(r"\bkill(s|ing)? (the|his|her|their) (engines?|lights?|motor|power|headlights|music|ignition)\b", re.I), r"turn\1 off \2 \3"),
    # FROM READING ALL 334 LINES OF PULP FICTION'S G EDITION (2026-12-28). An attack named as
    # where or when somebody was hurt ("lies injured after a violent attack") is still the
    # attack named: G says who is hurt. A fight is G's own word and stays.
    (re.compile(r"\s+(?:after|in|during|from|following)\s+(?:a|an|the)\s+(?:\w+\s+)?"
                r"(?:attack|assault|beating|shooting|stabbing)\b", re.I), ""),
    # held at gunpoint is a threat, and it is the person who is threatened
    (re.compile(r"\b(is|are|being|been)\s+held\s+at\s+(?:gun|knife)point\b", re.I),
     r"\1 threatened"),
    (re.compile(r"\bholds(\s+%s)\s+at\s+(?:gun|knife)point\b" % _SOMEBODY, re.I),
     r"threatens\1"),
    (re.compile(r"\bholding(\s+%s)\s+at\s+(?:gun|knife)point\b" % _SOMEBODY, re.I),
     r"threatening\1"),
    (re.compile(r"\bhold(\s+%s)\s+at\s+(?:gun|knife)point\b" % _SOMEBODY, re.I),
     r"threaten\1"),
    (re.compile(r"\s+at\s+(?:gun|knife)point\b", re.I), ""),
    # a blade on its way to somebody is a threat to them ("as a blade descends toward him",
    # 1:45:34)
    (re.compile(r"\b(?:a|an|the)\s+(?:\w+\s+)?%s\s+(?:descends|comes down|falls|swings|flies|"
                r"moves)\s+(?:down\s+)?(?:toward|towards|at|over|above|on|onto)\s+(him|her|them)\b"
                % _WEAPON, re.I),
     lambda m: {"him": "he is", "her": "she is", "them": "they are"}[m.group(1).lower()]
     + " threatened"),
    # what somebody is restrained with ("restrains another with a leash", 1:41:48)
    (re.compile(r"\b(restrains?|restraining|binds?|binding|ties|tying)(\s+%s)\s+with\s+"
                r"(?:a|an|the|his|her|their)\s+(?:\w+\s+)?\w+" % _SOMEBODY, re.I), r"\1\2"),
    # a weapon is loaded, with nothing named ("loads bullets into a machine gun")
    (re.compile(r"\b(loads?|loading)\s+(?:(?:a|an|the|his|her|their)\s+)?(?:\w+\s+)?"
                r"(?:bullets?|rounds?|ammunition|ammo|shells?|cartridges?|magazine|clip)"
                r"\s+into\b", re.I), r"\1"),
    # The whole word: "is cutting" and "is hitting" read "is hurtting" until 2026-12-29.
    # Somebody: "The power is cut." read "The power is hurt.".
    (re.compile(r"\b(is|are|gets|get|being|been)\s+%s\b(?:\s+(?:dead|down)\b)?" % _HURT_DONE, re.I),
     lambda m: m.group(0) if a_thing(m.string[:m.start()], m.group(0)) else m.group(1) + " hurt"),
    # THE REST OF THIS TABLE DOWN TO THE THREATS IS FROM THE MODEL'S OWN ANSWERS TO THE PLAIN
    # QUESTION (2026-12-28, when a G edition began to ask it: _violence_question). All 649
    # distinct answers of Drive and Pulp Fiction went through soften(); every line that
    # still named an act, or what it was done with, is a rule here and a row of
    # test_describe's test_what_pg_is_told_as_g_says_it.
    # "is restrained and tortured", "is tied up and beaten"
    (re.compile(r"\b(is|are|gets|get|being|been)(\s+\w+(?:\s+(?:up|down))?\s+and)\s+%s\b"
                % _HURT_DONE, re.I), r"\1\2 hurt"),
    # "sees a person attacked"
    (re.compile(r"\b(sees|watches|finds|discovers|notices)(\s+%s)\s+(?:being\s+)?%s\b"
                % (_PERSON, _HURT_DONE), re.I), r"\1\2 hurt"),
    # the death, told as what the blow did ("shoots another man, killing him"): before
    # the acts are renamed, or it reads "hurts another man, hurting him"
    (re.compile(r",\s+(?:killing|murdering)\s+(?:him|her|them|%s)" % _PERSON, re.I), ""),
    (re.compile(r"\b%s(?:\s+at)?(\s+%s)" % (_HURT_DOES, _SOMEBODY), re.I), r"hurts\1"),
    (re.compile(r"\b%s(?:\s+at)?(\s+%s)" % (_HURT_DOING, _SOMEBODY), re.I), r"hurting\1"),
    # two acts that are now one word ("is shot and killed", "shoots and kills a man")
    (re.compile(r"\b%s\s+and\s+(hurts)\b" % _HURT_DOES, re.I), r"\1"),
    (re.compile(r"\b%s\s+and\s+(hurting)\b" % _HURT_DOING, re.I), r"\1"),
    (re.compile(r"\b(hurts?|hurting)\s+and\s+(?:hurts?|hurting)\b", re.I), r"\1"),
    # "tries to stab another man"; "uses a hammer to strike another person's head"
    (re.compile(r"\bto\s+%s(?:\s+at)?(\s+%s)" % (_HURT_BASE, _SOMEBODY), re.I), r"to hurt\1"),
    (re.compile(r"\buses\s+(?:a|an|the|his|her|their)\s+(?:\w+\s+)?\w+\s+to\s+hurt\b", re.I),
     "hurts"),
    (re.compile(r"\busing\s+(?:a|an|the|his|her|their)\s+(?:\w+\s+)?\w+\s+to\s+hurt\b", re.I),
     "hurting"),
    # the person, not a part of them
    (re.compile(r"\b(hurts?|hurting)(\s+%s)'s\s+%s\b" % (_PERSON, _BODY_PART), re.I), r"\1\2"),
    (re.compile(r"\s+with\s+(?:a|an|the|his|her|their)\s+(?:\w+\s+)?%s\b" % _WEAPON, re.I),
     ""),
    # what it was done with, whatever that is ("with a pole", "with a metal rod", "with his
    # fists"): the plain question asks "with what", and at G that is not said
    (re.compile(r"\b(hurts?|hurting)(\s+%s)\s+with\s+(?:a|an|the|his|her|their)\s+"
                r"(?:\w+\s+)??\w+%s" % (_SOMEBODY, _AFTER_IT), re.I), r"\1\2"),
    (re.compile(r"\b(hurt)\s+by\s+(?:a|an|the)\s+(?:\w+\s+)?%s\b" % _THING, re.I), r"\1"),
    # a weapon pointed is a threat
    # AT SOMEBODY (2026-12-28, from Pulp Fiction's answers: "A man swings a hammer at a glass
    # display case." read "A man threatens a glass display case.").
    (re.compile(r"\b(?:points|aims|holds|pulls|draws|waves|raises|swings|fires)\s+"
                r"(?:a|an|the|his|her|their)\s+(?:\w+\s+)?%s\s+(?:at|on|toward|towards|to)"
                r"(?=\s+%s)" % (_WEAPON, _SOMEBODY), re.I), "threatens"),
    # so is a weapon put to somebody (MEASURED 2026-12-28 on Drive, 1:05:47: "One person
    # forces a hammer into another person's mouth." went onto a G black screen whole). To
    # SOMEBODY: "a man puts a hammer in a toolbox" threatens nothing.
    (re.compile(r"\b(?:forces|shoves|presses|jams|pushes|sticks|thrusts|puts|holds|rests)\s+"
                r"(?:a|an|the|his|her|their)\s+(?:\w+\s+)?%s\s+"
                r"(?:into|in|inside|against|under|over|above|up to|to|at|on)(?=\s+%s)"
                % (_WEAPON, _PERSON), re.I), "threatens"),
    # and it is the person who is threatened, not a part of them ("threatens another man's
    # head", the same scene)
    (re.compile(r"\b(threatens\s+%s)'s\s+(?:head|face|neck|chest|back|throat|mouth|temple|"
                r"forehead|stomach|body|ribs|side|ear|eye|jaw|skull|heart|leg|arm|hand|knee|"
                r"shoulder|chin|cheek|nose)\b" % _PERSON, re.I), r"\1"),
    # the death
    (re.compile(r"(?:\s*,)?\s+(?:and|then|who|until)\s+(?:(?:he|she|they|the \w+)\s+)?"
                r"(?:is\s+|are\s+)?(?:killed|dies|die|dead|left for dead)\b", re.I), ""),
    (re.compile(r"\b(?:injured|wounded)\b", re.I), "hurt"),
    (re.compile(r"\bhurt\s+and\s+hurt\b", re.I), "hurt"),
    # A FIREARM THAT IS ONLY HELD IS "A WEAPON" (last: a threat or a blow has taken its gun
    # away by now). Nobody is hurt in such a line and it is the plot, so it stays, toned
    # down. A blade, a bat or a tool keeps its name: "cuts a piece of meat with a weapon"
    # would be a worse line than the knife.
    (re.compile(r"\b(?:(?:sub)?machine\s+)?(?:gun|pistol|rifle|shotgun|revolver|handgun|"
                r"firearm)(s?)\b", re.I), r"weapon\1"),
)
# AT EVERY LEVEL: a gag is called a gag (2026-12-28, Pulp Fiction's basement: "Two men are
# restrained with red balls in their mouths." was on a black screen at all three levels).
# What it is made of and where it sits is the detail a parents' guide leaves out. Only a
# ball: "a woman sits with a tube in her mouth" is another thing.
_IN_MOUTH = r"(?:\w+\s+){0,2}balls?\s+in\s+(?:their|his|her|the)\s+mouths?\b"
_GAG = (
    (re.compile(r"\b(gagged)\s+with\s+(?:\w+\s+){0,2}balls?\b", re.I), r"\1"),
    (re.compile(r"\b(\w+ed|bound)\s+with\s+" + _IN_MOUTH, re.I), r"\1 and gagged"),
    (re.compile(r"\b(?:have|has)\s+" + _IN_MOUTH, re.I), "are gagged"),
    (re.compile(r",?\s+with\s+" + _IN_MOUTH, re.I), ", gagged"),
)
# AT G, WHAT NO REWRITE MAKES FIT (the same reading): a line with one of these is not shown.
# Somebody's mouth forced (a weapon forced into one is a threat by now, above) at any G
# black screen; a posture where the scene is filtered for sex ("watches another man bend
# over"), which in a scene filtered for violence is a man cleaning a car.
_G_NEVER = (re.compile(r"\bforc\w+\b.*\bmouths?\b", re.I),)
_G_NEVER_BODY = (re.compile(r"\b(?:bends?|bent|bending)\s+over\b", re.I),)
# A CHILD IS NEVER IN A SENTENCE ABOUT A TOILET OR A BATH, at any level, whatever the scene
# is filtered for (the same reading, 2:19:17: the model called a grown man reading on a
# toilet "a boy"). Whoever it is, that sentence is not one to show.
WASHROOM_WORDS = frozenset((
    "toilet", "toilets", "bathroom", "bathrooms", "restroom", "restrooms", "shower", "showers",
    "showering", "bath", "baths", "bathing", "bathes", "bathtub", "tub", "urinal", "urinals",
    "stall", "stalls", "lavatory", "washroom"))
# Words the PG softening leaves a line no business carrying.
PLAIN_WORDS = frozenset(("blood", "bloody", "bloodied", "bloodstained", "bleeding", "bleeds"))


def _tidy(line):
    """PURE. The punctuation a rewrite leaves behind, put right."""
    line = " ".join(line.replace(" ,", ",").split())
    line = re.sub(r",\s*,", ",", line)
    # "a bloody face" became "a injured face"; "an injured man" became "an hurt man".
    line = re.sub(r"\b([Aa])\s+(?=injured\b)", r"\1n ", line)
    line = re.sub(r"\b([Aa])n\s+(?=hurt\b)", r"\1 ", line)
    return re.sub(r",\s*([.!?])", r"\1", line).rstrip(" ,")


def plainer(line):
    """PURE. `line` as a PG edition says it: the act stays; where on the body, how badly and
    the blood go."""
    line = _their_own(line)
    for pattern, word in _PLAINER:
        line = pattern.sub(word, line)
    return _tidy(line)


_BANGED = re.compile(r"\bbang(s|) (?:his|her|their) head on (?:the |an? |his |her |their |some )?\w+(?: \w+(?=[.,]|$))?", re.I)


def soften(line):
    """PURE. `line` as a G edition says it: the acts it must not name, renamed. Sex becomes a
    kiss; a blow, a shot or a killing becomes someone hurt, and the weapon goes."""
    line = _BANGED.sub(lambda m: ("is" if m.group(1) else "are") + " hurt", plainer(line))
    for pattern, word in _SOFTER + _SOFTER_HURT:
        line = pattern.sub(word, line)
    return _tidy(line.replace("are kiss ", "kiss "))


def _first_sentence(text):
    text = " ".join((text or "").replace("\u2019", "'").split())
    text = _ASSISTANT.sub("", text).strip(" \"'")
    return _SENTENCE_END.split(text, 1)[0].strip() if text else ""


def _unfinished(line):
    """PURE. The model stopped before its full stop (it ran out of tokens)."""
    return bool(line) and line[-1] not in ".!?"


# MEASURED 2026-12-27 on Drive: asked what the violence is, of frames where nobody is hurt,
# the model answers the question before the scene ("No violence occurs in these frames; the
# man stands calmly with arms crossed."). The viewer wants the second half.
# AND IT ANSWERS IT OTHER WAYS (the same day, Drive's motel scene at PG-13: "No action occurs
# in these frames." went on the black screen whole). Any opening clause that says nothing
# happens goes; what is left, if anything, is the line.
_NO_VIOLENCE = re.compile(
    r"^\s*(?:there (?:is|are) |there's )?"
    r"(?:no (?:\w+ )?(?:violence|violent \w+|action|activity)\b"
    r"|nothing(?: \w+)? (?:occurs|happens|is happening|is shown|takes place)\b"
    # "No one acts", "Nobody is doing anything", "No one is visible" (2026-12-28, Drive's
    # night sea). Not "No one answers the phone": that is something happening.
    r"|(?:no one|nobody|no person) (?:acts|moves|is (?:acting|moving|doing anything|visible|"
    r"present|shown|seen|there)|does anything)\b)"
    r"[^.;:,]*[.;:,]?\s*", re.I)
# What is left when the picture itself is all a line describes ("the scene is silent and
# still"): the viewer of a black screen has no picture.
_ONLY_THE_PICTURE = re.compile(
    r"^(?:the )?(?:scene|frame|frames|image|images|picture|shot|screen|setting) "
    r"(?:is|are|remains?|stays?|appears?|seems?) (?:\w+ (?:and|but) )?"
    r"(?:silent|still|quiet|dark|empty|calm|static|black|blank|motionless|unchanged)\W*$", re.I)


# Love, undressing, a bed, a bath or a body, in whatever sentence of a scene (names_young).
_OF_A_BODY = re.compile(
    r"\b(?:kiss\w*|undress\w*|unbutton\w*|unzip\w*|unhook\w*|unclothe\w*|strip(?:s|ped|ping)?|disrob\w*|caress\w*|grop\w*|fondl\w*|"
    r"strok(?:es|ing) (?:his|her|their|an?|the|another)|straddl\w*|cuddl\w*|nibbl\w*|spoon(?:s|ing)|mak(?:e|es|ing) (?:out|love)|lap dance\w*|seduc\w*|"
    r"flirt\w*|suggestive\w*|provocative\w*|sex\w*|rap(?:es?|ed|ing|ist)|molest\w*|incest\w*|prostitut\w*|escort service|brothel|nud(?:e|ity|es)|naked|topless|"
    r"shirtless|pantless|bottomless|beds?|bedroom|shower(?:s|ing|ed)?|bath(?:s|e|es|ing|tub|tubs)?|bikinis?|swimsuits?|swimwear|bathing suits?|"
    r"underwear|undergarments?|lingerie|bras?|panties|boxers|briefs|thongs?|breast\w*|nipples?|cleavage|buttocks|butt|genital\w*|crotch|groin|"
    r"penis\w*|vagina\w*|erection\w*|orgasm\w*|masturbat\w*|moan(?:s|ing)|private (?:areas?|parts?)|birth|diapers?|urinat\w*|"
    r"(?:tears?|tearing|rips?|ripping|cuts?|cutting) (?:off )?(?:\w+ ){0,3}(?:clothes|clothing|shirt|dress|skirt|pants|blouse|robe|top) (?:off|open)|"
    r"(?:lies?|lying|lays?|laying|sits?|sitting|climbs?|climbing|gets?|getting) (?:down )?on top of (?:him|her|them|each other|an?|another)|"
    r"(?:takes?|taking|pulls?|pulling|removes?|removing|lifts?|lifting|opens?|opening|drops?|dropping|sheds?|loses|puts? on|changes?|changing) "
    r"(?:off |down |up |open |out of |into )?(?:[\w']+ ){0,5}?"
    r"(?:clothes|clothing|shirts?|tops?|dress(?:es)?|skirts?|pants|trousers|shorts|jeans|robes?|towels?|blouses?|swimsuits?|pajamas|nightgowns?))\b", re.I)


# ... and what only looks like one: the butt of a rifle, unhooked from a parachute, a shower of glass.
_NO_BODY = re.compile(
    r"\b(?:rifle|gun|knife|pistol|shotgun) butts?\b|\bbutts? (?:end )?of (?:an?|the|his|her|their) \w+|\bunhook\w*\b[^.]*\bfrom\b|\bstrips? of\b|"
    r"\bshower(?:s|ed|ing)? (?:of|over|down)\b|\b(?:glass|sparks|debris|dirt|rocks?|blood) shower(?:s|ed|ing)?\b|\b(?:truck|flower|river) ?beds?\b|"
    r"\bbeds? of (?:an?|the) (?:\w+ )?(?:truck|pickup|trailer|wagon)\b", re.I)


def names_young(text):
    """PURE. Is a child or a teenager named in it, or somebody who may be one? Asked only of what is about a body."""
    text = _SON_OF.sub(" ", str(text or ""))
    ws = set(w.replace("'s", "").strip("'") for w in _WORD.findall(str(text or "").replace("\u2019", "'").lower().replace("-", " ")))
    return bool(ws & CHILD_WORDS or ws & YOUNG_TOO or _YEARS_OLD.search(str(text or "")))


def about_a_body(text):
    """PURE. Has any sentence of it a word of love, undressing, a bed, a bath or a body?"""
    text = _NO_BODY.sub(" ", str(text or "").replace("\u2019", "'"))
    return bool(_OF_A_BODY.search(text) or set(_WORD.findall(text.lower())) & (SMUT_WORDS | PLAIN_BODY_WORDS))


def clean(raw, reasons=None, banned=None, limit=MAX_CHARS, tier=None):
    """PURE. (text, why). The one sentence that may go on the frame, or (None, why it may not).

    `banned(word)` is true for a word the film's own filter knows (the lexicon): a description
    must never print what the sound track is muted for (MUTED). `tier` is the level of the edition's
    wording: at G the sentence is softened first and held to G_WORDS."""
    # Of the whole answer, not of the sentence that is kept: the next one says "he" and "her".
    if names_young(raw) and (any(r in BODY_REASONS for r in reasons or ()) or about_a_body(raw)):
        return None, "names a child"
    line = _first_sentence(_NO_VIOLENCE.sub("", raw or "", 1))
    if not line or _ONLY_THE_PICTURE.match(line):
        return None, "empty" if not (raw or "").strip() else "says nothing"
    cut_off = _unfinished(line)
    for lead in (_MEDIUM, _STAGE, _FILLER):
        line = lead.sub("", line, 1).strip(" ,:;-")
    line = _LOOKS_OFF.sub(lambda m: m.group(1) + " away", _IN_FRAMES.sub("", line))
    line = _BACK_TO_CAMERA.sub("", line)
    line = _AT_CAMERA.sub("ahead", re.sub(r"\s+(?=[,.;])", "", _OFF_CAMERA.sub("", line)))
    line = _MOMENT.sub("", _SCENE_CUTS.sub("", line))
    line = re.sub(r"\s{2,}", " ", line).strip(" ,;:-")
    for pattern, word in _CHARACTER:
        line = pattern.sub(word, line)
    line = _BOTH.sub(_both, line.rstrip("."))
    for pattern, word in _GAG:
        line = pattern.sub(word, line)
    line = line[:1].upper() + line[1:]
    # Asked before a word of it goes: a child in one of these is never told of in other words.
    child = bool(set(_WORD.findall(line.lower())) & CHILD_WORDS
                 and set(_WORD.findall(line.lower())) & PLAIN_BODY_WORDS)
    line = _BARE_CHEST.sub("", _UNDRESSED.sub(r"\1", line))
    line = line[:1].upper() + line[1:]
    g = grade(tier) if tier else LITERAL
    if g == LITERAL and banned and any(banned(w) == MUTED for w in _WORD.findall(line.lower())):
        g = PLAIN                       # and the model, asked for PG-13's words, may have used its own
        line = _HAS_SEX.sub(lambda m: _MAKES_LOVE[m.group(1).lower()], line)
    if g == SOFT:
        line = soften(line)
    elif g == PLAIN:
        line = plainer(line)
    if g != LITERAL and any(r in BODY_REASONS for r in reasons or ()):
        line = _LYING.sub("", line)
    low = line.lower()
    words = _WORD.findall(low)
    if len(words) < MIN_WORDS:
        return None, "says nothing"
    if any(e in low for e in EMPTY_ANSWERS) or _NO_ANSWER.search(low):
        return None, "says nothing"
    # A sentence that hands the question back ("the viewer has chosen not to see this scene").
    if _ASKS_BACK.search(low):
        return None, "repeats the question"
    if any(r in ASKED_AS for r in reasons or ()):
        if any(w in LOVE_WORDS for w in words):
            return None, "tells an assault as love"
        if any(p.search(low) for p in _G_NEVER_BODY):
            return None, "describes a body"
    if any(w in SMUT_WORDS for w in words):
        return None, "describes a body"
    if any(w in LURID_WORDS for w in words) or any(ph in low for ph in LURID_PHRASES):
        return None, "dwells on an injury"
    if soft(tier) and any(w in G_WORDS for w in words):
        return None, "not for a G edition"
    if soft(tier) and (any(p.search(low) for p in _G_NEVER) or (
            any(r in BODY_REASONS for r in reasons or ())
            and any(p.search(low) for p in _G_NEVER_BODY))):
        return None, "not for a G edition"
    if g == PLAIN and any(w in PLAIN_WORDS for w in words):
        return None, "not for a PG edition"
    if any(w in CHILD_WORDS for w in words) and (
            any(r in BODY_REASONS for r in reasons or ())
            or child or any(w in PLAIN_BODY_WORDS for w in words)
            or any(w in WASHROOM_WORDS for w in words)):
        return None, "names a child"
    if banned and any(banned(w) for i, w in enumerate(words) if not (g == LITERAL and (
            w in SAID_AT_PG13 or w == "sexually" and "".join(words[i + 1:i + 2]).startswith("assault")))):
        return None, "prints a filtered word"
    # The same word four times running is a model stuck in a loop ("a box, a box, a box").
    for i in range(len(words) - 3):
        if len(words[i]) > 2 and words[i] == words[i + 2] and words[i + 1] == words[i + 3]:
            return None, "repeats itself"
    line = shorten(whole_clauses(line), limit, cut_off)
    if len(_WORD.findall(line.lower())) < MIN_WORDS:
        return None, "says nothing"
    return line[0].upper() + line[1:] + ".", ""


# --- the frames the model is shown -----------------------------------------------------------

def build_frame_command(ffmpeg, proxy, seconds, out_jpg):
    """PURE. One picture out of the scan's small copy. The proxy is SDR and 480 lines already, so
    there is nothing to tone-map. (A seek is not free: FRAME_READERS.)"""
    return [ffmpeg, "-v", "error", "-nostdin", "-y", "-ss", "%.3f" % max(0.0, float(seconds)),
            "-i", proxy, "-frames:v", "1", "-q:v", "3", out_jpg]


def frame_seconds(frame, rate):
    """PURE. Where `frame` of the FILM is in the proxy, in seconds. The proxy keeps the film's
    clock at a lower frame rate, so this is a time and not a frame number, and half a frame
    either way is the same picture to a description."""
    fps = _fps(rate)
    return int(frame) / fps if fps > 0 else 0.0


# Room for the sentence asked for (MAX_WORDS) and its full stop. MEASURED 2026-12-27 on Drive:
# at 48 a third of the answers stopped mid-clause.
MAX_NEW_TOKENS = 64


def worker_spec(spans, images, model_dir=MODEL_DIR, tier=None, gentle=False):
    """PURE. What the describing worker is asked: one item a span, its frames in order."""
    return {"model": model_dir, "max_new_tokens": MAX_NEW_TOKENS,
            "items": [{"id": s["id"], "images": list(images.get(s["id"]) or []),
                       "question": question(s.get("reasons"), len(images.get(s["id"]) or []),
                                            tier, s.get("words"), gentle=gentle)}
                      for s in spans or [] if images.get(s["id"])]}


# --- what was said before --------------------------------------------------------------------

def answer_key(span, tier=None, gentle=False):
    """PURE. One span's place in the cache: its frames and what was asked about them. Two
    tiers that ask the same question of a span share its answer (G and PG, of every span,
    since 2026-12-28); a different question (PG-13's of a violent span, G's gentle one)
    never reuses another's."""
    q = question(span.get("reasons"), len(span.get("frames") or []), tier, span.get("words"),
                 gentle=gentle)
    blob = "%s|%s" % (",".join(str(int(f)) for f in span.get("frames") or []), q)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def asked(ident):
    """PURE. The part of an identity() a RAW answer depends on: the model, its revision and
    how many frames a span shows it. NOT the wording (the "/w16" in it).

    What the model said of some frames depends on the model, the frames and the question,
    and the frames and the question are the answer's own key (answer_key). A wording change
    that only screens or cuts an answer differently asks the same question, so its answers
    are still the model's; one that changes the question has another key by itself.
    MEASURED 2026-12-28: WORDING 16 (where a line is cut, what G may show) asked not one
    new question, and would have had the model describe both films' 586 spans again, on a
    graphics card the handheld's other work was holding. The edition's identity still
    carries the wording (identity, pass2.describing): its LINES are different."""
    return "/".join(p for p in str(ident or "").split("/") if not re.match(r"^w\d+$", p))


def load_answers(path, ident=None):
    """{key: raw answer} kept from an earlier run of THIS model (asked), else {}."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {}
    if doc.get("schema") != SCHEMA or asked(doc.get("identity")) != asked(ident or identity()):
        return {}
    got = doc.get("answers")
    return dict(got) if isinstance(got, dict) else {}


def save_answers(path, answers, ident=None):
    part = path + ".part"
    with open(part, "w") as f:
        json.dump({"schema": SCHEMA, "identity": ident or identity(), "answers": answers}, f)
    os.replace(part, path)


# --- the clause that names the violence ------------------------------------------------------
# What is done to somebody, in any of its forms, the softened ones included (at G "kills" has
# already become "hurts" by the time a line is fitted).
_SOFT_DOES = r"hurts|harms|injures|wounds"
_ACT = re.compile(r"\b(?:%s|%s|%s|%s|hurt|harmed|injured|wounded)\b"
                  % (_HURT_DONE, _HURT_DOES, _HURT_DOING, _SOFT_DOES), re.I)
_ACT_DOES = re.compile(r"(?:%s|%s)\b" % (_HURT_DOES, _SOFT_DOES), re.I)
# Where a second thing starts: a comma (", then", ", and"), "and then", "then", and an "and"
# with a doing word straight after it.
_CLAUSE_BREAK = re.compile(r",\s*(?:and\s+)?(?:then\s+)?|\s+and\s+then\s+|\s+then\s+"
                           r"|\s+and\s+(?=(?:%s|%s)\b)" % (_HURT_DOES, _SOFT_DOES), re.I)
# A clause opening on one of these has a subject of its own ("then one shoots the other").
_OWN_SUBJECT = frozenset(("a", "an", "the", "one", "another", "he", "she", "they", "someone",
                          "somebody", "two", "three", "both"))
# Who a sentence can be about. A subject is only ever borrowed when it ends on one of these.
_PEOPLE = frozenset(("man", "woman", "person", "men", "women", "people", "driver", "someone",
                     "somebody", "figure", "gunman", "attacker", "officer", "guard"))


def act_clause(text):
    """PURE. The clause of `text` that names what is done to somebody, as a sentence of its
    own without its full stop, when the sentence opens on something else; None when it opens
    on the violence, names none, or the clause's subject cannot be told.

    ANY TIME THERE IS VIOLENCE THE LINE SAYS WHAT IT IS (user-dictated 2026-12-27). A line cut
    to fit its time was cut from the end, so "A man enters a room, then attacks another man
    with a tool." read "A man enters a room." for the three seconds the attack is black
    (MEASURED 2026-12-28 on Drive's motel scene; 1 of the 15 lines of that edition that name
    an act). The model puts what happens in order; the viewer needs the thing the screen is
    black for. A subject is borrowed from the opening clause only when it is plainly a person
    ("A masked man"), so the line can say less than the model did and never something else."""
    parts = [x.strip() for x in _CLAUSE_BREAK.split(text.rstrip(" .")) if x and x.strip()]
    if len(parts) < 2 or _ACT.search(parts[0]):
        return None
    for part in parts[1:]:
        if not _ACT.search(part):
            continue
        if part.split(" ", 1)[0].lower() in _OWN_SUBJECT:
            return part[0].upper() + part[1:]
        if _ACT_DOES.match(part):
            head = parts[0].split(" ")
            for k in range(min(4, len(head))):
                if head[k].lower().strip(",;:") in _PEOPLE:
                    return " ".join(head[:k + 1]) + " " + part
        return None
    return None


def fitted(text, limit):
    """PURE. A finished sentence in at most `limit` characters and still a sentence, or None.
    When the cut would take the violence out of a line that names it, the clause that names
    it is the one that is kept (act_clause)."""
    if len(text) <= limit:
        return text
    if limit < MIN_FIT_CHARS:
        return None
    body = shorten(text.rstrip("."), limit - 1)
    if _ACT.search(text) and not _ACT.search(body):
        act = act_clause(text)
        if act:
            kept = act if len(act) + 1 <= limit else shorten(act, limit - 1)
            if (len(kept) + 1 <= limit and _ACT.search(kept)
                    and len(_WORD.findall(kept.lower())) >= MIN_FIT_WORDS):
                return kept + "."
    if len(body) + 1 > limit or len(_WORD.findall(body.lower())) < MIN_FIT_WORDS:
        return None
    return body + "."


# --- a line that only says again what was just read --------------------------------------------

# A SCENE CUT BETWEEN TWO SHOTS SAYS EACH ONCE (MEASURED 2026-12-28 on Drive, 0:43:36 to
# 0:44:47: twelve lines that went A, B, A, B, each a word or two off the one two lines back;
# and "A man lies injured in a hallway." followed by "A man lies injured on the ground in a
# hallway."). Until then a line was held only against the line DIRECTLY before it, letter for
# letter. Now it is held against every line shown in the same black screen in the last
# REPEAT_SECONDS, and it is a repeat when it says nothing one of them did not: its words that
# carry news are in that line, in its order and all but side by side (nothing_new). In ORDER,
# because "a woman pushes a man" after "a man pushes a woman" is news with no new word in it.
# After REPEAT_SECONDS it may be said again: a black screen can run for minutes, and going
# back to where things stood is news by then.
REPEAT_SECONDS = 30.0

# Words that carry no news of their own. Not "up", "down" or "out": they change what a verb
# says. "Away", "ahead" and "forward" are what clean() leaves of a camera direction.
_NO_NEWS = frozenset((
    "a", "an", "the", "and", "then", "while", "as", "with", "in", "on", "at", "of", "to", "into",
    "onto", "from", "by", "near", "nearby", "toward", "towards", "before", "behind", "beside",
    "is", "are", "be", "being", "his", "her", "their", "its", "him", "them", "he", "she", "they",
    "it", "who", "that", "which", "another", "other", "one", "someone", "somebody", "person",
    "people", "forward", "ahead", "away", "there", "appearing", "appears", "seemingly"))
_UNDOUBLE = frozenset("bdgmnpt")

# A GUESS IS NOT NEWS. MEASURED 2026-12-28 on Drive's last scene (1:33:51 to 1:34:30): seven
# lines in forty seconds said a man looks up, each with another reading of his face
# ("seemingly calm and contemplative", "seemingly lost in thought", "seemingly in thought or
# contemplation"). The question says "never guess"; a guess the model makes anyway is SHOWN
# (the first "appearing shocked or distressed" tells the plot something), it is only never
# the reason a line is said again. The clause runs from the guessing word to the next comma.
_GUESS = re.compile(r"[,;]?\s+(?:seemingly|apparently|appearing|appears|perhaps|possibly|"
                    r"presumably)\b[^,;.]*", re.I)
# One direction, two spellings.
_SAME_WORD = {"upward": "up", "upwards": "up", "downward": "down", "downwards": "down"}


def _stem(word):
    """A word without its ending, so "watching", "watches" and "watched" are one word and
    "drives" is "driving". Only ever compared with another stem."""
    w = word
    if w.endswith("ss"):
        pass
    elif w.endswith("es") and len(w) > 4:
        w = w[:-2]
    elif w.endswith("s") and len(w) > 3:
        w = w[:-1]
    for end in ("ing", "ed"):
        if w.endswith(end) and len(w) > len(end) + 2:
            w = w[:-len(end)]
            if len(w) > 2 and w[-1] == w[-2] and w[-1] in _UNDOUBLE:
                w = w[:-1]
            break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    return w


def _news_words(line):
    """The words of a line that carry news, in order."""
    said = _GUESS.sub("", (line or "").lower())
    return [_SAME_WORD.get(w, w) for w in _WORD.findall(said) if w not in _NO_NEWS]


def _news(line):
    """The words of a line that carry news, in order, as stems."""
    return [_stem(w) for w in _news_words(line)]


# How many words of the earlier line may stand between the words of the later one. One: "Three
# men stand outside a car, one inside" after "...outside a car, looking inside". More than
# that pairs a subject with somebody else's verb (MEASURED on Pulp Fiction, 1:35:39: "A man
# runs toward a person" read as a repeat of "A man walks across a street as others run").
_REPEAT_GAP = 1


def nothing_new(line, earlier):
    """PURE. Does `line` say nothing that `earlier` did not? True when the words of it that
    carry news stand in `earlier` in the same order and all but together (_REPEAT_GAP). A
    line with no such word is never a repeat: there is nothing to hold it by."""
    want, have = _news(line), _news(earlier)
    if not want:
        return False
    for at in range(len(have)):
        if have[at] != want[0]:
            continue
        i = at
        for w in want[1:]:
            i += 1
            while i < len(have) and have[i] != w:
                i += 1
            if i >= len(have):
                break
        else:
            if i - at + 1 - len(want) <= _REPEAT_GAP:
                return True
    return False


# PEOPLE WHO STAY AS THEY ARE ARE DESCRIBED ONCE. MEASURED 2026-12-28 on Pulp Fiction: 1:58:21
# to 1:59:59 said twenty times that men stand in a kitchen with mugs, each time with the same
# words in another order ("Two men sip from mugs in a kitchen.", "A man holds a mug while
# speaking."), over talk that is heard; 1:39 to 1:41 said ten times that two men are restrained.
# nothing_new holds a line against ONE earlier line, in order, so each of them was news. A line
# in which nobody does anything (they stand, hold, look, talk, kiss, or are held) is held against
# ALL the lines read lately together: it is a repeat when every thing, place, kind of person and
# number in it was in one of them, and so was the kiss, or that they are held.
_STAYS = frozenset(_stem(w) for w in (
    "stand sit hold look watch observe speak talk converse chat gesture smile drink sip wait "
    "listen lean face remain stay nod pause").split())
_HELD = {"restrained": "restrained", "bound": "restrained", "tied": "restrained",
         "captive": "restrained", "gagged": "gagged"}
_TOGETHER = frozenset(_stem(w) for w in "kiss embrace hug cuddle".split())
# "Holds a blade toward a sheriff" is a threat.
_HELD_AT = re.compile(r"\bhold(?:s|ing)?\b.*\b(?:toward|towards|at|to|against|over)\b", re.I)
_SOMEONE = {"men": "man", "women": "woman", "people": "person", "others": "other"}
_WHOSE = frozenset(_PEOPLE | frozenset(("other", "others", "another", "who")))
# What a thing or a place stands after. A word that ends like a verb and stands after none of
# these is something somebody does.
_BEFORE_A_THING = frozenset(
    "a an the his her their its in on at of to into onto from by near with toward towards behind "
    "beside before inside outside two three four several some".split())


def _held_picture(line):
    """PURE. The things, places, people and numbers of a line in which nobody does anything
    but stay as they are; None when somebody does something, or nobody is in it."""
    if _HELD_AT.search(line or ""):
        return None
    toks = _WORD.findall(_GUESS.sub("", (line or "").lower()))
    seen, stays, before = set(), False, ""
    for w in toks:
        stem = _stem(w)
        if stem in _STAYS:
            stays = True
        elif stem in _TOGETHER or w in _HELD:
            stays = True
            seen.add(_stem(_HELD.get(w, w)))
        elif w not in _NO_NEWS:
            thing = before in _BEFORE_A_THING or _stem(before) in _STAYS
            if not thing and w not in _WHOSE and (before in _WHOSE
                                                  or re.search(r"(?:[^s]s|ing|ed)$", w)):
                return None
            seen.add(_stem(_SAME_WORD.get(w, _SOMEONE.get(w, w))))
        before = w
    return seen if stays and seen else None


def same_picture(line, earlier):
    """PURE. Does `line` only show people staying as the lines `earlier` already had them?"""
    held = _held_picture(line)
    if held is None:
        return False
    read = set()
    for e in earlier or []:
        read.update(_stem(_HELD.get(w, _SOMEONE.get(w, w))) for w in _news_words(e))
    return held <= read


# ON ONE BLACK SCREEN A LINE HAS TO NAME SOMETHING NONE BEFORE IT HAD (2026-12-29). MEASURED on the first whole
# episode: a screen of three minutes over talk that is heard had 36 lines of a man in a headset, a gesture and a meeting,
# each with one word of the three moved, and Drive's 1:04:22 told six times in 26 s that a man comes down some stairs to a
# woman. Somebody, a thing, a place, a number or an act is new. How it is done, a thing under another name and which of
# them walks up to the other are not. After NOTHING_UP_SECONDS without a line anything may be said again.
NOTHING_UP_SECONDS = 25.0
_ALIKE = dict((_stem(w), to) for to, ws in (
    ("walk", "walk come go step enter leave approach descend ascend move cross pass exit arrive return head"),
    ("crude", "crude crudely rude rudely obscene obscenely vulgar vulgarly"), ("vr", "vr virtual reality"),
    ("woman", "woman women lady female"), ("man", "man men guy male gentleman"), ("car", "car vehicle automobile"),
    ("gun", "gun pistol handgun revolver firearm"), ("phone", "phone cellphone smartphone telephone"),
    ("stair", "stairs staircase stairway stairwell steps")) for w in ws.split())
_NOT_NEW = frozenset(_stem(w) for w in (
    "during other inside outside up down out off over around together still again also where when what both each all left right middle front back side "
    "use wear put make show react discuss have has seem begin start continue try see focus appear engage turn set place "
    "headset gear goggles device scene image view moment something thing frame conversation "
    "dimly lit dark dimmed bright small large big long short tall wooden metal white black red blue green serious quiet "
    "calm intent intently close closely various different").split())
# What happens fast is told by the lines of the last seconds alone (nothing_new).
_HAPPENS = re.compile(r"\b(?:run|flee|chas|fall|collaps|crash|escap|hid|scream|cry|cri|jump|climb|crawl|drag|push|pull|shov|slap|carr|grab|throw|drop|break|fight)\w*\b", re.I)


def _told_of(line):
    """PURE. Everybody and everything a line names, and what they do, one name for each."""
    stems = (_stem(_SAME_WORD.get(w, _HELD.get(w, _SOMEONE.get(w, w)))) for w in _news_words(line))
    return set(_ALIKE.get(w, w) for w in stems if w not in _STAYS and w not in _NOT_NEW and not (w.endswith("ly") and len(w) > 4 and w not in _ALIKE))


def all_known(line, told):
    """PURE. Does a line name nobody and nothing that is not in `told` (what the lines of its black screen had)?"""
    return not (_HAPPENS.search(line) or names_violence(line) or _VIOLENT_WORDS.search(line) or _ENDS.search(line)) and _told_of(line) <= told


# What a G edition cannot show of a plain answer and the gentle question was written to avoid:
# a body, sex, a drug, a drink. Not an injury dwelt on ("says so without mentioning blood" is
# where the model turned an attack into help), and not an answer that says nothing.
GENTLE_AFTER = ("describes a body", "not for a G edition")


def wants_gentle(span, raw, banned=None, tier=None):
    """PURE. Is this span to be asked G's gentle question? Only at G, only when its plain
    answer `raw` is one a G edition cannot show (GENTLE_AFTER), and never a violent span or an
    assault: "say only that they kiss" is no way to tell one."""
    if not soft(tier) or raw is None or violent(_asked_about(span.get("reasons"))) \
            or any(r in ASKED_AS for r in span.get("reasons") or ()):
        return False
    text, why = clean(raw, span.get("reasons"), banned, tier=tier)
    return not text and why in GENTLE_AFTER


# BESIDE WHAT VIDANGEL SAYS OF A SCENE (told.py) THE MODEL ONLY ADDS. MEASURED 2026-12-29 on Drive,
# its lines against VidAngel's sentences of the same seconds: a drowning was "A person swims out to
# sea at night.", surgery on a man's arm "A mechanic works on a car engine with tools." and "A man
# uses a fork to eat meat.", and "A man strikes a woman with a pole." of a scene in which nobody
# does. What it is good at is who is there and where. So while a sentence of
# VidAngel's holds, a line of the model's is shown for those two alone (adds), and an act of
# violence VidAngel, who marks every one, did not mark there is not told at all (names_violence).
_COMES_GOES = re.compile(
    r"\b(?:(?:walk|run|enter|leave|exit|arrive|approach|return|follow|flee|escape|crawl|climb|descend|"
    r"drive|step|rush|hurr|chase|carr|drag|hide|jump|fall|collapse|embrace|hug|get)(?:s|es|ies|y)?"
    r"|(?:open|close)s? (?:an?|the) \w+|(?:hand|give)s? (?:an?|the|him|her|them|something|money|over)"
    r"|picks? (?:\w+ )?up)\b", re.I)
_VIOLENT_WORDS = re.compile(
    r"\b(?:%s|blood\w*|corpse|dead|gunfire|restrain\w*|struggl\w*|fights?|fighting|threat\w*|"
    r"point(?:s|ing)? (?:an?|the|his|her)|aim(?:s|ing)?|strike|attack|beat|kick|shoot|stab|punch|hit)\b"
    % _WEAPON, re.I)


def names_violence(text):
    """PURE. Does a line of the model's tell of an act of violence?"""
    return bool(_ACT.search(text or "") or re.search(
        r"\b(?:to|and|or) (?:strike|attack|beat|kick|shoot|stab|punch|hit|hurt|choke)\b", text or "", re.I))


def adds(text, known=None):
    """PURE. Does a line of the model's add to what VidAngel says of the same seconds: somebody
    comes, goes or falls, or people are somewhere this black screen has not named (`known`)?
    Never anything violent, never a thing with nobody in the sentence, and never what somebody
    does with a thing."""
    words = set(_WORD.findall((text or "").lower()))
    if not words & (_PEOPLE | {"couple"}) or _VIOLENT_WORDS.search(text) or names_violence(text):
        return False
    if _COMES_GOES.search(text) or _ENDS.search(text):
        return True
    return bool(_somewhere(text) - (known or set())) and (
        _held_picture(text) is not None or bool(re.search(r"\b(?:sit|lie|rest|lean)s?\b", text, re.I)))


# Somewhere the story can be. Not "a room" or "a doorway", which tell nobody anything.
_PLACES = (r"(?:elevator|garage|parking (?:lot|garage)|bathroom|bedroom|kitchen|diner|restaurant|shop|"
           r"store|bar|hallway|street|road|hospital|office|warehouse|basement|house|apartment|motel|"
           r"hotel|beach|alley|yard|truck|van|helicopter|staircase|corridor|cafe|pool|shower|forest|"
           r"woods|desert|field|train|church|prison|cell|bridge|rooftop|lobby|gym|school|theater|"
           r"casino|station|airport|barn|tunnel|cave)")
# VidAngel says somebody is dead or out cold.
_OUT_COLD = re.compile(r"^(?:A|An|Someone)\b.*\b(?:lies|lie|is) (?:dead|unconscious|still)\b", re.I)
# How something ends for somebody.
_ENDS = re.compile(r"\bl(?:ies|ie|ying) (?:motionless|still|unconscious)\b"
                   r"|\b(?:walk|run|drive|get|move)s? away\b|\b(?:leave|flee|escape)s?\b", re.I)
_SOMEWHERE = re.compile(
    r"\b(?:in|inside|into|on|outside|at|beside|near|behind) (?:an?|the|his|her|their) (?:[a-z]+ ){0,2}?"
    r"(%s|car|taxi|bus|boat|plane|bed|floor|ground|pavement|stairs|vehicle)\b" % _PLACES, re.I)


def _somewhere(text):
    """PURE. The places a line names."""
    return set(m.group(1).lower() for m in _SOMEWHERE.finditer(text or ""))


_WHERE_IT_IS = re.compile(
    r"\b(into|in|inside|on|outside) (an?) ((?:(?!and\b|of\b)[a-z]+ ){0,1}?)(%s)\b" % _PLACES, re.I)


def where_seen(event, spans, answers, tier=None):
    """PURE. " in an elevator": where an act VidAngel tells of happens, or "". Only from a line in
    which the model saw an act too, in the same seconds: two that agree on what happens are
    looking at the same thing. Which place it is, is what most of its lines there call it; two
    named as often as each other are none."""
    if not names_violence(event["text"]) or _WHERE_IT_IS.search(event["text"]):
        return ""
    found, agreed = {}, False
    for s in spans or []:
        if int(s["end_frame"]) <= event["from"] or int(s["start_frame"]) >= event["to"]:
            continue
        raw = (answers or {}).get(answer_key(s, tier)) or ""
        for m in _WHERE_IT_IS.finditer(_first_sentence(raw)):
            agreed = agreed or names_violence(raw)
            found.setdefault(m.group(4).lower(), []).append(" %s %s %s%s" % (
                "in" if m.group(1).lower() == "into" else m.group(1).lower(), m.group(2).lower(),
                m.group(3).lower(), m.group(4).lower()))
    best = sorted(found.values(), key=len, reverse=True)
    if not agreed or len(best) > 1 and len(best[0]) == len(best[1]):
        return ""
    return max(sorted(set(best[0])), key=best[0].count)


_AND_NO_MORE = re.compile(r"(?:,? who|, which| and) do(?:es)? not get up again$")


def _with_place(text, where):
    """PURE. A line with where it happens: "A man is hurt in an elevator and does not get up again."."""
    text = text.rstrip(".")
    m = _AND_NO_MORE.search(text)
    return "%s%s%s." % (text[:m.start()], where, m.group(0)) if m else text + where + "."


def _placed(told, spans, answers, banned, tier, fps):
    """PURE. VidAngel's lines with the place put to the first that has none, where there is time."""
    out, had = [], set()
    for e in told or []:
        e = dict(e)
        if e.get("text") and e["stretch"] not in had and fps > 0:
            where = where_seen(e, spans, answers, tier)
            if where:
                text, _why = clean(_with_place(e["text"], where), e.get("reasons"), banned, tier=tier)
                room = (e["end_frame"] - e["start_frame"]) / fps
                need = captions.read_seconds(len(text or ""))
                if text and where.strip() in text and need <= room:
                    e["text"] = text
                    e["least"] = max(e["least"], e["start_frame"] + int(-(-need * fps // 1)))
                    had.add(e["stretch"])
        out.append(e)
    return out


def _free(start, end, taken):
    """PURE. The longest part of [start, end) that none of `taken` ([(lo, hi)]) has."""
    parts = [(start, end)]
    for lo, hi in taken:
        parts = [p for a, b in parts for p in ((a, min(b, lo)), (max(a, hi), b)) if p[1] > p[0]]
    return max(parts, key=lambda p: p[1] - p[0]) if parts else (start, start)


# How much later than its own seconds a line of the model's may come up, for one of VidAngel's.
LATE_SECONDS = 3.0
# A black screen that has said nothing for so long may say who stands where.
QUIET_SECONDS = 8.0


# WHICH WAY SOMEBODY GOES CANNOT BE SEEN ON STILLS (2026-12-29): the model had a man enter the shop he comes out of. So a
# line of ITS says where they are. What VidAngel wrote is somebody who watched.
_INSIDE = r"(?:\w*room|kitchen|hallway|corridor|tent|tunnel|cave|pool|water|lobby|basement|stairwell|cell|garage|apartment|cabin|office|parking lot)"
_OUTSIDE = r"(?:shop|store|building|house|home|door|doorway|gate|entrance|restaurant|bar|diner|hotel|motel|church|hospital|school|warehouse|barn|club|" \
           r"station|shed|theater|bank|residence|facility|structure|car|vehicle|truck|van|bus|train|plane|aircraft|helicopter|taxi|cab|elevator|lift)"
_GOES = re.compile(r"(?<!to )\b(enter|exit|leave|leav)(s|ing)? ((?:an?|the|his|her|their|another) (?:(?!%s\b|%s\b)[\w'-]+ ){0,3}?(?:(%s)|%s))\b(?! (?:door|seat|key))"
                   r"(?: (?:through|from|via) (?:an?|the|its) (?:[\w'-]+ ){0,2}?\w+(?=[,.]|$| and | as | while ))?" % (_INSIDE, _OUTSIDE, _INSIDE, _OUTSIDE), re.I)


def stands(raw):
    """PURE. An answer of the model's with nobody entering or leaving a place: "A man is at a shop."."""
    def put(m):
        be = {"s": "is ", "ing": ""}.get((m.group(2) or "").lower(), "are ")
        return "%s%s %s" % (be, "in" if m.group(4) else "at", m.group(3))
    if not isinstance(raw, str):
        return raw
    said = _GOES.sub(put, raw)
    return said if said == raw else re.sub(r" (?:alone )?inside(?=[.,]|$)", "", said)


def notes(spans, answers, banned=None, tier=None, rate=None, told=None):
    """PURE. ([note], dropped). A note is a span with its screened sentence: {"id",
    "start_frame", "end_frame", "text"}. `dropped` counts the answers that are not shown, by
    reason.

    ONE LINE A SPAN, IN ITS OWN TIME, ONE AFTER ANOTHER (user-dictated 2026-12-27: "it should
    be sequential, a description shouldn't last more than 5 seconds"). A line never takes a
    neighbour's time and neighbours are never joined into one long line, which is what held
    a sentence up for 16 s before that day. A span that would only say again what a line of
    the same black screen said in the last REPEAT_SECONDS shows nothing (nothing_new): the
    reason stays up alone until there is something new to say.

    With `rate`, EVERY NOTE CAN BE READ IN THE TIME IT IS UP (captions.read_seconds; whatever
    else is read in the span, its "lead", is read first). A sentence too long for its span is
    cut at a clause (fitted); failing that it is not shown. And no note is up for more than
    MAX_SECONDS whatever the span it was handed.

    `told` (told.events) is what VidAngel says happens in these black screens, already in its
    time. IT COMES FIRST: its lines are shown as they are, with the place the model saw the same
    act in (where_seen); a line of the model's gets the time they leave, and only for what it
    adds (`adds`, `names_violence`)."""
    fps = _fps(rate) if rate else 0.0
    told = _placed(told, spans, answers, banned, tier, fps)
    lines = [e for e in told if e.get("text")]
    # A line of VidAngel's has the seconds it takes to read; what is left of its five is the
    # model's if it has something to add (how it ends: "a woman watches").
    taken = [(e["start_frame"], e["least"]) for e in lines]
    out, dropped = [], {}

    def drop(why):
        dropped[why] = dropped.get(why, 0) + 1

    # What the viewer has read in THIS black screen: (the frame it came up at, the line as
    # shown). Another black screen starts from nothing. Which black screen a span is in is
    # the span's own "stretch" (plan), NOT whether it touches the span before it: MEASURED
    # 2026-12-28 on Drive, 7 pairs of spans of one black screen do not touch (a shot too
    # short for a line lies between), and each gap wiped what had been read, so 0:43:33 to
    # 0:44:47 said one line three times. A span with no "stretch" (a plan made before that
    # day) is still told apart by touching.
    # The model names somebody young in one span of a scene of a body, and in the next calls the same one "a woman":
    # nothing it says of that black screen is shown.
    silent = set(s.get("stretch", s["id"]) for s in spans or [] if any(r in BODY_REASONS for r in s.get("reasons") or ()) and any(
        names_young((answers or {}).get(answer_key(s, tier, gentle=again))) for again in (False, True)))
    read, black_until, black_from, screen = [], None, None, None
    waiting = list(lines)
    known = {}                         # {black screen: the places its lines have named}
    named, last = {}, {}               # {black screen: what its lines have told of}, {black screen: when one was last up}

    def tell(until):
        """VidAngel's lines that come up before `until`, into what is shown."""
        while waiting and (until is None or waiting[0]["start_frame"] < until):
            e = waiting.pop(0)
            out.append(dict((k, e[k]) for k in ("id", "start_frame", "end_frame", "text")))
            if until is not None:
                out[-1]["end_frame"] = min(out[-1]["end_frame"], until)
    for s in spans or []:
        start, end = int(s["start_frame"]), int(s["end_frame"])
        here = s.get("stretch")
        if (here != screen) if here is not None else (start != black_until):
            read, black_from = [], start
        black_until, screen = end, here
        if s.get("stretch", s["id"]) in silent:
            drop("names a child")
            continue
        raw = (answers or {}).get(answer_key(s, tier))
        if raw is None:
            drop("not described")
            continue
        raw = stands(raw)
        text, why = clean(raw, s.get("reasons"), banned, tier=tier)
        if not text and wants_gentle(s, raw, banned, tier):
            # G's second question, asked because the plain answer cannot be shown (ensure).
            again = (answers or {}).get(answer_key(s, tier, gentle=True))
            if again is not None:
                text, why = clean(stands(again), s.get("reasons"), banned, tier=tier)
        if not text:
            drop(why)
            continue
        shown = text
        over = [e for e in told if e["from"] < end and e["to"] > start]
        if over and names_violence(text):
            drop("VidAngel marks no such thing there" if not any(e.get("text") for e in over)
                 else "VidAngel says it")
            continue
        beside = any(e.get("act") for e in over)
        if beside and not (adds(text, known.get(here)) or _held_picture(text) is not None
                           and start - max([here or 0] + [b for a, b in taken if a <= start])
                           >= QUIET_SECONDS * fps and not _VIOLENT_WORDS.search(text)
                           and set(_WORD.findall(text.lower())) & _PEOPLE):
            drop("adds nothing to what VidAngel says")
            continue
        if any(_OUT_COLD.search(e.get("text") or "") for e in over) and _held_picture(text) is not None \
                and not re.search(r"\b(?:two|three|several|another|others?)\b|\bl(?:ies|ie|ying)\b", text, re.I):
            drop("VidAngel says otherwise")    # one person, and VidAngel says that one is dead
            continue
        if taken and fps > 0:
            lo, hi = _free(start, end, taken)
            if (hi - lo) / fps < LEAST_SECONDS and beside and _ENDS.search(text):
                # How it ends may come up later than its own seconds, never sooner: Drive 1:12:39,
                # a woman sees what was done in the elevator while the line that says it is up.
                lo = max([start] + [b for a, b in taken if a < end and b > start])
                hi = min([int(over[-1]["until"]), lo + int(MAX_SECONDS * fps)]
                         + [a for a, _b in taken if a >= lo])
                if lo - end > LATE_SECONDS * fps:
                    hi = lo
            if (hi - lo) / fps < LEAST_SECONDS:
                drop("VidAngel's line is up")
                continue
            start, end = lo, hi
        if fps > 0:
            end = min(end, start + int(MAX_SECONDS * fps))
            room = (end - start) / fps - captions.read_seconds(int(s.get("lead") or 0))
            shown = fitted(text, captions.chars_for(room))
            if shown and shown != text and beside and not adds(shown, known.get(here)):
                shown = None                   # what it added was cut away
            if not shown:
                drop("no time to read")
                continue
            read = [r for r in read if start - r[0] < REPEAT_SECONDS * fps]
        if lines:
            read = sorted(set(read) | set((e["start_frame"], e["text"]) for e in lines
                                          if e["stretch"] == here and abs(e["start_frame"] - start)
                                          < REPEAT_SECONDS * (fps or 1.0)))
        if any(nothing_new(shown, r[1]) for r in read) or same_picture(shown, [r[1] for r in read]):
            drop("says nothing new")
            continue
        screen_of = here if here is not None else black_from
        for e in lines:
            if e["stretch"] == here and e["start_frame"] <= start:
                named.setdefault(screen_of, set()).update(_told_of(e["text"]))
                last[screen_of] = max(last.get(screen_of, 0), e["end_frame"])
        if fps > 0 and screen_of in named and start - last[screen_of] < NOTHING_UP_SECONDS * fps and all_known(shown, named[screen_of]):
            drop("names nothing new on this black screen")
            continue
        named.setdefault(screen_of, set()).update(_told_of(shown))
        last[screen_of] = max(last.get(screen_of, 0), end)
        read.append((start, shown))
        known.setdefault(here, set()).update(_somewhere(shown))
        if taken and fps > 0:
            least = captions.read_seconds(len(shown) + int(s.get("lead") or 0))
            taken.append((start, start + int(-(-max(LEAST_SECONDS, least) * fps // 1))))
            if out and out[-1]["id"].startswith(NOTE_PREFIX):
                out[-1]["end_frame"] = min(out[-1]["end_frame"], start)
        tell(start)
        out.append({"id": s["id"], "start_frame": start, "end_frame": end, "text": shown})
    tell(None)
    return out, dropped


def digest(note_rows):
    """PURE. What the described pixels depend on, for the segment cache: which frames say what."""
    blob = "\n".join("%d|%d|%s" % (int(n["start_frame"]), int(n["end_frame"]), n["text"])
                     for n in note_rows or [])
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


FETCH_HINT = "run worker/lib/fetch_describer.py with the worker's Python"


def model_ready(model_dir=MODEL_DIR):
    """(ok, why). The model is files in the repo; this says whether they are all there, each
    at the size its manifest gives. Sizes only: the checksums are fetch_describer's to prove,
    once, and hashing 9 GB before every render would cost a minute to learn nothing new."""
    doc = manifest(model_dir)
    if doc is None:
        return False, "the describing model is not in %s (no %s): %s" % (
            model_dir, MANIFEST, FETCH_HINT)
    missing = []
    for f in doc["files"]:
        try:
            if os.path.getsize(os.path.join(model_dir, f["name"])) != int(f["bytes"]):
                missing.append(f["name"])
        except (OSError, KeyError, TypeError, ValueError):
            missing.append(str((f or {}).get("name") if isinstance(f, dict) else f))
    if missing:
        return False, "the describing model in %s is not whole (%s): %s" % (
            model_dir, ", ".join(missing[:4]) + (" and %d more" % (len(missing) - 4)
                                                 if len(missing) > 4 else ""), FETCH_HINT)
    return True, ""


# What the model needs on the card besides its own weights: the frames it is shown and what it
# is working on. MEASURED 2026-12-27 on the Ally: 8.7 GB in use for 8.9 GB (decimal) of files.
CARD_ROOM_MIB = 1200
# A worker that fails with some answers given is asked for the rest: a card can fill up under
# it. One that fails with nothing new said has said all it will.
ASK_TRIES = 3


def card_need(doc):
    """PURE. The MiB of graphics memory the model in this manifest wants free."""
    total = 0
    for f in (doc or {}).get("files") or []:
        try:
            total += int(f["bytes"])
        except (KeyError, TypeError, ValueError):
            pass
    return total // (1024 * 1024) + CARD_ROOM_MIB


# Frames pulled from the proxy at once. MEASURED 2026-12-28 on the Ally, Pulp Fiction: one
# ffmpeg a frame takes 0.22 s (the proxy has a keyframe every 3 to 20 s, so a seek decodes up
# to 250 frames; "a seek costs milliseconds" was never true there) and, one after another, the
# film's frames came at 2 a second on a machine with fourteen threads idle.
FRAME_READERS = 4


def frame_path(work_dir, frame):
    """PURE. Where a frame's picture is kept."""
    return os.path.join(work_dir, "f%08d.jpg" % int(frame))


def read_frames(spans, rate, proxy, work_dir, ffmpeg, abort=None, on_frames=None,
                readers=FRAME_READERS):
    """({span id: [jpg, in order]}, why). Every frame the spans ask for, out of the proxy and
    into work_dir, each once, FRAME_READERS at a time. `why` is cancel.REASON when the film
    was stopped, else "". A frame that will not come out is left out of its span.

    `on_frames(n, total)` after each frame, read now or already there: this is a long step
    (live-caught 2026-12-28, Pulp Fiction: 2,007 s of black screens is some 1,900 frames, and
    the page read "describing what is behind the black screens | 0/None" for a quarter of an
    hour before the model was asked anything).

    ffmpeg writes into a `.part.jpg` that is renamed when it has finished well, so a frame cut
    off by a stop is never taken as read by the next run."""
    wanted, seen = [], set()
    for s in spans or []:
        for f in s.get("frames") or []:
            if int(f) not in seen:
                seen.add(int(f))
                wanted.append(int(f))
    total, done, lock, halted = len(wanted), [0], threading.Lock(), [False]

    def one(frame):
        if halted[0] or cancel.stopped(abort):
            halted[0] = True
            return
        jpg = frame_path(work_dir, frame)
        if not os.path.exists(jpg):
            part = jpg[:-len(".jpg")] + ".part.jpg"
            try:
                r = procs.run_capture(build_frame_command(
                    ffmpeg, proxy, frame_seconds(frame, rate), part), abort=abort)
            except Exception:               # a description is never a gate
                r = None
            if r is not None and r.aborted:
                halted[0] = True
            try:
                if (r is not None and not r.aborted and r.returncode == 0
                        and os.path.getsize(part) > 0):
                    os.replace(part, jpg)
                elif os.path.exists(part):
                    os.unlink(part)
            except OSError:
                pass
            if halted[0]:
                return
        with lock:
            done[0] += 1
            n = done[0]
        if on_frames is not None:
            try:
                on_frames(n, total)
            except Exception:
                pass

    if wanted:
        with ThreadPoolExecutor(max_workers=max(1, int(readers))) as pool:
            list(pool.map(one, wanted))
    if halted[0] or cancel.stopped(abort):
        return {}, cancel.REASON
    images = {}
    for s in spans or []:
        got = []
        for f in s.get("frames") or []:
            jpg = frame_path(work_dir, f)
            try:
                if os.path.getsize(jpg) > 0:
                    got.append(jpg)
            except OSError:
                pass
        images[s["id"]] = got
    return images, ""


TOO_SLOW = "that took too long to word"


def answered(path):
    """The ids the worker's file has an answer for; none where there is no file to read."""
    try:
        with open(path) as f:
            return set(r["id"] for r in json.load(f).get("results") or [])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def ensure(tracks, moments, shots, rate, proxy, work_dir, banned=None, abort=None,
           on_progress=None, model_dir=MODEL_DIR, ffmpeg=None, tier=None, busy=None,
           on_frames=None, told=None, too_slow=None, young=None):
    """([note], info). Every black stretch's sentence, asking the model only for spans it has
    not answered before (work_dir/describe.json). Never raises and never fails a render: `info`
    says what was asked, what was kept and, in "why", what stood in the way. `tier` is the
    edition's (G softens the lines). `on_frames(n, total)` while the spans' frames are read,
    `on_progress(n, total)` while the model answers.

    A G EDITION MAY ASK TWICE: every span the plain question, then the gentle one of the
    spans whose plain answer it cannot show (question, wants_gentle). `info["asked_gently"]`
    counts the second.

    `told` is what VidAngel says of these scenes (told.events). It needs no model: whatever
    stands in the model's way, its lines are shown.

    `too_slow(jobs)`: the answers nobody should word here, for it would take too long (linetime.py).
    `young`: the frames of the black screens the model is not asked about (told.quiet)."""
    spans = plan(tracks, moments, shots, rate, busy=busy, tier=tier, young=young, banned=banned)
    ident = identity(model_dir)
    info = {"spans": len(spans), "asked": 0, "asked_gently": 0, "kept": 0, "dropped": {},
            "why": "", "identity": ident, "told": len([e for e in told or [] if e.get("text")])}
    if not spans:
        out, info["dropped"] = notes([], {}, banned, tier, rate, told)
        info["kept"] = len(out)
        return out, info
    os.makedirs(work_dir, exist_ok=True)
    cache = os.path.join(work_dir, FILE_NAME)
    answers = load_answers(cache, ident)

    def keep(todo, path, gentle):
        """How many of `todo` the worker's file answers; each goes into `answers` and to disk."""
        with open(path) as f:
            said = json.load(f)
        by_id = dict((r["id"], r.get("text") or "") for r in said.get("results") or [])
        info["device"] = said.get("device")
        got = [s for s in todo if s["id"] in by_id]
        for s in got:
            answers[answer_key(s, tier, gentle=gentle)] = by_id[s["id"]]
        if got:
            save_answers(cache, answers, ident)
        return len(got)

    def ask(todo, gentle):
        """(why, stopped). Puts the model's answers for `todo` into `answers`; `why` is what
        stood in the way, `stopped` that the render was cancelled while the frames were read."""
        ok, why = model_ready(model_dir)
        if ok and not (proxy and os.path.exists(proxy)):
            ok, why = False, "the scan's small copy of the film is not there (%s)" % proxy
        if not ok:
            return why, False
        images, stopped = read_frames(todo, rate, proxy, work_dir, ffmpeg or versions.FFMPEG,
                                      abort=abort, on_frames=on_frames)
        if stopped:
            return stopped, True
        total = len(worker_spec(todo, images, model_dir, tier, gentle=gentle)["items"])
        info["asked_gently" if gentle else "asked"] = total
        spec_path, said_path = (os.path.join(work_dir, n) for n in ("spec.json", "said.json"))
        tries, stumbled, idle = 0, {}, 0
        while True:
            # A span the worker ended on goes to the end of the line, and after a second time is left out: until 2026-12-29 it
            # stood first in the next try, ended that too, and every span behind it stayed without a line.
            left = sorted((s for s in todo if answer_key(s, tier, gentle=gentle) not in answers and stumbled.get(s["id"], 0) < 2),
                          key=lambda s: stumbled.get(s["id"], 0))
            spec = worker_spec(left, images, model_dir, tier, gentle=gentle)
            if not spec["items"]:
                info["left_out"] = max(list(stumbled.values()) or [0]) >= 2
                return got if info["left_out"] else "", False
            with open(spec_path + ".part", "w") as f:
                json.dump(spec, f)
            os.replace(spec_path + ".part", spec_path)
            # Spans are numbered afresh every render, so an answer file left by an earlier run
            # would put its words on other scenes.
            if os.path.exists(said_path):
                os.unlink(said_path)
            hold, why = card.take(card_need(manifest(model_dir)), abort=abort)
            if hold is None:
                return why, why == cancel.REASON
            before = total - len(spec["items"])
            try:
                ok, got = worker.run_describe(
                    spec_path, said_path, abort=abort,
                    on_progress=on_progress and (lambda n, _t: on_progress(before + n, total)))
            finally:
                hold.release()
            new = 0
            if ok or os.path.exists(said_path):
                try:
                    new = keep(left, got if ok else said_path, gentle)
                except (OSError, ValueError, KeyError, TypeError) as e:
                    if ok:
                        return "the descriptions could not be read: %s" % e, False
            if ok:
                return "", False
            if got == procs.GAVE_WAY:
                continue                       # the session is waited out by card.take
            tries += 1
            on = next((i["id"] for i in spec["items"] if i["id"] not in answered(said_path)), None)
            stumbled[on] = stumbled.get(on, 0) + 1
            idle = 0 if new else idle + 1       # twice running with nothing said: it is not the span
            if got == cancel.REASON or idle >= 2 or tries >= ASK_TRIES:
                return str(got), False

    slow = set()

    def usable(gentle):
        """`answers` without what would take too long to word. What the model said stays on the disk as it was."""
        jobs = [{"text": answers.get(answer_key(s, tier, gentle=gentle)), "reasons": s.get("reasons") or [], "tier": tier} for s in spans]
        slow.update(too_slow(jobs) if too_slow else ())
        return dict((k, "" if v in slow else v) for k, v in answers.items()) if slow else answers

    todo = [s for s in spans if answer_key(s, tier) not in answers]
    if todo:
        info["why"], stopped = ask(todo, False)
        if stopped:
            return [], info
    read = usable(False)
    # One scene the model fails on costs only itself: the rest are still asked.
    if soft(tier) and (info.pop("left_out", False) or not info["why"]):
        again = [s for s in spans
                 if answer_key(s, tier, gentle=True) not in answers
                 and wants_gentle(s, read.get(answer_key(s, tier)), banned, tier)]
        if again:
            info["why"], stopped = ask(again, True)
            if stopped:
                return [], info
    info.pop("left_out", None)
    if soft(tier):
        read = usable(True)
    out, dropped = notes(spans, read, banned, tier, rate, told)
    if slow:
        dropped[TOO_SLOW] = len([s for s in spans if answers.get(answer_key(s, tier)) in slow
                                 or answers.get(answer_key(s, tier, gentle=True)) in slow])
    info["kept"], info["dropped"] = len(out), dropped
    return out, info
