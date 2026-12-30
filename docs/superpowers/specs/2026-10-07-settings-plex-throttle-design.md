# Settings and the Plex throttle (2026-10-06/07)

Adam: "add a settings section like visionary has and include a plex throttle toggle like what
visionary has". The model is Visionary's header gear popover (macapp/Views.swift SettingsPopover,
PlexThrottleRow) and its engine/settings.py.

## Settings (engine/settings.py -> ~/.expurgate/settings.json)

| key | default | what it does |
|---|---|---|
| plex_throttle | on | On: no download or upload starts while the NAS stream-guard flag says someone is streaming, and a transfer already running when a stream starts is paced to 25 MB/s. Off: full speed. |
| yield_to_visionary | on | Take Visionary's yield lease while a pass runs. It is read at every take and renewal. Flipping it mid-pass releases or takes the lease at once. |

Both defaults match the behaviour before the settings existed. Settings are validated on read as
well as on write, so a hand-edited value cannot break the app's decoder. Unknown keys are dropped.
Writes are atomic (.part, then os.replace) and done under a lock. The file is kept apart from
config.json, which holds the FTP password.

## The throttle, compared with Visionary's

- Visionary detects a stream through Plex /status/sessions. LocalAngel keeps the NAS stream-guard
  flag over FTP, the same source the harvest uses. Any failure to read it counts as streaming.
- Visionary caps its DV lane at 25 MB/s. LocalAngel does that for transfers already in flight
  (streamgate.StreamLimiter + transfer.Pacer). It also keeps its stricter rule that nothing new
  starts during a stream.
- The stream check runs in the background. The transfer thread never blocks on an FTP login. The
  pacer is a ceiling: time spent asking does not count as time under the cap, and banked credit
  is capped at one poll's worth.
- The running step carries a note ("slowed to 25 MB/s for a Plex stream", or the actual reason
  when the check could not be answered). The note clears when the step ends.
- The stream wait wakes every 5 s, so a removal or switching the throttle off is noticed quickly.
  The flag itself is still read every 120 s.

## App

A gearshape.fill button in the header opens a 430 x 560 popover. It has three parts:

1. Setup: preflight checks, folded away when everything passes and open while a hard check fails.
   It re-checks every time the popover opens.
2. Settings: the Plex throttle and Pause Visionary rows, each with a blurb describing the current
   choice and a "Now:" line.
3. Advanced: recent runner failures, shown only when there are any.

The gear brightens when a protection is off and turns fault red when Setup is broken. Settings… is
on Cmd-, in the app menu. The switches are SteelSwitch (monochrome), because the system Toggle
draws in the accent blue.

## Endpoints

GET /api/settings, POST /api/settings (partial object), GET /api/preflight (about 1 s, never on
the poll path). /api/state adds `settings` and `plex` (the stream gate's last answer).

## Review

Three independent review passes (engine correctness, safety contracts, Swift) found 11 issues.
All were fixed with tests:

- the blocking inline stream check
- pacer credit banking
- lease races around Settings and the end of a pass
- a test touching the live settings file and Visionary
- a sticky throttle note
- the note's wording
- note wrapping
- a Setup fetch that could stay "checking" forever
- a stale Activate tooltip
