"""A very violent scene's sound, made milder: the same scene, without its shots, blows and screams.

WHY (decided 2026-12-28: such a scene keeps its mood and loses its violence; what is worth
keeping of the voices and the background is picked out, and everything else is thrown out and
made anew). Until then such a scene was dead silence, or, when somebody spoke during it, every
gunshot at full strength under a black screen.

HOW, and why the listener is asked at every step:
  1. the splitter (splitter.py, Bandit v2, made for film sound) gives the scene's speech, its
     music and its effects. MEASURED on twelve scenes of Drive and Pulp Fiction: every hit is
     in the effects, and with nobody talking the music is clean of it. But speech strays into
     the effects and the music, so a part is never thrown away whole, only where something
     violent is HEARD in it (CED, AudioSet's 527 names, the model scenebed.py listens with);
  2. a hit is a jump in the effects' level that the listener calls violent, and where the film's list tells of a shot
     and the listener names none (MEASURED: two of nine in Pulp Fiction) it is where he half hears one in the film as
     it is (_half_heard), else the loudest jump there. From where it
     starts to where the room is back, the effects are taken out and their own quiet texture
     from either side goes on (fillcore), under the music and the talk of that moment. What of
     the film's room is then missing, in any speaker, is put back as steady noise (_room_gone);
  3. a cry with no words in it goes. A line that is shouted is turned down, and named in the
     answer: a calm voice may be made for it (voices);
  4. what is left of the FILM is listened to as it will play. Where something violent is still
     heard the effects and the music go, and if it is in the voices, that stretch goes whole
     and the room carries on through it;
  5. at the instant of each blow a soft sound of the SAME KIND lands (softsounds/, made once by
     Stable Audio 3 and listened to one by one): muffled, at least SOFTER_DB under what it
     stands for, never over LOUDEST_DB, and from the same speakers.
Where nothing violent is heard the film's own sound is untouched, to the sample.

THE PLOT COMES RIGHT AFTER THE CENSORSHIP (decided 2026-12-28). So a shot is still known for a
shot, far off, and a fall for a fall: they land wherever the film's own is out, and the listener
is not asked to find nothing in them (it was, for a day: every one it could name was dropped,
and a man was shot in silence). WHERE NO SHOT MAY BE HEARD, not even a soft one (`instead`, 2026-12-29), the
sound of what happened stands for it: somebody drops, a door, a car (engine/shotsound.py), one for a whole
burst; and that one is listened to where it lands, take by take, until nothing of NEVER is heard with it. Every blow and cry is in the answer's "events" with its moment
and what became of it, and so is talk that went ("unheard"), for the text on the screen.

A swear word inside the scene is silence in what this is given (scenebed.py says how), so
nothing that plays while one is said is ever used.
"""

import json
import os

import numpy as np

import fillcore
import roomtone
import scenebed

# AudioSet class ids, from ced-base's own config.json (id2label). NEVER: may not be heard in
# what is made. Explosion to Firecracker, Burst, Boom; Chop, Splinter, Crack, Shatter, Squish;
# Bang, Slap, Whack, Smash, Breaking, Whip; Crushing, Crunch. NOT Eruption (435): it is what a
# car's engine reads as (MEASURED, 13 of 72 windows of two men talking in one).
BLASTS = tuple(range(426, 435)) + (436,)
GUNSHOT = 427
GLASS = (440, 443, 469, 470)
NEVER = BLASTS + GLASS + (438, 439, 447, 466, 467, 468, 472, 478, 499)
# Taken out as well when a hit sounds like one of these, but a soft thud may: Thump, Thunk.
VIOLENT = NEVER + (460, 461)
BOOMS = (426, 430, 436)               # Explosion, Artillery fire, Boom: a gun close by is one too
BOOM_S = 0.6                          # but not one that is over this soon
# Shout, Bellow, Yell, Battle cry, Screaming, Crying, Whimper, Wail, Groan, Grunt. Not Gasp or
# Pant: somebody out of breath is no violence.
CRIES = (8, 9, 11, 12, 14, 22, 24, 25, 38, 39)
SHOUTS = (8, 9, 11, 12, 14)
SPEECH = 0
HEARD = scenebed.HEARD
CRY_HEARD = 0.15
WORDS_HEARD = 0.30                    # Speech at this or over: the cry has words in it

