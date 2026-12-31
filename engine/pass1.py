"""Pass 1: scan one film and fill its segment map. Unattended, high recall, resumable.

Runs the whole front half of the pipeline on a single title and leaves behind what the render needs:
the segment map and the proxy.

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
import audioset
import batch
import bodymask
import cancel
import dialogue
import edges
import calibration
import cast
import concepts
import frames as frames_mod
import lexicon
import lineword
import linearhead
import models
import moments as moments_mod
import probe
import plan as plan_mod
import procs
import progress
import reading
import resume
import scanmade
import seen
import segmap
import shutil
import shots as shots_mod
import slotfit
import subtitles
import texttracks
import timing
import tracks
import unmarked
import versions
import vidalign
import vidangel
import wordbox
import wordplace
import worker

SCRATCH = os.path.expanduser("~/expurgate-scratch")
TARGET_FPS = 2.0
# Either side of a VidAngel nudity scene, for the detector and the full-resolution frames: the scene
# is already as wide as its timestamps can mean (vidalign.visual_spans), this is only so a box that
# starts on the scene's first frame has a frame before it.
DETECT_MARGIN_S = 1.0
# Past this many scenes the windows stop going into the decode's filter (each is a term in one
# expression) and the full-resolution frames are written for the whole film, as before.
MAX_DETAIL_WINDOWS = 120
# Fewer transcript words than this and there is nothing to check a version against: the film is
# "cannot tell", never "wrong version".
MIN_WORDS_TO_CHECK = 200
# The sound is listened to this far past the last frame (the two clocks can differ by a little).
# Pulp Fiction's runs 932 s past it, a tenth of the listening, with not one listed word in it.
SOUND_PAST_PICTURE_S = 10.0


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
                     need_wav, probe_json, detail_expected=None):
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
        if ddir:
            # A windowed run expects only the frames inside its windows; a folder holding EVERY
            # detail frame (a run from before the windows) has those and more, so it still serves.
            nd = len([n for n in os.listdir(ddir) if n.endswith(".jpg")])
            want = len(sampled) if detail_expected is None else int(detail_expected)
            if nd != want and nd != len(sampled):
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


def _runs_past_the_film(wav, probe_json):
    """Is this sound longer than its whole file? Until 2026-12-29 silence was put into a track that changes on
    the way (render.one_kind), and everything after it was heard that late."""
    whole = probe.length_of((probe_json or {}).get("format"))
    return bool(whole) and os.path.getsize(wav) > (whole + 1.0) * 32000


def _transcript_on_disk(tpath, wav):
    """A whisper transcript of THIS wav: newer than it, readable, heard in cuts, and DTW-timed."""
    try:
        if not (os.path.exists(tpath) and os.path.exists(wav)):
            return False
        if os.path.getmtime(tpath) < os.path.getmtime(wav):
            return False
        with open(tpath) as f:
            doc = json.load(f)
        ok, _why = asr.require_dtw(asr.parse_tokens(doc))
        return bool(ok and doc.get("cuts"))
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


def run(source, out_dir=None, tier="PG", size=None, skip_asr=False, skip_detect=False,
        target_fps=TARGET_FPS, skip_probe=False, embed_revision=2, skip_faces=False,
        no_calibration=False, persons=True, person_limit=None, abort=None,
        use_vidangel=True, plan=None):
    """Scan one film. Returns (segmap_dict, report_dict).

    THE ORDER (rebuilt 2026-12-27). Sound first, picture second:

        sound -> transcript -> subtitles -> VidAngel version check -> one picture decode ->
        shots -> detection -> checks -> previews

    The transcript is what proves a file is the cut VidAngel's timestamps were made for
    (slotfit), and it costs a minute of audio plus the transcription — not the forty-minute
    picture decode that used to run before anything was known. So a wrong version is REJECTED
    before any picture work (a file that is not VidAngel's version is rejected), and a
    right one tells every picture step where to look (with VidAngel's list, less has to be
    looked for): full-resolution frames and the
    detector only inside VidAngel's nudity scenes, no gore or audio checks at all.

    `plan` is the set of decisions made BEFORE the scan (plan.py: everything is decided first,
    then the film is worked on until its final file is there). On a
    confirmed fit it decides every card, the detector and the previews are skipped — a cut scene
    needs no boxes and nobody is going to look at a card — and the map leaves here already
    `ready_for_pass_2`. Without a confirmed fit there is nothing a plan can be placed on, and
    the film stops at review as before.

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
    # Pass 2's own question, asked before half an hour of scanning for an edition that cannot be
    # made. Until 2026-12-28 it was asked of Dolby Vision films only, and a film of any other
    # kind learned the answer after its scan.
    ok, why, _colours = probe.picture_verdict(vs, j.get("format"))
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
    # Every frame number downstream is derived from the rate; a wrong one drifts with runtime.
    declared = rate
    rate, why = probe.true_rate(source, declared, total_frames, abort=abort)
    if cancel.stopped(abort):
        return _cancelled()
    if not rate:
        return None, {"error": why}
    if rate != declared:
        _say("rate: the container says %s, every frame of the film sits at %s" % (declared, rate))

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
    sm["made_from"] = scanmade.mark(fp)          # before the lists are read: one changed meanwhile is a change
    # Through pass1_queued, not straight to pass1_running: the machine refuses
    # unscanned -> pass1_running, and set_state returns (ok, reason) rather than raising — so
    # ignoring it left the film in `unscanned` with a fully populated map (live-caught 2026-09-23).
    for state in ("pass1_queued", "pass1_running"):
        ok, why = segmap.set_state(sm, state)
        if not ok:
            return None, {"error": "state machine refused %s: %s" % (state, why)}

    fdir = os.path.join(out_dir, "frames")
    # THE PERSON-CROP TIER'S INPUT. Full-resolution sampled frames, written by the same single decode.
    # Measured on real dense content: the whole-frame pass at 640 found 3 explicit detections where
    # the person tier at native resolution found 64 — the same model, at the resolution it needs.
    ddir = os.path.join(out_dir, "detail") if persons else None
    proxy = os.path.join(out_dir, "proxy.mp4")
    wav = os.path.join(out_dir, "audio.wav")
    audio_streams = probe.audio_streams(j)
    aidx = probe.pick_english_audio(audio_streams)
    # EVERYTHING HEARD, READ AND SAMPLED COUNTS FROM THE FIRST PICTURE, as the edition does
    # (render.on_picture_clock). In a step's identity only where that is not the file's 0 (36 of
    # 790 films): no other film's scan was made any differently before 2026-12-28.
    clock = {"picture_start": str(vs.get("start_time"))} if probe.start_of(vs) else {}
    cuts_file = os.path.join(out_dir, "cuts.txt")
    crop_file = os.path.join(out_dir, "crop.txt")
    film_s = timing.frames_to_seconds(total_frames, rate) or 0.0
    new_moments = []

    # --- the sound, by itself, first ------------------------------------------------------------
    # No picture is decoded for this: two and a half hours of film take about a minute. Everything
    # up to the version check runs on the sound alone.
    progress.step("transcribe")
    if cancel.stopped(abort):
        return _cancelled()
    if aidx is not None:
        t0 = time.time()
        params_a = dict(clock, audio_index=aidx)
        recorded = (resume.load(out_dir).get("stages") or {}).get("audio")
        # A WAV from before the sound had a step of its own (the old single decode wrote it) is
        # adopted when it is the film's length; one recorded for another track is not.
        # One recorded for this one is whole whatever its length: a film's sound may end long
        # before its picture (The Iron Claw, 51 s), and it was pulled again at every Start, which
        # threw away every stretch already heard twice (asr.WindowMemory is that file's).
        whole = os.path.exists(wav) and not _runs_past_the_film(wav, j) and (
            resume.reusable(out_dir, fp, "audio", params_a) if recorded is not None
            else not clock and os.path.getsize(wav) >= max(0.0, film_s - 3.0) * 32000)
        if whole:
            if recorded is None:
                resume.done(out_dir, fp, "audio", params_a, adopted=True)
            _say("audio: reusing the sound pulled by an earlier run")
        else:
            resume.forget(out_dir, "audio")
            ok, why = frames_mod.extract_audio(source, wav, aidx, abort=abort,
                                               picture_start=vs.get("start_time"))
            if cancel.stopped(abort):
                return _cancelled()
            if not ok:
                return None, {"error": why}
            resume.done(out_dir, fp, "audio", params_a)
            _say("audio: pulled in %.0fs" % (time.time() - t0))
        report["stages"]["audio"] = {"seconds": round(time.time() - t0, 1), "reused": bool(whole)}

    # --- language ---------------------------------------------------------------------------
    # Heard first (the transcript), then READ (the subtitles), then cross-checked (decided
    # 2026-10-07, to know where a word is and to miss none). See subtitles.py for what each
    # outcome means.
    raw_doc = None
    if not skip_asr and aidx is not None and os.path.exists(wav):
        t0, _load0 = time.time(), batch.load_average()
        # "cuts": a film heard in one run, as every film was until 2026-12-28, is heard again.
        params_t = {"model": os.path.basename(asr.DEFAULT_MODEL), "audio_index": aidx,
                    "cuts": asr.CUT_REV}
        tpath = os.path.join(out_dir, "transcript.json")
        reuse_t = resume.reusable(out_dir, fp, "transcribe", params_t) and os.path.exists(tpath)
        if not reuse_t and _transcript_on_disk(tpath, wav):
            resume.done(out_dir, fp, "transcribe", params_t, adopted=True)
            reuse_t = True
        if reuse_t:
            with open(tpath) as f:
                words0, _d = asr.words_from_doc(json.load(f))
            why = "reused the transcript from an earlier run"
            progress.reused("transcribe", "from an earlier run: %d words" % len(words0 or []))
        else:
            resume.forget(out_dir, "transcribe")
            # In minutes of film, so the page reads "37 of 100 minutes" (asr.progress_percent).
            film_min = max(1, int(round(film_s / 60.0)))
            words0, why = asr.transcribe(
                wav, os.path.join(out_dir, "transcript"), abort=abort,
                until_cs=(film_s + SOUND_PAST_PICTURE_S) * 100.0 if film_s else None,
                on_progress=lambda pct: progress.progress(
                    "transcribe", int(round(film_min * pct / 100.0)), film_min, "minutes"))
            if words0 is not None:
                resume.done(out_dir, fp, "transcribe", params_t)
        if cancel.stopped(abort):
            return _cancelled()
        if words0 is None:
            _say("asr: FAILED — %s" % why)
            report["stages"]["asr"] = {"error": why}
            if plan is not None and use_vidangel:
                # The filters chosen before the scan can be placed on nothing without it. It went on
                # until 2026-12-29, to be refused as a file VidAngel's list does not fit, and the
                # runner deletes the download of such a file. What was heard is kept (asr.cut_spans).
                return None, {"error": "the film's speech could not be written down: %s. Nothing was "
                                       "filtered." % why}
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
    nobodys, unread = unmarked.load(fp, lx)
    if nobodys is None:
        return None, {"error": "%s. Nothing was filtered." % unread}
    # Read every English subtitle the film has, while the source is still local.
    custom = os.path.join(out_dir, "subs", "custom_words.json")
    os.makedirs(os.path.dirname(custom), exist_ok=True)
    # Every stretch of this film's sound that is heard again from here on (a looped stretch,
    # a subtitle line, a marked word nobody heard) is heard ONCE per scan folder: see
    # asr.WindowMemory. Made here, after the sound has been extracted, because the memory is
    # of that file.
    hear = asr.remembering(os.path.join(out_dir, "subs", "windows.json"), wav)
    subtitles.save_json(custom, sorted(lx.index))
    params_s = dict(clock, **subtitles.stage_params(j.get("streams") or [], subtitles.reader_name()))
    cached = subtitles.load(out_dir) if resume.reusable(out_dir, fp, "subtitles", params_s) else None
    if (cached and isinstance(cached.get("cues"), list)
            and subtitles.was_read(cached.get("report"))):
        cues, sub_report = cached["cues"], dict(cached.get("report") or {}, reused=True)
        _say("subtitles: reusing %d subtitle line(s) read by an earlier run" % len(cues))
    else:
        resume.forget(out_dir, "subtitles")
        cues, sub_report = subtitles.read_all(
            source, j.get("streams") or [], out_dir, versions.FFMPEG,
            ocr=lambda m, o, c, cb, ab: worker.run_ocr(m, o, c, on_progress=cb, abort=ab),
            custom_words=custom, run=lambda argv, ab: procs.run_capture(argv, abort=ab),
            abort=abort, say=_say,
            on_progress=lambda d, t: progress.progress("subtitles", d, t, "subtitle lines"),
            picture_start=vs.get("start_time"))
        if cancel.stopped(abort):
            return _cancelled()
        subtitles.save(out_dir, {"schema": 1, "tier": tier, "report": sub_report, "cues": cues})
        # A READER THAT FAILED HAS NOT FINISHED THE STEP (live-caught 2026-12-27 on the Ally:
        # "OCR worker exited 1" was recorded as done, and the next run reused "0 subtitle
        # line(s)" for a film with two subtitle tracks).
        if subtitles.was_read(sub_report):
            resume.done(out_dir, fp, "subtitles", params_s)
    language = {"words": None, "xref": None, "repair": None}
    placed = None
    # WITH THE FILTERS CHOSEN UP FRONT, EVERY LISTED WORD IS CARDED (plan.card_tier): the choices
    # say which are muted, and a word the film's tier keeps can only be switched on if a card
    # exists for it. `tier` itself is still the film's tier: it is what an unswitched filter
    # defaults to, and what the map records.
    plan_n = plan_mod.normalize(plan)
    sm["silly"], sm["wording"] = plan_mod.silly(plan_n, sm["tier"]), plan_mod.wording(plan_n, sm["tier"])
    sm["no_shots"] = plan_mod.no_shots(plan_n, sm["tier"])
    lang_tier = plan_mod.card_tier(plan_n, tier)
    if raw_doc is not None:
        # Loops: drop the copies, KEEP a copy the subtitles carry at that moment, and hear every looped
        # stretch again with the decoder's context reset (asr.repair_loops).
        keep = subtitles.make_keep(cues, lexicon) if cues else None
        words, repair = asr.repair_loops(
            raw_doc, wav, os.path.join(out_dir, "subs", "repair"), keep=keep, abort=abort,
            transcribe=hear,
            on_region=lambda d, t: progress.progress("subtitles", d, t, "looped stretches re-heard"))
        if cancel.stopped(abort):
            return _cancelled()
        # Before anything is measured against them: the listed words get their own edges, found in
        # the sound, where that is sure (wordplace.py). Seconds of work for a whole film.
        placed = wordplace.place(
            words, lx, wav, os.path.join(out_dir, "subs", "place"), abort=abort,
            on_progress=lambda d, t: progress.progress("subtitles", d, t,
                                                       "lines searched for where a word is said"),
            also=set(i for a, b, _s in subtitles.places_unsaid(words, lx, lineword.unsaid) for i in range(a, b + 1)))
        if cancel.stopped(abort):
            return _cancelled()
        _say("words placed: %d of %d listed words%s"
             % (placed["placed"], placed["asked"], " (%s)" % placed["why"] if placed["why"] else ""))
        words = unmarked.put(words, nobodys, lx)        # after the placing: theirs are measured already
        xref = subtitles.cross_reference(words, cues, lx, lexicon, lang_tier, lineword.unsaid)
        if xref["read_only"]:
            subtitles.refine(xref["read_only"], wav, os.path.join(out_dir, "subs", "refine"), lx,
                             hear, abort=abort, words=words,
                             hear_cuts=lambda cuts: asr.hear_cuts(
                                 wav, cuts, os.path.join(out_dir, "subs", "short"), abort=abort),
                             on_progress=lambda d, t: progress.progress("subtitles", d, t,
                                                                         "subtitle lines heard again"))
        if cancel.stopped(abort):
            return _cancelled()
        language = {"words": words, "xref": xref, "repair": repair}
        subtitles.save_json(os.path.join(out_dir, "words.json"), words)
    subtitles.save(out_dir, {"schema": 1, "tier": tier, "report": sub_report, "cues": cues,
                             "xref": language["xref"], "repair": language["repair"]})
    flagged = []
    if language["words"] is not None:
        flagged = subtitles.flagged_with_sources(language["words"], language["xref"], lx, lang_tier, lineword.unsaid)
        lang = moments_mod.language_moments(flagged, rate, [])
        new_moments += lang
        # A transcript exists, so the review is not done until someone has read all of it for
        # innuendo (segmap.ready_for_pass2; user-dictated 2026-10-06).
        if language["words"]:
            sm["needs_transcript_review"] = True
    elif cues:
        # NO TRANSCRIPT, BUT SUBTITLES: every listed word they carry still reaches review — heard again
        # where the audio allows — and the subtitles stand in as the transcript, so the innuendo read is
        # possible and still required (review 2026-10-07: such a film used to pass the gate unread).
        xref = subtitles.cross_reference([], cues, lx, lexicon, lang_tier, lineword.unsaid)
        if xref["read_only"] and os.path.exists(wav):
            subtitles.refine(xref["read_only"], wav, os.path.join(out_dir, "subs", "refine"), lx,
                             hear, abort=abort)
        flagged = subtitles.flagged_with_sources([], xref, lx, lang_tier, lineword.unsaid)
        new_moments += moments_mod.language_moments(flagged, rate, [])
        language["xref"] = xref
        stand_in = subtitles.cue_words(cues)
        if stand_in:
            subtitles.save_json(os.path.join(out_dir, "words.json"), stand_in)
            sm["needs_transcript_review"] = True
    if language["words"] is None and nobodys:
        new_moments += moments_mod.language_moments(
            subtitles.flagged_with_sources(unmarked.put([], nobodys, lx), None, lx, lang_tier), rate, [])
    if nobodys:
        _say("words nobody marked, kept for this film: %d" % len(nobodys))
    st = (language["xref"] or {}).get("stats") or {}
    report["stages"]["subtitles"] = {"unmarked": len(nobodys),
                                     "load_start": _load0, "load_end": batch.load_average(),
                                     "seconds": round(time.time() - t0, 1), "cues": len(cues),
                                     "tracks": sub_report.get("tracks"), "lexicon": lwhy,
                                     "repair": language["repair"], "placed": placed, "xref": st}
    _say("subtitles: %d cue(s) from %d track(s); loops re-heard %s; heard-and-read %s, read-not-heard %s"
         % (len(cues), len(sub_report.get("tracks") or []),
            (language["repair"] or {}).get("reheard", 0), st.get("corroborated", 0), st.get("read_only", 0)))
    # DONE WITH WHAT HAPPENED, not left at the OCR's 100% (review 2026-10-07); skipped only when there
    # was truly nothing to do here.
    rep_ = language["repair"] or {}
    if cues or rep_.get("regions"):
        # A reader that failed is said here, where it is looked at: "0 subtitle line(s)" read
        # exactly like a film that has none (the Ally, 2026-12-27).
        progress.done("subtitles", "%s; %d looped stretch(es) re-heard; %d heard and "
                                   "read; %d read, not heard"
                      % (subtitles.summary(sub_report, len(cues)), rep_.get("reheard", 0),
                         st.get("corroborated", 0), st.get("read_only", 0)))
    else:
        progress.skipped("subtitles", "no English subtitles to read" if not sub_report.get("tracks")
                         else "subtitles unreadable")

    # --- VidAngel: is this the cut its timestamps were made for? --------------------------------
    # Runs on the transcript alone, BEFORE any picture work. Three outcomes:
    #   fits          every tag is pinned to its word or scene; the picture steps go lean
    #   wrong version the scan FAILS here with the reason, having cost only the sound
    #   cannot tell   (no list for the title, or too few words to check) the full local scan runs
    join, va_rows, seeds = None, None, []
    if use_vidangel:
        progress.step("vidangel")
        if cancel.stopped(abort):
            return _cancelled()
        t0 = time.time()
        heard = list(language["words"] or [])
        # Words the subtitles carry and the transcript missed are evidence too.
        heard += [row[1] for row in flagged if isinstance(row[1], dict)
                  and "asr" not in (row[1].get("sources") or ["asr"])]
        # WITHOUT A TRANSCRIPT NOTHING CAN BE CHECKED, and "nothing lined up" would then read as
        # "wrong version" for a film whose only fault is a failed transcription.
        checkable = len(language["words"] or []) >= MIN_WORDS_TO_CHECK
        join = vidalign.open_join(sm, source, slotfit.word_events(heard, lx), checkable=checkable,
                                  keep=(plan_n or {}).get("tags"), words=heard)
        va = sm.get("vidangel") or {}
        reject = vidalign.rejection(join)
        if reject:
            _say("vidangel: REJECTED — %s" % reject)
            return None, {"error": reject, "rejected": "vidangel",
                          "vidangel": {k: va.get(k) for k in ("title", "year", "verdict", "offset",
                                                              "typed", "n_anchors", "reasons")}}
        if plan_n is not None and not vidalign.lean(join):
            # THE FILTERS WERE CHOSEN FROM VIDANGEL'S LIST, and they can only be applied where
            # the list is proven to be this file's (decided 2026-12-27: a file that is not
            # VidAngel's version is rejected). There is no review stop to fall back to any
            # more, and timestamps placed on an unproven version black out the wrong scenes.
            why = (va.get("reason") if join is None
                   else ((join.get("fit") or {}).get("reasons") or [None])[0]) or \
                "too little was heard in this file to check it against the list"
            reject = ("The filters could not be confirmed for this file: %s. Nothing was "
                      "filtered." % why)
            _say("vidangel: NOT CONFIRMED — %s" % reject)
            report = {"error": reject, "rejected": "vidangel",
                      "vidangel": {k: va.get(k) for k in ("title", "year", "verdict", "offset",
                                                          "typed", "n_anchors", "reasons")}}
            if join is None and vidangel.unreachable(va.get("reason")):
                del report["rejected"]          # nobody answered: that says nothing about the file
            return None, report
        if join is None:
            progress.skipped("read", "not needed: no filters for this title")
            _say("vidangel: no list (%s) — full local scan" % (va.get("reason") or "no timeline"))
            progress.done("vidangel", "no filters for this title (%s) — full local scan"
                          % (va.get("reason") or "no timeline"))
        else:
            # WHAT STANDS ON THE MIDDLE POSITION IS DECIDED HERE, by the film's own pictures (reading.py), before the first scene is made black.
            # Where nobody can look, each sentence is judged by itself, and the scan says so.
            if reading.MARK and plan_n is not None and plan_mod.weighs(plan_n, join["tags"], lx, tier):
                progress.step("read")
                t0 = time.time()
                rows = vidalign.timeline_rows(join, film_s)
                shut = edges.unlooked(vidalign.visual_seeds(join, rate, film_s), rows, rate)
                got, why = reading.film(join["tags"], lx, of=fp, rows=rows, fps=total_frames / film_s if film_s else 0.0, never=shut, abort=abort, look=lambda asks: seen.answers(
                    asks, source, rate, hdr, os.path.join(out_dir, "read"), fp, abort=abort,
                    on_progress=lambda d, t: progress.progress("read", d, t, "picture(s) looked at"), never=shut))
                if cancel.stopped(abort):
                    return _cancelled()
                if got is not None:
                    join["tags"] = got
                line = "%d entries decided by the film's pictures" % sum(1 for t in got or () if t.get("read")) if not why else "not looked at: %s; each sentence is judged by itself" % why
                _say("read: %s" % line)
                progress.done("read", line)
                report["stages"]["read"] = {"seconds": round(time.time() - t0, 1), "why": why}
            else:
                progress.skipped("read", "not needed: nothing in this film is left to the app" if reading.MARK else "not needed: each sentence is judged by itself")
            va_stats = None
            if vidalign.lean(join):
                va_rows, unheard = vidalign.unheard_rows(join, lx, lang_tier)
                # A marked word nobody heard, under a filter that is switched OFF, is neither
                # listened for again nor muted as a slot: both exist only to mute it.
                unheard = plan_mod.unheard_wanted(va_rows, unheard, join["tags"], plan_n, lx, tier)
                reheard, listened = None, set()
                if unheard and os.path.exists(wav):
                    rdir = os.path.join(out_dir, "subs", "rehear")
                    os.makedirs(rdir, exist_ok=True)

                    def _hear(lo_cs, hi_cs, n):
                        got, _why = hear(wav, lo_cs, hi_cs, os.path.join(rdir, "s%04d" % n),
                                         abort=abort)
                        return got

                    reheard = vidalign.rehear(
                        va_rows, unheard, lx, _hear, known=join["events"], abort=abort,
                        words=language["words"], cues=cues, listened=listened,
                        on_progress=lambda d, t: progress.progress("vidangel", d, t,
                                                                    "marked words heard again"))
                    if cancel.stopped(abort):
                        return _cancelled()
                added, va_stats = vidalign.join_language(
                    join, new_moments, rate, lx, lang_tier, va_rows, unheard, reheard,
                    vidalign.remarks(va_rows, unheard, cues, language["words"], lx), listened=listened)
                new_moments += added
            # ONLY THE SCENES THAT ARE SWITCHED ON become black screens. Marked scenes that
            # touch are merged into one stretch, so a scene switched off has to be left out
            # BEFORE the merge: afterwards it is inside a stretch that is filtered as a whole.
            seed_join = join if plan_n is None else dict(
                join, tags=plan_mod.filtered_tags(join["tags"], plan_n, lx, tier))
            seeds = vidalign.visual_seeds(seed_join, rate, film_s)
            # WHERE VIDANGEL TAKES ONLY THE SOUND under a scene heading, the sound goes and the
            # picture stays (vidalign.sound_seeds). In the mute lane, so they join the words.
            sounds = vidalign.sound_seeds(seed_join, rate, film_s)
            new_moments += sounds
            va["timeline"] = vidalign.timeline_rows(join, film_s, va_rows)
            va["seeded"] = len(seeds) + len(sounds) + int((va_stats or {}).get("cards_added") or 0)
            va["language"] = va_stats
            sm["vidangel"] = va
            drift = va.get("runtime_warning")
            fit = join["fit"]
            report["stages"]["vidangel"] = {"seconds": round(time.time() - t0, 1),
                                            "verdict": fit.get("verdict"), "offset": fit.get("offset"),
                                            "offset_lo": fit.get("offset_lo"),
                                            "offset_hi": fit.get("offset_hi"),
                                            "matched": fit.get("matched"), "typed": fit.get("typed"),
                                            "scenes": len(seeds), "sound_only": len(sounds),
                                            "language": va_stats}
            if vidalign.lean(join):
                span_lo, span_hi = slotfit.offset_span(fit)
                line = ("%s (%s): this file is the version the filters were made for (%d of %d marked words found, "
                        "%+.1f s, within %.1f s). %d scene(s) placed"
                        % (va.get("title") or "?", va.get("year") or "?", int(fit.get("matched") or 0),
                           int(fit.get("typed") or 0), float(fit.get("offset") or 0.0),
                           max(float(fit.get("offset") or 0.0) - span_lo,
                               span_hi - float(fit.get("offset") or 0.0)), len(seeds)))
                if sounds:
                    line += "; %d stretch(es) muted where only the sound is marked" % len(sounds)
                if fit.get("few"):
                    line += "; %s" % fit["reasons"][0]
                line += vidalign.covered(va_stats)
            else:
                line = ("%s (%s): too few marked words to prove this is the version the filters were made for — full "
                        "local scan, %d scene(s) placed loosely for review"
                        % (va.get("title") or "?", va.get("year") or "?", len(seeds)))
            _say("vidangel: %s" % line)
            progress.done("vidangel", line + ((" — " + drift) if drift else ""))
    else:
        progress.skipped("read", "not needed: filters off for this scan")
        progress.skipped("vidangel", "filters off for this scan")

    # --- one picture decode: the proxy, the shots, the framing, the frames ---------------------
    # WHERE TO LOOK (2026-12-27). On a confirmed fit VidAngel's list says where the nudity is, so
    # the full-resolution frames (a 4K tonemap and a JPEG each — the expensive branch of this
    # decode) are only written inside those scenes, and the detector only reads there. The small
    # sampled frames are still written for the WHOLE film: every consumer counts them ("the k-th
    # file is source frame k*stride", frames.sampled_frames and the worker), and they are cheap.
    # With the decisions already made (`planned`) no detection runs at all.
    lean_scan = vidalign.lean(join)
    planned = lean_scan and plan_n is not None
    if lang_tier != tier and not planned:
        # Carded at every word for choices that could not be applied after all (VidAngel off for
        # this scan): the film is reviewed under its tier, so the words the tier keeps go.
        new_moments = plan_mod.prune_to_tier(new_moments, tier)
    detect_windows, detect_why = None, None
    if lean_scan:
        nud = [(sp["lo"], sp["hi"]) for sp in vidalign.visual_spans(join, film_s, ("nudity",))]
        detect_windows = vidalign.frame_windows(nud, rate, total_frames, margin_s=DETECT_MARGIN_S,
                                                snap=stride) or None
        if planned:
            # Nothing is cut and nothing is boxed (user-dictated 2026-12-27): the step said "a
            # scene that is cut needs no boxes" on the film's page long after both were gone.
            detect_why = ("not needed: the decisions were made before the scan, and a black "
                          "screen covers the whole picture")
        elif not detect_windows:
            detect_why = "not needed: no nudity is marked in this film"
    want_detect = not skip_detect and detect_why is None
    detail_windows = None
    if lean_scan:
        if not want_detect:
            ddir = None
        elif len(detect_windows) <= MAX_DETAIL_WINDOWS:
            detail_windows = detect_windows
    t0, _load0 = time.time(), batch.load_average()
    progress.step("extract")
    # RESUME (user-dictated 2026-10-07): a finished extraction for this exact file and these settings
    # is not decoded again — 14 minutes on Drive (2011). A folder from before stages.json existed is
    # adopted when its output passes the same coverage checks below plus a readable proxy and WAV.
    params_x = {"stride": stride, "persons": bool(ddir), "hdr": bool(hdr),
                "total_frames": total_frames, "size": size,
                "detail_windows": [list(w) for w in detail_windows] if detail_windows else None}
    params_x.update(clock)
    detail_expected = (frames_mod.expected_samples_in(total_frames, stride, detail_windows)
                       if detail_windows else None)
    # Noted as finished AND still there: a folder somebody emptied in part is decoded again.
    reuse_x = (resume.reusable(out_dir, fp, "extract", params_x)
               and all(os.path.exists(p) for p in (cuts_file, crop_file, proxy))
               and len(frames_mod.sampled_frames(fdir, stride))
               == frames_mod.expected_samples(total_frames, stride))
    if not reuse_x and not clock:
        okx, whyx = _extract_on_disk(fdir, ddir, proxy, wav, cuts_file, crop_file, stride, rate, tb,
                                     vs, total_frames, False, j,
                                     detail_expected=detail_expected)
        if okx:
            resume.done(out_dir, fp, "extract", params_x, adopted=True)
            reuse_x = True
    if reuse_x:
        _say("extract: reusing the finished extraction from an earlier run")
        ok, why = True, "reused"
        progress.reused("extract", "from an earlier run")
    else:
        resume.forget(out_dir, "extract")
        if ddir:
            # A detail folder from a run with OTHER windows would leave frames this run never
            # asked for, and the count below could not tell them from its own.
            shutil.rmtree(ddir, ignore_errors=True)
        expected_x = frames_mod.expected_samples(total_frames, stride)
        ok, why = frames_mod.extract(source, fdir, proxy, wav, rate, hdr, stride=stride,
                                     audio_index=aidx or 0, with_audio=aidx is not None,
                                     cuts_file=cuts_file, crop_file=crop_file,
                                     pix_fmt=vs.get("pix_fmt"), detail_dir=ddir, abort=abort,
                                     detail_windows=detail_windows, asr_audio=False,
                                     picture_start=vs.get("start_time"),
                                     # Made a piece at a time: one stopped goes on where it was.
                                     total_frames=total_frames, time_base=tb, late=probe.picture_late(j),
                                     pieces_dir=os.path.join(out_dir, "pieces"),
                                     made_from=[fp, params_x],
                                     on_frames=lambda n: progress.progress(
                                         "extract", n, expected_x, "frames"))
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
        return None, {"error": "%s (%s)" % (probe.UNEVEN, cwhy)}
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
    want_detail = detail_expected if detail_expected is not None else len(sampled)
    if ddir and ndetail != want_detail:
        # Reported, not fatal: the whole-frame tier still works and is what the pipeline had before.
        # Silently running the person tier over a fraction of the film is the thing to avoid.
        _say("extract: WARNING %d detail frames against %d expected — the person tier can only run on "
             "the ones that exist" % (ndetail, want_detail))
    report["stages"]["extract"]["detail_frames"] = ndetail
    report["stages"]["extract"]["reused"] = bool(reuse_x)
    if not reuse_x:
        resume.done(out_dir, fp, "extract", params_x)
    _say("extract: %d frames%s in %.0fs (%s)"
         % (len(sampled), " + %d detail" % ndetail if ddir else "", time.time() - t0, cwhy))

    sm["extraction"] = {"stride": stride, "target_fps": target_fps, "hdr": hdr,
                        "tonemap": frames_mod.tonemap_chain() if hdr else None,
                        "infer_size": size or None, "lean": bool(lean_scan),
                        "detail_windows": [list(w) for w in detail_windows] if detail_windows else None}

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

    # Language cards were made before any shot existed (the sound comes first now).
    for m in new_moments:
        if m.get("shot_id") is None:
            m["shot_id"] = shots_mod.shot_index_for_frame(shot_list, int(m["start_frame"]))

    # --- what is still there right beside a black screen -------------------------------------------
    # Outside the slots of the list, and over the next cuts while it is there (edges.py). Here, because the look needs the shots and what is said
    # in a scene hangs on where it begins and ends.
    beside = None
    never = edges.unlooked(seeds, (sm.get("vidangel") or {}).get("timeline"), rate) if planned else []
    if planned and seeds:
        t0, _load0 = time.time(), batch.load_average()
        # A list that was put on another rating than the film's level is measured by that one here too (2026-12-31).
        plan_mod.measure(seeds, (join or {}).get("tags"), plan_n, lx, sm["tier"])
        beside = edges.beyond(seeds, shot_list, rate, lambda asks: seen.answers(
            asks, source, rate, hdr, os.path.join(out_dir, "beside"), fp, abort=abort,
            on_progress=lambda d, t: progress.progress("structure", d, t, "picture(s) beside a black screen looked at"), never=never),
            sm.get("cuts"), never, sm["tier"])
        if cancel.stopped(abort):
            return _cancelled()
        report["stages"]["beside"] = {"load_start": _load0, "load_end": batch.load_average(),
                                      "seconds": round(time.time() - t0, 1), "looks": beside["looks"]}

    # --- a word that is SEEN -------------------------------------------------------------------
    # A mark whose word is only written in the picture mutes nothing (slotfit.word_tags): it is looked for in the
    # film's own pictures and gets a box that goes with it, or a black screen (seen.py, wordbox.py, 2026-12-29). Here,
    # because the look needs the shots.
    written_cards = []
    if planned:
        def foreign_lines():
            """What is said in another language, in English: the track that has only that, and every line of a film whose own
            sound is not English."""
            folder = os.path.join(out_dir, "subs", "foreign")
            os.makedirs(folder, exist_ok=True)
            got, _why = texttracks._read(
                source, texttracks.marked(j.get("streams"))[:1], folder, fp,
                lambda film, tracks, into, abort=None: subtitles.read_all(
                    film, j.get("streams") or [], into, versions.FFMPEG,
                    ocr=lambda m, o, c, cb, ab: worker.run_ocr(m, o, c, on_progress=cb, abort=ab), custom_words=custom,
                    run=lambda argv, ab: procs.run_capture(argv, abort=ab), abort=abort, picture_start=vs.get("start_time"),
                    tracks=tracks), abort)
            spoken_in = probe.audio_language(audio_streams, aidx)
            return got + ([] if spoken_in in subtitles.ENGLISH + texttracks.NOT_NAMED else cues)
        t0, _load0 = time.time(), batch.load_average()
        written_cards, looked = seen.ensure(
            seed_join, seed_join["tags"], source, rate, total_frames, shot_list, cues, hdr, os.path.join(out_dir, "seen"), lx,
            words=language["words"], ident=fp, abort=abort, foreign=foreign_lines, size=(width, height), never=never,
            place=(lambda *found, **kw: wordbox.place(*found, size=(width, height), **kw)) if wordbox.SWITCHED_ON else None,
            on_progress=lambda d, t: progress.progress("structure", d, t, "picture(s) read for a written word"))
        if cancel.stopped(abort):
            return _cancelled()
        if looked:
            sm["seen"] = looked
            report["stages"]["seen"] = {"load_start": _load0, "load_end": batch.load_average(),
                                        "seconds": round(time.time() - t0, 1), "marks": len(looked["marks"]),
                                        "looks": looked["looks"], "covers": len(written_cards)}
            _say("written words: %s" % seen.summary(looked))

    # --- nudity ------------------------------------------------------------------------------
    progress.step("detect")
    if cancel.stopped(abort):
        return _cancelled()
    # WHERE THE DETECTOR LOOKS (2026-12-26, Saw: the full-timeline pass took 3 h and was not even
    # reliable; rebuilt 2026-12-27). On a confirmed fit VidAngel — not the detector — says where the
    # nudity is, so the detector only reads inside those scenes, to give them boxes. The windows
    # were worked out before the decode (`detect_windows`), which wrote full-resolution frames for
    # exactly these frames and no others.
    residual_rows = []
    if detect_why and not skip_detect:
        _say("detect: skipped — %s" % detect_why)
        progress.skipped("detect", detect_why)
    elif detect_windows:
        _say("detect: looking inside %d VidAngel nudity scene(s) only" % len(detect_windows))
    if want_detect:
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
            progress.reused("detect", "from an earlier run: %d detections over %d frames"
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
        if vetoes and not lean_scan:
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
        # VidAngel owns WHERE, the detector knows WHAT. A detection inside a marked scene gives
        # that scene its boxes, bodies and faces and stops being a second card for it. (The first
        # join DROPPED them: 41 nudity moments on Pulp Fiction, every VidAngel scene left boxless.)
        # After bodymask.attach on purpose, so the bodies and faces travel with the boxes.
        if seeds:
            n_vis = len(vis)
            vis = vidalign.absorb_detections(seeds, vis, slack_frames=stride)
            _say("detect: %d moment(s) gave their boxes to VidAngel's scenes; %d stay cards of "
                 "their own" % (n_vis - len(vis), len(vis)))
        if detect_windows and isinstance(sm.get("vidangel"), dict):
            sm["vidangel"]["residual_check"] = {"windows": [list(w) for w in detect_windows],
                                                "rows": residual_rows}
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
    if lean_scan and not skip_probe:
        # NOT RUN ON A CONFIRMED FIT (2026-12-27). These checks exist to FIND violence and sexual
        # content when nothing else knows where it is: an audio tagger over the whole film and an
        # embedding of every sampled frame, for a head that misses 1 region in 168 at about 750
        # false cards a film. VidAngel's list already marks those scenes, by hand.
        skip_probe = True
        _say("checks: skipped — VidAngel's list already marks this film's violence and sexual content")
        progress.skipped("checks", "not needed: the filter list already marks these scenes")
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

    # --- who is under the box ------------------------------------------------------------------
    progress.step("previews")
    if cancel.stopped(abort):
        return _cancelled()
    # Only the frames that belong to a moment, never the whole film: identification is ~1.3 s a frame
    # on CPU, and a film's worth of it would be an hour spent on faces nobody will read. The result
    # goes ON THE MAP, because Pass 2 renders from the map and the source alone.
    if not skip_faces and new_moments and not planned:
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

    # --- assemble, decide, save ---------------------------------------------------------------
    if cancel.stopped(abort):
        return _cancelled()
    t0, _load0 = time.time(), batch.load_average()
    raws = sorted(new_moments + seeds, key=lambda x: x["start_frame"])
    # BLACK SCREEN, SOUND ON OR OFF (user-dictated 2026-12-27): a picture moment is blacked out
    # whole, and whether its sound goes too is read off what is said during it — the film's own
    # subtitles first, the transcript where there are none (dialogue.py). Done here, before the
    # cards are shaped, so every card opens with the treatment its lines call for and the plan
    # below only has to say filter or keep.
    film_rating = (sm.get("vidangel") or {}).get("rating")
    # First the cut each of them begins and ends at, because what is said in it hangs on that (edges.py).
    moved, holes = edges.scraps(raws, sm.get("shots"), rate, sm.get("cuts")), []
    dstats = dialogue.annotate(raws, rate, cues, language["words"], rating=film_rating)
    report["dialogue"] = dict(dstats, rating=film_rating)
    if dstats["blackout"] or dstats["blackout+mute"]:
        _say("picture moments: %d keep their sound, %d are muted too (the film is rated %s)"
             % (dstats["blackout"], dstats["blackout+mute"], film_rating or "nothing the filter list names"))
    # After the sound of the others was settled: a written word makes none, so its black screen keeps the film's.
    raws = sorted(raws + written_cards, key=lambda x: x["start_frame"])
    built = []
    for i, m in enumerate(raws):
        # Decisions are left PENDING deliberately: suggested_decision is what the card opens showing,
        # and a pre-filled decision would make segmap.ready_for_pass2 think Adam had reviewed it.
        mm = segmap.shape_moment("m%04d" % i, m)
        built.append(mm)
    sm["moments"] = built
    ok, why = segmap.set_state(sm, "awaiting_review")
    if not ok:
        return None, {"error": "state machine refused awaiting_review: %s" % why}
    # --- the decisions made before the scan ----------------------------------------------------
    plan_line = None
    if plan_n is not None:
        sm["plan"] = plan_n
    if planned:
        pstats = plan_mod.decide(built, join["tags"], plan_n, lx, tier)
        sm["plan_result"] = pstats
        # The edition is named for these (render.edition_name). Kept on the map because the
        # render has neither VidAngel's list nor the word list to work them out again.
        sm["plan_custom"] = plan_mod.custom(join["tags"], plan_n, lx, tier)
        # And no line on a black screen may say a word that is muted (describe.words_muted).
        kinds = plan_mod.mutes(join["tags"], plan_n, lx, tier)
        if kinds is None:
            sm.pop("mutes", None)
        else:
            sm["mutes"] = kinds
        report["plan"] = pstats
        plan_line = plan_mod.describe(pstats)
        # Two black screens less than a slot apart are one, at the level at which both are black.
        holes = edges.joined(built, rate)
        built = sm["moments"] = sorted(segmap.assign_ids(built + holes), key=lambda x: x["start_frame"])
        # THE READ FOR INNUENDO (user-dictated 2026-10-06) IS A REVIEW STEP, and this film has
        # none (user-dictated 2026-12-27: decide first, then process to the final file). What
        # stands in for it is VidAngel's own "Sexual Reference" tags, which a person placed.
        sm.pop("needs_transcript_review", None)
        ready, rwhy = (False, "%d moment(s) no filter speaks for" % pstats["left"]) \
            if pstats["left"] else segmap.ready_for_pass2(sm)
        _say("plan: %s" % plan_line)
        if not ready:
            # THERE IS NO REVIEW TO STOP AT (2026-12-27: the app is VidAngel's experience, filters
            # then Start). A film the filters cannot fully decide fails here with the reason,
            # instead of waiting for ever at a step nobody can reach.
            return None, {"error": "The filters could not be applied to this film: %s. Nothing "
                                   "was filtered." % rwhy, "plan": pstats}
        segmap.set_state(sm, "ready_for_pass_2", "decided before the scan")
    elif plan_n is not None:
        plan_line = ("the choices made before the scan could not be applied: the filter list was "
                     "not confirmed for this file, so the film stops for review")
        sm["plan_result"] = {"unused": plan_line}
        _say("plan: %s" % plan_line)
    report["edges"] = {"beside": beside, "moved": moved, "holes": [[c["start_frame"], c["end_frame"]] for c in holes],
                       "line": edges.line(moved, holes, rate, beside)}
    if report["edges"]["line"]:
        _say("black screens: %s" % report["edges"]["line"])
    report["stages"]["assets"] = {"load_start": _load0, "load_end": batch.load_average(), "seconds": round(time.time() - t0, 1), "moments": len(built)}

    map_dir = os.path.join(out_dir, "maps")
    path = segmap.map_path(map_dir, fp)
    segmap.save(sm, path)

    report["counts"] = segmap.counts_by_bucket(sm)
    report["map"] = path
    report["total_seconds"] = round(time.time() - t_start, 1)
    if planned:
        progress.done("previews", "decided before the scan: %s" % plan_line)
    else:
        progress.done("previews", "%d moment(s) to review%s"
                      % (len(sm.get("moments") or []), ("; " + plan_line) if plan_line else ""))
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
