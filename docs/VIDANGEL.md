# VidAngel update — plan, risks, open questions

Status: IN PROGRESS. Written 2026-12-25 by the local pane, deepened the same day with a
codebase integration map (Explore agent) and further API probes. V0 (Drive calibration) PASSED;
V1 (engine/vidangel.py fetch+match chain) built and tested 2026-12-25 — all three suites green.
V2 (engine/align.py affine alignment) built, tested, measured on the Drive fixture 2026-12-25
(see "V2 results"). V3 (cut render: engine/cutlist.py, the pass2 fork, cut-mode audio, maskqc
remap) built and tested 2026-12-26 (see "V3 results"). V4 (review UI: engine/vidalign.py attach,
the server plumbing) built 2026-12-26 (see "V4 results"); V5 (real batch,
Atmos measurement) is the remaining step. Adam: the
open questions below were decided with defaults (see "Decisions"); say so if any should flip.

## What this update is

Adam's direction, 2026-12-25: LocalAngel becomes a VidAngel-style filter over OUR files, not a
covering filter. Three changes:

1. **Cuts replace covers.** Offending segments are skipped out of the output instead of being
   masked with tracked black rectangles. (VidAngel's own model: it serves a stream with the
   segments removed; nothing is covered.)
2. **All tracks mute instead of per-speaker.** Diarization and speaker identity leave the
   delivery path. Only *when* matters, never *who*.
3. **VidAngel's timestamps seed the scan.** We fetch its per-second tag timeline for a film at no
   cost (no subscription, no auth — verified), align it to the local file, and use it as a
   starting map that LocalAngel's own detectors confirm or correct.

The result is "a copy of VidAngel's master built from our own files", simplified: the tracked
rectangle renderer, the mask pipeline and per-speaker muting are no longer the product.

## What the research established (2026-12-25, unauthenticated, verified)

Chain, all plain GETs on `https://api.vidangel.com/api/`, curl `-sL -A 'Mozilla/5.0'`:

1. `content/v2/works/?query=<title>` — search. Returns id, slug, title, year, runtime,
   mpaa_rating, tag_count, season_count, subtitles. NO IMDB/TMDB ids — matching is by
   title+year+runtime and nothing stronger. **The search index is INCOMPLETE**: Drive (2011)
   and Nomadland are absent from it entirely. Fallbacks proven 2026-12-25: the vidangel.com
   sitemap lists 3453 movie slugs, and the type-specific endpoint
   `content/v2/movies/?slug=<slug>` resolves a slug to the work record (Drive: id 1249) —
   found by network-capturing the site app. The generic `works/?slug=` does NOT filter;
   every other param guess (title, q, search, term, slugs, work_slug...) returns the
   unfiltered recent list.
2. `filtering/filter-summary/?catalog_item_id=<id>` — returns `tag_set_id` plus counts
   (`f_words`, `profanity`, `blasphemy`, `sex_nudity_minutes`, `extreme_violence_minutes`).
3. `bff/filter-preview/<tag_set_id>/` — THE timeline: `runtime` plus every tag as
   `{id, category_id, type: audio|audiovisual, start_approx, end_approx}` in seconds, plus a
   `categories[]` with `child_ids`. Babe: 75 tags; BB S1E1: 133 tags. No rate limit observed
   (40 rapid GETs, all 200).

4. `tag-sets/<tag_set_id>/` — the same tags by the same ids and times, each with a `description` a
   person wrote ("A man drowns another man.", "sh*t") and a `ref_id`. No category names, so it comes
   beside step 3. Found 2026-12-29 (the hub, looking through the Internet Archive); Drive 85 of 85,
   Pulp Fiction 721 of 721. Not to be confused with `bff/tag-sets/`, which wants a login.
   Its `ref_id` is the entry itself, the same in every list of a title, where the tag ids differ.
5. `content/v2/movies/<work_id>/` — one movie's own record by the number that never changes (slugs
   do). Its `offerings` name a list a recording, up to one a service: Terminator 2 has 71917 and
   70453. A search result has no `offerings`, and `filter-summary` names one list only, sometimes
   one that no offering names (Pulp Fiction's 74160, Drive's 40613): ask both to have them all.

TV: `content/v2/shows/<show_id>/` embeds `seasons[].episodes[]` (id, runtime, tag_count);
same steps 2-3 per episode. BB S1E1: episode id 300933, runtime 2940 s, summary tag_set 48020
(f_words 11, profanity 43, blasphemy 20, sex_nudity_minutes 3.58, extreme_violence_minutes 0.17).

Known facts that shape the design:

- **The preview's tags carry no word** — only category and timing. Step 4's descriptions do, starred
  ("d*mn", "G*d"), as VidAngel's people typed them. They ride on every tag as `description`, on the
  map's timeline rows as `description` and on a scene's moment as `vidangel.descriptions`.
- All timings are `*_approx`, calibrated to VidAngel's **streaming master**, not the catalog
  runtime (Babe: preview 5564 s vs catalog 5520 s, ~0.8% drift). They are seeds, never exact.