STEP_S = 0.01                         # the level is read this often
FLOOR_REACH, FLOOR_Q = 150, 20        # the room: this percentile of 1.5 s either side
OVER_DB, RISE_DB, LEAST_DB = 10.0, 6.0, -36.0
BACK_DB, BACK_STEPS = 4.0, 8          # a hit is over when the room has been back this long
BEFORE_S = 0.02                       # and its span starts this much before it
BLOW_RISE_DB, BLOW_UNDER_DB, BLOW_APART = 8.0, 14.0, 12
FADE_S = 0.012

SOFTER_DB = 14.0                      # a soft sound against the blow it stands for
LOUDEST_DB = -30.0                    # and at its loudest, over 50 ms
SHOUT_DOWN_DB = 10.0
# Where no shot may be heard at all, what may be one at this is one: the same sound, listened to again in the finished
# track, came out 0.05 higher (2026-12-29).
MAY_BE_HEARD = 0.06
ALONE_S, RINGS_S = 1.0, 0.2           # a shot nobody but the list is sure of is no longer than this; its end is found in these steps
KINDS = ("thud", "shot", "boom", "glass")
GUNS = ("shot", "boom")               # what another sound stands for where no shot may be heard
INSTEAD = "thud"                      # this one where nobody says which: something drops
BURST_S, LONGEST_BURST_S = 3.0, 12.0  # shots closer together are one burst, but no longer than this
AS_LOUD_DB = 6.0                      # and its sound lands at the first that is as loud as the loudest
ROUND_S = 1.5                         # what stands for one is listened to with this much either side
SHORTEST_SOFT_S = 0.08
# A shot, and glass, are told only where the listener is this sure of one. MEASURED: real gunshots
# 0.38 to 0.71 in four scenes; a beating in a lift, with no gun in the film, 0.27.
GUN_SURE, GLASS_SURE, IS_GLASS = 0.35, 0.15, (441, 442, 443)
# Blows closer together than this are one: twenty in a row are still a beating, however soft.
SOFT_APART_S = {"thud": 0.6, "shot": 0.25, "boom": 1.0, "glass": 0.6}


class Sounds(object):
    """The soft sounds: {kind: [samples]}, each as loud as 1.0 over its loudest 50 ms."""

    def __init__(self, by_kind, rate):
        self.by_kind, self.rate = by_kind, rate

    def pick(self, kind, key):
        """The sound for the blow at sample `key` of the film: always the same one."""
        return self.takes(kind, key)[0]

    def takes(self, kind, key):
        """All of that kind, the one for this blow first. [] when there is none."""
        some = self.by_kind.get(kind) or []
        k = int(np.random.default_rng([int(key) & 0xFFFFFFFF, len(kind)]).integers(len(some))) if some else 0
        return some[k:] + some[:k]


def whole(x, rate, full):
    """PURE. The splitter's answer where there is no splitter: everything is effects. So a shot goes with all that is
    heard in its moment, and the room goes on. For a scene in which none may be heard, when it cannot be made."""
    effects = np.zeros(x.shape)
    effects[full] = x[full]
    return {"speech": np.zeros(x.shape), "music": np.zeros(x.shape), "effects": effects}


def named(instead, at):
    """PURE. What stands for a shot at `at`: the name of the shortest stretch of [(start, end, name)] it is in."""
    mine = [r for r in instead if r[0] <= at < r[1]]
    return min(mine, key=lambda r: r[1] - r[0])[2] if mine else INSTEAD


def stand_in(new, source, full, at, end, db, name, key, rate, tag, sounds, scene, never=()):
    """What stands for the shot at `at`, put into `new`: its name, or None when no take of it, nor of INSTEAD, is
    free of violence where it lands, or there is no room for one."""
    lo, hi = scene
    p, q = max(lo, at - int(ROUND_S * rate)), min(hi, end, at + int(2 * ROUND_S * rate))
    least = np.where(np.isin(np.arange(527), BLASTS), MAY_BE_HEARD, HEARD)
    ear = lambda x: scenebed.attend(tag, x[full].mean(axis=0), rate) >= least
    before = None
    for kind in dict.fromkeys((name, INSTEAD)):
        bad = [c for c in dict.fromkeys(tuple(NEVER) + tuple(never)) if not (kind == "glass" and c in GLASS)]
        for sound in sounds.takes(kind, key + at):
            trial = np.array(new[:, p:q])
            if not _land(trial, source[:, p:q], full, at - p, q - p, db, sound, rate):
                return None
            before = ear(new[:, p:q]) if before is None else before
            if not (ear(trial) & ~before)[:, bad].any():
                new[:, p:q] = trial
                return kind
    return None


