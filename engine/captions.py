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

# Of the frame height. At 2160 this is 54 px — readable from a sofa without dominating a small box.
FONT_FRACTION = 0.025
MIN_FONT = 20
# Inset from the box's top-left, in multiples of the font size.
PAD_EM = 0.45

# What each category is called in a caption. Plain words, not label names: a viewer is not reading
# FEMALE_BREAST_EXPOSED.
CATEGORY_WORDS = {
    "nudity": "nudity",
    "violence": "graphic violence",
    "sexual": "a sex scene",
    "language": "language",
    "onscreen": "language on screen",
}

# VidAngel's own headings, in a viewer's words. A moment made from VidAngel's list carries the
# heading as its label and nothing finer (the free list names headings only), and until
# 2026-12-27 every one of them fell through to its SHELF: a kiss was captioned "Nudity", a
# medical scene "Graphic violence", and a word on a wall "Onscreen". The caption must not claim
# more than the evidence supports, so each heading says exactly what VidAngel filed it under.
VIDANGEL_WORDS = {
    "Sex": "a sex scene",
    "Nudity & Immodesty": "nudity",
    "Kissing": "kissing",
    "Graphic Violence": "graphic violence",
    "Non-graphic Violence": "violence",
    "Gore": "gore",
    "Medical & Body Process": "a medical or bodily scene",
    # Under a word heading, with the picture taken (segmap.ONSCREEN): written, or a gesture.
    "Profanity": "profanity on screen",
    "Blasphemy": "blasphemy on screen",
    "Racial & Bigoted Slurs": "a slur on screen",
    "Sexual Reference": "a sexual reference on screen",
    "Childish Language": "crude language on screen",
}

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


def subject_of(moment):
    """PURE. What a moment was filtered FOR, in a viewer's words ("graphic violence", "a sex
    scene"). The caption leads with it, and describe.py hands the same words to the model that
    says what is going on (user, 2026-12-27: "feed that model the reason the scene was cut")."""
    category = moment.get("category")
    labels = [moment.get("label")] + list(moment.get("also") or [])
    return VIDANGEL_WORDS.get(moment.get("label")) or CONCEPT_WORDS.get(moment.get("label")) \
        or label_phrase(labels) or CATEGORY_WORDS.get(category, category or "content")


def describe(moment, muted_seconds=0.0, muted_events=None, peers_in_shot=1, character=None):
    """PURE. What is under the box and what was muted, composed from the evidence on the map.

    Never claims more than the evidence supports, and never prints a muted word.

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

    subject = subject_of(moment)

    # Only for nudity. "Two people, a sex scene" reads badly, and for a graphic injury or a fight
    # the count is not the fact anybody wants — how many people are in a fight is not why the picture
    # went black.
    people = COUNT_WORDS.get(int(peers_in_shot or 1)) if category == "nudity" else None
    if people:
        subject = "%s, %s" % (people, subject)

    if decision == "blackout":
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
                character=None):
    """PURE. (text, source). `source` is "written" or "composed", so the UI can show which."""
    written = (moment.get("caption") or "").strip()
    if written:
        return written, "written"
    character = character or moment.get("character")
    return describe(moment, muted_seconds, muted_events, peers_in_shot, character), "composed"


def peers_in_shot(moment, moments):
    """PURE. How many approved visual moments share this one's shot — i.e. how many subjects.

    Real evidence already on the map, and the difference between "nudity covered" and "two people,
    nudity covered", which is most of what a viewer wants to know."""
    shot = moment.get("shot_id")
    if shot is None:
        return 1
    return max(1, sum(1 for m in moments or []
                      if m.get("shot_id") == shot and m.get("category") != "language"))


# Between two stacked lines, in multiples of the font size.
LINE_GAP_EM = 0.25
# A line wider than the picture is drawn smaller, but never smaller than this: below it nobody
# can read it from a sofa and the frame may as well clip it.
MIN_FIT_FONT = 14


def base_size(frame_height):
    """PURE. Readable from a sofa: 54 px on a 2160-line picture."""
    return max(MIN_FONT, int(round(int(frame_height) * FONT_FRACTION)))


def lines_for(tracks, moments):
    """PURE. {moment id: caption text} for every black screen that has something to say."""
    by_id = dict((m.get("id"), m) for m in moments or [] if m.get("id"))
    out = {}
    for t in tracks or []:
        mom = by_id.get(t.get("id") or t.get("moment"))
        if not mom:
            continue
        text, _src = caption_for(mom, 0.0, None, peers_in_shot(mom, moments or []),
                                 mom.get("character"))
        if text and text.strip():
            out[mom["id"]] = text.strip()
    return out


def worker_spec(texts, font, active, out_dir, size=None):
    """PURE. What the caption worker is asked to draw: each DISTINCT line once (a film says
    "Graphic violence — picture blacked out" forty times and needs it drawn once), at the size
    for this picture, no wider than the picture less its padding. `active` is (w, h, x, y).
    `size` overrides the caption size for text that is not a caption (the debug reel's cards)."""
    size = int(size) if size else base_size(active[1])
    pad = int(round(size * PAD_EM))
    distinct = sorted(set(t for t in (texts or {}).values() if t))
    return {"font": font, "size": size, "min_size": MIN_FIT_FONT,
            "max_width": max(1, int(active[0]) - 2 * pad), "dir": out_dir,
            "items": [{"id": "line%04d" % i, "text": t} for i, t in enumerate(distinct)]}


def layout(ids, texts, drawn, active):
    """PURE. [(text, x, y)] for the lines on one frame: centred across the top of the PICTURE
    (the active area, so the text sits inside the image on a letterboxed film), stacked in the
    order the filters began, one line per distinct sentence.

    `drawn` is {text: (w, h, size)} from the worker. A line it did not draw is left out."""
    aw, ah, ax, ay = [int(v) for v in active]
    size = base_size(ah)
    y = ay + int(round(size * PAD_EM))
    out, seen = [], set()
    for i in ids or ():
        text = (texts or {}).get(i)
        if not text or text in seen or text not in (drawn or {}):
            continue
        seen.add(text)
        w, h, used = drawn[text]
        out.append((text, ax + max(0, (aw - int(w)) // 2), y))
        y += int(h) + int(round(int(used or size) * LINE_GAP_EM))
    return out


def digest(texts, level):
    """PURE. What the caption pixels depend on, for the segment cache's identity: a reworded
    caption or a different brightness is a different picture."""
    import hashlib
    blob = "\n".join("%s|%s" % (k, v) for k, v in sorted((texts or {}).items()))
    return hashlib.sha256(("%d\n%s" % (int(level), blob)).encode("utf-8")).hexdigest()[:16]
