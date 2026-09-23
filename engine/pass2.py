"""Pass 2: render the approved film. Every unmasked pixel comes back out untouched.

This is the half that ships a file, so it is the half that has to be paranoid. The contract is
inherited verbatim from Visionary's dvcap (user-dictated): THERE IS NO UNCAPPED FALLBACK and no
degraded success. RPU missing, encode error, frame-count mismatch, Dolby Vision lost — any of them
fails the stage and ships nothing, because a misaligned file IS the broken file and it would look
fine right up until the moment it didn't.

The shape of a run:

    approved moments -> tracks -> per-segment sendcmd + drawbox -> native-DV x265 -> concat
                                -> E-AC3 audio with the approved mutes -> mkvmerge -> verify

Three invariants do the load-bearing work, and all three are established before this module runs:

  1. Every encode-segment boundary is a shot cut, and every moment lives inside one shot. So no
     moment spans a segment boundary and each segment's sendcmd script is self-contained. The one
     exception is a shot longer than the segment ceiling, which is split mid-shot — and that is
     exactly what masks.carry_over exists for.
  2. Masking does not change frame count, so the source's own RPU lines up one-to-one and never
     needs regenerating. Discretion does no DV analysis at all.
  3. Frame numbers, not seconds, everywhere. Seeks, sendcmd timestamps and mute spans all come off
     the same rational rate through the same midpoint helper.

Resume is identity-checked: the manifest records the fingerprint, the tier and a digest of every
decision, and any mismatch WIPES the segment directory rather than mixing two renders. A segment
directory half-built from a previous set of decisions is the kind of bug that produces a file that
is correct for 90 minutes and wrong for ten.
"""

from __future__ import print_function

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

import masks
import probe
import render
import segmap
import shots as shots_mod
import sidecars
import timing
import tracks as tracks_mod
import versions

SCRATCH = os.path.expanduser("~/discretion-scratch")

# The peak ceiling, inherited from Visionary's MEASURED SHIELD direct-play limit rather than
# recomputed. The filtered edition's audio is E-AC3 640k, so on paper it leaves ~7 Mbps more
# headroom than the TrueHD stream this number was measured against — that headroom is deliberately
# not spent. The 80 Mbps ceiling was measured on the whole muxed stream, and the only number
# actually proven to direct-play is this one.
VIDEO_CAP_MBPS = versions.DV_STREAM_CEILING_MBPS - versions.TRUEHD_HEADROOM_MBPS

MASK_DECISIONS = ("black_box", "blackout")
MUTE_DECISIONS = ("mute", "bleep")


def _say(msg):
    print(msg, flush=True)


# ---- pure selection and planning ---------------------------------------------------------

def approved_visual(sm):
    """PURE. Moments Adam approved for a visual mask, in frame order.

    `skip` and `doesnt_count` are both absent here on purpose: skip is not implemented as a render
    action (the whole premise is that the story keeps playing) and doesn't-count means exactly what
    it says."""
    return sorted([m for m in sm.get("moments") or []
                   if m.get("category") != "language"
                   and m.get("decision") in MASK_DECISIONS],
                  key=lambda m: int(m["start_frame"]))


def approved_mutes(sm):
    """PURE. Moments Adam approved for silencing, in frame order.

    `bleep` is accepted and rendered as a mute: a tone would have to be mixed at the source's
    sample rate and channel layout, and a mute is the behaviour that was actually specified."""
    return sorted([m for m in sm.get("moments") or []
                   if m.get("decision") in MUTE_DECISIONS],
                  key=lambda m: int(m["start_frame"]))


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


def samples_for(moment, detections):
    """PURE. [(frame, [box, ...])] — this moment's own detections, grouped by frame.

    Restricted by span AND by label, including the labels merged into it as `also`: those describe
    the same subject, so their boxes belong in the same track, while a different subject detected
    in the same frames must not be pulled into this moment's box."""
    labels = {moment.get("label")} | set(moment.get("also") or [])
    lo, hi = int(moment["start_frame"]), int(moment["end_frame"])
    by_frame = {}
    for frame, label, _score, box in detections or []:
        if label not in labels or not (lo <= int(frame) < hi):
            continue
        by_frame.setdefault(int(frame), []).append(tuple(box))
    return sorted(by_frame.items())


