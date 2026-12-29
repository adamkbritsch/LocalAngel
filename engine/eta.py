"""The remaining-time model behind every running step's ETA — Visionary's, ported 2026-12-26.

Visionary (its engine/eta.py) earned its rules on a 67k-frame
overnight encode: the naive `elapsed * left / done` extrapolation Expurgate used until now reads
any pause as slow work (a Plex stream holding a download for twenty minutes makes the ETA
twenty minutes longer forever) and any replay burst as fast work, and it shows a confident number
off the first two ticks. The port keeps the parts that are math about ANY unit — samples are
gated, the rate is work banked over seconds, the rate is withheld until there is enough of it,
and a live step never says zero:

  - accept_sample: a sample whose gap exceeds MAX_IDLE_TICK is a hold and is not rate evidence;
    backward or non-advancing time is not either (a re-anchored bank restarts cleanly);
  - rate = banked work / banked seconds — the time-weighted rate, which for uneven work (a hard
    scene decode, a throttled transfer) beats averaging per-report speeds;
  - MIN_EVIDENCE_SECONDS: no rate, and no model ETA, until a step has actually been moving for
    two minutes. Before that progress.tick falls back to the naive extrapolation so EVERY step
    shows a number from its first report (Adam, 2026-12-26: "an eta for every step") and the
    model takes over once it means something;
  - TAIL_MIN_SECS: a step still alive never claims zero seconds left.

Deliberately NOT ported, with reasons:
  - the two-regime contention correction (two_phase_eta): Visionary runs lanes overlapping and
    learns a contention factor k; the Expurgate supervisor works one film, one step at a time,
    so nothing competes and there is no k to learn;
  - the R_MAX_FPS replay-burst cap: Visionary's resume re-fired one callback per completed
    segment, so its frames could "run" thousands per second. The one step here that walks over
    finished pieces, the render, says its work itself (`from_work`), and those are in none of it;
  - TAIL_SECS_PER_KFRAME: x265's fixed per-k-frame finish cost has no analog in bytes or decoded
    frames; the floor alone carries the tail;
  - eta_model.py's on-disk persistence of k samples: there is no k, and a bank lives in the
    running step's own record, which begin() clears — a restarted step re-learns in two minutes.
"""

# A gap this long is a hold (waiting on Plex, a paused stream, a machine asleep), not a rate
# sample: banking it would price the hold into every second after it. Visionary: MAX_IDLE_TICK.
MAX_IDLE_TICK = 120.0

# No model ETA until the step has moved for this long. A rate from seconds of evidence swings on
# one slow report; two minutes averages it out. Visionary gated on MIN_RATE_FRAMES=300 too — a
# per-unit floor this code cannot have, since units differ per step (bytes, frames, segments).
MIN_EVIDENCE_SECONDS = 120.0

# A live step never says zero left. Visionary: TAIL_MIN_SECS.
TAIL_MIN_SECS = 20.0


def new_bank():
    """PURE. An empty rate bank: no anchor yet, nothing banked."""
    return {"done": None, "at": None, "work": 0.0, "seconds": 0.0, "first": None}


def accept_sample(df, dt):
    """PURE. Whether a (progress gained, seconds elapsed) pair is rate evidence. Same gate as
    Visionary's accept_sample, minus its fps cap (see module docstring)."""
    if dt <= 0:
        return False
    if df < 0:
        return False  # progress went backward: a restart or a corrected total, not a rate
    if dt > MAX_IDLE_TICK:
        return False  # a hold: the seconds belonged to waiting, not to working
    return True


def feed(bank, done, now):
    """Mutates `bank`. Records one progress report: anchors the first, banks the interval as rate
    evidence if accept_sample takes it. A sample that moves nothing but arrives within a hold gap
    banks its seconds as evidence of slowness (a slow encode IS the evidence); everything else
    just re-anchors, so the next banked interval is measured from here."""
    prev_done, prev_at = bank["done"], bank["at"]
    bank["done"], bank["at"] = done, now
    if prev_done is None:
        bank["first"] = [done, now]
        return False  # first sight: an anchor, not a rate
    df = float(done) - float(prev_done)
    dt = float(now) - float(prev_at)
    if not accept_sample(df, dt):
        return False
    bank["work"] += df
    bank["seconds"] += dt
    return True


def early(bank, done, total, now, started):
    """PURE. Seconds left before the bank knows its rate, or None: what came since the step's FIRST
    report, over the time since. What an earlier run had done is in that first report, and counted as
    done in this one it made a download that went on from its half say "9 s left" with three minutes
    to go (2026-12-29). The first report itself has only the step's own start to be measured from."""
    if not total or not done:
        return None
    then, at = bank.get("first") or (0, started)
    if done <= then:
        then, at = 0, started
    seconds = float(now) - float(at)
    if seconds <= 1.0:
        return None
    return seconds * (float(total) - float(done)) / (float(done) - float(then))


def from_work(made, seconds, left):
    """PURE. Seconds left of a step whose pieces are not alike and which knows their work: `left` of it
    at the speed `made` of it took `seconds`. None while this run has made nothing."""
    if made <= 0 or seconds <= 0 or left <= 0:
        return None
    return max(TAIL_MIN_SECS, float(left) * seconds / made)


def rate(bank):
    """PURE. Work per second the step has actually earned, or None until there is enough evidence.
    Time-weighted: total work over total banked seconds, never a mean of per-report speeds."""
    if bank["seconds"] < MIN_EVIDENCE_SECONDS:
        return None
    if bank["work"] <= 0:
        return None
    return bank["work"] / bank["seconds"]


def eta_seconds(bank, done, total):
    """PURE. Seconds left at the banked rate, with the tail floor — or None when the evidence is
    not there yet (the caller falls back to its naive extrapolation) or the step is finished."""
    k = rate(bank)
    if k is None or total is None or done is None:
        return None
    left = float(total) - float(done)
    if left <= 0:
        return None
    return max(TAIL_MIN_SECS, left / k)