#!/usr/bin/python3
"""engine/vidalign.py — the VidAngel timeline joined to a scanned film.

REBUILT 2026-12-27. The first join mapped each tag through a runtime-ratio "scale" and padded it
half a second. Both halves were wrong (see slotfit.py for the measurements), so on Pulp Fiction it
put 96 of 586 word tags near a heard word, opened 234 language cards that were nobody's word, and
left every nudity seed without a box. What replaced it, in the order a scan uses it:

  open_join()        fetch the timeline and CHECK THE VERSION against the words heard in this
                     file. Decided 2026-12-27: LocalAngel finds out by itself whether a file is
                     the version VidAngel's timestamps were made for, and rejects one that is not.
  rejection()        the sentence a scan of the wrong cut fails with — before any picture work.
  visual_spans()     where VidAngel marks nudity and violence, on the local clock, as the full
                     6-second slots the timestamps can mean. Also what the picture steps are
                     NARROWED to (decided the same day: with VidAngel's list, less has to be
                     looked for).
  join_language()    pin each word tag to the heard word it marks: with the right word on every
                     timestamp the list can be relied on. A tag whose word this tier keeps makes
                     no card; a tag nothing was heard for is heard again, and only then becomes a
                     slot-wide card.
  visual_seeds()     one cut card per marked scene.
  absorb_detections() local nudity detections inside a marked scene become that card's boxes
                     instead of being thrown away.

Nothing here raises: a film VidAngel does not carry, a dead API or a garbage tag degrades to a
scan with the local detectors alone, never to a failed film. Only a timeline that EXISTS and does
not fit refuses the file.
"""
import bisect
import os
import re

import series
import slotfit
import timing
import vidangel

# The LocalAngel categories a VidAngel tag can become a card in.
SEED_CATS = ("language", "nudity", "violence")
VISUAL_CATS = ("nudity", "violence")

# What a seeded card opens showing. Language mutes; the visual categories CUT (docs/VIDANGEL.md).
SUGGESTED = {"language": "mute", "nudity": "cut", "violence": "cut"}
# Every category a marked scene can black the screen under: the scene headings, and nothing
# else (scene_category).
PICTURE_CATS = VISUAL_CATS


def scene_category(tag):
    """PURE. The picture category this tag blacks the screen under, or None when it does not:
    its heading's own for a scene; None for a sound-only tag, for a tag with no filter, and
    for EVERY tag under a word heading.

    A SWEAR WORD NEVER BLACKS THE PICTURE (decided 2026-12-28). VidAngel types some tags under its word
    headings "audiovisual" (13 on Pulp Fiction, 1 on Drive: a line it removes with its shot,
    a word on a wall). From 2026-12-27 such a tag was a black screen with the sound off for
    its whole stretch (segmap.ONSCREEN): on Drive, fourteen seconds of two men talking in a
    garage, black and silent, for one word that was pinned and muted on its own anyway. What
    VidAngel takes there no longer decides anything for a word heading: the tag is a word
    (slotfit.word_tags has always had it), muted where it is said."""
    if not isinstance(tag, dict) or not vidangel.picture(tag):
        return None
    cat = tag.get("mapped_to")
    return cat if cat in VISUAL_CATS else None


def sound_category(tag):
    """PURE. The scene heading's category for a tag under it that takes ONLY the sound, else
    None. (A word heading's sound tag is a word: slotfit pins it, this does not see it.)"""
    if not isinstance(tag, dict) or vidangel.picture(tag):
        return None
    cat = tag.get("mapped_to")
    return cat if cat in VISUAL_CATS else None

# Slack beyond the slot on each side of a marked scene, seconds. It is NOT what covers a wrong
# offset: the fit says how far out its offset could be and slotfit.slot_window covers a scene at
# both ends of that (live-caught 2026-12-27 on Drive: two machines fitted offsets 1.1 s apart,
# more than twice this pad).
PAD_S = slotfit.TOL_S
# A film too clean to check (fewer than slotfit.MIN_TAGS spoken-word tags) is used unconfirmed:
# its scenes are placed with this much slack instead, because an unchecked offset has measured
# anywhere from -1 s to +10 s, and the cards say so.
UNVERIFIED_PAD_S = 15.0

# Hearing an unheard slot again: at most this many (each is one short whisper run).
REHEAR_MAX = 400
# A re-heard word is only trusted with a word's own timing (subtitles.ANCHOR_MAX_CS's rule).
REHEAR_WORD_MAX_CS = 250
# Heard with this much either side of the slot, so whisper has the line the word was said in.
REHEAR_CONTEXT_CS = 400


def title_year_from_path(path):
    """PURE. (title, year) from a Radarr-style path component — "/Movies/Drive (2011)/Drive (2011)
    {edition-Theatrical} [...].mkv". The pipeline stores no title or year anywhere (worklist items
    are {remote_path, tier} only), so the path IS the metadata source. Folder components are tried
    before the filename because the folder is the clean name; (None, None) when nothing matches.
    Never raises — a weird filename is a scan-only film, not a crash."""
    parts = [p for p in re.split(r"[/\\]+", str(path or "")) if p]
    if not parts:
        return None, None
    # Parents first, filename last: the folder is the Radarr-clean "Title (Year)"; the filename
    # may carry edition/quality noise the regex would otherwise cut into.
    for comp in parts[1:-1] + parts[-1:]:
        m = re.search(r"^(.+?)\s*\((\d{4})\)", comp)
        if m and m.group(1).strip():
            return vidangel.spelled(m.group(1).strip()), int(m.group(2))
    return None, None


def va_by_cat(tags):
    """PURE. {cat: [(start_s, end_s)]} for mapped tags. "unmapped" leaves are dropped: the
    anonymous-tree gap has no LocalAngel category to anchor or seed (V0 measured it on Drive:
    leaves 13 and 26)."""
    out = {}
    for t in tags or []:
        if not isinstance(t, dict):
            continue
        cat = t.get("mapped_to")
        if not cat or cat == vidangel.UNMAPPED:
            continue
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            continue
        out.setdefault(cat, []).append((min(a, b), max(a, b)))
    return out


def local_by_cat(moments, rate):
    """PURE. Local raw moments (frames) -> {cat: [(start_s, end_s)]} seconds. fit_alignment is
    domain-agnostic on purpose; this is the timing.py conversion its docstring asks callers to do."""
    out = {}
    for m in moments or []:
        if not isinstance(m, dict):
            continue
        try:
            s = timing.frames_to_seconds(m["start_frame"], rate)
            e = timing.frames_to_seconds(m["end_frame"], rate)
        except (KeyError, TypeError, ValueError):
            continue
        if s is None or e is None:
            continue
        out.setdefault(m.get("category") or "", []).append((min(s, e), max(s, e)))
    return out