def track_for(moment, detections, rate, stride):
    """One moment -> one mask track, with the blackout fallback where localisation is not real.

    A `blackout` decision is honoured directly. A `black_box` with no detections in its span has
    nothing to track: it falls back to its coarse box if it has one, and to a full-frame blackout if
    it does not — never to a guessed rectangle, which is the one outcome the spec rules out."""
    if moment.get("decision") == "blackout":
        return {"id": moment.get("id"), "label": moment.get("label"),
                "start_frame": int(moment["start_frame"]),
                "end_frame": int(moment["end_frame"]),
                "keyframes": [], "escalated_to_blackout": True,
                "escalation_reason": "blacked out in review"}
    samples = samples_for(moment, detections)
    if not samples:
        coarse = moment.get("coarse_boxes") or []
        if not coarse:
            return {"id": moment.get("id"), "label": moment.get("label"),
                    "start_frame": int(moment["start_frame"]),
                    "end_frame": int(moment["end_frame"]),
                    "keyframes": [], "escalated_to_blackout": True,
                    "escalation_reason": "approved for a box but nothing was localised in its span"}
        samples = [(int(moment.get("peak_frame", moment["start_frame"])),
                    [tuple(coarse[0])])]
    return tracks_mod.build_track(moment, samples, rate, stride)


def build_tracks(sm, detections, stride):
    """PURE-ish. Every approved visual moment's track, with manual keyframe edits preserved.

    A track already stored on the moment with `manual: true` keyframes is NOT rebuilt — Adam's
    edits are the one thing in this pipeline that cannot be re-derived."""
    rate = sm["media"]["rate"]
    out = []
    for m in approved_visual(sm):
        existing = m.get("tracks")
        if existing and any(k.get("manual") for k in (existing.get("keyframes") or [])):
            out.append(existing)
            continue
        out.append(track_for(m, detections, rate, stride))
    return out


def decisions_digest(sm):
    """PURE. A stable digest of everything that changes the rendered pixels.

    Deliberately excludes buckets, confidences and notes: re-running Pass 1 with a different
    threshold changes all three without changing a single approved mask, and a digest that moved
    would throw away hours of finished segments for nothing."""
    parts = []
    for m in sorted(sm.get("moments") or [], key=lambda x: str(x.get("id"))):
        if m.get("decision", "pending") == "pending":
            continue
        parts.append("%s|%s|%s|%d|%d" % (m.get("id"), m.get("category"), m.get("decision"),
                                         int(m["start_frame"]), int(m["end_frame"])))
        for k in (m.get("tracks") or {}).get("keyframes") or []:
            if k.get("manual"):
                parts.append("  k|%s|%s|%s|%s|%s" % (k.get("frame"), k.get("x"), k.get("y"),
                                                     k.get("w"), k.get("h")))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def manifest_identity(sm, source_frames, rpu_frames):
    """PURE. What a segment directory is allowed to be reused for. Any difference wipes it."""
    return {"schema": segmap.SCHEMA_VERSION,
            "fingerprint": sm.get("fingerprint"),
            "tier": sm.get("tier"),
            "source_frames": int(source_frames),
            "rpu_frames": int(rpu_frames),
            "decisions": decisions_digest(sm)}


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


# ---- resumable segment directory ---------------------------------------------------------

def ensure_segdir(path, identity):
    """(dir, reused). Identity-checked resume: a manifest mismatch WIPES rather than mixes.

    Visionary learnt this the expensive way — a stale segment directory produces a file that is
    correct for most of its runtime and wrong for the rest, which is far worse than starting over."""
    manifest = os.path.join(path, "manifest.json")
    if os.path.isdir(path) and os.path.exists(manifest):
        try:
            with open(manifest) as f:
                if json.load(f) == identity:
                    return path, True
        except (ValueError, OSError):
            pass
        shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)
    tmp = manifest + ".part"
    with open(tmp, "w") as f:
        json.dump(identity, f, indent=1, sort_keys=True)
    os.replace(tmp, manifest)
    return path, False


def slice_rpu(rpu, a, b, total, out_path, dovi_tool=versions.DOVI_TOOL, cfg_path=None):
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
    r = subprocess.run([dovi_tool, "editor", "-i", rpu, "-j", cfg_path, "-o", out_path],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out_path):
        return False, "dovi_tool editor failed: %s" % (r.stderr or "").strip()[:300]
    n = render.rpu_frame_count(out_path, dovi_tool)
    if n != b - a:
        return False, "RPU slice is %d frames, expected %d" % (n, b - a)
    return True, "%d frames" % n


