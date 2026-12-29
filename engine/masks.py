"""Box geometry for a covered REGION: slots, pixels, and the command list a box was driven by.

NOT IN THE RENDER SINCE 2026-12-27. A filter is the whole screen now, and the frames it covers
are swapped in by number (engine/framepipe.py, which records why the filters went: `drawbox`
takes 8-bit video only, so every frame of a re-encoded stretch lost two bits, covered or not).
The box of a written word (wordbox.py, 2026-12-29) is painted there as well, not by anything here.
`build_mask_filter`, the entry point pass2 called, is gone with its caption hook; do not wire a
drawbox back into the decode. What remains is the geometry other modules still read:
`to_pixels` (maskqc: where a box lands) and the slot/command helpers the propagation tests use
as their witness of when a box steps.

What was verified on this machine 2026-09-22/23, kept because the measurements are still true:

  - `drawbox` geometry is runtime-commandable (x, y, w, h, color, thickness all flagged `T`), and
    `sendcmd` drives it. Labelled instances are independently addressable.
  - `drawbox` does NOT accept `n` in expressions ("Undefined constant ... 'n'").
  - `w=0:h=0` means FULL WIDTH/HEIGHT.
  - sendcmd applies a command at the first frame whose pts >= T.
  - (WRONG, corrected 2026-12-27: "`color=black:t=fill` into yuv420p10le writes exactly Y=64" —
    the black was exact, but the frame reached drawbox as 8-bit and left it as 8-bit.)
"""

import timing

BOX_LABEL = "m%d"


def concurrency(tracks):
    """PURE. The maximum number of tracks visible at once — how many drawbox instances are needed.

    Allocated from the peak rather than per-track, because every instance costs a filter in the
    graph whether or not it is drawing, and a graph with one per moment would be enormous on a
    film with hundreds."""
    edges = []
    for t in tracks or []:
        edges.append((int(t["start_frame"]), 1))
        edges.append((int(t["end_frame"]), -1))
    peak = cur = 0
    for _frame, delta in sorted(edges):
        cur += delta
        peak = max(peak, cur)
    return peak


def assign_slots(tracks):
    """PURE. [(slot_index, track)] — pack tracks into the fewest reusable drawbox instances.

    A slot is free again once its track has ended, so twenty sequential moments share one instance
    rather than needing twenty."""
    out = []
    free_at = []                      # free_at[i] = frame at which slot i becomes available
    for t in sorted(tracks or [], key=lambda x: int(x["start_frame"])):
        start = int(t["start_frame"])
        slot = None
        for i, when in enumerate(free_at):
            if when <= start:
                slot = i
                break
        if slot is None:
            free_at.append(0)
            slot = len(free_at) - 1
        free_at[slot] = int(t["end_frame"])
        out.append((slot, t))
    return out


def to_pixels(box, active):
    """PURE. A box normalised to the ACTIVE PICTURE AREA -> integer pixels in the full frame.

    Takes the active area rather than the frame so a letterboxed film's boxes land on the picture
    and not on the bars."""
    aw, ah, ax, ay = active
    x, y, w, h = box
    return (int(round(ax + x * aw)), int(round(ay + y * ah)),
            max(1, int(round(w * aw))), max(1, int(round(h * ah))))


def build_filter_chain(slots, hidden="0"):
    """PURE. The drawbox chain for `slots` instances, all initially hidden.

    Hidden means zero-size, NOT absent: an instance has to exist in the graph from the start so
    sendcmd has something to address, and `w=0` would mean FULL WIDTH rather than nothing — which
    is why the hidden state is an explicit 1x1 off-picture box instead."""
    parts = []
    for i in range(max(0, slots)):
        parts.append("drawbox@%s=x=0:y=0:w=1:h=1:color=black@0:t=fill" % (BOX_LABEL % i))
    return ",".join(parts)


