"""Pass 2: render the approved film. Every unmasked pixel comes back out untouched.

This is the half that ships a file, so it is the half that has to be paranoid. The contract is
inherited verbatim from Visionary's dvcap (user-dictated): THERE IS NO UNCAPPED FALLBACK and no
degraded success. RPU missing, encode error, frame-count mismatch, Dolby Vision lost — any of them
fails the stage and ships nothing, because a misaligned file IS the broken file and it would look
fine right up until the moment it didn't.

The shape of a run:

    approved moments -> tracks -> per-segment frame swap (framepipe) -> native-DV x265
                                -> E-AC3 audio with the approved mutes -> mkvmerge -> verify

Three things do the load-bearing work:

  1. A covered frame is swapped by its number (framepipe.cover_runs), so a black screen may run over as
     many pieces of the film as it likes.
  2. Covering does not change the frame count, so the source's own RPU lines up one-to-one and never
     needs regenerating. No Dolby Vision analysis is done at all.
  3. Frame numbers, not seconds, everywhere. Seeks and mute spans all come off the same rational rate
     through the same midpoint helper.

Resume goes by the piece (piece_name): each finished one is named by a checksum of everything it is
made from, the frames put into it included, so a render takes over the very pieces it would make and
no others. A picture joined from pieces of another set of decisions is the kind of bug that produces
a file that is correct for 90 minutes and wrong for ten.
"""

from __future__ import print_function

import argparse
import functools
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

import batch
import boxqc
import cancel
import captions
import channels
import cleanword
import cutlist
import describe
import dialogue
import edgeqc
import framepipe
import lexicon
import linetime
import lineword
import listened
import longmute
import maskqc
import muteqc
import muteword
import plan as plan_mod
import probe
import procs
import progress
import render
import segmap
import shots as shots_mod
import spoken
import stages
import sidecars
import shotsound
import soundfill
import subtitles
import texttracks
import timing
import told
import versions
import voices
import worker

SCRATCH = os.path.expanduser("~/expurgate-scratch")

# The peak ceiling, inherited from Visionary's MEASURED SHIELD direct-play limit rather than
# recomputed. The filtered edition's audio is E-AC3 640k, so on paper it leaves ~7 Mbps more
# headroom than the TrueHD stream this number was measured against — that headroom is deliberately
# not spent. The 80 Mbps ceiling was measured on the whole muxed stream, and the only number
# actually proven to direct-play is this one.
VIDEO_CAP_MBPS = versions.DV_STREAM_CEILING_MBPS - versions.TRUEHD_HEADROOM_MBPS

# THE WHOLE SCREEN, AND NOTHING SMALLER (user-dictated 2026-12-27: "get rid of any selective
# 'black out' settings ... it should just be muted fully and blacked out, or just blacked out").
# Both decisions black the full picture for the moment's span; the second also silences every
# speaker. Neither removes a frame. A word that is seen may have a box in its place (2026-12-29:
# boxes_by_frame, below), and nothing else may.
MASK_DECISIONS = ("blackout", "blackout+mute")
FULL_MUTE_DECISIONS = ("blackout+mute",)
MUTE_DECISIONS = ("mute", "bleep")


def _say(msg):
    print(msg, flush=True)


# ---- pure selection and planning ---------------------------------------------------------

# The only kinds of moment a black screen is ever made for (user-dictated 2026-12-28: "the
# picture should never black out when the only trigger is a swear word"). A list of what MAY
# be blacked, where this used to be "anything that is not language": for one day a swear word
# reached the map under a category of its own (segmap.ONSCREEN) and that test let it through.
# "seen" (2026-12-29) is a word that is WRITTEN in the picture and was looked for there (seen.py).
PICTURE_CATEGORIES = ("nudity", "violence", "sexual", "seen")


def approved_visual(sm):
    """PURE. Moments Adam approved for a visual mask, in frame order.

    `skip` and `doesnt_count` are both absent here on purpose: skip is not implemented as a render
    action (the whole premise is that the story keeps playing) and doesn't-count means exactly what
    it says."""
    return sorted([m for m in sm.get("moments") or []
                   if m.get("category") in PICTURE_CATEGORIES
                   and m.get("decision") in MASK_DECISIONS],
                  key=lambda m: int(m["start_frame"]))


def approved_mutes(sm):
    """PURE. Moments Adam approved for silencing, in frame order.

    `bleep` is accepted and rendered as a mute: a tone would have to be mixed at the source's
    sample rate and channel layout, and a mute is the behaviour that was actually specified.

    The category guard is not symmetry for its own sake — it is the other half of a live-caught
    failure. approved_visual filtered on category and this did not, so a `mute` written onto a
    nudity moment was dropped by the mask path and accepted here: 16.7 seconds of dialogue silenced,
    the nudity fully visible, and the film reporting ready (found 2026-09-23)."""
    return sorted([m for m in sm.get("moments") or []
                   if m.get("category") == "language"
                   and m.get("decision") in MUTE_DECISIONS],
                  key=lambda m: int(m["start_frame"]))


def _sound_only(m):
    return isinstance(m.get("vidangel"), dict) and bool(m["vidangel"].get("sound_only"))


def word_mutes(sm):
    """PURE. The approved mutes that are WORDS. A stretch whose sound alone VidAngel takes
    under a scene heading rides in the same lane (vidalign.sound_seeds) and is a scene
    (sound_off): as a word it would be filled like one, and be held to that by the gate."""
    return [m for m in approved_mutes(sm) if not _sound_only(m)]


def sound_off(sm):
    """PURE. The moments themselves that full_mute_moments makes spans of."""
    full = [m for m in approved_visual(sm) if m.get("decision") in FULL_MUTE_DECISIONS]
    full += [m for m in approved_mutes(sm) if _sound_only(m)]
    return sorted(full, key=lambda m: int(m["start_frame"]))


# A scrap of a scene between two others is no scene: nothing can be listened to in it.
SHORTEST_SCENE_S = 1.0


def remade_scenes(sm, rate):
    """PURE. [(start_s, end_s, kind)]: the parts of this film's scenes that are given a sound
    of their own (dialogue.remade says which scenes and what). Muted scenes, and the
    violent ones that play. Each moment of the film is in one at most, and in the strictest: a
    sex scene ("sex+violent" where another lies over it), then any OTHER scene that is muted (a
    drug scene nobody speaks in: its people go, and what is violent, and its room stays; user,
    2026-12-28: "I want every mute covered with an audio thing"), then a violent scene that
    is muted, then one that plays. Under SHORTEST_SCENE_S it is left to room tone (soundfill).
    A violent one in which the list tells of a gun (dialogue.gun_told) has True after its kind.
    Where no shot may be heard (no_shots) every one but a plain sex scene has that and then what stands for a shot
    in it: ((start_s, end_s, name), ...) of the moments that tell of one (shotsound.stands_for). The chooser's answers
    are in the map as sm["chosen"]["shots"], {moment id: name} (shot_questions says what it is asked)."""
    off = [(m, dialogue.remade(m)) for m in sound_off(sm)]
    played = mute_spans([m for m in approved_visual(sm) if m.get("decision") == dialogue.SOUND_ON
                         and dialogue.remade(m) == "violent"], rate)
    muted = mute_spans([m for m, kind in off if kind == "violent" or dialogue.violent_beside(m)], rate)
    other = mute_spans([m for m, kind in off if kind is None], rate)
    taken, out = [], []
    for kind, spans in (("sex", mute_spans([m for m, k in off if k == "sex"], rate)),
                        ("other", other), ("violent", muted), ("violent", played)):
        for a, b in soundfill.silent_spans(spans, [(p, q, "") for p, q in taken]):
            both = kind == "sex" and any(p < b and a < q for p, q in other + muted + played)
            if b - a >= SHORTEST_SCENE_S:
                out.append((a, b, "sex+violent" if both else kind))
        taken = taken + spans
    chosen = (sm.get("chosen") or {}).get("shots") or {}
    guns = sorted(s + (shotsound.stands_for(m, chosen.get(m.get("id"))),) for m in sm.get("moments") or [] if dialogue.gun_told(m)
                  for s in mute_spans([m], rate))
    quiet, rows = no_shots(sm), []
    for a, b, kind in sorted(out):
        mine = tuple(g for g in guns if g[0] < b and a < g[1])
        gun = kind == "violent" and bool(mine)
        rows.append((a, b, kind) + ((gun, mine) if quiet and kind != "sex" else (True,) if gun else ()))
    return rows


def no_shots(sm):
    """PURE. Is no gunshot heard in this edition, not even a soft one? As its map says (plan.no_shots); one from
    before that was written there goes by its plan and its level."""
    own = sm.get("no_shots")
    return own if isinstance(own, bool) else plan_mod.no_shots(sm.get("plan"), sm.get("tier"))


def shot_questions(sm):
    """PURE. What the chooser is asked of the sounds: [{"id", "start_frame", "end_frame", "told", "answers"}] of each black
    screen whose list tells of a shot, where none may be heard. "told": VidAngel's sentences that tell of it; "answers":
    shotsound.answers, today's first."""
    return [{"id": m.get("id"), "start_frame": m["start_frame"], "end_frame": m["end_frame"], "told": dialogue.goes_off(m),
             "answers": shotsound.answers(m)} for m in approved_visual(sm) if dialogue.gun_told(m)] if no_shots(sm) else []


def remade_frames(sm, rate, filled_by):
    """[(lo, hi)] frames: remade_scenes as the reason line needs them (captions.lines_for),
    before the sound is made. `filled_by` is filling()'s answer. Empty when no scene can be
    given a sound here: the fill is off or its model absent, or nothing can listen to one."""
    if not filled_by:
        return []
    fps = captions._fps(rate)
    return [(int(round(a * fps)), int(round(b * fps))) for a, b, kind, *_gun in remade_scenes(sm, rate)
            if not soundfill.unmakeable(kind)]


def full_mute_moments(sm):
    """PURE. The picture moments decided "black screen AND muted", in frame order.

    Returned as moment-shaped dicts so they become spans through the one span builder
    (mute_spans) rather than a second path. These are FULL mutes — every speaker, not just the
    dialogue channel a spoken word takes — because the sound here is the moment itself (a caption
    said "[moans]", or nobody speaks and nothing said is lost): dialogue.py makes that call from
    the film's subtitles, and it is the ONLY thing that mutes a picture moment. The older
    pairing rule (a mask "earning" event mutes from an audio classifier) is no longer consulted:
    a moment decided plain `blackout` keeps all of its sound, as its decision says.

    AND THE SOUND-ONLY TAGS (2026-12-27): where VidAngel takes the sound and leaves the picture
    under a SCENE heading (vidalign.sound_seeds — a moan off screen, a scream), the moment is in
    the mute lane with nothing to black out, and it is every speaker for the same reason: the
    sound is the content, and it is not a word sitting in the dialogue speaker."""
    return [{"category": "language", "label": "blackout", "decision": "mute",
             "start_frame": int(m["start_frame"]), "end_frame": int(m["end_frame"]),
             "paired_with": m.get("id")}
            for m in sound_off(sm)]


def mute_spans(moments, rate):
    """PURE. Approved mutes -> merged [(start_seconds, end_seconds)] for the audio filter.

    Frame a covers [a/fps, (a+1)/fps), so a span of frames [a, b) is [a/fps, b/fps) in seconds —
    the frame MIDPOINT rule that governs video does not apply here, because audio is not sampled
    at frame boundaries and a midpoint would clip the first and last half-frame of every word.

    Merged because ffmpeg evaluates every `volume=enable=` in the chain on every sample, and two
    adjacent words are two filters where one would do."""
    r = timing.parse_rate(rate)
    if r is None:
        return []
    spans = []
    for m in moments or []:
        lo = float(int(m["start_frame"]) / r)
        hi = float(int(m["end_frame"]) / r)
        if hi > lo:
            spans.append((lo, hi))
    spans.sort()
    out = []
    for lo, hi in spans:
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def approved_cut_masks(sm):
    """PURE. Moments that need the mask filter painted in CUT mode (V3): the non-language
    MASK_DECISIONS moments PLUS the `cut+mask` ones, which carry a mask but are removed by
    the cut, so the ordinary approved_visual would drop them and the surviving kept span
    would ship unmasked. The mask rides the same encode pass as the cut, which is why its
    frames stay ORIGINAL-domain — encode_segment slices the source there (docs/VIDANGEL.md
    "V3"). `skip`/`doesnt_count` are absent for the same reasons approved_visual drops them."""
    keep = MASK_DECISIONS + ("cut+mask",)
    return sorted([m for m in sm.get("moments") or []
                   if m.get("category") in PICTURE_CATEGORIES
                   and m.get("decision") in keep],
                  key=lambda m: int(m["start_frame"]))


def cut_mute_spans(moments, kept, total_frames, rate):
    """PURE. Approved mutes -> merged [(start_seconds, end_seconds)] on the CUT timeline.
    The frame-domain remap has to interpose BEFORE mute_spans' frames->seconds conversion
    (the remap is exact integer arithmetic; see cutlist.remap_spans), so this is the
    moments' frame spans run through cutlist.remap_spans and THEN the same seconds
    conversion and merge mute_spans does. Risk 5 (docs/VIDANGEL.md): an implementation
    that forgets the shift returns un-shifted seconds, and the test_pass2 test that
    asserts the shifted value fails on it.
    Fully-removed mutes vanish; straddling ones shrink — remap_spans guarantees one
    output span per input span."""
    r = timing.parse_rate(rate)
    if r is None:
        return []
    spans = []
    for m in moments or []:
        try:
            a, b = int(m["start_frame"]), int(m["end_frame"])
        except (KeyError, TypeError, ValueError):
            continue
        if b > a:
            spans.append((a, b))
    out = []
    for a, b in cutlist.remap_spans(spans, kept, total_frames):
        lo, hi = a / r, b / r
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


# THE KEYFRAME INDEX IS KEPT (live-caught 2026-12-27). Finding where a 44 GB film can be joined
# without re-encoding reads the whole file: 6 minutes on Drive (2011), at one core, before the
# first segment. A render that is run again (a refused gate, a restart) asked the same question
# of the same bytes every time. The answer depends on nothing but the file and the three numbers
# that turn a timestamp into a frame, so it is saved beside the segments under exactly those.
KEYFRAMES_NAME = "keyframes.json"


def keyframes_identity(sm, rate, time_base, start_time):
    """PURE. What a saved keyframe index belongs to. The fingerprint is the file (its size and a
    hash of its bytes); the rest is how its timestamps were read."""
    return {"fingerprint": str(sm.get("fingerprint") or ""), "rate": str(rate),
            "time_base": str(time_base), "start_time": str(start_time)}


def load_keyframes(path, identity):
    """The saved index for exactly this file, or None. Unreadable, for another file, empty, or
    not a list of frame numbers is None: scanning again is only slow, while a wrong index would
    join the picture at a frame that is not a keyframe."""
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not identity.get("fingerprint") or d.get("identity") != identity:
        return None
    kf = d.get("keyframes")
    if not isinstance(kf, list) or not kf:
        return None
    if any(type(k) is not int or k < 0 for k in kf):
        return None
    return kf


def save_keyframes(path, identity, kf):
    """Atomic. A failure to save costs the next render its six minutes and nothing else."""
    if not kf or not identity.get("fingerprint"):
        return False
    try:
        with open(path + ".part", "w") as f:
            json.dump({"identity": identity, "keyframes": list(kf)}, f)
        os.replace(path + ".part", path)
        return True
    except (OSError, TypeError, ValueError):
        return False


def track_for(moment, rate=None, stride=None):
    """PURE. One approved picture moment -> the WHOLE SCREEN for its span.

    There is no partial cover (user-dictated 2026-12-27): no tracked rectangle, no body cover,
    and no face holes cut out of the black — "screen must be fully blacked out". The track keeps
    the shape the mask builder and the pixel gate already read (`escalated_to_blackout` is the
    one key masks.commands_for looks at), so a full-screen moment renders and is verified by the
    path that has always handled blackouts. `rate`/`stride` are accepted and unused: every
    caller still passes them."""
    return {"id": moment.get("id"), "label": moment.get("label"),
            "start_frame": int(moment["start_frame"]), "end_frame": int(moment["end_frame"]),
            "keyframes": [], "escalated_to_blackout": True,
            "escalation_reason": "the whole screen"}


def build_tracks(sm, stride=None):
    """PURE. Every approved picture moment's full-screen track, in frame order. A hand-edited
    box stored on a moment by an older review is NOT honoured: there are no boxes any more."""
    rate = (sm.get("media") or {}).get("rate")
    return [track_for(m, rate, stride) for m in approved_visual(sm)]


def boxes_by_frame(sm):
    """PURE. {frame: [(x0, y0, x1, y1), ...]}, what is painted black on which frame of the film, in its own pixels: a box that
    goes with a word that is written there (wordbox.py, 2026-12-29). The one cover that is not the whole screen. It is no
    black screen to anything here: no frame is swapped, no reason is written on it and its subtitles stay. In a film with
    pieces cut out it would be on the wrong frame, but nothing makes one any more (segmap.modernise)."""
    out = {}
    for m in sorted(sm.get("moments") or [], key=lambda m: int(m["start_frame"])):
        for n, some in enumerate(segmap.boxes_of(m) or []):
            out.setdefault(int(m["start_frame"]) + n, []).extend(some)
    return out