def encode_segment(source, a, b, seg_rpu, out_hevc, rate, mask_filter,
                   master_display, max_cll, cap_mbps=VIDEO_CAP_MBPS):
    """Decode [a, b) with the mask painted in, straight into x265. (ok, reason).

    The pipe is the whole point: ffmpeg's libx265 wrapper is never invoked, so `-dolbyvision 1`'s
    23-frame RPU misalignment cannot happen here by construction."""
    dec = render.build_seg_decode_command(versions.FFMPEG, source, timing.seek_seconds(a, rate),
                                          b - a, mask_filter)
    enc = render.build_x265_command(versions.X265, seg_rpu, out_hevc, cap_mbps,
                                    master_display, max_cll)
    part = out_hevc + ".part"
    enc = [x if x != out_hevc else part for x in enc]
    p1 = subprocess.Popen(dec, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p2 = subprocess.Popen(enc, stdin=p1.stdout, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE)
    p1.stdout.close()
    _o, e2 = p2.communicate()
    e1 = p1.stderr.read()
    p1.stderr.close()
    p1.wait()
    if p2.returncode != 0:
        return False, "x265 failed: %s" % (e2 or b"").decode("utf-8", "replace").strip()[:300]
    if p1.returncode != 0:
        return False, "decode failed: %s" % (e1 or b"").decode("utf-8", "replace").strip()[:300]
    n = render.hevc_frame_count(part)
    if n != b - a:
        os.unlink(part)
        return False, ("segment encoded %d frames, expected %d — the mask filter must not add or "
                       "drop a frame" % (n, b - a))
    os.replace(part, out_hevc)
    return True, "%d frames" % n


def concat_segments(paths, out_path):
    """Byte-concatenate the segments.

    Valid ONLY because `--repeat-headers` puts in-band VPS/SPS/PPS and an IDR at the start of every
    segment, so each one is independently decodable and a plain append is a conforming stream."""
    tmp = out_path + ".part"
    with open(tmp, "wb") as dst:
        for p in paths:
            with open(p, "rb") as src:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    os.replace(tmp, out_path)
    return out_path


# ---- the driver ---------------------------------------------------------------------------

def run(map_path, source, out_dir=None, detections_path=None,
        seg_seconds=shots_mod.SEG_SECONDS, upload_to=None):
    """Render one approved film. Returns (out_path, report). out_path is None on any failure."""
    t_start = time.time()
    report = {"map": map_path, "source": source, "stages": {}}

    if source.startswith("/Volumes/"):
        # Measured 2026-09-23: decoding over SMB produced 35 frames in 13 minutes against ~7,400
        # expected. Pass 2 decodes the film TWICE the length of Pass 1's sample; over the network
        # it would not finish this week.
        return None, {"error": "refusing to render from %s — copy the film local first, this "
                               "decodes every frame" % source}

    sm = segmap.load(map_path)
    if not sm:
        return None, {"error": "could not load segment map %s" % map_path}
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
    actual = probe.packet_frame_count(source)
    if actual != total_frames:
        return None, {"error": "source is %d frames but the map was built against %d — the file "
                               "changed under the review" % (actual, total_frames)}

    dv = probe.dv_info(vs)
    if not dv:
        return None, {"error": "no Dolby Vision in the source — nothing to carry through"}
    if probe.is_refused_profile(dv[0]):
        return None, {"error": "Dolby Vision Profile %d is refused" % dv[0]}
    # Profile 7 is dual-layer and x265 has no enhancement-layer encoder, so the RPU is rewritten
    # to 8.1 on extraction. The base layer alone is a correct HDR10 picture (Dolby calls P7
    # "dual-layer Blu-ray HDR10 compatible") — the loss is the EL refinement, not correctness.
    rpu_mode = 2 if dv[0] == 7 else None

    out_dir = out_dir or os.path.join(SCRATCH, "pass2")
    os.makedirs(out_dir, exist_ok=True)

    # --- RPU ---------------------------------------------------------------------------------
    t0 = time.time()
    rpu = os.path.join(out_dir, "rpu.bin")
    if not os.path.exists(rpu):
        part = rpu + ".part"
        # Atomic: a truncated rpu.bin is reused verbatim by resume and yields wrong DV slices for
        # every segment after the truncation point, silently.
        r = subprocess.run(render.build_rpu_extract_command(versions.DOVI_TOOL, source, part,
                                                            rpu_mode),
                           capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(part):
            return None, {"error": "RPU extract failed: %s" % (r.stderr or "").strip()[:300]}
        os.replace(part, rpu)
    rpu_frames = render.rpu_frame_count(rpu)
    if rpu_frames != total_frames:
        return None, {"error": "RPU/source frame mismatch: rpu %d != source %d — the RPU donor is "
                               "not frame-aligned with the video (shipped nothing)"
                               % (rpu_frames, total_frames)}
    report["stages"]["rpu"] = {"seconds": round(time.time() - t0, 1), "frames": rpu_frames,
                               "mode": rpu_mode}
    _say("rpu: %d frames%s in %.0fs" % (rpu_frames, " (P7 -> 8.1)" if rpu_mode else "",
                                        time.time() - t0))

    # --- tracks ------------------------------------------------------------------------------
    t0 = time.time()
    detections = []
    detections_path = detections_path or os.path.join(os.path.dirname(map_path) or ".",
                                                      "..", "detections.json")
    detections_path = os.path.normpath(detections_path)
    active = tuple(sm["media"].get("active_area") or
                   (sm["media"]["width"], sm["media"]["height"], 0, 0))
    stride = int((sm.get("extraction") or {}).get("stride") or 1)
    if os.path.exists(detections_path):
        with open(detections_path) as f:
            doc = json.load(f)
        w, h = int(sm["media"]["width"]), int(sm["media"]["height"])
        detections = [(d["frame"], d["label"], d["score"],
                       tracks_mod.to_active(tuple(d["box"]), w, h, active))
                      for d in doc.get("detections") or []]
    track_list = build_tracks(sm, detections, stride)
    escalated = [t for t in track_list if t.get("escalated_to_blackout")]
    report["stages"]["tracks"] = {"seconds": round(time.time() - t0, 1),
                                  "tracks": len(track_list), "blackouts": len(escalated),
                                  "detections": len(detections)}
    _say("tracks: %d track(s), %d escalated to blackout, from %d cached detections" %
         (len(track_list), len(escalated), len(detections)))
    for t in escalated:
        _say("  blackout %s: %s" % (t.get("id"), t.get("escalation_reason")))

    # --- segments ----------------------------------------------------------------------------
    # Re-derived from the CACHED scores, not re-detected: the whole storage layout
    # exists so a threshold change never re-runs anything.
    cut_frames = shots_mod.shot_cuts([(f, s) for f, s in (sm.get("cuts") or [])])
    segments = plan_segments(cut_frames, total_frames, rate, seg_seconds)
    segdir, reused = ensure_segdir(os.path.join(out_dir, "segments"),
                                   manifest_identity(sm, total_frames, rpu_frames))
    master_display, max_cll = render.source_mastering(source)
    _say("segments: %d planned%s, cap %d Mbps, master-display %s" %
         (len(segments), " (resuming)" if reused else "", VIDEO_CAP_MBPS,
          "from source" if master_display != render.FALLBACK_MASTER_DISPLAY else "fallback"))

    t0 = time.time()
    seg_paths = []
    for i, (a, b) in enumerate(segments):
        seg_hevc = os.path.join(segdir, "seg%04d.hevc" % i)
        seg_paths.append(seg_hevc)
        if os.path.exists(seg_hevc) and render.hevc_frame_count(seg_hevc) == b - a:
            _say("  seg %d/%d [%d,%d) already done" % (i + 1, len(segments), a, b))
            continue
        seg_rpu = os.path.join(segdir, "seg%04d.rpu" % i)
        ok, why = slice_rpu(rpu, a, b, rpu_frames, seg_rpu)
        if not ok:
            return None, {"error": "segment %d RPU: %s" % (i, why)}
        script = os.path.join(segdir, "seg%04d.sendcmd" % i)
        mask_filter, cmds = masks.build_mask_filter(track_list, active, rate, a, b, script)
        st = time.time()
        ok, why = encode_segment(source, a, b, seg_rpu, seg_hevc, rate, mask_filter,
                                 master_display, max_cll)
        if not ok:
            return None, {"error": "segment %d: %s" % (i, why)}
        _say("  seg %d/%d [%d,%d) %d frames, %d mask command(s), %.0fs" %
             (i + 1, len(segments), a, b, b - a, len(cmds), time.time() - st))
    report["stages"]["encode"] = {"seconds": round(time.time() - t0, 1),
                                  "segments": len(segments)}

    bl = concat_segments(seg_paths, os.path.join(out_dir, "masked.hevc"))
    n = render.hevc_frame_count(bl)
    if n != total_frames:
        return None, {"error": "concatenated stream is %d frames, expected %d"
                               % (n, total_frames)}

    # --- audio -------------------------------------------------------------------------------
    t0 = time.time()
    aidx = probe.pick_english_audio(probe.audio_streams(j))
    audio_path = None
    if aidx is not None:
        spans = mute_spans(approved_mutes(sm), rate)
        audio_path = os.path.join(out_dir, "audio.eac3")
        r = subprocess.run(render.build_audio_command(versions.FFMPEG, source, aidx, spans,
                                                      audio_path, rate),
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None, {"error": "audio encode failed: %s" % (r.stderr or "").strip()[:300]}
        report["stages"]["audio"] = {"seconds": round(time.time() - t0, 1),
                                     "mutes": len(spans),
                                     "muted_seconds": round(sum(h - l for l, h in spans), 2)}
        _say("audio: E-AC3 640k with %d mute(s), %.1fs silenced, in %.0fs" %
             (len(spans), sum(h - l for l, h in spans), time.time() - t0))
    else:
        _say("audio: source has no audio track")

    # --- mux and gate --------------------------------------------------------------------------
    out_name = render.edition_name(sm["source_name"], sm.get("tier") or "PG")
    out_path = os.path.join(out_dir, out_name)
    cmd = render.build_mux_command(versions.MKVMERGE, bl, audio_path, out_path, fps=None)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode not in (0, 1) or not os.path.exists(out_path):
        return None, {"error": "mux failed: %s" % (r.stdout or r.stderr or "").strip()[:300]}

    ok, why = render.verify_output(out_path, total_frames, rpu_frames)
    if not ok:
        os.unlink(out_path)
        return None, {"error": "output rejected: %s (shipped nothing)" % why}

    report["output"] = out_path
    report["verify"] = why
    _say("verified: %s" % why)

    # --- sidecars ------------------------------------------------------------------------------
    # Written AFTER the gate, never before: a sidecar describing a file that was rejected is a
    # sidecar that outlives the reason it was wrong.
    stem = os.path.splitext(out_path)[0]
    side = {"ass": sidecars.write_ass(stem + ".ass", track_list, active, rate,
                                      int(sm["media"]["width"]), int(sm["media"]["height"]))}
    mutes = approved_mutes(sm)
    if mutes:
        side["edl"] = sidecars.write_edl(stem + ".edl", mutes, rate)
    report["sidecars"] = side

    # --- upload --------------------------------------------------------------------------------
    if upload_to:
        import transfer
        t0 = time.time()
        ok, remote, uwhy = transfer.upload(out_path, upload_to)
        if not ok:
            return None, {"error": "upload failed: %s" % uwhy, "output": out_path}
        report["stages"]["upload"] = {"seconds": round(time.time() - t0, 1), "remote": remote,
                                      "detail": uwhy}
        _say("upload: %s" % uwhy)

    report["total_seconds"] = round(time.time() - t_start, 1)
    return out_path, report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion Pass 2 — render one approved film")
    ap.add_argument("map", help="path to the film's segment map JSON")
    ap.add_argument("source", help="LOCAL path to the source film")
    ap.add_argument("--out", default=None)
    ap.add_argument("--detections", default=None, help="Pass 1's detections.json")
    ap.add_argument("--seg-seconds", type=int, default=shots_mod.SEG_SECONDS)
    ap.add_argument("--upload", default=None,
                    help="remote directory to push the finished edition to (the ORIGINAL's own "
                         "directory — Plex groups editions by location)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    out, report = run(a.map, a.source, a.out, a.detections, a.seg_seconds, a.upload)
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
