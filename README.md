# Discretion

A macOS app that makes a film watchable with the family, without skipping any of it.

It scans a movie from a Plex library, finds nudity, violence, sexual content and flagged language,
lets you approve or reject each finding, and renders a filtered copy: offending regions covered by
tracked black rectangles, flagged words muted per speaker, and the story playing through.
The original is never touched. The filtered copy lands beside it as a Plex **edition**, so the
client offers you a choice rather than replacing anything.

Sibling to [Visionary](https://github.com/adamkbritsch/visionary), which upscales the same library
to 4K Dolby Vision. Discretion reuses its Dolby Vision, HEVC and FTP code, and runs on port 8766 so
both can be open at once.

---

## What it actually does today

Being specific, because a content filter that overstates itself is worse than one that does less.

| | State |
|---|---|
| **Nudity** | Working, calibrated against the whole library. One label masks; see below. |
| **Language** | Working. Five categories, per-speaker muting, reverent deity terms distinguished from exclamatory ones. |
| **Violence** | **Not working.** The architecture is in place and no probe has been trained — the missing input is labelled frames, not code. `pass1` says so out loud. `docs/VIOLENCE.md` is the design, the costs and the kill criteria. |
| **Sexual content without nudity** | Same as violence: implemented, untrained. |

### The nudity calibration, stated plainly

Every detector label was measured against a library-wide sweep — a slice of all 648 films, of which
319 carry a G or PG rating and therefore contain no nudity by definition, making every detection in
one a certain false positive — and then against 363 individual detections judged by eye across 22
sample sets. That judged store is `engine/judged_labels.json`, and `python3 engine/floors.py` prints
what it says.

**There are two postures, and which one is loaded changes what "review" means.** The mode is recorded
in the calibration file and reported on the front page.

**Budget-first** was built for a shorter review queue: a label that mostly cried wolf was switched off
so it stopped producing cards at all. This is what Adam's machine currently runs.

| Label | Verdict under budget-first |
|---|---|
| `FEMALE_BREAST_EXPOSED` | **masks** at 0.60 on the live machine — but see below; on today's judged store that verdict no longer survives its own evidence |
| `BUTTOCKS_EXPOSED` | **review only** — 43 true / 57 false judged, and *every* false positive scored at or above the lowest true one, so no floor separates them |
| `FEMALE_GENITALIA_EXPOSED` | **off** — 0 true out of 30 judged across 7 titles |
| `MALE_GENITALIA_EXPOSED` | **off** — 0 true out of 32 judged across 8 titles |
| `ANUS_EXPOSED` | **unmeasured** — never fired on positive content, so nothing can be claimed |

**Recall-first** is for the semi-automatic goal: find every moment, and let a human or an AI decide
whether it counts. No label may resolve to `off`, no floor may be raised past the point where it
starts losing judged true detections, and `mask` — which pre-decides a black box with nobody looking —
needs overwhelming evidence rather than affordable evidence.

| Label | Verdict under recall-first | Floor |
|---|---|---|
| `FEMALE_BREAST_EXPOSED` | review | 0.40 — keeps all 47 judged true, admits 74 of 154 judged false |
| `BUTTOCKS_EXPOSED` | review | 0.25 — keeps all 43 judged true, admits all 57 judged false |
| `FEMALE_GENITALIA_EXPOSED` | review | built-in 0.15 — re-armed, see below |
| `MALE_GENITALIA_EXPOSED` | review | built-in 0.36 — re-armed, see below |
| `ANUS_EXPOSED` | unmeasured | built-in 0.15 — still fires, never masks unasked |

**What the switch costs, on the only frame-level ground truth in the project:** budget-first keeps 84
of the 90 judged true detections and admits 66 of the 273 judged false ones. Recall-first keeps **90
of 90** and admits **183 of 273** — about 2.8x the review load, for six moments that currently become
no card at all. Both numbers come out of `python3 engine/floors.py`, not out of this README.

**Three corrections worth stating out loud**, because an earlier version of this table asserted all
three:

- `BUTTOCKS_EXPOSED` was described as 43 true / **13** false. The judged store holds **57** false on
  that label. A box it placed on its own would be wrong about one time in two, not one in five.
- `FEMALE_BREAST_EXPOSED` was described as masking at 0.60 while admitting **none** of the judged false
  detections. That was true of the 70 judged at the time. With 154 judged false on that label, 0.60
  admits **16** of them, precision 0.73 — and even budget-first demotes the label to review on today's
  evidence. The live calibration is stale against its own store.
- Both `off` verdicts were reached on whole frames letterboxed to 640 px, where NudeNet downscales a
  3840-wide frame about six times and a body part is a few dozen pixels. A **person-crop tier** has
  since landed (`worker/lib/persons.py`): Apple Vision finds people at native resolution and NudeNet
  runs on each crop. Measured on 1,439 frames of dense content, explicit-nudity detections by detail
  resolution went 640 whole-frame 3, 720p 4, 1080p 6, **native 64**. So those verdicts judge a detector
  that no longer runs, and under "miss nothing" an off label is a guaranteed miss.

The app says which labels it is not looking for, on its own front page. A calibration that silently
disables a label is indistinguishable from a clean film, and the difference matters enormously.

`engine/calibration.py` holds the seam. With no calibration file the built-in floors apply and the app
behaves as it did before one existed.

---

## Requirements

Built and measured on one machine and pinned to it: an Apple Silicon Mac (M3 Max, 36 GB) on
macOS 26, with Homebrew `ffmpeg` (8.0), `x265`, `dovi_tool` (2.3), `mkvtoolnix` and `whisper-cpp`.
`python3 engine/preflight.py` checks every one and tells you the `brew install` line for anything
missing. It also checks things a preflight usually does not: whether the word list has anything
*in* it, whether the calibration the detector is about to obey actually parses, and — separately —
whether that calibration is still **true**.

That last one is not the same question. A calibration is a file that outlives the evidence it came
from: the judged store grows every time a sheet is judged, and nothing re-asked whether the verdicts
still followed from it. `calibration:evidence` re-asks on every run, against the posture the file
itself records. A verdict that can cause a **miss** — a label switched off while the store holds true
detections for it, or a floor sitting above one — is a hard failure that holds the gate, because there
will be no card and so nothing for a human to correct. A verdict that merely places a **wrong box** —
a mask whose precision has drifted, a mask on a label that has never once been right — warns loudly
and lets the scan run, because review recovers it. `python3 engine/floors.py --audit <calibration>`
asks the same question about any file, anywhere, and exits 1 if the store refuses a verdict in it.

Nothing is vendored. No model weights ship in this repo — they are fetched on first run, verified
byte-exact against pinned sizes, and the detector is `pip install`ed into its own virtual
environment on your machine. See `ATTRIBUTION.md` for why that distinction matters.

---

## Using it

First run — Expurgate needs nothing from Visionary, only its own settings:

```
cp config.example.json ~/.expurgate/config.json
chmod 600 ~/.expurgate/config.json     # it holds your NAS password and Plex token
```

Fill in `ftp_hosts` (tried in order), `ftp_user`, `ftp_pass` (and `ftp_port` if it is not 21) for the
NAS that holds the library, and `plex_url` / `plex_token` for cast names on the review cards (optional:
without them captions stay generic). Setup in the app's Settings, and `python3 engine/preflight.py`,
say what is missing.

```
bash macapp/build.sh          # prints: built: .../Expurgate.app
open Expurgate.app
```

Add a film with **add a film**, pick its tier (G, PG or PG-13), and arm the runner. Pass 1 scans and
uploads the review assets, then deletes its local copy — the laptop holds one film at a time,
because a 33 GB source cannot sit waiting for a human decision. Review happens with nothing local.
Submitting a review starts Pass 2 on that film while you review the next one.

The queue is five films. That is a constant, not a setting.

### The review screen

- **Bulk bar** above the grid. An empty predicate selects nothing; a preview names what it refuses
  before anything is written; undo restores the exact prior decision and source.
- **Moment grid** in the middle. One key per decision.
- **Coverage strip** pinned to the bottom. It is the only surface that shows where the detector
  found *nothing*, which is the only way a missed region is ever caught — so empty stretches are
  drawn as holes in a solid line, and option-clicking one adds a moment by hand.

### Letting an AI work the queue

The point of the review step is that somebody decides. It does not have to be a person looking at
explicit material: `engine/adjudicate.py` is an MCP server that exposes the same queue to a
vision-capable AI client. It lists films, lists a film's pending moments as data with no pictures so a
client can plan cheaply, returns one moment's evidence as the detected region **cropped with context**
(more useful to judge than a 640-pixel-wide whole frame, and it exposes less), and records one
decision at a time with a stated reason.

Three properties of it are load-bearing:

- **It is not a second write path.** Decisions are POSTed to the running engine on loopback, the same
  route the app uses, because the engine holds the lock that serialises read-modify-write on a segment
  map. A second process writing the same files would lose whichever update landed first — while Adam
  reviews in the app, which is exactly when an adjudicator runs.
- **`unsure` is a first-class answer** and it writes no decision: the moment stays pending, so the
  render stays blocked until a human looks. A forced binary produces confident wrong answers.
- **There is no tool that submits a film.** An AI can answer every card and report that nothing is
  left. Submit stays a human action.

Decisions it records carry `decision_source: "ai"` and an `adjudication` record with the reason, so a
later reader can always tell a machine's verdict from Adam's. `docs/ADJUDICATION.md` is the
copy-paste briefing that makes a fresh client competent at it — what the 18 labels mean, what each
decision does downstream, and when to say it cannot tell.

### Command line

```
python3 engine/pass1.py  <film.mkv> --tier PG     # scan
python3 engine/pass2.py  <film.mkv> --map <map>   # render
python3 engine/regroup.py <map> --work-dir <dir>  # re-derive from cache after a threshold change
python3 engine/batch.py                           # what a real batch cost, per stage
python3 engine/calibrate.py                       # per-label floors from scanned sets
python3 engine/floors.py                          # what the judged detections say, both postures
python3 engine/floors.py --audit <calibration>    # does that calibration still follow? exit 1 if not
python3 engine/adjudicate.py                      # MCP server: let an AI work the review queue
python3 engine/verify.py sheet <scan-dir>         # contact sheets of what fired, to judge by eye
python3 engine/verify.py record <sheet.jpg> --true 3,7   # and the verdicts, into the judged store
```

`regroup` exists because changing a threshold must never re-run inference. It refuses to write if
any decision would be lost, unless told a number it may lose.

---

## Things worth knowing before you trust it

- **Profile 5 Dolby Vision is refused outright.** A P5 base layer is in IPTPQc2, where the YUV triple
  meaning "black" in BT.2020 is not black — the mask would be the wrong colour. P7 dual-layer is
  converted to 8.1, which loses the enhancement layer; the app says so rather than burying it.
- **The filtered copy ships one audio track**, E-AC3 5.1/7.1 with the mutes applied. A mute changes
  PCM samples and Atmos survives no re-encode. Commentaries are dropped rather than carried
  unfiltered, because an unfiltered track is a hole in the filter. The untouched original keeps
  everything.
- **There is no uncapped fallback.** Any failure — missing RPU, frame-count mismatch, Dolby Vision
  lost, a mask that does not cover what was approved — fails the stage and ships nothing.
- **The slur list is a floor, not a ceiling.** Slurs are regional and constantly renewed;
  `~/.expurgate/lexicon.json` overrides the built-in list entirely.
- **Recall is the metric that matters**, not precision. A box slightly too large is acceptable. A
  region the detector never saw does not become a card at all, which is why the coverage strip and
  hand-added moments are load-bearing rather than polish.

## One legal note, and I am not a lawyer

The Family Movie Act (17 U.S.C. §110(11)) is written around making content imperceptible *during a
performance* in a private household. That language fits a non-destructive overlay cleanly. It does
not cover creating a **fixed filtered copy**, which is what the render path produces. This is a
private tool operating on films you own, and nothing it makes is distributed. Worth knowing before
you build a library of filtered copies rather than after.

## Licence

**Not chosen yet — there is no LICENSE file in this repository.** Until there is, the default
applies and nobody has permission to use, copy or modify this code, which is probably not the
intent for a repo the plan describes as public.

The position is at least simple: Discretion bundles no binaries and no model weights, so its own
licence is not constrained by anything it ships. It is constrained by what it *calls* — see
`ATTRIBUTION.md`, which records every dependency's licence read from upstream rather than from a
mirror card, including one detector whose weights declare AGPL-3.0 inside their own ONNX metadata
while the wheel's METADATA says MIT. That detector is `pip install`ed on the user's machine at first
run and never redistributed here, which is what keeps it out of the question.
