"""Turning approved tracks into an ffmpeg filter graph: labelled drawbox instances driven by sendcmd.

Verified on this machine 2026-09-22/23:

  - `drawbox` geometry is runtime-commandable (x, y, w, h, color, thickness all flagged `T`), and
    `sendcmd` drives it. Labelled instances are independently addressable — `drawbox@a` and
    `drawbox@b` from one script stepped at exactly the two predicted frames.
  - `drawbox` does NOT accept `n` in expressions ("Undefined constant ... 'n'"), so interpolating
    over frame number in-filter is impossible and sendcmd is the only scalable mechanism.
  - `color=black:t=fill` into yuv420p10le writes exactly Y=64, chroma=512 — limited-range 10-bit
    black, 0 nits under PQ. Mathematically exact, with no colour management involved, so nothing
    about HDR or Dolby Vision can shift it.
  - `w=0:h=0` means FULL WIDTH/HEIGHT, so a blackout is the same filter with no geometry.
  - sendcmd applies a command at the first frame whose pts >= T. Measured at T = 0.500000,
    0.499999, 0.480000 and 0.458334 — all four landed on frame 12 at 24 fps.

No intermediate mask video is generated. The earlier design rendered ProRes 4444 overlay clips;
drawbox does the same job inside the existing decode, exactly, and with nothing written to disk.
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
            cmds.append((t, "%s x 0, %s y 0, %s w 0, %s h 0, %s color black@1"
                         % (name, name, name, name, name)))
        else:
            for k in keys:
                px, py, pw, ph = to_pixels((k["x"], k["y"], k["w"], k["h"]), active)
                t = timing.sendcmd_seconds(int(k["frame"]), rate, segment_start)
                cmds.append((t, "%s x %d, %s y %d, %s w %d, %s h %d, %s color black@1"
                             % (name, px, name, py, name, pw, name, ph, name)))
        end = timing.sendcmd_seconds(int(track["end_frame"]), rate, segment_start)
        cmds.append((end, "%s w 1, %s h 1, %s color black@0" % (name, name, name)))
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


def build_mask_filter(tracks, active, rate, segment_start, segment_end, script_path):
    """(filter_string, commands). The complete mask stage for one encode segment.

    Returns an empty filter when nothing is masked in this segment, so a clean segment costs no
    filter at all rather than an idle drawbox on every frame."""
    # Tracks that BEGIN inside this segment. A track that straddles segment_start is excluded here
    # and re-added by carry_over below — it used to satisfy both, so it was added twice and got two
    # drawbox instances drawing identical geometry. The pixels happened to agree, so the only symptom
    # was that the mid-shot-split path had never actually been exercised as designed (found
    # 2026-09-23).
    inside = [t for t in (tracks or [])
              if segment_start <= int(t["start_frame"]) < segment_end]
    inside = inside + carry_over(tracks, segment_start)
    if not inside:
        return "", []
    slots = assign_slots(inside)
    n = max(s for s, _t in slots) + 1
    cmds = commands_for(slots, active, rate, segment_start)
    write_script(script_path, cmds)
    chain = build_filter_chain(n)
    return "sendcmd=f=%s,%s" % (script_path, chain), cmds
