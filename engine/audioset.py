"""AudioSet events that corroborate a visual violence detection.

WHY AUDIO IS PART OF THE DECISION AT ALL. A visual probe on frames sampled at 2 fps cannot see a
muzzle flash — that is one to three frames — and cannot tell a staged fight from a wrestling match.
The audio can hear the gunshot but cannot tell a film's gunshot from a door slam. Requiring both to
agree is what keeps the review queue small enough that Adam will actually use it, and it is why
`fighting` carries needs_audio while `gore` does not: blood on screen is visible without a sound.

THE MODEL. mispeech/ced-base, Apache-2.0 for code AND weights, AudioSet mAP 50.0 against AST's 45.9
and PANNs Cnn14's 43.1, shipping an 86.9 MB ONNX beside the safetensors. Its ONNX takes a RAW
WAVEFORM, which is why no mel front end, librosa or numba appears anywhere in this project — and
numba is the package that would have pinned numpy below 2.6 permanently.

THE OUTPUT TENSOR IS CALLED `logits` AND IS NOT LOGITS. Measured 2026-09-23: it comes out in [0, 1]
with a sigmoid already applied inside the graph. Applying another one turns a gunshot probability of
0.00003 into 0.5000 — above any sensible threshold — so every second of a sitcom would corroborate
gunfire. The name is wrong; the values are probabilities; nothing here applies an activation.

WINDOWING, measured. CED was trained on 10-second clips and accepts any length, but its scores
degrade as the window shrinks: on the same speech, 10 s / 5 s / 3 s / 2 s all returned Speech at
0.77-0.78, 1 s returned 0.60 and 0.5 s returned 0.21. So 2 seconds is the shortest window that still
means what it says, and a 1-second hop gives 1-second resolution — ample against visual spans built
from 2 fps samples. Cost: 0.0126 s per window, so a two-hour film scores in 1.5 minutes.

ATTRIBUTION. The AudioSet ontology is CC-BY-SA-4.0 — ShareAlike, not plain CC-BY — and CED ships all
527 display names, so the obligation attaches whatever classifier is used. See ATTRIBUTION.md.
"""

SAMPLE_RATE = 16000          # f_max is 8000 in the model's own config, i.e. Nyquist at 16 kHz
WINDOW_SECONDS = 2.0         # the shortest window whose scores still hold up (measured)
HOP_SECONDS = 1.0

# AudioSet class ids, read from mispeech/ced-base's own config.json id2label, never guessed.
# Grouped by what they corroborate. The grouping is conservative: a siren or a baby crying says
# something is happening but not that it is violent, so neither is here.
GUNFIRE = {426: "Explosion", 427: "Gunshot", 428: "Machine gun", 429: "Fusillade",
           430: "Artillery fire", 431: "Cap gun"}
IMPACT = {443: "Shatter", 467: "Slap", 469: "Smash", 470: "Breaking", 472: "Whip"}
DISTRESS = {8: "Shout", 11: "Yell", 12: "Battle cry", 14: "Screaming", 25: "Wail"}

# Fireworks (432) is deliberately EXCLUDED even though it is acoustically close to gunfire: a
# celebration scene is exactly the false positive that would make this feel broken, and the visual
# side cannot be relied on to veto it.

# What each concept in concepts.py will accept as corroboration.
CORROBORATES = {
    "fighting": dict(list(GUNFIRE.items()) + list(IMPACT.items()) + list(DISTRESS.items())),
    "gore": dict(list(DISTRESS.items())),
}

# A single window above this is enough to corroborate, because the visual side has already had to
# fire independently — this is the second of two votes, not a detector in its own right. It is
# deliberately low for the same reason the nudity floors are: the cost of a false corroboration is a
# review card, and the cost of a missed one is an unmasked scene.
THRESHOLD = 0.20


def label_name(class_id):
    """PURE. The display name for an id in any of the groups here, or None."""
    for group in (GUNFIRE, IMPACT, DISTRESS):
        if int(class_id) in group:
            return group[int(class_id)]
    return None


def window_frames(window_index, rate, hop_seconds=HOP_SECONDS, window_seconds=WINDOW_SECONDS):
    """PURE. (start_frame, end_frame) in VIDEO frames for one audio window.

    Converted through the video's rational rate, so an audio window and a visual span are expressed
    in the same units and can be intersected without either side rounding independently."""
    import timing
    r = timing.parse_rate(rate)
    if r is None:
        return None
    start_s = window_index * float(hop_seconds)
    end_s = start_s + float(window_seconds)
    return (int(start_s * float(r)), max(1, int(round(end_s * float(r)))))


def spans_for(concept, matrix, rate, threshold=THRESHOLD, hop_seconds=HOP_SECONDS,
              window_seconds=WINDOW_SECONDS):
    """PURE. Merged [(start_frame, end_frame)] where this concept's events are heard.

    `matrix` is [windows][527] of PROBABILITIES — see the module docstring about the tensor's name.
    Any one of the concept's ids clearing the threshold marks the window: these are alternatives
    (a gunshot OR a scream OR breaking glass), not a conjunction."""
    import truth as truth_mod
    ids = CORROBORATES.get(concept) or {}
    if not ids:
        return []
    # `matrix if matrix is not None else []`, never `matrix or []`: this is a numpy array and
    # its truthiness raises "The truth value of an array with more than one element is ambiguous".
    rows = [] if matrix is None else matrix
    out = []
    for w, row in enumerate(rows):
        if any(float(row[i]) >= threshold for i in ids if i < len(row)):
            fr = window_frames(w, rate, hop_seconds, window_seconds)
            if fr:
                out.append(fr)
    return truth_mod.merge_spans(out)


def heard_in(concept, matrix, threshold=THRESHOLD):
    """PURE. {label_name: peak_probability} for the events that fired, for the review card.

    The card says WHY a moment is there. "corroborated by audio" is not a reason; "Gunshot 0.74" is,
    and it is what lets Adam dismiss a wrong one in one glance instead of scrubbing the clip."""
    ids = CORROBORATES.get(concept) or {}
    rows = [] if matrix is None else matrix
    peak = {}
    for row in rows:
        for i, name in ids.items():
            if i < len(row):
                v = float(row[i])
                if v >= threshold:
                    peak[name] = max(peak.get(name, 0.0), v)
    return dict(sorted(peak.items(), key=lambda kv: -kv[1]))
