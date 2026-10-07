# Live pipeline UI (2026-10-06)

Adam: "update the app's ui, like completely rethink it, I want to see what's happening."
Scope he chose: the film pipeline, live, and why a film is waiting or stuck. Fixed window size.
Layout C: a sidebar of films, the selected film's detail on the right with its step timeline above
the review. He approved it and said to build it.

## Engine

- `engine/progress.py` keeps one record per film: twelve steps (download, extract, structure,
  transcribe, detect, checks, previews | review | fetch, render, qc, upload), each with status,
  start/finish times, done/total in a unit (bytes, frames, segments), an ETA from the rate so far,
  and a detail line. The record also holds the current wait reason (with `since`) and the last error
  in the engine's own words.
- Pure functions (`begin`, `tick`, `finish`, `fail`, `wait`, `view`, `summary`) are unit-tested.
  An active handle (`activate`/`step`/`progress`/`done`/`waiting`/`failed`) lets pass1, pass2, the
  downloader and the stream gate report without new arguments; one supervisor works one film at a
  time, so one active record is enough.
- The Review step is not reported. `view()` computes it from the segment map: decided of total,
  plus "transcript not read".
- The supervisor stores records in `~/.expurgate/pipelines.json`, throttled to one write every 2 s
  plus one at the end of each pass. `/api/state` adds `queue[].pipeline` (the live copy while
  the supervisor holds it, the saved one otherwise), a `status_line` sentence and readable `events`.

## App

- Window fixed at 1280x800.
- Header: the name, the status sentence under it, "Visionary paused" while the lease is actually
  held, then the cover toggle, calibration and Activate (Activated / Stopping / Activate).
- Sidebar (260 pt): each film shows a glyph for its phase (working pulses; waiting, failed, review,
  ready, rendered, queued), its name, one line saying what it is doing, and a progress bar while
  working. Selection is by remote path, so an unscanned film can be selected and stays selected
  when its scan mints a fingerprint.
- Detail: the film header (tier, DV, duration, Send to render, Remove), then the Pipeline card.
  The card shows a wait banner with its own clock and a failure banner, then the steps grouped
  Scan / Review / Render with progress, ETA, elapsed and per-step durations. Once Pass 1 is done and
  nothing is running, it folds to one row of three group chips; it unfolds itself when the film is
  working again or has failed. Below that come the review and coverage strip for this film, then a
  folded runner log.
- Bare decision keys only work when the review on screen belongs to the selected film.

## Visionary lease gaps closed in the same change

- `automation.enabled` = supervisor running AND not asked to stop (`Supervisor.armed()`).
- Deactivate calls `Supervisor.disarm()`, which stops the renewer and releases the lease
  immediately. A disarmed supervisor takes no new lease.
- The app starts the engine as `/usr/bin/python3 -I server.py` with a rebuilt minimal environment.
