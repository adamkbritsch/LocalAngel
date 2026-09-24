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
| 5 | Violence and sexual content: audio+visual fusion, localisation, blackout fallback. **Wired, untrained** — the missing input is labelled frames, not code. See `docs/VIOLENCE.md` for the design, the costs and the kill criteria. |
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
2. ~~NudeNet throughput on person crops~~ **MEASURED 2026-09-23, and it killed the crop design.**
   See "Per-person crops are out" below. Whole-frame CoreML measured 35.6 ms/frame at 640 and
   77.1 ms at 960 on a quiet machine.
3. **Recall on out-of-focus background nudity.** The Vision half is now **verified working**
   (2026-09-23): `VNDetectHumanRectanglesRequest`, `VNDetectHumanBodyPoseRequest` and
   `VNGeneratePersonInstanceMaskRequest` all run from an ad-hoc-signed, non-GUI python subprocess
   with no NSApplication, in-process, never touching WindowServer — so no Swift helper is needed.
   Measured 78 fps end-to-end at 640x360 including JPEG decode, 57 fps at 4K; pose 110 fps; instance
   masks 59 fps and **capped at 4 instances**. Whether the crop actually recovers small-subject
   recall is still being measured. Mitigated by Vision person-crops at native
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

- ~~Does `SensitiveContentAnalysis` work under a self-signed identity?~~ **SETTLED 2026-09-23: NO.
  Do not revisit.** Two gates. The policy gate (`analysisPolicy == 0`) is a user setting and could
  be flipped. The entitlement gate is fatal: a binary that merely CLAIMS
  `com.apple.developer.sensitivecontentanalysis.client` under an ad-hoc signature is **SIGKILLed by
  AMFI before `main()`** (4/4 launches, "adhoc signed but contains restricted entitlements" /
  "Unable to retrieve certificate chain"). Without it, `analyzeCGImage` errors 30/30 with
  `MADService request has failed`. It needs a paid Apple Developer account and a provisioning
  profile, which Discretion's self-signed identity cannot carry. SCA is out.
- Whisper's behaviour on profanity, per risk 1.
- The Radarr full-library pull is cached — how often does it need refreshing in practice?
- Does the household actually want a `G` tier, or are `PG` and `PG-13` the real working set?

## Per-person crops are out of Pass 1 (2026-09-23)

The plan committed to Vision person-crops at native resolution. The underlying theory is CORRECT
and the effect is large — recall is a clean monotone function of subject height in MODEL-INPUT
pixels (reliable above ~32 px, coin-flip at ~21 px, dead below 12 px), and feeding the same pixels
in a 640 window instead of the whole 4K frame took recall from 0/13 to 13/13 on subjects 65-95 px
tall. Three measured findings killed it anyway:

1. **Nothing can propose the crop where it pays.** Vision returns 0 humans at 70 px subject height
   and 0 humans / 0 faces at 35 px — exactly the band where the crop wins. Seeding from a
   whole-frame 640m pass is worse. Both winning crop conditions were centred on ground truth; they
   were oracles, and the oracle is the whole problem.
2. **A tight crop loses detections the whole frame already gets** — FACE_MALE 0/21,
   FEMALE_BREAST_COVERED 0/14, FEET_COVERED 0/7 against whole-frame's 5/21, 4/14, 1/7. Those labels
   need the body context the crop cuts away.
3. **A crop costs full price.** 95% of per-frame cost is the fixed forward pass, so N crops cost
   N x a whole frame.

**Instead: whole frames at 960.** It is the cheaper lever, it applies everywhere rather than only
where a proposer looked, and it is effectively FREE — Pass 1 is **extraction-bound** (27.4 min/film)
not inference-bound (8 min at 640, 18 min at 960), so 960 hides entirely under extraction. Every
agent assumed the opposite before the numbers came in.

Vision is still used, just not to propose crops: person-instance masks remain the fallback masking
region when something is detected but cannot be localised, and pose gives torso geometry.

The crop idea moves to **Pass 2**, as an escalation on the small set of moments Pass 1 already
flagged — there the proposer problem is gone, because Pass 1 has said where to look.

## Calibration: both halves, because neither alone is enough (2026-09-23)

Thresholds are calibrated against real footage from Adam's own library rather than reasoned about,
using two sets he can label with a sentence instead of frame by frame:

- **Clean** — episodes known to contain no nudity (Phineas and Ferb, Avatar, Brooklyn Nine-Nine,
  Parks and Recreation; ~60 min across animation and live action). Every content-label firing here
  is by definition a false positive.
- **Positive** — Game of Thrones, which contains nudity. Firings here are the signal that must
  survive.

**Why both.** Clean content can only ever say "fire less", and the metric improves right up until
the detector stops working — tuning on it alone would drive every floor to 1.0 and report perfect
precision on a filter that never fires. Positive content can only ever say "fire more". Together
they give an operating curve, and `calibrate.best_floor` picks the highest threshold that still
keeps 80% of positive firings rather than the one with the best ratio, precisely so recall stays in
the objective.

**What this still is not.** Without frame-level labels a firing on positive content is "fired", not
"correctly fired" — there is no way to know which GoT frames actually contain nudity. So this is a
SEPARATION measure, not precision and recall. Real recall needs the hand-tagged ground truth in
Phase 4. Floors are capped at 0.60 until then.

`MALE_BREAST_EXPOSED` is excluded from the false-positive count: a shirtless character in Avatar is
a correct detection that is never masked at any tier, and scoring it as an error would tune the
detector against right behaviour.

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
