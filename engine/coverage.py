"""The whole-film coverage strip, and the gap analysis that makes it worth looking at.

THE ONLY INSTRUMENT THAT CAN SEE A FALSE NEGATIVE. Every other surface in the app is driven by what
Pass 1 found: the review grid shows the moments, the queue card counts them by bucket, the accuracy
harness scores them against truth. A region the detector never fired on appears in none of those —
it produces no card to dismiss, no count that looks wrong, no row in the report. The plan says it in
its own words: "adding a manual moment matters more than editing a box", because "a loose box is
visible on the review card and fixable; a MISSED region never becomes a card at all, so the only
thing that catches it is scrubbing the coverage strip". That is the same sentence that makes
per-category RECALL the headline metric of the Phase 4 harness, and it is the whole reason this
module exists.

SO THE EMPTY STRETCHES ARE THE PAYLOAD, not the background the full ones are drawn on. Every
function here reports absence as a first-class result rather than as the lack of a result: `strip`
carries an explicit `empty` flag instead of an empty category list the UI has to interpret, `gaps`
ranks the unflagged stretches longest first so review time goes where a miss is most likely to hide,
and a film with no moments at all comes back as ONE GAP OVER THE WHOLE RUNTIME — the loudest finding
this module can report, and never an empty list.

THE ARITHMETIC IS INTEGER THROUGHOUT, for the same reason timing.py's is. The strip is scrubbed
against the 720p proxy: the user drags across a column and the player seeks to it. The app window is
1080 points wide, so a full-width strip is 1080 columns, and over the ~165,000 frames of a feature
film that is 153 source frames per column — 6.4 seconds at 24000/1001, longer than the mean 2.5 s
shot measured on this library. A one-column error therefore lands the playhead two shots away from
the thing the column was drawn for, and the instrument built to catch the detector's mistakes starts
making its own, invisibly, because nothing else in the app knows where a column is supposed to point.
`bin_for_frame` and `frames_for_bin` are exact inverses over the frames a bin covers, with no float
anywhere, and the tests prove it by walking every frame of several awkward frame/bin combinations
rather than by arguing about it here.

WHAT IT STILL CANNOT DO, stated plainly because the strip is easy to over-read. It shows where the
detector FIRED, not where content IS. A stretch this module calls a gap is unflagged, which is not
the same as clean, and nothing here can tell those apart — that distinction is what the scrubbing is
for, and `gaps` only ranks where to spend the scrubbing. It also has no opinion outside
[0, total_frames): a film whose length is unknown gets NO strip rather than a uniformly empty one,
because a strip of empty bins reads as "nothing was found in this film", which is the single
statement this instrument must never make wrongly.

NAME. This shadows the third-party `coverage` measurement package for every module in this
directory, the same trap worklist.py avoided by not being called queue.py. Here the collision is
inert — the engine has no third-party imports at all by design — but a coverage-measurement run has
to be invoked from outside engine/ or it will import this file instead. `evaluate.coverage` is a
different thing again: that one measures how much of a truth region a mask actually covered.
"""

import segmap
import timing
import truth

# One column per point of the app window's width (1080x620, inherited from Visionary). Finer than
# this cannot be drawn, and coarser throws away resolution the review screen has room for.
DEFAULT_BINS = 1080

# A gap shorter than this is not a scrubbing target. At 1080 columns over a feature film each column
# is ~6.4 s, so a one-minute gap is already nine columns of visible white on the strip and does not
# need a row in a list; below that the list would be dominated by the ordinary spacing between
# moments and would stop pointing anywhere.
DEFAULT_MIN_GAP_SECONDS = 60.0

_CATEGORY_ORDER = dict((c, i) for i, c in enumerate(segmap.CATEGORIES))


def _sort_categories(cats):
    """PURE. Categories in segmap's own order, so a bin's list is stable between renders.

    Alphabetical would reorder the strip's legend whenever a new category appeared, which reads as
    the strip having changed when only its labelling did."""
    return sorted(set(cats), key=lambda c: (_CATEGORY_ORDER.get(c, len(_CATEGORY_ORDER)), str(c)))