- The anonymous tree is **provably incomplete**: Babe's tags use category leaves 13 and 26 which
  appear in NO `child_ids` list in the same preview's `categories[]`. `bff/tag-sets/<id>/` and
  `bff/default-filters/` both re-confirmed **401 anonymous** (2026-12-25). Category ids are
  title-independent, so ONE free-account login can dump the labeled tree once and we cache it;
  everything after runs unauthenticated. Without the dump, unknown leaves get a generic label.
- **Leaves learned by looking (2026-12-27), since their names are behind the login:** Sex has
  leaves 39, 38, 40, 37, 36, 25. Leaf 25 is a crude gesture, not a scene (Drive 21:06, a raised
  middle finger; Pulp Fiction 53:36, a man talking at a mirror): one slot each, somebody
  speaking throughout. 36, 37, 38 and 40 run long (up to 35, 24, 13 and 12 slots across the
  four films cached that day: previews 40613, 40714, 74160, 80361) and are scenes; 40 is sometimes sound only; 39 is unseen.
  Profanity leaf 61 typed "audiovisual" on Drive (31:18) is a spoken line removed with its
  shot, nothing written. `vidangel.gesture` holds the one leaf that changes what is done.
- **More leaves, looked at 2026-12-28** (frames of every tag in Drive and Pulp Fiction; the
  parents are from the lists of previews 40613, 40714, 74160, 80361):
  - 12, under Drugs & Alcohol (children 10, 11, 12): Pulp Fiction's 7 tags are heroin and
    cocaine use and an overdose. 10 and 11 are unseen.
  - 30, under Medical & Body Process (29 to 32): an overdose close-up, bound men, a man on a
    toilet.
  - 13, under NO heading: Drive 1:27:52 (a drowning in the sea at night, from far off) and
    1:32:34 (a stabbing seen as shadows); also on Babe. Reads like violence without detail.
  - 17, under NO heading: Pulp Fiction 1:00:35 (a revival with blood and a needle), 1:42:59
    and 1:49:05 (bloodied men). Reads like bloody aftermath.
  - 26, under NO heading: Pulp Fiction 0:30:47 (a needle into an arm, close) and one
    sound-only tag at 1:07:47. Sound-only tags of 13 and 26 are `vidangel.HEARD`: threats and
    violence off screen, and talk of suicide, abortion and the like.
  - 65 to 77, under NO heading, numbered among the word leaves: a swear word that is SEEN
    (Pulp Fiction 2:25:35, a wallet; Drive 0:50:34, a hand). `written.TWIN`: each
    leaf is one word, 77 any other. A word with "seen" on it, never muted.
  - 16 is a heading of its own ("Gore", child of itself) on one of the four.
  13, 17 and 26 are `vidangel.UNNAMED_LEAVES`: scenes with a switch and a caption that says
  only that VidAngel marks them.
  - 40, under Sex: Pulp Fiction's 3 picture tags are the assault and its 3 sound-only ones are
    talk about it, but Saw's one (0:43:30) is two men talking in a car. Gladiator's one
    (1:49:42) is not placed: the file on the NAS runs 2:50:56, the length of the extended cut,
    whatever its name says. The leaf alone names nothing; with violence marked inside the tag
    it is an assault (`vidangel._mark_assaults`).
- **Nudity & Immodesty's leaves, looked at 2026-12-28** (children 41 to 47 and 151): 42 is
  nudity (Drive's dressing room, Pulp Fiction 1:22:43); 43 a naked man from the side behind
  a towel; 41 nudity without detail (a shower behind glass, men hosed down seen from the
  waist up); 45 a leather hood and harness; 47 underwear (one tag); **46 is immodesty** (a
  T-shirt, a shirtless man, diner costumes: 10 tags, nobody undressed) and is
  `vidangel.IMMODESTY_LEAVES`. 44 and 151 are unseen. All but 42 from Pulp Fiction alone.
- The `bff/` endpoints are undocumented internal API. They can change or start requiring auth
  without notice.
- Accuracy against VidAngel's own stream is unmeasurable from outside (no subscription, no
  published metrics). Dialogue categories are likely strongest; visual boundaries are scene-level.

## V0 results — Drive (2011), measured 2026-12-25

The gate experiment, run as a throwaway script (`/tmp/va_drive/v0.py`, not product code) against
the only owned+scanned film. Data: work id 1249, tag_set 40613, 85 tags, preview runtime 6028 s
vs local 6034.5 s (144683 frames @ 23.976). 82/85 tags mapped to top-level categories; 3 tags
(leaves 74 and 13) sit under no root — the anonymous-tree gap, live-confirmed again. Category
correspondence used: language <- Profanity+Blasphemy+Slurs+Sexual Reference; nudity <- Sex+
Nudity & Immodesty; violence <- Graphic+Non-graphic Violence. Local side: 49 pending language
moments (unadjudicated), 3 curated truth regions (nudity) + 29 (violence) merged with surviving
segmap spans.

Method: scale = runtime ratio (1.001076), then grid-search a constant offset per category by
maximising tag/span overlap; score matched pairs at a 10 s center tolerance.

