"""Pass 1: scan one film and fill its segment map. Unattended, high recall, resumable.

Runs the whole front half of the pipeline on a single title and leaves behind everything Adam needs
to review it later with nothing local: the segment map, the review assets, and the proxy.

Pass 1 is EXTRACTION-BOUND, measured — 27.4 min/film against ~18 min of detection at 960 — so the
detector runs at a higher inference resolution than the model was exported at. It costs nothing in
wall clock and raises small-subject recall everywhere.
"""

from __future__ import print_function

import argparse
import json
import os
import subprocess
import sys
import time
from fractions import Fraction

import asr
import assets
import audioset
import batch
import bodymask
import cancel
import calibration
import cast
import concepts
import frames as frames_mod
import lexicon
import linearhead
import models
import moments as moments_mod
import probe
import procs
import progress
import resume
import segmap
import series
import shots as shots_mod
import subtitles
import timing
import tracks
import versions
import vidalign
import vidangel
import worker

SCRATCH = os.path.expanduser("~/expurgate-scratch")
TARGET_FPS = 2.0


def _cancelled():
    """PURE. What every stage returns when the film left the queue mid-scan.

    A DISTINCT OUTCOME, NOT A FAILURE, and the distinction is the whole point of the key. A
    cancelled scan must not mark the film failed (there is nothing wrong with it), must not leave a
    segment map (the supervisor would then list a film nobody asked for — that is where the orphan
    map rows in the queue came from), and must not be retried on the next tick. `error` is filled in
    as well so the existing callers that only read that key still print something true."""
    return None, {"error": cancel.REASON, "cancelled": True}


def _say(msg):
    print(msg, flush=True)


def _extract_on_disk(fdir, ddir, proxy, wav, cuts_file, crop_file, stride, rate, tb, vs, total_frames,
                     need_wav, probe_json):
    """(ok, why). Is a COMPLETE extraction for this file already on disk? The same coverage and
    numbering checks the scan applies to a fresh one, plus the side outputs a kill mid-decode leaves
    broken: the proxy must be readable at the film's length, the WAV long enough, and cuts.txt must
    cover every frame (its "frame:" count is the one exact invariant the side files carry)."""
    try:
        if not os.path.isdir(fdir):
            return False, "no frames"
        sampled = frames_mod.sampled_frames(fdir, stride)
        if len(sampled) != frames_mod.expected_samples(total_frames, stride):
            return False, "frames incomplete"
        consistent, cwhy = frames_mod.sample_consistency(fdir, stride, rate, tb,
                                                         start_time=vs.get("start_time"))
        if not consistent:
            return False, cwhy
        if ddir and len([n for n in os.listdir(ddir) if n.endswith(".jpg")]) != len(sampled):
            return False, "detail frames incomplete"
        for path in (cuts_file, crop_file, proxy):
            if not (os.path.exists(path) and os.path.getsize(path) > 0):
                return False, "missing %s" % os.path.basename(path)
        # cuts.txt has a strict invariant size>0 cannot see (2026-12-26): scdet's metadata=print
        # writes one "frame:" line per decoded frame, so an orphaned first run of Saw's import was
        # adopted at 12:49:42 with its cuts.txt still a truncated prefix while its ffmpeg flushed
        # until 12:56. crop.txt stays size>0: its line count is not derivable (6,164 selections
        # vs 12,332 expected samples on that same file — keys are not per-frame).
        cuts_n = frames_mod.cuts_frame_count(cuts_file)
        if cuts_n != int(total_frames):
            return False, "cuts.txt incomplete (%d of %d frames)" % (cuts_n, total_frames)
        film_s = timing.frames_to_seconds(total_frames, rate) or 0.0
        pj = probe.probe(proxy)
        pdur = float(((pj or {}).get("format") or {}).get("duration") or 0)
        if not film_s or abs(pdur - film_s) > 3.0:
            return False, "proxy unreadable or short (%.1fs of %.1fs)" % (pdur, film_s)
        if need_wav:
            if not os.path.exists(wav) or os.path.getsize(wav) < (film_s - 3.0) * 32000:
                return False, "audio incomplete"
        return True, "complete"
    except Exception as e:  # noqa: BLE001 — anything odd means "extract again", never a crash
        return False, "%s: %s" % (type(e).__name__, e)


def _transcript_on_disk(tpath, wav):
    """A whisper transcript of THIS wav: newer than it, readable, and DTW-timed."""
    try:
        if not (os.path.exists(tpath) and os.path.exists(wav)):
            return False
        if os.path.getmtime(tpath) < os.path.getmtime(wav):
            return False
        with open(tpath) as f:
            doc = json.load(f)
        ok, _why = asr.require_dtw(asr.parse_tokens(doc))
        return bool(ok)
    except Exception:  # noqa: BLE001
        return False


def _embeddings_on_disk(npz, revision, frames):
    """Vectors for exactly these frames at this Vision revision (run_embed's own metadata)."""
    try:
        with open(npz + ".json") as f:
            meta = json.load(f)
        return (os.path.exists(npz) and int(meta.get("revision") or -1) == int(revision)
                and int(meta.get("count") or 0) == int(frames))
    except Exception:  # noqa: BLE001
        return False


def _detections_on_disk(djson, stride, frames, persons, size, windows=None):
    """A finished detection of these frames with these settings (the worker writes it atomically).

    `windows` is the vidangel scoping in source frames (2026-12-26, Saw): a scoped detections.json
    and a full-run one can share stride and frames count, so the doc's windows must match what this
    run would ask for, or the reuse gate adopts the wrong one."""
    try:
        with open(djson) as f:
            doc = json.load(f)
        if int(doc.get("stride") or 0) != int(stride) or int(doc.get("frames") or 0) != int(frames):
            return False
        if bool((doc.get("tiers") or {}).get("persons")) != bool(persons):
            return False
        if size and int(doc.get("size") or 0) != int(size):
            return False
        if [list(w) for w in (windows or [])] != [list(w) for w in (doc.get("windows") or [])]:
            return False
        return isinstance(doc.get("detections"), list)
    except Exception:  # noqa: BLE001
        return False


