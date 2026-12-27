#!/usr/bin/python3
"""engine/vidalign.py — V4: the VidAngel timeline joined to a scanned film (docs/VIDANGEL.md).

Pass 1 has its own eyes. VidAngel's tags only become review material once they (a) resolve a local
title+year from the source path, (b) fit onto the local timeline with the scan's own findings as
anchors (align.fit_alignment), and (c) become moments that pass1's asset loop can photograph. This
module is (a)+(b)+(c); pass1 stays the caller that owns the asset loop, so seeded scenes get the
same filmstrips and previews as detected ones.

TOTAL by design: a dead VidAngel chain degrades a film to scan-only, not a failed scan
(vidangel.timeline_for and align.fit_alignment never raise, and neither does attach() here —
the 2026-12-25 Drive chain was the proof: no title in the pipeline, a +10.5 s offset, and
sparse anchors were all survivable outcomes)."""
import re

import align
import series
import timing
import vidangel

# The roots seeds are drawn from. ROOT_MAP produces language/nudity/violence only; local
# "sexual" has no VidAngel root at all, so it stays detector-only (docs/VIDANGEL.md
# Decision #3 keeps the label-tree dump for later).
SEED_CATS = ("language", "nudity", "violence")

# Suggested decisions for seeded moments. Language tags carry no word text (V0), so reverent
# and profane are indistinguishable — "mute" is the honest default and review re-decides it.
# Visual seeds have no coarse_boxes to mask, and Decision #2 leaves cut mode ON by default,
# so "cut" keeps the default path one keystroke for both.
SUGGESTED = {"language": "mute", "nudity": "cut", "violence": "cut"}

# Handle padding for seeded spans (docs/VIDANGEL.md Tracker #4: "handle padding for cut
# boundaries"). VA bounds are approximations (start_approx/end_approx) and a cut landing a
# frame early eats the first syllable; PAD_S is the two frames at 24 fps it takes to protect
# dialogue without eating into the neighbouring shot.
PAD_S = 0.5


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
            return m.group(1).strip(), int(m.group(2))
    return None, None


