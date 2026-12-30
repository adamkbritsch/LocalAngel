# New audio, made so that a picture can be made to fit it later

User-dictated 2026-12-28:
- "if you are talking about the 1:30 audio thing yes they did, but I want every mute covered with an audio thing"
- "plan the audio out with the assumption that later on we will create video to sync to it"

So THE SOUND IS THE MASTER. It is made first and judged by ear alone; a later step may redraw
mouths to fit it, and that step reads this audio and never changes it. No video step exists yet
and nothing here builds one. This file says what the audio has to keep so that one can be added
without making any voice again.

## How the audio is made

1. In this order: censorship, plot, acting that sounds like the character, and only then how well
   a word sits on the lips the film has today. Lips choose between two words that are equally good,
   never a worse word. At G the words are the silly ones.
2. One muted word: the new word in the character's voice. Where that sounds pasted in, the whole
   sentence is said again.
3. Until there is a video step the film's own mouths stay visible. So a sentence said again starts
   and ends with the real one, within a few frames, and keeps its pauses.
4. A voice keeps to the shot its line is in, and crosses a cut only where the film's own line did.
   A mouth can be redrawn inside a shot, not across a cut.
5. The film's clock is fixed: no frame is added or dropped, nothing is stretched to make room.
6. Nothing from the time of a swear word is ever used. That goes for the later step too: it is
   given the new sound, never the film's sound from that time.

## What is kept for every piece of new speech

The dry voice exists already (`voices.f32`: 48 kHz mono, no background, placed by film sample). A
piece also needs:

| What | Why a video step needs it |
|---|---|
| the dry voice, never only the mix | mouth models follow speech; music and noise mislead them |
| the whole sentence as it will be heard, voice only: the real words round the new one lifted from the background, the new one in its place | a mouth moves into and out of a word, and the models listen to what comes before and after |
| start and end as film samples AND film frames, at the film's exact rate (24000/1001, never 23.98) | sound and picture must land on the same frame |
| every word's start and end in the finished take, and every sound's where the aligner gives it | to check a drawn mouth against the sound, closed lips on b, m and p first |
| the text as said and the text it replaced | the check above; the second is never printed or shown |
| who speaks, as one id for the whole film | the right face, where two people are in the shot |
| the shots it touches (first and last frame of each), and per shot: picture showing or black | black needs no mouth; the rest is the video step's list of work |
| the level, the model and its revision, the seed, the fingerprint of the film and of the sound | a mouth belongs to exactly one take; a new take makes it stale, and that must be noticed |

Two people talking at once are two pieces, each with its own dry voice.

The whole sentence is `sentences.f32` beside `voices.f32` (mono, 48 kHz, 32-bit float), with
`sentences.json`: `{"rate", "samples", "sentences": [{"lo", "hi", "offset", "lines"}]}`, `lo` and `hi`
in film samples, `offset` its first sample in the file, `lines` the ids of the new words in it. The
sound step writes it from each line's `"around"`. A line behind a silent black screen has none: its
dry voice is the whole sentence. Measured on an encoded track (2026-12-29): a voice is at its film
sample plus the codec's 256 (5.3 ms), the same at every place.

## Where it lives, and for how long

- One folder per film AND level: G, PG and PG-13 say different words, and one may not overwrite
  another.
- It outlives the render: not a leftover, never freed with the segments. It goes when the film is
  removed from LocalAngel. Estimate: a few hundred MB for a film like Pulp Fiction.
- A take that passed is kept as it is. A new render uses it again, sample for sample, unless its
  text, its times or the voice model changed.
- The film itself is not copied. The video step reads its frames from the film on the NAS.

## What the render has to allow later

Changing the picture of a few shots without touching the sound, and the other way round. The
picture is already made in stretches and joined, so a shot with a new mouth is one more kind of
stretch. The gates stay: same frame count, Dolby Vision intact, every frame outside the named
shots unchanged.

## Who builds what

| Part | Chat |
|---|---|
| the record above, the dry voice, one folder per level | voices |
| the exact word times and the sentence round them | listening |
| the real words round a mute lifted from the background; the mix, made FROM the dry voice and never the only copy | scene-sound |
| the words | black-screen-text |
| keeping the folder after a render; not blocking a picture-only render | rendering |
