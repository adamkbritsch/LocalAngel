"""Re-derive a film's moments from cached detections, without re-running inference.

THE PLAN MAKES THIS A REQUIREMENT, in its own words: "Changing a threshold, padding, smoothing or
word list re-derives moments and masks from cached detections and never re-runs inference." Until
now there was no way to do it. Every floor in this project has been revised three times — the
hand-set table, then the library-wide rates, then the detections judged by eye — and each revision
could only reach a film by scanning it again, which for a 115-minute 4K source means a 33 GB
download and an hour and a half of detector time to re-read numbers that were already on disk.

WHAT THIS MEANS IN PRACTICE, measured: a calibration derived on 2026-09-24 turned two labels off,
moved FEMALE_BREAST_EXPOSED from 0.24 to 0.60, and let the PG profile answer the covered-nudity
detections its tier does not count. Applied to the scans already on this machine that is 1,347 cards
needing a decision falling to 93. None of it reached a single existing segment map, because the map
stores moments and the moments were derived under the old numbers.

DECISIONS ARE THE THING AT RISK, so the report leads with them. segmap.carry_decisions matches an
old decision onto a new moment by identity and overlap, and returns how many found no home — the
number that says how much of Adam's review a threshold change just cost him. This tool refuses to
write when that number is above a limit unless told to go ahead, because "re-derive and lose four
hours of review" and "re-derive and lose nothing" should not be the same keystroke.

A PROFILE DECISION IS NOT REVIEW. carry_decisions already skips them — the profile is re-applied on
every derivation, and carrying a stale one would keep a moment marked "doesn't count" after a tier
change that made it count — so they never appear in the dropped count either.

LANGUAGE IS RE-DERIVED TOO, from the cached transcript. An earlier version carried language moments
through untouched on the grounds that this tool did not load the transcript or the lexicon — which
was true and was the wrong shape of answer, because transcript.json sits in the same work directory
as detections.json and re-reading it costs no inference either. It mattered on the first real film:
the single flagged word's mute span was 15.2 seconds because of a DTW mis-alignment, the cap that
fixes it landed in asr.py, and without this the only way to apply it to a map already on disk was to
re-transcribe.

A transcript that cannot be read leaves the existing language moments alone rather than dropping
them, and says so. Losing a reviewed mute to a missing file would be the expensive direction.
"""

import argparse
import json
import os
import sys

import calibration
import moments as moments_mod
import segmap
import tracks

DEFAULT_MAX_DROPPED = 0


def cached_detections(work_dir):
    """(detections, reason). The raw per-frame detections a scan left behind."""
    p = os.path.join(work_dir, "detections.json")
    try:
        with open(p) as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return None, "no cached detections at %s — this film has not been scanned" % p
    except (OSError, ValueError) as e:
        return None, "unreadable detections (%s)" % e
    rows = doc.get("detections")
    if not isinstance(rows, list):
        return None, "detections.json has no detection list"
    return doc, "ok"


def rederive_shots(sm, work_dir):
    """(shots, reason). Re-derive the shot list from the cached scene scores.

    SHOTS COME FROM A CACHED FILE TOO, and leaving them out of this tool was a hole in its own
    guarantee. cuts.txt holds every frame's scene score — 75,860 of them for a 52-minute film — so
    re-thresholding costs no decode and no inference, which is exactly the promise the module
    docstring makes about moments.

    It mattered immediately. natural_threshold was fixed on 2026-09-24 after it declared that film
    to have 2 cuts and 3 shots; without this, the only way to apply that fix to a map already on
    disk was to re-scan the film — 33 GB and an hour and a half to re-read numbers already
    sitting next to it."""
    import shots as shots_mod
    import timing
    path = os.path.join(work_dir, "cuts.txt")
    if not os.path.exists(path):
        return None, "no cached scene scores at %s" % path
    media = sm.get("media") or {}
    rate = timing.parse_rate(media.get("rate"))
    if rate is None:
        return None, "the map has no usable frame rate"
    total = int(media.get("total_frames") or 0)
    if total <= 0:
        return None, "the map has no frame count"
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError as e:
        return None, "unreadable scene scores: %s" % e
    # The time base the scan wrote with. metadata=print emits an integer pts against the stream's
    # own base, and 1/1000 is what the extract stage uses.
    cuts = shots_mod.parse_cuts(text, rate, __import__("fractions").Fraction(1, 1000))
    if not cuts:
        return None, "no scene scores parsed"
    threshold = shots_mod.natural_threshold([sc for _f, sc in cuts])
    frames = shots_mod.shot_cuts(cuts, threshold)
    out = shots_mod.shots_from_cuts(frames, total)
    return out, ("%d shot(s) at threshold %.3f, from %d cached score(s)"
                 % (len(out), threshold, len(cuts)))