def residual_frames(sampled, windows):
    """PURE. The frames the local AI looks at to verify VidAngel's cuts actually removed the nudity
    (2026-12-26, Saw): for every window, the nearest sampled frame OUTSIDE each edge (just before
    the window's start, just after its end) and the nearest sampled frame INSIDE each edge.

    `sampled` is the frames-mod shape — a list of (source_frame, path) tuples, sorted by frame;
    `windows` the (lo, hi) tuples a scoped detect run was asked for. A row per edge that has a
    frame on BOTH sides — {"window": [lo, hi], "edge": "start"|"end", "side": "inside"|"outside",
    "frame": source_frame, "path": path} — so a window that falls entirely inside one sampled
    gap on a side simply contributes no rows for that edge rather than a row with a missing file.
    One linear pass: sampled is sorted, windows are sorted and disjoint (nudity_windows merges
    them), so the walk never re-scans. TOTAL: garbage sampled entries, garbage windows and
    (None, None) in, [] out, never raises — the caller records this and shows it; a broken
    verification list degrades the review, it must not fail the scan."""
    out = []
    try:
        pts = [(int(f), p) for f, p in (sampled or [])]
        wins = sorted((int(lo), int(hi)) for lo, hi in (windows or []))
    except (TypeError, ValueError, IndexError):
        return out
    pts = sorted((f, p) for f, p in pts if p is not None)
    if not pts or not wins:
        return out

    def _row(lo, hi, edge, side, pick):
        if pick is None:
            return
        out.append({"window": [lo, hi], "edge": edge, "side": side,
                    "frame": pick[0], "path": pick[1]})

    for (lo, hi) in wins:
        outside_start = inside_start = inside_end = outside_end = None
        for (f, p) in pts:
            if f < lo:
                outside_start = (f, p)
            elif f <= hi:
                if inside_start is None:
                    inside_start = (f, p)
                inside_end = (f, p)
            else:
                if outside_end is None:
                    outside_end = (f, p)
                    break
        _row(lo, hi, "start", "outside", outside_start)
        _row(lo, hi, "start", "inside", inside_start)
        _row(lo, hi, "end", "inside", inside_end)
        _row(lo, hi, "end", "outside", outside_end)
    return out


# The runtime check (2026-12-26, a director's cut): a file much longer or shorter than VidAngel's copy is
# probably another cut. It only says so beside the version check, which goes by the words heard
# (slotfit.fit) and is what refuses a file. The 2% boundary is score_work's.
RUNTIME_DRIFT_PCT = 2.0


def runtime_warning(local_runtime, vidangel_runtime):
    """PURE. A one-line warning when the local file and the VidAngel copy they are fitted together
    differ by more than RUNTIME_DRIFT_PCT, else None — and None also when either runtime is
    missing or non-positive (a show's work.runtime is 0; the episode chain supplies the real one
    before this runs), so the check is a movie-cut check by construction. TOTAL: garbage in, None
    out, never raises (attach() is total and this runs inside it)."""
    try:
        lr = float(local_runtime)
        vr = float(vidangel_runtime)
    except (TypeError, ValueError):
        return None
    if lr <= 0 or vr <= 0:
        return None
    pct = abs(lr - vr) / vr * 100.0
    if pct <= RUNTIME_DRIFT_PCT:
        return None
    side = "longer" if lr > vr else "shorter"
    return ("local file is %.0f%% %s than the copy the filters were made for (%.0f min vs %.0f min) — "
            "possibly a different cut (theatrical against director's cut)"
            % (pct, side, lr / 60.0, vr / 60.0))


# A FILE WITH TWO EPISODES IN IT GOT THE FIRST ONE'S FILTERS, and the second would have been shipped
# with nothing taken out: every word of the first finds its place, so the version check is content
# (found 2026-12-28; 175 files of Adam's, Mad Men and Lost among them). VidAngel has a list an episode.
SEVERAL_EPISODES = ("this file holds more than one episode and the filters are for the first one "
                    "only, so the rest would go through unfiltered")


# ---- the join ----------------------------------------------------------------------------------------
def fetch_timeline(source, local_runtime, fetch=None, cache_dir=None, refresh=False,
                   fetch_episode=None):
    """NOT pure (network), total. (timeline or None, info). TV paths (series.parse_path answers)
    route to the EPISODE chain; movie paths to the work chain — Visionary's split: the path
    decides which API a file is fetched from. `fetch`/`fetch_episode`/`cache_dir`/`refresh` are
    the test seam. A film with no resolvable title, no match, or a dead API gets matched:False
    and a reason: scan-only, never a failed film."""
    tv = series.parse_path(source or "")
    if tv and tv.get("show"):
        title, year = tv["show"], tv["year"]
    else:
        title, year = title_year_from_path(source or "")
    info = {"matched": False, "title": title, "year": year, "reason": None,
            "tags": 0, "unmapped_tags": 0, "seeded": 0}
    if tv and tv.get("show"):
        info["show"] = tv["show"]
        info["season"] = tv["season"]
        info["episode"] = tv["ep"]
    if not title:
        info["reason"] = "no title/year in source path"
        return None, info
    kw = {"refresh": refresh}
    if cache_dir:
        kw["cache_dir"] = cache_dir
    try:
        if tv and tv.get("show"):
            if tv["ep"] is None:
                # "Season 3/one.mkv": the season is known but the episode number is not, and
                # the episode chain cannot pick a timeline without one.
                info["reason"] = "season known but episode number missing"
                return None, info
            get_ep = fetch_episode or vidangel.timeline_for_episode
            timeline, why = get_ep(title, year, tv["season"], tv["ep"], said=series.title_in(os.path.basename(source)), **kw)
        else:
            get = fetch or vidangel.timeline_for
            timeline, why = get(title, year, local_runtime, **kw)
    except Exception as exc:  # the vidangel chain is total, but a seam or wrapper may not be
        info["reason"] = "vidangel fetch failed: %s" % exc
        return None, info
    if not isinstance(timeline, dict):
        info["reason"] = why or "no timeline"
        return None, info
    if tv and tv.get("several") and not vidangel.is_double(
            timeline.get("episode_runtime"), timeline.get("usual_runtime")):
        info["reason"] = info["refused"] = SEVERAL_EPISODES
        return None, info
    return timeline, info


def _length_of(timeline):
    """VidAngel's running time of a list's recording, in seconds, as it says it."""
    return ((timeline.get("work") or {}).get("runtime")
            or timeline.get("episode_runtime")
            or (timeline.get("preview") or {}).get("runtime"))