def whole_screen_instead(map_path, refused):
    """The box gate refused these frames ([[first, end]]): each card whose box is on one of them, or right beside it, is the
    whole black screen from now on, in the film's map as it is on the disk. How many that are."""
    sm, why = segmap.load(map_path)
    mine = [m for m in (sm.get("moments") or [] if why == "loaded" else []) if segmap.boxes_of(m)
            and any(a <= m["end_frame"] and b >= m["start_frame"] for a, b in refused)]
    for m in mine:
        m.update(decision="blackout", decision_source="box gate")
        del m["boxes"]
    if mine:
        segmap.save(sm, map_path, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    return len(mine)


def boxes_within(boxes, a, b):
    """PURE. Those of the piece [a, b), by the piece's own count of frames (framepipe.switch)."""
    return dict((f - a, some) for f, some in boxes.items() if a <= f < b)


def touched_spans(sm, tracks):
    """PURE. Merged [(start_frame, end_frame)] of everything that is painted: these black screens and the boxes. What lies
    outside may be the film's own packets."""
    return mask_spans(list(tracks or []) + [m for m in sm.get("moments") or [] if segmap.boxes_of(m)])


def decisions_digest(sm):
    """PURE. A stable digest of everything that changes the rendered pixels.

    Deliberately excludes buckets, confidences and notes: re-running Pass 1 with a different
    threshold changes all three without changing a single approved mask, and a digest that moved
    would throw away hours of finished segments for nothing.

    Since 2026-12-27 a mask is the WHOLE SCREEN for its moment's span, so the span and the
    decision are all the geometry there is. The boxes, bodies, faces and hand-drawn keyframes
    this used to fold in (found 2026-09-23: a re-scan moved every box while the digest stood
    still, and old segments kept old masks) no longer reach a pixel, and keeping them here
    would re-encode a film because a detector moved a rectangle nobody paints.

    A MUTED WORD IS NO PIXEL EITHER (2026-12-29): one more, found in the finished sound, was to
    encode a whole film again."""
    parts, sound = [], set(id(m) for m in word_mutes(sm))
    for m in sorted(sm.get("moments") or [], key=lambda x: str(x.get("id"))):
        if m.get("decision", "pending") == "pending" or id(m) in sound:
            continue
        parts.append("%s|%s|%s|%d|%d" % (m.get("id"), m.get("category"), m.get("decision"),
                                         int(m["start_frame"]), int(m["end_frame"])))
        if segmap.boxes_of(m):                    # the only boxes that reach a pixel
            parts.append(json.dumps(m["boxes"]))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def manifest_identity(sm, source_frames, rpu_frames, plan=None, picture=None):
    """PURE. What the JOINED picture is allowed to be taken over for (keep_made). Its pieces each have
    their own (piece_from).

    The PLAN is part of the identity: every frame-count gate would pass a picture joined from another
    copy/encode split, because the totals would still add up."""
    media = sm.get("media") or {}
    return {"schema": segmap.SCHEMA_VERSION,
            "fingerprint": sm.get("fingerprint"),
            "tier": sm.get("tier"),
            "source_frames": int(source_frames),
            "rpu_frames": int(rpu_frames),
            "decisions": decisions_digest(sm),
            # Every one of these three turns a stored number into a different pixel or a different
            # timestamp, and none is covered by the content fingerprint: active_area converts a
            # normalised box to pixels, rate converts a frame to a sendcmd time, and stride is what
            # densify interpolates across.
            "active_area": list(media.get("active_area") or []),
            "rate": str(media.get("rate")),
            "stride": int((sm.get("extraction") or {}).get("stride") or 0),
            # HOW a covered frame is made, and what its caption says and how bright. None of it
            # is a decision, all of it is pixels: segments encoded by the 8-bit box filter must
            # not be spliced into a render made by the frame swap, and a reworded caption must
            # not keep its old wording on the segments that were already done.
            "picture": dict({"rev": PICTURE_REV}, **(picture or {})),
            "plan": [[k, int(a), int(b)] for k, a, b in (plan or [])]}


def plan_segments(cut_frames, total_frames, rate, seg_seconds=shots_mod.SEG_SECONDS):
    """PURE. [(start_frame, end_frame)] covering the whole film, split on shot cuts."""
    ends = shots_mod.segment_boundaries(cut_frames, total_frames, rate, seg_seconds)
    out, prev = [], 0
    for e in ends:
        if e > prev:
            out.append((prev, e))
            prev = e
    if prev < total_frames:
        out.append((prev, total_frames))
    return out


def mask_spans(tracks):
    """PURE. Merged [(start_frame, end_frame)] that any approved mask touches."""
    spans = sorted((int(t["start_frame"]), int(t["end_frame"])) for t in tracks or [])
    out = []
    for a, b in spans:
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _floor_kf(frame, keyframes):
    """PURE. Largest keyframe <= frame, or 0."""
    best = 0
    for k in keyframes:
        if k <= frame:
            best = k
        else:
            break
    return best


def _ceil_kf(frame, keyframes, total_frames):
    """PURE. Smallest keyframe >= frame, or the end of the film."""
    for k in keyframes:
        if k >= frame:
            return k
    return total_frames


def plan_render(spans, keyframes, cut_frames, total_frames, rate,
                seg_seconds=shots_mod.SEG_SECONDS, allow_copy=True):
    """PURE. The ordered render plan: [("copy"|"encode", start_frame, end_frame)].

    THE IDEA, and it is the difference between 20 minutes and six hours. Masking touches a few
    percent of a film. Every frame outside a mask can be handed through as the source's own
    packets — which is not merely faster but strictly BETTER, because re-encoding at CRF 16 changes
    every pixel of a two-hour film in order to blacken a rectangle in four minutes of it. The stated
    goal is to leave every unmasked pixel alone, and only a stream copy actually does that.

    Measured on this machine 2026-09-23, 4K DV: copying 1,440 frames took 0.09 s, re-encoding them
    183 s. The spliced output verified at 1,460/1,460 frames, 1,460/1,460 RPU frames, DV 8.1
    present, and the mask landing on exactly the intended frame across the copy/encode boundary.

    A copy region must BEGIN at a source keyframe, so each mask span is widened outward to the
    keyframes around it; what remains between those widened regions is keyframe-aligned by
    construction. Encode regions are then split at shot cuts near `seg_seconds` so a long one stays
    resumable — encode boundaries need no keyframe, because a decode seek can start anywhere.

    Falls back to re-encoding the whole film when there is no usable keyframe structure (empty
    list, or a first keyframe that is not frame 0). That is always correct and merely slower, which
    is the right direction for a fallback to fail in. In pieces like any other encode: as one it
    could not be resumed, and that is every film that is not 10-bit HEVC with closed keyframes
    (found 2026-12-29; his rule is "it should continue where it left off")."""
    if total_frames <= 0:
        return []
    if not allow_copy or not keyframes or keyframes[0] != 0:
        return [("encode", a, b)
                for a, b in _split_encode(0, total_frames, cut_frames, rate, seg_seconds)]
    if not spans:
        return [("copy", 0, total_frames)]

    regions = []
    for a, b in spans:
        lo = _floor_kf(a, keyframes)
        hi = _ceil_kf(b, keyframes, total_frames)
        if regions and lo <= regions[-1][1]:
            regions[-1] = (regions[-1][0], max(regions[-1][1], hi))
        else:
            regions.append((lo, hi))

    plan, prev = [], 0
    for lo, hi in regions:
        if lo > prev:
            plan.append(("copy", prev, lo))
        for a, b in _split_encode(lo, hi, cut_frames, rate, seg_seconds):
            plan.append(("encode", a, b))
        prev = hi
    if prev < total_frames:
        plan.append(("copy", prev, total_frames))
    return plan


def _split_encode(lo, hi, cut_frames, rate, seg_seconds):
    """PURE. One encode region -> resumable sub-segments, cut at shot boundaries where possible.
    The splitter counts from the region's start, so the film's cuts are handed to it that way."""
    inner = [c - lo for c in (cut_frames or []) if lo < c < hi]
    subs = plan_segments(inner, hi - lo, rate, seg_seconds)
    return [(lo + a, lo + b) for a, b in subs]


def copy_frames_planned(plan):
    """PURE. How many frames the plan hands through untouched — the headline number for a run."""
    return sum(b - a for kind, a, b in plan or [] if kind == "copy")


# ---- resumable segment directory ---------------------------------------------------------

# What a copied frame costs against an encoded one (MEASURED 2026-12-29 on the Ally over the 533 pieces
# of eleven renders: 1,307 frames a second copied, 22 encoded).
COPIED_SHARE = 1 / 60.0


def piece_work(kind, a, b):
    """PURE. What the piece [a, b) costs to make, in encoded frames."""
    return (b - a) * (COPIED_SHARE if kind == "copy" else 1.0)


def piece_name(kind, a, b, made_from=None):
    """PURE. A finished piece's file: its frames, and a checksum of EVERYTHING it is made from (piece_from).

    So a piece is taken over by a render that wants that very piece and by no other: one black screen a
    second longer made the whole picture again until 2026-12-29 (55 minutes for Pulp Fiction). Visionary
    learnt the other way the hard way: pieces known by a number gave a film right for most of its runtime
    and wrong for the rest. Without `made_from`, what every piece of these frames begins with."""
    name = "%s-%07d-%07d-" % (kind, a, b)
    return name if made_from is None else "%s%s.hevc" % (name, made_of(made_from)[:20])


def piece_from(source, commands, cover=(), **more):
    """What a piece is made from: the very commands (the film's path aside, which is no part of it), each
    replacement frame by its own bytes, writing and all, and `more`: the film, its metadata. With the code's
    own revision, for what no command says (framepipe)."""
    return dict(more, rev=PICTURE_REV, commands=[["<film>" if x == source else str(x) for x in c] for c in commands],
                cover=[[lo, hi, hashlib.sha1(f() if callable(f) else f).hexdigest()] for lo, hi, f in cover])


def keep_pieces(path, plan):
    """The pieces' folder, with nothing in it but pieces of a stretch of this `plan`: how many. The rest is no
    use to it, and as big as the film."""
    os.makedirs(path, exist_ok=True)
    heads, names = tuple(piece_name(*p) for p in plan), [n for n in os.listdir(path) if not n.startswith(WHOLE_NAME)]
    for name in names:
        if not name.startswith(heads):
            os.unlink(os.path.join(path, name))
    return len([n for n in names if n.startswith(heads) and n.endswith(".hevc")])


def drop_pieces(path):
    """The edition made of them is proven: the pieces' folder goes. How many bytes that frees."""
    freed = sum(_size(os.path.join(path, name)) or 0 for name in os.listdir(path)) if os.path.isdir(path) else 0
    shutil.rmtree(path, ignore_errors=True)
    return freed


def drop_other_pieces(path, piece, wanted):
    """This stretch, (kind, a, b), is to be the piece `wanted`: what else there is of it goes, before its room is
    needed."""
    for name in os.listdir(path):
        if name.startswith(piece_name(*piece)) and name != wanted:
            os.unlink(os.path.join(path, name))


def checksum_of(path):
    """What is in a file, or None with no file."""
    if not path:
        return None
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def slice_rpu(rpu, a, b, total, out_path, dovi_tool=versions.DOVI_TOOL, cfg_path=None,
              abort=None):
    """The RPU for frames [a, b) only. (ok, reason).

    Each segment is fed its OWN slice so x265 interleaves exactly the right payloads — that is what
    makes a segment byte-for-byte the same kind of encode as the proven whole-file path, with no
    post-hoc inject and no guessing at RPU order."""
    cfg = render.build_rpu_edit_config(a, b, total)
    if not cfg["remove"]:
        shutil.copyfile(rpu, out_path)
        return True, "whole file"
    cfg_path = cfg_path or (out_path + ".json")
    with open(cfg_path, "w") as f:
        json.dump(cfg, f)
    r = procs.run_capture([dovi_tool, "editor", "-i", rpu, "-j", cfg_path, "-o", out_path],
                          abort=abort)
    if r.aborted:
        return False, cancel.REASON
    if r.returncode != 0 or not os.path.exists(out_path):
        return False, "dovi_tool editor failed: %s" % (r.stderr or "").strip()[:300]
    n = render.rpu_frame_count(out_path, dovi_tool)
    if n != b - a:
        return False, "RPU slice is %d frames, expected %d" % (n, b - a)
    return True, "%d frames" % n


# What a rendered picture depends on beyond the decisions: bump it when the way a covered frame
# is made changes, so segments and editions made the old way are never taken for current ones.
# 2: the frame swap (framepipe) replaced the drawbox/drawtext filters, 2026-12-27.
# 3: the writing moved to the middle of the picture, larger and wrapped (captions.FORMAT 2), and
#    a line is only as long as its time on screen can be read in, the same day.
# 4: a black screen shows the film's own captions at the bottom (spoken.py), the same day.
# 5: a COPIED stretch begins on the frame it was cut at (copy_segment, the same day). Every
#    copied segment made before this began a keyframe early; the count was right, so nothing
#    else here would tell an old one from a good one, and a resumed render would join them.
# 6: the film's own captions are on a black screen only where its sound is off (user-dictated
#    the same day: "the subtitles shouldn't appear on blacked blocks that still have sound").
# 7: a RE-ENCODED stretch is the source's own frames, each once (render.build_seg_decode_command,
#    2026-12-28). Before this ffmpeg could repeat one early in a stretch; the count was right
#    and every gate passed, so nothing else tells such a stretch from a good one.
# 8: what is said behind a silent black screen is worded for the level, or left out at it
#    (lineword.py, the same day). An edition's identity does not hold its lines, so without
#    this one already made would be taken for the one this makes.
# 9: a swear word in those lines has a clean one at every level (sillyword.py, plainword.py,
#    2026-12-29), the same one every time. The Ally ran 8 from that evening.
# 10: a line under a mute that is there for what is SAID shows what of it is harmless (cleartalk.py,
#    2026-12-29). Until then none of it was shown.
# 11: the scenes of one black screen have one reason line together (captions.joined, 2026-12-29).
PICTURE_REV = 11
# What the lines SAY has a number of its own since 2026-12-29 (4, 6 and 8 to 11 were such changes): it makes another
# edition, but a piece of the picture knows its words by its frames (piece_from), so one that says the same is taken over.
# 1: "A love scene" at PG and "Mature content" at G and PG, no word the edition mutes.
WORDS_REV = 1


def x265_error(text):
    """PURE. The line of x265's log that says what went wrong. Its stderr is mostly progress, so
    the first 300 characters (what used to be quoted) were the banner."""
    lines = [ln.strip() for ln in (text or "").replace("\r", "\n").splitlines() if ln.strip()]
    errs = [ln for ln in lines if "[error]" in ln]
    return (errs[-1] if errs else (lines[-1] if lines else ""))[:300]


def pipe_blame(dec_rc, dec_err, enc_rc, enc_err, pump_err):
    """PURE. The one reason a segment's decode -> swap -> encode pipe failed, or None.

    THE FIRST THING TO BREAK IS THE REASON, and it is not always the process that complained
    loudest. Found 2026-12-27: the decode died on a missing filter, x265 was handed an empty
    stream and said "unable to open input file", and that — the symptom — was what the film
    reported. So a decode that failed on its own account is blamed first. A decode that only
    stopped because its reader went away (a broken pipe) is not the cause; the encoder is."""
    dec_err, enc_err = (dec_err or "").strip(), (enc_err or "").strip()
    reader_left = isinstance(pump_err, OSError) or "broken pipe" in dec_err.lower() \
        or dec_rc in (-13, 141)
    if dec_rc not in (0, None) and not (reader_left and enc_rc not in (0, None)):
        return "decode failed: %s" % (dec_err[-300:] or "ffmpeg exited %s" % dec_rc)
    if isinstance(pump_err, framepipe.PipeError):
        return "decode failed: %s%s" % (pump_err, ("; ffmpeg: " + dec_err[-200:]) if dec_err else "")
    if enc_rc not in (0, None):
        return "x265 failed: %s" % (x265_error(enc_err) or "exited %s" % enc_rc)
    if pump_err is not None:
        return "the picture pipe failed: %s" % pump_err
    return None


# AN ENCODER CAN FALL ASLEEP FOR GOOD (live-caught 2026-12-29 on the Mac, x265 4.4, load 43). Its
# reader thread says "no more frames" once, and a main thread that was not listening yet waits for
# ever: no processor, no end, and the render with it. Three minutes without any work at all is
# not a slow encode. Its piece is made again, this many times at most.
STUCK_SECONDS = 180.0
STUCK_TRIES = 3
STUCK = "the encoder stopped working in the middle of a stretch"


def encode_segment(*args, **kw):
    """_encode_segment, asked again when its encoder fell asleep (STUCK_SECONDS), and as often as a
    local AI session ends it for its memory (procs.KEEP_MIB: x265 holds the most of any step). The
    stretch is made again from its first frame once the session is over. (ok, reason)."""
    for n in range(1, STUCK_TRIES + 1):
        ok, why = _encode_segment(*args, **kw)
        while why == procs.GAVE_WAY:
            ok, why = _encode_segment(*args, **kw)
        if ok or why != STUCK:
            return ok, why
        _say("  %s and was ended; this stretch is made again" % STUCK)
    return False, "%s, %d times in a row" % (STUCK, STUCK_TRIES)


def encode_commands(source, a, b, seg_rpu, out_hevc, rate, master_display, max_cll, cap_mbps=VIDEO_CAP_MBPS,
                    colours=None):
    """(decode, encode, the metadata put in after). What makes the piece [a, b)."""
    dec = render.build_seg_decode_command(
        versions.FFMPEG, source, timing.seek_seconds(a, rate, late=probe.late_of(source)), b - a)
    # x265 WILL NOT OPEN for Dolby Vision without a mastering display, and one is never made up
    # (MEASURED 2026-12-29: 6 of the library's 619 such films carry none). Then the pictures are
    # encoded without the metadata and it is put into them after, frame by frame.
    after = seg_rpu if seg_rpu and not master_display else None
    return dec, render.build_x265_command(versions.X265, None if after else seg_rpu, out_hevc, cap_mbps,
                                          master_display, max_cll, colours=colours), after


def _encode_segment(source, a, b, seg_rpu, out_hevc, rate, cover, size,
                    master_display, max_cll, cap_mbps=VIDEO_CAP_MBPS, abort=None, colours=None, boxes=None):
    """Decode [a, b), swap its covered frames, straight into x265. (ok, reason).

    `cover` is framepipe's [(lo, hi, frame)] for this segment and `size` the picture's (w, h); `boxes`
    (boxes_within) are painted into frames that stay.
    The decode carries no filter at all: a frame that stays reaches x265 exactly as the decoder
    made it, and a covered one is replaced whole, by frame number (framepipe.py says why the
    filters went).

    The pipe is still the whole point: ffmpeg's libx265 wrapper is never invoked, so
    `-dolbyvision 1`'s 23-frame RPU misalignment cannot happen here by construction."""
    dec, enc, after = encode_commands(source, a, b, seg_rpu, out_hevc, rate, master_display, max_cll,
                                      cap_mbps, colours)
    part = out_hevc + ".part"
    enc = [x if x != out_hevc else part for x in enc]
    # Both logs go to files, not pipes: this process is busy moving frames, and a process whose
    # unread stderr pipe fills up stops for ever (x265 writes a progress line every few frames).
    e1, e2 = tempfile.TemporaryFile(), tempfile.TemporaryFile()
    pump_err, frames, swapped = None, 0, 0
    try:
        p1 = subprocess.Popen(dec, stdout=subprocess.PIPE, stderr=e1)
        try:
            p2 = subprocess.Popen(enc, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=e2)
        except OSError as e:
            p1.kill()
            p1.wait()
            return False, "x265 could not be started: %s" % e
        # THE READER FIRST. Killing x265 makes the pump fail on EPIPE at once; killing the decode
        # first leaves x265 grinding through whatever it has already buffered. Safe to kill
        # mid-segment at all only because the encode writes `.part` and resume keys on the FINAL
        # name with a frame-count verify — so a half-written segment is invisible to the next
        # attempt.
        stop = procs.watchdog([p2, p1], abort, stuck=STUCK_SECONDS, again=True)
        try:
            try:
                frames, swapped = framepipe.switch(p1.stdout, p2.stdin, size, cover, rate=rate, boxes=boxes)
            except (framepipe.PipeError, OSError, ValueError) as e:
                pump_err = e
            for f in (p2.stdin, p1.stdout):
                try:
                    f.close()
                except OSError as e:            # the encoder left with frames still buffered
                    pump_err = pump_err or e
            p2.wait()
            p1.wait()
        finally:
            stop()
        logs = []
        for f in (e1, e2):
            f.seek(0)
            logs.append(f.read().decode("utf-8", "replace"))
    finally:
        e1.close()
        e2.close()
    if cancel.stopped(abort):
        try:
            os.unlink(part)
        except OSError:
            pass
        return False, cancel.REASON
    if procs.gave_way(p2) or procs.gave_way(p1):
        try:
            os.unlink(part)
        except OSError:
            pass
        return False, procs.GAVE_WAY
    if procs.was_stuck(p2) or procs.was_stuck(p1):
        try:
            os.unlink(part)
        except OSError:
            pass
        # x265 4.4 that cannot open its encoder prints why and sleeps (live-caught 2026-12-29).
        said = [l.strip() for l in logs[1].splitlines() if "[error]" in l]
        return False, said[0] if said else STUCK
    dec_err, repeated, dropped = render.read_decode_log(logs[0])
    why = pipe_blame(p1.returncode, dec_err, p2.returncode, logs[1], pump_err) \
        or render.decode_frames_verdict(repeated, dropped)
    if why:
        try:
            os.unlink(part)
        except OSError:
            pass
        return False, why
    if frames != b - a:
        os.unlink(part)
        return False, ("the decoder produced %d frames, expected %d — the segment would be "
                       "misaligned with its Dolby Vision metadata" % (frames, b - a))
    n = render.hevc_frame_count(part)
    if n != b - a:
        os.unlink(part)
        return False, ("segment encoded %d frames, expected %d — the picture pipe must not add "
                       "or drop a frame" % (n, b - a))
    if after:
        r = procs.run_capture(render.build_rpu_inject_command(versions.DOVI_TOOL, part, after,
                                                              part + "2"), abort=abort)
        if r.aborted or r.returncode != 0 or not os.path.exists(part + "2"):
            for path in (part, part + "2"):
                if os.path.exists(path):
                    os.unlink(path)
            return False, cancel.REASON if r.aborted else (
                "the Dolby Vision metadata could not be put in: %s" % (r.stderr or "").strip()[:300])
        os.replace(part + "2", part)
    os.replace(part, out_hevc)
    return True, "%d frames, %d covered" % (n, swapped)


def draw_captions(texts, active, out_dir, abort=None, font=None, size=None, notes=None,
                  spoken=None):
    """({text: (w, h, bytes, size)}, why). Every distinct caption line, drawn once by the worker.

    `notes` are the ids in `texts` that are sentences (describe.py): a sentence is drawn as its
    wrapped lines, larger than a reason (captions.draw_list). `spoken` are the ids that are the
    film's own captions (spoken.py), drawn as their own lines. With `size` every text is one
    line at that size (the debug reel's cards).

    A CAPTION THAT CANNOT BE DRAWN IS A COSMETIC LOSS, NOT A WRONG FILE (captions.font_path):
    the screen is still black where it must be. So this never fails a render — it returns no
    lines and SAYS WHY, and the caller puts that reason in the film's report. What it must not
    do is what the Ally did until 2026-12-27: drop every caption and say nothing."""
    if not texts:
        return {}, ""
    font = font or captions.font_path()
    if not font:
        return {}, "no font on this machine"
    os.makedirs(out_dir, exist_ok=True)
    sizes = None if size else captions.draw_list(texts, notes, active, spoken)
    spec = captions.worker_spec(texts, font, active, out_dir, size=size, sizes=sizes)
    spec_path, out_json = os.path.join(out_dir, "spec.json"), os.path.join(out_dir, "drawn.json")
    with open(spec_path + ".part", "w") as f:
        json.dump(spec, f)
    os.replace(spec_path + ".part", spec_path)
    ok, got = worker.run_caption(spec_path, out_json, abort=abort)
    if not ok:
        return {}, str(got)
    by_id = dict((it["id"], it["text"]) for it in spec["items"])
    drawn = {}
    try:
        with open(got) as f:
            results = json.load(f).get("results") or []
        for r in results:
            with open(r["pgm"], "rb") as f:
                w, h, data = framepipe.read_pgm(f.read())
            drawn[by_id[r["id"]]] = (w, h, data, int(r.get("size") or spec["size"]))
    except (OSError, ValueError, KeyError, framepipe.PipeError) as e:
        return {}, "the drawn captions could not be read: %s" % e
    missing = [t for t in by_id.values() if t not in drawn]
    return drawn, ("%d caption line(s) were not drawn" % len(missing) if missing else "")


class BlackFrames(object):
    """The frame that replaces a covered one, for a given set of filters: black, with their
    caption lines. Made on demand and kept only a few at a time — one is 25 MB at 4K, and a
    film's black screens say the same handful of sentences."""

    KEEP = 3

    def __init__(self, size, active, texts, drawn, level, notes=None, spoken=None):
        self.size, self.active, self.texts, self.level = size, active, texts or {}, int(level)
        self.drawn = drawn or {}
        # What is going on behind the black (describe.py): spans that add a line under the
        # reason and can never cover a frame themselves (framepipe.cover_runs).
        self.notes = list(notes or [])
        # What is said behind it (spoken.py): the film's own captions, the same kind of span.
        self.spoken = list(spoken or [])
        self._made = []                              # [(key, bytes)], most recent last

    def placed(self, ids):
        """PURE. [(string, x, y)]: what these moments' frame says, and where (captions.layout)."""
        sizes = dict((t, (v[0], v[1], v[3])) for t, v in self.drawn.items())
        return captions.layout(ids, self.texts, sizes, self.active,
                               notes=[n.get("id") for n in self.notes],
                               spoken=[n.get("id") for n in self.spoken])

    def lines(self, ids):
        """PURE. [(w, h, bytes, x, y)] for these moments' captions."""
        return [(self.drawn[t][0], self.drawn[t][1], self.drawn[t][2], x, y)
                for t, x, y in self.placed(ids)]

    def frame(self, ids):
        key = tuple(self.placed(ids))
        for k, data in self._made:
            if k == key:
                return data
        data = framepipe.compose(self.size[0], self.size[1], self.lines(ids), self.level)
        self._made = (self._made + [(key, data)])[-self.KEEP:]
        return data

    def cover(self, a, b, tracks):
        """framepipe's [(lo, hi, frame)] for the segment [a, b), each frame made when its turn
        comes: all of a stretch's at once were 750 MB at 4K, in the engine itself (2026-12-29)."""
        return [(lo, hi, functools.partial(self.frame, ids))
                for lo, hi, ids in framepipe.cover_runs(a, b, tracks, self.notes + self.spoken)]


def picture_at(src, seek=None, abort=None):
    """The checksum of one decoded picture (render.build_picture_md5_command), or None."""
    try:
        r = procs.run_capture(render.build_picture_md5_command(versions.FFMPEG, src, seek),
                              abort=abort)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.aborted or r.returncode != 0:
        return None
    return render.picture_md5(r.stdout)


def copy_segment(source, a, b, out_hevc, rate, abort=None, one_layer=False):
    """Hand [a, b) through as the source's own packets. (ok, reason).

    `a` must be a source keyframe; the planner guarantees it. The copy carries the source's
    in-band Dolby Vision RPU NALs with it, so these frames need no RPU slice at all — which is
    also why the output's total RPU count still matches the source's.

    THE COPY IS PROVED TO BEGIN WITH FRAME `a` (live-caught 2026-12-27: every copied stretch of
    Drive began a keyframe early and each black screen was followed by the last frames of what
    it hid; timing.FFMPEG_SEEK_BACKOFF). Its first picture is decoded and compared with the
    source's frame `a`, reached the way the re-encoded stretches reach their frames. The count
    cannot say this: the copy is told how many packets to take. Both seek times are tried (with
    and without ffmpeg's step back); a stretch that begins with the wrong picture either way,
    or whose picture cannot be read, is refused. So is one cut at an open keyframe
    (render.copied_structure).

    `one_layer`: the film's Dolby Vision is a disc's, and the copy carried it as it was, second
    layer and all, beside encoded stretches in 8.1. Every such film was refused at the very end
    (2026-12-29: "expected DV 8.1, got 7"). It is rewritten like theirs."""
    part = out_hevc + ".part"

    def discard():
        try:
            os.unlink(part)
        except OSError:
            pass

    late, opening = probe.late_of(source), a <= 0 and probe.lead_of(source) > 0
    stray = probe.strays(source, abort=abort)
    seeks = [None] if a <= 0 else [timing.copy_seek_seconds(a, rate, late=late),
                                   timing.copy_seek_seconds(a, rate, backoff=False, late=late)]
    want = None
    why = "copy failed"
    for seek in seeks:
        take, tries = b - a, 0
        while True:
            cmd = render.build_seg_copy_command(versions.FFMPEG, source, seek, take, part, opening)
            r = procs.run_capture(cmd, abort=abort)
            if r.aborted:
                discard()
                return False, cancel.REASON
            if r.returncode != 0 or not os.path.exists(part):
                discard()                    # on a disk that filled up, the room for the next try
                return False, "copy failed: %s" % (r.stderr or "").strip()[:300]
            if not stray:
                n = render.hevc_frame_count(part)
                break
            # Some packets hold no picture (probe.strays): so many more are taken, and the one
            # behind the last picture when that holds its metadata.
            n, told = render.tidy_copy(part, abort=abort)
            tries += 1
            if cancel.stopped(abort):
                discard()
                return False, cancel.REASON
            if n > b - a or n == told == b - a or tries > 9:
                break
            take += max(b - a - n, n - told, 1)
        if n != b - a:
            discard()
            return False, "copied %d frames, expected %d from frame %d" % (n, b - a, a)
        if a <= 0:
            break                                # no seek: it begins where the file does
        if want is None:
            want = picture_at(source, timing.seek_seconds(a, rate, late=late), abort=abort)
            if want is None:
                discard()
                return False, ("could not read frame %d of the source to check the copied "
                               "stretch against" % a)
        got = picture_at(part, abort=abort)
        if got == want:
            break
        discard()
        why = ("the copied stretch for frame %d does not begin with that frame (ffmpeg began "
               "the copy at another keyframe); nothing was joined" % a)
    else:
        return False, why
    if a > 0:
        # The right first picture is not the whole proof: see render.KEYFRAME_NALS.
        bad = render.copied_structure(part)
        if bad:
            discard()
            return False, "the copied stretch for frame %d cannot be joined: %s" % (a, bad)
    if one_layer:
        whole, part = part, out_hevc + ".one.part"
        r = procs.run_capture(render.build_rpu_convert_command(versions.DOVI_TOOL, whole, part), abort=abort)
        os.unlink(whole)
        if r.aborted:
            discard()
            return False, cancel.REASON
        n = render.hevc_frame_count(part) if r.returncode == 0 and os.path.exists(part) else None
        if n != b - a:
            discard()
            return False, ("the Dolby Vision metadata of the copied stretch for frame %d could not be "
                           "converted: %s" % (a, (r.stderr or "").strip()[:300] or "%s frames" % n))
    os.replace(part, out_hevc)
    return True, "%d frames copied" % (b - a)


# ---- the driver ---------------------------------------------------------------------------

def run(map_path, source, out_dir=None, seg_seconds=shots_mod.SEG_SECONDS,
        upload_to=None, allow_copy=True, abort=None, proxy=None, summaries=True,
        sound_fill=True, stages_file=None):
    """Render one approved film. Returns (out_path, report). out_path is None on any failure.

    `proxy` is the scan's small copy of the film (pass 1's proxy.mp4). The lines that say what
    is going on behind a black screen are made from it (describe.py); without it a black screen
    carries its reason alone, and the report says so.

    `summaries` is the "AI summaries" switch (settings.ai_summaries, read by the runner as the
    render starts; user-dictated 2026-12-27: "make the ai summaries optional behind a swatch in
    settings"). Off: the model is not asked and a black screen carries its reason alone.

    `abort` is a threading.Event meaning "this film left the queue". Checked before each stage and
    handed to every child, so a cancellation lands in under a second rather than at the end of a
    five-minute segment. A cancelled render reports `{"cancelled": True}` and leaves the segment
    directory exactly as resume expects to find it — no gate is bypassed and nothing is shipped."""
    asked = dict(locals())                    # the very question, for a round more (listened.step)
    t_start = time.time()
    if cancel.stopped(abort):
        return None, {"error": cancel.REASON, "cancelled": True}
    report = {"map": map_path, "source": source, "stages": {}}

    def proven(got):
        """What finish says, unless a box was refused: the word it goes with gets the whole black screen then, as where no box
        could be had, and this render is walked through once more. That makes the pieces with the refused box anew and no
        others (piece_from), and its sound stays. Left at that, the film would fail with the same words at every Start
        (2026-12-29)."""
        out, said = got
        if out is not None or not said.get("uncovered") or not whole_screen_instead(map_path, said["uncovered"]):
            return got
        why = report["box_qc"]["error"]
        _say("%s: the whole screen is black there instead" % why)
        out, after = run(**asked)
        return out, dict(both(report, after, t_start), box_refused="; ".join(filter(None, (why, after.get("box_refused")))))

    ok, why = probe.require_local(source)
    if not ok:
        return None, {"error": why}

    sm, load_why = segmap.load(map_path)
    if not sm:
        return None, {"error": "could not load segment map %s: %s" % (map_path, load_why)}
    if load_why != "loaded":
        # A map from an older schema still parses. Rendering from one would apply decisions whose
        # meaning may have changed, so it is refused rather than migrated in the render path.
        return None, {"error": "segment map needs migrating: %s" % load_why}
    ok, why = segmap.ready_for_pass2(sm)
    if not ok:
        return None, {"error": "not ready: %s" % why}

    fp = probe.fingerprint(source)
    if fp != sm.get("fingerprint"):
        return None, {"error": "this map describes a different file (fingerprint %s, source %s) — "
                               "refusing to apply one film's decisions to another"
                               % (sm.get("fingerprint"), fp)}

    j = probe.probe(source)
    vs = probe.video_stream(j)
    if not vs:
        return None, {"error": "no video stream in %s" % source}
    rate = sm["media"]["rate"]
    total_frames = int(sm["media"].get("total_frames") or 0)
    actual = probe.packet_frame_count(source, abort=abort)
    if cancel.stopped(abort):
        return None, {"error": cancel.REASON, "cancelled": True}
    if not actual:
        return None, {"error": "the film could not be read from end to end, so nothing was made of it"}
    if actual != total_frames:
        return None, {"error": "source is %d frames but the map was built against %d — the file "
                               "changed under the review" % (actual, total_frames)}

    # --- V3 CUT STATE -------------------------------------------------------------------------
    # Derived once, here, and every fork below reads it. An EMPTY removed list is the
    # "nothing decided to cut" signal and means NOT cut mode — kept_ranges([], total) is
    # the whole film, so out_frames == total_frames and every downstream comparison is
    # unchanged for a non-cut run. Frame coordinates stay ORIGINAL-domain everywhere (see
    # cutlist's docstring); only the OUTPUT timeline shifts.
    cut_removed = cutlist.removed_spans(cutlist.cut_moments(sm.get("moments") or []),
                                        total_frames)
    is_cut = bool(cut_removed)
    kept = cutlist.kept_ranges(cut_removed, total_frames)
    out_frames = cutlist.kept_frame_total(kept)
    if is_cut:
        report["cut"] = {"removed_spans": [list(s) for s in cut_removed],
                         "removed_frames": total_frames - out_frames,
                         "out_frames": out_frames}
        _say("cut: %d span(s), %d frame(s) removed (%d -> %d kept)"
             % (len(cut_removed), total_frames - out_frames, total_frames, out_frames))

    dv = probe.dv_info(vs)
    ok, why, colours = probe.picture_verdict(vs, j.get("format"))
    if not ok:
        return None, {"error": why}
    source_dv = probe.dv_profile_string(dv[0], dv[1]) if dv else None
    # The ship gate must compare the output to the INPUT, not to the constant Discretion itself
    # chose. Checking the map's record too catches a source swapped between the two passes.
    mapped = (sm["media"] or {}).get("dv_profile")
    if mapped and mapped != source_dv:
        return None, {"error": "source is DV %s but the map was built against DV %s — the file "
                               "changed under the review" % (source_dv, mapped)}
    report["source_dv"] = source_dv
    # Profile 7 is dual-layer and x265 has no enhancement-layer encoder, so the RPU is rewritten
    # to 8.1 on extraction. The base layer alone is a correct HDR10 picture (Dolby calls P7
    # "dual-layer Blu-ray HDR10 compatible") — the loss is the EL refinement, not correctness.
    # 8.6 is that base layer in a file of its own (probe.maskable_verdict).
    rpu_mode = 2 if dv and (dv[0] == 7 or dv[1] == 6) else None
    if dv:
        _say("source: DV %s -> 8.1%s (%s)" % (source_dv, " via dovi_tool -m 2" if rpu_mode else "",
                                              why))
    else:
        _say("source: %s" % why)
    # Stretches nobody filters are copied, when they can stand beside what the encoder writes.
    if allow_copy and not probe.copyable(vs):
        allow_copy = False
        report["not_copied"] = "the film is not 10-bit HEVC, so all of it is re-encoded"

    # KEYED BY FINGERPRINT. The default used to be one directory shared by every film, so film B
    # reused film A's rpu.bin whenever A had left one behind, and the ONLY thing between that and a
    # shipped file was an equal frame count — which two episodes, or a film and its extended cut,
    # can easily have. Every Dolby Vision payload in B's output would have belonged to A: wrong L1
    # brightness and wrong L2/L3/L4 trims for the whole runtime, with DV present, the profile
    # spelling 8.1, and the RPU count matching (found 2026-09-23).
    out_dir = out_dir or os.path.join(SCRATCH, "pass2", sm["fingerprint"])
    os.makedirs(out_dir, exist_ok=True)

    # A GATED EDITION OF THIS SOURCE FROM THESE DECISIONS ALREADY EXISTS — a pass stopped during its
    # upload (Deactivate) or failed by the NAS after the gates. Ship that file rather than render a
    # new one: the gates already passed on exactly these bytes, and the same bytes are what lets the
    # staged upload continue (review 2026-10-07).
    _done_path = os.path.join(out_dir, edition_file_name(sm))
    # Asked ONCE: the edition reused here, the mux's seed and the mark left on the finished
    # file must all be for the same answer, switch and model both.
    described = describing(summaries, sm=sm)
    # And what its muted words are filled by (settings.sound_fill, read by the runner the
    # same way; None with the switch off or no model here: plain silence, as before).
    filled_by = filling(sound_fill)
    # And what the lines behind its silent black screens are said by (voices.py).
    voiced_by = voicing(sm)
    # And its own subtitles and chapters, in the words of its level (texttracks.py): None where
    # the film has none. Never a gate.
    worded, texts_info = (None, {}) if is_cut else texts_for(
        sm, source, j, vs, rate, total_frames, probe.pick_english_audio(probe.audio_streams(j)), proxy, out_dir, abort)
    if cancel.stopped(abort):
        return None, {"error": cancel.REASON, "cancelled": True}
    worded_by = (worded or {}).get("digest")
    report["texts"] = texts_info
    _rec = verified_output(_done_path, fp, render_digest(sm, described, filled_by, voiced_by, worded_by))
    if _rec:
        report.update({"output": _done_path, "verify": _rec.get("verify"), "reused": True})
        _say("reusing the gated edition from an earlier run: %s" % _rec.get("verify"))
        progress.reused("render", "the gated edition from an earlier run")
        progress.reused("qc", _rec.get("verify") or "passed on an earlier run")
        drop_pieces(os.path.join(out_dir, "segments"))      # a run that ended between the proof and this left them
        if upload_to:
            failed = _ship(_done_path, upload_to, abort, report, sm, stages_file)
            if failed:
                return None, failed
        report["total_seconds"] = round(time.time() - t_start, 1)
        return _done_path, report

    # PUT TOGETHER AND NOT YET PROVEN: a pass stopped while the finished file was being checked.
    # It goes on with the checks, from the one it was in (finish).
    note = None if is_cut else put_together(_done_path, render_digest(sm, described, filled_by, voiced_by, worded_by))
    drop_unproven(out_dir, keep=_done_path if note else None)
    if note:
        fills, _all_there = kept_fills(note.get("fills"))
        report["sound_fill"] = note.get("sound")
        report["last_listen"] = note.get("last_listen")
        _say("carrying on with the checks: the edition was put together by an earlier run "
             "(passed: %s)" % (", ".join(sorted(note.get("passed") or {})) or "none"))
        progress.reused("render", "put together by an earlier run")
        return proven(finish(
            _done_path, source, sm, note, report, rate, total_frames, out_frames, colours,
            build_tracks(sm, int((sm.get("extraction") or {}).get("stride") or 1)),
            tuple(sm["media"].get("active_area") or
                  (sm["media"]["width"], sm["media"]["height"], 0, 0)),
            listen_for=((voices.made_with(mute_spans(word_mutes(sm), rate), fills),
                         mute_spans(full_mute_moments(sm), rate), []) if note["audio"] else None),
            fills=fills, upload_to=upload_to, abort=abort, t_start=t_start,
            stages_file=stages_file))

    # AUDIO PRECONDITIONS, BEFORE ANY ENCODE. These used to sit next to the audio stage, which is
    # after the RPU extract, the keyframe scan and every segment — so a film that could never be
    # muxed was refused only once hours of x265 had already been spent on it, and the start-offset
    # check was unreachable anyway because the duration gate above it returned first.
    _astreams = probe.audio_streams(j)
    _aidx = probe.pick_english_audio(_astreams)
    if _aidx is not None:
        if is_cut:
            ok, why_audio = render.audio_preflight(_astreams, _aidx)
            if not ok:
                return None, {"error": why_audio}
        else:
            # EVERY DECODE OF THIS TRACK IS ON THE PICTURE'S CLOCK (render.on_picture_clock). It
            # rides on the track's own description, which the plain command, the fill and the
            # voices are all given: one that was left out would be off by the film's own offset.
            _late = probe.start_of(_astreams[_aidx]) - probe.start_of(vs)
            _astreams[_aidx]["clock"] = render.on_picture_clock(
                vs.get("start_time"), timing.frames_to_seconds(total_frames, rate))
            if abs(_late) > render.AUDIO_START_TOLERANCE_S:
                _say("audio: the film's sound starts %.3f s %s its picture, and is kept there"
                     % (abs(_late), "after" if _late > 0 else "before"))
        lang = probe.audio_language(_astreams, _aidx)
        if lang and lang not in ("eng", "en"):
            _say("audio: WARNING chosen track %d is tagged '%s', not English — the language filter "
                 "reads an English lexicon" % (_aidx, lang))

    # THE STEP IS RUNNING FROM HERE (live-caught 2026-12-27). It was first marked at the first
    # segment, after the Dolby Vision data and a keyframe index of the whole file had been read:
    # on Drive (2011) that was five minutes of "Rendering" above a step still shown as pending,
    # with no child process doing anything a person would call rendering. It reads as a hang.
    # The step is begun again at the first segment, so its clock and ETA are the segments' own.
    progress.step("render")
    progress.note("reading the film's Dolby Vision data" if dv else "reading the film")

    # --- RPU ---------------------------------------------------------------------------------
    #
    # SKIPPED ENTIRELY WITHOUT DOLBY VISION. A library is not uniformly that, and the renderer
    # used to refuse anything that was not — confusing an ABSENT enhancement layer with an unusable
    # one. An HDR10 file has no RPU to carry and needs none: its grade lives in the mastering-display
    # and MaxCLL metadata the encoder already carries through, and x265 is simply not given the
    # Dolby Vision flags (passing the profile with no RPU would ship a file that CLAIMS Dolby Vision
    # and has none, which is worse than either).
    #
    # What the RPU was genuinely load-bearing for is the FRAME-COUNT GROUND TRUTH — container
    # nb_frames over-reports, and planning against it caused a permanent park — so without one that
    # number comes from the film's own stream: its pictures, counted (render.source_frame_count;
    # HEVC only, so a film in another codec keeps its packet count, and each of its stretches is
    # held to the frames it decodes to: encode_segment).
    # Not the container's packets, which is the number the map already holds. Until 2026-12-28
    # this branch called a function that was never written, and no film had taken it.
    t0, _load0 = time.time(), batch.load_average()
    has_dv = bool(dv) and dv[0] is not None
    # What it opens with that nothing can decode is no frame of the film (probe.lead_of); the
    # stream and its metadata still have an entry for each.
    opening = probe.lead_of(source)
    rpu = None
    if not has_dv:
        progress.note("counting the film's frames")
        rpu_frames = (render.source_frame_count(source, abort=abort)
                      if vs.get("codec_name") == "hevc" else actual)
        if rpu_frames is not None and vs.get("codec_name") == "hevc":
            rpu_frames -= opening
        if cancel.stopped(abort):
            return None, {"error": cancel.REASON, "cancelled": True}
        if rpu_frames is None:
            return None, {"error": "could not count the source's frames and there is no RPU to "
                                   "count instead (shipped nothing)"}
        if rpu_frames != total_frames:
            return None, {"error": "source is %d frames but the map says %d — the file changed "
                                   "under the review (shipped nothing)"
                                   % (rpu_frames, total_frames)}
        report["stages"]["rpu"] = {"load_start": _load0, "load_end": batch.load_average(),
                                   "seconds": round(time.time() - t0, 1),
                                   "frames": rpu_frames, "mode": None,
                                   "skipped": "no Dolby Vision in the source"}
        _say("rpu: none needed — no Dolby Vision, %d frames verified" % rpu_frames)
    else:
        rpu = os.path.join(out_dir, "rpu.bin")
        rpu_meta = os.path.join(out_dir, "rpu.json")
        want_meta = {"fingerprint": sm["fingerprint"], "mode": rpu_mode, "source_dv": source_dv}
        if opening:
            want_meta["opening"] = opening
        have_meta = None
        if os.path.exists(rpu_meta):
            try:
                with open(rpu_meta) as f:
                    have_meta = json.load(f)
            except (OSError, ValueError):
                have_meta = None
        if os.path.exists(rpu) and (have_meta != want_meta
                                    or render.rpu_frame_count(rpu) != total_frames):
            # Belt and braces beside the per-fingerprint directory: an RPU is only reusable if it was
            # extracted from THIS film at THIS mode, and nothing else may vouch for it. One that is
            # not whole refused the film at every further try (2026-12-29).
            os.unlink(rpu)
        if not os.path.exists(rpu):
            part = rpu + ".part"
            # Atomic: a truncated rpu.bin is reused verbatim by resume and yields wrong DV slices for
            # every segment after the truncation point, silently.
            ok, why = render.extract_rpu(source, part, rpu_mode, abort=abort)
            if cancel.stopped(abort):
                return None, {"error": cancel.REASON, "cancelled": True}
            if not ok:
                return None, {"error": "RPU extract failed: %s" % why}
            if opening:
                entries = render.rpu_frame_count(part)
                ok, why = slice_rpu(part, opening, entries, entries, part + "2", abort=abort)
                if cancel.stopped(abort):
                    return None, {"error": cancel.REASON, "cancelled": True}
                if not ok:
                    return None, {"error": "RPU extract failed: %s" % why}
                os.replace(part + "2", part)
            os.replace(part, rpu)
            tmp = rpu_meta + ".part"
            with open(tmp, "w") as f:
                json.dump(want_meta, f, sort_keys=True)
            os.replace(tmp, rpu_meta)
        rpu_frames = render.rpu_frame_count(rpu)
        if rpu_frames != total_frames:
            return None, {"error": "RPU/source frame mismatch: rpu %d != source %d — the RPU donor is "
                                   "not frame-aligned with the video (shipped nothing)"
                                   % (rpu_frames, total_frames)}
        report["stages"]["rpu"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1), "frames": rpu_frames,
                                   "mode": rpu_mode}
        _say("rpu: %d frames%s in %.0fs" % (rpu_frames, " (converted to 8.1)" if rpu_mode else "",
                                            time.time() - t0))

    # --- tracks ------------------------------------------------------------------------------
    # THE MAP IS SELF-CONTAINED. Pass 2 reads the source and the map, and nothing else — no
    # detections.json, no Pass 1 scratch. That is a requirement rather than a convenience: Pass 1
    # deletes its 33 GB source and moves to the next film the moment it finishes, so anything the
    # renderer might need later has to already be in the map.
    t0, _load0 = time.time(), batch.load_average()
    active = tuple(sm["media"].get("active_area") or
                   (sm["media"]["width"], sm["media"]["height"], 0, 0))
    stride = int((sm.get("extraction") or {}).get("stride") or 1)
    track_list = build_tracks(sm, stride)
    escalated = [t for t in track_list if t.get("escalated_to_blackout")]
    observed = sum(len(m.get("observations") or []) for m in approved_visual(sm))
    report["stages"]["tracks"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                  "tracks": len(track_list), "blackouts": len(escalated),
                                  "observations": observed}
    _say("tracks: %d track(s), %d escalated to blackout, from %d recorded observation(s)" %
         (len(track_list), len(escalated), observed))
    for t in escalated:
        _say("  blackout %s: %s" % (t.get("id"), t.get("escalation_reason")))
    boxed = boxes_by_frame(sm)
    if boxed:
        report["stages"]["tracks"]["boxed_frames"] = len(boxed)
        _say("  a box goes with a written word on %d frame(s)" % len(boxed))

    # --- captions ------------------------------------------------------------------------------
    # Drawn BEFORE anything is encoded: it takes a second, and a film must learn here, not an
    # hour in, that its black screens will carry no words.
    t0 = time.time()
    size = (int(vs.get("width") or 0), int(vs.get("height") or 0))
    level = framepipe.text_level(vs.get("color_transfer"))
    # `rate`: a black screen too short to read its whole line in carries the brief one.
    texts = reasons_for(sm, track_list, rate, filled_by, is_cut)
    reasons = len(texts)
    # WHAT IS GOING ON, under the reason (user, 2026-12-27; describe.py). Made here, before
    # anything is encoded, for the same reason the captions are drawn here. Never a gate: with
    # no model or no proxy the film renders as it did before, and the report says why.
    # WHAT IS SAID, at the bottom where subtitles are (user, 2026-12-27: "captions should always
    # appear inside blacked out scenes", then "the subtitles shouldn't appear on blacked blocks
    # that still have sound"; spoken.py): on the black frames whose sound is off, and no
    # others. Read from the scan's own subtitles, which sit beside the proxy. Never a gate.
    heard, heard_info = [], {}
    if texts and not is_cut:
        heard, heard_info = spoken_for(sm, track_list, rate, os.path.dirname(proxy or ""))
    # AND SAID, each in the voice of who says it (the user's rule, 2026-12-28; voices.py). Before
    # the picture is made, because a line that is said is not printed: what could not be said well
    # enough stays a caption. Never a gate.
    # What the finished sound was heard to say is one map's and one set of choices' (listened.py).
    listened_as = made_of([render_digest(dict(sm, moments=[
        m for m in sm.get("moments") or [] if m.get("decision_source") != listened.lastlisten.SOURCE]),
        filled=filled_by, voiced=voiced_by), rate])
    said_rec, voice_info = voices_for(sm, heard, heard_info, track_list, rate, source, _aidx,
                                      _astreams, os.path.dirname(proxy or ""), out_dir, abort,
                                      words=mutes_are_said(is_cut, filled_by),
                                      refused=listened.refused(out_dir, sm, listened_as))
    if cancel.stopped(abort) or voice_info.get("why") == cancel.REASON:
        return None, {"error": cancel.REASON, "cancelled": True}
    report["voices"] = voice_info
    if voice_info["of"] or any((voice_info.get(k) or {}).get("of") for k in ("words", "long")):
        _say("voices: " + voices.line(voice_info))
    if said_rec:
        heard = voices.printed(heard, said_rec["lines"])
        # A scene somebody speaks in is not silent, and its reason does not say so.
        texts = reasons_for(sm, track_list, rate, filled_by, voiced=voiced_frames(said_rec, rate))
    said, said_info = [], {}
    if texts and not is_cut:
        said, said_info = summaries_for(sm, track_list, rate, proxy, out_dir, summaries, abort,
                                        busy=read_not_heard(sm, heard))
        if cancel.stopped(abort):
            return None, {"error": cancel.REASON, "cancelled": True}
        texts.update(dict((n["id"], n["text"]) for n in said))
    texts.update(dict((n["id"], n["text"]) for n in heard))
    note_ids, heard_ids = [n["id"] for n in said], [n["id"] for n in heard]
    drawn, cap_why = draw_captions(texts, active, os.path.join(out_dir, "captions"), abort=abort,
                                   notes=note_ids, spoken=heard_ids)
    if cancel.stopped(abort):
        return None, {"error": cancel.REASON, "cancelled": True}
    # A sentence or a caption the worker could not draw EVERY line of is not shown; its frames
    # keep the reason alone.
    showing = captions.shown(texts, drawn, note_ids, heard_ids)
    said = [n for n in said if n["id"] in showing]
    heard = [n for n in heard if n["id"] in showing]
    black = BlackFrames(size, active, texts, drawn, level, notes=said, spoken=heard)
    report["captions"] = {"moments": reasons, "lines": len(drawn), "level": level,
                          "missing": cap_why, "seconds": round(time.time() - t0, 1),
                          "described": dict(said_info, shown=len(said)),
                          "spoken": dict(heard_info, shown=len(heard))}
    if texts:
        _say("captions: %d line(s) for %d black screen(s), drawn at luma %d%s"
             % (len(drawn), reasons, level,
                (" — NOT ALL DRAWN: %s" % cap_why) if cap_why else ""))
        if heard_info.get("why"):
            _say("spoken: none of the film's own captions are shown — %s" % heard_info["why"])
        else:
            _say("spoken: %d of the film's own captions shown on black screens (from %s%s%s)"
                 % (len(heard), heard_info.get("source") or "nothing",
                    ", %d with a muted word hidden" % heard_info["masked"]
                    if heard_info.get("masked") else "",
                    (", %d left out under a mute that names no word" % heard_info["muted"]
                     if heard_info.get("muted") else "")
                    + (", %d reworded" % heard_info["reworded"]
                       if heard_info.get("reworded") else "")
                    + (", %d left out at this level" % heard_info["left_out"]
                       if heard_info.get("left_out") else "")))
        if said_info.get("off"):
            _say("described: nothing, AI summaries are switched off in Settings")
        else:
            _say("described: %d line(s) say what is going on, %d of them in VidAngel's words, in %d "
                 "stretch(es)%s%s"
                 % (len(said), len([n for n in said if n["id"].startswith(told.PREFIX)]),
                    said_info.get("spans", 0),
                    ("; left out: %s" % ", ".join("%d %s" % (v, k) for k, v in sorted(
                        (said_info.get("dropped") or {}).items()))) if said_info.get("dropped") else "",
                    (" — NOT DESCRIBED: %s" % said_info["why"]) if said_info.get("why") else ""))

    # --- segments ----------------------------------------------------------------------------
    progress.note("finding where the picture can be joined without re-encoding")
    # Re-derived from the CACHED scores, not re-detected: the whole storage layout
    # exists so a threshold change never re-runs anything.
    cut_frames = shots_mod.shot_cuts([(f, s) for f, s in (sm.get("cuts") or [])])
    t0, _load0 = time.time(), batch.load_average()
    if is_cut:
        # Cut mode does NOT scan keyframes. A copy region must begin and end at a source
        # keyframe and a cut boundary is a content boundary, not a keyframe; widening kept
        # ranges out to keyframes would mean re-inserting removed footage to keep a copy.
        # Measured 2026-09-23 the encode side is where the cost is anyway (1,440 frames:
        # 0.09 s copy vs 183 s encode), so the whole kept film re-encodes and copied is an
        # honest 0. The plan stays in ORIGINAL coordinates — encode_segment slices the
        # source there; only the OUTPUT timeline shifts (cutlist's one rule).
        plan = cutlist.cut_plan(kept, cut_frames, rate, seg_seconds)
        kf = []
        copied = cutlist.plan_copied_frames(plan)
    else:
        spans = touched_spans(sm, track_list)
        if allow_copy and spans:
            # Asked before the plan, so a film that has to be re-encoded whole is planned that way
            # once, and a pass stopped and started again finds its finished stretches.
            bad = render.unjoinable(source, sm["media"].get("duration_s") or 0, abort=abort,
                                    opening=opening)
            if cancel.stopped(abort):
                return None, {"error": cancel.REASON, "cancelled": True}
            if bad:
                allow_copy = False
                report["not_copied"] = ("the film's own stretches cannot be joined, so all of it "
                                        "is re-encoded: %s" % bad)
        if report.get("not_copied"):
            _say("copy: %s" % report["not_copied"])
        kf_path = os.path.join(out_dir, KEYFRAMES_NAME)
        kf_id = keyframes_identity(sm, rate, sm["media"].get("time_base") or "1/1000",
                                   vs.get("start_time") or 0)
        kf = (load_keyframes(kf_path, kf_id) if allow_copy else None) or []
        kf_kept = bool(kf)
        if allow_copy and not kf:
            kf = probe.keyframes(source, rate, kf_id["time_base"], vs.get("start_time") or 0,
                                 abort=abort)
            if cancel.stopped(abort):
                return None, {"error": cancel.REASON, "cancelled": True}
            save_keyframes(kf_path, kf_id, kf)
        plan = plan_render(spans, kf, cut_frames, total_frames, rate, seg_seconds, allow_copy)
        copied = copy_frames_planned(plan)
        _say("keyframes: %d %s" % (len(kf), "kept from an earlier render of this file" if kf_kept
                                   else "found in %.0fs" % (time.time() - t0)))
    report["stages"]["plan"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1), "keyframes": len(kf),
                                "segments": len(plan), "copy_frames": copied,
                                "encode_frames": (out_frames if is_cut else total_frames) - copied}

    picture = {"captions": captions.digest(showing, level),
               # WHICH frames say what: the digest above knows the sentences, not their spans.
               "describe": describe.digest(said),
               "spoken": spoken.digest(heard)}
    if rpu_mode:
        picture["one_layer"] = True               # copied stretches too (copy_segment)
    manifest = manifest_identity(sm, total_frames, rpu_frames, plan, picture)
    segdir = os.path.join(out_dir, "segments")
    reused = keep_pieces(segdir, plan)
    # A PROBE FAILURE IS A STAGE FAILURE, not a fallback. It used to substitute a fabricated 1000-nit
    # BT.2020 mastering display, so a film graded at 4000 nits whose probe timed out shipped telling
    # every display to tone-map a grade it had never been given — a degraded success, which this
    # pipeline does not have. (None, None, "") is different and is fine: the source carries no static
    # metadata, so neither does the output.
    master_display, max_cll, md_why = render.source_mastering(source)
    if md_why:
        return None, {"error": md_why}
    if is_cut:
        # Honest about what a cut edition is: nothing is copied and the shipped film is
        # SHORTER than the source, so the percentage is of the KEPT frames, not the source.
        _say("plan: %d segment(s)%s — CUT mode, all %d kept frames re-encoded (%d of %d "
             "removed); cap %d Mbps, master-display %s, max-cll %s" %
             (len(plan), " (resuming)" if reused else "", out_frames,
              total_frames - out_frames, total_frames, VIDEO_CAP_MBPS,
              master_display or "none (the source carries none, so neither will the output)",
              max_cll or "none"))
    else:
        _say("plan: %d segment(s)%s — %d frames copied untouched (%.1f%%), %d re-encoded; "
             "cap %d Mbps, master-display %s, max-cll %s" %
             (len(plan), " (resuming)" if reused else "", copied,
              100.0 * copied / total_frames, total_frames - copied, VIDEO_CAP_MBPS,
              master_display or "none (the source carries none, so neither will the output)",
              max_cll or "none"))

    t0, _load0 = time.time(), batch.load_average()
    progress.step("render", total=len(plan), unit="segments")
    drop_joined(out_dir)
    # Every piece of it, made and counted by a pass that was stopped after that (keep_picture):
    # they are not read again.
    whole = None if is_cut else kept_picture(segdir, made_of(manifest))
    seg_paths = whole or []
    if whole:
        _say("picture: made by an earlier run")
    # The time left, by the work left and not by the number of pieces: a copied one takes seconds and an
    # encoded one minutes, and Pulp Fiction's row said 43% of the truth, at the median (2026-12-29).
    done_work, spent, left = 0.0, 0.0, sum(piece_work(*piece) for piece in plan)
    metadata = [rpu_mode, rpu_frames, None if whole else checksum_of(rpu)]
    for i, (kind, a, b) in enumerate([] if whole else plan):
        if cancel.stopped(abort):
            return None, {"error": cancel.REASON, "cancelled": True}
        progress.progress("render", i, len(plan), "segments", work=(done_work, spent, left))
        left -= piece_work(kind, a, b)
        cover = black.cover(a, b, track_list) if kind != "copy" else []
        # What encode_segment is told of the picture, and by that what the piece is known by: both, by one name.
        how = dict(rate=rate, size=size, master_display=master_display, max_cll=max_cll, colours=colours)
        painted = boxes_within(boxed, a, b)
        if painted:                               # and a piece without a box is named as ever
            how["boxes"] = painted
        made_from = piece_from(source, [render.build_seg_copy_command(versions.FFMPEG, source, a, b - a, "", False)]
                               if kind == "copy" else encode_commands(
                                   source, a, b, "<rpu>" if rpu else None, "", rate, master_display, max_cll,
                                   colours=colours)[:2], cover, film=sm.get("fingerprint"), metadata=metadata, **how)
        seg_hevc = os.path.join(segdir, piece_name(kind, a, b, made_from))
        drop_other_pieces(segdir, (kind, a, b), os.path.basename(seg_hevc))
        seg_paths.append(seg_hevc)
        if os.path.exists(seg_hevc):
            n = render.hevc_frame_count(seg_hevc, abort=abort)
            if cancel.stopped(abort):
                # A count that was stopped is no count: this piece is as finished as it was.
                return None, {"error": cancel.REASON, "cancelled": True}
            if n == b - a:
                _say("  seg %d/%d %-6s [%d,%d) already done" % (i + 1, len(plan), kind, a, b))
                continue
        st, held = time.time(), procs.held_seconds()
        if kind == "copy":
            ok, why = copy_segment(source, a, b, seg_hevc, rate, abort=abort,
                                   one_layer=bool(rpu_mode))
            if not ok:
                if cancel.stopped(abort):
                    return None, {"error": cancel.REASON, "cancelled": True}
                return None, {"error": "segment %d (copy): %s" % (i, why)}
            _say("  seg %d/%d copy   [%d,%d) %d frames untouched, %.1fs" %
                 (i + 1, len(plan), a, b, b - a, time.time() - st))
            done_work += piece_work(kind, a, b)
            spent += time.time() - st - (procs.held_seconds() - held)
            continue
        # No RPU on an HDR10 source: there is no payload to slice and x265 is not told about
        # Dolby Vision at all. seg_rpu stays None and build_x265_command omits both flags.
        seg_rpu = None
        if rpu:
            seg_rpu = seg_hevc + ".rpu"
            ok, why = slice_rpu(rpu, a, b, rpu_frames, seg_rpu, abort=abort)
            if not ok:
                if cancel.stopped(abort):
                    return None, {"error": cancel.REASON, "cancelled": True}
                return None, {"error": "segment %d RPU: %s" % (i, why)}
        ok, why = encode_segment(source, a, b, seg_rpu, seg_hevc, cover=cover, abort=abort, **how)
        if not ok:
            if cancel.stopped(abort):
                return None, {"error": cancel.REASON, "cancelled": True}
            return None, {"error": "segment %d: %s" % (i, why)}
        _say("  seg %d/%d encode [%d,%d) %d frames, %d black%s, %.0fs" %
             (i + 1, len(plan), a, b, b - a, sum(hi - lo for lo, hi, _f in cover),
              ", %d with a box over a word" % len(painted) if painted else "", time.time() - st))
        done_work += piece_work(kind, a, b)
        spent += time.time() - st - (procs.held_seconds() - held)
    report["stages"]["encode"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1), "segments": len(plan)}

    # THE COUNT IS COMPLETED AND WHAT FOLLOWS IS NAMED (live-caught 2026-12-28 on Drive). The
    # loop reports a segment as it BEGINS, so the row read "38 of 39 segments, about 20s left"
    # through the join, the sound and the mux: three and a half minutes there, and they grow
    # with the film.
    progress.progress("render", len(plan), len(plan), "segments")
    if not whole:
        # Each piece was counted when it was made or found, and the edition is counted once more in the
        # checks. out_frames == total_frames when nothing is decided to cut: a cut render is
        # expected to be SHORTER than its source.
        n = sum(b - a for _kind, a, b in plan)
        if n != out_frames:
            return None, {"error": "the pieces are %d frames, expected %d" % (n, out_frames)}
        if keep_picture(segdir, None if is_cut else made_of(manifest), seg_paths, abort=abort) is None:
            return None, {"error": cancel.REASON, "cancelled": True}

    # --- audio -------------------------------------------------------------------------------
    t0, _load0 = time.time(), batch.load_average()
    progress.note(SOUNDING)
    aidx = probe.pick_english_audio(probe.audio_streams(j))
    audio_path = None
    # What the mute gate will listen for after the mux: exactly the spans and speakers the audio
    # command below is given, so the two can never disagree about what was decided.
    listen_for, fills, sound_seconds = None, None, None
    if aidx is not None:
        # TWO KINDS OF MUTE, BOTH ON EVERY SPEAKER: a word where it is said (word_mutes),
        # and a picture moment decided "black screen and muted" for its whole span
        # (full_mute_moments). Nothing else mutes.
        full = mute_spans(full_mute_moments(sm), rate)
        if full:
            report["full_mutes"] = {"spans": len(full),
                                    "seconds": round(sum(h - l for l, h in full), 2)}
            _say("audio: %d blacked-out moment(s) muted whole, %.1fs"
                 % (len(full), sum(h - l for l, h in full)))

        if is_cut:
            # V3 cut-mode audio. TWO differences from the copy-mode branch below, both
            # deliberate. (1) EVERY track is carried, not just the English one: the cut
            # edition is a VidAngel-master copy, and dropping the surround commentary
            # tracks would be a loss no mute asked for. Indices are positions within the
            # container's audio stream list — the same domain probe.audio_streams and
            # `-map 0:a:%d` use. (2) The mutes are REMAPPED original -> cut BEFORE the
            # seconds conversion (cutlist.remap_spans), then applied after concat in
            # cut-timeline seconds by build_cut_audio_command, so a mute spanning a cut
            # boundary never needs clipping per piece. Output is a container mkv: one
            # elementary stream cannot hold several tracks.
            #
            spans = cut_mute_spans(approved_mutes(sm), kept, total_frames, rate)
            report["audio_channels"] = {
                "layout": None, "muted": [], "isolated": False,
                "note": "cut mode carries all %d track(s) and mutes them whole — "
                        "per-channel mutes skipped" % len(_astreams)}
            _say("audio: cut mode — per-channel mutes skipped, all %d track(s) carried whole"
                 % len(_astreams))
            audio_path = os.path.join(out_dir, "audio.mkv")
            r = procs.run_capture(render.build_cut_audio_command(
                versions.FFMPEG, source, list(range(len(_astreams))), kept, rate, spans,
                audio_path), abort=abort)
        else:
            spans = mute_spans(word_mutes(sm), rate)
            # A MUTED WORD TAKES EVERY SPEAKER (user-dictated 2026-12-27, of Drive's edition:
            # "I can still hear the swear word, even though it was 'cut', it is quieter but I
            # can still hear it. All audio tracks should mute when something bad is said", and
            # "don't use any audio that happens at the same time as the swear word"). Until
            # then a word was muted on the dialogue speaker alone (his rule of 2026-09-23:
            # "all mutes should be speaker based"; channels.dialogue_channels), and the word
            # was still in the front left and right of the mix, 10 dB down. Nothing that plays
            # while the word is said is kept now. The edition carries this one track.
            astream = (probe.audio_streams(j) or [])[aidx] if aidx < len(probe.audio_streams(j)) else {}
            layout = astream.get("channel_layout")
            targets = ()
            report["audio_channels"] = {"layout": layout, "muted": [], "isolated": False,
                                        "note": "every speaker is silent for a muted word"}
            _say("audio: %d muted word span(s), every speaker silent for each" % len(spans))
            audio_path = os.path.join(out_dir, "audio.eac3")
            # THE WORD IS AS GONE AS IT WAS; what its silence took with it comes back (user,
            # 2026-12-27: "you can use audio outside of that block to fill it in with ai, but
            # don't use any audio that happens at the same time as the swear word"). Off, or
            # whenever a fill cannot be made, this is the plain command it always was.
            # Made by a pass that was stopped after it (keep_made): about five seconds a word.
            sound_id = made_of([plain_sound(source, aidx, astream, spans, full, rate, audio_path),
                                filled_by, remade_scenes(sm, rate)]
                               + ([soundfill.spoken_lines(said_rec)] if said_rec else []))
            kept = made(audio_path, sound_id)
            fills, all_there = kept_fills((kept or {}).get("fills"))
            if kept and all_there:
                fill_info = kept.get("info") or {}
                _say("audio: made by an earlier run")
            else:
                forget_made(audio_path)
                failed, fills, fill_info = sound_track(source, aidx, astream, spans, full, rate,
                                                       out_dir, audio_path, fill=filled_by,
                                                       abort=abort,
                                                       scenes=remade_scenes(sm, rate),
                                                       voices=said_rec)
                if failed:
                    return None, failed
                if "fallback" not in fill_info:
                    # Plain silence only because the fill could not be made THIS time is not
                    # kept: the next run may have the card, or the model, that this one lacked.
                    keep_made(audio_path, sound_id, info=fill_info,
                              fills=(fills or {}).get("path"))
            # As it was made and not as it was asked for: a word said to its end makes its mute longer.
            spans = voices.made_with(spans, fills)
            listen_for = (list(spans), list(full), list(targets or ()))
            report["sound_fill"] = fill_info
            _say("audio: " + fill_line(fill_info))
            r = None
        if r is not None and r.aborted:
            return None, {"error": cancel.REASON, "cancelled": True}
        if r is not None and r.returncode != 0:
            return None, {"error": "audio encode failed: %s" % (r.stderr or "").strip()[:300]}
        # Gate the encoded track BEFORE muxing, on its duration rather than its exit code — the exit
        # code is 0 for a track that stopped twenty minutes early. In cut mode the track covers the
        # KEPT frames, so the expectation is the output frame count, not the source length.
        picture_seconds = timing.frames_to_seconds(out_frames, rate) or 0.0
        got = render.audio_duration(audio_path, abort=abort)
        if cancel.stopped(abort):
            return None, {"error": cancel.REASON, "cancelled": True}
        if got is None:
            return None, {"error": "filtered audio duration is unreadable against %.3fs of picture — "
                                   "refusing to mux a track that cannot be checked" % picture_seconds}
        ok, why_length, sound_seconds = render.sound_length_verdict(got, picture_seconds)
        if not ok and got < picture_seconds and not is_cut:
            # Is the FILM's sound as short? Its packets say, and the whole file is read for it, so
            # only a track that came out short is asked about.
            film_end = render.audio_duration(source, index=aidx, abort=abort)
            if cancel.stopped(abort):
                return None, {"error": cancel.REASON, "cancelled": True}
            ok, why_length, sound_seconds = render.sound_length_verdict(
                got, picture_seconds,
                None if film_end is None else film_end - float(probe.start_of(vs)))
        if not ok:
            return None, {"error": why_length}
        if not is_cut:
            over = (probe.length_of(_astreams[aidx]) or 0.0) - picture_seconds
            if over > 1.0:
                why_length = ("as long as the picture; %.1f s of sound after the last picture left "
                              "out" % over)
            _say("audio: " + why_length)
            # THE FINISHED SOUND IS HEARD ONCE MORE, before the picture is joined to it (lastlisten.py).
            # A word that is still in it is muted and this same render walked through again, where only
            # the sound is made anew. The scan's words are what tells a real one from a guess: a render
            # asked for without them (no `proxy`) says that it was not heard.
            report["last_listen"] = "not heard once more: the scan is not at hand"
            if proxy:
                what, why, line = listened.step(
                    sm, map_path, audio_path, out_dir, os.path.dirname(proxy), rate, picture_seconds,
                    list(spans) + list(full), soundfill.spoken_lines(said_rec) if said_rec else [],
                    listened_as, abort=abort)
                if what == "cancelled":
                    return None, {"error": cancel.REASON, "cancelled": True}
                if what == "stop":
                    return None, {"error": why}
                _say("last listen: " + line)
                if what == "again":
                    out, after = run(**asked)
                    return out, both(report, after, t_start)
                report["last_listen"] = line
            # Not before: a round more makes the one voice anew and takes the rest from there.
            soundfill.forget(os.path.join(out_dir, soundfill.DIR_NAME, soundfill.KEPT))
        report["stages"]["audio"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                     "mutes": len(spans),
                                     "full_mutes": len(full),
                                     "duration_s": round(got, 3), "length": why_length,
                                     "muted_seconds": round(sum(h - l for l, h in spans), 2),
                                     "full_muted_seconds": round(sum(h - l for l, h in full), 2)}
        _say("audio: E-AC3 640k with %d word mute(s) (%.1fs) and %d full mute(s) (%.1fs), in %.0fs"
             % (len(spans), sum(h - l for l, h in spans), len(full),
                sum(h - l for l, h in full), time.time() - t0))
    else:
        _say("audio: source has no audio track")

    # --- mux and gate --------------------------------------------------------------------------
    progress.note(MUXING)
    out_name = edition_file_name(sm)
    out_path = os.path.join(out_dir, out_name)
    if os.path.exists(out_path + VERIFIED_SUFFIX):
        os.unlink(out_path + VERIFIED_SUFFIX)
    forget_made(out_path)
    # THE RATE IS GIVEN (fps=rate), never left to the stream: mkvmerge otherwise stamps each
    # stretch of a spliced stream from that stretch's own timing headers, and the source's
    # packets and x265's need not agree (render.picture_length_verdict; it was None until
    # 2026-12-27, and nothing downstream timed the picture).
    if not procs.allow_files(len(seg_paths) + SPARE_FILES):
        return None, {"error": "the picture is %d pieces, more files than this machine lets LocalAngel open at once"
                               % len(seg_paths)}
    cmd = render.build_mux_command(versions.MKVMERGE, seg_paths, audio_path, out_path, texts=worded, fps=rate,
                                   seed=render_digest(sm, described, filled_by, voiced_by, worded_by)[:16],
                                   audio_language=(probe.audio_language(probe.audio_streams(j), aidx)
                                                   if aidx is not None else None))
    r = procs.run_capture(cmd, abort=abort)
    if r.aborted:
        if os.path.exists(out_path):
            os.unlink(out_path)                     # half a file, and as big as the film
        return None, {"error": cancel.REASON, "cancelled": True}
    if r.returncode not in (0, 1) or not os.path.exists(out_path):
        if os.path.exists(out_path):
            os.unlink(out_path)                     # and on a disk that filled up, the room for it
        return None, {"error": "mux failed: %s" % render.mux_error(r.stdout or r.stderr)}
    if r.returncode == 1:
        # mkvmerge's rc=1 is "warnings"; it is accepted, but only AFTER the gates below, and the
        # text is recorded either way rather than swallowed.
        report["mux_warnings"] = (r.stdout or "").strip()[-500:]

    note = {"identity": render_digest(sm, described, filled_by, voiced_by, worded_by), "has_dv": has_dv,
            "mastering": master_display is not None, "fills": (fills or {}).get("path"),
            "audio": len(_astreams) if (is_cut and audio_path) else (1 if audio_path else 0),
            "sound_s": sound_seconds,
            "sound": report.get("sound_fill"), "last_listen": report.get("last_listen")}
    if not is_cut:
        # FROM HERE A STOP COSTS ONE CHECK, not the join, the sound and the mux (keep_made).
        keep_made(out_path, **note)
    return proven(finish(out_path, source, sm, note, report, rate, total_frames, out_frames, colours,
                         track_list, active, listen_for=listen_for, fills=fills, is_cut=is_cut,
                         upload_to=upload_to, abort=abort, t_start=t_start, stages_file=stages_file))


