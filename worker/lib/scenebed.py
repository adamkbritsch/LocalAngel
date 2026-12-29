"""A muted sex scene's own background: everything in its sound but the people.

WHY (decided 2026-12-28: of such a scene's sound the people go, and the background stays). Until
then such a scene was plain silence from end to end, the score and the room with it.

THREE STEPS, and the third is why the first two can be believed:
  1. the separation model takes the voices out (separator.py): speech, and with it breathing
     and moaning, which it files as voice;
  2. a listener that names sounds (CED, AudioSet's 527 classes) hears what is left, two
     seconds at a time. Kissing, a slap, a creaking bed are no voice and stay behind;
  3. any stretch where it names a sound a person or a bed makes (BODY) is thrown away and
     replaced by the texture of the background either side (fillcore), like a muted word.
MEASURED 2026-12-28 on four scenes of Pulp Fiction (442 s): seconds in which a body sound is
heard over HEARD, 302 before and 15 after step 1; what the model could still find of a voice
in the rest was 37 to 42 dB under the voice it took out; and whisper read nothing in it but
the "Thank you" it makes of silence. The music under the third scene came through whole.

A swear word inside the scene is not in the sound this is given (soundfill decodes it through
the word mutes), so the rule for those holds here too: nothing that plays while the word is
said is ever used.
"""

import numpy as np

import fillcore
import roomtone

# AudioSet class ids, from mispeech/ced-base's own config.json (id2label), never guessed: every
# sound of a voice, a mouth, breath or skin, and the ones a bed makes. NOT singing (27 to 37):
# the model takes a singer out with the other voices, and a horn or a string left behind reads
# as "Chant". Not a heartbeat (64, 65), which is what a bass drum reads as.
BODY = tuple(range(0, 27)) + tuple(range(38, 51)) + (54, 55, 56, 79, 361, 446, 447, 467, 472,
                                                      476, 486)
# Door, Slam, Knock, Thump, Thunk: heard once it is the story's, heard over and over in a sex scene
# it is the bed against the wall.
BED, BED_HEARD = (354, 358, 359, 460, 461), 0.15
BED_TIMES, BED_WITHIN = 4, 8          # this many windows of so many in a row
# Animals with a voice (Dog to Whimper, Cat to Meow, Caterwaul, Moo, Pig to Quack, Roar, Bird to
# Hoot). Not Hiss, which is a radiator, and no insect. One the film itself is never as surely heard to
# have in the scene is the last of a person's voice: MEASURED on Pulp Fiction, an owl at 0.23 and a
# bird at 0.24, where the film's own sound, all of it people, read "Bird" 0.10 at the most.
CREATURES = (74, 75, 76, 77, 78, 80, 81, 82, 83, 85, 91) + tuple(range(93, 106)) + (109, 110) + tuple(range(111, 121))
CREATURE_HEARD = 0.15
# Low on purpose: what it costs to be wrong is two seconds of texture in place of the real room.
HEARD = 0.10
WINDOW_S, HOP_S = 2.0, 1.0            # audio_events' own, the shortest whose scores hold up
# How often in HOP_S the listener begins anew (`attend`). What it names hangs on where a window begins:
# MEASURED on 82 s of Pulp Fiction, made with windows on whole seconds and heard on those: nobody left;
# heard from other beginnings: whispering at 0.32 and talk at 0.29.
STARTS = 4
UNHEARD_S = 0.05                      # and less of its end than this is left out
LISTEN_RATE = 16000

# Speech, a man's, a woman's, a child's, Conversation, Narration: with this much of it left in a
# line's background, the film's own line is not gone (lift).
TALK, TALK_HEARD = (0, 1, 2, 3, 4, 5), 0.30
STILL_TALKING = "the film's own line is still heard in its background"

# A voice the model could still find in what it left, against the voice it took out.
LEFT_DB = -25.0
LEFT_FLOOR_DB = -60.0                 # and never a complaint about a room this quiet