def few_marks(f, tags, events, words, local_runtime, va_runtime):
    """PURE. The fit `f` of a list with too few words to prove anything, confirmed where they are in place at one
    offset (slotfit.few) AND the file is as long as VidAngel's copy, which is what tells another cut of the
    same film. Any other fit as it is."""
    if f["verdict"] != "unverified":
        return f
    try:
        local, theirs = float(local_runtime), float(va_runtime)
    except (TypeError, ValueError):
        return f
    got = slotfit.few(tags, events, words) if local > 0 and theirs > 0 else None
    if not got:
        return f
    lengths = "%.0f min, the filters' copy %.0f min" % (local / 60.0, theirs / 60.0)
    if runtime_warning(local, theirs):
        return dict(f, reasons=["%s, and it is not as long as the copy the filters were made for (%s)" % (f["reasons"][0], lengths)]
                    + f["reasons"][1:])
    every = "all %d" % got["marks"] if got["placed"] == got["marks"] else "%d of the %d" % (got["placed"], got["marks"])
    lo, hi = got["offset_lo"], got["offset_hi"]
    return dict(f, verdict="fits", scale=1.0, offset=round((lo + hi) / 2.0, 3), offset_lo=round(lo, 3),
                offset_hi=round(hi, 3), exact=0, matched=got["placed"], few=True,
                confidence=round(max(0.0, got["placed"] - f["chance"]) / f["typed"], 3),
                reasons=["confirmed by few words and the length: %s words marked by name in this title are in "
                         "place at one offset, and the file is as long as the copy the filters were made for (%s)" % (every, lengths)])


def best_list(timeline, events, others, keep=(), words=None, runtime=None):
    """PURE. (timeline, fit, tried): the list of the title that is this file's. A title has a list a
    recording, and the one VidAngel answers with is only the first of them. Another is taken only
    when it FITS, and only when the first does not or finds fewer of its words in this file. And only
    when it has every single entry he switched (`keep`): one it lacks would be left in unasked.
    `runtime`: the file's length in seconds, for a list of few words (few_marks)."""
    def fit(t):
        tags = [x for x in (t.get("tags") or []) if isinstance(x, dict)]
        return few_marks(slotfit.fit(tags, events, words), tags, events, words, runtime, _length_of(t))
    rows = [(timeline, fit(timeline))]
    keep = {str(k) for k in keep or ()}
    for t in others:
        f = fit(t)
        rows.append((t, f if keep <= {str(x.get("tag_id")) for x in t.get("tags") or []}
                     else dict(f, verdict="lacks an entry he switched")))
    best = max([rows[0]] + [r for r in rows[1:] if slotfit.usable(r[1])],
               key=lambda r: (slotfit.usable(r[1]), r[1]["matched"]))
    return best[0], best[1], [{"tag_set_id": t.get("tag_set_id"), "verdict": f["verdict"],
                               "matched": f["matched"], "typed": f["typed"]} for t, f in rows]


def open_join(sm, source, events, fetch=None, cache_dir=None, refresh=False, fetch_episode=None,
              checkable=True, others=None, keep=(), words=None):
    """NOT pure (network), total. Fetch the film's VidAngel timeline and check it against the
    words heard locally (`events`: slotfit.word_events of the transcript; `words`: all of it, for the
    marks of words no list has). Stores the whole
    picture on sm["vidangel"] for the review card and returns the JOIN — a dict every later step
    reads: {tags, fit, events, info} — or None when there is no timeline to join.

    `checkable=False` says the local side had NOTHING to check with (no audio track, a failed
    transcription): a fit that would reject the file is then recorded as `unverified` instead.
    "Nothing lined up" is only evidence of a wrong version when there was something to line up.

    Every list the title has is tried (best_list, which has `keep`). `others(timeline)` answers them;
    with a `fetch` of the caller's own there are none unless it says so."""
    media = (sm or {}).get("media") or {}
    local_runtime = media.get("duration_s")
    timeline, info = fetch_timeline(source, local_runtime, fetch=fetch, cache_dir=cache_dir,
                                    refresh=refresh, fetch_episode=fetch_episode)
    if timeline is None:
        if isinstance(sm, dict):
            sm["vidangel"] = info
        return None
    events = [e for e in (events or []) if isinstance(e, dict) and "start" in e and "base" in e]
    if others is None and not (fetch or fetch_episode):
        def others(t):
            return vidangel.other_lists(t, **({"cache_dir": cache_dir} if cache_dir else {}))
    timeline, f, tried = best_list(timeline, events, others(timeline) if others and checkable else [],
                                   keep, words, local_runtime if checkable else None)
    tags = [t for t in (timeline.get("tags") or []) if isinstance(t, dict)]
    if not checkable and slotfit.rejects(f):
        f = dict(f, verdict="unverified", scale=1.0, offset=0.0, confidence=0.0, sections=[],
                 reasons=["there is no transcript of this file to check the filters' timestamps "
                          "against"])
    va_runtime = _length_of(timeline)
    try:
        lr = float(local_runtime or 0.0)
    except (TypeError, ValueError):
        lr = 0.0
    info.update({
        "matched": True,
        "work_id": timeline.get("work_id"),
        "tag_set_id": timeline.get("tag_set_id"),
        "lists": tried,
        # The film's own rating: what decides whether its violence keeps its sound behind a
        # black screen (dialogue.mild_violence).
        "rating": vidangel.rating_of(timeline.get("work")),
        "match_score": timeline.get("match_score"),
        "match_reason": timeline.get("match_reason"),
        # THE VERSION CHECK (2026-12-27). 'fits' | 'different_cut' | 'no_match' | 'unverified'.
        "verdict": f["verdict"],
        "scale": f["scale"],
        "offset": f["offset"],
        # How far out the offset could be (slotfit._refine): every scene is covered across it.
        "offset_lo": f.get("offset_lo", f["offset"]),
        "offset_hi": f.get("offset_hi", f["offset"]),
        "exact": f.get("exact", 0),
        "typed": f["typed"],
        "n_anchors": f["matched"],
        "chance": f["chance"],
        "confidence": f["confidence"],
        "reasons": list(f["reasons"]),
        "sections": f["sections"],
        "runtime_warning": runtime_warning(local_runtime, va_runtime),
        # Kept for readers of the old record: no spread statistic exists any more, and the only
        # stretch that is not trusted is the whole of a film that could not be checked.
        "mad": None,
        "unreliable": [0.0, lr] if f["verdict"] != "fits" else [],
        "zones": [[0.0, lr]] if f["verdict"] != "fits" else [],
        "per_category": {},
        "tags": len(tags),
        "unmapped_tags": sum(1 for t in tags if t.get("mapped_to") == vidangel.UNMAPPED),
        "seeded": 0,
    })
    join = {"tags": tags, "fit": f, "events": events, "info": info}
    info["timeline"] = timeline_rows(join, local_runtime)
    if isinstance(sm, dict):
        sm["vidangel"] = info
    return join