def both(first, after, t_start):
    """PURE but for the clock. The report of a render that was walked through twice for its last listen:
    the second's, with the time of both."""
    for name, stage in (first.get("stages") or {}).items():
        then = (after.get("stages") or {}).get(name)
        if isinstance(then, dict) and "seconds" in stage and "seconds" in then:
            then["seconds"] = round(then["seconds"] + stage["seconds"], 1)
    if "total_seconds" in after:
        after["total_seconds"] = round(time.time() - t_start, 1)
    return after


def finish(out_path, source, sm, note, report, rate, total_frames, out_frames, colours, track_list,
           active, listen_for=None, fills=None, is_cut=False, upload_to=None, abort=None,
           t_start=0.0, stages_file=None):
    """(out_path, report), or (None, the failure): from the edition put together to the edition
    on the NAS. Every check, then the intermediates go, the sidecars are written and it is sent.

    A STOP IS NOT A REFUSAL (2026-12-28). Deactivate in the last check used to delete the file
    the check was reading, and Activate joined the picture, made the sound and put the file
    together again. The file stays, `note` (keep_made) says which checks have passed on exactly
    these bytes, and the next run begins at the one that was stopped. A check that says NO
    leaves neither the file nor what it was put together from: only the encoded pieces."""
    out_dir = os.path.dirname(out_path)
    segdir = os.path.join(out_dir, "segments")
    passed = dict(note.get("passed") or {})

    def passes(check, verdict):
        passed[check] = verdict
        if not is_cut:
            keep_made(out_path, **dict(note, passed=passed))

    def refuse(why, said=None, of_a_box=False):
        if cancel.stopped(abort) or (said or {}).get("cancelled"):
            return None, {"error": cancel.REASON, "cancelled": True}
        os.unlink(out_path)
        forget_made(out_path, os.path.join(segdir, WHOLE_NAME))
        no = {"error": "output rejected: %s (shipped nothing)" % why}
        if of_a_box:                     # the sound has no part in it, and there is a way back (run)
            no["uncovered"] = said.get("refused") or []
        else:
            forget_made(os.path.join(out_dir, SOUND_NAME))
        return None, no

    # The gates that hold the frame beside a black screen to the film's own are given it with the box it may carry.
    boxes, size, beside_a_box = boxes_by_frame(sm), None, None
    if boxes:
        size = int(sm["media"]["width"]), int(sm["media"]["height"])
        beside_a_box = boxqc.reader(source, boxes, size, rate, abort)

    # The gates compare the SHIPPED file: in cut mode that is the KEPT frames, so the expectation
    # is out_frames on both sides, not the source length (out_frames == total_frames when not
    # cut — kept_ranges([], total) is the whole film). rpu_frames from the source no longer
    # describes the output; every piece of it was counted as it was made.
    if "counts" not in passed:
        ok, why = render.verify_output(out_path, out_frames, out_frames, expect_dv=note["has_dv"],
                                       expect_mastering=note["mastering"], rate=rate,
                                       expect_colours=colours, abort=abort)
        if not ok:
            return refuse(why)
        # Cut mode ships EVERY track in a container; copy mode ships the single filtered E-AC3.
        aok, awhy = render.verify_audio(
            out_path, note.get("sound_s") or timing.frames_to_seconds(out_frames, rate) or 0.0,
            note["audio"])
        if not aok:
            return refuse(awhy)
        passes("counts", why + "; " + awhy)

    # THE MASK GATE. Every gate above this one counts things: frames, RPUs, audio seconds. All three
    # pass perfectly on a file where the black rectangles landed in the wrong place, or where the
    # filter chain was silently dropped and the render is simply the source re-encoded — the counts
    # do not change when the picture does. This is the only gate that looks at the PIXELS, so it is
    # the only one that can tell the difference between a film that was filtered and one that merely
    # finished rendering.
    #
    # It probes control points outside each box as well as inside, so a render that blacked out the
    # whole frame cannot pass by covering everything, and it fails on an unreadable probe rather
    # than skipping it. Like every other gate here it ships nothing on failure.
    progress.step("qc")
    if "mask" not in passed:
        mok, mreport = maskqc.check(out_path, sm, tracks=track_list, source=source, abort=abort,
                                    on_progress=checking("checking the black screens"), read=beside_a_box)
        report["mask_qc"] = mreport
        if not mok:
            return refuse(mreport.get("error") or mreport.get("verdict") or "mask QC failed",
                          mreport)
        passes("mask", mreport.get("verdict") or "mask QC passed")

    # THE EDGE GATE. The mask gate asks whether the frame beside a black screen is NOT black,
    # and a frame of the hidden scene is not black: twice (2026-12-27, a copy that began a
    # keyframe early; 2026-12-28, a frame ffmpeg repeated) a hidden frame was shown beside a
    # black screen with every gate above passing. This one reads the frame before and the
    # frame after EVERY black range from the edition and the same frame from the source, and
    # ships nothing where they are different pictures (edgeqc). The same read holds the black
    # frame next to each to black: the mask gate above reads the ends of eight black screens
    # at most. A source that cannot be read refuses nothing and is said in the report. Not
    # in cut mode: there the edition's frame numbers are not the source's.
    if not is_cut and "edges" not in passed:
        beside = checking("checking the frame either side of each black screen")
        eok, ereport = edgeqc.check(out_path, source, mask_spans(track_list), rate, total_frames,
                                    read=beside_a_box, abort=abort, on_progress=beside)
        report["edge_qc"] = ereport
        if not eok:
            return refuse(ereport.get("error") or "edge QC failed", ereport)
        _say(ereport["verdict"])
        passes("edges", ereport["verdict"])

    # THE BOX GATE. A box that goes with a written word is no black screen, so none of the above looks for
    # it, and one frame without it is a word somebody can read: every frame that carries one is read back (boxqc).
    if boxes and "boxes" not in passed:
        bok, breport = boxqc.check(out_path, source, boxes, mask_spans(track_list), rate, size, total_frames, abort=abort,
                                   on_progress=checking("checking the box over a written word"))
        report["box_qc"] = breport
        if not bok:
            return refuse(breport.get("error") or "box QC failed", breport, of_a_box=True)
        _say(breport["verdict"])
        passes("boxes", breport["verdict"])

    # THE MUTE GATE. The same question for the sound, and it had never been asked: the audio
    # gates above count one track of the right length, and both numbers are unchanged on an
    # edition whose mutes never happened. This one LISTENS to every muted span, on the speakers
    # it was muted on, and ships nothing if a word or a muted stretch can be heard (muteqc;
    # added 2026-12-27 after a synthetic track showed ffmpeg refusing a film-sized mute list).
    if listen_for is not None and "mutes" not in passed:
        # A filled word is held to its fill, the stricter question (muteqc.check, `fills`):
        # the film's own sound from that time under the same limit a silent mute is held to.
        qok, qreport = muteqc.check(out_path, listen_for[0], listen_for[1], listen_for[2],
                                    abort=abort, on_stage=listening, fills=fills,
                                    ends=note.get("sound_s"))
        report["mute_qc"] = qreport
        if not qok:
            return refuse(qreport.get("error") or "mute QC failed", qreport)
        _say(qreport["verdict"])
        passes("mutes", qreport["verdict"])

    why = "; ".join(passed[k] for k in ("counts", "mask", "edges", "boxes", "mutes") if k in passed)
    report["output"] = out_path
    report["verify"] = why
    mark_verified(out_path, sm["fingerprint"], note["identity"], why)
    forget_made(out_path, os.path.join(out_dir, SOUND_NAME))
    _say("verified: %s" % why)
    # The step keeps what it found. It used to be closed only by the upload beginning, which
    # keeps no line: a finished film's page read "Quality check 6m 39s" and nothing else,
    # where an edition reused from an earlier run shows this same verdict (2026-12-28).
    progress.done("qc", why)

    # --- reclaim the intermediates -------------------------------------------------------------
    # Only AFTER the gate. Until the output is verified these are the resumable work; once it is,
    # they are one more copy of a 30 GB film on the engine's disk, and a
    # five-film batch that kept them would fill the disk on film three.
    freed = drop_pieces(segdir)
    report["stages"]["cleanup"] = {"freed_bytes": freed}
    _say("cleanup: %.1f GB of intermediates released" % (freed / 1e9))

    # --- sidecars ------------------------------------------------------------------------------
    # Written AFTER the gate, never before: a sidecar describing a file that was rejected is a
    # sidecar that outlives the reason it was wrong.
    stem = os.path.splitext(out_path)[0]
    side = {"ass": sidecars.write_ass(stem + ".ass", track_list, active, rate,
                                      int(sm["media"]["width"]), int(sm["media"]["height"]))}
    # The EDL's timecodes are frames/rate — ORIGINAL domain. After a cut the first removed span
    # makes every later row point the wrong way (the shipped file is shorter, and frames drift
    # apart by the removed length), so in cut mode it is skipped with a note rather than shipped
    # subtly wrong. The ASS overlay has the same original-domain timestamps and stays written for
    # now; recorded as a limitation in docs/VIDANGEL.md "V3".
    mutes = approved_mutes(sm)
    if mutes and not is_cut:
        side["edl"] = sidecars.write_edl(stem + ".edl", mutes, rate)
    elif mutes and is_cut:
        side["edl"] = "skipped: original-domain timecodes are wrong after a cut"
        report["sidecars_skip"] = "edl"
    report["sidecars"] = side

    # --- upload --------------------------------------------------------------------------------
    if upload_to:
        failed = _ship(out_path, upload_to, abort, report, sm, stages_file)
        if failed:
            return None, failed

    report["total_seconds"] = round(time.time() - t_start, 1)
    return out_path, report