def rederive_language(sm, work_dir, tier=None):
    """(moments, reason). Language moments rebuilt from the cached transcript and the live lexicon.

    None means "leave what is there": a missing or unreadable transcript must not silently delete
    mutes somebody has already reviewed."""
    import asr
    import lexicon
    import moments as moments_mod
    import timing
    path = os.path.join(work_dir, "transcript.json")
    if not os.path.exists(path):
        return None, "no cached transcript at %s" % path
    try:
        with open(path) as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        return None, "unreadable transcript: %s" % e
    media = sm.get("media") or {}
    rate = timing.parse_rate(media.get("rate"))
    if rate is None:
        return None, "the map has no usable frame rate"
    # The scan's final words (loops repaired) when it wrote them, else the raw transcript filtered the
    # same way every reader filters it.
    dropped = 0
    words = None
    final = os.path.join(work_dir, "words.json")
    if os.path.exists(final):
        try:
            with open(final) as fh:
                words = json.load(fh)
        except (OSError, ValueError):
            words = None
    if not words:
        # Scanned before words.json: the old loop rule, the list its Transcript tab still reads.
        words, dropped = asr.legacy_words_from_doc(doc)
    if not words:
        return None, "the transcript carries no timed words"
    lx, lwhy = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))
    use_tier = tier or sm.get("tier") or "PG"
    # The SUBTITLES, re-crossed against the live lexicon and tier (2026-10-07). There is no audio here,
    # so a word an earlier scan re-heard keeps that measured timing (subtitles.carry_refined).
    import subtitles
    cached = subtitles.load(work_dir) or {}
    cues = cached.get("cues") or []
    xref = subtitles.cross_reference(words, cues, lx, lexicon, use_tier) if cues else None
    if xref:
        subtitles.carry_refined(xref["read_only"], (cached.get("xref") or {}).get("read_only"))
    flagged = subtitles.flagged_with_sources(words, xref, lx, use_tier)
    shots = [tuple(x) for x in (sm.get("shots") or [])] or [(0, int(media.get("total_frames") or 1))]
    out = [segmap.shape_moment(None, m)
           for m in sorted(moments_mod.language_moments(flagged, rate, shots),
                           key=lambda x: x["start_frame"])]
    why = ("%d word(s), %d flagged, %d moment(s); lexicon %s" % (len(words), len(flagged), len(out), lwhy))
    if dropped:
        why += "; dropped %d looped segment(s)" % dropped
    if xref:
        why += "; subtitles: %d heard-and-read, %d read-not-heard" % (
            xref["stats"]["corroborated"], xref["stats"]["read_only"])
    over = asr.over_long_words(words)
    if over:
        why += "; %d word(s) had impossible timing and were capped" % len(over)
    return out, why