def rejection(join):
    """PURE. The sentence a scan fails with when the timeline exists and does not fit this file,
    else None. Plain words: it is what Adam reads on the failed film."""
    if not join or not slotfit.rejects(join.get("fit")):
        return None
    info = join.get("info") or {}
    reasons = (join.get("fit") or {}).get("reasons") or ["it does not line up with this file"]
    return ("Wrong version for the filters: %s. LocalAngel needs the same cut they were made for "
            "(%s, usually the theatrical release) so they land on the right scenes."
            % (reasons[0][0].upper() + reasons[0][1:],
               "%s (%s)" % (info.get("title") or "this title", info.get("year") or "?")))


def lean(join):
    """PURE. May the picture steps be narrowed to VidAngel's marked scenes? Only on a CONFIRMED
    fit: an unchecked or missing timeline keeps every local detector as the safety net."""
    return bool(join) and slotfit.usable(join.get("fit"))


def _placing(join):
    """(fit to map through, pad seconds). A confirmed fit maps exactly; an unconfirmed one maps
    at its best guess with wide slack."""
    f = (join or {}).get("fit") or {}
    if slotfit.usable(f):
        return f, PAD_S
    return {"scale": 1.0, "offset": float(f.get("offset") or 0.0)}, UNVERIFIED_PAD_S


def visual_spans(join, local_runtime, cats=PICTURE_CATS):
    """PURE. Where VidAngel takes the PICTURE, on the LOCAL clock, merged per category AND
    per VidAngel heading ("Sex" and "Nudity & Immodesty" stay two scenes even where they overlap:
    they are two separate choices in the plan made before the scan, and a scene that mixed them
    could not follow both):
    [{category, lo, hi, tags: [tag, ...]}] sorted by start. Each tag covers its whole slot range
    (slotfit.slot_window) because its start may be anywhere in its first slot and its end
    anywhere in its last — the safe cut is the wide one. [] when nothing can be placed (no join,
    a rejected fit, no runtime).

    Which tags: the ones VidAngel types "audiovisual" under a SCENE heading (scene_category) —
    so a scene heading's sound-only tag is not here (sound_spans has it), and no tag under a
    word heading ever is."""
    return _marked_spans(join, local_runtime, lambda t: scene_category(t), cats)


def sound_spans(join, local_runtime, cats=VISUAL_CATS):
    """PURE. Where VidAngel takes only the SOUND under a scene heading, in visual_spans' shape
    and merged the same way (per category and per heading)."""
    return _marked_spans(join, local_runtime, lambda t: sound_category(t), cats)


def _marked_spans(join, local_runtime, pick, cats):
    if not join or slotfit.rejects(join.get("fit")):
        return []
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        return []
    if lr <= 0:
        return []
    f, pad = _placing(join)
    per = {}
    for t in join.get("tags") or []:
        cat = pick(t)
        if cat is None or cat not in cats:
            continue
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            continue
        if b < a:
            a, b = b, a
        lo, hi = slotfit.slot_window(f, a, b, pad)
        lo, hi = max(0.0, lo), min(lr, hi)
        if hi <= lo:
            continue
        # A gesture filed under a scene heading is its own black screen (vidangel.gesture):
        # merged into a scene it touches it would take the scene's caption and the scene's
        # mute, and its own switch on the film's page would switch nothing.
        # So is sexual content that is no scene (leaf 36). Three things under one heading
        # are three black screens (vidangel.apart).
        per.setdefault((cat, str(t.get("root") or "").strip(), vidangel.apart(t)),
                       []).append((lo, hi, t))
    out = []
    for (cat, _root, _apart), rows in per.items():
        rows.sort(key=lambda r: (r[0], r[1]))
        cur = None
        for lo, hi, t in rows:
            if cur is not None and lo <= cur["hi"]:
                cur["hi"] = max(cur["hi"], hi)
                cur["tags"].append(t)
            else:
                cur = {"category": cat, "lo": lo, "hi": hi, "tags": [t]}
                out.append(cur)
    out.sort(key=lambda s: (s["lo"], s["hi"]))
    return out


