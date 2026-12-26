#!/usr/bin/python3
"""engine/align.py — V2: affine alignment of a VidAngel tag timeline onto a local film.

The model (docs/VIDANGEL.md "The alignment tracker"): both masters hold the SAME content, so
the mismatch is one scale factor plus one offset, and nothing else:

  scale  = local_runtime / vidangel_runtime   (free from the two runtimes, no scan needed)
  offset = least-squares mean of (local_center - scale * va_center) over ANCHORS

An anchor is a VidAngel tag whose scaled center lands within CENTER_TOL seconds of a local
span's center — a pair both timelines agree is the same event. V0 measured this on Drive
(2011): all three categories independently pick the same offset (+9..11 s) and a GLOBAL
fit scores as well as any per-category fit, so anchors are pooled across categories here
and per-category numbers are reported for review, not fitted separately.

Nothing in this module raises. The scan is the source of truth and the alignment is a
seed, so a film whose anchors are too few (sparse) or too loud (disagreeing — a cut
mismatch, different theatrical/extended edits) gets a LOW confidence, a readable reason
list and a wide UNRELIABLE zone instead of an exception. Review must show all three.

Frame domain: local spans live in frames; conversion goes through timing.py (pure, exact
Fraction arithmetic — Drive runs at 24000/1001 and float math would drift a frame).
"""
import bisect
import statistics

import timing

# Pairing tolerance, seconds. V0's grid search and scoring both used 10.0; the tag
# boundaries themselves measured ~1.1 s of error, so 10 s is generous on purpose — a
# missed anchor weakens the fit, a wrong one poisons it.
CENTER_TOL = 10.0

# Below this many anchors the fit is sparse: real, but too thin to trust for cutting.
MIN_ANCHORS = 3

# Anchors whose residuals spread wider than this (median absolute deviation, seconds)
# mean the two timelines do not hold the same edits — the cut-mismatch case.
DISAGREE_MAD = 5.0

# V0's offset grid (2026-12-25): candidates span +-180 s at 0.5 s. Pairing at offset 0
# alone misses almost everything on Drive (true offset ~+10.5 s > CENTER_TOL), so the
# grid runs BEFORE pairing; the fit refines to the residual mean at the winning offset.
OFFSET_RANGE = 180.0
OFFSET_STEP = 0.5


# ---- PURE --------------------------------------------------------------------------------------------

