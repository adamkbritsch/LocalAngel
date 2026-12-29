"""The sounds a story needs, brought back into a scene whose sound was made again.

WHY (decided 2026-12-28: what is heard behind a black screen keeps to the plot, which comes right
after the censorship). scenebed.py throws away
two whole seconds when it hears a body in them, and softscene.py a stretch no step could clean.
A phone, a knock or a door in those seconds went too, and somebody the story needs then arrived
from nowhere.

So the film's own sound, without its voices, is listened to for a few plain events (GROUPS), and
so is what was made. One that is missing comes back, in this order:
  own     the film's own few moments of it, when nothing that has to go is heard in them;
  made    a sound of the same kind from the library (softsounds/), at the same moment and no
          louder, when the listener was SURE of it: nothing is added that the film does not have;
  lost    and is named, so the text on the screen can tell it.
CENSORSHIP COMES FIRST. A shot or breaking glass in a scene filtered for violence is never the
film's own again, only a softer one ("softer"), or, where not even that may be heard, another sound ("other"). And knocking that goes on in a sex scene is the
bed: it is taken out with the people (scenebed.bed_spans) and never brought back.
"""

import numpy as np

import scenebed
import softscene

# AudioSet class ids, from ced-base's own config.json. NOT here on purpose: speech, music, a
# room's own hum, and thumps, which in these scenes are what was filtered.
GROUPS = {
    "phone": (389, 390, 391, 392),              # Telephone, its bell, Ringtone, dialing
    "bell": (355, 356, 398),                    # Doorbell, Ding-dong, Buzzer
    "knock": (359,),
    "door": (354, 357, 358),                    # Door, Sliding door, Slam
    "steps": (53,),                             # Walk, footsteps
    "car": (307, 308, 314, 351, 353),           # Car, Vehicle horn, Car passing, Engine starting, Accelerating
    "glass": softscene.GLASS + (441, 442),
    "shot": softscene.BLASTS,
}
VIOLENT = ("glass", "shot")
# Neither is told unless the listener is sure enough that it is one (softscene.py).
KNOWN_BY = {"glass": (softscene.IS_GLASS, softscene.GLASS_SURE), "shot": (softscene.BLASTS, softscene.GUN_SURE)}

HEARD = 0.15                                    # it may be there: looked into
SURE = 0.30                                     # it is there: a made one may stand for it
STILL = 0.5                                     # what was made still has it: this share of its score
AGAIN = 0.10                                    # and the film's own, put back, has to be known for it
LONGEST_S = 2.5
RISE_DB, OVER_DB = 6.0, 4.0


def _runs(score, least):
    """PURE. [(first, last)]: the windows in a row, one missing at most, that score `least`."""
    out = []
    for k in np.flatnonzero(np.asarray(score) >= least):
        if out and k - out[-1][1] <= 2:
            out[-1][1] = int(k)
        else:
            out.append([int(k), int(k)])
    return [(a, b) for a, b in out]


def where(run, best):
    """PURE. The seconds the sound is in, for the windows (first, last) that named it: what two
    overlapping ones share, else the one that is surest."""
    first, last = run
    if last == first + 1:
        return last * scenebed.HOP_S, first * scenebed.HOP_S + scenebed.WINDOW_S
    return best * scenebed.HOP_S, best * scenebed.HOP_S + scenebed.WINDOW_S