def frame_windows(spans, rate, total_frames=None, margin_s=0.0, snap=1):
    """PURE. Seconds spans [{lo, hi}] or [(lo, hi)] -> sorted, merged, inclusive source-frame
    windows [(first, last)], each widened by `margin_s` and snapped OUTWARD to multiples of `snap`
    (the sampling stride, so a window's edges are frames that exist on disk). [] on a garbage
    rate."""
    wins = []
    for sp in spans or []:
        try:
            lo, hi = (sp["lo"], sp["hi"]) if isinstance(sp, dict) else (sp[0], sp[1])
            fa = timing.seconds_to_frames(max(0.0, float(lo) - margin_s), rate)
            fb = timing.seconds_to_frames(float(hi) + margin_s, rate)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if fa is None or fb is None:
            continue
        fa, fb = int(fa), int(fb)
        if snap and snap > 1:
            fa = (fa // snap) * snap
            fb = -((-fb) // snap) * snap
        if total_frames:
            fb = min(fb, int(total_frames) - 1)
        if fb < fa:
            continue
        wins.append((fa, fb))
    wins.sort()
    merged = []
    for lo, hi in wins:
        if merged and lo <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


def _root_label(tags, fallback):
    """The VidAngel root the tags sit under ("Graphic Violence"), most common first. The free
    timeline carries root titles only — a leaf's own title is not in it."""
    seen = {}
    for t in tags:
        r = (t.get("root") or "").strip()
        if r:
            seen[r] = seen.get(r, 0) + 1
    return max(seen.items(), key=lambda kv: kv[1])[0] if seen else fallback


def _described(tags):
    """PURE. What VidAngel's people wrote of these tags (vidangel.extract_tags), in film order,
    each sentence once. [] when nothing was written, or could not be fetched."""
    out = []
    for t in tags:
        said = t.get("description")
        if said and said not in out:
            out.append(said)
    return out


def visual_seeds(join, rate, local_runtime):
    """PURE. One raw-shape CUT card per marked scene (visual_spans). Raw shape — no id, no
    assets — so pass1's loop shapes and photographs them exactly like detector moments."""
    confirmed = lean(join)
    conf = float(((join or {}).get("fit") or {}).get("confidence") or 0.0)
    out = []
    for sp in visual_spans(join, local_runtime):
        fa = timing.seconds_to_frames(sp["lo"], rate)
        fb = timing.seconds_to_frames(sp["hi"], rate)
        if fa is None or fb is None:
            continue
        fa, fb = int(fa), int(fb)
        if fb <= fa:
            fb = fa + 1
        heading = _root_label(sp["tags"], sp["category"])
        # WHAT IT IS CALLED is the heading, unless the tags are a gesture filed under it
        # (live-caught 2026-12-27 on Drive: a raised middle finger in a restaurant was "a sex
        # scene"). The label is what the caption, the summary's question and the sound rule
        # read; the heading stays on the record beside the tags.
        # The same for sexual content that is no scene (MEASURED 2026-12-28 on Pulp Fiction:
        # "A sex scene", muted, over two men talking in a bar).
        own = set(vidangel.apart(t) for t in sp["tags"])
        own = own.pop() if len(own) == 1 else None
        if own == vidangel.UNNAMED_LABEL:
            # Marked under a category the free list never names: there is no heading, and
            # the bucket's name ("violence") is not one.
            heading = None
        label = own or heading
        ids = [t.get("tag_id") for t in sp["tags"]]
        out.append({
            "category": sp["category"],
            "label": label,
            "start_frame": fa,
            "end_frame": fb,
            "shot_id": None,
            "severity": 1,
            "confidence": conf,
            "bucket": "review",
            "sources": ["vidangel"],
            "coarse_boxes": [],
            "suggested_decision": SUGGESTED.get(sp["category"], "review"),
            "vidangel": {"tags": ids, "confirmed": confirmed, "heading": heading,
                         "descriptions": _described(sp["tags"])},
            "note": ("Marked: %s (%d tag%s)%s"
                     % (heading if not own else own.lower() if heading is None
                        else "%s, %s" % (heading, own.lower()),
                        len(ids), "" if len(ids) == 1 else "s",
                        "" if confirmed else " — placement NOT confirmed against this file; "
                                             "check the edges")),
        })
    return out


def sound_seeds(join, rate, local_runtime):
    """PURE. One raw MUTE-lane moment per stretch where VidAngel takes only the sound under a
    scene heading (sound_spans): Pulp Fiction has three under Sex. Until 2026-12-27 they were
    black screens like the rest of their heading, and a black screen keeps its sound while
    somebody speaks — so the one thing the tag asks to lose could stay, behind a picture nobody
    asked to hide.

    The moment is in the `language` lane because that is the lane that mutes; `sound_only` tells
    the renderer to take every speaker for it (pass2.full_mute_moments), not the dialogue
    speaker a spoken word takes. Raw shape, like visual_seeds."""
    confirmed = lean(join)
    conf = float(((join or {}).get("fit") or {}).get("confidence") or 0.0)
    out = []
    for sp in sound_spans(join, local_runtime):
        fa = timing.seconds_to_frames(sp["lo"], rate)
        fb = timing.seconds_to_frames(sp["hi"], rate)
        if fa is None or fb is None:
            continue
        fa, fb = int(fa), int(fb)
        if fb <= fa:
            fb = fa + 1
        label = _root_label(sp["tags"], sp["category"])
        ids = [t.get("tag_id") for t in sp["tags"]]
        out.append({
            "category": "language",
            "label": label,
            "start_frame": fa,
            "end_frame": fb,
            "shot_id": None,
            "severity": 1,
            "confidence": conf,
            "bucket": "review",
            "sources": ["vidangel"],
            "coarse_boxes": [],
            "suggested_decision": "mute",
            "text": "",
            "frames": [],
            "vidangel": {"tags": ids, "confirmed": confirmed, "slot": True, "sound_only": True,
                         "descriptions": _described(sp["tags"])},
            "note": ("Only the sound is taken here: %s (%d tag%s). Every speaker is muted "
                     "for the stretch the timestamp can mean, and the picture stays."
                     % (label, len(ids), "" if len(ids) == 1 else "s")),
        })
    return out


def absorb_detections(seeds, local, slack_frames=0):
    """Mutates `seeds`; returns the local moments that stay cards of their own.

    VidAngel owns WHERE the nudity is; the detector knows WHAT is on screen. So a local nudity
    moment inside a marked scene gives that scene its boxes, frames, bodies and faces — what a
    mask needs — and stops being a second card for the same scene. (The first join DROPPED them:
    1,449 detections on Pulp Fiction, 41 moments, none kept, every seed boxless.) A moment that
    reaches outside every marked scene stays: it is the detector saying VidAngel missed
    something, and it still lends its boxes to a scene it overlaps."""
    spans = sorted(((int(s["start_frame"]), int(s["end_frame"]), s) for s in seeds or []
                    if isinstance(s, dict) and s.get("category") == "nudity"),
                   key=lambda r: (r[0], r[1]))
    kept = []
    for m in local or []:
        if not isinstance(m, dict) or m.get("category") != "nudity" or not spans:
            kept.append(m)
            continue
        try:
            a, b = int(m["start_frame"]), int(m["end_frame"])
        except (KeyError, TypeError, ValueError):
            kept.append(m)
            continue
        hosts = [s for lo, hi, s in spans if lo <= b and a <= hi]
        if not hosts:
            kept.append(m)
            continue
        for s in hosts:
            for key in ("coarse_boxes", "frames", "observations", "bodies", "faces"):
                got = m.get(key)
                if isinstance(got, list) and got:
                    s[key] = list(s.get(key) or []) + list(got)
            if "detector" not in s["sources"]:
                s["sources"] = list(s["sources"]) + ["detector"]
            if m.get("character") and not s.get("character"):
                s["character"] = m["character"]
            s["severity"] = max(int(s.get("severity") or 1), int(m.get("severity") or 1))
        inside = any(lo - slack_frames <= a and b <= hi + slack_frames for lo, hi, _s in spans)
        if not inside:
            # Marked, so a film whose decisions were made up front (plan.decide) can tell "the
            # edge of a scene VidAngel already cuts" from "a detection nobody chose anything for".
            m["vidangel"] = {"tags": [], "edge": True, "confirmed": False}
            kept.append(m)
    for _lo, _hi, s in spans:
        if s.get("frames"):
            s["frames"] = sorted({int(x) for x in s["frames"]})
    return kept


# ---- language: tag by tag ----------------------------------------------------------------------------
def _would_mute(kinds, lx, tier):
    """Does this tier mute ANY of the words a tag can mean (`kinds`: base words of the lexicon or of
    slotfit.SPELLED)? None (an unknown leaf) is treated as yes: a word VidAngel marked and nobody can
    name is not one to wave through."""
    if kinds is None:
        return True
    import lexicon
    floors = lexicon.TIERS.get(tier) or lexicon.TIERS["PG"]
    for base in kinds:
        hit = lx.index.get(base) or slotfit.SPELLED.get(base)
        if not hit:
            continue
        floor = floors.get(hit[0])
        if floor is not None and hit[1] >= floor:
            return True
    return False


def _kind_shape(kinds, lx):
    """(label, severity, text) a card for an unheard tag opens with."""
    best = None
    for base in sorted(kinds or []):
        hit = lx.index.get(base)
        if hit and (best is None or hit[1] > best[1]):
            best = hit
    if best is None:
        return "language", 3, ""
    return best[0], int(best[1]), " / ".join(sorted(kinds))


def unheard_rows(join, lx, tier):
    """PURE. The assignment (slotfit.assign) plus the rows that found no word AND whose word this
    tier would mute — the only ones worth hearing again or carding. (rows, unheard_indices)."""
    if not lean(join):
        return [], []
    rows = slotfit.assign(join["tags"], join["events"], join["fit"])
    # Every word tag, the ones VidAngel takes the picture for included: until 2026-12-28 those
    # were black screens with the sound off and were left out here ("the same silence twice").
    # They are words now (scene_category), so one nobody heard is listened for again and, if
    # it stays unheard, muted as a stretch like any other marked word.
    return rows, [i for i, r in enumerate(rows) if not r["events"] and _would_mute(_means(r, lx), lx, tier)]


def misread(bases, family, lx):
    """PURE. Is a tag of the slurs read as words that are none ("n*pp*" as a body word)? Then its description
    was not understood and says nothing of how strong the word is."""
    if "slur" not in (family or ()):
        return False
    return not any((lx.index.get(b) or slotfit.SPELLED.get(b) or ("",))[0] == "slur" for b in bases or ())


def _means(row, lx):
    """PURE. The base words a tag can mean, for _would_mute, or None: its own, or for a word on no list
    the ones its description spells (slotfit.spelled), unless they are misread."""
    if row["kinds"] is not None or not row.get("written"):
        return row["kinds"]
    bases, whole = slotfit.spelled(row["written"])
    return bases if whole and not misread(bases, row.get("family"), lx) else None


def _unlisted(row):
    """PURE. (category, severity) of a marked word that is on no list."""
    return (row.get("family") or ("profanity",))[0], _kind_shape((), None)[1]


def _read(row, cues, words):
    """PURE. The word a tag's description spells, where the subtitles have it and the transcript does
    not ("greasy yellow hands", written down as "greasy other hands"): [word dicts] muted wherever
    in its line they can be (subtitles.cross_reference, asked for this one word)."""
    import lexicon
    import subtitles
    if len(row.get("written") or ()) != 1:
        return []
    lo, hi = (x * 100.0 for x in row["window"])
    near, forms = [], set()
    for c in cues or []:
        if isinstance(c, dict) and float(c["start_cs"]) < hi and float(c["end_cs"]) > lo:
            said = subtitles.clean(str(c.get("text") or "")).split()
            got = [lexicon.normalize(said[a]) for a, _b in slotfit.marked_phrases(
                said, row.get("family"), row["written"])]
            if got:
                near.append(c)
                forms.update(got)
    if not near:
        return []
    cat, sev = _unlisted(row)
    one = lexicon.Lexicon([(f, cat, sev, []) for f in sorted(forms)])
    xref = subtitles.cross_reference(words or [], near, one, lexicon, "G")
    return [dict(r[1], category=cat, severity=sev, base=None)
            for r in subtitles.flagged_with_sources(words or [], xref, one, "G")
            if r[0] is None and lo <= float(r[1]["start_cs"]) <= hi]


def named(rows, unheard, words, cues=None):
    """PURE. {row index: [word dicts]} for the unnamed tags whose word stands in the transcript and
    on no list, in rehear()'s shape: the word the tag's description spells (slotfit.meaning: "Jew",
    "y*ll*w"), or without one a word of its heading's (slotfit.ONLY_WHERE_MARKED: "slopes", "jerk
    off"). One word a tag, in the order they are said, never one answering for two; a slot with more
    of them than tags mutes every one (the extra ones ride with the last tag). A word that is only
    READ there (`cues`) answers as well (_read). A tag left over stays unfound, and an unfound tag
    keeps its whole slot."""
    by_slot = {}
    for i in unheard or []:
        r = rows[i]
        if r["kinds"] is None and not r.get("remark") \
                and (r.get("written") or (r.get("family") and not r.get("stretch"))):
            by_slot.setdefault(r["window"], []).append(i)
    said = [w for w in words or [] if isinstance(w, dict)]
    out = {}
    for (lo, hi), idxs in sorted(by_slot.items()):
        near = [w for w in said if lo * 100.0 - 300 <= float(w["start_cs"]) <= hi * 100.0 + 300]
        texts, used, last = [w.get("text") for w in near], set(), {}

        def free(row):
            for a, b in slotfit.marked_phrases(texts, row.get("family"), row.get("written")):
                w = _spoken(near[a:b + 1])
                if w is not None and a not in used and lo * 100.0 <= float(w["start_cs"]) <= hi * 100.0:
                    used.add(a)
                    cat, sev = _unlisted(row)
                    yield dict(w, category=cat, severity=sev, base=None)
        # A tag that spells its word first, then the one whose family is the narrowest: the others
        # may take what is left.
        for i in sorted(idxs, key=lambda i: (rows[i].get("written") is None,
                                             len(rows[i].get("family") or ()), i)):
            w = next(free(rows[i]), None)
            if w is not None:
                out[i] = [w]
                last[rows[i].get("written")] = i
        for i in idxs:
            rides = last.get(rows[i].get("written"))
            if rides is not None:
                out[rides] += list(free(rows[i]))
        # The first tag of a word takes every one that was read. A second tag of it stays unfound here,
        # so the slot is heard again before the same words answer it too (join_language).
        for i in {rows[i]["written"]: i for i in reversed(idxs)
                  if i not in out and rows[i].get("written")}.values():
            got = _read(rows[i], cues, words)
            if got:
                out[i] = got
    return out


def remarks(rows, unheard, cues, words, lx):
    """PURE. {row index: remark.find's answer} for the tags that mark what is SAID ("Somebody talks
    about sex.") and whose sentence can be told. The others keep their whole slot."""
    import remark
    out = {}
    for i in unheard or []:
        if rows[i].get("remark"):
            got = remark.find(rows[i], cues, words, lx)
            if got is not None:
                out[i] = got
    return out


def _spoken(said):
    """PURE. One word dict for the words `said`, or None when its timing is no word's (the start of
    one that long would be cut off, asr.mute_span_cs)."""
    first, last = said[0], said[-1]
    if first is not last:
        exact = all(w.get("placed") for w in said)
        first = dict(first, text=" ".join(str(w.get("text")) for w in said),
                     end_cs=last["end_cs"], mark_cs=last.get("mark_cs"))
        if not exact:
            first.pop("placed", None)
    long = float(first["end_cs"]) - float(first["start_cs"]) > REHEAR_WORD_MAX_CS
    return None if long else first


def rehear(rows, unheard, lx, hear, known=None, on_progress=None, abort=None, limit=REHEAR_MAX,
           words=None, cues=None, listened=None):
    """Hear each unheard slot again, with REHEAR_CONTEXT_CS either side of it.
    `hear(lo_cs, hi_cs, n)` -> [word dicts] or None (the test seam for asr.transcribe_window). A
    word of the tag's own kind, with a word's timing, that STARTS IN THE SLOT and is not a word
    already known at that instant, PINS the tag: the context is there to be understood, not to be
    searched. One hearing per distinct slot, shared by every tag in it. Returns {row index: word
    dict, or a list of them}; rows that still found nothing are simply absent. What the film's
    `words` and `cues` already answer (named) is not listened for, nor is a remark: no one word is
    it. `listened` (a set) gets the window of every slot that really was heard."""
    out = named(rows, unheard, words, cues)
    by_win = {}
    for i in unheard:
        if i not in out and not rows[i].get("remark"):
            by_win.setdefault(rows[i]["window"], []).append(i)
    items = sorted(by_win.items())[:limit]
    known = sorted([float(e["start"]) for e in (known or [])]
                   + [float(w["start_cs"]) / 100.0 for ws in out.values() for w in ws])
    for n, ((lo, hi), idxs) in enumerate(items):
        if abort is not None and abort.is_set():
            break
        lo_cs, hi_cs = max(0.0, lo * 100.0), hi * 100.0
        try:
            got = hear(max(0.0, lo_cs - REHEAR_CONTEXT_CS), hi_cs + REHEAR_CONTEXT_CS, n)
        except Exception:  # noqa: BLE001 — one bad window must not cost the rest
            got = None
        if got is not None and listened is not None:
            listened.add((lo, hi))
        if on_progress:
            on_progress(n + 1, len(items))
        used = set()
        for i in idxs:
            marked = {a for a, b in slotfit.marked_phrases(
                [w.get("text") if isinstance(w, dict) else None for w in got or []],
                rows[i].get("family"), rows[i].get("written")) if a == b} \
                if rows[i]["kinds"] is None and (rows[i].get("written") or not rows[i].get("stretch")) else ()
            for k, w in enumerate(got or []):
                if k in used or not isinstance(w, dict):
                    continue
                try:
                    hit = lx.match(w.get("text"))
                    a, b = float(w["start_cs"]), float(w["end_cs"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not hit and k in marked:
                    hit = _unlisted(rows[i]) + (None,)
                elif not hit or not slotfit.answers(rows[i], {"base": hit[2], "category": hit[0],
                                                              "text": w.get("text")}):
                    continue
                if b - a > REHEAR_WORD_MAX_CS or a < lo_cs or a > hi_cs:
                    continue
                j = bisect.bisect_left(known, a / 100.0 - 0.4)
                if j < len(known) and known[j] <= a / 100.0 + 0.4:
                    continue            # the word the full transcript already had, heard twice
                used.add(k)
                out[i] = dict(w, category=hit[0], severity=int(hit[1]), base=hit[2])
                break
    return out


# "Goddamn" heard as "damn": VidAngel files its "God" under this leaf, said this long before it.
GOD_LEAF = 81
GOD_BEFORE_S = 0.5


def _same_word(row, base, written=None):
    """PURE. Does a word that answered another tag (its `base`, or for one on no list the `written` of
    that tag) answer this tag as well? Only a tag that names its word can say so."""
    if row["kinds"] is None:
        return bool(row.get("written")) and row["written"] == written
    return base in row["kinds"] and slotfit._spelled(row, {"base": base})


def _twice(row, words, used):
    """PURE. The cards of the word a waiting tag is the SECOND mark of, or []. `words`: [(start in
    seconds, base, written, card)] of all that was found; `used`: the starts other second marks of
    this leaf already took (one word is never three)."""
    if row.get("stretch"):
        return []
    lo, hi = row["ends"][0]
    mine = [(at, card) for at, base, written, card in words
            if lo <= at <= hi and _same_word(row, base, written)]
    free = [at for at, _c in mine if all(abs(at - u) > slotfit.SHADOW_S for u in used)]
    if not free:
        return []
    used.append(min(free))
    return [card for _at, card in mine]


def join_language(join, moments, rate, lx, tier, rows=None, unheard=None, reheard=None, found=None,
                  listened=None):
    """Mutates `moments` (the scan's own language moments gain the VidAngel tag that confirms
    them) and returns (new raw moments, stats). Tag by tag:

      pinned to a word that is already a card   -> that card is marked confirmed by VidAngel
      pinned to a word this tier keeps          -> nothing: Adam's tier allows the word
      heard again and found (`reheard`)         -> a precise new card, marked heard-again
      a remark, its sentence found (`found`)    -> ONE card over that sentence (remarks())
      a word marked TWICE and found once        -> that word's card carries both tags (below)
      still unheard, tier would mute its word   -> ONE slot-wide card per slot, marked unheard
      unheard, tier keeps its word              -> nothing

    Words the scan heard that VidAngel has no tag for are untouched: they stay ordinary cards, so
    the join can only add coverage, never remove it.

    MARKED TWICE (decided 2026-12-29; until then the second mark silenced its whole slot, 9 of Pulp
    Fiction's 35): VidAngel lists one word twice. A tag nobody found a word for is the second mark of
    the word it names when that word is found and carded in its slot, and the slot was heard AGAIN
    (`listened`, rehear) with nothing more in it. A second one that anybody heard or read is a word
    of its own and was pinned before this. Every such word in the slot gets the tag, so whatever the
    filters say, all of them are muted."""
    stats = {"tags": 0, "pinned": 0, "confirmed": 0, "kept_by_tier": 0, "reheard": 0,
             "doubled": 0, "remarks": 0, "unheard": 0, "cards_added": 0}
    if not lean(join):
        return [], stats
    if rows is None or unheard is None:
        rows, unheard = unheard_rows(join, lx, tier)
    stats["tags"] = len(rows)
    lang = []
    for m in moments or []:
        if isinstance(m, dict) and m.get("category") == "language" and not m.get("unsaid"):     # a word no entry means
            try:
                lang.append((int(m["start_frame"]), int(m["end_frame"]), m))
            except (KeyError, TypeError, ValueError):
                continue
    lang.sort(key=lambda r: (r[0], r[1]))
    starts = [r[0] for r in lang]

    def _moment_at(seconds):
        fr = timing.seconds_to_frames(seconds, rate)
        if fr is None:
            return None
        i = bisect.bisect_right(starts, int(fr) + 2)
        for a, b, m in reversed(lang[max(0, i - 6):i]):
            if a - 2 <= fr <= b + 2:
                return m
        return None

    def _confirm(m, tag_id):
        va = m.setdefault("vidangel", {"tags": [], "confirmed": True})
        if tag_id not in va["tags"]:
            va["tags"].append(tag_id)
        if "vidangel" not in (m.get("sources") or []):
            m["sources"] = list(m.get("sources") or []) + ["vidangel"]

    for r in rows:
        if not r["events"]:
            continue
        stats["pinned"] += 1
        carded = False
        for e in r["events"]:
            m = _moment_at(e["start"])
            if m is None:
                continue
            carded = True
            _confirm(m, r["tag_id"])
            if r["leaf_id"] == GOD_LEAF and e["base"] == "damn":
                # VidAngel marks its "God" as well, so it was "goddamn", whatever was written down.
                a = timing.seconds_to_frames(max(0.0, e["start"] - GOD_BEFORE_S), rate)
                m["start_frame"] = min(int(m["start_frame"]), int(a))
        stats["confirmed" if carded else "kept_by_tier"] += 1

    import moments as moments_mod
    out, waiting = [], []
    words = []                      # (start, base, written, its card): what may have been marked twice
    for e in join.get("events") or []:
        m, end = _moment_at(e["start"]), timing.seconds_to_frames(e.get("end") or e["start"], rate)
        if m is not None and end is not None and int(m["end_frame"]) + 2 >= int(end):
            words.append((e["start"], e["base"], None, m))      # one nothing mutes answers nothing
    for i in unheard or []:
        r = rows[i]
        ws = (reheard or {}).get(i)
        if ws is not None:
            made = 0
            for w in (ws if isinstance(ws, list) else [ws]):
                for m in moments_mod.language_moments([(None, w, w["category"], w["severity"])], rate, []):
                    m["sources"] = ["asr", "vidangel"]
                    m["vidangel"] = {"tags": [r["tag_id"]], "confirmed": True, "reheard": True}
                    m["note"] = "heard inside the marked slot"
                    out.append(m)
                    words.append((float(w["start_cs"]) / 100.0, w.get("base"), r.get("written"), m))
                    made += 1
            if made:
                stats["reheard"] += 1
                continue
        got = (found or {}).get(i)
        if got is not None:
            # A stretch like any other a tag means, only as long as what is said: its lines are said
            # again in the level's words (muteword, spoken), whatever covers a slot.
            stats["remarks"] += 1
            a, b = (timing.seconds_to_frames(got[k] / 100.0, rate) for k in ("start_cs", "end_cs"))
            out.append(_stretch_card(a, b, (r.get("family") or ("language",))[0], 3, "", [r["tag_id"]],
                                     "Marked: %s The card covers the line it means." % r["remark"],
                                     confirmed=True, remark=r["remark"], lines=got["lines"]))
            continue
        waiting.append(r)
    slots, used = {}, {}
    for r in waiting:
        cards = _twice(r, words, used.setdefault(r["leaf_id"], [])) if r["window"] in (listened or ()) else []
        for m in cards:
            _confirm(m, r["tag_id"])
        if cards:
            stats["doubled"] += 1
        else:
            slots.setdefault(r["window"], []).append(r)
    for (lo, hi), group in sorted(slots.items()):
        fa = timing.seconds_to_frames(max(0.0, lo), rate)
        fb = timing.seconds_to_frames(hi, rate)
        if fa is None or fb is None:
            continue
        kinds = set()
        unknown = False
        for r in group:
            if r["kinds"] is None:
                unknown = True
            else:
                kinds |= set(r["kinds"])
        label, sev, text = _kind_shape(kinds, lx)
        stats["unheard"] += len(group)
        out.append(dict(_stretch_card(
            fa, fb, label, sev, text, [r["tag_id"] for r in group],
            "Marked here: %s%s. It was not heard in this file%s, so the card "
            "covers the whole 6-second slot the timestamp can mean."
            % (("the word " + text) if text and not unknown else "a word",
               "" if len(group) == 1 else " (%d tags)" % len(group),
               ", even on a second listen" if reheard is not None else "")), unheard=len(group)))
    stats["cards_added"] = len(out)
    return out, stats


def covered(stats):
    """PURE. What the scan says of the marks no word was pinned to, each as it was covered."""
    out = ""
    for key, text in (("doubled", "; %d word(s) marked twice, muted once"),
                      ("remarks", "; %d marked remark(s) muted by the line"),
                      ("unheard", "; %d marked word(s) not heard, covered as 6-second stretches")):
        n = int((stats or {}).get(key) or 0)
        out += text % n if n else ""
    return out


def _stretch_card(start_frame, end_frame, label, severity, text, tags, note, confirmed=False, **va):
    """PURE. A mute over a stretch a tag means, not over one word that was heard."""
    return {"category": "language", "label": label, "start_frame": int(start_frame),
            "end_frame": int(max(end_frame, start_frame + 1)), "shot_id": None, "severity": severity,
            "confidence": 0.0, "bucket": "review", "sources": ["vidangel"], "coarse_boxes": [],
            "suggested_decision": "mute", "text": text, "frames": [],
            "vidangel": dict(va, tags=tags, confirmed=confirmed, slot=True), "note": note}


def timeline_rows(join, local_runtime, rows=None):
    """PURE. One row per raw VidAngel tag — the timeline as DATA (the adjudication seam reads
    it off the map): tag_id, category (the mapped one, or "unmapped"), leaf (the root title),
    description (what a person at VidAngel wrote of it, "" when nothing), va_start/va_end in
    VidAngel seconds, local_start/local_end on the local clock (the slot the
    tag can mean; None for an unmapped tag or a rejected fit), and for a word tag `word` and
    `pinned` once the language join has run (`rows` = slotfit.assign's output). TOTAL."""
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        lr = None
    fit_ok = bool(join) and not slotfit.rejects(join.get("fit"))
    f, pad = _placing(join) if join else ({}, 0.0)
    pinned = {}
    for r in rows or []:
        pinned[r.get("tag_id")] = r
    out = []
    for t in (join or {}).get("tags") or []:
        if not isinstance(t, dict):
            continue
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            continue
        if b < a:
            a, b = b, a
        cat = t.get("mapped_to") or vidangel.UNMAPPED
        row = {"tag_id": t.get("tag_id"), "category": cat,
               "leaf": (t.get("leaf") or t.get("root") or "").strip() or None,
               "description": t.get("description") or "",
               "va_start": round(a, 3), "va_end": round(b, 3),
               "local_start": None, "local_end": None}
        if cat != vidangel.UNMAPPED and fit_ok:
            lo, hi = slotfit.slot_window(f, a, b, pad)
            lo = max(0.0, lo)
            if lr and lr > 0:
                hi = min(lr, hi)
            if hi >= lo:
                row["local_start"], row["local_end"] = round(lo, 3), round(hi, 3)
        r = pinned.get(t.get("tag_id"))
        if r is not None and cat == "language":
            row["pinned"] = bool(r["events"])
            if r["events"]:
                e = r["events"][0]
                row["word"] = e.get("text") or e.get("base")
                row["local_start"] = round(float(e["start"]), 3)
                row["local_end"] = round(float(e.get("end") or e["start"]), 3)
        out.append(row)
    return out