def load_sounds(folder, rate):
    """The library (softsounds/SOUNDS.json and the one file of samples beside it), at `rate`."""
    with open(os.path.join(folder, "SOUNDS.json")) as f:
        doc = json.load(f)
    flat = np.fromfile(os.path.join(folder, doc["file"]), dtype="<i2").astype(np.float64) / 32768.0
    up, odd = divmod(int(rate), int(doc["rate"]))
    if odd or up < 1:
        raise ValueError("the soft sounds are %d Hz and the film %d" % (doc["rate"], rate))
    out = {}
    for s in doc["sounds"]:
        y = flat[s["at"]:s["at"] + s["samples"]]
        spec = np.fft.rfft(y)
        y = np.fft.irfft(spec, len(y) * up) * up
        out.setdefault(s["kind"], []).append(y / _loudest(y, rate))
    missing = [k for k in KINDS if k not in out]
    if missing:
        raise ValueError("the soft sounds have no %s among them" % " or ".join(missing))
    return Sounds(out, rate)


def _loudest(y, rate):
    """PURE. The level of the loudest 50 ms of `y`."""
    k = max(1, int(0.05 * rate))
    total = np.concatenate(([0.0], np.cumsum(np.asarray(y, dtype=np.float64) ** 2)))
    if len(total) <= k:
        return float(np.sqrt(total[-1] / k)) + 1e-12
    return float(np.sqrt((total[k:] - total[:-k]).max() / k)) + 1e-12


def level(x, rate):
    """PURE. dB of [C, T] every STEP_S, all speakers' power together."""
    k = int(STEP_S * rate)
    n = x.shape[1] // k
    return 10 * np.log10((x[:, :n * k].reshape(x.shape[0], n, k) ** 2).mean(axis=2).sum(axis=0) + 1e-12)


def room(e):
    """PURE. The level of the room round each step."""
    out = np.empty(len(e))
    for i in range(0, len(e), 10):
        out[i:i + 10] = np.percentile(e[max(0, i - FLOOR_REACH):i + FLOOR_REACH + 1], FLOOR_Q)
    return out


def jumps(e, floor):
    """PURE. [(start, end, loudest step)]: where the level jumps out of the room, in steps."""
    out, i = [], 1
    while i < len(e):
        if e[i] < floor[i] + OVER_DB or e[i] < LEAST_DB - 10 or e[i] - e[max(0, i - 5):i].min() < RISE_DB:
            i += 1
            continue
        a = i
        while a > 0 and i - a < 5 and e[a - 1] < e[a]:
            a -= 1
        j, quiet = i, 0
        while j < len(e) and quiet < BACK_STEPS:
            quiet = quiet + 1 if e[j] < floor[j] + BACK_DB else 0
            j += 1
        out.append((a, j, i + int(np.argmax(e[i:j]))))
        i = j
    return out


def blows(e, a, b):
    """PURE. The separate blows in the steps [a, b): the sharpest jumps near its loudest."""
    rise = np.array([e[i] - e[max(0, i - 4):i].min() if i else 0.0 for i in range(a, b)])
    top, out = e[a:b].max(), []
    for i in np.argsort(-rise, kind="stable"):
        if rise[i] < BLOW_RISE_DB:
            break
        if e[a + i:min(b, a + i + 4)].max() >= top - BLOW_UNDER_DB \
                and all(abs(i - o) >= BLOW_APART for o in out):
            out.append(int(i))
    return sorted(a + o for o in out)


def _windows(at, rows):
    """PURE. The listener's windows that hold the second `at` of what it was given."""
    some = [k for k in range(rows)
            if k * scenebed.HOP_S <= at < k * scenebed.HOP_S + scenebed.WINDOW_S]
    return some or [rows - 1]


def _kind(row, seconds, armed):
    """PURE. Which soft sound stands for a hit the listener names like this. A gun close by is
    called an explosion as often as a gunshot, so an explosion is one that is long and in which
    no gun is heard half as clearly. Unless a gun is sure to go off in the scene (`armed`), what
    may be one is a thud: the story never gets a gun the film does not have."""
    best = max(VIOLENT, key=lambda c: row[c])
    if best in GLASS and max(row[c] for c in IS_GLASS) >= GLASS_SURE:
        return "glass"
    if best not in BLASTS or not armed:
        return "thud"
    gun = max(row[c] for c in BLASTS if c not in BOOMS)
    return "boom" if seconds > BOOM_S and max(row[c] for c in BOOMS) > 2 * gun else "shot"


