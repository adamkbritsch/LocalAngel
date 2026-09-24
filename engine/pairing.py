"""Pairing a mask with a mute: silence the sound of the thing that was blacked out, and nothing else.

THE RULE, user-dictated 2026-09-23, in the order the decisions were made:

  1. NOTHING IS EVER MUTED ON AUDIO EVIDENCE ALONE unless it is language. A gunshot heard in an
     unmasked scene stays audible. A mute here always requires an APPROVED VISUAL MASK to hang off,
     which is what stops the tool from silencing every gunfight in an action film.
  2. A masked moment becomes mute-eligible when most of the picture is actually gone — over 80% of
     the frame — or when it is a sex scene, whatever its area.
  3. Inside an eligible moment, only the AUDIO EVENT is muted, not the span. A gunshot is one to
     three seconds; the scene around it keeps its dialogue, its score and its room tone. That was the
     spec's founding promise — cover the region while dialogue and story continue — and muting a
     whole masked scene would quietly break it.
  4. Approving the mask approves the mute. The review card says so and names what it heard, so a
     single keystroke is never a surprise.

THE ONE PLACE I HAD TO DECIDE RATHER THAN BE TOLD, stated here so it is easy to overrule. Rule 3
assumes there is a discrete event to point at. For gunfire and impacts there is. For a sex scene there
is not: the sound IS the scene, spread across its whole length, and CED has no class for it. So a
`sexual` moment mutes its whole masked span while a violence moment mutes only the event windows
inside it. That reading takes "if it's a sex scene, then it should mute it" at face value — `it` being
the scene — and keeps the surgical behaviour where a surgical target exists.

A NUDITY BLACKOUT MUTES NOTHING, and that follows from the rules rather than being an exception.
Nudity has no sound of its own, so there is no corroborating event inside it to mute, so rule 3 finds
nothing and the span is left alone. Silencing a minute of dialogue because a body was on screen would
be the worst trade in the tool.

RESOLUTION IS ONE SECOND, and that is CED's, not a choice made here: its scores collapse below a
two-second window (measured 0.78 at 2 s against 0.21 at 0.5 s) and it hops by one. So a muted gunshot
takes two to four seconds of audio with it, and any dialogue inside those seconds goes too. At this
resolution that is unavoidable, and it is the reason the eligibility bar is "most of the picture is
gone" rather than "anything masked".
"""

import audioset
import truth as truth_mod

# Over this share of the frame and the picture is effectively gone, so its sound can go too.
MUTE_AREA_THRESHOLD = 0.80

# Categories whose sound IS the content, muted across the whole masked span rather than per event.
WHOLE_SPAN_CATEGORIES = ("sexual",)

# Categories that never mute, because they make no sound.
SILENT_CATEGORIES = ("nudity",)


def masked_area(track):
    """PURE. The largest share of the frame this track ever covers, 0..1.

    PEAK rather than mean, matching tracks.should_escalate: a moment that blacks out the frame for a
    second is one where the picture went away, even if its average is small."""
    if not track:
        return 0.0
    if track.get("escalated_to_blackout"):
        return 1.0
    keys = track.get("keyframes") or []
    if not keys:
        return 0.0
    return max(float(k.get("w") or 0.0) * float(k.get("h") or 0.0) for k in keys)


def eligible(moment, track):
    """PURE. (ok, reason). May this masked moment mute anything at all?

    Reported with a reason because the review card has to be able to say why it is about to silence
    something — and, more often, why it is not."""
    category = moment.get("category")
    if category == "language":
        return False, "language is muted on its own terms, not by pairing"
    area = masked_area(track)
    if category in WHOLE_SPAN_CATEGORIES:
        return True, "a sex scene mutes whatever its masked area"
    if area > MUTE_AREA_THRESHOLD:
        return True, "%.0f%% of the frame is blacked out, so its sound goes with it" % (area * 100)
    return False, ("only %.0f%% of the frame is masked (needs over %.0f%%), so the sound stays"
                   % (area * 100, MUTE_AREA_THRESHOLD * 100))


def event_windows(moment, audio_events, rate, threshold=audioset.THRESHOLD):
    """PURE. [(start_frame, end_frame)] inside this moment where a corroborating event was heard.

    `audio_events` is the stored per-window evidence Pass 1 wrote onto the moment:
    [[window_index, label_id, probability], ...]. Stored rather than recomputed because Pass 2 reads
    the map and nothing else — Pass 1's audio matrix is long gone by the time a film is rendered."""
    lo, hi = int(moment["start_frame"]), int(moment["end_frame"])
    concept = moment.get("label")
    ids = audioset.CORROBORATES.get(concept)
    if ids is None:
        # Not a concept with a corroboration table (a nudity label, say). Accept any event the
        # detector bothered to record for this moment; Pass 1 only records relevant ones.
        ids = {}
    out = []
    for row in audio_events or []:
        try:
            w, cid, p = int(row[0]), int(row[1]), float(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        if p < threshold:
            continue
        if ids and cid not in ids:
            continue
        span = audioset.window_frames(w, rate)
        if not span:
            continue
        a, b = max(span[0], lo), min(span[1], hi)
        if b > a:
            out.append((a, b))
    return truth_mod.merge_spans(out)


def paired_mutes(moment, track, rate, threshold=audioset.THRESHOLD):
    """PURE. (spans, reason) — the frame ranges to silence for this approved masked moment.

    Empty spans with a reason is the normal, expected answer: most masked moments mute nothing."""
    ok, why = eligible(moment, track)
    if not ok:
        return [], why
    if moment.get("category") in WHOLE_SPAN_CATEGORIES:
        a, b = int(moment["start_frame"]), int(moment["end_frame"])
        return [(a, b)], why + " (whole span: the sound is the scene, so there is no event to isolate)"
    spans = event_windows(moment, moment.get("audio_events_in_span"), rate, threshold)
    if not spans:
        return [], why + ", but nothing audible was heard inside it"
    return spans, why


def describe(moment, track, rate, threshold=audioset.THRESHOLD):
    """PURE. What the review card should say about muting, or None when there is nothing to say.

    A single keystroke that also silences something must never be a surprise, so the card names the
    event and its confidence rather than saying "will also mute"."""
    spans, why = paired_mutes(moment, track, rate, threshold)
    if not spans:
        return None
    heard = []
    for row in moment.get("audio_events_in_span") or []:
        try:
            cid, p = int(row[1]), float(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        if p >= threshold:
            name = audioset.label_name(cid)
            if name:
                heard.append((name, p))
    heard.sort(key=lambda kv: -kv[1])
    seconds = 0.0
    import timing
    r = timing.parse_rate(rate)
    if r:
        seconds = sum((b - a) / float(r) for a, b in spans)
    label = ", ".join("%s %.2f" % (n, p) for n, p in heard[:3]) or "the whole masked span"
    return {"spans": [list(s) for s in spans], "seconds": round(seconds, 2),
            "heard": label, "reason": why,
            "summary": "also mutes %.1fs (%s)" % (seconds, label)}