def edition_file_name(sm):
    """PURE. What this map's edition is called. Named after the file as it is called on the NAS
    TODAY (`nas_name`, set by the runner as the render starts) and not as it was queued: Magnet
    renames library files, the edition goes in beside the file where it is now, and Drive's
    first edition said "[2160p UHD BluRay HEVC ...]" next to an original that by then said
    "[2160p UHD BluRay HDR10 DV HEVC ...]" (2026-12-27)."""
    return render.edition_name(sm.get("nas_name") or sm["source_name"], sm.get("tier") or "PG",
                               sm.get("plan_custom"))


def silent_frames(sm):
    """PURE. [(lo, hi)] frames whose sound is wholly off, in frame order: the spans of
    full_mute_moments (a scene decided black AND muted, and a stretch VidAngel takes the sound
    of). A muted word is not one: around it the scene is heard."""
    return [(int(m["start_frame"]), int(m["end_frame"])) for m in full_mute_moments(sm)]


def wording_of(sm):
    """PURE. The level whose wording this edition's lines have: the map's (plan.wording), else its own. It says how
    plainly a line tells what happened, never what is filtered."""
    return sm.get("wording") or sm.get("tier")


def banned_in(sm):
    """The words no line of this edition may have (describe.banned_by). One it MUTES is another answer than one it
    only doesn't write: exact wording would print it over the very sound it is muted in."""
    lx, _why = lexicon.load(voices.LEXICON)
    return describe.banned_by(lx, sm.get("tier"), sm.get("mutes"))