def _frame_value(moment, key):
    """PURE. A moment's recorded frame number, or None when the map records none.

    A missing key, a null and an empty string are all "not recorded", and they are kept distinct
    from 0 because 0 is a real frame — the first one. Every caller here then has to say what absence
    means instead of inheriting a zero from `or 0`; `moment_span` says what that zero cost.

    A value that is present and not a number still raises, as it always has: that is a broken writer
    rather than a map with a hole in it, and the dashboard's poll already turns the raise into a
    reported error instead of a silently wrong strip."""
    v = moment.get(key)
    if v is None or v == "":
        return None
    return int(v)


def total_frames_of(sm):
    """PURE. The film's length in frames, or 0 when the map does not know it yet.

    Reads media.total_frames, then falls back to the duration and rate the probe recorded. It never
    falls back to the last moment's end_frame, which is the tempting third option and the one that
    would quietly break the thing this module exists for: a film whose only moment sits at 40
    minutes would then BE 40 minutes long, its tail gap would not exist, and the strip would end
    exactly where the detector stopped firing. An unknown length is reported as 0 and each caller
    says what it does about that."""
    media = sm.get("media") or {}
    total = media.get("total_frames")
    if total:
        return max(0, int(total))
    duration, rate = media.get("duration_s"), media.get("rate")
    if duration and rate:
        derived = timing.seconds_to_frames(duration, rate)
        if derived:
            return max(0, int(derived))
    return 0