def rederive(sm, doc, cal=None, tier=None, language_rederived=False):
    """PURE. (moments, stats). The film's VISUAL moments re-derived, with decisions carried.

    Language moments are passed through untouched — they are derived from the transcript and the
    lexicon, neither of which is loaded here. A version that rebuilt every moment would drop them
    silently, which is the more expensive of the two mistakes."""
    media = sm.get("media") or {}
    width = int(media.get("width") or 0)
    height = int(media.get("height") or 0)
    active = tuple(media.get("active_area") or (width, height, 0, 0))
    stride = int(doc.get("stride") or 12)
    tier = tier or sm.get("tier") or "PG"
    shot_list = [tuple(s) for s in (sm.get("shots") or [])]
    if not shot_list:
        total = int(media.get("total_frames") or 0)
        shot_list = [(0, max(1, total))]

    dets = [(d["frame"], d["label"], d["score"],
             tracks.to_active(tuple(d["box"]), width, height, active))
            for d in doc.get("detections") or []]

    old = sm.get("moments") or []
    old_visual = [m for m in old if m.get("category") != "language"]
    language = [m for m in old if m.get("category") == "language"]

    vis = moments_mod.group_detections(dets, shot_list, stride, tier, cal=cal)
    vis = moments_mod.merge_same_shot_labels(vis, tier=tier)
    # Whole-body covers and their face cut-outs, as pass1 attaches them (bodymask).
    import bodymask
    conv = lambda box: tracks.to_active(box, width, height, active)
    people = bodymask.boxes_by_frame(doc.get("people"), conv)
    faces = bodymask.boxes_by_frame(doc.get("faces"), conv)
    if people or faces:
        bodymask.attach(vis, people, faces)
    # SHAPE FIRST, then carry. The grouper returns bare dicts; a map written straight from them has
    # no `id`, no `review_assets` slot and no `decision` key, and six downstream consumers key on
    # those. carry_decisions and carry_assets then fill the slots shape_moment created.
    vis = [segmap.shape_moment(None, m) for m in sorted(vis, key=lambda x: x["start_frame"])]
    vis, carried, dropped = segmap.carry_decisions(old_visual, vis)
    # The PICTURES, not just the decisions. Re-derivation renumbers the moments it rebuilds, and
    # the mapping from moment to representative frame lives only on the moment — so without this a
    # re-derived film opens as a grid of grey placeholders and cannot be reviewed at all.
    vis, assets_carried, blind = segmap.carry_assets(old_visual, vis)

    stats = {
        "tier": tier,
        "visual_before": len(old_visual),
        "visual_after": len(vis),
        "language_kept": len(language),
        "language_rederived": bool(language_rederived),
        "decisions_carried": carried,
        "decisions_dropped": dropped,
        "assets_carried": assets_carried,
        "moments_without_assets": blind,
        "gating_before": _gating(old_visual),
        "gating_after": _gating(vis),
    }
    # ONE assembly point, so ids are assigned exactly once over the whole film. Existing ids survive
    # (the language moments keep theirs, and with them the review state keyed on them) and the
    # rebuilt visual moments are numbered past the highest one, so the two sets cannot collide.
    return segmap.assign_ids(vis + language), stats


def _gating(ms):
    """PURE. How many moments still demand a decision before Pass 2 may run."""
    return sum(1 for m in ms
               if m.get("bucket") in ("high_confidence", "review")
               and (m.get("decision") or "pending") == "pending")


def format_stats(stats, label_delta=None):
    lines = [
        "tier %s" % stats["tier"],
        "  visual moments      %4d -> %4d" % (stats["visual_before"], stats["visual_after"]),
        "  needing a decision  %4d -> %4d" % (stats["gating_before"], stats["gating_after"]),
        "  language moments    %4d (%s)" % (
            stats["language_kept"],
            "re-derived from the cached transcript" if stats.get("language_rederived")
            else "carried through, not re-derived"),
        "  decisions carried   %4d" % stats["decisions_carried"],
        "  decisions LOST      %4d" % stats["decisions_dropped"],
        "  review frames kept  %4d" % stats.get("assets_carried", 0),
        "  moments with NO frame %2d%s" % (stats.get("moments_without_assets", 0),
                                           "  <- these cannot be reviewed"
                                           if stats.get("moments_without_assets") else ""),
    ]
    if label_delta:
        lines.append("  per label:")
        for lb, (a, b) in sorted(label_delta.items(), key=lambda kv: -(abs(kv[1][1] - kv[1][0]))):
            if a != b:
                lines.append("    %-28s %4d -> %4d" % (lb, a, b))
    return "\n".join(lines)


