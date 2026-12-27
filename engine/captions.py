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

VERIFIED ON PIXELS 2026-09-23: driven from the same sendcmd script as the boxes, a captioned box
measured 97.5% black with 1.4% near-white text inside it, appearing on exactly the intended frame and
gone on the intended frame. Every option this needs — text, x, y, fontsize, fontcolor, alpha — carries
drawtext's `T` commandable flag, so the caption rides the mask's own keyframe stream and needs no
second mechanism.

A COMMA IN THE TEXT WOULD BREAK sendcmd, whose own syntax separates commands with commas, and a
semicolon would end the entry. Single-quoting makes both safe, which is what lets a caption be a real
sentence rather than a keyword — verified on pixels with a caption containing both characters. Only
the quote and the backslash are escaped; escaping the commas too was the first version and it printed
literal backslashes on screen.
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

TEXT_LABEL = "t%d"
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


def escape(text):
    """PURE. `text` as a single sendcmd argument.

    sendcmd separates commands with commas and terminates entries with semicolons, so an UNQUOTED
    caption containing either is parsed as syntax. Single-quoting is what makes them safe — verified
    on pixels with a caption containing both — so only the quote character itself and the backslash
    need escaping, and in that order: backslashes first, or the escape of the quote gets escaped
    again. Escaping the commas as well was the first version, and it put literal backslashes on
    screen."""
    s = str(text or "")
    s = s.replace("\\", "\\\\").replace("'", "\\'")
    return "'%s'" % s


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

    labels = [moment.get("label")] + list(moment.get("also") or [])
    subject = CONCEPT_WORDS.get(moment.get("label")) or label_phrase(labels) \
        or CATEGORY_WORDS.get(category, category or "content")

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


# Mean advance width of a glyph in the system sans face, as a fraction of the em. Measured by
# rendering: a 30-px caption of 34 characters occupied ~478 px, which is 0.469 em per character.
# 0.52 is used rather than the measured mean so a caption of mostly wide glyphs still fits.
GLYPH_EM = 0.52


def font_size(frame_height, box_height_px=None, box_width_px=None, text=None):
    """PURE. Readable from a sofa, and never larger than the box it sits on — in EITHER dimension.

    A caption that overflows its own box is worse than a small one: it lands on the picture, which is
    the thing the box exists to hide. The height cap alone did not achieve that. Rendered at 640x360
    with a 288-px-wide box, "Lucy Whitmore — bare chest covered" ran to 478 px and spilled a third of
    its length onto the picture beside the mask — the exact failure this docstring already claimed to
    prevent, and it had never been rendered to check.

    Width is estimated rather than measured, because drawtext only knows `text_w` at evaluation time
    and the size has to be chosen before the filter is built. The estimate is deliberately
    pessimistic (see GLYPH_EM), and it only ever makes the caption SMALLER, so being wrong costs
    legibility rather than coverage."""
    base = max(MIN_FONT, int(round(int(frame_height) * FONT_FRACTION)))
    if box_height_px:
        base = min(base, max(MIN_FONT, int(box_height_px * 0.5)))
    if box_width_px and text:
        pad = 2 * int(round(base * PAD_EM))
        room = max(1, int(box_width_px) - pad)
        fit = int(room / max(1, len(text) * GLYPH_EM))
        base = min(base, max(1, fit))
    return int(max(1, base))


def position(box_px, size):
    """PURE. (x_expr, y_expr) centring the caption across the top of the box.

    Expressions, not numbers, because drawtext evaluates `x` per frame and knows `text_w` — so the
    text centres itself whatever its length, and `max` keeps a long caption from starting off the left
    edge of its own box."""
    x, y, w, _h = [int(round(v)) for v in box_px]
    pad = int(round(size * PAD_EM))
    return ("max(%d,%d+(%d-text_w)/2)" % (x + pad, x, w), "%d" % (y + pad))


def build_text_chain(slots, font, frame_height, sizes=None):
    """PURE. One hidden drawtext instance per mask slot, ready for sendcmd to address.

    Hidden with alpha 0 rather than empty text: an instance has to exist in the graph from the first
    frame for sendcmd to have something to talk to, and an empty-text drawtext still costs a
    measure-and-skip on every frame while alpha 0 short-circuits.

    THE SIZE IS FIXED HERE AND NEVER COMMANDED. Commanding drawtext's `fontsize` to a value other
    than the one the graph was built with SEGFAULTS ffmpeg 8.0 — measured directly on 2026-09-24:
    built 20 commanded 20 renders, built 20 commanded 15 exits 139 with a 48-byte file. The option
    carries the `T` flag and looks commandable, which is how it got commanded in the first place.
    `sizes` therefore carries one size per slot, chosen by the caller to fit every box that slot
    will hold in this segment, and commands_for deliberately emits no fontsize at all."""
    if not font:
        return ""
    parts = []
    for i in range(max(0, slots)):
        size = (sizes or {}).get(i) if isinstance(sizes, dict) else (
            sizes[i] if sizes and i < len(sizes) else None)
        size = int(size or font_size(frame_height))
        parts.append("drawtext@%s=fontfile=%s:text='':fontcolor=white:fontsize=%d:x=0:y=0:alpha=0"
                     % (TEXT_LABEL % i, font, size))
    return ",".join(parts)


def commands_for(slot, moment, box_px, frame_height, muted_seconds=0.0,
                 muted_events=None, peers=1, character=None):
    """PURE. [(what, value)] pairs for one moment's caption, to append to its sendcmd entry.

    Returned as pairs rather than a string so the mask builder can interleave them with its own box
    commands at the same timestamp — the caption and the box it sits on must appear on the same frame,
    and two entries at the same time are two chances to drift."""
    name = "drawtext@" + (TEXT_LABEL % slot)
    text, _source = caption_for(moment, muted_seconds, muted_events, peers, character)
    size = font_size(frame_height,
                     box_px[3] if box_px else None,
                     box_px[2] if box_px else None,
                     text)
    x, y = position(box_px or (0, 0, int(frame_height), 0), size)
    # The x/y VALUES are expressions and the centring one contains a comma — sendcmd's own command
    # separator — so they are quoted exactly like the text is. Without this the graph failed to
    # initialise with "No command specified in interval #0, command #8", which is a long way from
    # naming a comma (caught by rendering at 4K, 2026-09-23).
    # NO fontsize command. Commanding it to a value other than the built one segfaults ffmpeg 8.0
    # (measured: built 20, commanded 15, exit 139). `size` is still computed because the caller
    # needs it to build the instance at the right size and to place the text.
    return [("%s text" % name, escape(text)),
            ("%s x" % name, "'%s'" % x),
            ("%s y" % name, "'%s'" % y),
            ("%s alpha" % name, "1")]


def hide_commands(slot):
    """PURE. Put the caption away with its box."""
    name = "drawtext@" + (TEXT_LABEL % slot)
    return [("%s alpha" % name, "0")]