def reasons_for(sm, track_list, rate, filled_by, is_cut=False, voiced=None):
    """{id: the reason on that black screen} (captions.lines_for), at the level describe.py times its sentences by.
    `voiced`: a scene somebody speaks in is not silent, and its reason does not say so."""
    return captions.lines_for(
        track_list, approved_cut_masks(sm) if is_cut else approved_visual(sm), rate,
        tier=describe.reason_level(wording_of(sm), banned_in(sm)), remade=remade_frames(sm, rate, filled_by), voiced=voiced)


def spoken_for(sm, track_list, rate, scan_dir):
    """([row], info): the film's own captions for its black screens WHOSE SOUND IS OFF
    (spoken.where_silent, spoken.lines), from what the scan left in `scan_dir`. A black screen
    that keeps its sound gets none: the line is heard (user-dictated 2026-12-27: "the
    subtitles shouldn't appear on blacked blocks that still have sound"). Each line is worded
    for the map's level and settings, or left out at them (lineword.fit). Never raises and never fails a
    render: with nothing to read the answer is ([], {"why": ...}) and a black screen is as it
    was."""
    try:
        quiet = spoken.where_silent(track_list, silent_frames(sm))
        if not quiet:
            return [], {"why": "every black screen of this film keeps its sound, so what is "
                               "said there is heard and not printed", "shown": 0}
        cues, words, why = spoken.load(scan_dir)
        if why:
            return [], {"why": why, "shown": 0}
        lx, _lx_why = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))
        rows, info = spoken.lines(quiet, cues, words, rate,
                                  spoken.hush(sm.get("moments"), rate, lx))
        if not rows and not info.get("muted"):
            info["why"] = "nothing is said during this film's silent black screens"
            return rows, info
        # Last, so that whatever is shown or spoken of these lines is at the edition's level.
        rows, worded = lineword.fit(rows, sm.get("moments"), rate, sm.get("tier"), **texttracks.told_as(sm))
        info.update(worded, shown=len(rows))
        if not rows and worded["left_out"]:
            info["why"] = ("every line said during this film's silent black screens is left "
                           "out at its level")
        return rows, info
    except Exception as e:  # noqa: BLE001 - a caption must never be what fails a render
        return [], {"why": "the film's captions could not be read: %s" % e, "shown": 0}