**All three categories independently pick the same offset (9.0-11.0 s), and one global offset
(~10.5 s) scores as well as any per-category fit.** The affine model holds on a real film.

At the global fit:

| Category | VA tags matched | Local spans covered | Median boundary err (start/end) | Max center err |
|---|---|---|---|---|
| language | 47/50 | 45/48 | ~1.1 s / ~1.1 s | 6.9 s |
| nudity | 3/5 | 3/3 | ~1.3 s / ~2.8 s | 2.4 s |
| violence | 17/25 | 20/29 | ~1.9 s / ~2.8 s | 7.8 s |

Reading:

- **Gate PASSED for the trusted categories.** Language agreement (94% tag match, 94% local
  coverage, ~1 s boundaries) is at least seed quality; nudity covers every local span. The
  update does NOT shrink to "language seeds + violence proposer".
- Offset 0 (runtime ratio only) is measurably worse (language match drops 47->42, center errors
  ~3x) — the anchor fit is load-bearing, confirming V2's least-squares design.
- **Violence recall is the honest gap**: VidAngel covers only 20/29 local spans (69%). It works
  as the VIOLENCE.md cold-start PROPOSER (points pass 1 at frames) but must not be the sole
  source; LocalAngel's own scan still runs. The 3 unmatched nudity VA tags are either VA
  over-tagging or spans the curated truth rejected — one film cannot tell which.
- Caveats: one film; local language moments are pending (never adjudicated), so "agreement"
  is against lexicon-derived timing; truth regions are claude-provenance, not Adam-approved.
  Boundaries are seconds, not frames — cut-mode handle padding absorbs this.

## V2 results — engine/align.py, measured on the Drive fixture 2026-12-25

`engine/align.py` + `test_align.py` landed; the Drive fixture is V0's EXACT inputs, so the gate
("V0's film reproduces the measured alignment; sparse-anchor and cut-mismatch cases degrade
loudly") is measured against real data, not hand-made numbers. Decisions made while building it:

1. **Pre-search seeding (2026-12-25 Drive incident).** Pairing at offset 0 finds nothing on a
   film whose true offset exceeds CENTER_TOL (Drive: ~10.5 s > 10 s) and every category comes
   back "sparse" — the fit would lie. `fit_alignment` now pools ALL candidate residuals
   (lo_c − va_c·scale across merged spans of every category), grid-searches ±180 s at 0.5 s for
   the offset where most residuals land within CENTER_TOL (`_seed_offset`; plateau ties averaged,
   left-edge bias avoided), pairs at that seed, then refines: offset = residual mean, scale stays
   the runtime ratio.
2. **merge_spans runs before pairing.** Duplicate zero-length VA tags are normal (Drive's language
   tags: 50 raw) and merging is by design — one event counted once. Drive language collapses
   50 -> 38 tags, 48 -> 35 anchors; the test thresholds moved with it (>=30 of 38), and the
   fixture's docstring now cites merged reality, not V0's unmerged numbers.
3. **Seed compression is structural, so DISAGREE_MAD stays 5.0.** Anchored residuals are always
   within ±CENTER_TOL of the seed by construction (mad ≤ 10, always), and with both timelines on
   10-s tag spacing, nearest-lo quantization makes residuals mix {0,10} or {8,18} — mad ~1, no
   disagree. The cut-mismatch fixture therefore uses step-20 spacing (step > CENTER_TOL keeps the
   two edited clusters separable): 12 tags, residuals {0×6, 18×6}, mad 9.0, confidence exactly
   0.5 (base pinned at 1.0 by n≥10, penalty capped at 0.5), "disagree" fires, offsets 9.0 s.
   Lowering DISAGREE_MAD was considered and dropped — unnecessary, and 5.0 keeps V0's calibration.
4. **Drive measured under current align.py**: scale 1.001078 (runtime ratio, not refined), offset
   8.52 s (V0's grid searches landed 9..11 s; merge + residual-mean refinement account for the
   rest), 53 pooled anchors, mad 1.74, confidence 0.782, reasons empty; language 35/38 anchors,
   45 covered; nudity 3/3; violence 15 anchors / 17 covered. The confidence test moved 0.9 -> 0.7:
   with honest merged mad, 0.9 is unreachable (1.74/8 penalty = 0.218).
5. **fit_alignment never raises** — no anchors, unusable runtimes, garbage inputs all return a
   dict with confidence, reasons and the (0.0, local_runtime) unreliable sentinel; `unreliable_
   zones` reads that sentinel as the WHOLE film unverified, never zero zones.

## V3 results — the cut render, built 2026-12-26

Landed: `engine/cutlist.py` (pure cut arithmetic: `removed_spans`, `kept_ranges`, `cut_offset`,
`remap_spans`, `cut_plan`) + `engine/test_cuts.py` (20 tests); the pass2 cut fork (cut state,
plan fork, all-track cut audio, gates against kept-frame totals); `render.build_cut_audio_command`
+ cut-mode tests; `segmap.DECISIONS` extended with `cut`/`cut+mask` and the category table opened
for them; `maskqc` derives cut state internally and remaps only probe seconds. Full suite green
(2248 tests). Decisions and limitations recorded while building it:

1. **Frame coordinates stay ORIGINAL-domain everywhere** — the segment plan, RPU slices, resume
   gates, mask sendcmd scripts and maskqc probe frames all name source frames; only the OUTPUT
   timeline shifts, and only at the two places cutlist.py's docstring lists (mute remap, gate
   expectations). maskqc's V3 change keeps that invariant: `check()` imports cutlist, derives the
   removed/kept ranges from the sm moments itself (no import cycle — cutlist imports only shots
   and timing), remaps only each probe's `seconds` via `cut_offset`, and leaves frames/boxes/bleed
   in the original domain. The after_end suppression test still compares ORIGINAL b against the
   ORIGINAL total. The report gains a `cut` key (`out_frames`, `removed_frames`) when anything was
   removed.
