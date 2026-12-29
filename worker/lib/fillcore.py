"""The sound that goes where a muted word was: made from the film either side of it, never
from the word's own time.

WHY THIS EXISTS. A muted word is plain silence on every speaker, and the room, the traffic
and the score drop out with it for a second (decided 2026-12-27: it is filled
in from the sound round it, and nothing that plays at the time of the word is ever used). This module is the numbers of that fill; `run_fill.py` holds the model
and the file.

WHAT A FILL IS. A steady texture with the colour of the film's background just before the
word, turning into the colour of its background just after: noise shaped to a spectrum,
with no phase of the film in it. It cannot carry a syllable, an echo or a beat, because
nothing of the film's wave is copied; only how loud each pitch is, measured OUTSIDE the
muted spans.

WHERE THE COLOUR COMES FROM (MEASURED 2026-12-28 on Drive's 50 muted words, each held
against the film's real sound in pretend gaps beside it):
  - What the separation model leaves when it takes the voices out is right where there is
    music or noise under the talk, and 9 dB too quiet in the centre speaker of a quiet
    scene (middle half 16 to 6 dB under): the model files the take's own hiss under
    "voice", so a fill made from it alone is a hole.
  - Between two words the film's own sound IS its background, at its true level. The model
    is what says WHEN somebody speaks (its voice stem, loud against quiet).
  - Both, the louder of the two a pitch: within 0.4 dB of the truth in the centre (middle
    half 3.6 under to 0.2 over), 0.2 dB at the sides.
  - With no model at all, the film's sound either side of a word is mostly the voice: 12 to
    20 dB over, a hiss in the speaker's own colour.
"""

import numpy as np

# A long frame keeps a held note a note: bins 5.9 Hz apart at 48 kHz.
N = 8192
H = 2048
WIN = np.hanning(N + 1)[:-1]
WSUM = float((WIN ** 2).sum())
REF_FRAMES = 20                 # about a second of whole frames either side of the word

# A short frame fits between two words.
NP = 2048
HP = 512
WINP = np.hanning(NP + 1)[:-1]
WSUMP = float((WINP ** 2).sum())
DET = 480                       # the voice's level, every 10 ms
PAUSE_OVER_FLOOR_DB = 6.0
PAUSE_UNDER_PEAK_DB = 12.0
PAUSE_MIN_FRAMES = 4
PAUSE_FRAMES = 40

FADE_S = 0.015
# A fill a little under the room is not noticed; one over it is. The estimate's middle half
# runs to +1.5 dB over the truth at the sides.
TRIM_DB = -1.5
FLOOR = 1e-14


def valid_starts(side, edge, muted, n_total, want=REF_FRAMES, reach=3 * 48000, step=H):
    """PURE. Starts of the long frames nearest `edge` on one side that lie wholly outside
    every muted span. side -1: frames ending at or before the edge; +1: starting at or
    after it. Nearest first."""
    out, s = [], (edge - N if side < 0 else edge)
    lim = max(0, edge - reach) if side < 0 else min(n_total, edge + reach)
    while len(out) < want and (s >= lim if side < 0 else s + N <= lim):
        if not any(s < hi and s + N > lo for lo, hi in muted):
            out.append(s)
        s += -step if side < 0 else step
    return out