def texts_for(sm, source, j, vs, rate, total_frames, aidx, proxy, out_dir, abort=None):
    """(rec, info): the film's own subtitles and chapters as this edition has them (texttracks.make).
    The full track comes from the scan's lines, the track of foreign lines from the film itself.
    Never raises and never fails a render."""
    try:
        def reader(film, tracks, folder, abort=None):
            custom = os.path.join(folder, "words.json")
            subtitles.save_json(custom, sorted(lx.index))
            return subtitles.read_all(
                film, j.get("streams") or [], folder, versions.FFMPEG,
                ocr=lambda m, o, c, cb, ab: worker.run_ocr(m, o, c, on_progress=cb, abort=ab), custom_words=custom,
                run=lambda argv, ab: procs.run_capture(argv, abort=ab), abort=abort, picture_start=vs.get("start_time"),
                tracks=tracks)
        lx, _why = lexicon.load(voices.LEXICON)
        scanned, _words, _none = spoken.load(os.path.dirname(proxy or ""))
        r = procs.run_capture(texttracks.build_chapters_command(versions.FFPROBE, source), abort=abort)
        chapters = json.loads(r.stdout or "{}").get("chapters") if not r.returncode else []
        stride = int((sm.get("extraction") or {}).get("stride") or 1)
        rec, info = texttracks.make(
            source, j.get("streams") or [], chapters, sm, mask_spans(build_tracks(sm, stride)), rate, total_frames, scanned, lx,
            probe.audio_language(probe.audio_streams(j), aidx) if aidx is not None else None, out_dir, reader,
            late=probe.start_of(vs), abort=abort)
    except Exception as e:  # noqa: BLE001 - subtitles must never be what fails a render
        rec, info = None, {"why": "the film's subtitles could not be put in: %s" % e}
    if rec or info.get("why"):
        _say("subtitles: %d foreign line(s) and %d line(s) of the full track go in, %d chapter(s)%s" % (
            info.get("foreign") or 0, info.get("full") or 0, info.get("chapters") or 0,
            "; " + info["why"] if info.get("why") else ""))
    return rec, info


