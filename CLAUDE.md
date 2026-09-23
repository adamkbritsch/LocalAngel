# Claude instructions — Discretion

Discretion scans movies from a 4K HDR/Dolby Vision Plex library, finds nudity, graphic violence
and flagged language, lets Adam approve or reject each finding, then produces a filtered edition
where offending regions are covered by tracked opaque black rectangles and profanity is muted.

It is a sibling to **Visionary** (`~/topaz-overnight-pipeline`) and deliberately reuses its Dolby
Vision, HEVC and FTP code. Read `PLAN.md` for phases and open questions. The design spec and all
Phase 0 verification results live in
`~/.claude/plans/project-content-filtering-app-fancy-twilight.md`.

## It is NOT an appliance

Visionary is fully automatic. Discretion is not: Adam hand-picks at most **5 films**, and a human
review step sits in the middle of the pipeline. Pass 1 drains the whole queue, then review opens;
submitting one film's review starts its Pass 2 while he reviews the next.

## Working with NAS media

**Copy a file locally before testing it, and delete it when the test is done.** Never point a
decode at `/Volumes/...` directly. Measured 2026-09-23: extracting frames from a 29 GB 4K Dolby
Vision episode over SMB produced **35 frames in 13 minutes** against ~7,400 expected — a 40-hour
run — while a straight `cp` of the same file moves at tens of MB/s and the local decode then runs
at full speed. Random-access decode over SMB is not the same workload as a sequential read, and
the sequential number is not a guide to it.

This is also the shape the pipeline itself uses (download -> process -> upload -> cleanup), so a
test that copies first is testing what production does. Delete afterwards: the laptop holds one
film at a time by design, and a 29 GB leftover per test fills 740 GB quickly.

## Hard rules (do NOT)

- **Never modify or overwrite an original media file.** Every output is a new file or a sidecar.
  The filtered edition is `{edition-Filtered <tier>}` beside the original, never in place.
- **Never ship a file that fails a gate.** Inherited verbatim from Visionary's `dvcap.py`
  contract: there is NO uncapped, no-DV, no-frame-matched fallback. RPU missing, encode error,
  frame-count mismatch, DV lost, peak over cap, audio length changed -> the stage FAILS and ships
  nothing. A broken file IS the failure, never a degraded success.
- **Refuse Dolby Vision Profile 5 sources.** A P5 base layer is in IPTPQc2, so a YUV triple that
  means black in BT.2020 is NOT black in P5. The mask would be the wrong colour. Detect and decline.
- **Never use `-dolbyvision 1` on ffmpeg's libx265 wrapper.** MEASURED: it misaligns the RPU by
  exactly 23 frames, silently, and no standard verification tool catches it. `auto` silently emits
  no DV at all on a P8.1 source. Feed y4m to the standalone `x265` binary with `--dolby-vision-rpu`,
  the way Visionary does.
- **Never use the `fps` filter to sample frames.** MEASURED: it rewrites the time base and the
  source frame index becomes unrecoverable. Use `select='not(mod(n,N))'` with
  `-fps_mode passthrough -frame_pts 1`; then `frame = pts / 1001` exactly.
- **Never derive a frame number from a float `pts_time`.** Parse the integer `pts:` and convert with
  `Fraction` arithmetic. `topaz.declared_rate_mismatch` is a HARD precondition — a container that
  lies about its rate makes every derived frame number silently wrong, drifting with runtime.
- **Never bundle model weights or ffmpeg.** The repo is public. nudenet is AGPL in substance (the
  notice is inside the .onnx metadata) and the Homebrew ffmpeg is GPL. Both are installed/invoked on
  the user's machine, never vendored, never shipped.
- **Never commit or print secrets.** `~/.discretion/config.json` is chmod 600 and gitignored.
- **Respect Visionary.** Before heavy work, take a yield lease on Visionary's `POST /api/yield`.
  The lease MUST have a TTL so a crashed Discretion can never wedge the upscaling queue. Never ask
  Visionary to yield mid-`resolve` or mid-`upload`.

## Conventions (inherited from Visionary — keep them)

- Comments state WHY plus the live-caught incident date ("live-caught 2026-09-22: ..."), never what
  the next line does. The file history doubles as the incident log.
- User-dictated rules are tagged "(user-dictated <date>)" and are not softened without Adam.
- Pure decision functions are module-level, marked `PURE`, unit-tested directly, side-effect free.
- Every external command is built by a pure, injectable `build_*_command()` returning an argv list.
  Tests assert on argv, not on behaviour.
- Durable state lives in `~/.discretion/*.json`. **Tests MUST redirect every one of them** —
  Visionary polluted its live state dir five separate times.
- Atomic publish everywhere: write `x.part`, then `os.replace`. A hard kill must never leave a
  truncated artifact that resume would bless.
- UI (universal, user-dictated): no emojis anywhere; no left accent bars; hide inert controls rather
  than disabling them; state is brightness on the steel ramp, never hue. Decisions are distinguished
  by SF Symbol glyph plus brightness.

## Architecture

- `engine/` — all pipeline logic. **Python 3.9-compatible** (no `match`, no `X | Y` runtime unions)
  so it can run the way Visionary's does.
- `worker/` — a SEPARATE uv-managed venv for inference, invoked as a subprocess over a line-marker
  stdio protocol. The engine never imports it; it never imports the engine. This quarantines the ML
  dependency mess behind one process boundary.
- `macapp/` — SwiftUI + AppKit, forked from Visionary's sources and recoloured. Bare `swiftc`, no
  Xcode project. Window is 1080x620, identical to Visionary's.
- Server on **:8766** (Visionary owns 8765). UI polls `GET /api/state` every 1.5 s.

## Working on the code

- Engine tests: `cd engine && python3 -m unittest discover -p 'test_*.py'` — all green before any
  deploy.
- Build: `bash macapp/build.sh` (verify it prints `built:`).
- Preflight: `python3 engine/preflight.py --json` (exit 0 pass, 1 hard fail, 2 warnings).
- The app runs the engine from the built bundle — repo edits do nothing until a deploy.

## The app

- `bash macapp/build.sh` must print `built:`. It compiles five Swift files with a bare `swiftc`
  (no Xcode project), assembles the bundle by hand, and signs.
- **`-target` is explicit and load-bearing.** `swiftc` otherwise defaults the deployment target to
  the HOST OS, which is how Visionary ended up with a binary stamped minos 16.0 while its own
  Info.plist advertises macOS 13. Adding `-target` here immediately proved the point: at 13.0 the
  build fails on `onChange(of:initial:_:)`, a macOS 14 API used by the `SteelBar` lifted from
  Visionary — so Visionary's app would not launch on the OS it claims to support. 14.0 is this
  code's real floor.
- `Design.swift` is Visionary's design system lifted verbatim and recoloured. The steel ramp stays
  MONOCHROME; only the accent and stage moved to violet.