def _pre_detect_timeline(source, local_runtime):
    """(timeline, reason) for the VIDANGEL-SCOPED detect pass (2026-12-26, Saw). NEVER raises.

    Fetched BEFORE detection so the pass can scope itself to the padded windows around vidangel's
    nudity tags instead of the whole timeline; attach later re-fetches from the same cache, so on a
    warm cache this costs nothing. Same routing as vidalign.attach: an episode path goes through
    timeline_for_episode, a film through timeline_for. `local_runtime` is the LOCAL film's runtime in
    seconds — the fit anchor for episode runtimes, which the vidangel timeline alone may not have."""
    try:
        tv = series.parse_path(source or "")
    except Exception:  # noqa: BLE001
        tv = None
    if tv and tv.get("show"):
        if tv["ep"] is None:
            return None, "season known but episode number missing"
        try:
            return vidangel.timeline_for_episode(tv["show"], tv["year"], tv["season"], tv["ep"])
        except Exception as e:  # noqa: BLE001
            return None, "vidangel fetch failed: %s" % e
    title, year = vidalign.title_year_from_path(source or "")
    if not title:
        return None, "no title/year in source path"
    try:
        return vidangel.timeline_for(title, year, local_runtime)
    except Exception as e:  # noqa: BLE001
        return None, "vidangel fetch failed: %s" % e