CONTEXT_S = 3.0                       # film either side of a scene, for the model to go by
LONGEST_S = 40.0                      # separated at once
BLEND_S = 0.1                         # one stretch turns into the next over this
PIECE_S = 8.0                         # a scene is proven, or given up on, this much at a time
SHORTEST_S = 0.25                     # and nothing shorter than this is kept
# Texture stands in for a moment, not for a scene: it is drawn from the three seconds either
# side, and where the model failed for longer than this those hold what it failed on.
LONGEST_FILL_S = 12.0

# The model takes much of the room away with the people: MEASURED on two scenes of Pulp Fiction,
# what it left lay 12 dB under the film's own room, and a scene then sounds switched off. What is
# missing is put back as steady noise (_room_lost), up to ROOM_DB under the film's own, so where the
# model left the room alone nothing is added; and never louder than ROOM_LOUDEST_DB a speaker.
ROOM_DB, ROOM_LOUDEST_DB = -3.0, -45.0
ROOM_EVERY_S, ROOM_REACH_S, ROOM_STEP_S = 5.0, 10.0, 0.25

# What the model leaves of a voice. MEASURED on Pulp Fiction: a moan's own pitch 22 dB under it and
# 25 dB over the room; the listener has no name for that, and said owl and pigeon (_gated).
LEAK_DB, GATE_N = -12.0, 4096


def _db(x):
    x = np.asarray(x, dtype=np.float64)
    return 10.0 * np.log10(float((x ** 2).mean()) + 1e-20) if x.size else -200.0


def merged(spans):
    """PURE. The spans in order, overlapping and touching ones joined."""
    out = []
    for a, b in sorted((int(a), int(b)) for a, b in spans if b > a):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def without(span, holes):
    """PURE. What is left of `span` once every one of `holes` is taken out of it."""
    lo, hi = span
    out = []
    for a, b in merged(holes):
        if b <= lo or a >= hi:
            continue
        if a > lo:
            out.append((lo, a))
        lo = max(lo, b)
    if hi > lo:
        out.append((lo, hi))
    return out


def silences(x, shortest):
    """PURE. The runs of exact silence on every speaker of [C, T] that last `shortest` samples:
    the words that were muted before this was handed over."""
    quiet = np.concatenate(([False], ~np.asarray(x).any(axis=0), [False]))
    edge = np.flatnonzero(quiet[1:] != quiet[:-1])
    return [(int(a), int(b)) for a, b in zip(edge[::2], edge[1::2]) if b - a >= shortest]


