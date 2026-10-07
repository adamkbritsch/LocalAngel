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


def commands_for(slots_and_tracks, active, rate, segment_start=0, captions_by_id=None,
                 frame_height=0):
    """PURE. [(seconds, command)] for the whole segment, ascending.

    Times are SEGMENT-RELATIVE because `-ss` before `-i` rebases output pts to ~0, and each uses
    the midpoint rule so it targets exactly one frame.

    Every track emits a show command at its first keyframe and a HIDE command at its end. The hide
    is not optional: a box that is never told to disappear stays painted for the rest of the
    segment, which is the most visible possible failure.

    `captions_by_id` maps a track's moment id to the caption pairs for it (see captions.commands_for).
    They are interleaved into the SAME sendcmd entry as the box's own show command, never a separate
    one at the same timestamp: the caption and the box it sits on must appear on the same frame, and
    two entries at one time are two chances to drift apart. Absent, the boxes are drawn exactly as
    before — an uncaptioned render is a supported state, and there is no font on every machine."""
    cmds = []
    for slot, track in slots_and_tracks:
        name = "drawbox@" + (BOX_LABEL % slot)
        keys = track.get("keyframes") or []
        cap = (captions_by_id or {}).get(track.get("id") or track.get("moment"))
        first = True
        if track.get("escalated_to_blackout"):
            # Full frame: w/h of 0 mean full width/height in drawbox.
            t = timing.sendcmd_seconds(int(track["start_frame"]), rate, segment_start)
            parts = ["%s x 0" % name, "%s y 0" % name, "%s w 0" % name, "%s h 0" % name,
                     "%s color black@1" % name]
            if cap:
                parts += ["%s %s" % (k, v) for k, v in cap]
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
                if cap and first:
                    parts += ["%s %s" % (kk, vv) for kk, vv in cap]
                cmds.append((t, ", ".join(parts)))
                first = False
        end = timing.sendcmd_seconds(int(track["end_frame"]), rate, segment_start)
        hide = ["%s w 1" % name, "%s h 1" % name, "%s color black@0" % name]
        if cap:
            slot_i = slot
            hide += ["%s %s" % (k, v) for k, v in captions_mod().hide_commands(slot_i)]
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


def bodymask_mod():
    import bodymask
    return bodymask


def captions_mod():
    """Imported lazily so masks stays importable on a machine with no font and no captions work."""
    import captions
    return captions


def build_mask_filter(tracks, active, rate, segment_start, segment_end, script_path,
                      moments=None, frame_height=0, character_by_id=None):
    """(filter_string, commands). The complete mask stage for one encode segment.

    Returns an empty filter when nothing is masked in this segment, so a clean segment costs no
    filter at all rather than an idle drawbox on every frame."""
    # Tracks that BEGIN inside this segment. A track that straddles segment_start is excluded here
    # and re-added by carry_over below — it used to satisfy both, so it was added twice and got two
    # drawbox instances drawing identical geometry. The pixels happened to agree, so the only symptom
    # was that the mid-shot-split path had never actually been exercised as designed (found
    # 2026-09-23).
    # WHOLE-BODY COVERS WITH THE FACE CUT OUT are drawn as the strips that tile the body around each
    # face, plus the detected parts on top (bodymask.expand). drawbox paints rectangles only.
    tracks = bodymask_mod().expand(tracks or [])
    inside = [t for t in (tracks or [])
              if segment_start <= int(t["start_frame"]) < segment_end]
    inside = inside + carry_over(tracks, segment_start)
    if not inside:
        return "", []
    slots = assign_slots(inside)
    n = max(s for s, _t in slots) + 1

    # THE CAPTION, when there is a font and something to say. Adam asked for it directly — "on the
    # top of black boxes, in white text, explain what's being blocked out ... this should clarify
    # plot stuff, not just saying 'breasts'" — and until now the whole composer was built, tested
    # and verified on pixels while nothing in the render ever called it. A feature that ships in
    # every sense except the one that matters.
    caps, text_chain = {}, ""
    by_id = {m.get("id"): m for m in (moments or []) if m.get("id")}
    if by_id and frame_height:
        cm = captions_mod()
        font = cm.font_path()
        if font:
            # One size per slot, small enough for EVERY box that slot carries in this segment.
            # It cannot be adjusted later: commanding drawtext's fontsize segfaults ffmpeg 8.0, so
            # the smallest requirement wins and a caption on a wide box is simply not as large as
            # it could have been. That is the cheap end of the trade.
            sizes = {}
            for slot, track in slots:
                mom = by_id.get(track.get("id") or track.get("moment"))
                if not mom:
                    continue
                keys = track.get("keyframes") or []
                if track.get("escalated_to_blackout") or not keys:
                    box_px = (0, 0, int(active[0]), int(active[1]))
                else:
                    k = keys[0]
                    box_px = to_pixels((k["x"], k["y"], k["w"], k["h"]), active)
                char = (character_by_id or {}).get(mom["id"]) or mom.get("character")
                peers = cm.peers_in_shot(mom, moments or [])
                text, _src = cm.caption_for(mom, 0.0, None, peers, char)
                want = cm.font_size(frame_height, box_px[3], box_px[2], text)
                sizes[slot] = min(sizes.get(slot, want), want)
                caps[mom["id"]] = cm.commands_for(
                    slot, mom, box_px, frame_height, peers=peers, character=char)
            text_chain = cm.build_text_chain(n, font, frame_height, sizes)

    cmds = commands_for(slots, active, rate, segment_start, captions_by_id=caps,
                        frame_height=frame_height)
    write_script(script_path, cmds)
    chain = build_filter_chain(n)
    if text_chain:
        chain = chain + "," + text_chain
    return "sendcmd=f=%s,%s" % (script_path, chain), cmds
