"""White text on the black box, saying what was removed — so a covered scene is not a mystery.

WHY, user-dictated 2026-09-23: "on the top of black boxes, in white text, explain what's being
blocked out (whether that's being blocked out via video or audio, or both); this should clarify plot
stuff, not just saying 'breasts'".

The second half is the hard half and it is not a rendering problem. A caption that says "breasts"
tells a viewer what was hidden and nothing about what HAPPENED, which is the thing they actually lose
when a scene goes black. Only a human who has seen the scene can write that, so:

  - a moment's own `caption` is used when it has one, verbatim, because that is the plot-aware
    sentence somebody wrote;
  - otherwise a MECHANICAL line is composed, which is honest about being mechanical: it says what was
    removed and by which means, never what the scene was about.

The mechanical fallback is deliberately not dressed up to look like the human version. A caption that
appears to explain the plot and does not is worse than one that plainly says "nudity covered, gunshot
muted" — the viewer can tell the difference between an edit and an explanation, and being lied to
about which one they are reading is the failure worth avoiding.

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
FALLBACK_FONTS = ("/System/Library/Fonts/Helvetica.ttc",
                  "/System/Library/Fonts/Supplemental/Arial.ttf")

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


def mechanical(moment, muted_seconds=0.0):
    """PURE. What was removed and how, when nobody has written a caption.

    Says nothing about the plot on purpose. A line that looks like an explanation and is not is worse
    than one that plainly admits to being an edit."""
    category = moment.get("category")
    word = CATEGORY_WORDS.get(category, category or "content")
    decision = moment.get("decision") or moment.get("suggested_decision")
    if decision == "blackout":
        how = "%s — picture blacked out" % word
    elif decision == "black_box":
        how = "%s covered" % word
    elif decision in ("mute", "bleep"):
        return "language muted"
    else:
        how = word
    if muted_seconds and muted_seconds > 0.05:
        how += "; %.0fs of sound muted" % muted_seconds
    return how[0].upper() + how[1:]


def caption_for(moment, muted_seconds=0.0):
    """PURE. (text, source). `source` is "written" or "mechanical", so the UI can show which."""
    written = (moment.get("caption") or "").strip()
    if written:
        return written, "written"
    return mechanical(moment, muted_seconds), "mechanical"


def font_size(frame_height, box_height_px=None):
    """PURE. Readable from a sofa, and never taller than the box it sits on.

    A caption that overflows its own box is worse than a small one: it lands on the picture, which is
    the thing the box exists to hide."""
    base = max(MIN_FONT, int(round(int(frame_height) * FONT_FRACTION)))
    if box_height_px:
        base = min(base, max(MIN_FONT, int(box_height_px * 0.5)))
    return int(base)


def position(box_px, size):
    """PURE. (x_expr, y_expr) centring the caption across the top of the box.

    Expressions, not numbers, because drawtext evaluates `x` per frame and knows `text_w` — so the
    text centres itself whatever its length, and `max` keeps a long caption from starting off the left
    edge of its own box."""
    x, y, w, _h = [int(round(v)) for v in box_px]
    pad = int(round(size * PAD_EM))
    return ("max(%d,%d+(%d-text_w)/2)" % (x + pad, x, w), "%d" % (y + pad))


def build_text_chain(slots, font, frame_height):
    """PURE. One hidden drawtext instance per mask slot, ready for sendcmd to address.

    Hidden with alpha 0 rather than empty text: an instance has to exist in the graph from the first
    frame for sendcmd to have something to talk to, and an empty-text drawtext still costs a
    measure-and-skip on every frame while alpha 0 short-circuits."""
    if not font:
        return ""
    size = font_size(frame_height)
    parts = []
    for i in range(max(0, slots)):
        parts.append("drawtext@%s=fontfile=%s:text='':fontcolor=white:fontsize=%d:x=0:y=0:alpha=0"
                     % (TEXT_LABEL % i, font, size))
    return ",".join(parts)


def commands_for(slot, moment, box_px, frame_height, muted_seconds=0.0):
    """PURE. [(what, value)] pairs for one moment's caption, to append to its sendcmd entry.

    Returned as pairs rather than a string so the mask builder can interleave them with its own box
    commands at the same timestamp — the caption and the box it sits on must appear on the same frame,
    and two entries at the same time are two chances to drift."""
    name = "drawtext@" + (TEXT_LABEL % slot)
    text, _source = caption_for(moment, muted_seconds)
    size = font_size(frame_height, box_px[3] if box_px else None)
    x, y = position(box_px or (0, 0, int(frame_height), 0), size)
    return [("%s text" % name, escape(text)),
            ("%s fontsize" % name, str(size)),
            ("%s x" % name, x),
            ("%s y" % name, y),
            ("%s alpha" % name, "1")]


def hide_commands(slot):
    """PURE. Put the caption away with its box."""
    name = "drawtext@" + (TEXT_LABEL % slot)
    return [("%s alpha" % name, "0")]