def voicing(sm):
    """What the lines behind this film's silent black screens are said by: voices.made_by() (the
    model, the revision and the rules) where it has a scene with its sound off and the model is on this
    machine, else None: they are printed. One of the things an edition depends on
    (render_digest)."""
    if not (silent_frames(sm) or word_mutes(sm)) or not voices.model_ready()[0]:
        return None
    # An edition made before nobody spoke in such a scene is not the answer; a film without one keeps its own.
    try:
        nobody = young_scenes(sm, (sm.get("media") or {}).get("rate"))
    except Exception:  # noqa: BLE001 - then nobody speaks in it at all (voices_for)
        nobody = "in all of it"
    return voices.made_by() + ("/nobody speaks %s" % (nobody,) if nobody else "")


def young_scenes(sm, rate):
    """PURE. [(start_s, end_s)] in which nobody is given a voice, at any level (voices.ensure's `young`; decided
    2026-12-29, before the plot): a black screen, or a stretch whose sound alone goes, that is a scene of a body
    with somebody young in it. told.young says so, asked once for each with every moment of the map that
    lies in it: one sentence may name who is there and another what happens. A mute that is in none, a
    remark, is asked about by itself. Where it breaks nobody can say, and nobody speaks."""
    rows = (sm.get("vidangel") or {}).get("timeline")

    def young(moments):
        try:
            return told.young(moments, rows)
        except Exception:  # noqa: BLE001 - in doubt the child is safe and the scene has no voice
            return True

    def within(m, some):
        return any(int(m["start_frame"]) < int(o["end_frame"]) and int(m["end_frame"]) > int(o["start_frame"]) for o in some)
    scenes = []
    for m in sorted(approved_visual(sm) + [m for m in approved_mutes(sm) if _sound_only(m)],
                    key=lambda m: int(m["start_frame"])):
        if scenes and int(m["start_frame"]) <= max(int(o["end_frame"]) for o in scenes[-1]):
            scenes[-1].append(m)
        else:
            scenes.append([m])
    scenes += [[m] for m in word_mutes(sm) if not any(within(m, some) for some in scenes)]
    return mute_spans([m for some in scenes if young(
        [m for m in sm.get("moments") or [] if within(m, some)]) for m in some], rate)


def voices_for(sm, heard, heard_info, track_list, rate, source, aidx, astreams, scan_dir, out_dir,
               abort=None, words=True, refused=None):
    """(rec, info): voices.ensure for the lines `heard` (spoken_for's, worded for the level) and,
    with `words`, for a clean word in every mute and the lines of a long one (said_in_mutes). None in a film
    whose own sound is in another language: an English word in a Korean sentence is nobody's.
    `rec` is what is said and where, for the sound step, or None: then every line stays a caption
    and info["why"] says why. Never raises."""
    none = {"of": len(heard or []), "spoken": 0, "left": {}, "voices": 0, "why": ""}
    muted = words and word_mutes(sm)
    if not heard and not muted:
        return None, none
    if aidx is None or aidx >= len(astreams or []):
        return None, dict(none, why="the film has no sound to learn a voice from")
    if (probe.audio_language(astreams, aidx) or "").split("-")[0] not in subtitles.ENGLISH + texttracks.NOT_NAMED:
        return None, dict(none, why="the film's own sound is not in English")
    try:
        young = young_scenes(sm, rate)
        cues, transcript, _why = spoken.load(scan_dir)
        heard, cues = voices.in_sentences(heard, cues), voices.in_sentences(cues, cues)
        progress.note(SAYING)
        sentences, longer, listen = said_in_mutes(sm, track_list, rate, cues, transcript) if muted else ([], [], [])
        return voices.ensure(
            heard, spoken.where_silent(track_list, silent_frames(sm)), rate, source, aidx,
            astreams[aidx], mute_spans(word_mutes(sm), rate), cues, transcript, heard_info.get("track"), out_dir,
            avoid=mute_spans(approved_visual(sm) + sound_off(sm), rate), level=sm.get("tier"), abort=abort,
            on_progress=lambda n, total: progress.note("%s (%d of %d)" % (SAYING, n, total)),
            sentences=sentences, longer=longer, listen=listen, young=young, plan=sm.get("plan"),
            shots=sm.get("shots"), black=[(t["start_frame"], t["end_frame"]) for t in track_list or []],
            **dict(texttracks.told_as(sm), **({"refused": refused} if refused else {})))
    except Exception as e:  # noqa: BLE001 - a voice must never be what fails a render
        return None, dict(none, why="the voices could not be made: %s" % e)


def mutes_are_said(is_cut, filled_by):
    """PURE. Is there a clean word in a mute, and the lines of a long one? Not with "Fill muted words"
    switched off (filling's None): a mute is plain silence then. The lines behind a silent black screen
    are said all the same. Nor in cut mode, where the times would be others."""
    return bool(filled_by) and not is_cut


def said_in_mutes(sm, track_list, rate, cues, transcript):
    """(sentences, lines, spans): what a clean word is said in for every muted word (muteword.py says
    which word, cleanword.py in what), the lines of a mute far longer than its word, and where in it the
    voiceprint may listen for who says them (longmute.py). No mute is to be left empty. A mute
    behind a silent black screen is not one: its whole line is said there. Nothing when that cannot
    be told, and the captions are said without them."""
    try:
        quiet = [(q["start_frame"], q["end_frame"]) for q in spoken.where_silent(track_list, silent_frames(sm))]
        lx = lexicon.load(voices.LEXICON)[0]
        rows, _info = muteword.cover(sm.get("moments"), cues, transcript, rate, lx, sm.get("tier") or "PG", quiet,
                                     **texttracks.told_as(sm))
        never = mute_spans(word_mutes(sm), rate)
        return (cleanword.sentences(rows, cues, transcript, rate, never),
                longmute.lines(rows, sm.get("moments"), transcript, rate, never, cues),
                longmute.listen(rows, sm.get("moments"), cues, transcript, rate, never, lx))
    except Exception as e:  # noqa: BLE001 - a word must never be what fails a render
        print("[pass2] no clean words for the mutes: %s" % e, flush=True)
        return [], [], []


def voiced_frames(rec, rate):
    """PURE. [(lo, hi)] frames in which a made voice says a line (captions.lines_for's
    `voiced`)."""
    fps = captions._fps(rate)
    return [(int(l["lo"] * fps / voices.RATE), int(math.ceil(l["hi"] * fps / voices.RATE)))
            for l in soundfill.spoken_lines(rec) if l.get("kind") != voices.WORD]


def read_not_heard(sm, heard):
    """f(lo, hi) -> how many characters of the film's own captions begin in those frames of a
    scene whose SOUND IS OFF. There they are read and not heard, so the sentence above them
    is given that much less to say (describe.plan's `busy`). Where the sound is kept there is
    no caption at all (spoken_for), and a row handed in from there costs nothing."""
    silent = silent_frames(sm)

    def busy(lo, hi):
        n = 0
        for r in heard or []:
            f = int(r["start_frame"])
            if int(lo) <= f < int(hi) and any(a <= f < b for a, b in silent):
                n += len(str(r.get("text") or "").replace("\n", " "))
        return n
    return busy


def checking(what):
    """What a gate on the finished file says while it runs: `what` and how far it is.

    Live-caught 2026-12-28 on Pulp Fiction, the second film (46 black screens, 421 mutes): the
    checking step read "0/None" for minutes. Every reading is a decode of a 4K file."""
    return lambda n, total: progress.note("%s (%d of %d)" % (what, n, total))


def listening(key, count):
    """The mute gate's line: it hears all its words in one pass of the track, then all its
    scenes in another, so it can say what it is listening to and not how far it is."""
    noun = {"words": "muted word", "fills": "filled word"}.get(key, "muted scene")
    progress.note("listening to %d %s%s" % (count, noun, "" if count == 1 else "s"))


FILLING = "filling the muted words"


REMAKING = "making the sound of the muted words and scenes"


def plain_sound(source, aidx, astream, spans, full, rate, audio_path):
    """PURE. The command that makes the edition's track with its mutes as plain silence. Also
    what a finished track is known by (run): every span of every mute is in it."""
    return render.build_audio_command(
        versions.FFMPEG, source, aidx, spans, audio_path, rate,
        layout=(astream or {}).get("channel_layout"), channel_mutes=None,
        source_channels=(astream or {}).get("channels"), full_mutes=full,
        clock=(astream or {}).get("clock"))


def as_long_as_their_words(spans, full, said, make):
    """`make(spans, said)`, (fills, why), with the word mutes as long as the words of `said` that go on beyond them
    (voices.widened). A word that could not be proven in the track is left out and the track made once more without
    it: the film's half of the word beside it is to be heard again."""
    while True:
        fills, why = make(voices.widened(spans, said, full), said)
        less = voices.only_spoken(said, fills)
        if less is said:
            return fills, why
        said = less


def sound_track(source, aidx, astream, spans, full, rate, out_dir, audio_path, fill=None,
                abort=None, scenes=None, voices=None):
    """(failed, fills, info). The edition's one track at `audio_path`.

    With the fill on (`fill` is filling()'s answer) and a word to fill or a scene to give its
    background back (`scenes`, remade_scenes), the track is made with its muted words filled
    from the sound round them, those scenes carrying their own room, and PROVEN as it is encoded
    (soundfill.track, muteqc.fill_proof); `fills` is then the record the mute gate holds
    the finished edition to. Off, or whenever that cannot be made, it is the plain command
    it always was (render.build_audio_command), `fills` is None and `info` says why. NEVER
    A GATE: the only failures are the plain command's own and a cancel.

    `voices` is voices.ensure's record: the lines a character says where the film's sound is
    off. They are put in with the fill switched off too, and `info["voices"]` says how many
    are heard: a line that was to be spoken is not printed."""
    # Where no shot may be heard, a scene that plays and that one is told of is not left to play as it is by a
    # machine that cannot make it: with nothing to make the room with, all of it is silent.
    loud = [s for s, on in zip(scenes or [], soundfill.played(scenes, full)) if on and s[3:] and s[3] and s[4:]]
    if loud and not (fill and not soundfill.unmakeable("violent")):
        full, scenes, loud = sorted(list(full) + [s[:2] for s in loud]), [s for s in scenes if s not in loud], []
    info = {"off": True, "mutes": soundfill.all_silent(spans, full, soundfill.SWITCHED_OFF)}
    lines = soundfill.spoken_lines(voices)
    if (fill and (spans or scenes)) or lines:
        doing = REMAKING if scenes or lines else FILLING
        progress.note(doing)
        fills, why = as_long_as_their_words(spans, full, voices, lambda spans, voices: soundfill.track(
            source, aidx, astream, spans, full, out_dir, audio_path, abort=abort,
            on_progress=checking(doing), scenes=scenes, voices=voices, ask=bool(fill), keep=True,
            prove=lambda path, rec: muteqc.fill_proof(path, rec, abort=abort)))
        if fills is not None:
            n, of, left = soundfill.summary(fills)
            if fill:
                info = {"filled": n, "of": of, "left": left,
                        "by": fills.get("identity"), "device": fills.get("device")}
            info["mutes"] = soundfill.mute_summary(fills)
            if lines:
                info["voices"] = soundfill.voice_summary(fills)
            if fill and scenes:
                info["scenes"] = soundfill.scene_summary(fills)
                info["violent"] = soundfill.scene_summary(fills, soundfill.VIOLENT)
                info["story"] = soundfill.story(fills)
            return None, fills, info
        if why == cancel.REASON or cancel.stopped(abort):
            return {"error": cancel.REASON, "cancelled": True}, None, info
        full = sorted(list(full) + [s[:2] for s in loud])
        info = dict({"fallback": why} if fill else info, mutes=soundfill.all_silent(spans, full, why))
        if lines:
            info["voices"] = {"spoken": 0, "of": len(lines), "left": {why: len(lines)}}
        progress.note(SOUNDING)
    r = procs.run_capture(plain_sound(source, aidx, astream, spans, full, rate, audio_path),
                          abort=abort)
    if r.aborted:
        return {"error": cancel.REASON, "cancelled": True}, None, info
    if r.returncode != 0:
        return {"error": "audio encode failed: %s" % (r.stderr or "").strip()[:300]}, None, info
    return None, None, info