def commands_for(slots_and_tracks, active, rate, segment_start=0):
    """PURE. [(seconds, command)] for the whole segment, ascending.

    Times are SEGMENT-RELATIVE because `-ss` before `-i` rebases output pts to ~0, and each uses
    the midpoint rule so it targets exactly one frame.

    Every track emits a show command at its first keyframe and a HIDE command at its end. The hide
    is not optional: a box that is never told to disappear stays painted for the rest of the
    segment, which is the most visible possible failure."""
    cmds = []
    for slot, track in slots_and_tracks:
        name = "drawbox@" + (BOX_LABEL % slot)
        keys = track.get("keyframes") or []
        if track.get("escalated_to_blackout"):
            # Full frame: w/h of 0 mean full width/height in drawbox.
            t = timing.sendcmd_seconds(int(track["start_frame"]), rate, segment_start)
            parts = ["%s x 0" % name, "%s y 0" % name, "%s w 0" % name, "%s h 0" % name,
                     "%s color black@1" % name]
            cmds.append((t, ", ".join(parts)))
        else:
            for k in keys:
                t = timing.sendcmd_seconds(int(k["frame"]), rate, segment_start)
                if k.get("hidden"):
                    # A body strip not needed at this frame (bodymask.expand): the face it framed has
                    # left, so fewer strips tile the body. Hidden the same way a track ends.
                    cmds.append((t, ", ".join(["%s w 1" % name, "%s h 1" % name,
                                               "%s color black@0" % name])))
                    continue
                px, py, pw, ph = to_pixels((k["x"], k["y"], k["w"], k["h"]), active)
                parts = ["%s x %d" % (name, px), "%s y %d" % (name, py),
                         "%s w %d" % (name, pw), "%s h %d" % (name, ph),
                         "%s color black@1" % name]
                cmds.append((t, ", ".join(parts)))
        end = timing.sendcmd_seconds(int(track["end_frame"]), rate, segment_start)
        hide = ["%s w 1" % name, "%s h 1" % name, "%s color black@0" % name]
        cmds.append((end, ", ".join(hide)))
    return sorted(cmds, key=lambda c: c[0])


def carry_over(tracks, segment_start):
    """PURE. Tracks already active when a segment opens, with the box they hold at that frame.

    Only needed when a shot ran past the segment ceiling and had to be split mid-shot — normally
    every segment boundary is a shot cut and no moment spans one. Without this, a mask that began
    in the previous segment would simply not be drawn in this one."""
    out = []
    for t in tracks or []:
        if int(t["start_frame"]) >= segment_start or int(t["end_frame"]) <= segment_start:
            continue
        keys = t.get("keyframes") or []
        if not keys:
            # A BLACKOUT HAS NO KEYFRAMES AND THAT IS NOT A REASON TO DROP IT. pass2.track_for emits
            # exactly this shape — empty keyframes, escalated_to_blackout — for a reviewer's blackout
            # and for a box approved where nothing localised. Requiring a keyframe to carry meant a
            # blackout straddling a mid-shot split simply STOPPED at the split and the remainder of
            # its span played unmasked. That is the worst case of all: a blackout is chosen precisely
            # when the content is known to be there and could not be localised.
            clone = dict(t)
            clone["start_frame"] = segment_start
            out.append(clone)
            continue
        held = None
        for k in keys:
            if int(k["frame"]) <= segment_start:
                held = k
        if held is None and keys:
            held = keys[0]
        if held is not None:
            clone = dict(t)
            clone["keyframes"] = [dict(held, frame=segment_start)] + \
                                 [k for k in keys if int(k["frame"]) > segment_start]
            clone["start_frame"] = segment_start
            out.append(clone)
    return out


def write_script(path, commands):
    """sendcmd's file format: one `TIME command;` per line."""
    with open(path, "w") as f:
        for seconds, cmd in commands:
            f.write("%.6f %s;\n" % (seconds, cmd))
    return path
