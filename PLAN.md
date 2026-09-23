# Discretion — plan, risks, open questions

Phases, in build order. Full design and the Phase 0 verification record live in
`~/.claude/plans/project-content-filtering-app-fancy-twilight.md`.

## Phase order differs from the original spec

The spec built the ASS overlay first and the masked render last. That is inverted here: the target
is **Plex everywhere**, and Plex burns a drawing-based ASS mask in server-side, forcing a 4K HDR
transcode — so the overlay is the path that does NOT work on the target clients. The render is the
deliverable; sidecars are a QC instrument and an interchange format.

| Phase | Deliverable |
|---|---|
| 0 | Research, `CLAUDE.md`, `PLAN.md`. **Done.** |
| 1 | Pass 1 as a CLI on one film: extraction, cuts, ASR, lexicon, NudeNet, moments, assets, proxy, segment map |
| 2 | Minimal review UI: app shell, queue card, moment grid, keyboard decisions, language tab |
| 3 | Pass 2 as a CLI, render first: tracking, masks, DV re-injection, verification, upload. Then EDL / MCF / ASS |
| 4 | Accuracy harness: ground-truth tagging, recall and mask-coverage eval |
| 5 | Violence and sexual content: audio+visual fusion, localisation, blackout fallback |
| 6 | Full UI, and Visionary's leased `POST /api/yield` |
| 7 | Measure a real 5-film batch and replace every estimate with a measurement |

## Risks, highest first

1. ~~**Whisper may silently sanitize profanity.**~~ **RESOLVED and REFRAMED 2026-09-22.** Tested
   against nine ground-truth clips: whisper.cpp large-v3-turbo transcribed 8 of 9 exactly, and the
   ninth was not censorship — "Damn it" came back as the single token "Dammit", and `damn`
   (d-a-m-**n**) is not a substring of `dammit` (d-a-m-**m**-i-t). The real risk is
   **lexicon-vs-ASR orthography**, which every entry now covers with explicit fused and elided
   variants. Caveat: the test used synthetic TTS, so it is necessary-not-sufficient — confirm
   against real film audio in Phase 4, where music, effects and overlapping dialogue apply.
   A NEW risk surfaced in its place: **flash attention is ON by default in whisper.cpp 1.9.4 and
   silently zeroes every DTW timestamp** (`t_dtw = -1`, no warning at all). `-nfa` is mandatory and
   `asr.require_dtw` fails loudly if it is ever omitted.
2. **NudeNet throughput on person crops is the one unmeasured number** in the whole throughput
   table. CPU-only (its `providers` argument is dead code). Measured first in Phase 1.
3. **Recall on out-of-focus background nudity.** Mitigated by Vision person-crops at native
   resolution, pose landmarks, shot-level propagation and an optional `SensitiveContentAnalysis`
   second opinion — but it cannot be made perfect. The design guarantee is "never SILENTLY miss":
   uncertainty escalates to blackout or to a review card, and the coverage strip catches the rest.
4. **Gore does not localise.** Best open-vocab detector scores cgF1 24.6 against a human 72.8.
   Blackout is the correct default for violence, not a guessed box.
5. **Profile 7 dual-layer loses its enhancement layer.** Output is P8.1. Dolby's own spec calls the
   P7 base layer "HDR10 compatible", so the picture stays correct — but say so in the UI.
6. **Threshold portability.** The tonemap operator is a free parameter; any score threshold is only
   valid for the exact extraction chain it was calibrated on. Pin the chain, version it in the
   segment map, and invalidate calibration if it changes.

## Open questions

- Does `SensitiveContentAnalysis` work under a self-signed identity, or does its entitlement require
  a provisioning profile? If it needs one, SCA is skipped — it is a bonus signal, never a dependency.
- Whisper's behaviour on profanity, per risk 1.
- The Radarr full-library pull is cached — how often does it need refreshing in practice?
- Does the household actually want a `G` tier, or are `PG` and `PG-13` the real working set?

## Settled, do not re-litigate

- **Resolve is not in the render path.** It cannot re-inject an existing RPU at all: no UI import
  path, no Dolby Vision function anywhere in its scripting API. It also re-encodes everything it
  touches, which is the opposite of the job.
- **ASS/EDL/PlexAutoSkip are not delivery formats.** Kodi's "mute" is whole-packet discard plus an
  audio resync; PlexAutoSkip's is a client volume change and is LAN-only; Plex wipes third-party
  markers on re-analysis.
- **The filtered edition ships one E-AC3 640k track.** A mute forces an audio re-encode and Atmos
  survives none. The untouched original keeps it.
- **`640m.onnx` is the only detector model**, fetched at first run.