def run(source, out_dir=None, tier="PG", size=None, skip_asr=False, skip_detect=False,
        target_fps=TARGET_FPS, skip_probe=False, embed_revision=2, skip_faces=False,
        no_calibration=False, persons=True, person_limit=None, abort=None,
        use_vidangel=True):
    """Scan one film. Returns (segmap_dict, report_dict).

    `abort` is a threading.Event that means "this film has left the queue; stop". It is checked at
    every stage boundary and handed to every child process, because the stages are tens of minutes
    long and a check only between them would still hold the machine for one whole decode. A
    cancelled scan returns `{"cancelled": True}` — see `_cancelled`."""
    t_start = time.time()
    if cancel.stopped(abort):
        return _cancelled()
    ok, why = probe.require_local(source)
    if not ok:
        return None, {"error": why}
    out_dir = out_dir or os.path.join(SCRATCH, "pass1")
    os.makedirs(out_dir, exist_ok=True)
    report = {"source": source, "stages": {}}

    # --- probe and gate -------------------------------------------------------------------
    j = probe.probe(source)
    vs = probe.video_stream(j)
    if not vs:
        return None, {"error": "no video stream in %s" % source}
    rate = vs.get("r_frame_rate")
    tb = vs.get("time_base")
    width, height = int(vs.get("width") or 0), int(vs.get("height") or 0)
    hdr = frames_mod.is_hdr(vs.get("color_transfer"))
    dv = probe.dv_info(vs)
    dv_profile = None
    if dv:
        dv_profile = probe.dv_profile_string(dv[0], dv[1])
        # Mirrored from Pass 2 so a film Pass 2 will refuse is declined BEFORE half an hour of
        # scanning and a review Adam cannot use. A non-DV source is allowed here — Pass 1 only
        # reads pixels — so the verdict is only consulted when the file claims Dolby Vision.
        ok, why = probe.maskable_verdict(dv[0], dv[1], vs.get("color_transfer"))
        if not ok:
            return None, {"error": why}

    total_frames = probe.packet_frame_count(source)
    if total_frames <= 0:
        # Without a frame count there are no shots, and without shots every visual detection is
        # dropped by the shot lookup — Pass 1 would report success having been structurally
        # incapable of producing a single visual moment (live-caught 2026-09-23).
        return None, {"error": "could not read a frame count from %s — refusing to scan, because "
                               "zero frames means zero shots and every detection would be "
                               "silently discarded" % os.path.basename(source)}
    lie = probe.rate_verdict(rate, total_frames, probe.video_span(source))
    if lie:
        # Every frame number downstream is derived from the rate; a wrong one drifts with runtime.
        return None, {"error": "container declares %s but the frames run at %s — refusing to scan "
                               "until the rate is corrected" % lie}

    stride = timing.sample_stride(rate, target_fps)
    _say("probe: %dx%d %s fps, %d frames, hdr=%s dv=%s, sampling every %d" %
         (width, height, rate, total_frames, hdr, dv_profile, stride))
    report["stages"]["probe"] = {"rate": str(rate), "frames": total_frames,
                                 "hdr": hdr, "dv": dv_profile, "stride": stride}

    fp = probe.fingerprint(source)
    sm = segmap.new_map(fp, os.path.basename(source),
                        timing.frames_to_seconds(total_frames, rate) or 0.0,
                        rate, width, height, tb, dv_profile, tier)
    sm["media"]["total_frames"] = total_frames
    # Through pass1_queued, not straight to pass1_running: the machine refuses
    # unscanned -> pass1_running, and set_state returns (ok, reason) rather than raising — so
    # ignoring it left the film in `unscanned` with a fully populated map (live-caught 2026-09-23).
    for state in ("pass1_queued", "pass1_running"):
        ok, why = segmap.set_state(sm, state)
        if not ok:
            return None, {"error": "state machine refused %s: %s" % (state, why)}

    # --- one decode, three artifacts -------------------------------------------------------
    fdir = os.path.join(out_dir, "frames")
    # THE PERSON-CROP TIER'S INPUT. Full-resolution sampled frames, written by the same single decode.
    # Measured on real dense content: the whole-frame pass at 640 found 3 explicit detections where
    # the person tier at native resolution found 64 — the same model, at the resolution it needs.
    ddir = os.path.join(out_dir, "detail") if persons else None
    proxy = os.path.join(out_dir, "proxy.mp4")
    wav = os.path.join(out_dir, "audio.wav")
    audio_streams = probe.audio_streams(j)
    aidx = probe.pick_english_audio(audio_streams)
    t0, _load0 = time.time(), batch.load_average()
    cuts_file = os.path.join(out_dir, "cuts.txt")
    crop_file = os.path.join(out_dir, "crop.txt")
    progress.step("extract")
    # RESUME (user-dictated 2026-10-07): a finished extraction for this exact file and these settings
    # is not decoded again — 14 minutes on Drive (2011). A folder from before stages.json existed is
    # adopted when its output passes the same coverage checks below plus a readable proxy and WAV.
    params_x = {"stride": stride, "persons": bool(persons), "hdr": bool(hdr), "audio_index": aidx,
                "total_frames": total_frames, "size": size}
    reuse_x = resume.reusable(out_dir, fp, "extract", params_x)
    if not reuse_x:
        okx, whyx = _extract_on_disk(fdir, ddir, proxy, wav, cuts_file, crop_file, stride, rate, tb,
                                     vs, total_frames, aidx is not None, j)
        if okx:
            resume.done(out_dir, fp, "extract", params_x, adopted=True)
            reuse_x = True
    if reuse_x:
        _say("extract: reusing the finished extraction from an earlier run")
        ok, why = True, "reused"
        progress.reused("extract", "reused from an earlier run")
    else:
        resume.forget(out_dir, "extract")
        ok, why = frames_mod.extract(source, fdir, proxy, wav, rate, hdr, stride=stride,
                                     audio_index=aidx or 0, with_audio=aidx is not None,
                                     cuts_file=cuts_file, crop_file=crop_file,
                                     pix_fmt=vs.get("pix_fmt"), detail_dir=ddir, abort=abort)
        if cancel.stopped(abort):
            return _cancelled()
        if not ok:
            return None, {"error": why}
        # A fresh extraction makes any half-finished detection checkpoint meaningless.
        try:
            os.unlink(os.path.join(out_dir, "detections.json.progress.jsonl"))
        except OSError:
            pass
    consistent, cwhy = frames_mod.sample_consistency(fdir, stride, rate, tb,
                                                     start_time=vs.get("start_time"))
    if not consistent:
        return None, {"error": "sampled frame numbering is untrustworthy: %s" % cwhy}
    sampled = frames_mod.sampled_frames(fdir, stride)
    # COVERAGE, not just consistency. A decode that dies partway through and still exits 0 leaves a
    # correct PREFIX — every sampled name is exactly k*stride, so the consistency check passes — and
    # Pass 1 then reports success having looked at the first few percent of the film. Nothing
    # downstream can catch it: Pass 2's gates are all frame-count identities between the source, the
    # RPU and the output, and a short SCAN disturbs none of them. The film ships full length with
    # everything after the truncation point unmasked (found 2026-09-23).
    expected = frames_mod.expected_samples(total_frames, stride)
    if len(sampled) != expected:
        return None, {"error": "extraction is short: %d sampled frames, expected %d for %d source "
                               "frames at stride %d — refusing to review a fraction of the film "
                               "and call it scanned" % (len(sampled), expected, total_frames,
                                                        stride)}
    report["stages"]["extract"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                   "frames": len(sampled), "consistency": cwhy}
    ndetail = len([n for n in os.listdir(ddir) if n.endswith(".jpg")]) if ddir and os.path.isdir(ddir) else 0
    if ddir and ndetail != len(sampled):
        # Reported, not fatal: the whole-frame tier still works and is what the pipeline had before.
        # Silently running the person tier over a fraction of the film is the thing to avoid.
        _say("extract: WARNING %d detail frames against %d sampled — the person tier can only run on "
             "the ones that exist" % (ndetail, len(sampled)))
    report["stages"]["extract"]["detail_frames"] = ndetail
    report["stages"]["extract"]["reused"] = bool(reuse_x)
    if not reuse_x:
        resume.done(out_dir, fp, "extract", params_x)
    _say("extract: %d frames%s in %.0fs (%s)"
         % (len(sampled), " + %d detail" % ndetail if ddir else "", time.time() - t0, cwhy))

    sm["extraction"] = {"stride": stride, "target_fps": target_fps, "hdr": hdr,
                        "tonemap": frames_mod.tonemap_chain() if hdr else None,
                        "infer_size": size or None}

    # --- geometry and structure (read off the SAME decode, no extra passes) --------------------
    progress.step("structure")
    t0, _load0 = time.time(), batch.load_average()
    proxy_h = frames_mod.PROXY_HEIGHT
    proxy_w = int(round(width * proxy_h / float(height))) if height else 0
    crop_text = open(crop_file).read() if os.path.exists(crop_file) else ""
    active = frames_mod.accumulate_crop_metadata(crop_text, width, height, proxy_w, proxy_h)
    sm["media"]["active_area"] = list(active)

    cut_text = open(cuts_file).read() if os.path.exists(cuts_file) else ""
    cuts = shots_mod.parse_cuts(cut_text, rate, tb, vs.get("start_time") or 0)
    # The threshold comes from THIS film's score distribution, not a constant: the scale is
    # content-dependent, and an inherited 0.40 found zero cuts on a 4K DV sitcom (3 shots for a
    # whole minute) because its scores never exceeded 0.27.
    shot_cut_frames = shots_mod.shot_cuts(cuts)
    shot_list = shots_mod.shots_from_cuts(shot_cut_frames, total_frames)
    if not shot_list:
        return None, {"error": "no shots derived from %d frames — the shot lookup would discard "
                               "every detection" % total_frames}
    sm["cuts"] = [[f, s] for f, s in cuts]
    sm["shots"] = [[a, b] for a, b in shot_list]
    report["stages"]["structure"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                     "scored_frames": len(cuts), "cuts": len(shot_cut_frames),
                                     "shots": len(shot_list), "active_area": list(active),
                                     "threshold": round(shots_mod.natural_threshold(
                                         [sc for _f, sc in cuts]), 3)}
    _say("structure: %d frames scored -> %d cuts, %d shots (threshold %.2f), active %dx%d+%d+%d "
         "in %.0fs" % (len(cuts), len(shot_cut_frames), len(shot_list),
                       shots_mod.natural_threshold([sc for _f, sc in cuts]),
                       active[0], active[1], active[2], active[3], time.time() - t0))

    new_moments = []

    # --- language ---------------------------------------------------------------------------
    # Heard first (the transcript), then READ (the subtitles), then cross-checked (user-dictated
    # 2026-10-07: "check the language the way it does now, but then cross reference that with the
    # subtitles, that way we know where specific words are, while making sure we don't miss certain
    # words"). See subtitles.py for what each outcome means.
    progress.step("transcribe")
    if cancel.stopped(abort):
        return _cancelled()
    raw_doc = None
    if not skip_asr and aidx is not None and os.path.exists(wav):
        t0, _load0 = time.time(), batch.load_average()
        params_t = {"model": os.path.basename(asr.DEFAULT_MODEL), "audio_index": aidx}
        tpath = os.path.join(out_dir, "transcript.json")
        reuse_t = resume.reusable(out_dir, fp, "transcribe", params_t) and os.path.exists(tpath)
        if not reuse_t and _transcript_on_disk(tpath, wav):
            resume.done(out_dir, fp, "transcribe", params_t, adopted=True)
            reuse_t = True
        if reuse_t:
            with open(tpath) as f:
                words0, _d = asr.words_from_doc(json.load(f))
            why = "reused the transcript from an earlier run"
            progress.reused("transcribe", "reused from an earlier run: %d words" % len(words0 or []))
        else:
            resume.forget(out_dir, "transcribe")
            words0, why = asr.transcribe(wav, os.path.join(out_dir, "transcript"), abort=abort)
            if words0 is not None:
                resume.done(out_dir, fp, "transcribe", params_t)
        if cancel.stopped(abort):
            return _cancelled()
        if words0 is None:
            _say("asr: FAILED — %s" % why)
            report["stages"]["asr"] = {"error": why}
            # VISIBLE, not silent (found 2026-10-07): the scan carries on — subtitles alone can still
            # bring the language to review — but the timeline says the transcript is missing.
            progress.skipped("transcribe", "transcription failed: %s" % why)
        else:
            try:
                with open(os.path.join(out_dir, "transcript.json")) as f:
                    raw_doc = json.load(f)
            except (OSError, ValueError):
                raw_doc = None
            report["stages"]["asr"] = {"load_start": _load0, "load_end": batch.load_average(),
                                       "seconds": round(time.time() - t0, 1), "words": len(words0),
                                       "detail": why}
            _say("asr: %d words in %.0fs (%s)" % (len(words0), time.time() - t0, why))
    else:
        _say("asr: skipped (%s)" % ("no audio track" if aidx is None else "--skip-asr"))
        progress.skipped("transcribe", "no audio track" if aidx is None else "skipped")

    progress.step("subtitles")
    if cancel.stopped(abort):
        return _cancelled()
    t0, _load0 = time.time(), batch.load_average()
    lx, lwhy = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))
    # Read every English subtitle the film has, while the source is still local.
    custom = os.path.join(out_dir, "subs", "custom_words.json")
    os.makedirs(os.path.dirname(custom), exist_ok=True)
    subtitles.save_json(custom, sorted(lx.index))
    params_s = {"tracks": [[t["index"], t["codec"], t["role"]]
                           for t in subtitles.pick_tracks(j.get("streams") or [])]}
    cached = subtitles.load(out_dir) if resume.reusable(out_dir, fp, "subtitles", params_s) else None
    if cached and isinstance(cached.get("cues"), list):
        cues, sub_report = cached["cues"], dict(cached.get("report") or {}, reused=True)
        _say("subtitles: reusing %d subtitle line(s) read by an earlier run" % len(cues))
    else:
        resume.forget(out_dir, "subtitles")
        cues, sub_report = subtitles.read_all(
            source, j.get("streams") or [], out_dir, versions.FFMPEG,
            ocr=lambda m, o, c, cb, ab: worker.run_ocr(m, o, c, on_progress=cb, abort=ab),
            custom_words=custom, run=lambda argv, ab: procs.run_capture(argv, abort=ab),
            abort=abort, say=_say,
            on_progress=lambda d, t: progress.progress("subtitles", d, t, "subtitle lines"))
        if cancel.stopped(abort):
            return _cancelled()
        subtitles.save(out_dir, {"schema": 1, "tier": tier, "report": sub_report, "cues": cues})
        resume.done(out_dir, fp, "subtitles", params_s)
    language = {"words": None, "xref": None, "repair": None}
    if raw_doc is not None:
        # Loops: drop the copies, KEEP a copy the subtitles carry at that moment, and hear every looped
        # stretch again with the decoder's context reset (asr.repair_loops).
        keep = subtitles.make_keep(cues, lexicon) if cues else None
        words, repair = asr.repair_loops(
            raw_doc, wav, os.path.join(out_dir, "subs", "repair"), keep=keep, abort=abort,
            on_region=lambda d, t: progress.progress("subtitles", d, t, "looped stretches re-heard"))
        if cancel.stopped(abort):
            return _cancelled()
        xref = subtitles.cross_reference(words, cues, lx, lexicon, tier)
        if xref["read_only"]:
            subtitles.refine(xref["read_only"], wav, os.path.join(out_dir, "subs", "refine"), lx,
                             asr.transcribe_window, abort=abort,
                             on_progress=lambda d, t: progress.progress("subtitles", d, t,
                                                                         "subtitle lines heard again"))
        if cancel.stopped(abort):
            return _cancelled()
        language = {"words": words, "xref": xref, "repair": repair}
        subtitles.save_json(os.path.join(out_dir, "words.json"), words)
    subtitles.save(out_dir, {"schema": 1, "tier": tier, "report": sub_report, "cues": cues,
                             "xref": language["xref"], "repair": language["repair"]})
    if language["words"] is not None:
        flagged = subtitles.flagged_with_sources(language["words"], language["xref"], lx, tier)
        lang = moments_mod.language_moments(flagged, rate, shot_list)
        new_moments += lang
        # A transcript exists, so the review is not done until someone has read all of it for
        # innuendo (segmap.ready_for_pass2; user-dictated 2026-10-06).
        if language["words"]:
            sm["needs_transcript_review"] = True
    elif cues:
        # NO TRANSCRIPT, BUT SUBTITLES: every listed word they carry still reaches review — heard again
        # where the audio allows — and the subtitles stand in as the transcript, so the innuendo read is
        # possible and still required (review 2026-10-07: such a film used to pass the gate unread).
        xref = subtitles.cross_reference([], cues, lx, lexicon, tier)
        if xref["read_only"] and os.path.exists(wav):
            subtitles.refine(xref["read_only"], wav, os.path.join(out_dir, "subs", "refine"), lx,
                             asr.transcribe_window, abort=abort)
        flagged = subtitles.flagged_with_sources([], xref, lx, tier)
        new_moments += moments_mod.language_moments(flagged, rate, shot_list)
        language["xref"] = xref
        stand_in = subtitles.cue_words(cues)
        if stand_in:
            subtitles.save_json(os.path.join(out_dir, "words.json"), stand_in)
            sm["needs_transcript_review"] = True
    st = (language["xref"] or {}).get("stats") or {}
    report["stages"]["subtitles"] = {"load_start": _load0, "load_end": batch.load_average(),
                                     "seconds": round(time.time() - t0, 1), "cues": len(cues),
                                     "tracks": sub_report.get("tracks"), "lexicon": lwhy,
                                     "repair": language["repair"], "xref": st}
    _say("subtitles: %d cue(s) from %d track(s); loops re-heard %s; heard-and-read %s, read-not-heard %s"
         % (len(cues), len(sub_report.get("tracks") or []),
            (language["repair"] or {}).get("reheard", 0), st.get("corroborated", 0), st.get("read_only", 0)))
    # DONE WITH WHAT HAPPENED, not left at the OCR's 100% (review 2026-10-07); skipped only when there
    # was truly nothing to do here.
    rep_ = language["repair"] or {}
    if cues or rep_.get("regions"):
        progress.done("subtitles", "%d subtitle line(s); %d looped stretch(es) re-heard; %d heard and "
                                   "read; %d read, not heard"
                      % (len(cues), rep_.get("reheard", 0), st.get("corroborated", 0), st.get("read_only", 0)))
    else:
        progress.skipped("subtitles", "no English subtitles to read" if not sub_report.get("tracks")
                         else "subtitles unreadable")

    # --- nudity ------------------------------------------------------------------------------
    progress.step("detect")
    if cancel.stopped(abort):
        return _cancelled()
    # VIDANGEL-SCOPED DETECTION (2026-12-26, Saw): the full-timeline pass took 3 h and was not even
    # reliable, so VidAngel — not the detector — is the nudity-cut authority. Detection only runs
    # around the padded windows of its nudity tags; everything outside them is VidAngel's to cut.
    # The windows are fetched BEFORE the pass here; vidalign.attach re-fetches from the same cache
    # later, so a warm cache makes this scoping free.
    detect_windows = None
    residual_rows = []
    if not skip_detect and use_vidangel:
        local_runtime = timing.frames_to_seconds(total_frames, rate) or 0.0
        va_timeline, va_why = _pre_detect_timeline(source, local_runtime)
        if va_timeline is None:
            _say("detect: vidangel unavailable (%s) — full-timeline detection" % va_why)
        else:
            detect_windows = vidalign.nudity_windows(va_timeline, local_runtime, rate) or None
            if detect_windows:
                _say("detect: scoping to %d vidangel nudity window(s); the rest is VidAngel's to cut"
                     % len(detect_windows))
    if not skip_detect:
        ok, why = models.verify("nudenet-640m")
        if not ok:
            return None, {"error": "detector model unusable: %s" % why}
        t0, _load0 = time.time(), batch.load_average()
        djson = os.path.join(out_dir, "detections.json")
        windows_spec = ",".join("%d-%d" % (lo, hi) for lo, hi in detect_windows) if detect_windows else None
        params_d = {"stride": stride, "size": size, "persons": bool(ddir), "person_limit": person_limit,
                    "frames": len(sampled),
                    "windows": [list(w) for w in detect_windows] if detect_windows else None}
        reuse_d = resume.reusable(out_dir, fp, "detect", params_d) and os.path.exists(djson)
        if not reuse_d and _detections_on_disk(djson, stride, len(sampled), bool(ddir), size,
                                               windows=detect_windows):
            resume.done(out_dir, fp, "detect", params_d, adopted=True)
            reuse_d = True
        if reuse_d:
            _say("detect: reusing the finished detection from an earlier run")
            ok, why = True, "reused"
        else:
            # NOT forgotten-and-restarted: the worker continues from its own per-frame checkpoint
            # (worker/lib/run_detect.py), so a deactivate an hour in costs a frame, not an hour.
            resume.forget(out_dir, "detect")
            ok, why = worker.run_detect(fdir, djson, stride, size=size,
                                        on_progress=lambda d, t: progress.progress("detect", d, t, "frames"),
                                        detail_dir=ddir, person_limit=person_limit, abort=abort,
                                        windows=windows_spec)
            if cancel.stopped(abort):
                return _cancelled()
            if not ok:
                return None, {"error": "detection failed: %s" % why}
            resume.done(out_dir, fp, "detect", params_d)
        with open(djson) as f:
            doc = json.load(f)
        if reuse_d:
            progress.reused("detect", "reused from an earlier run: %d detections over %d frames"
                            % (len(doc.get("detections") or []), int(doc.get("frames") or 0)))
        dets = [(d["frame"], d["label"], d["score"],
                 tracks.to_active(tuple(d["box"]), width, height, active))
                for d in doc.get("detections") or []]
        # THE CALIBRATION, if one exists. Loaded here rather than at import so a tool that only
        # wants to read this module does no disk I/O, and reported out loud: a run that silently
        # disabled two labels would be indistinguishable from one that simply found nothing.
        # THE CALIBRATION IS A REVIEW-LOAD OPTIMISATION, and there are runs where that is the wrong
        # trade. It turns a label off when the evidence says it produces nothing — which is right
        # across a normal library and is a bet, and on content far denser than anything it was
        # measured against the honest thing is to be able to take the bet off. --no-calibration
        # falls back to the built-in floors, which are the maximum-recall setting.
        if no_calibration:
            cal, cal_why = None, "ignored by request — using the built-in floors (maximum recall)"
        else:
            cal, cal_why = calibration.load(
                calibration.calibration_path(os.path.expanduser("~/.expurgate")))
        _say("calibration: %s" % (calibration.summary(cal) if cal else cal_why))
        report["stages"]["calibration"] = {"applied": bool(cal), "detail": cal_why}
        vis = moments_mod.group_detections(dets, shot_list, stride, tier, cal=cal)
        vis = moments_mod.merge_same_shot_labels(vis, tier=tier)
        # The detector only saw inside the windows, so a nudity moment that reaches OUTSIDE one is
        # evidence VidAngel missed nudity there — those survive. A moment wholly inside a window
        # would just restate VidAngel's own tags, and the pass was not reliable enough to overrule
        # them (2026-12-26, Saw).
        dropped = 0
        if detect_windows:
            kept = []
            for m in vis:
                if (m.get("category") == "nudity"
                        and any(lo <= int(m["end_frame"]) and int(m["start_frame"]) <= hi
                                for lo, hi in detect_windows)):
                    dropped += 1
                    continue
                kept.append(m)
            vis = kept
            if dropped:
                _say("detect: %d nudity moment(s) inside vidangel windows left to VidAngel" % dropped)
        # --- the veto, if one has been trained and proved itself on held-out FILMS -------------
        # It can only change what a card opens showing. See moments.apply_veto for why the contract
        # is deliberately weaker than suppression.
        heads_dir = os.path.expanduser("~/.expurgate/heads")
        labels_present = sorted({m.get("label") for m in vis if m.get("label")})
        vetoes = {}
        for lb in labels_present:
            hp = os.path.join(heads_dir, "veto.%s.r%d.json" % (lb, embed_revision))
            if os.path.exists(hp):
                head, hwhy = linearhead.load(hp)
                if head:
                    vetoes[lb] = head
                else:
                    _say("veto: %s head unusable — %s" % (lb, hwhy))
        if vetoes:
            npz = os.path.join(out_dir, "embeddings.npz")
            eok, ewhy = (True, npz) if os.path.exists(npz) else \
                worker.run_embed(fdir, npz, embed_revision, abort=abort)
            if cancel.stopped(abort):
                return _cancelled()
            if not eok:
                _say("veto: embedding failed (%s) — suggestions left as the detector had them" % ewhy)
            else:
                import train_probe
                V, eframes = train_probe.load_embeddings(npz)
                applied = {}
                for lb, head in vetoes.items():
                    scores = linearhead.score(head, V)
                    by_frame = {int(f): float(s) for f, s in zip(eframes, scores)}
                    subset = [m for m in vis if m.get("label") == lb]
                    moments_mod.apply_veto(subset, by_frame)
                    applied[lb] = sum(1 for m in subset
                                      if m.get("suggested_decision") == "doesnt_count")
                report["stages"]["veto"] = {"labels": sorted(vetoes), "pre_dismissed": applied}
                _say("veto: %s" % ", ".join("%s pre-dismissed %d" % (k, v)
                                            for k, v in sorted(applied.items())))
        # WHOLE-BODY COVERS (user-dictated 2026-10-06): each nudity moment learns the body of the
        # person its detections belong to and the faces that must stay visible. A detections file
        # from before the worker kept people and faces simply has neither, and covers stay parts.
        conv = lambda box: tracks.to_active(box, width, height, active)
        people = bodymask.boxes_by_frame(doc.get("people"), conv)
        faces = bodymask.boxes_by_frame(doc.get("faces"), conv)
        if people or faces:
            bodymask.attach(vis, people, faces)
        # RESIDUAL CHECK: frames just inside and just outside each window edge, for the local AI to
        # confirm nothing nude is visible AFTER VidAngel's cuts are applied (2026-12-26, Saw). Rows
        # point at the sampled frames on disk; with the detail tier on, the full-resolution crop is
        # the better look, so the row is re-pointed there when one exists.
        residual_rows = vidalign.residual_frames(sampled, detect_windows) if detect_windows else []
        if ddir:
            for row in residual_rows:
                p2 = os.path.join(ddir, os.path.basename(row["path"]))
                if os.path.exists(p2):
                    row["path"] = p2
        new_moments += vis
        report["stages"]["detect"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                      "raw_detections": len(dets), "moments": len(vis),
                                      "worker_seconds": doc.get("seconds"),
                                      "scoped_windows": [list(w) for w in detect_windows]
                                                        if detect_windows else None,
                                      "residual_check": {"windows": [list(w) for w in detect_windows]
                                                                     if detect_windows else None,
                                                         "rows": residual_rows}}
        _say("detect: %d raw detections -> %d moments in %.0fs" %
             (len(dets), len(vis), time.time() - t0))

    # --- audio events, for the concepts whose visual half needs corroboration -----------------
    progress.step("checks")
    if cancel.stopped(abort):
        return _cancelled()
    audio_matrix = None
    if not skip_probe and aidx is not None and os.path.exists(wav):
        ok, cwhy = models.verify("ced-base")
        if not ok:
            _say("audio: CED unavailable (%s) — `fighting` cannot be corroborated and so will not "
                 "be reported" % cwhy)
        else:
            t0, _load0 = time.time(), batch.load_average()
            enpz = os.path.join(out_dir, "audio_events.npz")
            ok, ewhy = worker.run_audio(wav, models.model_path("ced-base"), enpz, abort=abort)
            if cancel.stopped(abort):
                return _cancelled()
            if not ok:
                _say("audio: FAILED — %s" % ewhy)
                report["stages"]["audio_events"] = {"error": ewhy}
            else:
                import numpy as _np
                audio_matrix = _np.load(enpz)["events"]
                report["stages"]["audio_events"] = {
                    "seconds": round(time.time() - t0, 1),
                    "windows": int(audio_matrix.shape[0])}
                _say("audio: %d window(s) tagged in %.0fs" % (audio_matrix.shape[0],
                                                             time.time() - t0))

    # --- violence and sexual content, only if a probe has been trained and proven -------------
    if cancel.stopped(abort):
        return _cancelled()
    # Nothing here runs on a film unless a head exists for the concept AND that head cleared the AUC
    # floor when it was trained (train_probe refuses to save one that did not). An untrained concept
    # contributes nothing rather than guessing, which is the only honest default: the published
    # detectors this replaces scored 53.16 AUC against a 50.00 chance line while looking like they
    # worked.
    if not skip_probe:
        heads_dir = os.path.expanduser("~/.expurgate/heads")
        trained = [c for c in sorted(concepts.CONCEPTS)
                   if os.path.exists(concepts.head_path(heads_dir, c, embed_revision))]
        if not trained:
            _say("probes: none trained yet — violence and sexual content not scored")
        else:
            t0, _load0 = time.time(), batch.load_average()
            npz = os.path.join(out_dir, "embeddings.npz")
            # REUSED when the same frames were already embedded at this revision (resume, 2026-10-07:
            # a restarted scan re-embedded all 12,057 of Drive's frames it already had vectors for).
            if _embeddings_on_disk(npz, embed_revision, len(sampled)):
                ok, why = True, npz
            else:
                ok, why = worker.run_embed(fdir, npz, embed_revision, abort=abort)
            if cancel.stopped(abort):
                return _cancelled()
            if not ok:
                _say("probes: embedding FAILED — %s" % why)
                report["stages"]["probes"] = {"error": why}
            else:
                import train_probe
                V, eframes = train_probe.load_embeddings(npz)
                found = {}
                for name in trained:
                    head, hwhy = linearhead.load(concepts.head_path(heads_dir, name,
                                                                    embed_revision))
                    if not head:
                        _say("probes: %s head unusable — %s" % (name, hwhy))
                        continue
                    thr = head.get("threshold")
                    if thr is None:
                        _say("probes: %s head has no threshold — skipped" % name)
                        continue
                    scores = linearhead.score(head, V)
                    hy = head.get("hysteresis")
                    if hy:
                        # Two thresholds, carried by the head that was measured with them (see
                        # concepts.spans_hysteresis): a head without them behaves exactly as before.
                        spans = concepts.spans_hysteresis(
                            eframes, scores, float(hy["seed"]), float(hy["extend"]),
                            int(round(float(hy["window_s"]) * float(Fraction(rate)))), stride=stride)
                    else:
                        spans = concepts.spans_above(eframes, scores, thr, stride=stride)
                    needs = concepts.CONCEPTS[name].get("needs_audio")
                    if needs and audio_matrix is None:
                        # No corroboration available means no report, not an unverified one. This is
                        # the two-modality rule; relaxing it when one modality is missing would be
                        # relaxing it exactly when it matters.
                        _say("probes: %s skipped — no audio to corroborate with" % name)
                        continue
                    heard = audioset.spans_for(name, audio_matrix, rate) if needs else []
                    spans = concepts.fuse(spans, heard, needs)
                    cm = concepts.moments_from_spans(name, spans, shot_list, tier)
                    if needs:
                        detail = audioset.heard_in(name, audio_matrix)
                        for mm in cm:
                            mm["audio_events"] = detail
                    new_moments += cm
                    found[name] = len(cm)
                report["stages"]["probes"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                             "trained": trained, "moments": found}
                _say("probes: %s in %.0fs" % (found or "nothing above threshold",
                                              time.time() - t0))

    # --- V4: VidAngel seeds (docs/VIDANGEL.md) -------------------------------------------------
    # A pipeline step in its own right (2026-12-26): the step list shows "VidAngel timestamps"
    # before "Review previews", and the work runs in that order too — begin() closes any earlier
    # step still running, so a step that ran out of order would show the wrong one as done.
    # Joined AFTER the local moments exist (they are the fit's anchors) and BEFORE the previews and
    # asset loops, so seeded scenes get the same filmstrips and previews as detected ones. attach
    # is total: a dead chain degrades this film to scan-only, never a failed scan.
    seeds = []
    if use_vidangel:
        progress.step("vidangel")
        seeds = vidalign.attach(sm, source,
                                sorted(new_moments, key=lambda x: x["start_frame"]))
        va = sm.get("vidangel") or {}
        if va.get("matched"):
            # The cut check (2026-12-26): a runtime beyond 2% from VidAngel's copy means a
            # different cut was fitted (theatrical vs director's) — it rides along in the log and
            # on the step, where Adam reads the film, not just in the map's JSON.
            drift = va.get("runtime_warning")
            if drift:
                _say("vidangel: runtime drift — %s" % drift)
            # Carry the scoped-detect windows and the residual-check rows onto the vidangel step,
            # so the review UI can show the frames around each cut timestamp next to the tags they
            # verify (2026-12-26, Saw). Empty when the detect pass was not vidangel-scoped.
            if detect_windows:
                va["residual_check"] = {"windows": [list(w) for w in detect_windows],
                                        "rows": residual_rows}
                sm["vidangel"] = va
            progress.done("vidangel",
                          "%s (%s) — %d seed(s) over %d tag(s), %d unmapped%s"
                          % (va.get("title") or "?", va.get("year") or "?",
                             va.get("seeded") or 0, va.get("tags") or 0,
                             va.get("unmapped_tags") or 0,
                             (" — " + drift) if drift else ""))
        else:
            _say("vidangel: scan-only (%s)" % (va.get("reason") or "no timeline"))
            progress.done("vidangel", "scan-only: %s" % (va.get("reason") or "no timeline"))
    else:
        progress.skipped("vidangel", "VidAngel off for this scan")

    # --- who is under the box ------------------------------------------------------------------
    progress.step("previews")
    if cancel.stopped(abort):
        return _cancelled()
    # Only the frames that belong to a moment, never the whole film: identification is ~1.3 s a frame
    # on CPU, and a film's worth of it would be an hour spent on faces nobody will read. The result
    # goes ON THE MAP, because Pass 2 renders from the map and the source alone.
    if not skip_faces and new_moments:
        fok, fwhy = models.verify("arcface-r100")
        if not fok:
            _say("faces: ArcFace unavailable (%s) — captions stay generic" % fwhy)
        else:
            t0, _load0 = time.time(), batch.load_average()
            rows, cwhy = cast.fetch_cast(os.path.splitext(os.path.basename(source))[0])
            cached = cast.cache_thumbs(rows)
            if not cached:
                _say("faces: no cast for this film (%s) — captions stay generic" % cwhy)
            else:
                cj = os.path.join(out_dir, "cast.json")
                with open(cj, "w") as f:
                    json.dump([{"actor": a, "character": c, "file": p} for a, c, p in cached], f)
                want = sorted({int(x) for m in new_moments for x in (m.get("frames") or [])})
                fj = os.path.join(out_dir, "faces.json")
                # The faces worker has been printing PROGRESS markers all along (run_faces.py:85);
                # nobody listened. Route them into the same previews step as the asset loop below —
                # faces are identification for this step's moments, not a step of their own
                # (Adam, 2026-12-26: the step must not be silent while it works).
                ok, why = worker.run_faces(fdir, cj, models.model_path("arcface-r100"), fj,
                                           only=want or None, abort=abort,
                                           on_progress=lambda d, t: progress.progress(
                                               "previews", d, t, "frames identified"))
                if cancel.stopped(abort):
                    return _cancelled()
                if not ok:
                    _say("faces: FAILED — %s" % why)
                    report["stages"]["faces"] = {"error": why}
                else:
                    with open(fj) as f:
                        fdoc = json.load(f)
                    by_frame = {}
                    for row in fdoc.get("faces") or []:
                        by_frame.setdefault(int(row["frame"]), []).append(row)
                    named = 0
                    for m in new_moments:
                        if m.get("category") == "language" or not m.get("coarse_boxes"):
                            continue
                        box = tuple(m["coarse_boxes"][0])
                        votes = {}
                        for fr in (m.get("frames") or []):
                            faces_here = by_frame.get(int(fr)) or []
                            pick = cast.face_for_box(box, [tuple(x["box"]) for x in faces_here])
                            if pick is None:
                                continue
                            for x in faces_here:
                                if tuple(x["box"]) == pick and x.get("character"):
                                    votes[x["character"]] = votes.get(x["character"], 0) + 1
                        if votes:
                            # The character seen most often across the moment's own frames. One
                            # frame is a guess; a majority across a moment is evidence.
                            best = max(votes.items(), key=lambda kv: kv[1])
                            if best[1] >= 2 or len(votes) == 1:
                                m["character"] = best[0]
                                named += 1
                    report["stages"]["faces"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1),
                                                 "cast": len(cached), "frames": len(want),
                                                 "faces": len(fdoc.get("faces") or []),
                                                 "moments_named": named}
                    _say("faces: %d cast, %d face(s) over %d frame(s), %d moment(s) named in %.0fs"
                         % (len(cached), len(fdoc.get("faces") or []), len(want), named,
                            time.time() - t0))

    # --- assemble, assets, save ---------------------------------------------------------------
    if cancel.stopped(abort):
        return _cancelled()
    t0, _load0 = time.time(), batch.load_average()
    adir = os.path.join(out_dir, "assets")
    raws = sorted(new_moments, key=lambda x: x["start_frame"])
    raws += seeds  # computed above, in the "vidangel" step; merged before the asset loop
    built = []
    for i, m in enumerate(raws):
        # Decisions are left PENDING deliberately: suggested_decision is what the card opens showing,
        # and a pre-filled decision would make segmap.ready_for_pass2 think Adam had reviewed it.
        mm = segmap.shape_moment("m%04d" % i, m)
        a, _cmds = assets.build_moment_assets(mm, sampled, adir, rate, proxy=proxy,
                                              active=active, frame_size=(width, height))
        mm["review_assets"] = a
        built.append(mm)
        # LIVE PROGRESS (Adam, 2026-12-26): a film's previews took 12 quiet minutes on the Ally —
        # the step said "running" and nothing else, and "is it stuck or is it working" had no
        # answer. The total is known up front (the moments all exist by now), so tick inside the
        # loop and the step shows a bar, a count and an ETA like every other long step.
        if (i + 1) % 10 == 0 or (i + 1) == len(raws):
            progress.progress("previews", i + 1, len(raws), "moment(s) previewed")
    sm["moments"] = built
    ok, why = segmap.set_state(sm, "awaiting_review")
    if not ok:
        return None, {"error": "state machine refused awaiting_review: %s" % why}
    report["stages"]["assets"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1), "moments": len(built)}

    map_dir = os.path.join(out_dir, "maps")
    path = segmap.map_path(map_dir, fp)
    segmap.save(sm, path)

    report["counts"] = segmap.counts_by_bucket(sm)
    report["map"] = path
    report["total_seconds"] = round(time.time() - t_start, 1)
    progress.done("previews", "%d moment(s) to review" % len(sm.get("moments") or []))
    return sm, report


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion Pass 1 — scan one film")
    ap.add_argument("source")
    ap.add_argument("--out", default=None)
    ap.add_argument("--tier", default="PG", choices=["G", "PG", "PG-13"])
    ap.add_argument("--size", type=int, default=None, help="detector inference resolution")
    ap.add_argument("--fps", type=float, default=TARGET_FPS)
    ap.add_argument("--skip-asr", action="store_true")
    ap.add_argument("--skip-detect", action="store_true")
    ap.add_argument("--skip-probe", action="store_true",
                    help="do not score violence or sexual content even if a head is trained")
    ap.add_argument("--embed-revision", type=int, default=2)
    ap.add_argument("--skip-faces", action="store_true",
                    help="do not identify who is under each box")
    ap.add_argument("--no-calibration", action="store_true",
                    help="ignore the calibration and use the built-in floors (maximum recall)")
    ap.add_argument("--no-persons", action="store_true",
                    help="skip the person-crop tier. It is the recall path — measured 64 explicit "
                         "detections against the whole frame's 3 on the same footage — so this is "
                         "for measuring its contribution, not a speed setting to reach for.")
    ap.add_argument("--person-limit", type=int, default=None,
                    help="crops per frame, largest first (default %d)" % 8)
    ap.add_argument("--no-vidangel", action="store_true",
                    help="skip the VidAngel timeline seed (V4): scan-only, no tags merged")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    sm, report = run(a.source, a.out, a.tier, a.size, a.skip_asr, a.skip_detect,
                     a.fps, a.skip_probe, a.embed_revision, a.skip_faces,
                     a.no_calibration, persons=not a.no_persons,
                     person_limit=a.person_limit, use_vidangel=not a.no_vidangel)
    if a.json:
        print(json.dumps(report, indent=1))
    elif sm is None:
        print("FAILED: %s" % report.get("error"))
    else:
        print("\n--- Pass 1 complete in %.0fs ---" % report["total_seconds"])
        for b, c in report["counts"].items():
            print("  %-16s %d moment(s)" % (b, c["total"]))
        print("  map: %s" % report["map"])
    return 0 if sm is not None else 1


if __name__ == "__main__":
    sys.exit(main())