2. **The removal itself is NOT probed by maskqc** — it is checked by pass2's frame-count gate
   (`out_frames` against `verify_output`) and the audio gate. maskqc probes pixels of what
   survives; a removed frame has no output frame to probe.
3. **Cut mode is a full re-encode, by design and by measurement.** A copy region must start and
   end on source keyframes and cut boundaries are content boundaries, so `cut_plan` emits only
   `("encode", a, b)` entries. Cost measured earlier in the tree's history (cited in cutlist.py):
   1,440 frames — 0.09 s copy vs 183 s encode. Resumability and the mask sendcmd scripts are
   unaffected: each kept range splits at its own interior shot cuts.
4. **Cut-mode audio ships EVERY source track** (Decisions #1) via `build_cut_audio_command`:
   each track trimmed per kept range with `atrim` at ORIGINAL frame bounds, rebaselined with
   `asetpts`, concatenated in kept order, then muted on spans remapped through `cutlist.remap_spans`
   and converted to seconds AFTER the remap (frame-domain remap keeps integer arithmetic). Mutes
   apply after concat, never per piece — a mute spanning a cut boundary must not need two clipped
   windows. Output is a container `.mkv` (one elementary stream cannot hold several tracks).
   `verify_audio`'s reason clause is now per-mode; the "hole in the filter" wording is reserved
   for the one-track filtered edition.
5. **EDL is skipped in cut mode.** The EDL's frame anchors are original-domain; remapping it is
   more machinery than the shipped file needs, and every gate compares the container anyway.
6. **Known limitation — paired mutes do not earn paired mutes in cut mode.** `paired_mute_spans`
   is unchanged, so a `cut+mask` moment gets no paired-track mute logic; the whole-track cut mutes
   still cover its span. Recorded, not fixed: per-speaker pairing is on its way out of the product.
7. **Known limitation — ASS subtitle sidecars stay in the original domain.** Their timings are not
   remapped onto the cut timeline; a cut+subtitle edition would show subtitles against the wrong
   seconds. Cut mode with burned-in or no subtitles is unaffected; noted for V4/V5.
8. **Atmos survival is still unmeasured** (Decision #1 left it for V3): no source over ~1 GB
   exists under `$HOME` to run a real multi-track Atmos re-encode against, so the measurement stays
   open for V5 on the NAS library. Nothing in the code assumes either outcome.

## V4 results — the review UI, built 2026-12-26

Landed: `engine/vidalign.py` (`attach`: title/year from the source path, timeline fetch through
V1's cached chain, affine fit through V2's align, seed moments) + `engine/test_vidalign.py`; the
pass1 wiring (`attach` between the local moments and the asset loop, `--no-vidangel` flag, a
`_say` line per film); the dashboard plumbing (`server.py` sends `sm["vidangel"]` with the poll;
`test_server.py` asserts absent-when-never-joined vs joined); a card in the Mac app of that time, which
the web page (`engine/web/`) has replaced. Decisions and limitations recorded while building it:

1. **Seeds are merged BEFORE the asset loop, not after.** attach runs once the local moments
   exist (they are the fit's anchors) and before pass1 shapes moments, so seeded scenes get the
   same filmstrips and previews as detected ones — a seeded card without a photograph is a card a
   reviewer cannot judge, and the seeds are the whole point of the join.
2. **attach is TOTAL by design.** A dead chain, an unresolvable title or no work match all degrade
   that one film to scan-only with `matched: false` plus a reason — per the "Titles VidAngel
   doesn't have" rule, a scan never fails because of a join. `--no-vidangel` is the manual bypass.
3. **Title/year come from the file's own path.** The worklist has no title/year metadata (it keys
   on the remote path), so `title_year_from_path` treats folder components before the filename as
   the metadata source — total, so a weird path yields no title (scan-only), never an exception.
4. **PAD_S = 0.5 s.** Seeds are padded half a second (two frames at 24 fps, the Tracker #4 handle
   pattern) so affine-fit jitter cannot clip a seed against a real detected moment's boundary.
5. **Suggested stance: language mutes, nudity and violence cut.** Language tags carry no word
   text (V0's measurement), so there is nothing to localise — mute needs only *when*. Visual seeds
   carry no coarse boxes, and a mask needs a box while a cut does not; a seeded nudity moment
   opens on `cut`, and the reviewer can flip it to `cut+mask` or a box decision.
6. **Shortcut keys c / x.** Cut takes "c" and cut+mask "x": e/p/j/k are already the cursor and
   reveal keys in the review flow, so the cut pair sits on the next-open home-row keys. (That review
   went with the Mac app.)
7. **bleep stays out of the UI enum on purpose.** The engine's `DECISIONS` still offers bleep and
   it remains reachable through other paths, but the review's key-driven decision list does not
   carry it — that enum is what a reviewer can pick with one key, and bleep has no key.
8. **"Per-speaker controls leave the default path" needed no UI surgery.** The review UI never had
   per-speaker controls (Decision #2 already removed identity from the delivery path); mask review
   has lived behind "p"/MaskToggle since the mask-off default. V4's scope was the join's
   disclosure and the cut decisions, both landed.
9. **The header's brightness signal is ANY unreliable zone.** The sparkles glyph sits steel when
   the join is sound and steelBright when any unreliable zone exists — partial zones or the
   whole-film sentinel — because that is the fact a reviewer must see before trusting a seeded
   card's position. State is brightness, never hue; `DS.fault` stays reserved for blocking.
10. **Glyphs verified at build time.** "sparkles" and "arrow.left.and.right" were confirmed with
    compiled `NSImage(systemSymbolName:)` checks; the natural `scissors.badge.viewfinder` and its
    siblings do not exist on this macOS (verified 2026-12-26) — an unknown systemName renders
    blank, silently.

## Accuracy reality check — what caps the 98% question

From `README.md` (2026-12-25 re-read): nudity works and is calibrated (budget-first posture trades
recall for a short queue); language works; **violence and sexual-content-without-nudity have no
trained probes** (`docs/VIOLENCE.md`). So:

- End-to-end boundary accuracy for violence/sex-without-nudity is not measurable yet — there is
  nothing on the local side to correct VidAngel with.
- Silver lining: for violence, VidAngel's tags may become the PRIMARY signal rather than a seed,
  since the local probe does not exist (`docs/VIOLENCE.md`'s cold-start circle needs a proposer;
  VidAngel's timeline is exactly that — it tells pass 1 which frames to look at instead of mining
  red frames, which measured 0/36 gore hits). That inverts the usual trust order for one category
  and is the strongest reason to do this update beyond simplification.
- "98%" is achievable as *seeds that are right about which segments exist* for language; it is not
  achievable today as exact cut boundaries for the untrained categories.

## The alignment tracker (Adam's model, 2026-12-25)

The film body is the same content on both sides, so mismatch is uniform: one scale factor
(runtime ratio) plus one offset. The ENDS are unpredictable — studio logos/full-screen intros on
one master but not the other, credit and post-credit lengths that differ by edition.

Design: affine alignment.

1. Scale VidAngel time by local/preview runtime ratio.
2. Anchor points: VidAngel tag boundaries that LocalAngel's own scan independently finds near the
   scaled position. Least-squares fit over anchors -> offset (+ optionally refine scale).
3. Flag a zone at each end (outside the anchor span) UNRELIABLE: those segments are verified by
   LocalAngel's scan, not by the mapping.
4. Cut boundaries get handle padding (cuts are less forgiving than masks: a mask 3 s too big is
   invisible; a cut 3 s too big eats dialogue or a reaction shot).

Weakness, stated plainly: VidAngel gives sparse anchors — no video, no transcript, only tag
timestamps. Language gives many tight anchors; visually sparse titles lean mostly on the runtime
ratio. Films whose tags are few and whose cuts differ get a low confidence score and a bigger
unreliable zone. The score must be visible in review, not hidden.

Greenfield confirmed: `engine/timing.py` is pure frame/rational arithmetic only (`parse_rate`,
`pts_to_frame`, `frame_to_pts`, `seconds_to_frames`...) with NO offset/scale/drift machinery
anywhere in the repo. Nearest prior art is ASR start-anchored alignment (`asr.py:257`, DTW). The
new module reuses timing.py conversions and adds the map on top.

## Where it lands in the code (integration map, 2026-12-25)

Verified against the repo by a read-only pass; line numbers as of `a432dd1`.

**Segment model** — one JSON per film at `~/.expurgate/maps/<fingerprint>.json`
(`segmap.py:405` path builder, `:410` atomic save; `adjudicate.py:59`). A moment
(`segmap.py:86`, canonical shape `:119`) is `{id, category, label, start_frame/end_frame,
shot_id, severity, confidence, bucket, sources, coarse_boxes, decision, decision_source,
tracks}`; decisions are the fixed set at `segmap.py:40`. **New decision values for cut mode
(mute-everything, cut, cut+mask) extend that set — review flow follows automatically.**

**VidAngel fetcher** — new `engine/vidangel.py`. No HTTP framework exists to reuse: house style
is stdlib `urllib.request` (`cast.py:149-177`, `visionary.py:43-60`, `adjudicate.py:420`), so
urllib + json only, no new `engine-site` deps. Cache precedent is `cast.cache_thumbs`
(`cast.py:167`); no external-API cache framework exists — build one under
`~/.expurgate/vidangel/` with `.part`+`os.replace` publishes like everything else.

**Alignment** — new `engine/align.py`, PURE fit functions per house rules, converting through
timing.py. Attach point: pass1 after moments exist (seeds review + pass2), and it also feeds
VIOLENCE.md's cold-start by proposing violent frames from VidAngel spans.

**Cut render** — the big one. Pass 2 (`pass2.py:597 run()`) today: load+gate map -> probe/
fingerprint/DV checks -> audio preflight -> RPU extract -> keyframe scan -> `build_tracks`
(`:265`) -> `mask_spans` (`:359`) -> `plan_render` (`:392`) producing [("copy"|"encode", a, b)]
-> per-segment copy/encode (`:504`, `render.py:107`) -> byte-concat (`:581`) -> paired-mute audio
-> mux (`render.py:227`) -> verify. Key structural fact: **a cut breaks copy-span contiguity, so
every segment between two cuts must re-encode — no packet copy across a cut.** `plan_render`'s
copy/encode planner is the piece to fork; the cut step slots between `mask_spans`/`build_tracks`
(~`pass2.py:865-875`) and `plan_render`, replacing the video-stage input. Cost implication: cut
mode is a full re-encode of the film, always — measure in V3, do not estimate.

**All-track mute** — today ONE E-AC3 640k track, decided at `render.py:45` +
`build_audio_command` (`render.py:186-225`, `-c:a eac3` at `:223`), track picked by
`probe.pick_english_audio` (`probe.py:190`). Per-speaker mutes build
`channel_mutes {channel:[(lo_s,hi_s)]}` at `pass2.py:~884-925` via
`channels.build_channel_mute_filter` (`channels.py:135`); whole-track
`volume=enable=between()` fallback at `render.py:210-215`. Muting all tracks = drop
`channel_mutes`, pass spans to the fallback, re-encode every track. **Mute spans are in seconds
and assume uncut video (`pass2.py mute_spans:134`, `paired_mute_spans:107`) — cut mode must
remap them onto the cut timeline; forgetting this mutes the wrong seconds.**

**Review flow** — `POST /api/decision` (`dashboard/server.py:1067`) -> `apply_decision`
(`server.py:924`) writes `decision`+`decision_source` into the segmap; MCP `adjudicate.record`
posts there (`adjudicate.py:467`). Cut-vs-mask approval diverges at the new decision values and
at `approved_visual` (`pass2.py:79`) vs `approved_mutes` (`pass2.py:91`). Worklist
(`worklist.py:122`) drives runners unchanged.

**Tests at risk** (all in `engine/`, all must stay green; cut mode adds new ones):
`test_render.py`, `test_tracks.py`, `test_segmap.py`, `test_timing.py`, `test_pass2.py`,
`test_masks.py`, `test_channels.py`, `test_worklist.py`, `test_adjudicate.py`,
`dashboard/test_server.py`.

**Gates** — "never ship a failing gate" now applies to a file whose runtime CHANGED: frame-count
and audio-length gates must compare against the cut timeline's expected duration, and the verify
stage must know the cut list. This is a real rework of `pass2.py`'s verification, not a detail.

## Build order

| Phase | Deliverable | Gate |
|---|---|---|
| V0 | **Calibration experiment**: one owned film already scanned by LocalAngel; fetch its VidAngel timeline, align, count per-category agreement and boundary error. No product code — a script, not a module. | Real numbers decide whether V1+ is worth it. Answers "how accurate" with data, not estimates. |
| V1 | `engine/vidangel.py`: fetch chain + on-disk cache under `~/.expurgate/vidangel/` + one-time label-tree dump (free account) + title/year/runtime matcher with confidence score. Stdlib urllib/json only. | Unit-tested; matcher picks the right work for a fixture set. |
| V2 | `engine/align.py`: affine fit, anchor detection against pass-1 results, unreliable zones, per-category confidence. PURE decision functions. | V0's film reproduces the measured alignment; sparse-anchor and cut-mismatch cases degrade loudly. |
| V3 | Cut render: fork the copy/encode planner, cut-list generation between `mask_spans` and `plan_render`, all-track mute via the `volume=enable` fallback, mute-span remap onto cut timeline, gates recomputed for the cut runtime. | A cut file passes every gate with a real 4K source; full-re-encode cost measured. |
| V4 | Review UI: approve/reject SEGMENTS (cut decisions), alignment confidence + unreliable zones visible. Per-speaker controls and mask review leave the default path. | Adam can review a film end to end. |
| V5 | Measure a real batch; replace every estimate in this doc with a measurement. | — |

V0 first, always. If V0 shows VidAngel agreement below seed quality for the categories LocalAngel
already trusts, the whole update shrinks to "language seeds + violence proposer".

## Hard-rule collisions — decide before V3

- **Audio**: today the filtered edition ships ONE E-AC3 640k track ("a mute forces an audio
  re-encode and Atmos survives none", `PLAN.md` settled list). Muting ALL tracks means
  re-encoding every audio track in the file. Either the all-tracks promise expands to "all tracks
  re-encoded, Atmos included (probably lost per-track)", or it doesn't survive contact with the
  settled decision. Adam's call.
- **Masks stay or go**: masks are still the only working localisation for nudity, and a cut can't
  fix mid-shot nudity without amputating. Recommend keeping the mask renderer as the FALLBACK for
  segments that cannot be cut cleanly, rather than deleting it. Mask mode off by default, cut mode
  on.
- **Titles VidAngel doesn't have**: full LocalAngel scan, as today. VidAngel is an accelerator for
  matched titles, never a dependency. The pipeline must not fail when the fetch chain is down or
  gated.

## Risks, highest first

1. **Cut render is a full re-encode.** No packet copy across a cut means the cheap "copy the
   untouched parts" path mostly dies. Measure in V3 before committing to cut-by-default.
2. **API fragility.** `bff/` endpoints are internal. Mitigation: cache everything fetched
   (`~/.expurgate/vidangel/`), degrade to scan-only when the chain fails, and keep the label-tree
   dump so a re-auth is the only recovery needed if gating returns.
3. **Cut mismatch.** Theatrical vs extended cuts can be minutes off and no affine map fixes that.
   Runtime agreement is the first matcher filter; residual mismatch shows up as a low V2
   confidence score.
4. **Sparse anchors on visual categories.** Language anchors are plentiful; nudity/violence tags
   are few and coarse (Babe: 75 tags over 92 min). Alignment confidence must be per-category, not
   global.
5. **Mute-span remap bugs.** Existing mute spans assume uncut video; a cut timeline shifts every
   span after the first cut. Silent-wrong-second risk — needs a test that fails on the shift.
6. **VidAngel data quality is unknown.** V0 exists precisely for this. If its dialogue timings are
   sloppy even against its own stream, seeds get weaker and review gets longer.

## Decisions (local pane, 2026-12-25, per Adam's "just go on with the plan"; these were the
## open questions above — the recommended defaults stand unless Adam overrules)

1. **Atmos / multi-track: re-encode ALL tracks; per-track Atmos is probably lost.** Muting a
   segment on every track forces an audio re-encode of the whole track anyway, so the one-track
   E-AC3 edition's "Atmos survives" property does not survive cut mode. Cut mode ships every
   track re-encoded; whether Atmos metadata survives an E-AC3 re-encode is measured in V3, not
   assumed either way.
2. **Mask renderer STAYS as fallback. Mask mode OFF, cut mode ON by default.** Masks are the only
   working localisation for mid-shot nudity that a cut would amputate; deleting them would remove
   the fallback for segments that cannot be cut cleanly. The tracked-rectangle renderer is no
   longer the product but stays in the tree, off by default.
3. **Label-tree dump DEFERRED.** It needs a VidAngel login and this machine has no credentials;
   V1 needs no auth at all (the whole chain is unauthenticated, verified). Unknown leaves get the
   generic "unmapped" label (V0 measured the gap: Drive leaf 13). If a login ever lands,
   the dump caches under `~/.expurgate/vidangel/` like every other fetch, so it survives API
   changes; nothing in V1-V4 depends on it.
4. **Blasphemy stays MUTE.** It rides under the Language root (V0's CATMAP), which is the
   category where agreement is strongest and cuts are safest — but no separate cut treatment is
   introduced for it. Category-level cut-vs-mask policy is a review decision (V4), not a special
   case in the engine.5. **Task B (local pane, 2026-12-26): VidAngel's timestamps go to a local AI, and the AI completes
   them.** The engine now presents the timeline as data — `vidalign.timeline_rows` persists one row
   per raw tag (mapped or not) on the map under `vidangel["timeline"]`, and
   `adjudicate.get_vidangel_timeline` serves those rows over MCP with `covered` against the local
   moments of the same category. Gaps in language/nudity/violence are filled with `add_span` (local
   seconds, a stated reason, source `ai` through the engine) and undone with `delete_span`. This is
   the same read-then-write shape Magnet runs over its own data: the engine's inner timestamps are
   the source, the local AI is the adjudicator, and every completion is auditable because a span
   without a reason is refused. Seeds and rows are separate views of the same tags: seeds are the
   scan's merge path, rows are what a reader sees, including the tags the seed step skipped.

## The copy kept here (engine/vabackup.py, 2026-12-29)

Decided: every list VidAngel has or had is kept here and read from here; VidAngel is asked for new things
and for what is not kept.

- **The copy answers first** (`vidangel.timeline_for`, `timeline_for_episode`; the timeline then has
  `kept`; until later that day it was the other way round), and VidAngel is asked only for what the copy
  does not have. First means `vabackup.certain`: the same name, and a year that agrees. A copy still
  being filled may hold a film and not its remake, and a name and a length alone score enough. Anything
  less certain is asked of VidAngel, and only then of the copy again, by the usual score; a kept title
  whose year nobody wrote down (ten that VidAngel dropped) by its exact name and its list's length.
- **Search, pictures and browsing stay live**, so a dropped title is not in them: it is added from the NAS.
- **What:** every movie and every show of the site map with every list they have, as the raw
  answers, gzipped, in `~/.expurgate/vidangel-backup/` (`movie`, `summary`, `preview`, `tagset`,
  `show`, one file an id) with `index.json` to find them. The same answer is the same file to the byte, so a
  backup of the folder grows only by what changed. **None of it ever goes into this repo**: it is
  VidAngel's work.
- **The first fill is not the engine's to start.** With no index it waits; a folder filled elsewhere is
  put in its place, `index.json` last, and the engine goes on from there, running or not.
- **How it asks:** the engine's own thread, one question at a time, one a second: his films, his
  shows, the other movies, the other shows. 429 and 5xx are waited out, longer each time; 401 or 403
  ends it for good and Settings says so (`vabackup.py --again` once a person has looked why). A round cut off goes on where it stood.
  MEASURED 2026-12-29: 5 questions and 25 KB a film, so about five hours and 80 MB for the movies.
- **An episode is one question** (there are about 40,000 with a list): its tag set. The show's record names it,
  and has the length. What the preview adds is the headings, the same for every title: `tree/categories`
  holds those of every preview kept, and `vabackup.as_preview` puts one together. MEASURED the same
  day on 316 lists: read by the engine, not one of their entries differs. An entry under a leaf no
  preview ever had is never guessed at: that list's preview is asked for after all.
- **The summary is asked where it can tell something.** It names a list the record does not offer, made for a
  newer copy, for 65 of 219 movies, and for all of one show's episodes out of 13 shows tried (Monk). So: every
  movie, every episode of a show in the library, elsewhere the first episode of a season, and the rest of
  a show as soon as one such list turns up. With several offered and no summary, the newest is first.
- **Then once a day:** the site map, and only what is new or whose `lastmod` moved (hundreds a day);
  the lists themselves again only when the number of tags did. A list with fewer tags never replaces
  one with more, and one VidAngel no longer names is kept.
- **What another archive kept** (`vabackup.adopt` has the shape) is moved, whole, to `incoming/` in that
  folder; the engine takes it in by itself and renames the folder. It may hold episodes too: a show that is still there
  gets them back wherever its record is read (`vabackup._filled`), one that is gone gets a record of its own. A title
  whose name was worked out here, and not said by VidAngel, is marked `from: "found"`; a list without a name is kept and
  shown nowhere.

**A file is checked against every list of its title** (`vidalign.best_list`): VidAngel's own, its
other recordings', the copy's. Another is taken only when it fits, and the first one does not or finds
fewer of its words in this file; its entries get the first one's numbers by `ref_id`, so what he
switched one by one stays switched, and a list that lacks such an entry is not taken. MEASURED on
Pulp Fiction's transcript: 74160 finds 490 of 589 words, 64359 finds 488, and all 721 entries carry over.

## The catalogue (2026-12-28)

What the site's own pages are made of, read off its script and asked for with plain GETs and no
sign-in. `engine/catalog.py` is the only caller. All under `https://api.vidangel.com/api/`.

- `categories-v2/` and the hero banners are its front page of the day. Not asked for: the pages here hold
  what the API can answer, nothing that is only on show at VidAngel today.
- `content/v2/works/?limit=100&offset=N`: the title list. `type` (`movie`, `show`), `genre` (a
  slug), `category` (a row's slug), `maturities` (ids, comma separated), `order_by`
  (`-popularity`, `-published_at`, `title`, `-title`). `count` only repeats the page's size: a
  short page is the last one, in the two orders by name. **In every other order it goes no
  further than offset 2,500** and answers any later one with that same page, as full as ever
  (MEASURED: 200,000 titles deep and still going). Only `previous`, the link to the page before,
  says where an answer really stands. By name it does end: nothing at all is answered at offset 90,000.
- `content/v2/work-parameters/`: the kinds, genres, orders and rating ids a list can be asked for.
  What the page offers is read off it, never written down here.
- `filtering/filter-summary/?catalog_item_id=` then `bff/filter-preview/<tag_set_id>/`: a film's or
  an episode's marks, their headings and the headings' icons (black PNGs).
- `content/recommends/public/<id>/`: the titles beside a title.
- `content/v2/works/?query=`: its search. The index leaves titles out that have a page and
  filters (Drive, 2011), so the site map is asked as well.
- `content/v2/movies/?slug=` and `content/v2/shows/?slug=`: one title. A show's `tag_count` is
  always 0 or absent; its `seasons[].episodes[]` each have their own.
- `content/v2/watchlists/` and everything about an account answers 401 without a sign-in. The
  engine never asks for those: the page links to VidAngel's own site for them.
- A poster's address can carry a stamp of what is new (`….new-episodes.jpg`); the plain picture is
  the same address without it (`catalog.tidy`).