def va_by_cat(tags):
    """PURE. {cat: [(start_s, end_s)]} for mapped tags. "unmapped" leaves are dropped: the
    anonymous-tree gap has no Expurgate category to anchor or seed (V0 measured it on Drive:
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


def seed_moments(fit, tags, local_moments, rate, local_runtime, va_authority=False):
    """PURE. Raw-shape moments for the mapped VA tags the local scan did NOT find.

    Each mapped tag is mapped through the fit (align.map_span clamps to the film), padded by
    PAD_S, and skipped when it overlaps a local moment of the same category — the scan's own
    findings are already review cards, and seeding on top would show Adam the same scene twice.
    Seeds that overlap each other are merged greedily (adjacent duplicate tags are one event).
    Raw shape (no id, no frames, no coarse_boxes): pass1's loop shapes them, gives them ids and
    photographs them exactly like detector moments.

    `va_authority` (2026-12-26, Saw) exempts NUDITY tags from the overlap skip: detect-nudity is
    the unreliable one, so where VidAngel says nudity is, VidAngel owns the cut and a local
    nudity moment overlapping a VA tag no longer hides it. Adjacent VA nudity tags still merge
    against each other; language and violence keep the skip either way."""
    if not fit or not fit.get("scale"):
        return []
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        return []
    if lr <= 0:
        return []
    found = local_by_cat(local_moments, rate)
    out = []
    taken = {cat: list(spans) for cat, spans in found.items()}
    # Spans seeded from VA tags ALONE, so adjacent duplicate tags merge even when va_authority
    # exempts nudity from the local-overlap check (2026-12-26, Saw).
    va_spans = []
    confidence = fit.get("confidence") or 0.0

    def _start(t):  # total sort key: garbage entries sort to 0 instead of raising
        try:
            return float(t.get("start", 0) or 0)
        except (AttributeError, TypeError, ValueError):
            return 0

    for t in sorted(tags or [], key=_start):
        if not isinstance(t, dict):
            continue
        cat = t.get("mapped_to")
        if cat not in SEED_CATS:
            continue
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            continue
        span = align.map_span(min(a, b), max(a, b), fit, limit=lr)
        if span is None:
            continue
        lo, hi = align.pad_span(span[0], span[1], PAD_S)
        lo, hi = max(0.0, lo), min(lr, hi)
        if hi <= lo:
            continue
        if any(lo < e and hi > s for s, e in va_spans):
            continue
        # The VA-authority exemption (2026-12-26, Saw): a nudity tag still seeds where a local
        # nudity moment already covers it. Language and violence keep the skip.
        if not (va_authority and cat == "nudity"):
            if any(lo < e and hi > s for s, e in taken.get(cat, [])):
                continue
        va_spans.append((lo, hi))
        taken.setdefault(cat, []).append((lo, hi))
        fa = timing.seconds_to_frames(lo, rate)
        fb = timing.seconds_to_frames(hi, rate)
        if fa is None or fb is None:
            continue
        if fb <= fa:
            fb = fa + 1
        leaf = (t.get("leaf") or "").strip() or cat
        out.append({
            "category": cat,
            "label": leaf,
            "start_frame": int(fa),
            "end_frame": int(fb),
            "shot_id": None,
            "severity": 1,
            "confidence": confidence,
            "bucket": "review",
            "sources": ["vidangel"],
            "coarse_boxes": [],
            "suggested_decision": SUGGESTED.get(cat, "review"),
            "note": "VidAngel seed: %s (tag %s)" % (leaf, t.get("tag_id")),
        })
    return out


def nudity_windows(timeline, local_runtime, rate):
    """PURE. Source-frame windows for a VIDANGEL-SCOPED detect run (2026-12-26, Saw).

    The full-timeline nudity pass costs ~3 h on a 2160p film and is the unreliable one; VidAngel's
    timestamps say where the nudity is, so detection runs only inside padded windows around those
    tags and the rest of the timeline is VidAngel's to cut. At this point in the pipeline no local
    moments exist yet (detect runs BEFORE the scan's findings), so the fit is RUNTIME-ONLY —
    align.fit_alignment with no anchors, the same fallback the 2026-12-25 Drive sparse-anchor case
    degraded to — and each nudity tag is mapped through it, padded by PAD_S, clamped to the film,
    and converted to source frames at the film's rate.

    Returns a sorted, merged list of (first_frame, last_frame) tuples — the format run_detect's
    --windows spec is built from — and [] when nothing can be computed (no fit, no runtime, no
    nudity tags, a garbage rate) so the caller falls back to a full detect. TOTAL: never raises."""
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        return []
    if lr <= 0:
        return []
    tags = (timeline or {}).get("tags") or []
    vbc = va_by_cat(tags)
    if "nudity" not in vbc:
        return []
    va_runtime = ((timeline.get("work") or {}).get("runtime")
                  or timeline.get("episode_runtime"))
    fit = align.fit_alignment(vbc, {}, va_runtime, lr)
    if not fit or not fit.get("scale"):
        return []
    spans = []
    for (a, b) in vbc["nudity"]:
        span = align.map_span(a, b, fit, limit=lr)
        if span is None:
            continue
        lo, hi = align.pad_span(span[0], span[1], PAD_S)
        lo, hi = max(0.0, lo), min(lr, hi)
        if hi <= lo:
            continue
        fa = timing.seconds_to_frames(lo, rate)
        fb = timing.seconds_to_frames(hi, rate)
        if fa is None or fb is None:
            continue
        fa, fb = int(fa), int(fb)
        if fb <= fa:
            fb = fa + 1
        spans.append((fa, fb))
    if not spans:
        return []
    spans.sort()
    merged = [list(spans[0])]
    for lo, hi in spans[1:]:
        if lo <= merged[-1][1] + 1:      # touching or overlapping merge, the same rule run_detect's
            merged[-1][1] = max(merged[-1][1], hi)   # --windows parser uses
        else:
            merged.append([lo, hi])
    return [(lo, hi) for lo, hi in merged]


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


def timeline_rows(fit, tags, local_runtime):
    """PURE. One row per raw VidAngel tag — the timeline as DATA, not just as seeds (2026-12-26,
    Task B: the engine's timestamps presented to a local AI over MCP so it can reason over what
    VidAngel said, including what the seed step chose not to seed).

    A row carries: tag_id, category (the mapped one, or "unmapped"), leaf, va_start/va_end in
    VidAngel seconds, and local_start/local_end on the local timeline (seconds, clamped to the
    film) — None for an unmapped tag or a fit with no scale, so a reader can see the fit's edges
    without redoing the math. TOTAL: garbage tags and rates are skipped or degraded to None,
    never raised (attach() is total and this runs inside it)."""
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        lr = None
    limit = lr if lr and lr > 0 else None
    out = []
    for t in tags or []:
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
               "leaf": (t.get("leaf") or "").strip() or None,
               "va_start": round(a, 3), "va_end": round(b, 3),
               "local_start": None, "local_end": None}
        if cat != vidangel.UNMAPPED:
            span = align.map_span(a, b, fit if isinstance(fit, dict) else {}, limit=limit)
            if span is not None:
                row["local_start"] = round(span[0], 3)
                row["local_end"] = round(span[1], 3)
        out.append(row)
    return out


# The runtime-drift check (2026-12-26, Adam importing Saw): a file labeled "Director's Cut" must be
# checked against the length of the VidAngel copy the fit scales it onto, because a different cut
# makes every timestamp land on the wrong scene even when the fit is "confident". The 2% boundary
# is score_work's (runtime within 2% earns the full +0.25 there): inside it, drift is ordinary
# re-encode noise the fit absorbs; beyond it, expect theatrical-vs-director's and say so.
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
    return ("local file is %.0f%% %s than VidAngel's copy (%.0f min vs %.0f min) — "
            "possibly a different cut (e.g. theatrical vs director's cut); timestamps will be "
            "scaled onto a runtime that is not the one on disk"
            % (pct, side, lr / 60.0, vr / 60.0))


def attach(sm, source, local_moments, fetch=None, cache_dir=None, refresh=False,
           fetch_episode=None):
    """NOT pure (it may hit the network) but total: it never raises. Resolves title+year from
    `source`, fetches the VidAngel timeline, fits it against `local_moments`, stores the whole
    picture on sm["vidangel"] for the review UI, and RETURNS raw seed moments for the caller to
    merge before its asset loop — seeds must exist before shapes so they get photographs.

    TV paths (series.parse_path answers) route to the EPISODE chain (vidangel.timeline_for_episode,
    via `fetch_episode`); movie paths keep the existing chain. That is Visionary's split: the path
    decides which API a file is fetched from, and the episode's own runtime (not the show's 0)
    drives the fit.

    `fetch`/`cache_dir`/`refresh`/`fetch_episode` are the test seam (the runners.py pattern):
    `fetch` stands in for vidangel.timeline_for, `fetch_episode` for timeline_for_episode. A film
    with no resolvable title, no work match, or a dead API gets a matched:False record and []
    back — scan-only, never a failed film."""
    media = (sm or {}).get("media") or {}
    rate = media.get("rate")
    local_runtime = media.get("duration_s")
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
        sm["vidangel"] = info
        return []
    kw = {"refresh": refresh}
    if cache_dir:
        kw["cache_dir"] = cache_dir
    try:
        if tv and tv.get("show"):
            if tv["ep"] is None:
                # "Season 3/one.mkv": the season is known but the episode number is not, and
                # the episode chain cannot pick a timeline without one.
                info["reason"] = "season known but episode number missing"
                sm["vidangel"] = info
                return []
            get_ep = fetch_episode or vidangel.timeline_for_episode
            timeline, why = get_ep(title, year, tv["season"], tv["ep"], **kw)
        else:
            get = fetch or vidangel.timeline_for
            timeline, why = get(title, year, local_runtime, **kw)
    except Exception as exc:  # the vidangel chain is total, but a seam or wrapper may not be
        info["reason"] = "vidangel fetch failed: %s" % exc
        sm["vidangel"] = info
        return []
    if timeline is None:
        info["reason"] = why or "no timeline"
        sm["vidangel"] = info
        return []
    tags = timeline.get("tags") or []
    vbc = va_by_cat(tags)
    lbc = local_by_cat(local_moments, rate)
    # Shows carry runtime 0 (VidAngel does not fill it in), which is falsy and would fail the
    # fit; the EPISODE's runtime is the per-episode truth for shows (live-caught 2026-12-26).
    va_runtime = ((timeline.get("work") or {}).get("runtime")
                  or timeline.get("episode_runtime"))
    fit = align.fit_alignment(vbc, lbc, va_runtime, local_runtime)
    # The drift check compares the two lengths the fit above just scaled against each other; when
    # the work carries no runtime at all, the preview timeline's runtime is the next-best truth.
    warn = runtime_warning(local_runtime,
                           va_runtime or (timeline.get("preview") or {}).get("runtime"))
    # VA authority for nudity (2026-12-26, Saw): the detect pass is now VIDANGEL-SCOPED (windows
    # around VA nudity tags) and Adam's rule is to lean on VidAngel entirely for nudity cuts, so a
    # VA nudity tag seeds even where a local nudity moment already covers it — the local moment is
    # the unreliable one there. pass1 suppresses those local moments once the scan's findings exist.
    seeds = seed_moments(fit, tags, local_moments, rate, local_runtime, va_authority=True)
    info.update({
        "matched": True,
        "work_id": timeline.get("work_id"),
        "match_score": timeline.get("match_score"),
        "match_reason": timeline.get("match_reason"),
        "scale": fit.get("scale"),
        "offset": fit.get("offset"),
        # The cut check (2026-12-26): pass1 appends this to the step's done detail so a
        # director's-cut import is never silently fitted onto a theatrical timeline.
        "runtime_warning": warn,
        "n_anchors": fit.get("n_anchors"),
        "mad": fit.get("mad"),
        "confidence": fit.get("confidence"),
        "reasons": fit.get("reasons") or [],
        "unreliable": list(fit.get("unreliable") or (0.0, local_runtime or 0.0)),
        "zones": [list(z) for z in align.unreliable_zones(fit, local_runtime)],
        "per_category": fit.get("per_category") or {},
        "tags": len(tags),
        "unmapped_tags": sum(1 for t in tags
                             if isinstance(t, dict) and t.get("mapped_to") == vidangel.UNMAPPED),
        "seeded": len(seeds),
        # One row per raw tag, mapped or not (2026-12-26): the adjudication seam reads this off the
        # map to present VidAngel's timestamps to a local AI, seeds or no seeds.
        "timeline": timeline_rows(fit, tags, local_runtime),
    })
    sm["vidangel"] = info
    return seeds