def _spans(rows, count, rate, lo, hi, hop=scenebed.HOP_S):
    """PURE. Samples of the scene [lo, hi) that the listener's windows `rows`, of `count` that are `hop`
    seconds apart, cover. The last one speaks for what comes after it too: nobody listens to that."""
    return scenebed.merged([(lo + int(k * hop * rate), hi if k == count - 1 else
                             min(hi, lo + int((k * hop + scenebed.WINDOW_S) * rate)))
                            for k in rows if lo + int(k * hop * rate) < hi])


def _half_heard(m, rate, lo, hi, where):
    """PURE. (the window in which the listener is surest of a shot, [(start, end)] of all round it), in samples: `m` is
    scenebed.attend's, asked are the windows whose middle is in `where`. (None, []) when all are under MAY_BE_HEARD."""
    hop, width = scenebed.HOP_S / scenebed.STARTS * rate, scenebed.WINDOW_S * rate
    begins = [int(min(lo + k * hop, max(lo, hi - width))) for k in range(len(m))]
    sure = [float(m[k, list(BLASTS)].max()) if any(p <= a + width / 2 < q for p, q in where) else 0.0 for k, a in enumerate(begins)]
    k = int(np.argmax(sure)) if sure else 0
    if not sure or sure[k] < MAY_BE_HEARD:
        return None, []
    i, j = k, k
    while i > 0 and sure[i - 1] >= MAY_BE_HEARD:
        i -= 1
    while j + 1 < len(sure) and sure[j + 1] >= MAY_BE_HEARD:
        j += 1
    end = lambda k: int(min(hi, begins[k] + width))
    return (begins[k], end(k)), [(begins[i], end(j))]