def frames_for_bin(i, total_frames, bins):
    """PURE. The half-open frame range [start, end) that column `i` of the strip covers.

    The partition is floor(i * total / bins), integer division only, so the Swift that draws the
    strip and the Python that builds it can agree exactly rather than approximately.

    Returns (0, 0) for a bin outside the strip. It also returns an EMPTY range for a real bin when
    the strip is finer than the film (bins > total_frames — a 1080-column strip over a 400-frame
    test clip). An empty range there means "this column covers no frames of the film", which is a
    different statement from "no moment was flagged here", and `strip` keeps the two apart with a
    separate `frames` count."""
    total = max(0, int(total_frames))
    n = int(bins)
    if n <= 0 or int(i) < 0 or int(i) >= n:
        return (0, 0)
    return ((int(i) * total) // n, ((int(i) + 1) * total) // n)


def bin_for_frame(frame, total_frames, bins):
    """PURE. The column containing `frame`, or None when the frame is not in the film.

    This is the exact inverse of frames_for_bin over the frames a bin covers, and the obvious mirror
    of the partition — `frame * bins // total` — is WRONG. At total_frames 10 and bins 3 the
    partition is [0,3), [3,6), [6,10), but 3 * 3 // 10 is 0, so frame 3 would be reported in column
    0: the first two columns would claim the same frames and every column after them would be
    shifted by one. The correct inverse of a floor partition is a CEILING division, written here as
    ((frame + 1) * bins - 1) // total to stay inside integer arithmetic.

    None rather than a clamp for a frame outside the film. Clamping a moment that ends past
    total_frames into the last column would paint the strip for a stretch of film that does not
    exist; the one caller that clamps on purpose is `moment_span`, and it says so where it does it."""
    total = max(0, int(total_frames))
    n = int(bins)
    if n <= 0 or total <= 0:
        return None
    f = int(frame)
    if f < 0 or f >= total:
        return None
    return ((f + 1) * n - 1) // total


def bin_range(start_frame, end_frame, total_frames, bins):
    """PURE. (first_bin, last_bin) inclusive for the half-open frame range [start, end), or None.

    `end_frame - 1` is deliberate: the range is half-open, so the last frame it actually covers is
    end_frame - 1, and asking for the bin of end_frame itself would mark one column too many — a
    moment ending exactly on a column boundary would smear into the next column and the strip would
    show coverage the film does not have."""
    total = max(0, int(total_frames))
    a, b = int(start_frame), int(end_frame)
    if b <= a:
        return None
    lo = bin_for_frame(a, total, bins)
    hi = bin_for_frame(b - 1, total, bins)
    if lo is None or hi is None:
        return None
    return (lo, hi)


def moment_span(moment, total_frames):
    """PURE. One moment's frame range clamped into the film, or None when none of it is in range.

    Four rules, each deliberate:

      - end_frame BEFORE start_frame becomes the single frame [start, start + 1), and the moment is
        not dropped — AS LONG AS ITS START IS INSIDE THE FILM, which is the honest form of the
        promise this docstring used to make unconditionally. start_frame is the frame a detector
        actually fired on, while end_frame is derived (the last contributing sample plus the stride,
        or the shot bound the moment was propagated to), so a corrupt value is far more likely to be
        the derived one. Dropping the moment would leave the strip reporting its stretch as
        unflagged, and an unflagged stretch is exactly what a reviewer reads as "nothing here" — the
        one lie this instrument cannot afford.
      - a negative start clamps to 0, and an end past the film clamps to total_frames, so a moment
        STRADDLING either edge keeps the part of it the film actually has.
      - a moment with no frame inside [0, total_frames) returns None: one starting at or after the
        end of the film, and one whose whole range lies before frame 0. There is no column to draw
        either in, and painting them onto the last or first column would claim coverage over real
        frames nothing ever fired on. That is the mirror lie, and it is the worse of the two, because
        a false gap only wastes scrubbing while fabricated coverage removes a stretch from the review
        list entirely. `anomalies` reports the drop rather than the strip swallowing it.
      - a missing or null start_frame returns None. INCIDENT (found by review 2026-09-23): this was
        `int(moment.get("start_frame") or 0)`, which read "no start frame recorded" as "frame 0" and
        was the only silent path in this module that ADDED coverage. On a 1000-frame film a moment
        with no start key and end_frame 500 marked the first five of ten columns, DELETED the head
        gap from `gaps`, put covered_fraction at 0.5 and left `anomalies` returning a clean bill of
        health — so it deleted a finding over exactly the head-of-film stretch this module names as
        one of the two likeliest places a real miss hides. A null END frame was never silent (the
        b <= a clamp catches it and `anomalies` says so), and that asymmetry was the tell. No writer
        in this repo can produce it, but hand-written and migrated maps reach this module and the
        tests accommodate them elsewhere."""
    total = max(0, int(total_frames))
    if total <= 0:
        return None
    a = _frame_value(moment, "start_frame")
    if a is None:
        return None
    b = _frame_value(moment, "end_frame")
    if b is None:
        b = 0
    if b <= a:
        b = a + 1
    a = max(0, a)
    b = min(total, b)
    if a >= total or b <= a:
        return None
    return (a, b)


def flagged_spans(sm, total_frames=None):
    """PURE. Every moment's clamped range, merged into sorted non-overlapping spans.

    Merged, because moments overlap constantly by design: shot-level propagation stretches each one
    to its whole shot, so two subjects in one shot yield two moments over exactly the same frames.
    A covered fraction summed from raw spans would count those frames twice and could report a film
    as more than fully covered, which is the kind of number that makes a reader distrust the whole
    panel.

    truth.merge_spans does the merging rather than a private copy: it is the project's one span
    merge, it already uses the half-open convention every frame range here uses, and a second
    implementation is a second thing that can drift."""
    total = total_frames_of(sm) if total_frames is None else max(0, int(total_frames))
    spans = []
    for m in sm.get("moments") or []:
        span = moment_span(m, total)
        if span is not None:
            spans.append(span)
    return truth.merge_spans(spans)


def strip(sm, bins=DEFAULT_BINS):
    """PURE. One dict per column of the review screen's coverage strip.

    Each row carries: `index`, the column's `start_frame`/`end_frame`/`frames`, an explicit `empty`
    flag, the `categories` present, `max_severity`, `decided`/`pending` counts, the `total`
    number of moments touching the column and their `ids`.

    `total`/`decided`/`pending` is segmap.counts_by_bucket's vocabulary on purpose: a bin and a
    bucket are both "a subset of the moments, some of which are decided", and two names for one idea
    is how a caller ends up reading the wrong key off the wrong dict.

    `empty` is a field rather than an inference. "No categories and severity 0" already implies it,
    but the UI would have to recompute that per column in a draw loop, and any future field added to
    a row is a chance for a bin to look non-empty because it now has a key. Absence is the reading
    that matters most here, so it is stored, not derived.

    A moment marks EVERY column it spans, not the one holding its start frame. A 90-second moment
    covers fourteen columns, and drawing only the first would leave thirteen columns of flagged film
    looking unflagged — a false gap, which sends review time to the one place that certainly does not
    need it.

    The counts are per column and do not partition the film: a moment spanning three columns is
    counted in all three, because a column answers "what is here", not "how many moments exist". Sum
    them across the strip and you get more than len(moments), on purpose.

    An empty list comes back when the strip cannot be drawn honestly — no bins, or a film whose
    length is unknown. See the module docstring: a uniformly empty strip is a claim, and not one this
    module is entitled to make."""
    total = total_frames_of(sm)
    n = int(bins)
    if n <= 0 or total <= 0:
        return []

    rows = []
    for i in range(n):
        a, b = frames_for_bin(i, total, n)
        rows.append({"index": i, "start_frame": a, "end_frame": b, "frames": b - a,
                     "empty": True, "categories": [], "max_severity": 0,
                     "decided": 0, "pending": 0, "total": 0, "ids": []})

    for m in sm.get("moments") or []:
        span = moment_span(m, total)
        if span is None:
            continue
        found = bin_range(span[0], span[1], total, n)
        if found is None:
            continue
        severity = int(m.get("severity") or 0)
        category = m.get("category")
        mid = m.get("id")
        decided = (m.get("decision") or "pending") != "pending"
        for i in range(found[0], found[1] + 1):
            row = rows[i]
            row["empty"] = False
            row["total"] += 1
            row["max_severity"] = max(row["max_severity"], severity)
            if decided:
                row["decided"] += 1
            else:
                row["pending"] += 1
            if category is not None and category not in row["categories"]:
                row["categories"].append(category)
            if mid is not None and mid not in row["ids"]:
                row["ids"].append(mid)

    for row in rows:
        row["categories"] = _sort_categories(row["categories"])
    return rows


def gaps(sm, rate=None, min_seconds=DEFAULT_MIN_GAP_SECONDS):
    """PURE. The unflagged stretches, longest first, as {start_frame, end_frame, frames, seconds}.

    THE HEAD AND THE TAIL ARE GAPS. A film whose first flagged moment is at 40 minutes has a
    40-minute gap, and a film whose last moment ends 20 minutes before the credits has a 20-minute
    one. The naive implementation walks consecutive pairs of moments and reports the space between
    them, which produces neither — and those two are the likeliest places for a real miss to sit,
    because an opening and a closing act are exactly where a detector tuned on mid-film content has
    never been checked. The scan here starts at frame 0 and finishes at total_frames for that reason.

    A film with NO moments therefore returns one gap covering the whole runtime. That is the correct
    answer and an important one: it means either the film is clean or Pass 1 found nothing in it, the
    two cases are indistinguishable from here, and only scrubbing separates them.

    THE WHOLE-FILM GAP IS NEVER FILTERED BY `min_seconds`, the same exemption an unusable rate gets.
    INCIDENT (found by review 2026-09-23): it was filtered like any other hole, so a film shorter
    than the 60 s floor came back as [] — no unflagged stretches at all — while `density` still
    reported largest_gap_frames as the whole film and `anomalies` still said "no moments at all", and
    the module contradicted itself across its own three surfaces. The cutover is 1439 frames
    (60.018 s) at 24000/1001, so the 400-frame test clip that `frames_for_bin` names in its own
    docstring sat under it; the dashboard reaches this through the default at server.py:174 and the
    app hides the gap row entirely on an empty list, so on short clips the loudest finding this
    module can make was drawn as nothing at all. The floor exists to keep the ordinary spacing
    BETWEEN moments out of the list, and a film with nothing flagged in it has no such spacing.

    `rate` defaults to the map's own media.rate. When the rate is unusable, every `seconds` is None
    and `min_seconds` is NOT applied — the gaps are still returned, unfiltered and undated, because a
    list of stretches without durations is useful and an empty list would read as "no gaps", which is
    the failure mode this whole module is built against.

    Ranked longest first, ties broken by position, so the order is deterministic and the top of the
    list is where an hour of scrubbing buys the most."""
    total = total_frames_of(sm)
    if total <= 0:
        return []
    r = rate if rate is not None else (sm.get("media") or {}).get("rate")

    holes = []
    cursor = 0
    for a, b in flagged_spans(sm, total):
        if a > cursor:
            holes.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < total:
        holes.append((cursor, total))

    out = []
    for a, b in holes:
        seconds = timing.frames_to_seconds(b - a, r)
        # A hole spanning [0, total) means nothing was flagged anywhere in the film, which is the one
        # gap this module promises unconditionally. Everything narrower is ordinary spacing and the
        # floor still applies to it, even on a short film.
        whole_film = (a == 0 and b == total)
        if (not whole_film and seconds is not None and min_seconds is not None
                and seconds < float(min_seconds)):
            continue
        out.append({"start_frame": a, "end_frame": b, "frames": b - a,
                    "seconds": None if seconds is None else round(seconds, 3)})
    out.sort(key=lambda g: (-g["frames"], g["start_frame"]))
    return out


def density(sm, rate=None):
    """PURE. The summary line under the strip: how much was found, how much is left to decide, and
    how much of the film anything was found in at all.

    `covered_fraction` is computed from MERGED spans, so overlapping moments cannot push it above
    1.0, and it is the number that makes a strip honest at a glance: 4% coverage with 30 moments
    means 96% of the film has never been flagged by anything, whatever the moment count looks like.

    Unknowable values are None, never 0.0. A film with no rate has no moments-per-hour, and
    reporting 0.0 there would put a plausible number next to a real one and be believed. The same
    rule as truth.py's: a film with nothing to measure scores nothing, not zero."""
    total = total_frames_of(sm)
    r = rate if rate is not None else (sm.get("media") or {}).get("rate")
    moments = sm.get("moments") or []
    runtime = timing.frames_to_seconds(total, r) if total > 0 else None
    covered = sum(b - a for a, b in flagged_spans(sm, total))

    # The whole gap list, unfiltered: density describes the film, not the reporting floor, so a
    # film whose largest gap is under DEFAULT_MIN_GAP_SECONDS still has one. And a film with NO gap
    # reports 0, not None — a fully covered film is a measurement, while an unknown runtime is not.
    widest = gaps(sm, r, min_seconds=None) if total > 0 else []
    largest = widest[0] if widest else None
    no_gap_seconds = timing.frames_to_seconds(0, r) if total > 0 else None

    return {
        "moments": len(moments),
        "undecided": sum(1 for m in moments if (m.get("decision") or "pending") == "pending"),
        "total_frames": total,
        "runtime_seconds": None if runtime is None else round(runtime, 3),
        "moments_per_hour": (None if not runtime
                             else round(len(moments) * 3600.0 / runtime, 2)),
        "covered_frames": covered,
        "covered_seconds": timing.frames_to_seconds(covered, r) if r else None,
        "covered_fraction": (None if total <= 0 else round(covered / float(total), 4)),
        "largest_gap_frames": (None if total <= 0 else
                               (largest["frames"] if largest else 0)),
        "largest_gap_seconds": (largest["seconds"] if largest else no_gap_seconds),
    }


def anomalies(sm):
    """PURE. What this map does that the strip cannot draw honestly, as plain sentences.

    Every clamp in `moment_span` and every refusal in `strip` is silent by design — the strip has to
    draw something, and a draw loop is the wrong place to raise. This is where those decisions are
    reported instead, so a malformed map shows up as a line of text in the CLI rather than as a strip
    that merely looks slightly different from the one it should be.

    "No moments at all" is listed here too, and it is not an error. It is the finding with the
    highest consequence in the module: it means the whole film is one gap.

    EVERY PER-MOMENT LINE IS DERIVED FROM `moment_span`'s ACTUAL RETURN. INCIDENT (found by review
    2026-09-23): the lines were re-decided here from the raw frame numbers with independent `if`s, so
    they described clamps that had not happened. A moment at -300..-100 is DROPPED by the strip —
    the inverted-range fix runs before the negative clamp, so its end lands at 0 and nothing is drawn
    — and this function reported it as "clamped to frame 0", a claim of coverage at the head of the
    film, which is the one place a false claim of coverage costs most. An inverted moment starting
    past the end printed "so it still marks the strip" and "it has no column and is not drawn" about
    itself on consecutive lines. This is the module's only honest-reporting surface for a malformed
    map, so a line that mis-describes the outcome defeats the reason it exists."""
    out = []
    total = total_frames_of(sm)
    moments = sm.get("moments") or []

    if total <= 0:
        out.append("media.total_frames is unknown and no duration to derive it from, so no strip "
                   "can be drawn — a strip of empty bins would read as 'nothing was found in "
                   "this film'")
    if not moments:
        out.append("no moments at all: the whole film is one gap. That is a finding about Pass 1 "
                   "or about the film, not an empty result")

    # With no runtime there is no strip at all, so every moment would earn the same "not drawn" line
    # and a map with 200 moments would bury the one line above that explains why. The per-moment pass
    # only runs when there is a strip to be honest about.
    if total <= 0:
        return out

    for m in moments:
        mid = m.get("id") or "?"
        a = _frame_value(m, "start_frame")
        b = _frame_value(m, "end_frame")
        span = moment_span(m, total)

        if a is None:
            out.append("moment %s has no start_frame, so there is no frame to draw it at — it is "
                       "not drawn and its stretch will read as unflagged" % mid)
            continue
        if span is None:
            # The only two ways to lose a moment with a recorded start: it begins at or after the
            # end of the film, or its whole range lies before frame 0. A start inside the film
            # always survives, because b is clamped to at least a + 1.
            if a >= total:
                out.append("moment %s starts at %d, past the film's %d frames — it has no column "
                           "and is not drawn" % (mid, a, total))
            else:
                out.append("moment %s runs from %d to %d, entirely before the film — it has no "
                           "column and is not drawn" % (mid, a, 0 if b is None else b))
            continue

        if b is None:
            out.append("moment %s has no end_frame — drawn as the single frame %d, the one frame "
                       "its start is known to cover" % (mid, span[0]))
        elif b <= a:
            out.append("moment %s ends at %d before it starts at %d — clamped to the single frame "
                       "%d so it still marks the strip" % (mid, b, a, span[0]))
        if a < 0:
            out.append("moment %s starts at %d, before the film — clamped to frame 0" % (mid, a))
        if b is not None and b > total:
            out.append("moment %s ends at %d, past the film's %d frames — clamped to the end"
                       % (mid, b, total))
    return out


def text_strip(rows, empty="."):
    """PURE. The strip as one line of text: a digit per flagged column, `.` per unflagged one.

    The app draws the real strip. This exists because the empty stretches are the payload of the
    whole module and a list of 1080 dicts does not show them to a person reading a terminal, so the
    Pass 1 CLI can print one line that makes a 40-minute hole obvious. A space means the column
    covers no frames at all, which only happens when the strip is finer than the film."""
    out = []
    for row in rows or []:
        if not row.get("empty"):
            out.append(str(min(9, int(row.get("max_severity") or 0))))
        elif not row.get("frames"):
            out.append(" ")
        else:
            out.append(empty)
    return "".join(out)