def label_counts(ms):
    """PURE. {label: n} over a moment list."""
    out = {}
    for m in ms or []:
        lb = m.get("label")
        if lb:
            out[lb] = out.get(lb, 0) + 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Re-derive a film's moments from cached detections, without re-running inference")
    ap.add_argument("map", help="path to the segment map JSON")
    ap.add_argument("--work-dir", required=True, help="the scan directory holding detections.json")
    ap.add_argument("--tier", default=None, choices=["G", "PG", "PG-13"],
                    help="re-derive at a different tier (default: the map's own)")
    ap.add_argument("--state-dir", default=os.path.expanduser("~/.expurgate"))
    ap.add_argument("--relang", action="store_true",
                    help="re-derive language moments from the cached transcript as well")
    ap.add_argument("--reshot", action="store_true",
                    help="re-derive the shot list from the cached scene scores as well")
    ap.add_argument("--no-calibration", action="store_true",
                    help="use the built-in floors even if a calibration exists")
    ap.add_argument("--max-dropped", type=int, default=DEFAULT_MAX_DROPPED,
                    help="refuse to write if more than this many decisions would be lost")
    ap.add_argument("--write", action="store_true", help="actually write (default: report only)")
    a = ap.parse_args(argv)

    sm, why = segmap.load(a.map)
    if not sm:
        print(why)
        return 1
    if any(isinstance(m, dict) and m.get("vidangel") for m in sm.get("moments") or []):
        print("this film is filtered by VidAngel's list, which is in neither the detections nor the "
              "transcript: start it again instead")
        return 1
    doc, dwhy = cached_detections(a.work_dir)
    if not doc:
        print(dwhy)
        return 1

    cal = None
    if not a.no_calibration:
        cal, cwhy = calibration.load(calibration.calibration_path(a.state_dir))
        print(calibration.summary(cal) if cal else cwhy)

    if a.reshot:
        sh, why = rederive_shots(sm, a.work_dir)
        if sh is None:
            print("shots: %s" % why)
        else:
            print("shots: %d -> %d (%s)" % (len(sm.get("shots") or []), len(sh), why))
            sm["shots"] = [list(x) for x in sh]

    if a.relang:
        lang, lwhy = rederive_language(sm, a.work_dir, a.tier)
        print("language: %s" % lwhy)
        if lang is not None:
            old_lang = [m for m in (sm.get("moments") or []) if m.get("category") == "language"]
            kept, carried, lost = segmap.carry_decisions(old_lang, lang)
            print("language: %d -> %d moment(s), %d decision(s) carried, %d lost"
                  % (len(old_lang), len(kept), carried, lost))
            sm["moments"] = [m for m in (sm.get("moments") or [])
                             if m.get("category") != "language"] + kept

    before = [m for m in (sm.get("moments") or []) if m.get("category") != "language"]
    new, stats = rederive(sm, doc, cal=cal, tier=a.tier, language_rederived=bool(a.relang))
    after = [m for m in new if m.get("category") != "language"]

    ca, cb = label_counts(before), label_counts(after)
    delta = {lb: (ca.get(lb, 0), cb.get(lb, 0)) for lb in set(ca) | set(cb)}
    print(format_stats(stats, delta))

    if not a.write:
        print("\nreport only — pass --write to apply")
        return 0
    if stats["decisions_dropped"] > a.max_dropped:
        print("\nREFUSED: %d decision(s) would be lost, over the --max-dropped limit of %d. "
              "Nothing was written." % (stats["decisions_dropped"], a.max_dropped))
        return 2
    sm["moments"] = new
    if a.tier:
        sm["tier"] = a.tier
    segmap.save(sm, a.map)
    print("\nwrote %s" % a.map)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