def fill_line(info):
    """PURE. What the report says of a film's muted words, its scenes and its generated lines."""
    line, got, mutes = _fill_line(info), info.get("voices") or {}, info.get("mutes")
    reasons = lambda whys: ", ".join("%d %s" % (n, why) for why, n in sorted((whys or {}).items()))
    if mutes:
        line += "; mutes: %d with a voice, %d with background only, %d silent%s" % (
            mutes["voice"], mutes["background"], mutes["silent"],
            " (%s)" % reasons(mutes["why"]) if mutes.get("why") else "")
    lost = [e for e in info.get("story") or [] if e["now"] == "lost"]
    if lost:
        line += "; %d sound(s) of the story lost (%s)" % (len(lost), ", ".join(
            "%s %d:%02d:%02d" % (e["name"], e["at"] // 3600, e["at"] % 3600 // 60, e["at"] % 60)
            for e in lost))
    others = [e for e in info.get("story") or [] if e["now"] == "other"]
    if others:
        line += "; %d shot(s) told by another sound (%s)" % (len(others), ", ".join(
            "%s %d:%02d:%02d" % (e.get("as"), e["at"] // 3600, e["at"] % 3600 // 60, e["at"] % 60) for e in others))
    if got.get("of"):
        line += "; %d of %d generated line(s) heard%s" % (
            got["spoken"], got["of"], " (%s): what is missing is neither heard nor printed"
            % reasons(got["left"]) if got.get("left") else "")
    return line


def _fill_line(info):
    if info.get("off"):
        return "muted words are plain silence, the fill is switched off in Settings"
    if "fallback" in info:
        return "muted words are plain silence, the fill could not be made: %s" % info["fallback"]
    left = info.get("left") or {}
    line = "%d of %d muted word(s) filled from the sound round them by %s" % (
        info.get("filled") or 0, info.get("of") or 0, info.get("by"))
    if left:
        line += "; %d left silent (%s)" % (sum(left.values()), ", ".join(
            "%d %s" % (n, why) for why, n in sorted(left.items())))
    said = []
    for key, what in (("scenes", "muted scene(s) keep their background"),
                      ("violent", "violent scene(s) have milder sounds")):
        got = info.get(key) or {}
        if not got.get("of"):
            continue
        rest = ["%.1fs of them silent" % got["silent_s"]] if got.get("silent_s") else []
        rest += ["%d %s" % (n, why) for why, n in sorted((got.get("left") or {}).items())]
        said.append("%d of %d %s%s" % (got["kept"], got["of"], what,
                                       " (%s)" % "; ".join(rest) if rest else ""))
    if not said:
        return line
    return "; ".join([line] + said) if info.get("of") else "%s, by %s" % ("; ".join(said), info.get("by"))


def summaries_for(sm, track_list, rate, proxy, out_dir, summaries=True, abort=None, busy=None):
    """([note], info): the sentences that say what is going on behind this film's black screens
    (describe.ensure). With the "AI summaries" switch off the model is not asked at all and the
    answer is ([], {"off": True}): a black screen then carries its reason alone. `busy` is
    read_not_heard's answer. What VidAngel's own people wrote of these scenes comes first
    (told.events) and needs no model."""
    if not summaries:
        return [], {"off": True}
    progress.note("describing what is behind the black screens")
    banned, level = banned_in(sm), wording_of(sm)

    def too_slow(jobs):
        """Those of these lines that would hold the film up (linetime.py)."""
        found, why = linetime.left_out(jobs, abort=abort)
        if why:
            print("[pass2] how long the lines of the black screens take could not be asked: %s" % why, flush=True)
        return found
    rows, slow = (sm.get("vidangel") or {}).get("timeline"), set()
    try:
        young = told.quiet(track_list, approved_visual(sm), rows)
    except Exception as e:  # noqa: BLE001 - never what fails a render, and never a reason to look
        print("[pass2] who is in the black screens could not be asked, so none is described: %s" % e, flush=True)
        return [], {"why": "who is in them could not be asked (%s)" % e}
    try:
        slow = too_slow(told.asked(approved_visual(sm), rows, level))
        rows = [dict(r, description=None) if r.get("description") in slow else r for r in rows or []] if slow else rows
        said = told.events(track_list, approved_visual(sm), rows, rate, level, banned, busy)
    except Exception as e:  # noqa: BLE001 - a sentence must never be what fails a render
        print("[pass2] VidAngel's sentences could not be used: %s" % e, flush=True)
        said = []
    out, info = describe.ensure(
        track_list, approved_visual(sm), sm.get("shots"), rate, proxy,
        os.path.join(out_dir, "describe"), banned=banned, abort=abort,
        on_progress=lambda n, total: progress.note(
            "describing what is behind the black screens (%d of %d)" % (n, total)),
        on_frames=lambda n, total: progress.note(
            "reading the frames behind the black screens (%d of %d)" % (n, total)),
        tier=level, busy=busy, told=said, too_slow=too_slow, young=young)
    if young:
        info.setdefault("dropped", {})["black screen(s) not described, somebody young is in the scene"] = len(young)
    if slow:
        info.setdefault("dropped", {})
        info["dropped"][describe.TOO_SLOW] = info["dropped"].get(describe.TOO_SLOW, 0) + len(slow)
    return out, info


def describing(summaries=True, model_dir=None, sm=None):
    """What an edition's black screens are described by: describe.identity() (the model and the
    wording) while the "AI summaries" switch is on AND the model is on this machine, else None;
    and with them what VidAngel wrote of this film's scenes, where its map `sm` has any
    (told.digest): a film scanned again for its sentences is another edition, one without them
    is the one it was. One of the things an edition depends on (render_digest)."""
    if not summaries:
        return None
    ready = describe.model_ready(model_dir) if model_dir else describe.model_ready()
    by = describe.identity() if ready[0] else None
    said = told.digest(approved_visual(sm), (sm.get("vidangel") or {}).get("timeline")) if sm else None
    return by if said is None else "%s+told/w%d/%s" % (by or "", describe.WORDING, said)


def filling(sound_fill=True, model_dir=None):
    """What an edition's muted words are filled by: soundfill.identity() (the model and the
    fill's revision) while the fill is switched on, room tone alone without its model, and None
    switched off. One of the things an edition depends on (render_digest)."""
    if not sound_fill:
        return None
    ready = soundfill.model_ready(model_dir) if model_dir else soundfill.model_ready()
    if not ready[0]:
        return "room tone/r%d" % soundfill.FILL_REV
    return soundfill.identity(model_dir) if model_dir else soundfill.identity()


def render_digest(sm, described=None, filled=None, voiced=None, worded=None):
    """PURE. What a rendered edition depends on: every moment as decided, the tier, what its
    black screens are described by (`described`, from describing()) and what its muted words
    are filled by (`filled`, from filling()). A state change, a re-save or a note does not
    move it; a decision, a box or a span does."""
    keep = ("id", "category", "label", "start_frame", "end_frame", "decision", "observations",
            "coarse_boxes", "manual_box", "tracks", "body_box", "faces", "boxes")
    moments = [dict((k, m.get(k)) for k in keep if k in m) for m in sm.get("moments") or []]
    # PICTURE_REV: an edition made by an older renderer is not the edition this map makes now.
    # describe: nor is one made before its black screens said what is going on, by another
    # model or wording, or with the summaries switched the other way (2026-12-27). None with
    # the switch off or the model not on this machine, so an edition made without the lines is
    # made again once they can be written, and one made with them is not shipped as one without.
    what = {"tier": sm.get("tier"), "moments": moments, "picture": PICTURE_REV,
            "describe": described}
    # fill: the same for the sound in a muted word (2026-12-28). The key is there ONLY when
    # the edition is filled, so every edition made before there were fills, or with them off,
    # keeps the digest it has: none is made again for a feature it does not use.
    if filled is not None:
        what["fill"] = filled
    # voices: the same again, for who says the lines behind its silent black screens (voicing).
    if voiced is not None:
        what["voices"] = voiced
    # texts: and for its subtitles and chapters (texts_for).
    if worded is not None:
        what["texts"] = worded
    what["words"] = WORDS_REV
    # told: a setting that was moved, and only then: a map that spells out its level's own is no other edition.
    how, tier = texttracks.told_as(sm), sm.get("tier")
    own = {"silly": plan_mod.silly(None, tier), "wording": tier, "mutes": describe.words_muted(tier)}
    how["mutes"] = describe.words_muted(tier, how["mutes"])
    moved = dict((k, sorted(v) if k == "mutes" else v) for k, v in how.items() if v is not None and v != own[k])
    if moved:
        what["told"] = moved
    if no_shots(sm) != plan_mod.no_shots(None, tier):
        what["no_shots"] = no_shots(sm)
    blob = json.dumps(what, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


VERIFIED_SUFFIX = ".verified.json"


def mark_verified(out_path, fingerprint, digest, verify):
    """Atomic. Written only after every gate passed: this edition, of this source, from these
    decisions, is the one to ship."""
    rec = {"fingerprint": fingerprint, "digest": digest, "size": os.path.getsize(out_path),
           "verify": verify}
    tmp = out_path + VERIFIED_SUFFIX + ".part"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, out_path + VERIFIED_SUFFIX)


def verified_output(out_path, fingerprint, digest):
    """The marker record when `out_path` is a gated edition of this source from these decisions,
    else None.

    WHY (review 2026-10-07): Deactivate now reaches the upload, but the segments and elementary
    stream are reclaimed after the gate — so a stopped upload used to cost a full re-render, and
    mkvmerge's random SegmentUID made the new file's head differ, so the staged upload was thrown
    away too. Reusing the gated file keeps the bytes, and with them the stage, identical."""
    try:
        with open(out_path + VERIFIED_SUFFIX) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    try:
        size = os.path.getsize(out_path)
    except OSError:
        return None
    if rec.get("fingerprint") != fingerprint or rec.get("digest") != digest or rec.get("size") != size:
        return None
    return rec


# WHAT A STOPPED RENDER HAS FINISHED (user-dictated 2026-10-07: "it should continue where it
# left off when re-activated, not at the beginning of the step"). The encoded pieces were always
# kept; the sound and the file put together of them were made again, and a
# stop during the checks deleted that file (found 2026-12-28). Each has a note beside it now,
# written once it is whole, naming what it was made from.
#
# THE PIECES ARE THE PICTURE (2026-12-30). They were joined into one stream first, as big as the film, for mkvmerge
# alone, and with it a film was on the disk four times: The Odyssey (83 GB) had no room anywhere. mkvmerge reads the
# pieces as that one stream (render.build_mux_command) and writes the same edition to the byte (test_carryon.py),
# and no piece goes before the edition of it is proven, so a kill at any moment costs what it always did.
# Valid ONLY because `--repeat-headers` puts in-band VPS/SPS/PPS and an IDR at the start of every piece: each one is
# decodable by itself, and one after the other they are a conforming stream.
MADE_SUFFIX = ".made.json"
WHOLE_NAME, SOUND_NAME = "picture", "audio.eac3"
JOINED_NAME = "masked.hevc"                     # what a render before that has left behind
SPARE_FILES = 200                               # open at once beside the pieces: the sound, the subtitles, this engine's own


def made_of(what):
    """PURE. One short name for everything a file was made from."""
    return hashlib.sha1(json.dumps(what, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def keep_made(path, identity, **more):
    """Atomic. `path` is finished, from what `identity` names; `more` is told back by made()."""
    tmp = path + MADE_SUFFIX + ".part"
    with open(tmp, "w") as f:
        json.dump(dict(more, identity=identity, size=os.path.getsize(path)), f)
    os.replace(tmp, path + MADE_SUFFIX)


def made(path, identity):
    """The note of `path` when it is the very file that was finished, from the same things."""
    try:
        with open(path + MADE_SUFFIX) as f:
            note = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(note, dict) or note.pop("size", None) != _size(path) or _size(path) is None:
        return None
    return note if note.get("identity") == identity else None


def keep_picture(folder, identity, paths, abort=None):
    """`paths`, every piece of the picture in `folder` and in order, are made and counted: noted by name and size, unless
    `identity` is None. None, and nothing noted, when stopped."""
    if cancel.stopped(abort):
        return None
    if identity is not None:
        note = os.path.join(folder, WHOLE_NAME + MADE_SUFFIX)
        with open(note + ".part", "w") as f:
            json.dump({"identity": identity, "pieces": [[os.path.basename(p), os.path.getsize(p)] for p in paths]}, f)
        os.replace(note + ".part", note)
    return paths


def kept_picture(folder, identity):
    """The pieces a run before this one noted, when they are all still the size they had, else None."""
    try:
        with open(os.path.join(folder, WHOLE_NAME + MADE_SUFFIX)) as f:
            note = json.load(f)
        pieces = [(os.path.join(folder, name), size) for name, size in note["pieces"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if note.get("identity") != identity or not pieces or any(_size(p) != size for p, size in pieces):
        return None
    return [p for p, _size_then in pieces]


def drop_joined(folder):
    """The stream an engine before 2026-12-30 joined the pieces into: nobody reads it, and it is as big as the film."""
    for name in os.listdir(folder):
        if name.startswith(JOINED_NAME):
            os.unlink(os.path.join(folder, name))


def forget_made(*paths):
    """`paths` are about to be made again, or were refused, or are no longer needed."""
    for p in paths:
        try:
            os.unlink(p + MADE_SUFFIX)
        except OSError:
            pass


def kept_fills(path):
    """(the fill record at `path`, True), (None, True) when the sound had none, or (_, False) when
    what the mute gate holds a filled word to is not all there: that sound cannot be proven."""
    if not path:
        return None, True
    rec = soundfill.load(path)
    return rec, rec is not None and all(os.path.isfile(rec[k]) for k in ("fills", "taken", "film")
                                        if rec.get(k))


def put_together(out_path, identity):
    """The note of an edition that was put together and not yet proven, or None."""
    note = made(out_path, identity)
    return note if note and kept_fills(note.get("fills"))[1] else None


def drop_unproven(out_dir, keep=None):
    """An edition put together for other choices is never going to be sent: it goes, or its 40 GB would
    sit there through the next render. Stopped before it was proven, or proven and never uploaded
    (run asks this only when it has none of these very choices to send)."""
    for name in os.listdir(out_dir):
        for suffix in (MADE_SUFFIX, VERIFIED_SUFFIX):
            path = os.path.join(out_dir, name[:-len(suffix)])
            if name.endswith(".mkv" + suffix) and path != keep:
                for p in (path, path + suffix):
                    if os.path.exists(p):
                        os.unlink(p)


def _size(path):
    """A file's size, or None when it cannot be read."""
    try:
        return os.path.getsize(path)
    except OSError:
        return None


# What the Render row says once every segment is made (run): the stages that follow.
SOUNDING = "making the sound"
SAYING = "saying the lines behind the black screens"
MUXING = "putting the picture and the sound together"


def shipped_line(remote, nbytes):
    """PURE. What the Upload step keeps once the edition is on the NAS: its name, which is what
    to look for in Plex, and its size. The finished page read "Upload 5m 57s" and nothing else
    (2026-12-28). "checked" is the upload's own gate: transfer.upload answers ok only after the
    size and the sampled ranges are read back."""
    parts = []
    if remote:
        parts.append(os.path.basename(str(remote)))
    if nbytes:
        parts.append("%.1f GB" % (int(nbytes) / 1e9))
    parts.append("checked on the NAS")
    return ", ".join(parts)


def _ship(out_path, upload_to, abort, report, sm=None, stages_file=None):
    """Upload the gated edition. Returns None on success, else the failure report: "cancelled", or
    "upload_failed", which is not the film's fault (the runner tries it again, and what was sent
    stays on the NAS to continue from). `stages_file` is where a part-sent edition is written
    down, so one nobody will finish can be taken away (stages.py)."""
    import transfer
    import streamgate
    on_wait = lambda why, waited: (progress.waiting(why),
                                   _say("upload waiting: %s (%d min)" % (why, waited // 60)))
    # Not while Plex is streaming (streamgate): a filtered edition is tens of gigabytes. Asked
    # again once the transfer gate is held (transfer._gated), because a wait for the gate can make
    # this answer stale (review 2026-10-07).
    if not streamgate.wait_for_no_stream(abort=abort, on_wait=on_wait):
        return {"error": cancel.REASON, "cancelled": True, "output": out_path}

    def ready(block):
        if block:
            return streamgate.wait_for_no_stream(abort=abort, on_wait=on_wait)
        return not (streamgate.throttle_enabled() and streamgate.streaming()[0])
    final, film = upload_to.rstrip("/") + "/" + os.path.basename(out_path), None
    if stages_file and sm:
        film = sm["fingerprint"]
        stages.discard(stages_file, stages.others(stages.load(stages_file), final, film))
        stages.begin(stages_file, final, film)
    t0, _load0 = time.time(), batch.load_average()
    progress.step("upload", unit="bytes")
    xfer = progress.TransferReport(key="upload", link=transfer.link_now)
    limiter = streamgate.StreamLimiter(on_change=xfer.throttled)
    # abort reaches the upload (2026-10-07): Deactivate stops it, and the staged bytes stay on the
    # NAS for the next attempt — which re-sends the SAME gated file (verified_output), so they match.
    ok, remote, uwhy = transfer.upload(
        out_path, upload_to, limit=limiter, abort=abort,
        on_progress=xfer.bytes, on_wait=progress.waiting, ready=ready)
    if not ok and cancel.stopped(abort):
        return {"error": cancel.REASON, "cancelled": True, "output": out_path}
    if not ok:
        return {"error": "upload failed: %s" % uwhy, "output": out_path, "upload_failed": True}
    if film:
        stages.end(stages_file, final)
    progress.done("upload", shipped_line(remote, _size(out_path)))
    report["stages"]["upload"] = {"load_start": _load0, "load_end": batch.load_average(),
                                  "seconds": round(time.time() - t0, 1), "remote": remote,
                                  "detail": uwhy}
    _say("upload: %s" % uwhy)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion Pass 2 — render one approved film")
    ap.add_argument("map", help="path to the film's segment map JSON")
    ap.add_argument("source", help="LOCAL path to the source film")
    ap.add_argument("--out", default=None)
    ap.add_argument("--seg-seconds", type=int, default=shots_mod.SEG_SECONDS)
    ap.add_argument("--no-copy", action="store_true",
                    help="re-encode every frame instead of copying the unmasked ones. Slower and "
                         "lossier; use only if a player rejects the spliced stream")
    ap.add_argument("--upload", default=None,
                    help="remote directory to push the finished edition to (the ORIGINAL's own "
                         "directory — Plex groups editions by location)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    out, report = run(a.map, a.source, a.out, a.seg_seconds, a.upload,
                      allow_copy=not a.no_copy)
    if a.json:
        print(json.dumps(report, indent=1))
    elif out is None:
        print("FAILED: %s" % report.get("error"))
    else:
        print("\n--- Pass 2 complete in %.0fs ---" % report["total_seconds"])
        print("  %s" % out)
    return 0 if out else 1


if __name__ == "__main__":
    sys.exit(main())
