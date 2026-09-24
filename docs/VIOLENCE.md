# Violence: what is detectable, what is not, and what it would cost

The goal changed on 2026-09-24: the filter has to find every nudity **or violence** moment and let a
person or an AI decide whether each one counts. Nudity has a detector. Violence has none, and this
document is the decision, not the detector.

It is written to be argued with. Every number in it is either traceable to a file in this repo or
labelled as an estimate.

---

## 1. The brief is wrong about one thing, and it changes the whole plan

"There is no violence detector at all" is true as a capability and false as an architecture. The
violence path is **wired end to end** and has been since it was written:

| Piece | Where | State |
|---|---|---|
| Policy: severity, category, localisability, whether audio is required | `engine/concepts.py` | done |
| Per-frame scores to spans, with a persistence rule and a gap rule | `concepts.spans_above` | done |
| Two-modality fusion (intersection, not union) | `concepts.fuse` | done |
| Spans to moments, confined to one shot, always `review` | `concepts.moments_from_spans` | done |
| The classifier: a logistic head on frozen 768-d embeddings, deterministic | `engine/linearhead.py` | done |
| The embedder worker (Apple Vision feature print, revision-pinned) | `worker/lib/run_embed.py` | done |
| Audio events (CED, 527 AudioSet classes, licence-clean) | `engine/audioset.py`, `worker/lib/run_audio.py` | done |
| The Pass 1 stage that runs all of it | `engine/pass1.py`, the "violence and sexual content" block | done |
| The gate that refuses to save a probe below 0.70 cross-validated AUC | `engine/train_probe.py` | done |
| Ground truth, partial-by-design, with examined spans | `engine/truth.py` | done |
| The mute rule for a masked violent moment | `engine/pairing.py` | done |
| Which speakers a panned event lives in | `channels.loudest_channels`, `channels.measure_channels` | done, unwired |
| Labelled frames for any concept | — | **missing** |

Pass 1 prints `probes: none trained yet — violence and sexual content not scored` and contributes
nothing. That is the correct behaviour and it is the only thing standing between this tool and the
failure mode the whole architecture was chosen to avoid: zero-shot CLIP scores **53.16 AUC on
UCF-Crime against a 50.00 chance line** and 17.83 AP on XD-Violence, while looking like it works.

**So the missing input is not code. It is a few hundred frames of Adam's own library, labelled by
eye, and a way to find which frames to put in front of him.** Everything below is about that.

The audio half is further along than it looks, and worth knowing before designing anything new.
`pairing.py` already implements the whole mute rule for a violent moment — nothing is muted on audio
evidence alone, a masked moment becomes mute-eligible only when over 80% of the picture is gone (or it
is a sex scene), and inside an eligible moment only the EVENT windows are muted, so a gunshot takes two
to four seconds and the scene keeps its dialogue. `pass2` calls it. And `channels.loudest_channels` and
`channels.measure_channels` exist for exactly the case a panned event needs — "a gunshot is not
confined to one speaker the way dialogue is" — measuring per-channel RMS and taking everything within
6 dB of the peak. They are called by nothing today only because no concept ships.

## 2. Why it has stayed inert: the cold-start circle, and one recorded failure

A probe needs labelled frames. Labelling needs a proposer. Nothing proposes a violent frame — NudeNet
hands back a box and a score and there is no equivalent for gore.

`engine/mine.py` was the first attempt and it recorded its own failure, which is the most useful
number in this document. **Measured 2026-09-24:** ranked across six titles chosen for their violence
(Deadpool, Game of Thrones S01E01 and S03, The Boys, Requiem for a Dream, The Witcher), the 36
reddest well-spread frames contained **no gore whatsoever**. They contained explosions and fire, sea
sunsets, a market stall, a bowling alley under warm house lights, red clothing, and a close-up of
lipstick.

Two reasons, and the second generalises: those samples are ten-minute excerpts and gore is a small
fraction of even a violent film, but more fundamentally **a graded feature is full of red that is not
blood, and blood in a dark scene is not especially red.**

## 3. The four questions, answered

### 3a. What is detectable frame-wise

**Blood and gore — yes, with one large caveat.** A wound, a bloodstain, a mutilation is present in a
single frame and a linear probe on a frozen embedding is a good tool for it: the published precedent
for this exact architecture (Q16) reached **0.97 F1 from roughly sixty labelled images**. The
embedder is already measured on this machine at **144.4 images/second**, so a 115-minute film at 2 fps
embeds in **1.6 minutes**.

The caveat is resolution, and the nudity path already paid for the lesson. Explicit-nudity detections
by detail resolution went **640 whole-frame 3 → 720p 4 → 1080p 6 → native 64** on 1,439 frames of
dense content, and recall is a clean monotone function of subject height in model-input pixels:
reliable above ~32 px, a coin-flip at ~21, dead below 12. **A wound is smaller in frame than a
person.** A whole-frame 640 px embedding of a 4K frame is the regime that failed for nudity, and
there is no reason to expect gore to behave better. See §5 for what to do about it.