def _in_one_second(tag, mono, rate):
    """[(start, end)] of the single seconds of `mono` in which the listener hears a shot, four begun in each and the last
    one at its end: what is over in a third of a second is lost to him in two. [] for one that cannot be asked so
    (`tag.second`, run_fill's)."""
    second, n = getattr(tag, "second", None), int(rate)
    if second is None or len(mono) < n:
        return []
    begins = sorted(set(list(range(0, len(mono) - n + 1, n // 4)) + [len(mono) - n]))
    return scenebed.merged([(a, a + n) for a in begins if _blast(second, mono[None, a:a + n], rate) >= HEARD])


def _blast(tag, y, rate):
    """How surely the listener hears a shot in this sound ([speakers, samples])."""
    return float(np.asarray(tag(y.mean(axis=0), rate))[:, list(BLASTS)].max())


def _the_shot(x, full, window, tag, rate):
    """(start, end, loudest step) of the jump in the film's own sound without which the listener hears no shot in this
    window, the loudest first, or None. A spoken word is as loud and changes nothing for him; and what is over a second
    long is no shot, but all there is to hear. It rings on after its jump: its end is where he hears it no more."""
    step, (p, q) = int(STEP_S * rate), window
    e = level(x[full], rate)
    for a, b, loudest in sorted(jumps(e, room(e)), key=lambda j: -e[j[2]]):
        a, b = max(0, a * step - int(BEFORE_S * rate)), min(b * step, x.shape[1])
        # In that window, and in the one it rings out in.
        own = min(max(0, a - (q - p) // 4), x.shape[1] - (q - p))
        while p <= loudest * step < q and b - a <= ALONE_S * rate:
            left = x[full] * (1.0 - _ramp(x.shape[1], [(a, b)], rate))
            if all(_blast(tag, left[:, s:s + q - p], rate) < MAY_BE_HEARD for s in (p, own)):
                return a, b, loudest
            if b >= x.shape[1]:
                break
            b = min(b + int(RINGS_S * rate), x.shape[1])
    return None


def still_violent(matrix, blasts=HEARD):
    """PURE. The windows in which what is made still sounds violent, or like a cry; like a shot from `blasts` on."""
    m = np.asarray(matrix, dtype=np.float64)
    cry = (m[:, list(CRIES)].max(axis=1) >= CRY_HEARD) & (m[:, SPEECH] < WORDS_HEARD)
    return [int(k) for k in np.flatnonzero((m[:, list(NEVER)].max(axis=1) >= HEARD) | (m[:, list(BLASTS)].max(axis=1) >= blasts) | cry)]


def _ramp(n, spans, rate, words=()):
    """PURE. 1 inside the spans, 0 outside, turning over FADE_S inside them. Not where a span meets a muted word:
    nothing goes on there to turn to, and what was taken out was let in again for 20 ms (a gunfight at -10 dB)."""
    w = np.zeros(n)
    f = max(1, int(FADE_S * rate))
    up = 0.5 - 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
    begins, ends = set(b for _a, b in words), set(a for a, _b in words)
    for a, b in spans:
        k = min(f, (b - a) // 2)
        w[a:b] = 1.0
        turn = up[:k] if k == f else up[::max(1, f // max(1, k))][:k]
        if k and a not in begins:
            w[a:a + k] = turn
        if k and b not in ends:
            w[b - k:b] = turn[::-1]
    return w


def _without(part, spans, words, rate, seed, key):
    """`part` with its `spans` taken out and its own texture from either side put there."""
    out = np.array(part, dtype=np.float64)
    if not spans:
        return out
    clear = scenebed.merged(list(spans) + list(words))
    scenebed.faded(out, clear, rate)
    silent = np.zeros((1, out.shape[1]))
    fills = []
    for a, b in spans:
        if b - a > scenebed.LONGEST_FILL_S * rate:
            continue
        fill, _parts = fillcore.fill_gap(out, out, silent, a, b, clear, rate, seed, key=key + a)
        if fill is not None and np.isfinite(fill).all():
            fills.append((a, b, fill))
    for a, b, fill in fills:
        out[:, a:b] = fill
    return out


def make(x, rate, names, scene, parts, tag, sounds, seed=0, key=0, replaced=(), gun=False, instead=None):
    """(new [C, T], holes, info) for the scene [lo, hi) of the window `x`: what plays there
    instead, silent outside it. `x` is the film's sound with its muted words silent;
    `parts(x, rate, full)` the splitter's {"speech", "music", "effects"}, each like `x` with
    only the speakers `full` in it; `tag(mono, rate)` the listener's [windows, 527];
    `replaced` where a line of the film's goes because a generated one says it; `gun`: the list
    tells of one in it; `instead`: no shot may be heard, and what stands for one is named by [(start, end, name)]
    (named), in samples of the window; None: a soft one may. `holes` must
    stay silent: the muted words, and what no step could make safe. `info` has "events", [{"at",
    "name", "now": "softer", "other" (and "as", what stands for it) or "lost"}], "unheard", the talk that went with a stretch no step could
    clean, and "out", the hits and the cries taken out; all in samples of the window."""
    n = x.shape[1]
    lo, hi = scene
    full = [i for i, name in enumerate(names) if name != "LFE"] or list(range(len(names)))
    bass = [i for i in range(len(names)) if i not in full]
    words = scenebed.silences(x, int(0.01 * rate))
    got = {k: np.asarray(v, dtype=np.float64) for k, v in parts(x, rate, full).items()}
    ear = lambda mono: scenebed.to_end(tag, mono, rate, np.asarray(tag(mono, rate)))
    heard = {k: ear(v[full, lo:hi].mean(axis=0)) for k, v in got.items()}
    step = int(STEP_S * rate)

    # What is violent in the effects, hit by hit.
    e = level(got["effects"][full], rate)
    out = {"speech": list(replaced), "music": [], "effects": []}
    hits, leaps = [], []
    for a, b, loudest in jumps(e, room(e)):
        s_a, s_b = max(lo, a * step - int(BEFORE_S * rate)), min(hi, b * step)
        at = loudest * step
        if s_b <= s_a or not lo <= at < hi:
            continue
        rows = _windows((at - lo) / float(rate), len(heard["effects"]))
        row = heard["effects"][rows].max(axis=0)
        leaps.append((s_a, s_b, row, [i for i in blows(e, a, b) or [loudest] if s_a <= i * step < s_b]))
        if e[loudest] >= LEAST_DB and row[list(VIOLENT)].max() >= HEARD:
            hits.append(leaps[-1])
    missed, bare, struck = None, [], got["effects"]    # `struck`: what a soft sound is measured by, and set where
    if gun and not any(_kind(row, (b - a) / float(rate), True) in GUNS for a, b, row, _i in hits):
        # The list tells of a shot and the listener of none: it is the loudest jump of where it is told, there of where he
        # half hears one; with no jump in that, all of it but the voices goes.
        where = [(max(lo, p), min(hi, q)) for p, q, _name in instead or [] if p < hi and lo < q] or [(lo, hi)]
        surest, half = _half_heard(scenebed.attend(tag, x[full, lo:hi].mean(axis=0), rate), rate, lo, hi, where)
        where = half or where
        alone = _the_shot(x[:, :hi], full, surest, tag, rate) if half else None
        most = lambda h: max([e[i] for i in h[3] if any(p <= i * step < q for p, q in where)] or [-np.inf])
        shot = max(leaps, key=most, default=None)
        if alone:
            # Whichever part the splitter gave it to: a shot on a television was a voice to it. The voices go for that
            # moment only where it is still heard without the other two.
            a, b, loudest = max(lo, alone[0]), min(hi, alone[1]), alone[2]
            w, row, (p, q) = _ramp(n, [(a, b)], rate), np.zeros(527), surest
            others = x[full, p:q] - ((got["effects"] + got["music"])[full] * w)[:, p:q]
            its = ["music"] + (["speech"] if _blast(tag, others, rate) >= MAY_BE_HEARD else [])
            struck = got["effects"] + sum(got[k] for k in its) * w
            for k in its:
                out[k].append((a, b))
            e, row[GUNSHOT] = level(struck[full], rate), 1.0
            hits = sorted([h for h in hits if not (h[0] < b and a < h[1])] + [(a, b, row, [loudest])], key=lambda h: h[0])
        elif (shot is None or most(shot) == -np.inf) and half:
            (a, b), row = half[0], np.zeros(527)
            row[GUNSHOT], bare = 1.0, half
            hits = sorted(hits + [(a, b, row, [int(a // step + np.argmax(e[a // step:max(a // step + 1, b // step)]))])], key=lambda h: h[0])
        elif shot is None or most(shot) == -np.inf:
            missed = max((int(p // step + np.argmax(e[p // step:max(p // step + 1, q // step)])) for p, q in where), key=lambda i: e[i]) * step
        else:
            row = np.array(shot[2])
            row[GUNSHOT] = 1.0
            hits = sorted([h for h in hits if h is not shot] + [shot[:2] + (row, shot[3])], key=lambda h: h[0])
    out["effects"] += [h[:2] for h in hits]

    # Cries: out of whichever part they are in. With words in them they are lines, turned down.
    shouted, cries, cried = [], 0, []
    for part, m in heard.items():
        cry = m[:, list(CRIES)].max(axis=1) >= CRY_HEARD
        wordless = [int(k) for k in np.flatnonzero(cry & (m[:, SPEECH] < WORDS_HEARD))]
        loud = np.flatnonzero((m[:, list(SHOUTS)].max(axis=1) >= CRY_HEARD) & (m[:, SPEECH] >= WORDS_HEARD))
        cries += len(wordless)
        shouted += _spans(loud, len(m), rate, lo, hi)
        keep = _spans([k for k in range(len(m)) if k not in wordless and m[k, SPEECH] >= WORDS_HEARD],
                      len(m), rate, lo, hi) if part == "speech" else []
        went = [p for s in _spans(wordless, len(m), rate, lo, hi) for p in scenebed.without(s, keep)]
        out[part], cried = out[part] + went, cried + went
    shouted = scenebed.merged(shouted)

    unsafe, silent = [], []
    for _try in range(3):
        gone = {k: scenebed.merged(v + (bare if k != "speech" else [])) for k, v in out.items()}
        gone = {k: [p for s in v for p in scenebed.without(s, words)] for k, v in gone.items()}
        new = _mixed(x, rate, got, gone, shouted, words, full, bass, seed, key)
        silent = _roomed(new, unsafe, words, rate, seed + 2, key)
        for a, b in words + silent:
            new[:, a:b] = 0.0
        new[:, :lo], new[:, hi:] = 0.0, 0.0
        last = scenebed.attend(tag, new[full, lo:hi].mean(axis=0), rate)
        # What only may be a shot takes the effects and the music with it, never the voices.
        least = MAY_BE_HEARD if instead is not None and not _try else HEARD
        bad = _spans(still_violent(last, least), len(last), rate, lo, hi, scenebed.HOP_S / scenebed.STARTS)
        if instead is not None and not _try:
            bad = scenebed.merged(bad + [(lo + a, lo + b) for a, b in _in_one_second(tag, new[full, lo:hi].mean(axis=0), rate)])
        if not bad:
            break
        if _try == 0:
            bare = scenebed.merged(bare + bad)
        elif _try == 1:
            unsafe = bad
        else:                              # in the room itself, or beside it: nothing is left to try
            unsafe = scenebed.merged(unsafe + bad)
            silent = scenebed.merged(silent + bad)
            for a, b in silent:
                new[:, a:b] = 0.0
    off = scenebed.merged(words + silent)
    # Violent, but with no edge to know a hit by: its loudest moment stands for it.
    for a, b in bare:
        rows = [k for k in range(len(heard["effects"]))
                if lo + (k + 1) * scenebed.HOP_S * rate > a and lo + k * scenebed.HOP_S * rate < b - rate]
        row = heard["effects"][rows].max(axis=0) if rows else np.zeros(527)
        i, j = -(-a // step), min(len(e), b // step)
        if j > i and row[list(VIOLENT)].max() >= HEARD and not any(p < b and a < q for p, q, _r, _i in hits):
            hits.append((a, b, row, [i + int(np.argmax(e[i:j]))]))
    armed = gun or any(row[list(BLASTS)].max() >= GUN_SURE for _a, _b, row, _i in hits)
    landed, bursts, last = [], [], {}
    for a, b, row, blown in sorted(hits, key=lambda h: h[0]):
        kind = _kind(row, (b - a) / float(rate), armed)
        if instead is not None and kind in GUNS:
            for i in blown:
                shot = (i * step, float(e[i:min(max(i + 1, b // step), i + 5)].max()), kind)
                if bursts and shot[0] - bursts[-1][-1][0] < BURST_S * rate and shot[0] - bursts[-1][0][0] < LONGEST_BURST_S * rate:
                    bursts[-1].append(shot)
                else:
                    bursts.append([shot])
            continue
        for i in blown:
            if kind not in last or i * step - last[kind] >= int(SOFT_APART_S[kind] * rate):
                last[kind] = i * step
                landed.append((i * step, b, float(e[i:min(max(i + 1, b // step), i + 5)].max()), kind))
    events = []
    for burst in bursts:                   # several shots in a row are not several bodies: one sound, at the loudest
        top, stood = max(s[1] for s in burst) - AS_LOUD_DB, None
        burst = [s for s in burst if s[1] >= top] + sorted([s for s in burst if s[1] < top], key=lambda s: -s[1])
        for at, db, kind in burst:
            if not any(a <= at < b for a, b in off):
                stood = stand_in(new, struck, full, at, min([hi] + [a for a, _b in off if a > at]), db,
                                 named(instead, at), key, rate, tag, sounds, scene)
            if stood:
                break
        else:
            at, _db, kind = burst[0]
        events.append(dict({"at": int(at), "name": kind, "now": "other" if stood else "lost"}, **({"as": stood} if stood else {})))
    for at, end, db, kind in landed:
        takes = sounds.takes(kind, key + at)
        there = bool(takes) and not any(a <= at < b for a, b in off) and _land(
            new, struck, full, at, min([end] + [a for a, _b in off if a > at]), db, takes[0], rate)
        events.append({"at": int(at), "name": kind, "now": "softer" if there else "lost"})
    if missed is not None:
        events.append({"at": max(lo, int(missed)), "name": "shot", "now": "lost"})
    for a, _b in scenebed.merged(cried):
        events.append({"at": int(a), "name": "cry", "now": "lost"})
    events.sort(key=lambda v: v["at"])
    talk = _spans(np.flatnonzero(heard["speech"][:, SPEECH] >= WORDS_HEARD), len(heard["speech"]), rate, lo, hi)
    unheard = scenebed.merged([(max(a, p), min(b, q)) for a, b in talk for p, q in unsafe if p < b and a < q])
    holes = [(max(lo, a), min(hi, b)) for a, b in off if b > lo and a < hi]
    changed = scenebed.merged([p for v in gone.values() for p in v] + shouted + unsafe)
    seconds = lambda spans: round(sum(b - a for a, b in spans) / float(rate), 2)
    return new, holes, {"seconds": round((hi - lo) / float(rate), 2), "hits": len(out["effects"]),
                        "blows": len(landed) + len(bursts), "cries": cries, "replaced": len(replaced), "changed": seconds(changed),
                        "bare": seconds(bare), "unsafe": seconds(unsafe), "events": events,
                        "out": scenebed.merged(out["effects"]),
                        "unheard": [(int(a), int(b)) for a, b in unheard],
                        "shouted": [(int(a), int(b)) for a, b in shouted]}


def _mixed(x, rate, got, gone, shouted, words, full, bass, seed, key):
    """The film's own sound, and wherever something was taken out of it or turned down, its
    three parts put together again without that."""
    n = x.shape[1]
    changed = scenebed.merged([p for v in gone.values() for p in v] + list(shouted))
    if not changed:
        return np.array(x, dtype=np.float64)
    speech = got["speech"] * (1.0 - _ramp(n, gone["speech"], rate, words))
    under = _without(got["music"], gone["music"], words, rate, seed, key) \
        + _without(got["effects"], gone["effects"], words, rate, seed + 1, key)
    down = 1.0 - (1.0 - 10.0 ** (-SHOUT_DOWN_DB / 20.0)) * _ramp(n, shouted, rate)
    w = _ramp(n, changed, rate, words)
    new = np.array(x, dtype=np.float64)
    new[full] = x[full] * (1.0 - w) + ((speech + under) * down)[full] * w
    new[full] += (_room_gone(x, new, full, changed, words, rate, seed + 3, key) * w)[full]
    if bass:
        new[bass] = x[bass] * (1.0 - _ramp(n, scenebed.merged(gone["effects"] + list(shouted)), rate, words))
    return new


def _room_gone(x, new, full, changed, words, rate, seed, key):
    """PURE. [C, T]: steady noise for what of the film's room is missing from `new` in these spans,
    pitch by pitch and moment by moment, up to ROOM_DB under the least the film (`x`) has beside
    them; outside them if there is enough, never in a muted word, and no wave of the film in it.
    The splitter gives the room to whichever part it likes, or to none, and it goes with that part."""
    out, norm, n, h = np.zeros(x.shape), np.full(x.shape[1], 1e-9), fillcore.N, fillcore.H
    win, noise = fillcore.WIN, [np.random.default_rng([int(seed) & 0xFFFFFFFF, int(key), c, 13]).standard_normal(x.shape[1])
                                for c in range(len(x))]
    for a, b in changed:
        room = roomtone.beside(x.T, a, b, scenebed.merged(list(changed) + list(words)), rate) \
            or roomtone.beside(x.T, a, b, words, rate)
        if room is None:
            continue
        before, after = [np.log(np.maximum(r * 10.0 ** (scenebed.ROOM_DB / 10.0), fillcore.FLOOR)) for r in room]
        for s in range(max(0, a - n + h), min(b, x.shape[1] - n + 1), h):
            u = min(1.0, max(0.0, (s + n // 2 - a) / float(b - a)))
            norm[s:s + n] += win ** 2
            for c in full:
                p = np.exp((1.0 - u) * before[c] + u * after[c]) - np.abs(np.fft.rfft(new[c, s:s + n] * win)) ** 2
                g = np.sqrt(np.maximum(0.0, p) / fillcore.WSUM)
                out[c, s:s + n] += np.fft.irfft(np.fft.rfft(noise[c][s:s + n] * win) * g, n) * win
    return out / np.maximum(norm, 1e-9)


def _roomed(new, spans, words, rate, seed, key):
    """What of `spans` no room could be made for. The rest of them is now the texture of the
    finished sound either side, in place, and nothing of the film."""
    left, clear = [], scenebed.merged(list(spans) + list(words))
    silent, fills = np.zeros((1, new.shape[1])), []
    for a, b in [p for s in spans for p in scenebed.without(s, words)]:
        fill = None
        if b - a <= scenebed.LONGEST_FILL_S * rate:
            scenebed.faded(new, [(a, b)], rate)
            fill, _parts = fillcore.fill_gap(new, new, silent, a, b, clear, rate, seed, key=key + a)
        if fill is None or not np.isfinite(fill).all():
            left.append((a, b))
        else:
            fills.append((a, b, fill))
    for a, b, fill in fills:
        new[:, a:b] = fill
    return left


def _land(new, effects, full, at, end, db, sound, rate, softer=SOFTER_DB):
    """One soft sound into `new`, from the speakers the blow came from. False: no room for it."""
    k = min(len(sound), end - at)
    if k < int(SHORTEST_SOFT_S * rate):
        return False
    power = (effects[full, at:at + int(0.05 * rate)] ** 2).mean(axis=1)
    share = np.sqrt(power / power.sum()) if power.sum() > 0 else np.ones(len(full)) / np.sqrt(len(full))
    y = np.array(sound[:k]) * 10.0 ** (min(LOUDEST_DB, db - softer) / 20.0)
    tail = min(k // 2, int(0.05 * rate))
    y[-tail:] *= 0.5 + 0.5 * np.cos(np.pi * (np.arange(tail) + 0.5) / tail)
    new[full, at:at + k] += share[:, None] * y
    return True