def merge_spans(spans):
    """PURE. Overlapping/adjacent (start, end) pairs -> merged, sorted. One event counted
    once even if two detectors flagged it twice (V0's segmap+truth union had these)."""
    pairs = []
    for s in spans or []:
        try:
            a, b = float(s[0]), float(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        if b < a:
            a, b = b, a
        pairs.append((a, b))
    pairs.sort()
    out = []
    for a, b in pairs:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def runtime_scale(va_runtime, local_runtime):
    """PURE. The scale factor from the two runtimes, or None. The only scale input that
    exists before a scan; the fit below does NOT refine it (V0: offset is load-bearing,
    scale refinement buys nothing at anchor counts this size)."""
    try:
        va, lr = float(va_runtime), float(local_runtime)
    except (TypeError, ValueError):
        return None
    if va <= 0 or lr <= 0:
        return None
    return lr / va


def build_anchors(va_spans, local_spans, scale, center_tol=CENTER_TOL, offset=0.0):
    """PURE. [(va_center * scale, local_center)] pairs: each VA span's scaled center
    matched to the nearest local span center within center_tol, with a candidate `offset`
    applied to the VA side BEFORE the distance check (the pre-search seed — pairing at
    offset 0 misses on real films; measured 2026-12-25 on Drive). The pair itself stays
    offset-free so the final offset = residual mean is computed without it baked in.
    Zero-length VA tags are normal (V0's language tags were mostly single frames) and
    still anchor fine. One local span can anchor several VA tags — repeat event, keep."""
    out = []
    for va in va_spans or []:
        va_c = (float(va[0]) + float(va[1])) / 2.0 * scale
        best = None
        for lo in local_spans or []:
            lo_c = (float(lo[0]) + float(lo[1])) / 2.0
            d = abs(va_c + offset - lo_c)
            if best is None or d < best[0]:
                best = (d, lo_c)
        if best and best[0] <= center_tol:
            out.append((va_c, best[1]))
    return out


def _seed_offset(residuals_sorted):
    """PURE. Pre-search seed offset (seconds): the grid point in +-OFFSET_RANGE at
    OFFSET_STEP where the most anchor candidates land within CENTER_TOL. Ties across
    plateaus are averaged (the grid is symmetric noise around the truth; taking the
    left edge biases the seed low). residuals_sorted: sorted residuals r = lo_c -
    va_c*scale pooled over categories — a candidate at grid b means |r - b| <= tol.
    Empty residuals -> 0.0."""
    if not residuals_sorted:
        return 0.0
    tol = CENTER_TOL
    best_count = -1
    best_sum = 0.0
    best_n = 0
    b = -OFFSET_RANGE
    while b <= OFFSET_RANGE:
        lo_idx = bisect.bisect_left(residuals_sorted, b - tol)
        hi_idx = bisect.bisect_right(residuals_sorted, b + tol)
        count = hi_idx - lo_idx
        if count > best_count:
            best_count = count
            best_sum = 0.0
            best_n = 0
            if count:
                best_sum = sum(residuals_sorted[lo_idx:hi_idx])
                best_n = count
        elif count == best_count and count:
            best_sum += sum(residuals_sorted[lo_idx:hi_idx])
            best_n += count
        b += OFFSET_STEP
    if not best_n:
        return 0.0
    return best_sum / best_n


def fit_alignment(va_by_cat, local_by_cat, va_runtime, local_runtime,
                  center_tol=CENTER_TOL):
    """PURE. The whole V2 fit. va_by_cat/local_by_cat: {category: [(start_s, end_s)]}
    (seconds; local may be frames — convert with timing.py before calling, this stays
    domain-agnostic). Returns a dict ALWAYS (never raises, never returns None):

      scale          runtime-ratio scale (or None if runtimes unusable)
      offset         least-squares offset, seconds, on top of that scale (0.0 if no anchors)
      n_anchors      anchor count pooled across categories
      mad            median absolute deviation of anchor residuals, seconds (None if 0)
      confidence     0..1 — review shows this, it is not decoration
      reasons        human-readable list; EMPTY only when the fit is fully trustworthy
      unreliable     (lo, hi) seconds: the anchor span. Outside it the alignment is
                     extrapolated (logos, credits) and cuts should lean on the scan.
                     No anchors -> (0.0, local_runtime): the WHOLE timeline is unverified.
      per_category   {cat: {tags, spans, anchors, matched, covered}} for the review UI

    A caller that only needs "cut or scan" reads confidence and reasons; it never needs
    to second-guess the arithmetic."""
    scale = runtime_scale(va_runtime, local_runtime)
    reasons = []
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        lr = 0.0
    if scale is None:
        reasons.append("runtimes unusable — scan-only, no alignment")
        return _fit_result(None, 0.0, 0, None, 0.0, reasons, (0.0, lr), {})

    # Pre-search (2026-12-25, Drive incident): pair at offset 0 first and a true
    # ~+10.5 s offset finds nothing (10.5 > CENTER_TOL), so every category comes back
    # "sparse" and the fit lies. Pool ALL candidate residuals first (lo_c - va_c*scale
    # across merged spans of every category), find the offset that maximises how many
    # land within CENTER_TOL, then pair at that seed.
    merged = {}
    pooled = []
    for cat in sorted(set(va_by_cat or {}) | set(local_by_cat or {})):
        merged[cat] = (merge_spans((va_by_cat or {}).get(cat)),
                       merge_spans((local_by_cat or {}).get(cat)))
        for va in merged[cat][0]:
            va_c = (va[0] + va[1]) / 2.0 * scale
            for lo in merged[cat][1]:
                pooled.append((lo[0] + lo[1]) / 2.0 - va_c)
    pooled.sort()
    seed = _seed_offset(pooled)

    pairs = []
    per_category = {}
    for cat in sorted(merged):
        va, lo = merged[cat]
        anchors = build_anchors(va, lo, scale, center_tol, seed)
        pairs.extend(anchors)
        per_category[cat] = _score_pairs(va, lo, anchors, seed)

    if not pairs:
        reasons.append("no anchors — runtime ratio only; trust the full scan")
        return _fit_result(scale, 0.0, 0, None, 0.0, reasons, (0.0, lr), per_category)

    # Least squares with scale fixed: offset = mean(local_center - va_center*scale),
    # i.e. the residual mean. Residuals below are relative to that mean.
    residuals = [lo_c - va_c for va_c, lo_c in pairs]
    offset = sum(residuals) / len(residuals)
    mad = _mad(residuals)
    confidence = _confidence(len(pairs), mad)
    if len(pairs) < MIN_ANCHORS:
        reasons.append("sparse anchors (%d) — offset may be off; lean on the scan"
                       % len(pairs))
    if mad is not None and mad > DISAGREE_MAD:
        reasons.append("anchors disagree (spread %.1fs) — possible cut mismatch; "
                       "review before trusting the map" % mad)

    mapped = [(va_c + offset, lo_c + offset) for va_c, lo_c in pairs]
    lo_local = [min(va_c + offset, lo_c + offset) for va_c, lo_c in pairs]
    hi_local = [max(va_c + offset, lo_c + offset) for va_c, lo_c in pairs]
    unreliable = (min(lo_local), max(hi_local))
    return _fit_result(scale, offset, len(pairs), mad, confidence, reasons,
                       unreliable, per_category)


def _fit_result(scale, offset, n_anchors, mad, confidence, reasons, unreliable,
                per_category):
    return {
        "scale": scale,
        "offset": float(offset),
        "n_anchors": n_anchors,
        "mad": mad,
        "confidence": confidence,
        "reasons": reasons,
        "unreliable": unreliable,
        "per_category": per_category,
    }


def _mad(values):
    """Median absolute deviation — robust to the one bad anchor pair, unlike variance."""
    if not values:
        return None
    m = statistics.median(values)
    return statistics.median([abs(v - m) for v in values])


def _confidence(n_anchors, mad):
    """PURE. Deterministic 0..1. Volume drives the base (10 anchors = full credit);
    spread takes up to half of it back. Thresholds are judgement calls, documented in
    docs/VIDANGEL.md V2 — review sees the number AND the reasons, so this can be crude."""
    base = min(n_anchors / 10.0, 1.0)
    penalty = min((mad or 0.0) / 8.0, 0.5)
    return round(max(0.0, base - penalty), 3)


def _score_pairs(va, lo, anchors, offset=0.0):
    """Per-category review numbers: tag-level and span-level agreement at the anchor
    pairing. Coverage checks local span centers against anchor centers shifted by the
    pairing seed offset (V0 counted coverage at the fitted offset)."""
    matched = sum(1 for _ in anchors)
    covered = 0
    for span in lo:
        c = (span[0] + span[1]) / 2.0
        if any(abs(ac + offset - c) <= CENTER_TOL for ac, _ in anchors):
            covered += 1
    return {"tags": len(va), "spans": len(lo), "anchors": matched,
            "covered": covered, "matched": matched}


def map_span(start, end, fit, limit=None):
    """PURE. One (start, end) in VidAngel seconds -> the same moment on the local
    timeline, clamped to [0, limit]. Ordering kept even if the fit were inverted.
    `limit` is the local runtime; None leaves the far end unclamped."""
    scale = fit.get("scale")
    if not scale:
        return None
    a = float(start) * scale + fit.get("offset", 0.0)
    b = float(end) * scale + fit.get("offset", 0.0)
    a, b = min(a, b), max(a, b)
    a = max(0.0, a)
    if limit is not None:
        b = min(float(limit), b)
        if b < a:
            b = a
    return a, b


def map_frames(frames, fit, rate):
    """PURE. Frame indices -> local frame indices, converting through timing.py so the
    24000/1001 rate stays exact. (start_frame, end_frame) or None like map_span."""
    if not fit.get("scale"):
        return None
    a = timing.frames_to_seconds(int(frames[0]), rate)
    b = timing.frames_to_seconds(int(frames[1]), rate)
    if a is None or b is None:
        return None
    out = map_span(a, b, fit, limit=None)
    if out is None:
        return None
    fa = timing.seconds_to_frames(out[0], rate)
    fb = timing.seconds_to_frames(out[1], rate)
    if fa is None or fb is None:
        return None
    return fa, fb


def unreliable_zones(fit, local_runtime):
    """PURE. [(lo, hi)] stretches OUTSIDE the anchor span — alignment is extrapolated
    there, cuts should lean on the scan alone (docs/VIDANGEL.md: unreliable zones)."""
    try:
        lr = float(local_runtime)
    except (TypeError, ValueError):
        return []
    lo, hi = fit.get("unreliable") or (None, None)
    if lo is not None and lo <= 0.0 and hi is not None and hi >= lr:
        # (0.0, local_runtime) is the no-anchor sentinel: the WHOLE film is unverified,
        # not "everything except the ends". One zone, never zero zones (2026-12-25).
        return [(0.0, lr)]
    out = []
    if lo is None or lo > 0:
        out.append((0.0, min(lr, lo if lo is not None else lr)))
    if hi is not None and hi < lr:
        out.append((max(0.0, hi), lr))
    return out


def pad_span(a, b, pad_s):
    """PURE. (a, b) widened by pad_s seconds on both ends for cut-handle padding.
    Order preserved; caller clamps to the film."""
    a = float(a) - pad_s
    b = float(b) + pad_s
    if b < a:
        a, b = b, a
    return a, b