def pieces(span, holes, longest, shortest):
    """PURE. `span` without its holes, in stretches no longer than `longest`."""
    out = []
    for a, b in without(span, holes):
        if b - a < shortest:
            continue
        n = max(1, int(np.ceil((b - a) / float(longest))))
        at = [a + (b - a) * k // n for k in range(n + 1)]
        out += list(zip(at[:-1], at[1:]))
    return out


def for_listening(mono, rate):
    """PURE. `mono` at the listener's 16 kHz. A film's track is 48 kHz: every third sample of
    it once nothing above 7.4 kHz is left (a windowed sinc; the worker has no scipy)."""
    if rate == LISTEN_RATE:
        return np.asarray(mono, dtype=np.float32)
    step, odd = divmod(int(rate), LISTEN_RATE)
    if odd or step < 1:
        raise ValueError("a scene is listened to at %d Hz and this is %d" % (LISTEN_RATE, rate))
    t = np.arange(-48 * step, 48 * step + 1)
    cut = 0.92 / step
    taps = cut * np.sinc(cut * t) * np.hanning(len(t))
    size = 1
    while size < len(mono) + len(taps):
        size *= 2
    out = np.fft.irfft(np.fft.rfft(mono, size) * np.fft.rfft(taps, size), size)
    half = len(taps) // 2
    return out[half:half + len(mono)][::step].astype(np.float32)


def attend(tag, mono, rate):
    """[windows, 527], one every HOP_S / STARTS from the start of `mono`: `tag`'s answers from STARTS
    beginnings, in order, and the end of it (to_end)."""
    parts = [np.asarray(tag(mono, rate))]
    for k in range(1, STARTS):
        rest = mono[int(k * HOP_S * rate / STARTS):]
        if len(rest) >= WINDOW_S * rate:
            parts.append(np.asarray(tag(rest, rate)))
    return to_end(tag, mono, rate, np.stack([parts[k][w] for w, k in sorted((w, k) for k, p in enumerate(parts) for w in range(len(p)))]),
                  HOP_S / STARTS)


def to_end(tag, mono, rate, m, hop=HOP_S):
    """`m`, the listener's windows of `mono`, `hop` seconds apart, and after them one that ends where `mono` does, when
    the last of them does not (UNHEARD_S). FOUND 2026-12-29: a shot in the last half second of a black screen was heard by
    nobody and played on. Its place in the order says a little later than it begins; the last window speaks to the end."""
    if len(mono) - ((len(m) - 1) * hop + WINDOW_S) * rate < UNHEARD_S * rate:
        return m
    return np.concatenate((m, np.asarray(tag(mono[-int(WINDOW_S * rate):], rate))[:1]))


def body_spans(matrix, rate, n, heard=HEARD, body=BODY, hop=HOP_S):
    """PURE. Where in `n` samples a body sound was named, from CED's [windows, 527], `hop` seconds
    apart. The last one speaks for what comes after it too: nobody listens to that."""
    m = np.asarray(matrix, dtype=np.float64)
    if m.ndim != 2 or not len(m):
        return []
    hit = m[:, list(body)].max(axis=1) >= heard
    return merged([(int(k * hop * rate), n if k == len(m) - 1 else min(n, int((k * hop + WINDOW_S) * rate)))
                   for k in np.flatnonzero(hit)])


def bed_spans(matrix, rate, n):
    """PURE. Where knocking goes on, in `n` samples; the last window speaks for what comes after it."""
    m = np.asarray(matrix, dtype=np.float64)
    hit = np.flatnonzero(m[:, list(BED)].max(axis=1) >= BED_HEARD) if len(m) else []
    some = set()
    for i in range(len(hit) - BED_TIMES + 1):
        if hit[i + BED_TIMES - 1] - hit[i] < BED_WITHIN:
            some.update(int(k) for k in hit[i:i + BED_TIMES])
    return merged([(int(k * HOP_S * rate), n if k == len(m) - 1 else
                    min(n, int((k * HOP_S + WINDOW_S) * rate))) for k in some])


def split_long(x, rate, pairs, split):
    """(bed, voice) of [C, T], a stretch at a time, each with sound either side of it to go by
    and turned into the next over BLEND_S: a whole scene at once would not fit in memory."""
    n = x.shape[1]
    step, ctx, blend = int(LONGEST_S * rate), int(CONTEXT_S * rate), int(BLEND_S * rate)
    bed, voice, weight = np.zeros(x.shape), np.zeros(x.shape), np.zeros(n)
    for a in range(0, n, step):
        b = min(n, a + step)
        lo, hi = max(0, a - ctx), min(n, b + ctx)
        got = split(x[:, lo:hi], rate, pairs)
        env = np.ones(b - a)
        w_lo, w_hi = a, b
        if a > 0:
            w_lo = a - blend
            env = np.concatenate((np.linspace(0.0, 1.0, blend, endpoint=False), env))
        if b < n:
            env[-blend:] = np.linspace(1.0, 0.0, blend, endpoint=False)
        for out, part in zip((bed, voice), got):
            out[:, w_lo:w_hi] += np.asarray(part)[:, w_lo - lo:w_hi - lo] * env
        weight[w_lo:w_hi] += env
    weight[weight == 0] = 1.0
    return bed / weight, voice / weight


def _ground_db(x, rate):
    """PURE. How loud [C, T] is between its sounds: the quietest fifth of its 20 ms steps."""
    n = int(0.02 * rate)
    p = (x[:, :x.shape[1] // n * n] ** 2).mean(axis=0).reshape(-1, n).mean(axis=1)
    return 10 * np.log10(float(np.quantile(p, roomtone.QUIET)) + 1e-20) if len(p) else -200.0


def faded(x, spans, rate):
    """`x` with every span silent and the sound either side of it brought down to it, in place."""
    f = max(1, int(fillcore.FADE_S * rate))
    down = 0.5 + 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
    for a, b in spans:
        x[:, a:b] = 0.0
        k = min(f, a)
        if k:
            x[:, a - k:a] *= down[-k:]
        k = min(f, x.shape[1] - b)
        if k:
            x[:, b:b + k] *= down[::-1][:k]
    return x


def lift(x, rate, names, span, split, tag):
    """([C, T], holes, info): the stretch [lo, hi) of a scene that PLAYS without its voices, for a
    line that is said again (the word muted in it is a clean one there), silent outside it. It
    turns over from the film and back inside the stretch. ValueError when a voice is still heard
    in what is left: the same words twice, one of them the film's, is worse than the mute."""
    pairs, _alone, _front = fillcore.pairing(names)
    lo, hi = span
    words = silences(x, int(0.01 * rate))
    bed, voice = split_long(x, rate, pairs, split)
    _again, left = split_long(bed, rate, pairs, split)
    full = [i for i, name in enumerate(names) if name != "LFE"] or list(range(len(names)))
    for a, b in pieces((lo, hi), words, int(WINDOW_S * rate), 1):
        still = _db(left[full, a:b])
        if still > LEFT_FLOOR_DB and still > _db(voice[full, a:b]) + LEFT_DB:
            raise ValueError(STILL_TALKING)
    f = min(max(1, int(fillcore.FADE_S * rate)), (hi - lo) // 2)
    w = np.ones(hi - lo)
    w[:f] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
    w[-f:] = w[:f][::-1]
    new = np.zeros(x.shape)
    new[:, lo:hi] = x[:, lo:hi] * (1.0 - w) + bed[:, lo:hi] * w
    for a, b in words:
        bed[:, a:b] = new[:, a:b] = 0.0
    reach = int(WINDOW_S * rate / 2)
    heard = attend(tag, bed[full, max(0, lo - reach):hi + reach].mean(axis=0), rate)
    if heard[:, list(TALK)].max() >= TALK_HEARD:
        raise ValueError(STILL_TALKING)
    return new, [(max(lo, a), min(hi, b)) for a, b in words if b > lo and a < hi], {
        "seconds": round((hi - lo) / float(rate), 2), "bed_db": round(_db(bed[full, lo:hi]), 1),
        "voice_db": round(_db(voice[full, lo:hi]), 1)}


def _even(p):
    """PURE. A spectrum without its peaks, which are a voice's pitches or a hum: the lower third of
    what lies round each pitch."""
    at = np.unique(np.round(np.geomspace(1, len(p) - 1, 160)).astype(int))
    low = []
    for k in at:
        near = p[max(0, k - max(12, k // 8)):k + max(12, k // 8) + 1]
        low.append(np.partition(near, len(near) // 3)[len(near) // 3])
    return np.exp(np.interp(np.arange(len(p)), at, np.log(np.maximum(low, fillcore.FLOOR))))


def _gated(x, bed, voice, span, words, rate):
    """`bed` without the last of the voices, in the scene `span`: what is left at a pitch and a
    moment where the voice taken out was LEAK_DB louder is the voice's, not the room's, and is
    brought down to the room there. Elsewhere it is what it was, to the sample. Changes `bed` a
    speaker at a time: a scene is 400 MB, and is here five times over already."""
    lo, hi = span
    n, h, reach = GATE_N, GATE_N // 4, int(ROOM_REACH_S * rate)
    sharp = np.hanning(n + 1)[:-1]                           # a loud pitch must not raise the room beside it
    win, first, every = np.sqrt(sharp), max(0, lo - n + h), int(ROOM_EVERY_S * rate) // h * h
    parts = []
    for at in range(first, hi, every):
        rows = [s for s in range(max(first, at - reach), min(x.shape[1] - n, at + reach) + 1, int(ROOM_STEP_S * rate))
                if not any(s < b and a < s + n for a, b in words)]
        frames = [s for s in range(at, min(hi, at + every), h) if s + n <= x.shape[1]]
        if len(rows) >= roomtone.ENOUGH and frames:
            parts.append((rows, frames))
    for c in range(len(bed)):
        taken = np.zeros(bed.shape[1])
        for rows, frames in parts:
            v = np.abs(np.array([np.fft.rfft(voice[c, s:s + n] * win) for s in frames])) ** 2
            if v.max() * 2.0 / (n * n) < 1e-9:                # nobody on this speaker
                continue
            b = np.array([np.fft.rfft(bed[c, s:s + n] * win) for s in frames])
            p = np.abs(b) ** 2
            v[:, 1:-1] = np.maximum(v[:, 1:-1], np.maximum(v[:, :-2], v[:, 2:]))
            quiet = np.quantile(np.array([np.abs(np.fft.rfft(x[c, s:s + n] * sharp)) ** 2 for s in rows]), roomtone.QUIET, axis=0)
            floor = _even(quiet / roomtone.UNDER_MEAN) * float((win ** 2).sum() / (sharp ** 2).sum())
            leak = (p < v * 10.0 ** (LEAK_DB / 10.0)) & (p > floor)
            if not leak.any():
                continue
            off = b * np.where(leak, 1.0 - np.sqrt(floor / np.maximum(p, fillcore.FLOOR)), 0.0)
            for s, y in zip(frames, off):
                taken[s:s + n] += np.fft.irfft(y, n) * win * 0.5
        bed[c] -= taken
    return bed


def _room_lost(x, bed, span, words, rate, seed, key):
    """PURE. [C, T]: steady noise for what of the film's room (`x`) is missing from `bed` in the
    scene `span`. A pitch at its quietest over some seconds is the room (roomtone.py); no wave of
    the film is in it, and the time of a muted word is never measured."""
    lo, hi = span
    out, n = np.zeros(x.shape), fillcore.N
    starts = [s for s in range(lo, hi - n + 1, int(ROOM_STEP_S * rate)) if not any(s < b and a < s + n for a, b in words)]
    if len(starts) < roomtone.ENOUGH:
        return out
    mid = np.array(starts) + n // 2
    at = np.arange(lo, hi + int(ROOM_EVERY_S * rate), int(ROOM_EVERY_S * rate))
    near = [np.argsort(abs(mid - t), kind="stable")[:max(roomtone.ENOUGH, int((abs(mid - t) <= ROOM_REACH_S * rate).sum()))]
            for t in at]
    quiet = lambda p, rows: _even(np.quantile(p[rows], roomtone.QUIET, axis=0) / roomtone.UNDER_MEAN)
    for c in range(len(x)):
        film, kept = fillcore.power(x[c], starts), fillcore.power(bed[c], starts)
        gains = []
        for rows in near:
            p = np.maximum(0.0, quiet(film, rows) * 10.0 ** (ROOM_DB / 10.0) - quiet(kept, rows))
            over = roomtone.level_db(p) - ROOM_LOUDEST_DB
            gains.append(np.sqrt(p / fillcore.WSUM) * 10.0 ** (-max(0.0, over) / 20.0))
        if not np.any(gains):
            continue
        rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, int(key), c, 11])
        noise, h = rng.standard_normal(hi - lo + 2 * n), fillcore.H
        y, norm = np.zeros(len(noise)), np.zeros(len(noise))
        for s in range(0, len(noise) - n + 1, h):
            u = min(max(0.0, (s - n // 2) / (ROOM_EVERY_S * rate)), len(gains) - 1.0)
            k = min(int(u), len(gains) - 2)
            g = gains[k] * (1.0 - (u - k)) + gains[k + 1] * (u - k)
            y[s:s + n] += np.fft.irfft(np.fft.rfft(noise[s:s + n] * fillcore.WIN) * g, n) * fillcore.WIN
            norm[s:s + n] += fillcore.WIN ** 2
        out[c, lo:hi] = (y / np.maximum(norm, 1e-9))[n:n + hi - lo]
    return out


def make(x, rate, names, scene, split, tag, seed=0, key=0, body=BODY, bed=True):
    """(bed [C, T], voice [C, T], holes, info) for the scene [lo, hi) of the window `x`.

    `bed` is silent outside the scene and comes up from nothing at its edges.
    `x` is the film's sound with its muted words silent; `split(x, rate, pairs)` is the
    separation model and `tag(mono, rate)` the listener's [windows, 527], asked for the sounds
    `body`, and for knocking that goes on (`bed`: this is a sex scene). `holes` are the
    stretches of the scene that carry nothing and must stay silent: its muted words, and
    anything of a body that no background was near enough to stand in for."""
    pairs, _alone, front = fillcore.pairing(names)
    n = x.shape[1]
    lo, hi = scene
    words = silences(x, int(0.01 * rate))
    in_bed, (bed, voice) = bed, split_long(x, rate, pairs, split)
    bed = _gated(x, bed, voice, (lo, hi), words, rate)
    _again, left = split_long(bed, rate, pairs, split)
    for a, b in words:
        bed[:, a:b] = 0.0
    full = [i for i, name in enumerate(names) if name != "LFE"] or list(range(len(names)))

    strange = []

    def heard(also=0.0):
        m, step = attend(tag, (bed + also)[full, lo:hi].mean(axis=0), rate), HOP_S / STARTS
        if not strange and len(m) and m[:, list(CREATURES)].max() >= CREATURE_HEARD:
            film = attend(tag, x[full, lo:hi].mean(axis=0), rate)
            strange.append([c for c in CREATURES if film[:, c].max() < CREATURE_HEARD])
        theirs = body_spans(m, rate, hi - lo, CREATURE_HEARD, strange[0], step) if strange and strange[0] else []
        return [(lo + a, lo + b) for a, b in merged(
            body_spans(m, rate, hi - lo, body=body, hop=step) + theirs
            + (bed_spans(m[::STARTS], rate, hi - lo) if in_bed else []))]
    noisy = heard()
    for a, b in pieces((lo, hi), words, int(WINDOW_S * rate), 1):
        still = _db(left[full, a:b])
        if still > LEFT_FLOOR_DB and still > _db(voice[full, a:b]) + LEFT_DB:
            noisy.append((a, b))
    noisy = [p for s in merged(noisy) for p in without(s, words)]
    faded(bed, merged(words + noisy), rate)
    clear, holes = merged(words + noisy), list(words)
    for a, b in noisy:
        fill = None
        if b - a <= LONGEST_FILL_S * rate:
            fill, _parts = fillcore.fill_gap(bed, bed, np.zeros((len(front), n)), a, b, clear,
                                             rate, seed, key=key + a)
        if fill is None or not np.isfinite(fill).all():
            holes.append((a, b))
        else:
            bed[:, a:b] = fill
    # Heard once more as it will play. Where somebody is heard in the room put back and what the
    # model left together, the emptier of the two between its sounds is not the background, and
    # goes. If that does not help, or somebody is heard only then, the room is left out. What still
    # sounds like somebody goes silent, no further try: the texture was made from the background
    # round it, so that has it too.
    back = _room_lost(x, bed, (lo, hi), words, rate, seed, key)
    faded(back, merged(holes), rate)
    still = heard(back)
    if still and back.any():
        k = int(fillcore.FADE_S * rate) + 1
        thin = [(a, b) for a, b in still if _ground_db(bed[full, a:b], rate) < _ground_db(back[full, a:b], rate)]
        if thin:
            had = [(max(0, a - k), bed[:, max(0, a - k):b + k].copy()) for a, b in thin]
            faded(bed, thin, rate)
            again = heard(back)
            for (a, b), (at, was) in zip(thin, had):
                if any(p < b and a < q for p, q in again):
                    bed[:, at:at + was.shape[1]] = was
                else:
                    still.remove((a, b))
            still = merged(still + again)
        still = heard(faded(back, still, rate)) if still else []
    bed = bed + back
    holes += still
    faded(bed, merged(holes + [(0, lo), (hi, n)]), rate)
    inside = [(max(lo, a), min(hi, b)) for a, b in merged(holes) if b > lo and a < hi]
    return bed, voice, inside, {"seconds": round((hi - lo) / float(rate), 2),
                                "replaced": round(sum(b - a for a, b in noisy) / float(rate), 2),
                                "silent": round(sum(b - a for a, b in inside) / float(rate), 2),
                                "bed_db": round(_db(bed[full, lo:hi]), 1),
                                "voice_db": round(_db(voice[full, lo:hi]), 1)}