**Sexual activity without nudity — partly.** A frame of an unambiguous act is classifiable. A frame
of two clothed people in a bed is identical filtered or not, and `concepts.py` already declines to
claim it.

### 3b. What needs shot-level pooling

**Fighting.** A single frame of a punch mid-air is ambiguous — it is a still from a dance, a sport, a
rehearsal. What distinguishes a fight is temporal: short shots, high inter-frame difference, repeated
impacts. Two features for that are already on disk and cost nothing:

- **Pooled embeddings per shot.** Mean and max over the shot's sampled frames. Pure arithmetic over
  vectors already computed; the map already carries `shots`.
- **The cached scene scores.** `cuts.txt` holds *every frame's* scene score — 75,860 of them for a
  52-minute film — so shot length and mean scene score over a shot are free. A fight scene is short
  shots with high difference; a dialogue scene is the opposite.

One trap, in the code rather than in the theory: `linearhead.fit` derives its guaranteed
non-divergent step size from the rows being **unit-norm** (`0.25 * XtX/n` with spectral norm ≤ 1).
Appending raw scalar features breaks that bound, and the failure mode is already on record — an l2 of
1e6 at a hand-picked step produced `nan` weights and scored a whole film against them. Any extra
feature has to be scaled into the same range and the docstring's derivation restated, or the head
needs its own normalisation step.

### 3c. What needs audio fusion

**Gunfire, and anything whose visual signature is shorter than the sampling interval.** Pass 1 samples
every 12th frame at 24000/1001. A muzzle flash is 1-3 frames, so the probability that it lands on a
sampled frame is about **k/12 — between 8% and 25%.** No visual probe can fix that; a detector that
sees a quarter of the gunshots in a film is not a filter.

The audio side is already built and already required for `fighting` (`needs_audio: True`). CED scores
**mAP 50.0** against AST's 45.9 and PANNs' 43.1, ships an 86.9 MB ONNX taking a raw waveform (which is
why there is no mel front end, no librosa and no numba anywhere in this project), and costs **0.0126 s
per window — a two-hour film in about 1.5 minutes.**

`concepts.fuse` intersects rather than unions, deliberately. **That has a consequence worth deciding
on explicitly: violence that happens off screen, conveyed by sound alone, can never become a card.**
A killing heard through a wall, with screams and no picture, is invisible to this design. Making
audio-only spans into cards is one line; the cost is that every action film's soundtrack becomes a
review queue, and that volume is unmeasured. **This is a decision for Adam, not a bug to fix.**

### 3d. What is honestly not detectable from single frames at all

Stated as a list because a filter that overstates itself is worse than one that does less:

1. **Implied sex and intense sensuality.** A still of two clothed people is identical either way.
2. **Threat and menace.** A gun held to a head with no shot fired has no visual signature that
   distinguishes it from a prop in a hand.
3. **Psychological and verbal violence.** Nothing in the picture.
4. **Off-screen violence** (see §3c) — audio-only by construction.
5. **Aftermath versus act.** A frame of a body says something happened; it cannot say what.
6. **Gore below the resolution floor.** §3a.
7. **Events shorter than the sampling interval.** §3c, with the k/12 arithmetic.
8. **Stylised or animated gore**, unless it is in the training set. A probe learns what it is shown,
   and 60 labelled frames of live-action blood say nothing about a cartoon.
9. **Spatial localisation of any of it.** The best open-vocabulary detector in Meta's own table scores
   **cgF1 24.6 on SA-Co/Gold against a human ceiling of 72.8.** `concepts.py` already answers this
   correctly: gore's default action is `blackout`, not a guessed box. A rectangle drawn where the
   model cannot point is a lie Adam would have to catch by eye.

## 4. The proposal, in the order it should be tried

### Stage A — propose labelling candidates from the audio track (implemented in this PR)

`engine/propose.py`. For each window where CED hears gunfire, an impact or distress, take the video
frames around it and put them on a sheet. The window is **asymmetric for gore** — leading the sound by
1 s and trailing it by 4 — because the shot fires and the wound is on screen for the seconds after;
`fighting` is symmetric because the blow and its sound are the same instant.

It reuses everything: the candidates are detection-shaped with a **full-frame box** (an audio event
localises nothing, and the whole frame is what a frame-level label needs), so `verify.build_sheet`
lays them out, `verify.record` stores the verdicts, and `truth.from_judged_frames` — also in this PR —
turns them into trainable truth with every judged frame recorded as *examined*, which is the half that
makes the negatives legitimate.

The whole pass is three commands, and none of them existed before this branch:

```
python3 engine/propose.py <scan-dir> --concept gore --rate 24000/1001 --stride 12
python3 engine/verify.py sheet <scan-dir> --source proposals.json
python3 engine/verify.py record <sheet.jpg> --true 3,7,19-21 --rest-false
```

**The frames are still there when you come to judge.** Worth stating because the opposite would sink the
whole loop: `runners._cleanup_source` deletes the 33 GB source after a scan and *nothing else*, so the
extracted frames, `detections.json` and `audio_events.npz` survive in scratch and a sheet can be built
from a film scanned weeks ago. The cost of that is disk — on the order of half a gigabyte of JPEGs per
film at 2 fps, which is an estimate rather than a measurement.

Each judgement now records **which view of the frame saw the detection** — `frame` or `person` — because
the only reason to re-judge anything is that the detector changed, and without that field a re-judging
pass could be done in full and still not answer the question it was done for. `verify.py coverage` keeps
the tiers apart and says so out loud when a store holds nothing but whole-frame judgements, which is
what the one in this repo holds today:

```
label                        true  false   sets  by tier
FEMALE_BREAST_EXPOSED          47    154     14  frame 47/154
BUTTOCKS_EXPOSED               43     57     11  frame 43/57
...
EVERY judgement here came from a whole frame. The person-crop tier has never been judged, so nothing
in this store says anything about what it finds.
```

`verify.py record` writes into `engine/judged_labels.json`, the store this repo already carries,
so a session of judging shows up in `git diff`. An index nobody names stays **unjudged** — not
judged false — because a frame nobody looked at must never become a negative. `verify.py coverage`
then says how much exists, per label and per title, and `python3 engine/train_probe.py gore ...`
refuses to save anything that does not clear 0.70.

**Its hit rate is unmeasured, and the first sheet is the measurement.** If it comes back with no gore
in it, it belongs in the same paragraph as the red prior and this document should say so.

Cost: nothing new. The audio matrix is already written by any Pass 1 run with audio.

### Stage B — expand from confirmed frames, not from a prior

`mine.cosine_neighbours` is already written and has never had a seed. One confirmed gore frame is
worth more as a **query** than as a label: the 768-d feature prints for every scanned film are already
on disk, so a single confirmed frame finds more like it across titles nobody has looked at, with mean
cosine similarity over seeds (mean, not max, so it does not return forty near-duplicates of one seed).

The cheapest possible bootstrap is one Adam already has in his head: he can name five timecodes from
memory. Extract those frames, embed them, and query. That is the whole cold-start problem solved by a
person who has seen the films, and it costs him a sentence.

### Stage C — train, and let the gate refuse it

`train_probe.py` already: requires 20 positives, cross-validates, and **refuses to save a head whose
AUC is under 0.70**, in those words, because that is the failure zero-shot prompting hid. Two changes
are needed before the first run, and the first is a defect rather than an improvement:

1. **`train_probe` could only train on ONE film — fixed, with the fix measured.** It took a single
   `--map` and a single `--embeddings`, so its 20-positive floor had to be met inside one title and the
   AUC it reported was measured *within* that title — exactly the number this repo distrusts everywhere
   else. `floors.judged_support` refuses to place a floor from fewer than three titles because "forty
   judgements from one film measure that film"; `linearhead.grouped_folds` and `grouped_cross_val_auc`
   exist for the same reason, and `train_probe.main` called the **ungrouped** `cross_val_auc` because
   with one film there are no groups to form.

   It now takes a repeatable `--film MAP EMBEDDINGS`, groups the rows by **fingerprint** (a rename on
   the NAS must not look like a different film), holds whole titles out, and refuses to save below
   `MIN_TITLES = 3` — the same floor the nudity side already states, as a visible flag rather than a
   hidden constant.

   **What that catches, measured on a synthetic case built for it:** three films whose positives differ
   from their negatives along a *different* axis each — a signal learnable inside a title and worthless
   outside it. Random frame folds report **AUC 1.000**. Whole titles held out report **0.500**. The old
   code would have saved that head and Pass 1 would have run it on every film in the library. The new
   code exits 1 and saves nothing.

   `train_probe` had no tests at all before this, which is how the single-film limit went unnoticed.

2. **Embed person crops as well as whole frames.** §3a. `worker/lib/persons.py` already finds people
   at native resolution and `frames.py` already writes a native-resolution detail stream; embedding
   those crops puts the wound at a usable size. This is the single change most likely to decide
   whether a gore probe works at all — and note it changes what a positive *means*: a crop label says
   "this person is bleeding", which is a better-posed question than "this frame contains blood".

   **It is not free, and the reason is worth checking before planning around it.** A detection row
   written by `worker/lib/run_detect.py` carries its `tier` and a frame-normalised `box`, but **not the
   person rectangle Vision found** — so the crops cannot be reconstructed from what is on disk. Either
   Vision re-runs over the sampled frames (measured at 57 fps at 4K, so a few minutes a film) or Pass 1
   starts persisting the rectangles, which is a small change in the worker and its report. Re-running
   is the cheaper first move because it needs no pipeline change and the answer is wanted once.

   And a person crop is a proxy, not the thing: gore on a body is inside it, gore on a wall or a floor
   or a severed limb is not. Expect it to improve the common case and to miss the rest, which is an
   argument for scoring **both** the crops and the whole frame rather than replacing one with the
   other — the same shape `persons.py` already uses for nudity, where crop detections are MERGED with
   the whole-frame pass rather than substituted for it.