def power(x, starts):
    """PURE. |spectrum|^2 of each long frame of `x` that starts at `starts`."""
    out = np.empty((len(starts), N // 2 + 1))
    for i, s in enumerate(starts):
        out[i] = np.abs(np.fft.rfft(x[s:s + N] * WIN)) ** 2
    return out


def voice_level(voice):
    """PURE. dB of the voice stem ([k, T]: the front speakers), one value every DET samples."""
    e = (np.asarray(voice, dtype=np.float64) ** 2).sum(axis=0)
    k = len(e) // DET
    return 10 * np.log10(e[:k * DET].reshape(k, DET).mean(axis=1) + 1e-20)


def pause_mask(level, muted):
    """PURE. True for each DET step where nobody speaks: near the floor of the voice's level
    AND well under its peaks. A stretch with no such difference (a song, a scream, or no
    voice at all) has no pauses by this rule, and what the model leaves is used alone."""
    ok = np.ones(len(level), dtype=bool)
    for lo, hi in muted:
        ok[max(0, lo // DET):min(len(level), -(-hi // DET))] = False
    live = level[ok]
    if len(live) < 20:
        return np.zeros(len(level), dtype=bool)
    floor, peak = np.quantile(live, 0.10), np.quantile(live, 0.95)
    return ok & (level <= floor + PAUSE_OVER_FLOOR_DB) & (level <= peak - PAUSE_UNDER_PEAK_DB)


def pause_starts(side, edge, pauses, n_total, want=PAUSE_FRAMES, reach=3 * 48000):
    """PURE. Starts of the short frames nearest `edge` on one side that lie wholly in a
    pause. Nearest first."""
    out, s = [], (edge - NP if side < 0 else edge)
    lim = max(0, edge - reach) if side < 0 else min(n_total, edge + reach)
    while len(out) < want and (s >= lim if side < 0 else s + NP <= lim):
        a, b = s // DET, -(-(s + NP) // DET)
        if b <= len(pauses) and pauses[a:b].all():
            out.append(s)
        s += -HP if side < 0 else HP
    return out


def pause_power(x, starts):
    """PURE. Mean power of the film's own sound in those short frames, on the long frames'
    grid and in their units."""
    p = np.zeros(NP // 2 + 1)
    for s in starts:
        p += np.abs(np.fft.rfft(x[s:s + NP] * WINP)) ** 2
    p /= float(len(starts))
    grid = np.linspace(0, NP // 2, N // 2 + 1)
    return np.interp(grid, np.arange(NP // 2 + 1), p) * (WSUM / WSUMP)


def colour(mix, bg, frames, quiet):
    """PURE. How loud each pitch of the background is on one side of a gap, for one
    speaker: the median of what the model leaves over `frames`, and, where there are pauses
    enough, the film's own sound in them (`quiet`), whichever is louder. None with neither."""
    p = np.median(power(bg, frames), axis=0) if frames else None
    if len(quiet) >= PAUSE_MIN_FRAMES:
        q = pause_power(mix, quiet)
        p = q if p is None else np.maximum(p, q)
    return p


def shaped_noise(p_before, p_after, n_out, rng):
    """PURE given `rng`. `n_out` samples of noise whose spectrum is `p_before` at the start
    and `p_after` at the end, turning from one into the other evenly in dB."""
    k_n = int(np.ceil(n_out / float(H))) + 1
    total = (k_n - 1) * H + N
    noise = rng.standard_normal(total)
    y, norm = np.zeros(total), np.zeros(total)
    lb, la = np.log(np.maximum(p_before, FLOOR)), np.log(np.maximum(p_after, FLOOR))
    for k in range(k_n):
        u = min(1.0, max(0.0, k * H / float(max(1, n_out))))
        w = 0.5 - 0.5 * np.cos(np.pi * u)
        g = np.fft.rfft(noise[k * H:k * H + N] * WIN)
        y[k * H:k * H + N] += np.fft.irfft(g * np.sqrt(np.exp((1 - w) * lb + w * la) / WSUM), N) * WIN
        norm[k * H:k * H + N] += WIN ** 2
    y /= np.maximum(norm, 1e-9)
    return y[N // 2:N // 2 + n_out]


def fade(n, sr):
    """PURE. An envelope of `n` samples that rises and falls over FADE_S at its ends."""
    f = max(1, min(int(FADE_S * sr), n // 4))
    env = np.ones(n)
    ramp = 0.5 - 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
    env[:f] = ramp
    env[-f:] = ramp[::-1]
    return env


def fill_gap(mix, bg, voice, lo, hi, muted, sr, seed, trim_db=TRIM_DB, key=None, room=None):
    """PURE. ([C, hi-lo] or None, parts). The fill for the gap [lo, hi) of a window.

    `mix` and `bg` are [C, T]: the film's sound and what the model leaves of it, both
    SILENT in every muted span (`muted`, [lo, hi) pairs in the window's samples; the gap is
    one of them). `voice` is [k, T], the model's voice stem of the front speakers. Nothing
    inside a muted span is ever read: every frame used lies wholly outside all of them.
    None when neither side of the gap has a frame to go by. `parts` says what it went by.
    `key` is where the gap is in the film (its first sample): with `seed` it names the noise,
    so the same gap is filled with the same samples however the film was cut into windows.
    `room`: the film's own ground before and after it (roomtone.beside), [C, pitches] each, and
    the least the fill has on a side where nobody pauses: there is then only what the model leaves
    to go by, and it takes the room for voice (MEASURED 2026-12-29: 10 to 26 dB under the film)."""
    c_n, t_n = mix.shape
    before, after = valid_starts(-1, lo, muted, t_n), valid_starts(+1, hi, muted, t_n)
    pauses = pause_mask(voice_level(voice), muted)
    qb, qa = pause_starts(-1, lo, pauses, t_n), pause_starts(+1, hi, pauses, t_n)
    parts = {"model_frames": [len(before), len(after)], "pause_frames": [len(qb), len(qa)]}
    if not before and not after and len(qb) < PAUSE_MIN_FRAMES and len(qa) < PAUSE_MIN_FRAMES:
        return None, parts
    out = np.zeros((c_n, hi - lo))
    env = fade(hi - lo, sr) * (10.0 ** (trim_db / 20.0))
    for c in range(c_n):
        pb, pa = colour(mix[c], bg[c], before, qb), colour(mix[c], bg[c], after, qa)
        pb = pa if pb is None else pb
        pa = pb if pa is None else pa
        if pb is None:
            continue
        if room is not None and len(qb) < PAUSE_MIN_FRAMES:
            pb = np.maximum(pb, room[0][c])
        if room is not None and len(qa) < PAUSE_MIN_FRAMES:
            pa = np.maximum(pa, room[1][c])
        rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, int(lo if key is None else key), c])
        out[c] = shaped_noise(pb, pa, hi - lo, rng) * env
    return out, parts


def silent_run(frames, lo, hi, slack):
    """PURE. (a, b) or None: where in `frames` ([T, C]) the planned gap [lo, hi) is really
    silent. The mute is switched within a few milliseconds of where it was asked for
    (channels.REGROUP), so the run of EXACT zeros round the gap's middle is found and the
    fill goes only there: never more than `slack` outside the plan, and never over a sample
    that is not already silent."""
    t_n = len(frames)
    a, b = max(0, lo - slack), min(t_n, hi + slack)
    if b - a < 2:
        return None
    quiet = ~np.asarray(frames[a:b]).any(axis=1)
    mid = (lo + hi) // 2 - a
    if mid < 0 or mid >= len(quiet) or not quiet[mid]:
        return None
    loud = np.flatnonzero(~quiet)
    left = loud[loud < mid]
    right = loud[loud > mid]
    return (a + (int(left[-1]) + 1 if len(left) else 0),
            a + (int(right[0]) if len(right) else len(quiet)))


def clusters(gaps, reach, n_total, longest):
    """PURE. [(lo, hi, [gap])]: the gaps grouped so that each group's window (its gaps plus
    `reach` either side) is separated once. A group stops growing at `longest` samples."""
    out = []
    for g in sorted(gaps):
        lo, hi = max(0, g[0] - reach), min(n_total, g[1] + reach)
        if out and lo <= out[-1][1] and hi - out[-1][0] <= longest:
            out[-1] = (out[-1][0], max(out[-1][1], hi), out[-1][2] + [g])
        else:
            out.append((lo, hi, [g]))
    return out


FRONT = ("FL", "FR", "FC")
PAIRS = (("FL", "FR"), ("BL", "BR"), ("SL", "SR"), ("FLC", "FRC"))


def speaking(names):
    """PURE. {speaker's index: share}: where a voice is heard, as soundfill.speaking puts one in."""
    names = list(names)
    if "FC" in names:
        return {names.index("FC"): 1.0}
    pair = [i for i, n in enumerate(names) if n in ("FL", "FR")]
    return dict((i, 0.7071) for i in pair) if len(pair) == 2 else {0: 1.0}


def pairing(names):
    """PURE. ([(i, j)], [alone], [front]): how the speakers go through a two-channel
    model. A left and right go in together, any other speaker twice over; the bass speaker
    (LFE) carries no voice and is not sent at all. `front` is where dialogue is."""
    names = list(names or [])
    pairs, used = [], set()
    for a, b in PAIRS:
        if a in names and b in names:
            pairs.append((names.index(a), names.index(b)))
            used.update((a, b))
    alone = []
    for i, n in enumerate(names):
        if n in used:
            continue
        if n == "LFE":
            alone.append(i)
        else:
            pairs.append((i, i))
    front = [i for i, n in enumerate(names) if n in FRONT] or list(range(len(names)))
    return pairs, alone, front
