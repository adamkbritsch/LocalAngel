"""Room tone: what covers a mute when nothing better can be made for it.

WHY (user, 2026-12-28: "I want every mute covered with an audio thing"). A word's fill needs
clear film within three seconds of it, a scene's new sound needs the film's own sound cleaned
and vouched for, and either can fail; until that day the mute was then dead silence. This is
the last resort, and it can hardly fail: a steady hiss in the colour and at the level of the
quietest the film gets close by, or further away when close by is muted too.

IT KEEPS HIS RULE THE WAY A WORD'S FILL DOES (fillcore.py): noise shaped to a spectrum, no
wave of the film in it, and that spectrum is measured only in frames that lie wholly outside
every muted span. It needs no model. How loud a pitch is at its quietest is the room: over a
few seconds speech and music leave every pitch alone for a fifth of the time or more.
"""

import numpy as np

import fillcore

QUIET = 0.20                    # the share of the time a pitch is left to the room
# The power of steady noise at one pitch is spread as an exponential: its QUIET quantile sits
# this far under its mean, whatever the noise.
UNDER_MEAN = -float(np.log(1.0 - QUIET))
FRAMES = 24                     # a second and a bit of long frames, half overlapped
ENOUGH = 8
STEP_S = 1.0
FAR_S = 600.0                   # past ten minutes it is another place altogether
# A film's room is at -50 to -70 dB. A "quietest" over this is not a room, it is unbroken music
# or an engine, and minutes of hiss at that level would be worse than the mute.
LOUDEST_DB = -42.0
SHORT_S = 3.0                   # up to here it only has to join up, however loud that is
TRIM_DB = fillcore.TRIM_DB


def nearest(side, edge, muted, n_total, rate):
    """PURE. ([starts], how far away in samples): the long frames closest to `edge` on one side
    (-1 before it, +1 after) that lie outside every muted span, from as near as there are
    ENOUGH of them."""
    n = 0
    while n <= FAR_S * rate:
        at = edge + side * n
        if not 0 <= at <= n_total:
            break
        starts = fillcore.valid_starts(side, at, muted, n_total, want=FRAMES, reach=int(4 * rate))
        if len(starts) >= ENOUGH:
            return starts, abs((starts[0] + fillcore.N if side < 0 else starts[0]) - edge)
        n += int(STEP_S * rate)
    return [], None


def quietest(x, starts):
    """PURE. The room's power at every pitch in one speaker, from these frames."""
    return np.quantile(fillcore.power(x, starts), QUIET, axis=0) / UNDER_MEAN


def level_db(p):
    """PURE. How loud noise of this spectrum is."""
    return 10 * np.log10(2.0 * p.sum() / (fillcore.N * fillcore.WSUM) + 1e-20)


def tone(frames, names, lo, hi, muted, rate, seed):
    """PURE. ([hi-lo, C] or None, seconds): room tone for the silence [lo, hi) of `frames` ([T, C])
    and how far away the nearer side it goes by is. None when there is no clear film within
    FAR_S on either side."""
    sides = []
    for side, edge in ((-1, lo), (+1, hi)):
        starts, far = nearest(side, edge, muted, len(frames), rate)
        if not starts:
            continue
        a, b = min(starts), max(starts) + fillcore.N
        x = np.array(frames[a:b], dtype=np.float64)
        sides.append((far, [quietest(x[:, c], [s - a for s in starts]) for c in range(len(names))]))
    if not sides:
        return None, None
    far = min(s[0] for s in sides)
    # A side many times further off than the other is another place.
    sides = [s for s in sides if s[0] <= far + 10 * rate]
    before, after = sides[0][1], sides[-1][1]
    out, env = np.empty((hi - lo, len(names)), dtype="<f4"), fillcore.fade(hi - lo, rate)
    for c in range(len(names)):
        trim = TRIM_DB
        if hi - lo > SHORT_S * rate:
            trim = min(trim, LOUDEST_DB - max(level_db(before[c]), level_db(after[c])))
        rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, int(lo), c, 7])
        y = fillcore.shaped_noise(before[c], after[c], hi - lo, rng)
        out[:, c] = np.clip(y * env * 10.0 ** (trim / 20.0), -1.0, 1.0)
    return out, far / float(rate)


def silences(frames, spans, shortest):
    """PURE. [(a, b)]: the runs of exact silence of at least `shortest` samples in these spans of
    `frames`, nothing else of the film looked at."""
    out = []
    for lo, hi in spans:
        for a in range(lo, hi, 1 << 22):
            b = min(hi, a + (1 << 22))
            quiet = np.concatenate([[False], ~np.asarray(frames[a:b]).any(axis=1), [False]])
            turns = np.flatnonzero(quiet[1:] != quiet[:-1])
            for p, q in zip(turns[::2] + a, turns[1::2] + a):
                if out and out[-1][1] == p:
                    out[-1] = (out[-1][0], int(q))
                else:
                    out.append((int(p), int(q)))
    return [(a, b) for a, b in out if b - a >= shortest]