def moment(source, a, b, until, rate):
    """PURE. (start, end, dB) in samples of the event that begins in [a, b) of [C, T] `source`: its
    first sharp rise, to where the last of it before `until` is over; a sound that swells has the
    whole stretch."""
    step = int(softscene.STEP_S * rate)
    e = softscene.level(source[:, a:until], rate)
    k = min(len(e), (b - a) // step)
    if k < 8:
        return a, b, float(e.max()) if len(e) else -200.0
    rise = np.array([e[i] - e[max(0, i - 4):i].min() if i else 0.0 for i in range(k)])
    first = int(np.flatnonzero(rise >= max(RISE_DB, rise.max() - RISE_DB))[0]) if rise.max() >= RISE_DB else 0
    loud = np.flatnonzero(e[first:] > np.percentile(e, softscene.FLOOR_Q) + OVER_DB)
    last = first + (int(loud[-1]) if len(loud) else len(e) - first - 1)
    return a + first * step, min(until, a + (last + 1) * step + int(0.05 * rate)), float(e[first:first + 5].max())


def bring_back(new, source, rate, names, scene, holes, tag, sounds, never, bed=False, violent=False, key=0, instead=None, shots=()):
    """[{"at", "name", "now"}] for the scene [lo, hi), in samples of the window, and into `new`
    ([C, T], in place) what was missing. `source` is the film's sound there without its voices;
    `tag(mono, rate)` the listener; `never` the classes that may not be heard; `holes` what stays
    silent; `bed` a sex scene; `violent` one filtered for violence as well; `instead`: no shot may be heard, and
    what stands for one (softscene.stand_in: "other", "as" what); `shots` those that are told of already."""
    lo, hi = scene
    full = [i for i, name in enumerate(names) if name != "LFE"] or list(range(len(names)))
    listen = lambda x, a, b: np.asarray(tag(x[full, a:b].mean(axis=0), rate), dtype=np.float64)
    before, after = listen(source, lo, hi), listen(new, lo, hi)
    n = min(len(before), len(after))
    knocking = scenebed.bed_spans(before, rate, hi - lo) if bed else []
    events = []
    for name, ids in GROUPS.items():
        if name == "shot" and not violent:
            continue
        was, now = before[:n, list(ids)].max(axis=1), after[:n, list(ids)].max(axis=1)
        for first, last in _runs(was, HEARD):
            by, sure = KNOWN_BY.get(name, (ids, 0.0))
            if before[first:last + 1][:, list(by)].max() < sure:
                continue
            k = first + int(was[first:last + 1].argmax())
            a, b = (min(hi, lo + int(s * rate)) for s in where((first, last), k))
            at, end, db = moment(source[full], a, b, min(hi, b + int(scenebed.HOP_S * rate)), rate)
            row = {"at": int(at), "name": name, "now": "lost"}
            other = name == "shot" and instead is not None
            if other and any(abs(at - t) < softscene.BURST_S * rate for t in shots):
                continue
            events.append(row)
            if name in ("knock", "door") and any(p < b - lo and a - lo < q for p, q in knocking):
                continue
            softened = violent and name in VIOLENT
            if now[first:last + 1].max() >= max(AGAIN, STILL * was[k]) and not softened:
                row["now"] = "own"
                continue
            if any(p < at + int(0.1 * rate) and at < q for p, q in holes):
                continue
            if other:
                shots = list(shots) + [at]
                stood = sounds is not None and softscene.stand_in(
                    new, source, full, at, min([hi] + [p for p, _q in holes if p > at]), db, softscene.named(instead, at),
                    key, rate, tag, sounds, (lo, hi), never)
                row.update({"now": "other", "as": stood} if stood else {})
                continue
            end = min([end, at + int(LONGEST_S * rate), hi] + [p for p, _q in holes if p > at])
            if not softened and _own(new, source, full, rate, (lo, hi), at, end, tag, never, ids, holes):
                row["now"] = "own"
            elif was[k] >= SURE and sounds is not None and sounds.by_kind.get(name):
                sound = sounds.pick(name, key + at)
                stop = min([hi, at + len(sound)] + [p for p, _q in holes if p > at])
                if softscene._land(new, source, full, at, stop, db, sound, rate,
                                   softer=softscene.SOFTER_DB if softened else 0.0):
                    row["now"] = "softer" if softened else "made"
    return sorted(events, key=lambda v: v["at"])


def _own(new, source, full, rate, scene, at, end, tag, never, ids, holes):
    """The film's own [at, end) put into `new` if, heard there, it is known for what it is and
    nothing of `never` is heard with it, wherever the listener begins (scenebed.attend)."""
    lo, hi = scene
    a = max([lo, at - int(softscene.BEFORE_S * rate)] + [q for _p, q in holes if q <= at])
    w = softscene._ramp(new.shape[1], [(a, end)], rate)
    made = np.array(new)
    made[full] = new[full] * (1.0 - w) + source[full] * w
    mid, reach = (a + end) // 2, int(1.5 * rate)
    p = max(lo, min(mid - reach, hi - 2 * reach))
    m = scenebed.attend(tag, made[full, p:min(hi, max(p + 2 * reach, end))].mean(axis=0), rate)
    if m[:, list(never)].max() >= scenebed.HEARD or m[:, list(ids)].max() < AGAIN:
        return False
    new[:] = made
    return True