### Stage D — only if A and B fail: a text-aligned embedder for ranking

The route `PLAN.md` names and nobody has tried: score frames zero-shot against prompts **purely to
rank what gets labelled**, never as a decision rule. Cost is why it is last: siglip2-base-224 measured
**30.7 images/second** against Vision's 144.4 (so ~7.5 minutes per film instead of 1.6), so400m at
2.45, and roughly **2.5 GB of torch and transformers** in the worker venv. Its licence must be read
from upstream before it is adopted, the way `ATTRIBUTION.md` reads every other one — a mirror card is
not a licence.

## 5. What it would cost

**Adam's time, which is the only scarce input.** A 48-cell sheet is about 2.5 minutes at a few seconds
a cell. The total depends entirely on the proposer's hit rate, which is why the first sheet matters:

| Hit rate | Sheets for ~100 positives | His time |
|---|---|---|
| 20% | ~11 | ~30 min |
| 10% | ~21 | ~1 hour |
| 5% | ~42 | ~2 hours |
| 0% | — | the proposer is wrong; record it and try Stage B or D |

**Compute, per film, none of it on the critical path.** Pass 1 is extraction-bound at 27.4 min/film;
embedding adds 1.6 min, audio 1.5 min, the proposer seconds. Both artefacts are already produced for
other reasons (the nudity veto path embeds; `fighting` needs the audio).

**Disk:** one `.npz` of 768-d float vectors per scanned film, plus an 86.9 MB model fetched once.

## 6. What this design will still miss, said plainly

Everything in §3d, plus:

- **Every frame between samples.** 2 fps is 1 frame in 12.
- **All of it, until the probe clears 0.70 AUC.** There is no degraded mode and there should not be:
  the WSVAD family's false-alarm rates go from 3.3% to 30% (MGFN) and 2.4% to 44.2% (VadCLIP) between
  benchmarks and ordinary footage, which their authors attribute to severe scene overfitting. A filter
  behaving that way on family dialogue feels broken, and a broken-feeling filter gets switched off.
- **Anything the labelled set does not contain.** Sixty frames of live-action blood is a probe for
  live-action blood.

## 7. Kill criteria, so this does not become a permanent maybe

Record the outcome next to `mine.py`'s red-prior paragraph either way:

- First proposal sheet contains no positives for the concept → the proposer is wrong. Stage B or D.
- Fewer than 20 positives after five sheets → the concept is too rare in this library to train on
  Adam's own material, and the honest answer is that Discretion does not detect it.
- Grouped cross-validated AUC below 0.70 → `train_probe` refuses to save it. Do not lower the floor.
  Lowering it is how a queue fills with noise, and a queue full of noise is how a filter stops being
  used at all.

## 8. What is verified and what is not

**The loop closes mechanically, and that is tested.** `test_propose.LabellingLoopTests` drives the
whole join on a synthetic scan — 200 extracted frames, a CED matrix with gunfire at two windows, a
scream at a third and a window of pure Speech that must propose nothing — through `propose.main`, a
real contact sheet rendered by `verify.build_sheet`, `verify.record`, `truth.from_judged_frames`, and
out the far end at `concepts.training_rows`, which is exactly where `train_probe` starts. Twelve
judged frames become twelve training rows, and **the 188 frames nobody looked at become neither
positives nor negatives** — the guarantee the whole partial-truth format exists for.

Every piece of that path existed before and the probe still could not be trained, because nothing
joined them up. Unit tests on each piece would have passed the whole time.

**What is NOT verified, and the first of these is the one that decides the design:**

- **The hit rate.** `propose.py` has never seen a real audio matrix from a real film. It is tested
  against synthetic 527-class rows, so what is proven is that it proposes frames from the windows the
  audio named and ignores a louder Speech window — not that those frames contain gore. The red prior
  was equally well-formed and returned 0 of 36. **The first sheet from a real scan is the
  measurement**, it costs about 2.5 minutes, and §7 says what to do with either answer.
- **The asymmetric gore window (1 s lead, 4 s trail) is reasoned, not measured.** One constant.
- Every external figure in this document is quoted from a comment in this repo recording a measurement
  made on Adam's machine. I re-derived none of them; the k/12 sampling arithmetic is mine.
