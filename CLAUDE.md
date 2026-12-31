# Claude instructions — LocalAngel

Called Expurgate until 30 December 2026, and Discretion until 24 September. **What only machines read keeps the old
names, on purpose** (`engine/dashboard/server.py`, at `STATE_DIR`): the repo directory `~/discretion`, `~/.expurgate`,
`expurgate.service`, the `EXPURGATE_` variables, `X-Expurgate-Token`, and `visionary.HOLDER`.

LocalAngel makes a filtered edition of a movie from a 4K HDR/Dolby Vision Plex library. Since 2026-12-27 it is
**VidAngel's experience with Activate in place of Play** (user-dictated; until 2026-12-30 it was called Start): a film opens on its title
page (poster, rating, length, description) with VidAngel's filters for that title laid out on
three shelves (Language, Sex & Nudity, Violence; a fourth, Other, when the film has a drug, a
medical or an unnamed scene), every one with a switch, down to single entries. Activate saves the
switches and runs the film straight through to its edition.

What a filter does is fixed, not a preference: a word is silenced where it is said, on every
speaker (user-dictated 2026-12-27: on all tracks;
muting the centre channel alone left it audible in the others); a scene is a whole black screen for its
length. Whether its sound goes too is
decided by what the scene IS first (user-dictated 2026-12-27; `engine/dialogue.py`): a sex scene
is always muted, and since 2026-12-28 is given its own background back without the people in it
("What a muted scene leaves behind", below); violence at PG-13 level or below (the film is rated PG-13 or lower, or
VidAngel files it as Non-graphic Violence) is never muted; anything else keeps its
sound while someone speaks and is muted otherwise. Not muted is not untouched: since 2026-12-29 every violent
scene behind a black screen has its shots, blows and cries exchanged for milder sounds ("A violent scene keeps
its vibe", below). The film's own rating rides on the map from
VidAngel's record (`sm["vidangel"]["rating"]`).
Nothing is cut, so the frame count never changes and the Dolby Vision metadata stays lined up.
VidAngel is the authority: each of its timestamps is pinned to the local word or scene, the file
is checked against the version the timestamps were made for (`engine/slotfit.py`) and REJECTED
if it cannot be confirmed, and a title VidAngel has no filters for is not processed at all.

**A scene heading's tag is filed twice: by its heading and by what VidAngel takes away
there.** Every tag is typed "audio" (VidAngel mutes) or "audiovisual" (it removes the picture
too), and the type does not always follow the heading (`vidangel.picture`). A tag under Sex
that is sound only is a full mute with the picture left alone (`vidalign.sound_seeds`), and
is its own switch under its heading. Reading a tag off its heading alone was the bug.

**A swear word never blacks the picture** (user-dictated 2026-12-28). VidAngel types some tags under its WORD
headings "audiovisual": a line it removes with its shot, a word on a wall (13 on Pulp Fiction,
1 on Drive at 31:18). For one day (2026-12-27) such a tag was a black screen with the sound
off for its whole stretch: on Drive, fourteen seconds of two men talking in a garage, for one
word that was pinned and muted on its own anyway.
- Under a word heading the type decides nothing. The tag is a word: pinned to the word heard
  in its slot and muted there, listened for again if nobody was heard, and muted as a
  stretch only if it stays unheard, exactly like every other marked word
  (`vidalign.scene_category` is None for it; `slotfit.word_tags` has always had it).
- It is counted with its word on the film's page and has no row of its own ("Profanity,
  black screen" is gone; a switch saved under that row's key changes nothing).
- A black screen exists only for a scene heading (`vidalign.PICTURE_CATS`), so one that
  overlaps a word is black for the scene's sake, never the word's.
- **A word that is SEEN and not said is the one exception** (a sign, a shirt, a phone): there is no other
  way to take it out. "A swear word that is seen", below.
- A map written that day still holds such a moment (`segmap.ONSCREEN`). Loaded now
  (`segmap.modernise`) its black screen is gone and its silence stays, on every speaker: the
  cautious side, since that map cannot say whether the word was muted on its own. A fresh
  scan makes no such moment.

**And a leaf can be a different thing from its heading** (live-caught 2026-12-27; user, of
Drive's debug reel: "it said 'sex scene' while the 2 men were talking in a restaurant"). The
free list names headings and gives a leaf only as a number. VidAngel's Sex heading has six
leaves, and leaf 25 is a gesture, not a scene: MEASURED by looking at the frames of the two
films that carry it (Drive 21:06, a man answers a price with a raised middle finger, one
second of a restaurant conversation; Pulp Fiction 53:36, a man alone at a mirror on the words
"go home, jerk off"). Read as a sex scene it was captioned "A sex scene", described to the
summary model as one, and muted for eight seconds of plot, because a sex scene's sound always
goes.
- `vidangel.gesture(tag)` knows the leaf. Its black screen is never merged into a scene of
  its heading, is labelled `vidangel.GESTURE_LABEL` ("Crude gesture": OURS, not a heading),
  reads "A crude gesture", keeps its sound while somebody speaks like any scene that is not a
  sex scene, and is its own row on the film's page ("Sex, crude gesture", key `gesture:Sex`).
  The heading stays on the moment (`vidangel.heading`).
- **Leaf 36 is not a sex scene either** (MEASURED 2026-12-28 on Pulp Fiction, by looking at
  all 8 of its tags: two men talking to a barman in a strip club by day, a hug under its neon
  sign, a woman licking a cigarette paper, a skirt blown up in a diner, two men tied to
  chairs in a basement, and one that runs up to and over the assault leaf 40 marks). Each
  was "A sex scene" with its sound off: 395 s, 367 s of it talk. `vidangel.apart(tag)` gives
  such a tag its own label (`CONTENT_LABEL`, "Sexual content": OURS) and everything the
  gesture has: never merged into a scene, its own row ("Sex, sexual content", key
  `content:Sex`), sound read off what is said. Leaves 37, 38 and 40 were looked at the same
  day and ARE scenes. ONE film only (Drive has no tag of the leaf): look again when a second
  film carries it.
- **An assault is not known by its leaf alone** (2026-12-28). Pulp Fiction's is three tags of
  leaf 40, and its black screen read "A sex scene", "A kissing scene" at G. The leaf cannot be
  renamed for every film: LOOKED AT the same day, Saw's one tag of it is two men talking in a
  car. What tells the three apart is that VidAngel marks violence INSIDE each of them, and none
  over Saw's or Gladiator's. `vidangel.extract_tags` marks those tags (`_mark_assaults`),
  `apart()` calls them `ASSAULT_LABEL` ("Sexual assault": OURS), and then:
  - the reason reads "A sexual assault" at PG-13, "An assault" at PG, "An attack" at G. Never
    kissing: his "lying is okay" is only "if the plot is still maintained";
  - its sound still always goes (`dialogue.SEX_LABELS`) and it stays on the "Sex" switch;
  - the summary model is asked exactly what it was asked before (`describe.ASKED_AS`), so
    every kept answer holds; G's gentle question is never asked of it, and no level shows an
    answer that tells it as love (`LOVE_WORDS`: "Two men kiss" was one softening away).
- **A caption never says more than the filing proves.** A word heading's tag that takes the
  picture read "Profanity on screen"; Drive's one (31:18) is a spoken line VidAngel removes
  with its shot, nothing written. (No black screen carries a word heading any more: above.)
- Before wording an unfamiliar leaf, LOOK at it in two films: the scan's `proxy.mp4` at the
  tag's slot plus the fit's offset. A black screen is the tag's whole six-second slot, so what
  it covers is mostly the film either side of the thing itself.

## The three levels, and everything VidAngel marks has a switch (engine/plan.py)

A film is made "starting from" G, PG or PG-13 (the user's three levels, 2026-12-28). The level is only where
the switches START; the page shows every one.

- **Words:** `lexicon.TIERS`, a severity floor per kind of word. G mutes every listed word;
  PG keeps hell, ass, piss and crap; PG-13 also keeps shit and bitch.
- **Where a switch starts is decided for each ENTRY, by what VidAngel's people wrote of it** (decided
  2026-12-29; `plan.starts`, the one place). A row is a heading, and one heading holds a peck and a
  bedroom, a shove and a stabbing. So:
  - a word goes by the word that was written ("d*mn", "G*d"), at that word's own level; one no list has
    goes by its row;
  - a scene or a remark goes by `levels.grade`: the mildest level it may stay in, "R" for filtered at all
    three, None for "nothing here can say", and then its row's rule holds as before;
  - an entry with nothing written goes by its row (`plan.default_for`).
  The page, the scan's cards, the edition's name and the count of custom filters all ask it, so a row can be
  on, off or partly on. Pressed, a partly-on one goes on whole, then off whole.
- **"Goddamn" is mostly two entries in one slot**, "G*d" (leaf 81) and "d*mn" (leaf 60): 642 of 1,428 "d*mn" on
  276 films' lists, where one slot off it is 34, which is chance. `vidangel.extract_tags` marks both, and both
  are muted at every level. Alone, damn stays at PG and PG-13 and God at PG-13. An unwritten entry of that
  row starts on wherever ANY of its words is muted. And where he switched nothing, the word HEARD has a
  say too: a "goddamn" is muted though "d*mn" is what was written (`plan.decide`).
- **A plan holds only what he switched himself** (`rule` says it is one of these). Until then the page sent
  every row, so an old plan's row that stands where the old rule put it was never touched and follows the
  new one; everything else in it he moved, and it is kept (`plan.by_hand`; every function converts by itself).
  A level moves only what he did not switch.
- **What a level changes is a list of settings, and each can be moved alone** (user-dictated 2026-12-29;
  `plan.SETTINGS`): the filters (strong, mild and childish swear words, God's name, kissing, revealing clothes, crude
  talk, talk about hard subjects, violence only heard, and six that are a whole heading: non-graphic and graphic
  violence, gore, drugs, medical, other marked scenes), "Silly words", gunshots, and the wording, which is a level of
  its own (`plan.wording`: how plainly a line says what happened; it opens no filter).
  - **FOUR POSITIONS** (decided 2026-12-31): Off, PG-13, PG, On. On filters everything under it, Off nothing, and on a RATING
    (`plan.RATED`) the app decides for each entry by how bad it is for that rating, whatever the film's level is, and filters what it is not
    sure of. **"Trust" in these notes is a position on either of the two**: until then there was one, called that, and it went by the
    film's level. A plan that has it saved is read as that level's rating, and at G, which is no rating, as if it had not been
    moved (`plan._today`, `_rated`). Every setting and every row has all four at every level; a single entry is on or off.
    A level puts what starts there on its own rating, at PG and PG-13: nudity, sex, suggestive content, both kinds of violence,
    drugs, medical scenes, gunshots. Nothing starts there at G.
  - MEASURED when one became two: in 3,469 films' lists (612,276 entries, with and without a reading) every entry does at each level what
    it did, with the toggle on and off, and so does a plan saved before, but for the old position at G, which is stricter now.
  - **What the page calls them** (`words.positions`): "Shown" or "Heard" for Off, by what most of its entries are
    (`picks.mostlyHeard`), "PG-13", "PG", "Censored". The toggle is "Selective AI Censoring - PG", by the level's rating, at G by PG
    (`picks.ratingOf`). "Trust", "On" and "Off" stand on no filter's switch there (`test_webpage`).
  - **A black screen is looked at by the strictest rating in it** (`plan.level_of`, `measure`; `edges.beyond` takes a moment's own
    `level` before the film's): a list on PG in a film at PG-13 has nothing left in sight behind it that PG would not have.
  - **TRUST LOOKS AT THE FILM** (decided 2026-12-30, `reading.py`, the scan's step `read`): how bad a thing is at its place, by the film's
    own pictures. Without Trust a heading's own rule and the floor say it (`plan.unjudged`). `reading.read(parts, places, fps, look, never)` IS
    THE CALL: the whole list in its order (`parts_of`: time, heading, sentence, the kinds of `levels.FLOOR` it has, what its sentence by itself says
    and why), where each entry lies in this file, and who shows a picture to the describing model (`seen.answers`). Back come, for every part that is
    `asked` (`plan.READ`: violence, gore, drugs, medical, and the three rows of a body), the mildest level it may stay at, or None, and one sentence why.
    - Two questions: how much blood is seen (none, a little, a lot), and whether somebody takes a drug. Every half second where the
      sentence is too much by itself, every second where it is not, in rounds, and no more of what is settled. One "a lot" keeps an
      entry out; it takes two pictures to be stricter than a sentence that lets it stay. A shooting without much blood stays at PG-13.
    - The sentence stands where a hard rule holds, where it is too much for another reason than its blood (`_BY_ITS_BLOOD`, by the judge's
      own `cause`: torture, a strangling, a part cut off, "covered in blood"), where nobody may look (`edges.unlooked`), where a picture got no
      answer, and where it names blood and no picture shows any: that was missed (a photograph in black and white).
    - **Nudity, sex scenes and sexual content** (decided 2026-12-30, `bodies.py`: `scene:Nudity & Immodesty`, `scene:Sex`, `content:Sex`; each its own
      setting, on Trust at PG and PG-13). It is the other way round there: a sentence that names something naked or an act keeps an entry out
      unasked, and of the rest EVERY half second is looked at. One picture with a naked body or sex in it keeps it out, and one with somebody
      undressed keeps it out at PG. NOTHING STAYS THAT NOBODY LOOKED AT (`plan.judged`): what a sentence lets stay is a guess for the page.
      Somebody who may be under 18, sexual violence and abuse are never asked about, never left in, and no picture is taken of them or within
      six seconds of them (`levels.floor`, `bodies.hard`, `reading._closed`).
      MEASURED on Pulp Fiction (12 entries left to the pictures) and About Time (4): what stayed was a neon sign, a cherry, a dress in the wind
      and a hand on a skirt; every bed, bath and bare back went. The model calls a man without a shirt naked. Two wordings that let him pass
      missed real nudity, so he goes, too: ask no milder question without looking at both.
    - **LOCKED** (decided 2026-12-30, `plan.locked`): a scene whose sentence itself (`levels.floor`) names somebody young in a scene of a body, the abuse
      of a child or sexual violence is filtered at every level, whatever is set for it, its list, its setting or the toggle. The page shows it greyed out on
      "Censored", "Always censored" (`picks.js`: `t.locked`, `immovable`; `dom.js` `fixed`). 763 scenes in 100 of 319 films are the first kind.
    - One reading serves every level. It is kept for the file (its fingerprint) and by who read it (`MARK`), entry by entry
      (`~/.expurgate/vidangel/readings`), and lies on each entry as `read`. Where nobody could look nothing is kept, each sentence is judged by
      itself and the scan says so.
    - NOT IN IT YET: the scenes in their order, what stands before and after a thing.
  - **THE JUDGE OF SINGLE SENTENCES** (`judge.py`, 2026-12-30) answers for violence, gore, drugs and what is medical: rules
    that read who does what to whom (`acts.py`) and weights of single words and pairs (`judge.json`) with two teachers: 5,200
    graded sentences and the ratings of 2,400 films. The weights may be one step milder than the rules, never for the kinds in
    `judge._FIXED`. IT HAS TO FIT THE RATING: hidden at PG-13 45 in 100 of the graphic violence of PG-13 films and 62 of R films, at PG
    17 of the milder violence of PG films and 50 of PG-13 films. The points of doubt are in the file, by heading; moving one, or a
    change to `acts.py`, `judge._mildest` or `judge._signs`, needs the measure again and new weights. NO SENTENCE of a list goes into it. Off, nobody asks it.
  - **THE HARD RULES ARE TWO** (2026-12-30). `levels.floor` holds under every switch and stays as it is, to the letter: a film
    without Trust comes out as it did. On Trust `harder.on_trust` holds for what a reading answers for (`judge.hard`): the floor and more
    words for the same kinds (a whip, a needle, a child held by the throat), less what films rated PG-13 are full of: a bloody nose, a wound
    that bleeds, somebody on fire go to the judge. A body opened, torn or cut up, blood that sprays, pools or covers somebody, torture stay out, and so
    does SOMEBODY YOUNG AS THE VICTIM under any heading (`harder.young_victim`: killed, dead, beaten by a grown-up, held under water, tied up; what
    young people do, or fall into, is for the weights), a blade into the head, the face, an eye or the neck of a person, somebody of whom pieces are eaten, people who melt. `harder.past_pg` is out at PG.
  - **GUNSHOTS ON TRUST** (`shotlevel.py`, 2026-12-30): the film's own shot, a soft one or another sound, one answer for PG-13 and
    one for PG, each by itself. Rules, no learning: what counts as ultra violent is a short list. `of(moment)` answers for a
    scene; nothing asks it yet (shotsound does, when Trust reaches the sound). G never asks.
  - `plan.judged` is the one place that asks: the entry's `read`, else its sentence (`plan.alone`: `judge.grade`; a word, and
    what is only heard, goes by the level's own table). The judge of single sentences is `plan.JUDGE`: it is asked
    for the kinds of `plan.READ` on Trust and nowhere else, so nothing moves with Trust off. Without an answer it is filtered. A reading may be as strict as it
    likes and one level milder than the sentence at most, never where a hard rule stands (`reading.limited`), and what is on
    the floor (`plan.hard`) is filtered whatever anybody says. `plan.unjudged` is what is done without Trust.
  - **NOTHING IS DECIDED BEFORE THE FILM IS PROCESSED** (decided 2026-12-30). For the page nobody reads: until the film's own reading is
    kept (`reading.kept(..., of=` the queue record's `fingerprint`)) a scene a reading answers for is `open` (`plan.summary`), has no side chosen and
    says "Decided during processing", and the counts of its row, setting and shelf say "about": the sentences' estimate and what is set by hand.
    What a hard rule holds is censored at once. After it each has its `why`. An entry set by hand there is kept also where it agrees
    (`picks.given`); its side pressed again gives it back. A film made before has no reading: open, and as finished as it was.
    The scan has the reading as a step of its own, before anything is decided
    ("Decide scene by scene", only where something is on Trust: `plan.weighs`). Where nobody can look, each sentence is judged by itself, nothing of a body stays, and the film says so.
  - `reading.MARK` None would be: nobody reads. Page and scan then go by the sentences, and the step is in no film's list (`server._pipeline_view`).
  - **The toggle beside the level** (`plan.trusts`; `set.trust` False where he turned it off) takes everything off Trust:
    what starts there stands where the level had it before (`plan._WITHOUT`), to the last entry. A picked level puts it back.
  - `plan.RULE` is 3 since then. An older plan whose non-graphic violence was off kept what is on the floor filtered;
    `plan.renewed` says that in today's positions, and until the film's list is at hand the plan keeps its number.
  - A plan keeps the moved ones in `set`, and `plan.setting` is the one place that knows. Strongest first: the single
    entry, its row, the setting, the level. A picked level takes rows and settings back and leaves the single entries
    (`plan.leveled`; the rows since 2026-12-31).
  - `plan.setting_of` tells an entry's setting from its heading and the levels it is on at, so an entry all three
    levels treat alike has none. **A heading that gets a new step in `levels.py` needs a line in `_SETTING_OF`**:
    without one its entries follow the level alone and `plan.unnamed` names them.
  - Without Trust, one level with every setting moved to where another has it decides everything as that one does. MEASURED
    on all 4,220 lists (745,414 entries, all six pairs, nothing unnamed); `test_plan.SettingsTests` keeps it.
  - "Is this word muted?" is asked of `plan.decide`, never of `lexicon.TIERS`: heard words follow the settings too.
  - The map carries what a render needs: `tier`, `silly`, `wording`, and `mutes` where the edition mutes other kinds
    of words than its level does (`plan.mutes`; `describe.words_muted` reads it). A render hands the last three on
    together (`texttracks.told_as`) to whatever words a line, and one that was moved makes another edition
    (`render_digest`); one that says what the level says anyway makes none.
- MEASURED on 357 films' lists: PG leaves in 1,009 word entries more (nearly all of them a plain damn) and
  takes 64; PG-13 leaves in 4,975 (God, damn, bastard) and takes 64; 756 scenes go black at PG-13 that it used to leave in, and 30 at PG.
  Read both films' rows after a change to either table or to `levels.py`.
- **Scenes with no grade:** every heading is filtered unless `plan.SCENES_OFF_BY_DEFAULT` lists it for the
  level: Kissing is left in at PG and PG-13, Non-graphic Violence at PG-13 (the violence a
  PG-13 film has; the same line as `dialogue.MILD_VIOLENCE_LABELS`). One ROW of a heading can
  start off too (`plan.ROWS_OFF_BY_DEFAULT`): immodesty at PG-13 (below). Nudity, sex,
  graphic violence, drugs, medical and unnamed scenes are black at every level where Trust is off.
- **Immodesty is not nudity** (LOOKED AT 2026-12-28, every tag of "Nudity & Immodesty" in
  both films; the list is in `vidangel.py` above `IMMODESTY_LEAVES`). Leaf 46 is a T-shirt, a
  shirtless man, diner costumes: 10 tags and 138 s of Pulp Fiction, the scene where the
  watch is found missing among them, black at every level under a caption that said
  "Nudity". It is `vidangel.IMMODESTY_LABEL` now ("Immodesty": OURS), its own black screen
  (never merged into nudity it touches), captioned "Immodesty", its own row ("Nudity &
  Immodesty, immodesty", key `immodesty:Nudity & Immodesty`), filtered at G and PG and left
  in at PG-13. Leaves 41, 42, 43, 45 and 47 stay what the heading says. ONE film (Drive has
  only leaf 42): look again when a second film carries leaf 46.
- **Until 2026-12-28 the levels differed in words alone** (MEASURED on both films: every scene
  row but Kissing was "filter" at all three), and what the page says of each level (now
  `LEVEL_SAYS` in `engine/web/words.js`) still described a nudity detector's thresholds that no
  film had been made with since VidAngel's list became the only way. It is read off the tables
  above; move one and move the other.
- **A heading with no engine category was never filtered, at any level, G included, and
  nothing on the page said so** (MEASURED that day: Pulp Fiction 147 s of marked picture left
  in, Drive 53 s). Looked at, frame by frame:
  - **Drugs & Alcohol** (Pulp Fiction, 7 tags, 120 s: a needle into an arm, cocaine on a
    mirror, an overdose). It is a heading now (`vidangel.ROOT_MAP`), filtered at every level.
    The heading does not tell a drink from a needle and only its leaf 12 has been seen
    (leaves 10 and 11 have not): look before leaving any of it in at PG-13.
  - **Leaves 13, 17 and 26 are the child of no heading in any list** (five films' lists):
    Drive's drowning and its stabbing in shadow (13), Pulp Fiction's bloody revival and
    basement (17), a needle going in (26). `vidangel.unnamed(tag)` makes each a scene of
    its own, labelled `UNNAMED_LABEL` ("Marked scene": OURS), captioned "A disturbing scene"
    (2026-12-29: it says no more than is known and reads like a reason), one row "Other marked
    scenes" (key `scene:unnamed`), never merged into a scene it touches. The summary model is
    not told a reason for it (nothing to look for). What VidAngel's people wrote of them, over
    36 films: 13 is violence off screen, 17 somebody dead, out or badly hurt, 26 its odds and ends.
  - **Leaves 65 to 77 are swear words that are seen**, the word leaves 52 to 64 once more: leaf 74 is
    written on a wallet in Pulp Fiction (2:25:35) and in a palm in Drive (50:34). "A swear word that is
    seen", below. On the page each is on the row and at the level of the same word said (`written.TWIN`,
    `plan._row_of_the_word`), listed as "covered in the picture" and counted apart. One whose switch is
    off is not in `plan.filtered_tags`, which is what the covers are made from.
  - **Where 13 and 26 take only the sound** (`vidangel.HEARD`, 295 marks on 986 films): a row each
    under a heading of ours, "Violence, sound only" (threats, a gunshot off screen) and "Other marked
    talk" (suicide, abortion, what is crude), muted for the slot like any sound-only tag. `levels.grade`
    judges what is seen, so these go by `levels.heard`: the first is on at G alone, and only where it is
    more than a plain threat, a shot or a fall (killing, torture, somebody eaten, burned or whipped); the
    second at G, and at PG too where it is crude or says how somebody killed himself. Leaf 17 has none and
    would stay unmapped.
- **`vidangel.NOT_VIOLENCE`** (Drugs & Alcohol, Medical & Body Process, the unnamed scenes)
  ride in the engine's "violence" bucket, which only means "a scene that is not sex or
  nudity". They sit on the page's Other shelf (`plan.section_of`), and a film's rating says
  nothing about their sound (`dialogue.mild_violence`): it follows what is said.
- `edit/rows.py`-style check after a change here: every scene row of both films at each
  level, and the tags still under no switch, from the cached lists (`extract_tags` +
  `plan.summary`), before any render.

## VidAngel's pages (engine/catalog.py, engine/web/titles.js)

Decided 2026-12-28: LocalAngel has nearly all the pages VidAngel shows somebody signed in, laid out as
closely but in our own look, with a mark on what still has to be downloaded; and they hold what the
API can answer, no banner or anything else that is only on show there today. So Browse (a row a genre), a list with its kinds,
genres, orders and ratings, Search and a title's page are drawn from VidAngel's public API
(`GET /api/catalog`; docs/VIDANGEL.md "The catalogue"), and what can be chosen in them is what
`work-parameters` offers today (`catalog.offered`). Its front page, its banners and its picked
shelves are never asked for.

**Your Library** (decided 2026-12-29; `catalog.owned`) is every film and show folder of the NAS by title, with filters or
without, and four tabs on top, each on or off by itself: PG-13 and R are on at first, G and PG off. TV ratings stand with
theirs (`group_of`), what has no rating with R. The filter list's rating and poster go first, Plex's where it has none. A
switch beside the tabs takes away the titles that say "No filters". The
levels a film was made at come from Plex's names of its editions. **Browse and its lists have the same tabs** (decided the
same day; `ratingTabs`, `catalog.switched`), each page with its own in its address, and they look like the pill of
Movies and TV Shows (`.choice.pill`): one style for both. Plex's
posters go through `posters.py`: the page asks the engine by two numbers, one picture at a time and only in view; Plex's
address and token never reach it, and only what Plex named in its last list can be asked for.

**What VidAngel dropped stays** (decided 2026-12-29; `vabackup.dropped`): a title our copy holds a list for stands in
Browse, in search and on a page of its own and can be processed, from the copy alone. Dropped is what its site map no
longer names (`Backup._mark_gone`, each round) and what has a record there that counts nothing (198 films on 2026-12-29,
besides ten that are gone altogether). A 404 or an empty answer never replaces or removes what is kept.

**Nothing one can read or press in LocalAngel names VidAngel or leads to its site** (decided 2026-12-29): not the
page, not a sentence the engine sends (a reason, an error, an event, a step). Say "filters", "the filter list",
"there are no filters for this title". Field names, picture addresses, comments and the code's own names keep it.
Every answer passes `webfront.plainly`, which takes it out of what films kept from before; a new sentence does
without from the start (test_webfront.UnnamedTests, test_server.TestUnnamed).

- **Every title says where it stands** (`catalog.mark`): in the films, on the NAS, still to be
  downloaded, or no filters yet. **Not known is not "not downloaded"**: a NAS that did not answer
  marks nothing and the page says why. A remake is another film: the years may differ by one.
- **An episode is found by its title first** (2026-12-29; `vidangel.find_episode`, `series.title_in`): what its file's name says
  after the number, held against the titles of the same season, and by its number where that says nothing. VidAngel counts
  a special as an episode, or two as one, and every later one is one off. The copy, the live chain and a show's page
  (`catalog._placed`) all go by it, and no episode there has two files.
- **A title that is G or PG itself** (decided 2026-12-29; its own rating as VidAngel has it, never a filter level) is in
  Browse and its lists when its tab is on, and at first it is off. "More like this" and the "Add from the NAS" panel
  leave it out (`catalog.shown`, `MILD`). SEARCH finds it as before, the panel's "Find in this list" too (the server marks such a row `mild`, by the kept copy: `catalog.unshown`), and its page, its filtering
  and the Films list are like any other's. NR or no rating at all stays: unknown is not a no. **The panel lists
  films VidAngel has never heard of**, so there Plex's `contentRating` counts where VidAngel has none
  (`catalog.read_plex`: all titles in 0.6 s, once an hour on a thread of its own, kept in `plex-ratings.json` beside
  the state; no answer leaves the last one standing). `catalog.titles`
  asks VidAngel for the ratings that are on, and on until a page is full; `next` is a place in VidAngel's list. Asked by
  rating it leaves out what has none, and those come from our copy, with R.
- **Nothing there downloads or offers to.** The mark is the whole of it; "Choose filters" appears
  only for a file that is on the NAS, and adds it at PG like the add sheet does.
- **VidAngel's lists leave out what no streaming service has today**, because there it plays the
  service's copy. LocalAngel plays his own file. MEASURED that day: 585 of the site map's 3,456
  films are in no list; 383 of them have filters, 19 of those are on the NAS (Drive, Venom,
  Paddington, The Hateful Eight). `catalog.gather` finds them behind the page, once a day, about
  half a minute, and the lists here hold them: by name each in its place, else after the last page.
- **A list in any order but by name ends at 2,600 titles, and VidAngel does not say so** (MEASURED
  the same day by walking one: it never ended). Past offset 2,500 every question is answered with
  the page there; only the link to the page before says where that is (`catalog._began`). The page
  says the list goes no further and offers the one by name, which has them all. **A check that
  walks a list stops itself**: mine asked VidAngel two thousand pages before anybody looked.
- The tiles on a title's page (`catalog.filters`) only show where things fall, in VidAngel's own
  time. What a film is filtered to is set on the film's page.

## Looking a film up at VidAngel (engine/vidangel.py, engine/plan.py)

**A lookup nobody answered is not "no filters"** (2026-12-28). VidAngel out of reach used to be
kept as "this title has no filters" and the film was refused for good. An answer that did not come
is its own state ("could not be reached"), is never kept, and is asked again; a real "no" stands
for a day (`vidangel.NO_STANDS_S`), then is asked again too. Names are compared by
`vidangel.match_key`, never letter by letter: a folder's spelling is not VidAngel's.

**What a person at VidAngel wrote of each entry** comes from a second address, joined by the tag's id
(`vidangel.tag_descriptions`, 2026-12-29): "Two men wrestle for a suitcase on a ferry.", "d*mn".
It is `description` on every tag and timeline row, `vidangel.descriptions` on a scene's moment, and
what an opened row on the film's page shows. It decides nothing about what is filtered, and one
that cannot be had costs the description, never the list. A map scanned before that day has none.

**A film's list is read from our own copy first** (`engine/vabackup.py`, decided 2026-12-29), so no film
waits for VidAngel and one it dropped is as ready as any other. VidAngel is asked for what the copy
does not have for certain (`vabackup.certain`: the same name AND year) and once a day for what is new
or changed. The engine never starts the first fill: it goes on from the folder it is given, on a
thread of its own, and stops for good at a 401 or 403. Never make it try another way in, and **never
put any of VidAngel's lists in this repo**: it is public and they are not ours. And a file is checked against EVERY list its title has (`vidalign.best_list`), VidAngel's
other recordings and the copy's: one that is another cut for the first list may be the cut of the
second. docs/VIDANGEL.md, "The copy kept here".

**A file with two episodes in it is refused** (`series.held_in`, `vidalign.SEVERAL_EPISODES`, 2026-12-28:
"S05E01-E02"). VidAngel has a list an episode, so it got the first one's filters
and the second would have been shipped with nothing taken out, every check passed. Allowed only where
VidAngel's own episode is the double one (`vidangel.is_double`, by its length). And an edition made
here is never taken for an original (`worklist.made_here`), in a folder, in a show or in the queue.

**A title that is only a part of another's is not that title** (`vidangel.score_work`, `heads`, `same_year`,
2026-12-29). "It" and "Home" were given another film's list. Part of a name counts where one is the other up to
a colon or a dash, else only with the same year and length; a year more than one apart is another film; a show
that says no year is not taken for a namesake (`vabackup.episode` too). MEASURED on 786 film folders against
the 3,463 films. After a change there, do that again.

**The catalogue knows a queued film by where it is today** (`catalog._queued_as`): `remote_path` is only its name
for good, and a file Magnet had renamed was offered a second time.

## Another edition of a finished film (dashboard/server.save_plan, engine/web/films.js)

On VidAngel a title's filters are changed and the film played again as often as you like.
Until 2026-12-28 a finished film's page was locked and Start was refused ("this film is
already done"), so a second level of the same film (G after PG) took Remove, add, wait for
the lookup and Start, four steps nothing on the page led to.
- **A finished film's switches move again, and its level menu is back.** While they say
  what the edition was made with there is nothing to start (the same edition again is the
  file it already has). Moved, the page has its Activate button again, and says it makes another edition.
- **The level is the page's until Start**, like the switches. Moving the menu asks the
  engine where THAT level starts every switch (`GET /api/plan?path=&tier=`, which changes
  nothing; what he switched himself stays switched). Start sends
  the level with the switches (`POST /api/start` `tier`); the engine honours it for a
  finished film only. Before the first Start the level is still the queue's own.
- **Start on a finished film does exactly what Remove, add and Start did**: the finished
  edition's map is put away whole (`archive_map`), the film is in line as one never
  scanned, at that level, with those choices, and its step list starts over. The map is
  archived BEFORE the queue is saved. Its scan folder is kept, so the scan is seconds
  (the transcript, the subtitle read and now every second listen are reused).
- The edition already on the NAS is replaced only by one with the very same name (the same
  level and the same custom filters, or a name so long the filters were dropped from it).
- A film that is rendering is still refused, and saving filters without Start never
  restarts anything.
- **The list names every level a film was made at** ("Filtered at G and PG", 2026-12-29; also of one that waits to be
  made again, ". Not active"), and the NAS says which:
  the map knows the last edition alone. `server._name_editions` looks into the film's own folder
  behind the poll, never in it; until an answer comes, the map's own is told.

It is a sibling to **Visionary** (`~/topaz-overnight-pipeline`) and deliberately reuses its Dolby
Vision, HEVC and FTP code. Read `PLAN.md` for phases and open questions. The design spec and all
Phase 0 verification results live in
`~/.claude/plans/project-content-filtering-app-fancy-twilight.md`.

## Filters first, then straight through

Visionary is fully automatic. LocalAngel takes one thing from a person, before anything is
downloaded: the filter switches and a press of Activate (`POST /api/start`). After that there is no
stop in the middle: download, scan, render, checks, upload. Adam hand-picks at most **5 films**.
There is no per-moment review, no player and no covered stills any more; an edition is
checked by watching it.

## Where it runs: the engine on the Ally, a web page on every device

Decided 2026-12-27 and 28: the whole backend is on the Ally, the page is a web page relayed over
Tailscale, written with a phone in mind. There is no Mac app any more.

- **The engine is the Ally's systemd USER unit `expurgate.service`** (`~/discretion/engine`
  and `~/discretion/worker` there, no git; linger is on, so it runs without a login). It
  listens on 8766 on the Ally alone (127.0.0.1, since 2026-12-29: on every interface the home network reached
  it in plain http) and hands out the page itself (`engine/web/`). From elsewhere: the relay, or ssh.
- **The page is at the Ally's own `https://<name>.<tailnet>.ts.net/`**, relayed by `tailscale serve --bg
  8766` on the Ally: https, on his own tailnet only (never `tailscale funnel`, which is the whole
  internet). On an iPhone: Share, Add to Home Screen.
- **Who is let in** (`webfront.py`, `server.why_not`, which answers with the sentence that is shown). The relay hands every request over from
  127.0.0.1, which the engine trusted outright, so a relayed request is never "this machine": it
  enters only when it came through loopback, names the machine's own ts.net address, and carries
  the login Tailscale vouches for (`Tailscale-User-Login`), which has to be the login the Ally
  itself belongs to. Another user's device that can reach the Ally is refused, and so is a machine of that
  very login nobody sits at (a server, a NAS): Tailscale is asked what it runs (`webfront.system`), and one
  it cannot name stays out. A program on the Ally has to use a loopback name; a request another site's page made is refused from anywhere;
  every other caller presents the token in `~/.expurgate/remote_token` as `X-Expurgate-Token`.
  The token is never in an answer.
- **One request a connection** (`server.Handler.protocol_version`, 2026-12-29). The relay carries
  everybody's requests over connections it keeps; with those kept open here too, what a refused request
  carried was read as the next one, which came from this machine and was let in. Found by the lock's test
  on the live relay: a refusal followed by a 501 is somebody's leftovers. `WebPageTests` sends them.
- **An engine or worker edit does nothing until it is deployed, and what is deployed is what is
  PUSHED** (`deploy/backend.sh`, 2026-12-28). Several chats edit this one tree, so it nearly
  always holds a half-made edit; the script used to refuse over one, and sending the folder
  would have sent it. It exports `origin/vidangel-plan` into a throwaway folder that stands in
  for the home folder (the engine finds its worker at `~/discretion/worker`, so a copy tested
  under the real home tests THIS tree's worker), runs the pushed script and all three suites
  from there, and never sends the venv or a model's weights. `--check` does everything that
  happens here and sends nothing.
- **It is tried beside what runs there and swapped in last** (same day). It used to be sent
  straight into the folder films are made from and tested there for minutes with the engine
  up: a Start pressed meanwhile ran a film on untried code, and the restart killed it. The
  suites run in `~/discretion-next` there, the engine is asked again whether a film is
  running, and only then is the code swapped and the engine restarted. An engine that does
  not come back gets its old code, and its old unit, back. Files are compared by content: a
  change of the same length made in the same second was skipped as "already there".
  What runs is saved whole before any of it is replaced (a disk that filled up half way had half an engine
  "put back"), and an engine that is there and does not answer stops a deploy: it may be making a film.
  A long job started over ssh needs `systemd-run --user`, or it dies with the connection.
- **The suites there end when somebody talks to the local AI, and begin again after it** (2026-12-29): they
  hold up to 4.9 GB of its memory, and waiting before they begin did not help a chat opened meanwhile.
- **A film gives way to whatever Adam is doing there** (2026-12-28; the backend is a games
  console). The unit is `deploy/expurgate.service`, sent by the deploy when it differs, and
  runs at `CPUWeight=idle`: Steam's games are in the same slice, and equal weights gave a
  render half the processor of a machine somebody was playing on. Alone, a film still has all
  of it. Nothing DETECTS a game (Visionary's worker does, in several hundred lines): a game
  that fills the graphics card is only another program that has it (`card.take`).
- The engine still runs on a Mac (the suites do, which is why the Python 3.9 rule stays).

## Where a VidAngel timestamp lands (engine/slotfit.py)

VidAngel's free timeline gives every time FLOORED to a six-second slot, so a tag says which
slot, not which second, and the file sits one constant offset from it. A scene is black for
its whole slot range; a word is pinned to the heard word of its kind inside its slot.

**A mark whose word is on no list is checked by that very word in the transcript** (`slotfit._written_times`,
2026-12-29). It used to look for any listed word, so a film with hardly a listed one among its marks was
refused as the wrong version: 121 of the 3,463 films there is a list of. Seven such marks alone now place
Pulp Fiction. A sentence about what is said has no vote. With fewer than `MIN_TAGS` words marked by name the
answer is "too few to check", never "the wrong version"; a film whose filters were chosen from the list is
still not made then (pass1, "could not be confirmed").
**Two to four such words confirm a file together with its length** (`slotfit.few`, `vidalign.few_marks`,
2026-12-29; 201 of the 3,463 films have fewer than five). Every one of them in place at one offset within a
minute, from four on all but one, AND the file within 2% of VidAngel's running time, which is what tells
another cut. The one that is missing must be unheard: heard at another offset before or behind the rest it is
what an added scene looks like. Words said so often there that luck would place them (`FEW_LUCK`) prove nothing.
Every scene is black for the whole stretch of offsets they allow (7 s about, `FEW_WIDEST_S` at most). With one
word or none, or at another length, the film is refused, and the reason says so.
**A list fits only when it places 40% of its words** (`slotfit.MIN_SHARE`, 2026-12-29). The odds take
swearing as spread evenly; it comes in rows, and a row on another film's row beat them in 8 of 1,800 wrong
pairs. Those placed 25% at most, the right ones place 84% and more. A few marks that line up (5 of 5)
but that luck could still explain are "too few to be sure", not "the wrong version". `join["events"]` stays the listed words alone: an unlisted one in it would
count as pinned and be muted nowhere.

**The offset is known to a span, and a scene is covered across all of it** (live-caught
2026-12-27 on Drive: this Mac fitted +9.25 s and the Ally +10.375 s for the same file, so
every black screen sat 27 frames apart on the two and one could show the end of a scene).
- The count of tags that find their word is the same across about a second of offsets. It
  finds the neighbourhood and gives the verdict, nothing finer. Its top is the WIDEST plateau:
  Drive's counts ran 47, 46, 47, 47, 47, 47 and the lone first bin was taken, 0.9 s early.
  Adding one word to the list that afternoon moved the answer by that much.
- The offset itself comes from the EXACT words (`slotfit._refine`): heard, not read in a
  subtitle (that word has its line's time), and no longer than a second (whisper stretched a
  word across the silence beside it; 18 of Drive's 50 listed words ran over a second).
  MEASURED: Mac +10.15 s, Ally +10.25 s, each known to about 0.4 to 0.5 s.
- `offset_lo` / `offset_hi` ride on the fit and the map. `slotfit.slot_window` starts a scene
  at the earliest offset and ends it at the latest, then adds `vidalign.PAD_S`. A one-slot
  scene is black for about 8 s where it was 7. Do not narrow it to make a black screen
  shorter: the pad alone (0.5 s) is less than half of what two machines disagreed by.

**Where a black screen begins and ends** (`engine/edges.py`, decided 2026-12-29). It covers the whole slot of its
start and of its end, and what was marked could still be seen right beside it: a scrap of the shot, or the four
seconds of film between two slots of one fight. A written word is exact and is in neither rule.
- **Less than 1.5 s of a shot is not shown beside a black screen** (`edges.scraps`): it begins at the cut where the
  shot had just begun and ends at the cut where it is nearly over; of several cuts that near, at the furthest, since a
  shot of a few pictures left there is a flash. Once, and then only over whole shots under half a second that begin
  2.5 s from its old place at most, each of them whole (a hand moving in close-up was seven "shots", and five
  pictures of the last were left). In the scan, before `dialogue.annotate` asks what is said in the scene. The range
  of VidAngel's slots stays beside it (`vidangel.marked`).
- **An end on a cut goes to the strongest score of that cut** (`edges._new_picture`; every picture's score is in the
  map, `cuts`). `shots.dedupe_cuts` keeps the first of the pictures a cut scores over: right where the black begins,
  and one picture of the old shot where it ends.
- **What is still seen right beside one goes black too** (`edges.beyond`, before the rule above). In the same shot and over the next cuts, a
  still every half second, 6 s at most, the describing model says yes or no: is what the mark
  is for still there (blood, somebody hurt or threatened, a body, a needle; never a kiss or a neckline)? The black goes
  on to half a second after the last yes. Four "no" in a row end the look in the shot the edge lies in and wherever it was seen
  before, two behind a cut where nothing was found: she bends over him, he turns into the shadow, and after two "no" a bloody
  face was open for twelve seconds (The Blacklist, 2026-12-30). **Where the last of the six seconds still says yes it goes on
  for blood alone**, 12 s from the mark at most, with a question of its own ("blood or an open wound"), and three
  "no" in a row end it (one alone does not: that face got yes, yes, yes, no, yes): a face with blood on it stood in a
  mirror for four seconds between two black screens of Pulp Fiction, and a man who only holds a gun must not carry the black on. Never beside a mark for a body or a needle alone:
  blood is not what those are for. Behind the first cut only what is LEFT is asked for: blood, a wound, somebody dead or badly
  hurt, and at PG-13 only much of it (at PG any, since 2026-12-31: blood on a carpet stood right behind a black screen); what somebody does there the list marks itself. Behind a second cut only much of it
  counts at every level: small cuts on her forehead would have carried the black on through a talk of 13 s. MEASURED on the
  pictures: The Blacklist 17.9 s more at G and 13.6 at PG-13, of it 12.6 that face to the film's own fade; The Trial of the Chicago 7 and About Time not a frame more.
  To look at the shot of the edge to its cut whatever the answers are was tried: eight seconds of talk black for nothing. By
  count a film as full as Pulp Fiction is looked at 240 times more. No model, no card or no answer: the edge stays where it is
  and the scan says so. The answers are kept in the scan's folder (`beside/`). MEASURED on the Ally: Drive 82 stills in
  3 minutes, 8 s more black (blood on a vest, a dead man); Pulp Fiction 457 in 11 minutes, 44 s more, of it 2.5 s for
  nothing (an empty bed, an empty room). Of 180 questions about stills from
  elsewhere 4 had a yes: a syringe, a raised gun, an eye that looks bruised, and one for nothing.
- **Two black screens of scenes less than a slot apart are one** (`edges.joined`), at the level at which both are
  black, so it comes after `plan.decide`. The hole is a moment of its own with no tag (`vidangel.between`) and not a
  longer scene: the sound a scene is given would go into it too. In the hole the film is heard as it is; only where
  the sound is off on both sides is it off there. **Less than a slot from a violent scene its sound is a violent
  scene's too** (`vidangel.violent`, `dialogue.violent_beside`), but no shot is told of it: the worker
  would look for one and take a door for it.
- MEASURED on both kept maps at G: Drive 20 black screens of scenes -> 15, 640 -> 677 s black; Pulp Fiction 55 -> 42,
  2,170 -> 2,289 s. One scene's sound was decided otherwise: somebody speaks in what was added.
  1 and 5 whole shots under 1.5 s still stand beside one, none under half a second: an edge that went on from cut to
  cut would eat its way through a fight that is cut fast.

**A marked word that is not found costs its whole slot, so finding it is worth real work**
(MEASURED 2026-12-28 on Pulp Fiction, the second film: 589 word tags, 537 found, and the 54
slot-wide mutes that followed were 501 s of silence, 309 s of it over dialogue that was not
already silent).
- **A tag with no word takes a free word that starts just outside its window**
  (`slotfit.assign`'s edge pass, `EDGE_S`). At 22:04 and 58:58 the word began 0.13 s and
  0.28 s early (whisper starts a word across the silence before it), nobody held it, and
  the tag silenced 7.5 s beside a word that was muted on its own anyway. Never a word
  another tag holds, and never one that is only the heard copy of a word already held as
  read (`SHADOW_S`).
- **A hyphenated compound is the listed word inside it** (`Lexicon._compound`): "crazy-ass"
  came through as one token and matched nothing. Never for a deity word ("god-given").
  "fuckhead" was simply missing from the list.
- **VidAngel's list holds more tags than the film has words, and a word marked twice is muted once**
  (decided 2026-12-29; `vidalign.join_language`, `_twice`). One "goddamn" at 57:36 carries four tags (two
  leaves, each twice). A tag without a word of its own is the second mark of the word it names when that
  word is found AND muted in the tag's first slot, the second listen really heard the slot (`listened`)
  and nobody heard or read another one there: every such word in the slot gets the tag. One word answers
  one second mark a leaf, never two; a tag longer than two slots is a rant and is never one; a tag that
  names no word never is. Until then each was a whole silent slot. MEASURED on Pulp Fiction, PG: whole
  stretches 33 -> 26 (253 -> 190 s), G 34 -> 26; Drive has none. The 46 s that are audible again were
  read line by line and heard in five cuts each: no listed word outside a mute. The last listen is what
  finds one that all of them missed, so the two go live together.
- About 30 more tags name a word that is neither heard nor read within 6 s (some are mumbled behind a
  scene, some look like a neighbouring slot's). Each is still a whole-slot mute. What is known: the list's tag
  ids fall in two runs, and 64 of the 73 unfound tags are in the second (240 word tags, 27%
  unfound, against 9 of the first run's 349). The second run reads like a later marking
  that often re-marks a word the first already has, a slot away.
- 21 tags name no word at all (leaves 150, 101, 89, 115: a sexual reference, a bigoted
  remark). Their slot is the thing VidAngel removes; that silence is by design.
- Ask the scan's own data before guessing: re-run `slotfit.fit` and `assign` on the scan's
  `words.json` plus the read-only words of `subtitles.json`'s `xref`, and print what is
  heard and read in every window that found nothing.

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

## How films move (engine/transfer.py + engine/naslink.py)

Visionary's lane, ported 2026-10-07 as LocalAngel's own code:
- Resumable 8 MiB legs, 12 dropped legs before failing.
- Uploads staged at `<share>/_expurgate-tmp/` and renamed into place.
- Every transfer verified by size plus 8 sampled byte ranges.
- One NAS transfer at a time, through `~/Library/Caches/nas-transfer.lock`.
- A login breaker for an overloaded NAS.
- Connections bound to the link the "NAS network" setting picks.

The NAS's LAN address must be PROVEN before anything binds to it: a fresh mDNS answer, a direct
`tailscale ping`, or the hardware address recorded at the last good login
(`~/.expurgate/naslink.json`). A bare literal never proves itself.

**An address somebody else's device answers at is never logged in to** (`naslink.literal_refuted`,
live-caught 2026-12-27). The laptop was on another network that also numbered itself
192.168.1.x, with another device at the NAS's home address. The configured order was kept
"exactly", so the engine went there first: a download sat on a connect that could not finish,
and a device listening on port 21 would have been handed the NAS's password in clear text.
A configured private address whose recorded hardware address is not the one answering now is
left out of the order (the Tailscale address and the name are tried as before); with no other
address the transfer fails with that reason and sends nothing. A good login refreshes the
record, bound or not, so a NAS whose network card changed is not refused for good.

**The link is read in the machine's own dialect** (live-caught 2026-12-27). Every reader in
`naslink.py` was written against macOS's `ifconfig`, `arp`, `networksetup` and `route`. On the
Ally, the backend, they read NOTHING: no interface, no hardware address. So nothing was ever
bound to the cable, "Ethernet only" would have failed every transfer for want of a wired link,
and the refusal above could never fire on the machine that does the logging in. Linux is asked
with `ip -j` and `/sys/class/net` (`parse_ip_addr`, `parse_neigh`, `read_sys_net`), which give
`parse_ifconfig`'s shape, so everything after the readers is one path. A Linux tunnel or
bridge is known by having no hardware behind it (`virtual`), never by its name. MEASURED on
the Ally with the new readers: Ethernet, 1 GbE, bound, the NAS proven by its hardware address.
A new reader of the machine itself gets both dialects and a test from each one's real output.

**A queued film follows Magnet's renames (`engine/renames.py`, ported from Visionary
2026-12-27, user-dictated).** Magnet's Automatic renames and moves library files on its own and
writes each change to `/MediaVolume3/magnet/renames.jsonl`. The engine reads that record every
60 s, pipeline on or off, from a saved byte offset, and from byte 0 the first time.
`remote_path` stays the film's NAME for good (its scan folder, its downloaded copy, its plan
and the film's page are found by it). Where the file is today is `nas_path` beside it, and
every NAS access for a film goes through the queue module's `nas_path(item)`, not
`remote_path`. A change to `queue.json` is made holding the queue module's `LOCK`, which the
server's `_LOCK` also is: a followed rename is applied exactly once, so a write that lost a
race would be lost for good.

**An upload is tried again like a download, and goes on from what is on the NAS** ("Tries before a film
is set aside", 2026-12-29). Every part-sent edition is written down before its first byte
(`engine/stages.py`), and taken away when its film leaves the queue or is made as another edition.

**A NAS that does not answer is waited for, with no limit, and the page says so** (`transfer.NasAway`,
2026-12-29). It counted as the film's own failure, three tries in a minute and a half, so a NAS restarted
at night switched the pipeline off. Only what the NAS itself answers is a try: no such file, a wrong
size, wrong bytes, a refused password. A new exchange with it goes through `transfer._short`. It also answers
before its disks are up, and then has no film at all: a file is missing only where its volume's own folder
is there and holds something (`transfer._volume_up`).

Measured on this Mac: ~160-190 MB/s on the 2.5 GbE cable when the NAS is idle. Most of the speed
gap is NAS contention (Visionary's own transfers), not block size.

## What a film is, before its download (engine/filehead.py)

**A film the app cannot make is refused before its first byte, in words for the page.** `transfer.unusable` reads the
first 8 MB of the file on the NAS (and an .mp4's table of contents when that stands at the end), puts them into a
stand-in with nothing else in it, and asks `probe.picture_verdict`, the question both passes ask.
MEASURED 2026-12-30 on twenty kinds of the library: 0.2 to 0.6 s, every answer the whole file's. Until then an .avi was
downloaded whole and refused by the scan. A head that cannot be read is never a refusal.
- **A file that is cut short says so itself** (`mkvhead.length`, or the last box of an .mp4): seven of the library's
  are. It may still be on its way there, and the reason says that too. One that was written to a pipe names no length,
  but how long it lasts: its last cluster has to stand near that (`mkvhead.seconds`).
- **A reason is for whoever pressed Activate**: which kind the picture is and which copy of the film works, no names
  of our tools (`test_sources.assertPlain`). `probe.maskable_verdict` keeps the reasons for the code.

## Room for a film (engine/diskroom.py)

**Room is asked per film, on the disk the engine is working on.** While a film is made the disk holds the download,
the pieces of its picture and, as mkvmerge writes it, the edition: its size and twice its picture, and 10 GB of
working files (`diskroom.need_gb`). How much of it is picture stands in the tags at the file's end and is read from
the NAS in two short reads (`mkvhead.py`, 0.1 s; a file that does not say counts as all picture). Before a film's
first byte the runner compares that with the free space under THIS engine's scratch folder, counts what the film
already holds there, and sets the film aside with both numbers when it will not fit. The page says the same
number, from the same function. A size or a disk that cannot be read is never a refusal.
- **The pieces are never joined on the disk** (2026-12-30). They were, for mkvmerge alone, and a film was there four
  times: MEASURED 2026-12-27 on Drive, 149 GB for a 44 GB file, and The Odyssey (83 GB) was asked for 332. mkvmerge
  reads `( a b c )` as the one file they would be, and the edition is the same to the byte. No piece goes before the
  edition is proven. It has all of them open at once, and a process on a Mac may have 256 (`procs.allow_files`).
- **Killed at any of 13 steps** (in a piece, in the sound, in the mux, in each check, while the pieces are thrown
  away) the next run ends with the very same file (`test_carryon.LostPowerTests`).
The setup check holds the disk to no number of its own: it says how big a film fits
(`preflight.check_disk`, a warning at most). Its fixed "need 120 GB", one MacBook's number,
failed HARD on the Ally at 101 GB free (live-caught 2026-12-27), so Setup read "broken" on the
backend and the engine suite failed on the one machine films are made on.

**A "no room" is asked twice** (`diskroom.settle`, live-caught 2026-12-27). The Ally's disk
is btrfs, which counts a deleted file until the deletion is written down: MEASURED there, 6 GB
deleted read as 0 GB regained for 31 s and as all 6 GB 0.08 s after a sync. Drive was set
aside with "101 GB free" seconds after a 37 GB copy of its last edition was deleted (by hand,
that time) on a disk that read 136 GB a moment later, and the pipeline switched itself off
with a film still queued. The engine's own cleanup of one film sits just as close to the next
film's question. Before it believes a "no", the runner has the disk sync and reads it again.

**A finished film leaves the disk.** The download goes when its pass ends; the edition, the
note that it passed and its sound go once THIS render's upload is verified on the NAS
(`runners.render_leftovers`, live-caught 2026-12-27 on the Ally: Drive's 37.6 GB edition
stayed in scratch and the next film was refused for room on a disk with 142 GB free). A
render that was not uploaded is the only copy and is not touched while its film is in the queue. A film
taken off the queue in the middle of its render takes the big pieces with it (`runners._clear_renders`,
2026-12-29; until then nothing ever did), and a proven edition of other choices goes when the film is
made anew (`pass2.drop_unproven`). So a debug reel is cut
from a copy fetched back from the NAS, not from scratch.

**A download is kept unless there is a reason to let it go** (`runners`, 2026-12-29): a file that was
refused, a scan nothing follows, a finished render. It was the other way round, each failure saying
"keep" for itself, and a scan that raised said nothing: up to 46 GB sent for again. A scan's folder goes by
the film's name, so one that was another file's of that name is emptied first (`resume.of_another_file`).

**A disk that fills up is named, whatever the tool said** (`diskroom.full`, 2026-12-29). MEASURED on a disk too
small: every step fails cleanly and the next run carries on from it, but x265 writes half a file,
says nothing and exits 0, so the reason read "90 of 1440 frames". So a failure asks the disk too. A
mux that failed takes its half file away: it is as big as the film, on that very disk.

## The last listen in a render (engine/listened.py, 2026-12-29)

`pass2.run` has the finished sound heard before the picture is joined to it. Clean: on it goes. A find gets a
card in the film's map (`add_cards`), a made voice that sounds like a listed word is refused
(`listened.refused`), and `run` walks through once more, where only the sound is made anew.
- **A muted word is no part of the picture's identity** (`pass2.decisions_digest`). It was, and one more
  would have encoded the whole film again.
- **Only what changed is heard again, and the files say what that is**: E-AC3 frames of a sound nobody
  touched are the same bytes, so `listened.changed` compares the two block by block. A find, a voice said anew
  and a scene filled anew because of them all show.
- **Each round is on the disk before it is acted on** (`listened.json`). A stop costs the hearing it lands in.
  The rounds hold for one set of choices and a map that has their cards.
- After `lastlisten.ROUNDS` more tries the film fails with the word and its time. So does a hearing that did not
  work, and a sound that came out the same: none of them is clean. Start again is a new set of tries.
- The runner takes the map's moments from the disk after a render. It wrote its own older copy over them.

## Every film has its own Activate

Decided 2026-12-29: the one switch at the top of the page is gone. The button is on the film's own page and nowhere
else, at every width (`films.power`; decided 2026-12-30, when a second one in the rows of a phone's list was taken out).
A row of the list says how the film stands and opens its page.
- **A film is active or it is not, and that is kept in the queue file** (`worklist.active`). The runner is shown
  the active films alone (`Supervisor._workable`), in the order of the list. One it has begun (`turn`) goes on through
  its render before any other, and over a restart: activating a film never interrupts another.
- **Activate is the start step** (`POST /api/start`, `start_film`): it saves the switches as they stand in that pane,
  activates the film and switches the engine on.
- **Deactivate stops that film alone, at once** (`POST /api/stop`, `stop_film`): its switch goes off first and then its
  pass is cancelled, so a pass that has no token yet sees the switch (`_stopped_first`). The next in line begins.
- **A finished film, a failed one and one set aside switch themselves off** (`worklist.settle`, after every pass).
  With none active the engine is off: `automation.enabled`, which Visionary reads, and the lease follow that.
- **After a restart the active films go on by themselves** (`server.carry_on`). A restart is no way to stop a film.
- **But a film the engine itself went down in twice in a row is set aside**, with that reason, and the next one begins
  (`runners.WENT_DOWN`). Passes are counted as they begin (`worklist.take_up`) and the count goes when one ends in any way
  of its own (`worklist.ended`): nothing is left to write it down when the engine goes. Activate begins the count anew.
  Told to stop (SIGTERM: a restart, the machine switched off) it takes the count back first (`runners.end_by`), and its
  helpers end after it (`KillMode=mixed` in the unit): with it, the film they were at work on was called failed.
- **What activating would only fail on again has its reason in the button's place** (`cannot` in a film's row): no
  filters, no room, the file not on the NAS. The last two are noted when the film is set aside (`lacks`) and asked
  again since: the disk with every poll, the NAS behind it now and then. The button comes back by itself.
- `POST /api/automation` still switches all of them, for scripts: on is every film that was started once and is not
  finished.
- A film that was scanned before and whose new scan failed kept its failure where nobody read it, and was scanned
  again without end (found with this, 2026-12-30). It fails like any other.

## Stopping is not failing: Deactivate, a restart, an AI session

User, 2026-12-28: switched on again, it goes on where it left off, not at the beginning of the step.
- **A film that is re-encoded is made in pieces of a minute like any other**, joined at shot cuts. It was
  one piece, and a Deactivate lost the whole encode.
- **What a render has finished has a note beside it naming what it was made from** (`pass2.made`,
  `keep_made`): the joined picture, the sound, the file put together, and on the edition's own which
  checks it has passed. The next run begins at the one that was stopped. The checks and everything
  after them are one function (`pass2.finish`) for a fresh render and a carried-on one. A check that
  says no leaves neither the file nor its notes.
- **So is the scan's picture decode, five minutes of film at a time** (`frames.extract_in_pieces`, 2026-12-29):
  it was one ffmpeg of up to 22 minutes on the Ally. A piece counts only when the times of the pictures it saw
  are exactly its own, and put together the pieces are byte for byte what one run makes, the cut at a join too
  (each starts a little early for the cut detector). A film a seek does not land in is decoded in one run.
- **A stage that was stopped is a pause whatever it calls itself**, and its film is in line again at
  once, also when the engine comes up after being cut off (its map no longer says "rendering").
  Continue with nothing changed goes on with the render; other switches send it through its scan.
- **A film that waits for its render is scanned again when what its scan was made from has changed**
  (`engine/scanmade.py`, 2026-12-29). The slow steps always knew that of themselves; the finished map said nothing,
  so after a deploy or a new word list it was rendered as it lay there. `made_from` on the map: checksums of the
  code of a scan (pass1 with everything it imports, its workers), of the word list and of the film's words nobody
  marked. What still holds is taken as it is. A new worker goes into one of that file's two lists (the test asks).
- **A piece of the picture is named by everything it is made from** (`pass2.piece_from`, 2026-12-29): the film, the
  very commands, each black frame by its own bytes with its writing, `PICTURE_REV`. A render takes over the pieces it
  would make anyway and makes the rest: one black screen a second longer was the whole picture again (55 minutes for
  Pulp Fiction). What a new piece depends on belongs into `piece_from`. The pieces go when the edition is proven.
  So a change of WORDS raises `WORDS_REV`, never `PICTURE_REV`: the edition is made again, and only from pieces that
  say something else.
- **Anything that reads a film from end to end takes `abort`** and waits an AI session out.
- **A step of the scan that failed says nothing about the file** (2026-12-29): a transcript that could not
  be made, or a VidAngel that did not answer, fails the scan with that reason. Both were called
  "not the version VidAngel's times are for", and a good file was let go as a wrong one.
- **x265 can sleep for good**: it missed the end of its input, or printed why it will not open and
  stayed. An encoder that uses no processor for three minutes, while no AI session holds it, is ended
  and its piece made again, three times at most; what it printed itself is the reason given.
- **So can a worker** (`worker.STILL_SECONDS`, 2026-12-29): one that uses no processor for five minutes, while
  no AI session holds it, is ended, and its step says so. Its time limit alone never fired: nobody looks at
  the clock while a pipe is silent.

**Nothing about one machine is a setting (user, 2026-12-27).** The engine is as often the Ally as this Mac.
Visionary's "Required adapter"
(140 W) and "Keep free" (a GB floor) were ported for a day and removed: both are one MacBook's
numbers, and on the Ally a charger's watts cannot be read at all. Of Visionary's Advanced
settings only "Download tries" means the same everywhere. The removed work, a pause on battery
included, is parked on the branch `parked/settings-with-power-pause`.

## The edition's name (render.edition_name)

**One `{edition-...}` tag per file, and it reads `Filtered <tier>`, then the custom filters, then
the film's own edition in brackets** (user-dictated 2026-12-27): `Drive (2011) {edition-Filtered PG, also h-ll, keeps
Kissing (Theatrical)} [2160p ...].mkv`. The tag sits where the film's own tag was, or at the
end when it had none.

- MEASURED on his Plex that day: Plex reads the FIRST edition tag in a name and nothing after
  it. Drive's first edition was the source name plus ` {edition-Filtered PG}`, so Plex filed it
  under "Theatrical" as a second version of the original's own item. With one tag the two are
  two items, and an 86-character title with commas and brackets came back whole.
- The custom filters are `plan.custom`: every entry that is not where the film's tier starts
  it. "also X" is filtered though the tier would leave it; "keeps X" is left in though the
  tier would filter it; a single entry switched against its row is "2 of X". A moved setting is said once, by
  its own name ("Filtered PG, also kissing, silly words, gentle wording"). Pass 1 puts them
  on the map (`plan_custom`); the render has no VidAngel list to work them out from.
- The name is built from the file's name on the NAS TODAY (`nas_name`, set by the runner as the
  render starts), not the name it was queued under: Magnet renames library files.
- A name too long for the NAS (240 bytes, leaving room for the staged `.part`) counts the
  filters, then drops them. The tier always stays.
- **A swear word is never written out where he reads it** (decided 2026-12-28, for the page and for
  Plex; one star since 2026-12-30, for its vowel, and a slur keeps its ends only): `h*ll` on the page (`web/words.js` `starred`) and on the debug reel's labels, `h-ll` in a
  file's name, which a shared folder lets hold no star (`engine/starred.py`). Only how it reads.
- **The sound tag in the name is the edition's own** (`render._resounded`, `edition_sound`;
  live-caught 2026-12-28 by Magnet's Automatic: Drive's two editions on the NAS still read
  "TrueHD 7.1 Atmos" like the original). The name is the source's and its square bracket
  describes the source's track; the edition holds one E-AC3 track of at most 5.1. So
  "TrueHD 7.1 Atmos" and "AC3 5.1" both read "DDP 5.1", "AAC 2.0" reads "DDP 2.0", and
  never "Atmos" (ffmpeg's encoder writes none). Only a recognised tag inside square
  brackets is rewritten: a title is never touched and a name with no tag gets none. An
  edition made before this has the old name, and a new render replaces only a file of the
  very same name: rename the old one first (Magnet), or two copies sit side by side.

## Films that are not Dolby Vision (probe.picture_verdict)

MEASURED 2026-12-28 on Adam's library, 1,021 film files: 619 Dolby Vision, 137 HDR10, 265
plain (SDR). Only the first kind could be made. An HDR10 film died in `pass2` on `dv[0]` of a
None, after its download and its scan; a plain one was refused at the same point. Every piece
had passing tests and no test had put such a film through `pass2.run`
(`test_sources.WholeRenderTests` does now, with a real decoder and encoder and every gate).
- **One question, asked by both passes**: `probe.picture_verdict(stream)`. A film Pass 2 will
  refuse is declined before it is scanned, whatever kind it is.
- **The encoder names the film's own colours** (`render.build_x265_command(colours=)`). It
  named every picture PQ BT.2020, which is why SDR was refused. A film that names none (156 of
  the 265) gets an edition that names none: nothing is guessed. `verify_output` holds the
  output to them. Wide colour with no curve named is refused: it could be HDR.
- **Only 10-bit HEVC is copied in stretches** (`probe.copyable`). H.264, VC-1 or 8-bit is
  re-encoded from end to end, and so is a film whose keyframes are open (x265 leaves them open
  by default, so most home-made rips are).
- **A copy begins and ends only at a keyframe with nothing stored behind it that is shown before it**
  (`probe.joinable`, from the time of every packet; 2026-12-30). A look at two places of the film
  stood here before, and Back to the Future Part III, 4 of whose 16 keyframes in ninety seconds are
  open, was given up on in the middle of its render. An open one INSIDE a copied stretch does no
  harm, `render.copied_structure` judges the two ends. **Unless the film's headers change on the way**
  (`render.headers_change`): ffmpeg puts the file's copy of them before every keyframe it hands on, a
  decoder starts anew there, and the pictures leaning on what came before are dropped: 720 packets,
  712 pictures, and every gate that counts packets says yes. Such a film is re-encoded whole.
- **VC-1 gives its packets the times they are decoded at** (`probe.SHOWN_LATER`; 9 of 2,959 films and
  episodes, The Notebook, Rush Hour and Star Trek among them). ffprobe says the picture starts at 0,
  the decoder hands the first one on a frame later, so every stretch began a frame early and the edge
  gate refused the edition. `probe.probe` puts the true start in; everything that asks for start_time
  has it from there. Measured on three originals: a jump gives the same picture at the same time as
  decoding from the start. A piece cut out of such a film with `ffmpeg -c copy` does NOT: it marks every
  picture as a keyframe. Cut test pieces with mkvmerge.
- Its name says so: "x264" becomes "HEVC 10bit" (`render._repictured`), brackets only, like
  the sound tag.
- Still refused, 5 files that day, each with its reason: Dolby Vision 5 (1) and an
  8.1 on a bt709 base (1), and full-range pictures (3: the renderer's black is limited range).
- **A disc's own Dolby Vision, in two layers (Profile 7) or one its file calls 8.6** (4 and 6 films: Venom: The Last
  Dance, Back to the Future; 2026-12-29). The metadata of the encoded stretches was converted to 8.1 and
  the copied ones kept the disc's, second layer and all, so every such film was refused after its whole
  encode. A copied stretch is converted too (`pass2.copy_segment(one_layer=)`, `dovi_tool -m 2 convert
  --discard`). 8.6 is the same picture: accepted where the file itself says its curve is PQ.
- **HDR10+** (84 films by their names, nearly all with Dolby Vision too): made, every gate passed, but only
  copied stretches keep it. An encoded one has none, and a screen that uses it falls back to HDR10 there.
  x265 as built here cannot write it; `hdr10plus_tool` could put it in after, and is not installed.
- **Dolby Vision without a mastering display** (6 of the 619, The Sword in the Stone): x265 will not
  open for it, so the pictures are encoded without the metadata and dovi_tool puts it in after
  (`render.build_rpu_inject_command`). No mastering display is made up.
- **A transport stream or an AVI is declined before its scan**: no seek in either is exact. None of
  the library's films is one.

## One clock: everything counts from the film's first picture

Read off the library's own headers, 2026-12-29: of 790 films 110 have sound that does not begin at 0 and
were refused; in 214 it ends more than 50 ms off the picture, refused only after the whole encode; in
36 the picture itself begins late (two of them by 1.9 s), and there the scan, the subtitles and the
edition each counted from another moment.
- **What is heard, read, sampled or drawn is timed from the first picture**, never from the file or
  from the sound's own start. `render.on_picture_clock` puts every decode of a track there (late sound
  gets silence before it, early sound is cut) and rides on the track's own description
  (`stream["clock"]`): the plain command, the fill and the voices are all given it, and a new decode
  of the film's sound has to use it. Shifted by its stamps: `aresample`'s `first_pts` counts in the
  input's rate, and 1.9 s became 0.63.
- **The track is brought to one kind of samples before that clock** (`render.one_kind`, 2026-12-29). Where a
  track changes its samples, rate or layout on the way ffmpeg makes its filters anew, and a new `aresample`
  begins at 0 again: up to 932 s of silence there and everything after it that late. Pulp Fiction's DTS does it
  with its very last packet, and was refused once its picture and every voice were made; a change in the
  middle would have put every mute after it in the wrong place. MEASURED: an ordinary film's bytes stay the
  same (seven kinds of track), also in the scan, which folds to one channel BEFORE it, with the mix levels
  an AC-3 track carries.
- **A seek counts from the file, a frame number from the picture** (`probe.late_of`, `picture_late`):
  a seek adds the difference, in both gates' readers too.
- A track that ends before the picture passes only where the film's own sound ends there
  (`render.sound_length_verdict`).
- **A film may open with pictures nothing can decode** (about 8 of the 790: Shrek 2, Baby Driver): it
  begins at an open keyframe, and the pictures shown before that lean on ones that are gone.
  `probe.lead_of` knows how many; they are in no count, and their metadata and packets are left out.
  Where the packets' times do not tell (VC-1 has hardly any; a copied MPEG-2 disc repeats the first one's), it goes
  by which opening packets became a picture, by their place in the file (2026-12-30).
- **A packet may hold no picture** (`probe.strays`, 2026-12-30: two of the 389 Dolby Vision films looked at, Back to the
  Future and its third part, about once in ten seconds). Whoever joined them left a picture's metadata behind the
  next picture's headers, in a packet of its own. The count is of pictures then, a copied stretch takes so many
  packets more, and the metadata is put back behind its picture before dovi_tool sees it (`render.tidied`); it
  threw it away, and the film was refused after its scan.
- **dovi_tool opens a raw stream or an .mkv, nothing else.** An .mp4's Dolby Vision is read through a pipe
  (`render.extract_rpu`). Until 2026-12-30 such a film was scanned whole and then refused; the library has some.
- **A film may misname its rate** (8 of the 790: 500/21, 42 whole milliseconds a frame, for one that runs
  at 24000/1001). `probe.true_rate` reads every packet's time and answers with the true rate only
  when every single frame sits where that rate puts it; else the film is declined. So is one with pictures
  missing (`probe.uneven`), here and not after its whole decode. Everything after
  the scan reads the rate from the map (`media.rate`), and the encoder is told it in the pipe's own
  header (`framepipe.switch(rate=)`): the decoder passes on what the container says.
- **To try a kind of film, make a small one and put it through `pass2.run`** with a real encoder and
  every gate (`test_sources`, `test_soundclock`, `test_carryon`). About seventy kinds have been: every
  one that failed had passing tests for each of its pieces.

## What is going on behind a black screen: AI summaries (engine/describe.py)

A black screen's first line is its reason (user-dictated 2026-09-23). Under it, one sentence
says what is happening, and changes through a long scene (user, 2026-12-27). **The lines follow one
another and none is up for more than five seconds** (user-dictated 2026-12-27: one after
the other, as many as the stretch needs). A black stretch is cut at shot changes into spans of 3 to 5 s
(`describe.pieces`); the first begins once the reason above it has been read (2.5 to 4.5 s
in), and a stretch with under 2.5 s left after that carries the reason alone. Four frames a
span come from the scan's `proxy.mp4`; the worker (`worker/lib/run_describe.py`) asks the
model, naming the reason; the engine screens the answer (`describe.clean`) and hands it to
`framepipe.cover_runs` as a note, which can change what a black frame says and can never
uncover one. One line a span, in its own time: a line never takes a neighbour's time, and a
span that says nothing new shows nothing (`describe.notes`, below). MEASURED on
Drive: 127 spans, 111 to 114 shown a tier, the longest up 4.96 s. **Never a gate:** no model, no proxy or a
dropped sentence leaves the reason alone and a line in the report.

- **What a person at VidAngel wrote of the scene comes first** (`engine/told.py`, `WORDING` 26,
  2026-12-29). Their sentence says WHAT happens ("A man holds another man under in a lake", where the model
  had seen somebody swim out to sea); the model adds only what it leaves out (who, where, how it ends), and where the
  two disagree VidAngel is right (`describe.notes(told=)`). No model is needed for theirs.
  - **Never raw**: some are explicit. `told.line` words each for the level, by the same ladder, and
    takes the camera and the clothes out of it. How somebody was maimed is said at no level: "A man
    kills another man with a sword."
  - **A last check a level** (`_NEVER_SAID`), whatever the rules made of a sentence. Read off eight
    films, they let words through on two nobody had read. What a level's own words cannot say is said
    in the next level's, and an act none can say is still "A man hurts another man." (`_at_least`).
  - **Read word by word** (`engine/whodoes.py`): "dead" and "bloody" are of the one they stand beside, a
    threat or a joke is not told as done, and where a sentence does not say who, nobody is named. At G
    what is done to somebody is always who hurts whom. `whodoes.mend` looks last: is it a sentence?
    What a cut leaves is asked in general (`told._NO_SENTENCE`, "A man's hand is as he holds a rope"), not
    word by word. "A dead man and a dead woman" are both dead, a drawing of something is not the thing, and
    an injection or a birth is no wound.
  - **A death is plot, and every level says it** (`whodoes.death`, decided 2026-12-29): PG "A man shoots and
    kills another man.", G "A man hurts another man, who does not get up again." What is said outright counts
    (to death, drowns, beheads), and what can mean nothing else (shot in the head, a throat cut, blown up). A
    wound in the chest or belly does not, nor a threat, a toy, a trick, an operation or somebody dead already.
    Who dies is the one it is told of, never whoever stands nearest or carries what is left. A head that is
    off is a death too (`whodoes.beheaded`), its owner's where the sentence says whose. So are gunned down, shot
    dead, burned alive and a head that explodes (`_shot_down`, `_whose_head`), not a plane that is shot down.
  - **Whose head, arm or blood it is** (2026-12-29): "she hits her head on a wall" is her own (`describe._their_own`, the
    model's lines too), somebody who looks at blood is not hurt, and somebody held by the throat is, at G.
  - **Somebody young in a scene of a body, and nothing is said of it, at any level** (`told.young`, decided 2026-12-29).
    It was asked of one sentence, and the next one says "he", "her" or "the man": of 157,051 descriptions some 45 showed it
    as if grown people were meant. Any sentence of any entry on that black screen names the young one, any other the love,
    the undressing, the bed or the body; an entry of a body within 30 s counts too. The reason stands alone: the model
    is not asked and gets no frame (`told.quiet`, `describe.plan(young=)`), and one that names a girl in one answer says nothing
    more on that black screen. The voices ask the same function. So does the picture's own rule (`levels.floor`) ask the
    whole description: a teenager's underwear in the second sentence stayed in at PG-13. What it costs: 363 descriptions.
  - **What stayed in although it belongs out** (`levels._also`, read 2026-12-29 off every scene of 4,220 lists). A list of single
    words missed it, so it is asked beside them, at every level: somebody young under "Nudity & Immodesty" (a body by
    definition, whatever the garment) and, since 2026-12-30, under "Sex", any kiss of a grown one and a young one but a fond one, two teenagers who do more than
    kiss, "during sex", somebody nude who is hit there, a drill, a branding iron, a brain or somebody on fire under the milder
    violence, a poster of somebody nude (a photographed person is a person), somebody undressed by force, and a child a grown
    one hurts wherever it stands in the sentence. To be pushed or grabbed is not in it.
  - **No sentence may hold a film up** (2026-12-29): "two boys' heads" went round in `whodoes.mend` for good, and one
    pattern tried every way to cut up a line's words. The loop has a count, and `test_linetime.PatternTests` reads every
    pattern of eleven files for a group one text can be split in two ways by, and times it. And each line is worded once
    in a process of its own first (`engine/linetime.py`): what takes over a second there, or breaks, is left out and
    counted in the report. Nothing inside the engine can stop a pattern at work. The lines of the captions are not asked.
  - **A thing hurts nobody, and an act goes before the blood** (WORDING 27, 2026-12-29). "A bloody hammer" had made its holder
    hurt; a sentence with an act and some blood tells the act; two people with blood on them are both named. Nobody knows
    whether a nurse is a he ("their clothes"), a creature is an it. A carcass is a dead animal, stage blood is fake. Below
    PG-13 a needle or a syringe in somebody's chest is "is given a shot", a private dance "dances", a hand up a skirt nothing. What no rule can word but says
    who is shot or beaten in it still says that they are hurt (`told._somebody_is`).
  - **Nobody is in pieces below PG-13** (WORDING 29, 2026-12-29, `told._in_pieces`). "Half of her face explodes", "burn to
    ashes", "eaten alive", "with a leg missing" carry no word of blood, so no list had caught them: they are told as somebody
    hurt or dead, and the one it was done to (`told._gone`), never the one who did it. Clothes torn off somebody are not told
    at all. A robot, a doll, a puppet and an insect may lose what they like. "Falls down dead", "goes into shock and dies" and
    "falls on a man and kills him" keep their death at G ("does not get up again"); an act that is only "shown" is told as the act;
    a drug somebody only talks, jokes or sings about is not taken.
  - **Who is looked after is plot too** (`whodoes.tended`, 2026-12-29): surgery, stitches, a bullet taken out.
    PG "A man treats another man's wound.", G "A man helps another man, who is hurt."; at G nearly every such
    line had been nothing (Drive: 26 s with the reason alone). A knife pulled out of somebody says they are hurt.
  - **Below PG-13 a word nobody has read is not said** (`engine/levelwords.py`). A list of what may not
    be said always missed the next word. A new one costs the end of a line, or the line. MEASURED on
    300 unread lines a level: too much 3 at G and 3 at PG, false 1 and 2, no sentence 2 and 0; the
    kinds found were then mended. Read a fresh sample after moving a rule, not the one it was made for.
  - **Never early**: VidAngel's times are six-second slots, so a line waits until its tag has
    certainly begun (`BEGUN_S`), or comes as late as it can still be read.
  - Before moving a rule: `told_score.py` in the hub's black-screen-text tools counts slips and lost acts
    per film; slips must be 0, on the exam films too (counts only: they are never read). MEASURED:
    0 on 50 films' lists at all three levels. Then READ the lines of the films learned from.
  - The repository is public: no sentence of theirs goes into the code or a test, only ours in the
    same shape (and those found two mistakes theirs had not).
  - What was written is part of the edition's identity (`pass2.describing`, `told.digest`). A map
    scanned before 2026-12-29 has no sentences: the film needs a new scan to get these lines.
- **Which way somebody goes cannot be seen on stills** (`describe.stands`, 2026-12-29): the model had a man
  enter the shop he comes out of. Its "enters", "exits" and "leaves" a place are "is in" or "is at" it.
- **A line that only says again what was just read is not shown** (`describe.nothing_new`,
  MEASURED 2026-12-28). A scene cut between two shots read A, B, A, B: Drive 0:43:36 to
  0:44:47 was twelve lines saying two things, Pulp Fiction said "A woman brushes her teeth in
  the bathroom" three times in forty seconds. A line had been held only against the line
  directly before it, letter for letter. Now it is held against every line shown in the same
  black screen in the last 30 s (`REPEAT_SECONDS`), and is a repeat when its words that carry
  news stand in that line in the same order, all but side by side. In order, and close,
  because "a woman pushes a man" after "a man pushes a woman" is news, and so is "a man
  runs" after "a man walks as others run". After 30 s it may be said again. On the two
  films' 576 real answers: 39 more lines not shown, every one read, none of them news.
  **Which black screen a span is in is the span's own `stretch`, not whether it touches the
  span before it** (MEASURED later that day: 7 pairs of Drive's spans in one black screen do
  not touch, a shot too short for a line lies between, and each gap wiped what had been
  read; the bathroom line came up three times in 27 s). On Drive's 130 answers: 5 more lines
  not shown, all of them the same two men standing.
  **A guess at a mood is not news** (`describe._GUESS`): Drive's last scene said a man looks
  up seven times in forty seconds, each with another reading of his face ("seemingly lost in
  thought"). A guess is still SHOWN the first time; it is only never why a line is said
  again. 3 more lines not shown there.
  **People who stay as they are are described once** (`describe.same_picture`, 2026-12-28).
  Pulp Fiction said twenty times in a hundred seconds that men stand in a kitchen with mugs,
  and ten times that two men are restrained, each with the same words in another order, so
  each was news to a rule that compares two lines. A line in which nobody does anything (they
  stand, hold, look, talk, kiss, or are held) is held against ALL the lines of the last 30 s
  together. Anything done, anybody new, another number or another thing is shown, and so is
  something held TOWARD somebody. 48 fewer lines there at PG, 3 on Drive, every one read.
  **On one black screen a line has to name something none before it had** (`describe.all_known`, 2026-12-29):
  somebody, a thing, a place, a number or an act, each under one name ("VR gear" is the headset, a rude gesture
  the crude one). The first whole episode had 36 such lines in three minutes over talk that is heard. What
  happens fast or is violent goes by the last 30 s as before, and after 25 s with nothing up anything may be said.
- **Read as a viewer, both films, all three levels** (2026-12-28, `WORDING` 17): nobody is "a
  character" (it reads "a person"), a cut or a camera move is not something that happens,
  "in a private moment" is a mood and goes, how somebody lies in a sex scene is said only at
  PG-13, a posture in an assault at no level, and at G a blade coming down on somebody is a
  threat. No question changed, so no kept answer is asked again.
- **At G a line names no drug and no drink** (`G_WORDS`, the G question; `WORDING` 10).
- **The question asks for a complete sentence with its articles** (`describe.FULL_SENTENCE`,
  `WORDING` 13). MEASURED 2026-12-28: 56 of the 459 lines two editions showed opened like a
  headline ("Man approaches woman in hallway."), mostly in short spans, where the model is
  asked for few words and saves them on "a" and "the". Tried on the Mac with the real model,
  Drive's 130 spans at PG both ways: 12 such lines became none, 7 bare nouns inside a line
  became none, 7.9 words a line became 8.3. What it says of a scene was no better or worse.
- **"The viewer" is the camera** ("looking toward the viewer" became "looking ahead"; it was
  thrown out as the question handed back, three times on Drive).
- **At G a weapon put to somebody is a threat to the person**: "forces a hammer into another
  person's mouth" went onto a G black screen whole, and "holds a hammer to another man's
  head" read "threatens another man's head". Both are "threatens another man" now; a hammer
  put in a toolbox is left alone.

- **The summary serves the censorship, never the other way** (user-dictated 2026-12-27:
  nothing is dwelt on for its own sake, and what happened is still told, as it was or for the plot). It
  states the fact the way a parents' guide
  does ("A man is shot in a car") and is dropped if it describes a body, dwells on an injury,
  prints a filtered word, or puts a child in a sentence with a body word.
- **Any time there is violence the line says what the violence is, and it is toned down with
  the tier** (user-dictated 2026-12-27).
  A violent span is asked who does what to whom in ITS OWN few seconds, and how someone is
  hurt if someone is. The ladder (`describe.grade`, `plainer`, `soften`): PG-13 "A man is
  shot in the head and killed."; PG "A man is shot and killed." (not where, not how badly, no
  blood); G "A man is hurt." (not the act, the weapon or the death). A line is reworded down
  the ladder before it is ever dropped, and at G an act is renamed only when it is done to
  somebody ("a man cuts a piece of meat" is left alone).
- **A G edition asks of a violent span what a PG edition asks, and the code says it softly**
  (MEASURED 2026-12-28: all 106 lines of Drive's G edition, read against what PG had been
  told of the same frames). G had a question of its own, "fit for a young child ... say only
  that someone is hurt or that people fight", and the model made the scene kind instead of
  quiet: "A man helps another person who is lying on the floor." of a hammer attack, "A man
  points his finger at someone." of a handgun, "Two people are in a room." of a beating,
  "Someone is holding a small animal in a car." of a hand gripping clothing. His rule lets a
  G line say less "if the plot is still maintained"; a rescue where there was an attack is
  another plot.
  - `describe.soften` carries all of G's toning down now, where each rewrite can be read and
    tested: who is hurt and by whom stays; the act, what it was done with and the death go
    ("One man attacks another with a rod." is "One man hurts another."); a firearm that is
    only held is "a weapon" (a blade, a bat or a tool keeps its name: "cuts a piece of meat
    with a weapon" is worse than the knife); a weapon swung at a thing threatens nobody.
  - A word that can only be an attack and is still in a G line after the rewrites drops the
    line (`G_WORDS`: "shoots", "stabbing", "tortured"; not "hits", "cuts" or "kicks").
  - The rules are the model's own 649 distinct answers for two films run through the G
    screen, every miss a row of `test_what_pg_is_told_as_g_says_it`. PG and PG-13 lines did
    not move (0 of 917 answers). Before adding a rule, run the corpus again
    (`gsoft/measure.py`-style: every kept answer file's values through `clean(tier="G")`,
    then READ what still names an act).
  - The two editions share their answers for violent spans (`answer_key`): the second of
    them for one film asks the model about the other scenes only.
  - **At G every span is asked the plain question first, and G's own gentle one (his "say
    they kissed") only of a span whose plain answer cannot be shown** (`wants_gentle`,
    `GENTLE_AFTER`: it describes a body or carries a G word; never a violent span, never an
    injury dwelt on). The gentle question was every non-violent span's until 2026-12-28 and
    went vague where nothing needed hiding ("draws lines on a mirror with a small tool").
    MEASURED with the real model on the Ally: 23 of Pulp Fiction's 446 spans are asked
    twice, 1 of Drive's 140. So G and PG share every plain answer (`answer_key`): a second
    edition of a film asks the model almost nothing. `WORDING` 15.
- **Never hand the model an act to find, or frames from outside the span** (MEASURED
  2026-12-27 on Drive, 63 violent spans on the Ally). Asked to "name the act itself (shoots,
  stabs, beats, chokes)" and shown six frames from across a whole scene for its opening line,
  it said "A man is stabbed and killed by another" of a man found beaten in a car park and
  gave several scenes stabbings the film does not have. The question names no act and says
  "State only what these frames show ... never guess". VidAngel marks whole scenes, so most
  spans of a violent scene are not the blow: those say what the people are doing ("A man
  stands with arms crossed"), and an answer that opens "No violence occurs in these frames;"
  loses that clause (`_NO_VIOLENCE`).
- **A line cut to fit its time keeps the clause that names the violence** (`describe.act_clause`,
  live-caught 2026-12-28 wording Drive's motel scene at all three tiers). The model tells
  things in order and a line was cut from the end, so "A man enters a room, then attacks
  another man with a tool." read "A man enters a room." for the seconds the attack is black.
  The subject is borrowed from the opening clause only when it is plainly a person. And "One
  man attacks another" is a whole sentence: it was cut to "One man attacks" and not shown.
  MEASURED on 350 real answers at six span lengths: 33 lines change, 27 of them from nothing
  shown, none for the worse (the commit message says 21; 27 is the count).
- **A cut never ends on half a clause** (`describe._open_clause`, `_says_something`; found
  2026-12-28 by reading all 366 lines Pulp Fiction's first edition shows). Six stopped on the
  subject of a clause whose verb was cut away ("Two men are restrained and gagged while a
  police officer.", "...speaks while another man.") and one on a verb that lost its thing
  ("A man in the driver's seat holds."). A clause the cut fell in is kept only if it got as
  far as what its subject does ("while another watches", "then turns"); otherwise it goes
  whole, unless it is the clause that names the violence. A dropped "a"/"the" takes the word
  that held it. MEASURED on the 497 real answers of two films at five span lengths: 44 fits
  change, 8 lines are no longer shown, none reads worse. `WORDING` 8.
- **A cut ends where a phrase ends, or the line is not shown** (`describe.shorten`,
  rewritten 2026-12-28 after reading all 334 lines of Pulp Fiction's G edition; `WORDING`
  16). A line cut to fit its seconds was cut at a word count and tidied from the end, and
  on a black screen it read "A security officer sits quietly in a dimly lit.", "A man
  speaks on a phone, his expression.", "A police officer comforts.", "A man stands over a
  person lying.", "Two men, one in a robe." The cut is now decided by the word that was
  cut AWAY: it stands where the next phrase starts, and anywhere else the phrase it fell in
  goes whole, with the word that held it.
  - A thing's name is never cut in two ("a dimly lit | room", "a dark | parking garage",
    "a car's | running board"), and a comma between two words for one thing is no place to
    stop ("dark, | snowy terrain").
  - A doing word is not left without what it needs: its thing ("comforts | a person",
    "confronts | two others"), its "up" with a thing after it ("picks up | a hammer"), where
    somebody looks or lies ("and looks.", "who is lying." read as telling lies). "A man
    gets up." and "A man lies down." are whole.
  - What a thing is seen doing goes and the thing stays ("a syringe | filled with", "a crow
    | perched above"); "with his arms | crossed" goes whole.
  - An aside between commas is all or nothing, and one word of a phrase begun after a
    comma is dropped ("looks up, seemingly | calm") unless it is whole ("sit together,
    talking | and ...").
  - **Who somebody is and where they are is not a sentence** ("A man in the driver's
    seat.", "Two men in a yard."): what they do was cut away, so nothing is shown and the
    reason stays up alone. A word that names the violence is never dropped this way ("A
    man with a hammer threatens." is why the screen is black).
  - MEASURED on all 1022 distinct real answers of the two films, cleaned at each level and
    fitted at every length a span can have (`gsoft/fit/snap.py`-style, then READ every
    changed cut): 336 distinct cuts change at PG-13, no whole line. On the films
    themselves at G, from the model's own cached answers: Drive shows 105 lines before and
    after; Pulp Fiction 322 where it showed 334 (4 more with no time to read, 4 more that
    say nothing new once the fragment is gone, the rest the G rules below).
  - Tune it the same way: a snapshot before, a snapshot after, and every changed cut read.
    Eleven rounds of that found what `test_describe.CutsReadTests` pins (a rule that fixed
    "looks." dropped "Someone is hurt on the floor."); no suite would have.
- **What the same reading found in G's wording** (`_SOFTER_HURT`, `_GAG`, `_G_NEVER`):
  - An attack named as where or when somebody was hurt is still the attack named: "lies
    injured after a violent attack" is "lies hurt". Held at gunpoint is "threatened". A
    weapon is loaded with nothing named. What somebody is restrained with is not said, and
    a whip drops the line.
  - **At EVERY level a gag is called a gag**: "Two men are restrained with red balls in
    their mouths." was on a black screen at all three. Only a ball; a tube in a mouth is
    another thing.
  - At G a mouth forced open is not shown at all, nor a posture ("watches another man bend
    over") where the scene is filtered for sex; in a scene filtered for violence the same
    words are a man cleaning a car, and stay.
  - **A child is never in a sentence with a toilet or a bath, at any level, whatever the
    scene is filtered for** (`WASHROOM_WORDS`; 2:19:17, the model called a grown man
    reading on a toilet "a boy"). The cautious side: "A girl brushes her teeth in the
    bathroom." goes with it.
- **At PG, blood on a thing is not an injury** (the same reading: "Two men show injured soaps
  to a third", "holds an injured object", "an injured stick"). "Bloody" becomes "injured"
  only before a person or a part of one; a thing just loses the word.
- **"Away" is where somebody looks, nothing else.** "Off-camera" became "away" wherever it
  stood, so Drive read "A man points a gun at someone away." Only after a looking word now;
  anywhere else the camera word just goes. `WORDING` 9.
- **Read an edition's lines, all of them, after a wording change** (`pulp_lines.py`-style: the
  map, the scan folder and the render's `describe.json` rebuild every line in film order).
  Both faults above passed every suite and the three-tier reading of one scene.
- **A line that only says nothing happens is not shown** ("No action occurs in these frames."
  was on a PG-13 black screen that day), and no kept line speaks of "these frames".
- **Word a scene at all three tiers before trusting a wording change**: every fault above was
  found by reading one scene's lines side by side, not by a suite.
- **At G it is softened, and may say less than the truth** (user-dictated the same day: sex is
  told as a kiss, and a changed statement is fine while the plot holds). `describe.soften` rewrites the plain
  answer, and only a span whose answer still cannot be shown is asked the gentle question
  (above; a violent span never is: the rewriting is all of its toning down).
- **And so does the reason above it** (2026-12-28: a G black screen read "A sex scene" over
  "They kiss"). At G a sex scene's reason is "A kissing scene" (`captions.SOFT_SUBJECTS`,
  through `lines_for(..., tier=)`): his words, applied to the line they were not said of, and
  to nothing else (nudity, a gesture and violence are named as they are). Since 2026-12-29 no reason has a word
  its level mutes: "A love scene" at PG, "Mature content" at G and PG (as long as "Sexual content", so no
  sentence under it moves). `describe.reason_level` says which level's reason an edition has. The summary model
  is still told the truth (`subject_of` without a tier): it has to know what to soften.
- **A scene that may be given another sound says nothing about its sound** (2026-12-28): "A
  sex scene — picture blacked out". The line is drawn before the sound is made, and a scene
  whose sound cannot be made falls back to silence, so neither "muted" nor anything else can
  be promised there. `pass2.remade_frames` says which frames those are (none with the fill
  off or nothing to listen with), and a scene at least half in them reads so. So does a scene
  in which a made voice says even one line (`lines_for`'s `voiced`). `describe.plan`
  is not told, so switching the fill moves no span and asks the model nothing again.
- **It is a switch: Settings, "AI summaries"** (user-dictated 2026-12-27; `settings.ai_summaries`, on by
  default). The runner
  reads it as each render starts. Off, the model is never loaded. The switch is part of the
  edition's identity (`pass2.describing`, `render_digest`), so an edition made one way is never
  reused as the other.
- **The model is a folder in the repo: `worker/describer/`** (user-dictated 2026-12-27). `MODEL.json` there pins the
  source, the revision and every file's size and checksum, and is what the engine reads to
  know which model it has (`describe.identity`). The weights are 8.9 GB and out of git (GitHub
  refuses files over 100 MB): `worker/lib/fetch_describer.py` fetches them once per machine
  and proves them; `--pin` is the only way the model changes. Setup warns when a machine does
  not have it (`preflight.check_summaries`).
- **A wording change asks the model nothing it has already answered** (`describe.asked`,
  2026-12-28). The raw answers (the render's `describe.json`) belong to a model, its revision
  and the frames a span, not to `WORDING`: an answer's key is its frames and its question, so
  a change to how a line is screened or cut finds the same answers and one that changes the
  question misses by itself. Before that, `WORDING` 16 (which asked not one new question)
  would have had both films' 586 spans described again. The EDITION is still made again:
  its identity carries the wording.
- Chosen 2026-12-27: Qwen3-VL-4B-Instruct, Apache-2.0 (the user: as big as that machine can carry in good
  time). MEASURED on the Ally's 16 GB card: 8.7 GB, 1.1 to 1.4 s a span. SmolVLM-500M
  said "A man is cuddling a cat" of a beating; Florence-2 could not be told the reason. Do NOT
  feed the model the dialogue: it quotes the lines back, swearwords included.
- Its processor needs `torchvision` in the worker venv, installed pinned to the torch already
  there.

## The writing on a black screen can be read in the time it is up (engine/captions.py)

User-dictated 2026-12-27. Until then both lines ran across the very
top of the picture at 2.5% of its height, and nothing tied a line's length to its time.

- **Where and how big.** The writing sits in the middle of the picture, centred: the reason at
  4% of the picture's height just above the middle, the sentence at 5% just below it, wrapped
  into at most three lines of about 38 characters (`captions.wrap`). Both are anchored, so the
  reason does not move when a sentence arrives or changes.
- **The clock is `captions.read_seconds`: 15 characters a second after half a second to find
  the line** (the slow end of subtitle practice). Everything else is worked out from it:
  - a black screen too short for its whole reason carries a shorter one (`caption_for`):
    "Graphic violence — picture blacked out, sound muted", then "Graphic violence, sound
    muted", then "Graphic violence";
  - several scenes that touch or overlap are ONE black screen and have one reason (`captions.joined`,
    2026-12-29): "Graphic violence, nudity — picture blacked out", the graver first, three at most, what
    says the same twice said once (`COVERS`), and "sound muted" only where every one of them is. Until then
    each put up its own and they followed each other too fast to be read;
  - the model is asked for only as many words as the span has time for (`describe.words_for`),
    less the time the reason above takes where a stretch begins (a span's `lead`);
  - a sentence that still runs over is cut at a clause (never inside a phrase, never on the
    word before "of"), or is not shown and the report counts it as "no time to read"
    (`describe.notes`);
  - a black stretch with under 2.5 s left once its reason is read gets no sentence at all.
- **The writing must never sit on a pixel the gate reads.** `maskqc` reads ONE sample at the
  exact middle of every black screen and four at 20% and 80% of it, and expects black. That is
  why the rows between the two anchors (47% to 53%) stay empty and the reason and the sentence
  are never placed outside 22.5% to 77.5% (the film's own captions have their own rows below
  the lower samples: the next section). `test_captions.GateTests` holds the layout to the
  gate's own points: move either one and it fails there, not an hour into a render.
- A change to any of this is a different picture: `captions.FORMAT` (in the caption digest),
  `pass2.PICTURE_REV` and `describe.WORDING` are bumped so nothing made the old way is reused.

## What is said behind a black screen: the film's own captions (engine/spoken.py)

User-dictated 2026-12-27, of a sex scene that is black with its sound off: its captions
stay, at the times they would have had if nothing were hidden. **And only there** (user-dictated later
that day, of the reel that followed: none on a
black stretch whose sound still plays). So a black screen WHOSE SOUND IS OFF carries the lines people say, at the
bottom where subtitles are, each on the frames its own subtitle is up for; a black screen that
keeps its sound carries none, because the line is heard. They are burned into the black frames
(they must show whatever the player's subtitle setting is; the edition's own subtitle tracks,
"An edition has the film's subtitles and chapters", have no line there).

- **Which frames** (`spoken.where_silent`, `pass2.silent_frames`): black AND under a full mute,
  frame by frame. A full mute is a scene decided "blackout+mute" or a stretch VidAngel takes
  the sound of (`full_mute_moments`); a single muted word is not one, the scene around it is
  heard. A film whose black screens all keep their sound gets no captions and a line in the
  report saying so.

- **Where they come from.** The scan's `subtitles.json`, beside the proxy; ONE track (the
  one saying the most during the black stretches, the plain dialogue track before the SDH
  one). A film with no subtitles is read from its transcript (`words.json`).
- **Only what is said.** A described sound ("[moans]", "(gunshot)"), anything sung and a line
  that is only noises are left out: on a black screen they describe exactly what was filtered.
  Also where a sound or a song runs over two rows, and so is the name of whoever speaks ("- WOMAN:",
  "MAN 1:"): until 2026-12-29 those were printed, and a made voice said them (`dialogue.rows`, `unnamed`).
- **A word the edition mutes is never printed** (`spoken.hush`): the words of the mutes over
  that caption become a dash, and so does any listed word unless a `doesnt_count` moment
  shows this edition   this edition keeps that very utterance. A line under a mute that names no word (a
  stretch VidAngel takes for something nobody could place) shows only what is known to be harmless
  ("What may still be said of a remark", below). MEASURED on Drive: the list did not know a word VidAngel
  takes there and the caption printed it; the word is on the list now. Do not read "what was muted" off the transcript's word times:
  they run up to 1.6 s a word and overlap.
- **A scene's own mute hides nothing.** That is the case the rule was dictated for.
- **What a subtitle of a level does not say is not said there either** (2026-12-30: "naked" was "undressed" to read and still
  heard). `lineword.unsaid(words)` is the one table for both: the places of a line its rules word for the level although nothing
  is muted there, each with the word list's severity. No second list of such words. In a muted word's own place `slots` says
  what `fit` prints (`_laddered`). The sound asks it in `subtitles.places_unsaid` (the transcript, cut into lines at a
  sentence's end or a pause) and in `cross_reference` (read and not heard): a card for each place, "unsaid" on it, the
  label "sexual", its edges measured like a listed word's. Such a card is never one with a listed word's (`moments`: the
  listed word would decide it), no entry of the filter list lands on it (`vidalign.join_language`), and it hides nothing in
  the caption (`spoken.hush`: the line is reworded whole). A listed word that is out wherever the phrase is needs no second
  card. What the voice says in such a place is what the caption has there
  (`muteword._as_read`: "your navel" is "you" in one line and "stomach" in another), and the whole line where that cannot be
  told from the words round it or is too long; a listed word inside the phrase does not decide it (`_another_way`). The last listening (`lastlisten`) does not know these words yet. On the transcripts of three films made at G: 4.3 s
  of new silence in all, two places a film at most; the rest was silent already.
- **But each line is worded for the edition's level** (`engine/lineword.py`, the last thing
  `pass2.spoken_for` does, 2026-12-28), so what is printed and what a voice may speak are the
  same rows. Until then Pulp Fiction's sexual lines and the shouts of its assault were
  printed word for word at PG. One function, `lineword.fit`, pure:
  - **Plot comes second only to censorship** (user, 2026-12-28: what is heard behind a black
    screen has to keep to the plot). So a line loses the words its level can't have, never the whole of
    what it says, and in doubt it stays, reworded. A sexual line goes down a ladder (PG-13 may
    say have sex or make love, PG make love, G kiss); a body's part becomes the person ("He
    touched me."); "He raped her." is "attacked" at PG and "hurt" at G. A refusal ("Stop.",
    "No.") always stays. The same reworded sexual line twice running is shown once.
  - Urging in a sexual scene is the scene's sound in words and is left out at every level, with
    what only hangs on it ("Me too."). A "Yes." that answers a question stays, and so does a
    line that broke off ("It's...").
  - In an assault, shouts of four words or fewer are left out at every level and calm lines
    stay. At G a line about holding somebody down goes too, and below PG-13 one about
    undressing somebody.
  - **What may still be said of a remark** (`engine/cleartalk.py`, 2026-12-29; one answer for a black
    screen, a voice and the subtitles). A stretch taken for what is SAID in it (a remark, a mark that names
    no word, a sound-only tag under Sex) used to be silent whole. Now a clause of it is said when every word
    is known to be harmless in such a talk (`HARMLESS`, read one by one) and they mean nothing else together
    (`_DOUBLE`). The act becomes one harmless thing through the whole talk, a foot rub, or a kiss where it is
    about feet. A body, a fluid, a people or a word nobody has read is left out, with what hangs on it.
    - **Under a mark where nothing was found that it may be about, nothing is said**: innuendo is made of
      harmless words, and then the marked line is one of those that look so. Of 70 lines made up to get
      through, 16 passed the words alone. Never take this out because a stretch is quiet.
    - Under violence a sound-only tag is a noise, and the lines over it are shown.
    - Before moving a word or a rule, make up lines to break it, then read every such stretch of the films.
  - **Which word a dash stands for** comes with the row (`spoken.said`'s `words`, a row's
    "muted"); `fit` reads it and takes it away, so the word itself goes no further.
  - **EVERY SWEAR WORD HAS ONE PLAIN WORD AND ONE SILLY WORD** (user, 2026-12-30; `engine/pairs.py`, whose `_TABLE` is the place to
    swap one). Its forms are the endings of that one word, in every sentence, at every level, in a voice, a subtitle and on a word
    seen in the picture. Nothing picks another. Where the one word does not fit (`pairs.FITS`: "take a ...", the act itself, half a
    compound that is still heard, the film's "a" or "an"), a mute with the picture showing keeps the film's background alone;
    a line printed or said again as a whole has no background, so there it stands all the same (`Fitting.anyway`). On both
    films at G that is 7 of 489 muted words and 2 of 52. `test_pairs.py` holds the rule.
  - The code that puts the words in is `engine/sillyword.py`'s (`Table`, `slots`, `put`), one for both lists; `engine/plainword.py` is
    the plain one. Slurs, words of the body and everyday words have theirs in `sillyword.OTHERS` and `everyday.py`. Never a
    double meaning, never a word our list mutes at any level, and never one that SOUNDS like what it stands for: they are
    spoken ("shiitake" and "shipload" are out for that). A slur is not a joke and becomes a plain word. A word nobody
    listed with a listed root inside (`lexicon._ROOTS`) gets its clean word from the root.
  - **WHICH WORD GOES BY THE SWITCH "SILLY WORDS", HOW MILD THE LINE IS BY THE LEVEL** (2026-12-29). The switch
    is `plan.silly`, on at G where nobody moved it. `fit` and `slots` take `silly=None` (True, False,
    anything else is the level's own) and `lineword._list` is the one place that turns it into a list. G mutes
    "jerk", "butt" and "idiot" too, so where an everyday word or a slur has one of those, the plain list there says something milder
    (`plainword.MILDER`, `Table.mild`). A swear word's own pair holds at G as it stands (`test_pairs.WhatMayStandHere`).
    Silly or not, what is done to somebody is no joke: `_act` words it as G has it wherever the silly list is on.
  - **THE WORDING IS A SETTING TOO** (2026-12-29; `plan.wording` answers with the LEVEL whose mildness counts:
    G gentle, PG plain, PG-13 exact). Whatever took `tier` only to know how mild a line is (`describe`, `told`,
    `captions`, `linetime`) is handed that level. `lineword.fit` and `slots` need both and take `wording=None`, and
    `mutes=None` (`describe.words_muted`: the kinds of words this edition mutes any of, plan.setting's keys, so one row
    switched by hand counts): an edition that mutes "jerk" and "darn" at any level puts none in. **A word this edition mutes is never printed, whatever the wording**:
    `banned(word)` answers `describe.MUTED` for one (`describe.banned_by(lx, tier, mutes)`), any other truth for a
    word the list merely knows; exact wording then takes PG's line. The floors do not ask the level at all.
  - **A phrase the word list does not know** ("knocked up", "a hooker", "busting my balls", "he's
    — my wife") is worded by `lineword._EXPLICIT` and `_act` wherever it is said, from the level
    that cannot have it down. A muted word only VidAngel knows has its clean one in
    `sillyword.OTHERS`. Both learn from whole films and a list of common idioms (2026-12-29), never
    from a film kept back for the score. What must stay as it is ("Play ball!", "He banged her
    head.") is in `test_lineword.py`: a rule that reaches too far changes what somebody said.
  - **The rules are written with the straight apostrophe** and every line is given it first
    (`lineword._mark`). With a film's curly one "I'm coming!" stood on a black, silent screen at G.
  - **The same line has the same word every time.** A swear word has only one; where an everyday word has several, the line's own
    letters choose (`lineword.seed`), so a caption and a voice agree, and a take that was good stays good when another filter is
    switched. Never a counter that runs through the film.
  - "God" spoken of in earnest ("God came down from heaven", which Pulp Fiction's plot turns on)
    is "the Lord" at G and PG: neither a joke nor "gosh". Since 2026-12-29 that is the rule for every holy name, and only one
    that is called out ("Oh, ...!", alone, behind a mark) gets another word (`sillyword.in_earnest`, `_called_out`).
  - **"Stupid", "shut up", "gosh": the everyday words** (`engine/everyday.py`, 2026-12-29). G mutes some 120 of them and no list had
    a word, so 3,716 places of 3,463 films' lists were background alone; now none is. They lie below every list's own words, and
    what stands for one goes by its sentence ("mad at me", "a mad dog"). Behind them `everyday.default`: a word nobody
    listed gets one by how strong it is (`slotfit.SPELLED`, or the mark of the film's list), only where the place says what kind of
    word it is. A find of the last listening alone that is `doubtful` gets none (`muteword.cover`).
  - **A clean word never sounds like the one it stands for** (`sillyword.too_close`, 2026-12-29): the voice says it, and the
    listening afterwards must not hear the old one. Asked by spelling of every pair in every list; a new word has to pass.
  - **What stands beside a muted word is the film's own, and is heard.** So a word for a person goes only
    where the next word surely names somebody or something ("that ... lawyer", `sillyword._NOUNS`); in doubt
    it is "fella" ("What's a ... doing here?" came out as "What's a old doing here?"). And behind the film's
    "a" or "an" stands a word that fits it (`_AFTER`). `test_plainword.BesideTheWord` asks it of every word in both lists.
  - They are put in LAST, after the rules above, so none stands in for a sexual word or dresses up
    an assault's shout.
  - MEASURED on Pulp Fiction's 77 silent lines: 64 stay at PG-13, 63 at PG, 62 at G, 7 of them
    reworded; what is gone is the assault's shouts and one line said twice. Drive's silent black
    screens have nobody speaking. Run over all 2,977 lines of both films as if every screen were
    silent, no dash is left at any level.
- **What is said in each mute, with the picture showing too** (`engine/muteword.py`, the user's
  "every mute"). `cover(moments, cues, words, rate, lx, tier, quiet)` answers every muted stretch
  with the clean word alone and the whole line with it, in lineword's words, so voices.py never
  words anything itself. The word alone changes nothing but what is muted: the rest of the line is
  the film's own sound ("an ass" can't become "a caboose"). A stretch far longer than its word
  (VidAngel's six-second slots, a widened mute) is "wide": the talk round the word is silent too,
  so only its lines cover it. Where VidAngel takes the talk itself its lines are what `cleartalk.py` leaves
  of them, and the row says `"cleared"`, without which nobody says a line there. MEASURED,
  every answer read at G, PG and PG-13: Drive 49, 45 and 36 stretches, all answered; Pulp Fiction
  426, 389 and 309, all but the same two (0:25:58, where nobody can tell which word is meant, and
  1:35:46, where the subtitles have nobody speaking).
- **Placement** (`captions.layout`): two lines at most, 4% of the picture's height, between
  82.5% and 96% of it, under the gate's lower samples at 80%. `GateTests` covers the band.
- **The summary gives way to them.** They are read, not heard, so the sentence in the middle
  is asked for fewer words while they are up (`pass2.read_not_heard`, `describe.plan`'s
  `busy`). A line that is SPOKEN is heard: `voices.printed` takes it off this list before
  that call, and the sentence has its room back.
- **Never a gate.** No subtitles, no transcript or a line that cannot be drawn leaves the
  black screen as it was, with a line in the report (`captions.spoken`).
- They are part of the picture's identity (`spoken.digest` in the segment manifest,
  `captions.FORMAT` 3, `pass2.PICTURE_REV` 4; 6 since they left the black screens that keep
  their sound; 8 since they are worded for the level, 9 since every swear word in them has a
  clean one: `render_digest` does not hold them).

## An edition has the film's subtitles and chapters (engine/texttracks.py, 2026-12-29)

Until then it had neither, and nobody had decided that: a scene in another language lost its translation.
As text, on the first picture's clock, named English:
- **The track of only the foreign lines**, default and forced, so a player shows it by itself. It is the one
  marked so (`marked`: the forced flag, or forced / foreign / non-English in its name). MEASURED on the
  headers of 666 films: 66 of 70 such tracks have at most 130 lines an hour, the other four 512 and more: those
  hold every line and are full tracks (`FOREIGN_PER_HOUR`).
- **The full track**, there to be switched on: the plain one, the one for the hard of hearing only where there
  is no plain one. It comes from the scan's lines; only the foreign one is read from the film, once
  (`texts/read.json`). In a film without English sound the full track is the default and there is no other.
- **Every line in the level's words**: the word its mute's voice says (`muteword`, `lineword.fit`), so the
  sentence stays whole. The scan never read the foreign lines, so no card is about them: a listed word there
  goes by the film's switches (`plan.decide`). ONLY a card ruled "stays" lets a listed word be read; one nobody
  has ruled on says nothing. A line under a mute without a word is not shown.
- **A line of nothing but "Yeah." stays** (`spoken.said(noises=True)`): what is a noise is guessed only where its
  scene is hidden (a black screen, a scene whose sound alone is taken, a mute without a word). Until 2026-12-29
  14 of Drive's 692 lines were gone. A line in other words keeps the film's own break (`_broken_as`).
- **No line on a black screen**, sound on or off: cut at its frames, and gone where under half a second is left.
- **Chapters**: their names in the level's words, "Chapter N" for one that says what a black screen in it hides.
- `_wrong` looks at every line again before it is written and leaves out what it finds; `editioncheck` asks the
  finished file the same, and whether each track is marked as planned.
- **Never a gate**: no track, or one that cannot be read, is an edition without it and a line in the report. A
  part of `render_digest` only where there is something, so a film with none keeps the edition it has. Not in
  cut mode, where the times would be wrong.
- **With no English sound the film's own language is its sound** (`probe.pick_english_audio`), never a dub: the
  track marked original, none marked dub, no Italian one beside another language (about ninety of those films
  have an Italian default, and it is the dub in every one).
- `spoken.hush` hid the harmless half of a muted word in the rest of the line: with "fucked-up" muted, the "up"
  of the next sentence was a dash. A part counts only where the list has it (`_names`).

## What a muted word leaves behind: the fill (engine/soundfill.py)

Decided 2026-12-27: every speaker is muted while something bad is said, the gap is filled in from
the sound round it, and nothing that plays at the time of the word is ever used. A muted word used
to be a hole of pure silence in the room, the traffic or the music. Now the background from just
before and just after it carries through the gap. The word is exactly as gone as it was.

- **How his rule is kept.** ffmpeg decodes the track THROUGH the mutes to a float file, so
  the word's own samples are zeros before anything else reads them. The worker
  (`worker/lib/run_fill.py`, `fillcore.py`) is handed that file and nothing else: never the
  film, never the sound inside the gap. It fills only exact silence it finds there, from the
  sound either side with the voices taken out by a small separation model
  (`worker/lib/separator.py`, HTDemucs). ffmpeg encodes the float file; with nothing filled
  the track is byte for byte the plain one.
- **A fill is never emptier than the film beside it** (`roomtone.beside`, 2026-12-29). Where nobody
  pauses within 3 s of a mute, the fill had only what the model leaves to go by, and the model takes the
  room for voice: on the first whole film seven stretches, one of 71 s, lay 20 to 28 dB under the film.
  On such a side the least is now the film's own quietest tenth near by, a pitch at a time, always
  measured outside every mute. A side with pauses goes by them as before, for a fill over the room is
  noticed and one a little under it is not. Over `LOUDEST_DB` it is no room and the fill stays under it, but for a gap
  of up to `SHORT_S` beside something as steady as an engine (`STEADY_DB`): 10 dB under a hum, where the fill ended was
  a step the listener took for a shot. A long fill still turns from one side's level into the
  other's evenly in dB: in amplitude it was 25 dB of hiss over a quiet office before a loud scene.
- **A word that overlaps a muted scene is never filled as a word** (`soundfill.askable`), and
  the worker refuses it too: it belongs to the scene, which stays silent or is given a sound
  of its own (next section). A fill reaches at most 20 ms (`SLACK`) outside its plan, inside
  the gate's own guards.
- **The mute gate proves it, speaker by speaker** (`muteqc.check(fills=)`, `soundfill.listen`).
  A filled gap leaves the plain-silence question and is held to a stricter one: what is in
  the gap must BE its fill (what is not the fill at least 20 dB under it), and the film's own
  sound from that time (kept aside in `fill/taken.f32` for this alone, never shown to the
  worker) must be under the same -60 dB a silent mute is held to, in every speaker on its
  own. A pooled reading under-read a centre-only word under loud music by 20 dB; the LFE is
  left out of the "is it the fill" comparison only, because the encoder low-passes it.
- **Judged a second at a time, a word's mute too** (`soundfill.windows`, 2026-12-29). A marked word nobody
  found is muted for its slot, 6 to 59 s, and in one piece 0.4 s of the film's own sound put back 20 dB under
  itself passed from 6 s on; at 2 s it was refused.
- **One delay for the whole track, never one a gap** (the E-AC3 decode lags 256 samples):
  what most gaps that are SURE agree on. Searched per gap, a gap that did not hold its fill
  "found" a delay in the loud film beside it and passed nonsense.
- **Never a gate, ever a fallback.** `soundfill.track(prove=muteqc.fill_proof)` asks the
  gate's own question of the track as it is encoded, while the plain one can still be made:
  a gap whose fill cannot be proven is made softer, then goes back to silence on its own
  (`unfill`), the track encoded again each time, four rounds at most. A fill that cannot be made
  at all (a worker that will not run, speakers nobody can name) is the plain mutes and a line
  in the report (`pass2.sound_track`, `fill_line`). So the gate on the finished film is never where an
  honest fill is first found out. The picture is made BEFORE the sound in `pass2`; the proof
  is early for the track, not for the hour.
- **Do not judge the gate with white noise.** E-AC3 codes full-band white noise at about
  3 dB and low-passes the LFE; four tests failed on that and the gate was right. Real fills
  are room-coloured: MEASURED on Drive's 50 muted words (72 gaps), every one filled, every
  one passed, what is not the fill 41 dB under it at the median (27 at worst), the film's
  own sound at -120 dB median and -68 at worst, about 5 s a word on the Mac. The film's own
  word put back under the fill at -30 dB is refused in 49 of 50 (the other reads under a
  mute's own limit), at -40 dB in 40.
- **It is a switch: Settings, "Fill muted words"** (`settings.sound_fill`, on by default; the
  runner reads it as each render starts). It is part of the edition's identity
  (`pass2.filling`, `render_digest`'s `fill` key, there ONLY when filled, so no edition made
  before it is made again). Setup warns when the model or demucs is missing
  (`preflight.check_sound_fill`).
- **The model is a second folder in the repo: `worker/separator/`**, pinned by `MODEL.json`
  like the describing model, its 84 MB of weights out of git and fetched once per machine
  (`worker/lib/fetch_separator.py`). demucs 4.1.0 is MIT; the hub page of the weights names
  no licence (Adam's call, flagged).
- The fill's working files leave with the edition (`runners.render_leftovers`,
  `soundfill.leftovers`). `editioncheck.py --fill <fill.json>` holds filled words to the same
  proof while those files are still there.

## What a muted scene leaves behind: its own background (engine/soundfill.py, worker/lib/scenebed.py)

Decided 2026-12-28: of a sex scene's sound the people go and the background stays; what is worth
keeping is picked out, and everything else is thrown out and made anew. The rule for words holds in
here too: nothing that plays at the time of one is used. So a muted sex scene is no longer a stretch
of dead silence: the music, the room and the street go on, and the people are gone.

- **Which scenes** (`pass2.remade_scenes`, `dialogue.remade`): a full mute filed under
  nudity or sexual content, and a sound-only tag under Sex. Since the same evening any OTHER
  muted scene too (kind "other": a drug scene nobody speaks in), less whatever is violent in it.
  Where they overlap the sex scene has it; a scrap under a second gets room tone.
- **A sound-only tag of a scene is not a word** (`pass2.word_mutes` against `sound_off`). It
  rides in the word lane of the map, and read as a word it would be filled like one. The
  render, the mute gate and `editioncheck` all ask `word_mutes`.
- **What the worker is given.** The same one decode writes `fill/scenes.f32`: the film's own
  sound of the remade scenes and 3 s either side, THROUGH every word mute and every scene
  that stays silent. A swear word inside a sex scene is therefore zeros before the worker
  reads anything, as everywhere else.
- **What it makes** (`scenebed.py`): the voices are taken out by the separator, what is left
  is listened to by the sound-event model (CED-Base, the one that finds unscripted moans),
  whatever still sounds like a body or a voice is dropped, and the holes are filled with the
  scene's own room. It listens from four beginnings a second (`scenebed.attend`): what the model names
  hangs on where its two-second window begins, and a scene made on whole seconds and checked on the
  same ones hid whispering at 0.32 and talk at 0.29 (MEASURED on 82 s of Pulp Fiction). A piece it cannot vouch for is not handed over. It works in pieces of 8 s
  at most, so one bad piece does not cost the scene. Knocking or thumping that goes on (4 windows
  of 8) is the bed against the wall and goes with the people (`scenebed.bed_spans`). What is left over
  after a scene's last whole second is heard by nobody and goes by the last window, in a very violent
  scene too (`softscene._spans`): a scream that ran to the end of one kept its last part of a second.
- **The room is put back up** (`scenebed._room_lost`). The separator takes much of the room with the
  voices: MEASURED on two scenes of Pulp Fiction, what it left lay 12 dB under the film's own
  room, so the scene sounded switched off. What is missing comes back as steady noise in the
  colour of the film's quietest seconds there, up to 3 dB under them; where the separator left
  the room or the music alone nothing is added. Where somebody is heard in that and the leftover together,
  the emptier of the two between its sounds goes: a last "chewing" under a quiet room was heard more
  surely the less room there was, and leaving the room out for it was a hole of 6 s (2026-12-29).
- **The last of a voice goes too** (`scenebed._gated`). The separator leaves a voice's own pitch
  some 22 dB under it: a moan was a tone 25 dB over the room, and the listener has no such body, it
  said owl and pigeon. What is left at a pitch and a moment where the voice taken out was 12 dB
  louder is brought down to the room there. What still sounds like an animal with a voice
  (`CREATURES`) that the film itself is never as surely heard to have in that scene counts as
  somebody, and is replaced by the room.
- **The story's sounds come back** (`worker/lib/plotsounds.py`; decided 2026-12-28: what is heard
  behind a black screen keeps to the plot, which comes right after the censorship). Two whole
  seconds go where a body is heard, and a phone or a knock in them went too. So the film without its
  voices is asked what it has (phone, bell, knock, door, steps, car; glass and shots in a scene
  filtered for violence as well), and what is missing is put back: the film's own if nothing
  filtered is heard with it, else a made one of the same kind at the same moment, else it is named
  as lost. A made one needs the listener to be SURE (0.30): nothing is added that the film does not
  have. `soundfill.story(rec)` lists every one with its second and "own", "made", "softer" or "lost"
  (`info["story"]`; the report names the lost ones), a scene that could not be made as "everything",
  so the writing on the screen can carry it.
- **The gate holds it to two questions** (`soundfill.listen`), a second at a time and speaker
  by speaker: what is there must BE the new sound (the rest 20 dB under it), and what was
  taken out, the film less the new sound (`soundfill.removed`), must be under -60 dB. Plain
  silence is asked only of what was left silent (`soundfill.left_silent`).
- **Never a gate, ever a fallback**, like a word's fill: a piece that cannot be made or
  proven goes back to silence on its own and the track is encoded again. Without the listener
  model no scene is given a sound at all (`listener_ready`): nobody would have checked it.
- The report says "N of M muted scene(s) keep their background". The switch is the fill's own
  (`settings.sound_fill`). `FILL_REV` and the listener are in the fill's identity
  (`soundfill.identity`), so a finished file whose sound was made the old way is never reused
  as this one.
- MEASURED on Pulp Fiction's 16 kHz mono sound, seconds in which the listener hears a human
  sound over 0.10, before and after: 193 to 7 of 216, 16 to 0 of 18, 82 to 8 of 192.

## A violent scene keeps its vibe, milder (worker/lib/softscene.py, splitter.py)

Decided 2026-12-28: a very violent scene keeps its mood and loses its violence, made the same way:
what is worth keeping of the voices and the background is picked out, everything else is made anew.

- **Which scenes** (`dialogue.remade`, `pass2.remade_scenes`): every black screen for violence, whatever VidAngel
  files it under and whatever the film is rated, muted or PLAYING today (2026-12-29: until then mild violence was
  the film's own, and a shotgun filed as Non-graphic was heard at G as it is in the film). A scene under no heading
  counts when its sentence tells of a shot. Not one for drugs or medicine. The hole between two black
  screens (`edges.joined`) is one where a violent scene stands beside it.
  Each moment is in one scene only, the strictest: silent, then sex ("sex+violent" where both), then violent.
- **The splitter** (`worker/splitter/`, pinned by `MODEL.json`, 447 MB out of git,
  `fetch_splitter.py`) parts film sound into speech, music and effects: Bandit v2, code
  Apache-2.0, weights CC BY-SA 4.0. `splitter.py` is our own small copy of the network and gives
  the makers' answer to -61 dB and better.
- **Hits go, soft sounds land at the same instants.** A hit is a jump in the effects that the
  listener names violent; it is taken out and the room goes on. A muffled sound of ITS OWN KIND
  (shot, thud, boom, glass) from `worker/lib/softsounds/` (made once with Stable Audio 3 Small SFX,
  Stability AI Community Licence) lands there instead, at least 14 dB under it, from the same
  speakers: a shot that matters stays a shot, far off (the plot rule above). A gun or glass is told
  only where the listener is sure of one (`GUN_SURE` 0.35, `GLASS_SURE`), else it is a thud: Drive's
  lift, a beating with no gun in it, reads Gunshot 0.27, and so does a real shot in Pulp Fiction. What
  VidAngel's people wrote of the scene settles it (`dialogue.gun_told`, the spec's `gun`): something
  must go off in a sentence, a gun somebody is hit with, a wound, an arrow and a drug are none. Where they
  tell of one and the listener names none, it is where he half hears one (`_half_heard`, 0.06), and there the jump in the
  film's OWN sound without which that is gone (`_the_shot`): the splitter gave a shot on a television to the voices,
  and they go for that moment only where it is still heard without the rest. Half heard nowhere, it is the loudest
  jump of that stretch (2026-12-29: two of nine in Pulp Fiction, one of them so loud and long that the listener
  called it music); with no jump at all it is "lost" in the story. The listener's last window ends where the scene does (`scenebed.to_end`): a shot in the
  last half second of a black screen was heard by nobody, and played. Blows closer than `SOFT_APART_S` are one,
  so a beating is a few soft blows, not thirty. A blow taken out never comes back under another name
  (a man thrown at a wall is a knock and a door to the listener). Wordless screams go. A
  shouted line is turned down and named in the worker's answer. Then what is left of the film is
  listened to without the soft sounds, and a stretch that still sounds violent loses all its
  effects, then becomes the room alone, and only then silence. What went that way is in
  `soundfill.story` too, and the talk that went with it in the scene's `"unheard"`.
- **WHERE NO SHOT MAY BE HEARD, NOT EVEN A SOFT ONE, ANOTHER SOUND TELLS WHAT HAPPENED** (2026-12-29: what
  replaces it has to make the plot make sense). A setting, `plan.no_shots` (key `shots`, "Gunshots"; on at G where
  nobody moved it; on Trust a shot is soft and far off until each scene has an answer of its own), in the map as
  `no_shots` (`shots` there is the film's camera shots), read by `pass2.no_shots`.
  `engine/shotsound.py` reads off VidAngel's sentence what happened: somebody drops, a door, glass, a car, people
  run. READ on 4,220 lists: 27,140 entries tell of a shot or an explosion, 97 % of them of somebody who is hit. The
  names go with each row of `remade_scenes` to the worker (`instead` in the spec). There a burst (`BURST_S`) has one
  sound, at the first shot as loud as its loudest, and the rest of it is the room: several shots are not several bodies.
  Each is listened to where it lands, take by take, and one in which anything of `NEVER` is heard is not used
  (`softscene.stand_in`). What may be a shot at 0.06 is one there (`MAY_BE_HEARD`; 0.10 elsewhere), and it is listened
  to once more a second at a time (`_in_one_second`): a clatter was 0.07 in two seconds and 0.29 in one. At every
  level what is taken out right beside a muted word stays out up to it (`_ramp`'s `words`): it faded back in for 20 ms.
  Blows, cries and glass are as at every level. MEASURED on eight split scenes: 43 windows with something violent in
  them, 0 after; with soft shots 13 and 7 on the four with a gun in them. In `soundfill.story` such a shot is
  `"now": "other"`, `"as"` the sound.
  - THE SOUNDS are kinds of `worker/lib/softsounds/` (Stable Audio 3 Small SFX, like the soft shots): 28 names in
    `shotsound.SAYS`, each said as a whole short sentence and with at least two takes the listener knows for what they are
    and hears nothing violent in (but that glass breaks). The rule reads the verb (`NAMES`, five of them) and then the
    place: in the street it drops on the ground, who falls into water is a splash, a shot at birds is birds. A new name
    needs its takes; a test asks.
  - THE CHOOSER may name a better one: `pass2.shot_questions(sm)` says for each black screen what is told and which 3 to 8
    sounds may stand there (`shotsound.answers`: the rule's own first, then what the sentence names beside it, no two
    nearly the same, `ALIKE`: the model weighs one against the other), and its answers are read from the map,
    `sm["chosen"]["shots"]` = {moment id: name}. One that was not offered counts for nothing.
  - WHERE MAKING IT FAILS the shot goes all the same: with no splitter, together with all that is heard in its moment
    (`softscene.whole`); a piece the gate refuses is silence, never the film's own again (`soundfill._films_own`); and
    with nothing that can listen, a scene the list tells of a shot in is silent. Where a soft shot is allowed, a scene
    that plays keeps the film's sound then, as below.
- **A scene that plays is never left silent for this** (`"on"`): it is muted only in the worker's
  own file. Where nothing violent is heard the film's own sound comes back to the sample, and
  so does the whole scene if it cannot be made. One that did not come back sinks the filled
  track, not the scene (`soundfill.without_sound`).
- Without the splitter or the sounds (`soundfill.softener_ready`) the scenes are as they were,
  and Setup warns (`render:violent_sound`).

## Generated voices in the sound (soundfill.say)

User, 2026-12-28: where only a subtitle stood, the character now speaks. `voices.py` makes them;
`pass2.sound_track(voices=)` mixes them.

- **Every mute is covered** (user, the same day):
  a clean word in the character's voice with the film's background under it (`"kind": "word"`,
  inside the word's own mute, the picture showing or not), else the line said again, else the
  background alone. `soundfill.mute_summary` counts them (voice, background, silent) in
  `info["mutes"]` and the report names why a silent one is silent. The goal is none.
- **Room tone is the last resort** (`worker/lib/roomtone.py`, the spec's `"cover"`): steady noise in
  the colour of the quietest the film gets nearby, or further off where nearby is muted too,
  measured only outside every mute, with no wave of the film in it. It needs no model, so a missing
  or failed one costs quality and never silence (`track` asks again for room tone alone). What
  the gate refuses is made softer once (`soften`: its own colour, steady, nothing over 6 kHz)
  before it goes back to silence, and a line said in it is said over the softer sound again. A mute
  with a line in it and a quarter of a second of nothing beside the line counts as silent. In a very
  violent scene the room goes on in every speaker where a hit or a cry was taken out: the splitter
  gives it to any of its parts, or to none (`softscene._room_gone`). A track at another rate is brought to 48 kHz first.
- A line is added to the centre speaker over whatever is there, silence, a word's fill or the
  scene's new sound, and the gate holds the edition to the sum. It is said only where the film's
  own sound is off, or where the film's own line was taken out for it (`"replaces"`, a shouted
  line in a very violent scene said again calmly; every line of such a scene that is muted, since
  its new sound keeps the calm voices). Such a line and the film's own are never both heard and
  never half of each (`unfill`), and no line is ever added to a sample of the film (`_put`).
- **A whole line said again in a scene nothing is wrong with** (`"kind": "again"`, for the word muted
  in it): the stretch from the first to the last of the two is given to the worker as a span of
  kind "line" (`soundfill.line_scenes`), its voices are taken out and the room stays
  (`scenebed.lift`). If anybody is still heard talking in what is left, the film's own line plays
  with its mute covered by the background, and the new one is dropped with that reason. It is no
  scene: no count of scenes has it.
- **A STOPPED FILL GOES ON WHERE IT WAS** (decided 2026-12-28: activated again, a film goes on
  inside the step it was stopped in). `worker/lib/kept.py`: each finished word, sentence and stretch
  of a scene is a file in `fill/kept/`, NAMED BY A CHECKSUM of the sound it was made from, its
  mutes, `soundfill.identity` and the text of every module that makes the sound (`kept.CODE`: add a
  new one there, the test follows the imports). Nothing is ever compared or migrated: anything else
  has another name. The result is byte for byte what an unbroken run makes. The folder goes when the
  last listen has nothing more to say (`soundfill.forget`; until 2026-12-29 as soon as the track was done, and
  one voice said anew cost all of the film's sound again) or the track is refused, never on a cancel. Only the made sound is kept:
  the track is decoded again, and what no model is needed for (room tone) is made again.
- **The whole sentence is kept beside the dry voices** (`soundfill.keep_sentences`, for the later video
  step of docs/NEW-AUDIO.md): `sentences.f32` and `sentences.json`, voice only, the film's own words
  round a mute lifted off the background and the new word in its place. The separation is the one
  the fill makes anyway (`run_fill.Sentences`). A mute is silence in it, never the film. And a voice
  lands on its own film sample: the E-AC3 track has it 256 samples late, the same everywhere,
  and the mix adds nothing (`test_scenevoices.SentenceTests`).
- **A SPOKEN LINE IS NOT PRINTED, so it must be heard whatever else fails**: the fill switched
  off, no model, a worker that died. The track is then made once more with the lines alone
  (`track`), and `info["voices"]` and the report say if one was lost all the same.
- `best_lag` looks for where two sounds are most ALIKE, not loudest: beside a swell, a note
  agrees with itself more loudly one period off (a voice read 655 samples out, 2026-12-28).

## How a line is said again in its own voice (engine/voices.py, worker/lib/run_voice.py)

The user's rules of 2026-12-28. What would only be READ on a silent black screen is SAID by the
character, in a generated voice. Of a sex scene, what matters to the story is said again in that
character's voice, at its time, with nothing sexual in the way it is said, and only while the screen
is black. And what is said there stays with the story: that comes second, right after censorship.

- **The lines are `pass2.spoken_for`'s rows**, already worded for the level by `lineword.fit`, and
  nothing else is asked for or reworded here. `voices.utterances` makes sentences of them (one said
  over two captions is one line; two people in one caption are two) and gives each the room up to
  the next line. It runs before the picture (`pass2.voices_for`): a line that is said is not printed
  (`voices.printed`), the summary has its room back, and the reason no longer says "no sound".
- **NOTHING FROM THE TIME OF A SWEAR WORD IS USED** (user, standing). The film is decoded through
  the word mutes first, so the worker never has those samples; no sample touches one; and a kept
  take whose sample touches a word muted since is made again. The filtered scenes are the last
  place a sample is looked for (`avoid`), for the breathing.
- **NOBODY IS GIVEN A VOICE WHERE SOMEBODY YOUNG IS IN IT** (decided 2026-12-29; it comes before the plot and
  holds at every level): a scene of a body with somebody young in it, by what VidAngel's people wrote of ANY
  part of that black screen. `told.young` is the one place that says so; `pass2.young_scenes` asks it once a black
  screen, once a stretch whose sound alone goes, and of a remark. There no line is said again and no mute gets a
  clean word, captions stay, and the worker's copy of the film is SILENT there, so no model learns a voice
  from it or hears who speaks (`voices.ensure(young=)`). Where the question breaks, the answer is yes.
  A film with such a scene has another identity (`pass2.voicing`), so one made before is not the answer.
- **Who says it** (`voiceprint.py`): a print of every line of the film, grouped into voices; a line
  goes to the one it is most like over the whole film and in its own scene. All 52 lines of Pulp
  Fiction that were labelled by hand go right but one, a "No." of a third of a second.
  **A guess doesn't speak** (`voiceprint.sure`, MEASURED on 792 pieces of half a second to 1.4 s:
  with no rule 2% are given to somebody else, with it none, and 83% still are given to somebody).
  Silence where a word was cut out is nobody's voice and is left out of the print. A group that is
  in many scenes and in none of them for long is everybody's whispers and shouts, not a person.
- **Asked of the line's OWN words** (`turns.py`, 2026-12-29). A caption of two people has one time for both. Shared
  out by letters its border was more than 0.3 s off in every third one, and a "Yes. Yes." was no line at all, so its
  time counted as the other's. The first pass says where the border is; where it did not hear it, each has only what is
  surely theirs, and under 0.4 s nobody is known to speak. `voices.talk` (what voices are learned from),
  `utterances` and `longmute` all ask `turns.py`. A take is kept only while its stretch is the same (`"turn"`).
- **A sample is theirs only if it sounds as they do IN THAT SCENE** (`Cast.near`, `THEIRS`, 2026-12-29). Two people can be
  one voice in the grouping: two men of Pulp Fiction are (their means .62 alike), a sample was held against the
  two together, and 20 of the 79 lines said in a whole edition came in the other man's voice. Who speaks was right and the
  voice was wrong, so no check saw it: a take is held against its own sample too. MEASURED: the 20 samples were .25 to
  .44 like who speaks there, those taken now .57 to .94. A line made before that was asked is made again.
- **How it is said** (`f5.py`: F5-TTS, code MIT, weights CC BY-NC 4.0, so for use at home only):
  from 4 to 10 calm seconds of that person, near the line first. The text that goes with a sample is
  what whisper hears in it, never the subtitle: a word too many there is said in the line.
- **Every take is proven or not used**: whisper hears the line's words in it and no listed word
  (`voices.settle`), it is like that person's other lines, nobody shouts, sobs, breathes or groans
  in it (`STRAINED`), and it ends before the next line. Three takes a round, three rounds, the last
  from another sample. What fails keeps its caption, with the reason in the report.
- **Never a gate, and one line costs only itself**: no model, no card or a dead worker leaves the
  captions. A line that breaks the model is that line's caption (`_try`). A worker that died has
  made what it had answered, and the next render asks for the rest alone.
- **An AI session costs the line it was on** (2026-12-29). The worker saves after every round of a line, and of at
  most `AT_ONCE` takes of the sentences: what is settled, and of the rest the round that is next and the best
  take so far (`"open"` in said.json). Until then eight lines were saved together, after all their rounds,
  and sessions a minute apart stopped a film's voices for good. The prints of the film's lines (42 s on a long
  one) are kept beside it (`prints.npz`) until the step ends. Broken off after every round, the sound is byte
  for byte what one run makes: a change to the rounds has to keep that (`test_run_voice`, `test_run_words`).
- **What was made is kept** (docs/NEW-AUDIO.md): `voice/<level>/voices.f32` is the dry voice and
  `voices.json` says for each line who, when (samples and frames), from which sample and with which
  seed. A take that passed is used again sample for sample unless its words, its place, the model or
  the mutes round its sample changed (`keepable`).
- MEASURED on Pulp Fiction at PG (2026-12-29, on the Ally): of the 77 subtitles on its silent black
  screens the wording rule leaves out 14 and rewords 7. 56 of the other 63 are said, by the right
  one of two people, every one with its words heard right in the first round. 7 stay captions: four
  of two people in the basement who say too little in the film to be known, a "No." and an "Okay."
  that could be either's, and "It's...", too short to come out in anybody's voice. 7.2 s a line, with
  the prints of the film's 1,888 lines (42 s, once). In a row they are heard back word for word.
- **As loud as that person usually is** (`_Voice.loud`, the median of their lines), never as the
  sample is: one of two people in a bed was 6 dB under the other for a sample that was murmured.
- **The weights are out of git** (`worker/voice/`, pinned by `MODEL.json`, 1.4 GB):
  `worker/lib/fetch_voice.py`, run with the worker's Python where films are rendered. Setup says so where it is
  missing (`render:voices`), since a film made without it has no voice and nothing fails.

### A clean word in every mute (engine/cleanword.py, worker/lib/gapword.py)

The user's rule of 2026-12-28, after a trial in which a word in the speaker's own voice stood where the
swear word was: no mute is to be left empty, whether the picture shows or not.

- **Which word**: `muteword.cover`'s, so `lineword.py`'s at every level (at G the silly ones). **In what**:
  `cleanword.sentences` gives the worker the line the word stands in, with the lines beside it where one
  alone is too little of a voice, never across a mute nothing is said in. It is what `pass2.said_in_mutes`
  asks for, and the answers are rows of `voices.json` with `"kind": "word"`, a mute each.
- **In whose voice**: the model (`f5.Speaker.fill`) is given the sentence with the mute empty and its text,
  and says what is missing, so nobody has to know who speaks. MEASURED on Drive at G: a new word is as like
  its sentence (.31) as an equally short piece of that sentence itself is (.35), and .07 like the
  others. Of the takes that say their word the likest is kept (`_likest`); it ranks and never refuses.
- **But it must be THEIR line that is heard beside it.** A caption is one person's, two with dashes, and
  the sentence goes to the worker with a line break wherever somebody else may begin (`cleanword._turns`).
  A word is said only where some of its own line is heard: one of its words, or `OWN_S` of voice in the
  line's own time outside the mutes (a listener leaves out what is murmured). Else it would come in the
  voice of whoever answers (`WHOSE`). What a mute swallowed of the NEXT line is not said in it.
  Who breaks off and takes the last words up again ("I can't..." "I can't stop") is one person
  (`cleanword._taken_up`): 4 places in two films' 3,039 captions, all four so.
- **A mute up to `LONG_MUTE_S`** (VidAngel's slots): over `LONG_S` the word is said at the pace of talk in a
  part of it, right beside its speaker's own voice, and the rest stays quiet. With no line for it nobody
  knows where in it the word was (`TOO_LONG`), and it is left to the film's background.
- **A longer one is several lines, and they are said** (`engine/longmute.py`, 2026-12-29; `"kind": "long"`), each
  in its speaker's voice in its own time, like the lines behind a silent black screen. Until then nobody
  used `muteword.cover`'s `lines`, and a man talked into a phone for 71 seconds without a sound.
  - What the film still says of a line is not said twice: only the words inside the mute are, by what the
    first pass heard outside it, the whole run held against the line letter by letter (by one word, an "a" that
    stands twice, half a line was lost), up to a second beside its caption, less what another caption has. In
    doubt a word is rather said twice than lost. A line the film goes on with ends exactly there (`"late"`).
  - **Where the talk itself is what VidAngel takes away nothing is said**: a remark, or a mark that names no
    word (Drive's one long mute is such a one, and its line would have come back in a clean voice). Only
    a row that says `"cleared"`, whose lines were made for that, is said there.
  - **Who says a line wholly inside a mute is told by the voiceprint alone** (decided 2026-12-29;
    `longmute.listen`, the worker's `whose16`). It may listen there to a line, 0.25 s away from every listed
    word a subtitle or the first pass has, and only where each of them has its place: the mute put on it, or its
    edges in the sound. One without leaves the line alone; whisper's own time will not do. That sound is a file
    of its own, silent everywhere else, gone when the step ends; no sample, no listener and no voice
    model gets any of it (`test_run_voice` looks through all they are given). Not sure: nobody speaks.
    MEASURED on Pulp Fiction: of 59 lines 5 had half a second to be known by and 41 have with it; the print is
    sure of 14 (2 without), every one the right person. Most of the rest are shouted, unlike their speaker.
    13 of the 14 are said, the words heard right; for the last there is no time.
- **Where the print is not sure, or nothing of a line can be heard, the TALK round it tells who says it**
  (`worker/lib/whosays.py`, 2026-12-29): the people of that scene take turns, most of the turns are heard, and how one
  follows another is counted (a sentence that goes on, a dash, a question and its "Yes."). The engine hands over
  every turn of the film (`voices.everybody`). Said from a chance of `SURE` on. MEASURED on lines whose speaker is known, each held
  out and the weights learned on the other film: nothing heard, right 97 and 94 times in 100, for 1 line in 5 and 1
  in 3; heard but unsure, 96, if what is heard is most like that person too. TRIED AND LEFT OUT: the pitch of what is
  heard (a man's shout was 1.7 octaves over his own calm voice, right among a woman's), and a person's three nearest
  lines in place of their middle (covers 12 in 100 at 90 right, the middle 43).
- **A mute with nothing of its own line beside it is said from elsewhere** (`run_voice.from_elsewhere`): a line that is wholly
  muted, or beside which a swear word nobody muted is heard (`voices.ensure` asks a second time, `"elsewhere"`). It is
  a line like those behind a black screen then: a calm sample of that person, only where print or talk tell who it is.
- **A film whose own sound is in another language gets no voice** (its track's tag says so): an English word in a
  Korean sentence is nobody's. The captions stay, the mutes have the background, the report says why.
- **Captions all in capitals are said in sentences** (`voices.in_sentences`, 2026-12-29; older discs have them):
  the voice model spells capitals out, a letter at a time. What is printed stays as the film has it.
- **"Fill muted words" switched off** is plain silence in every mute: no clean word, no line of a long one
  (`pass2.mutes_are_said`). The lines behind a silent black screen are said all the same.
- **Each row also keeps** `times` (of its words, wordplace.py), `shots`, `sha256` and `who` (a voice's number,
  only where the prints are sure): docs/NEW-AUDIO.md. None of them can fail a word.
- **MEASURED 2026-12-29 on the Ally, 16 kHz sound:** Drive at G 41 of 49 words in under three minutes with
  loading; Pulp Fiction at PG 312 of 378 in 19 minutes (3 s a word; 279 before `"heard"` was handed over). Most
  of what is left is a line wholly inside its mute, so nobody can tell whose it is. A few words come out
  unlike their speaker (one of Drive's 40 is as near to strangers): likeness ranks, and refuses nothing yet.
- **Nothing from a mute reaches a model** (user, standing): the worker blanks every mute to the sample
  itself (`run_voice._Film`), since ffmpeg switches one on in steps of 5 ms.
- **A mute is longer than its word** and takes a bit of its neighbours. `gapword.parts` lays what is
  still heard beside the line, and what is in neither side of the mute is said in it with the clean word.
- **Which side of the mute a word of the line is on is told by its LETTERS** (`worker/lib/byletters.py`,
  2026-12-29), as the word aligner scores them, and by no listener: whisper has a language model, writes down
  what should be there, and makes "Thank you." of a third of a second. A question word that nobody says stood in
  the first pass a second too early, and came out of a mute in place of the subtitle's; one mute in ten was asked
  for with a word already said beside it. MEASURED beside mutes of our own on 357 lines of Drive and Pulp Fiction whose
  words are known: of the words that are all there the letters find 99 in 100 and whisper 88, of those that are
  mostly there 93 and 70, and of those that are not they claim 6 and whisper 9; the two together are worse than
  the letters alone. A WORD THE MUTE CUT IN HALF, where the voice does not finish it either (its letters in the finished
  sentence, `_still_cut`), is said whole: the sentence is made once more with the film's half silent too, up to `OVER_S`,
  where the word begins right at the edge and ends within that, and the take whose least sure word is surer is kept
  (`_whole_words`; of 21 places the whole word was clearer in 5 and less clear in 3). So a word mute can be LONGER
  IN THE SOUND THAN IN THE MAP, and only where that word is really said: `voices.widened` before the track is made,
  `voices.made_with` after it, by the fill record, and render, mute gate, last listen and `editioncheck` go by that. A
  word that cannot be proven gives the film its half back (`pass2.as_long_as_their_words`); no mute grows up to
  another; the map, the picture and what an edition is known by do not change. `A_LETTER` is what speaks for a
  word before any sound does, set so that a word cut in half falls to either side. Between two words that are
  found the LINE says what is said; what the subtitle leaves out is whisper's, if its letters are there (`_found`).
  Without the aligner's weights all is as before, by ear: `"heard"`, what the first pass heard outside the mutes.
  Beside a mute the LINE is believed and not the listener, who makes up the other half of a cut word
  ("Granted" for "grand"); the model, told a wrong word or not told a missing one, says that. But nobody
  says more than `RUSHED` letters a second: what does not fit is beside the mute, unheard (`gapword.around`).
  An "Oh," or "Hey," that the worker AND the first pass hear right beside the mute is the film's, though the
  subtitle has none (`gapword.calls`): without it a take that was right had a word too many.
- **Proven like a line**: whisper hears the whole sentence with the word in its place, and in the mute there
  must be exactly what was to be said. And by letters: every word said in the mute, in the finished sentence. Under
  `CLEAR` it is refused (one in ten of the actors' own words is that hard to read), under `WELL` other seeds are
  tried and the surest take is kept. A word of up to three letters beside the clean one may go down to `SMALL`, if
  whisper wrote down all of it as asked: 98 in 100 of the actors' own are above that and 92 above `CLEAR`, but so is
  every second wrong word, so never by letters alone and never a word that turns what is meant (`TURNS_IT`).
  `info["letters"]` has them; a kept word without them, or without `"whole"`, is made again, once. Refused for a word beside it, the mute is heard ALONE and has to be
  right by itself (`gapword.alone`): subtitles leave out what the film says next to it. Exactly the next
  person's word at the mute's edge is the film's (`Own.others`); any other word there refuses the take.
- **What counts as the same word** is `spelling.py`, for lines and words: a name spelled another way and what
  nobody can tell apart by ear ("to", "too"). NEVER one vowel: "what" was taken for "that", and "where"
  is one vowel from a word that is muted. An "uh", "um" or "ah" that was to be said may be missing in what whisper
  wrote (it wrote 32 of 96 that were there), never "uh-huh" or "uh-oh": the first real film lost three lines to it.
- **Listening is what it costs** (whisper is half of the time), so one take is made and heard before two
  more, then three of the word with only as much beside it as there is time to say, and two of the word
  alone at the very last. Whisper takes the
  first graphics card it finds, on the Ally the small one in the processor: 24 lines took 28 s there and
  6.7 s on the NVIDIA card, so the worker looks that one up by name (`run_voice.card_number`).
- **A take the last listen refuses** (`voices.ensure(refused=...)`, by its `sha256`, for lines and words): it
  is never kept, and its line is made with other seeds, since a seed makes one take (`run_voice._seeds`).
  With `drop` the line is left out. Every other take stays to the sample, and what could not be said for
  the same question is not tried again (`voices.standing`): a round costs the refused voices only. A refusal
  that stands keeps what was heard and who speaks. **After a change to how words are said, heard or judged, bump
  `SETTLED`**: every refusal is then asked again, once, and good takes stay (`VOICE_REV` would make those
  anew too). Until 2026-12-29 three of Drive's words, refused by a rule mended since, stood for good.
- **Nothing is learned from a swear word nobody muted either** (2026-12-29): the worker tells what it heard in
  the sound each voice came from (`"learned"`), and `voices.settle` refuses the take where the level mutes a word
  of it. MEASURED on Pulp Fiction at PG: 6 of 312 words. What stops at a mute stops in mid-sentence, though, and
  whisper ends it with the word that is muted there: one word of the film whose edges are measured and which
  that mute holds explains ONE (`voices.hidden`, the last listen's rule, piece by piece). Another word, or one
  with whisper's own time only, explains nothing.
- **"A word this edition mutes" is asked of the plan, never of the level's table** (2026-12-29, `voices._mutes`): a
  word switched by hand counts before the level, as for the map's own cards. A refusal for such a word stands
  only while this edition still mutes it. The key of the voices holds what was moved off its level
  (`silly`, `wording`, `mutes`, the words): a flipped switch never reuses the other words' voices.
- A mute no word can be made for keeps the film's background (soundfill), with the reason in the report:
  nobody heard near it, too short, or no take that says it.

## Reading subtitles stored as pictures (worker/lib/run_ocr.py)

Blu-ray subtitles are pictures (PGS). `engine/pgs.py` writes each one as a PNG and the worker
reads them: the words feed the cross-check that finds a listed word the transcript missed, and
they are the film's own captions on a black screen.

- **Two readers, one a platform** (`run_ocr.pick`, `subtitles.reader_name`): Apple's Vision on
  the Mac, Tesseract's own library on Linux, loaded with `ctypes` from where the system keeps
  it. Nothing is installed for it on the Ally (Bazzite ships libtesseract 5.5 and its English
  data) and nothing is vendored. Live-caught 2026-12-27: the worker imported Vision on its
  first line, so on the Ally, the backend, it died at once and every film was scanned with
  "0 subtitle line(s)". The setup check called that an accepted loss.
- **MEASURED that day on Drive (2011), 1,348 bitmaps read both ways:** Tesseract took 15 s
  (Vision 63 s); 1,329 cues came back with the same words; of the 19 that differ, Vision is
  the wrong one in 12 (a dropped "I", "Hi." read as "H"), Tesseract in 6 (an "l" for a
  capital I: "ls he a bad guy?") and both in one; both found the same 92 listed words in the
  same cues. Tesseract's one habit, an italic "I" read as "|", is undone
  in `run_ocr.tidy`. It has no corrector, so the lexicon's custom words are Vision's only.
- **A bitmap is prepared first** (`TesseractReader.prepare`): `pgs` writes mid-grey text with a
  paler outline, cropped to the ink; Tesseract is given full contrast and a white border.
- **A reader that failed has not finished the step** (`subtitles.was_read`): its empty result
  is never recorded as done or reused, and the step's line says "the subtitles could not be
  read (...)" where it used to say "0 subtitle line(s)", exactly like a film with none. The
  reader is named in the step's parameters when it is not Vision, which is also what throws
  away the Ally's scans from before it had one. The same for a track that could not be copied out of
  the film (`subtitles.NOT_COPIED`): the next Start reads it again.
- **A line with no end, or one before its beginning, is up for 3 s** (`subtitles.NO_END_CS`); without
  one its words were muted nowhere. A word two tracks show at different times is muted in both.
- The setup check starts the reader for real on Linux (`preflight.check_subtitle_reader`, a
  warning: the film is still filtered from its transcript and VidAngel's map).

## Every long step says how far it is

Live-caught 2026-12-27 on the Ally: Transcribe ran a quarter of an hour (the speech model runs
on the handheld's own graphics chip then; two minutes on the Mac) with the page reading
"Transcribe" and nothing else. whisper.cpp is run with `-pp` and `procs.run_capture(on_line=)`
hands a child's stderr over a line at a time while it runs, still returning the whole of it.
A new long step gets a readout the same way.

**The time left is told by the work left and by what THIS run has done** (`eta.early`, `eta.from_work`,
2026-12-29). A step that goes on where it was stopped counted the old work as just done, and said 9 s of a
download that had 190 s to go. And a render's pieces are not alike: MEASURED on 533 pieces of eleven renders on
the Ally, 1,307 pictures a second copied and 22 encoded, so a copied one counts as a sixtieth (`pass2.piece_work`).
Told by the number of pieces the time was 43% of the truth at the median and 14% at worst; by the work, 97% and
30%. An AI session's wait is taken off (`procs.held_seconds`), and until a run has made a piece nothing is said.

## How a film is listened to (asr.transcribe, rebuilt 2026-12-28)

Decided 2026-12-28: as much speech as possible is recognised, since only what is heard can be replaced.
- **The film is heard in cuts of 14 to 28 s, split at its quietest points** (`asr.cut_spans`),
  each a listen of its own and each made equally loud first (`cut_wav(even=True)`). Heard in one
  run, whisper carried its place over from one half minute to the next: it lost it in music and
  then looped one line for minutes, or wrote nothing. MEASURED, first listen, share of the
  subtitles' own words heard: Drive 66% -> 91%, Pulp Fiction 79% -> 90%; lines with nothing
  heard near them 318 -> 18 and 303 -> 49; looped sound 3,025 s -> 138 s and 3,529 -> 1,340 s.
- **What is finished is kept** (`<out>.cuts/`, one answer a cut, `cuts.json` says whose they
  are): an AI session or a stopped engine costs the cut being heard, not the film. The folder
  goes once `transcript.json` is whole. A cut with no answer fails the step, loudly.
- **A nearly silent cut is not asked about**, and whisper.cpp ABORTS (exit 134) on a line under
  about 0.15 s when word marks are on. A cut that ends it so is heard once more, alone, without
  marks. Never drop that: one such cut otherwise costs the whole film.
- **The listening stops 10 s after the picture does** (`pass1.SOUND_PAST_PICTURE_S`): Pulp
  Fiction's sound file runs 932 s past its last frame.
- `asr.CUT_REV` is part of the step's identity. A film heard the old way is heard again at its
  next Start; bump it when the way of cutting changes.

**When a word is said** (`asr.words_from_tokens`): whisper's mark (`t_dtw`) sits near a word's END,
about 0.1 s before the sound stops. A word therefore ends at the mark of its last letter plus a
tail (0.6 s, never into the next word), and starts at the word before it but at most 1.2 s back.
- Until 2026-12-28 it started at the word before it however long ago that was, and a word over
  2.5 s was then cut to its FIRST 2.5 s: after a pause the mute was over before the word came.
  Over-long words sit in the last 2.5 s of their old span 674 times against 41 in the first
  (Pulp Fiction, by the subtitle's line). `mute_span_cs` and `transcript.word_marks` keep the END.
- Four or more words with their marks on the same instant (`stacked_runs`) mean whisper lost its
  place there, mostly a line it made up over music. They are heard again like a loop, and take
  whisper's rougher offsets meanwhile.
- Over a quiet stretch whisper writes the credit of a caption company (two of the first three films).
  `asr.without_credits` takes those out: a film without subtitles would show them on a black screen.
- A repair replaces words only INSIDE the bad stretch, never the real ones it needed for context.
- A second listen for a marked word (`vidalign.rehear`) hears 4 s either side of the slot and
  counts only a word that starts inside it. MEASURED on Pulp Fiction's 71 unfound tags: the slot
  alone 13, with 4 s and the loudness evened 17, the voice alone 16 (3 of them new), 10 s 13.
  A film heard in cuts has most of them already: the second listen then adds 2.

**Where exactly a listed word lies is measured in the sound** (`engine/wordplace.py`, 2026-12-29):
`worker/lib/run_align.py` is told what whisper heard round each listed word and finds the edges of
every word in it (wav2vec2-base-960h, Apache 2.0, 378 MB, fetched by `worker/lib/fetch_aligner.py`,
held in `worker/aligner/MODEL.json`; 10 to 30 s a film). Such a word carries `placed` and its mute is its
edges plus 0.20 s before and 0.25 s after (`asr.PLACED_BEFORE_CS`, `PLACED_AFTER_CS`), at most 0.06 s of a
word left out where the sound alone can say. It is believed only where it is sure and whisper's own mark
agrees; every other word keeps whisper's time, and with no weights on a machine all of them do.
- MEASURED on whole films, shipped edition -> now, word mutes: Pulp Fiction (PG) 561 -> 422 s, Drive
  (G) 64 -> 53 s; whole stretches 438 -> 376 s and 8 -> 8 s. 349 of Pulp Fiction's 504 listed words are
  placed, 38 of Drive's 55.
- The words beside a listed one get `exact_cs`, their measured edges, for whoever puts a clean word
  in between; their own `start_cs` and `end_cs` stay whisper's. `wordplace.times` measures every
  word and letter of a finished take.
- After half a second without a word, a word begins where its sound does (`sound_begins`): the aligner can
  miss the front of a first word (Pulp Fiction 1:28:03, 0.26 s of it audible). It moves 6 of that film's
  349, by 0.9 s in all, and none of Drive's.
- It never FINDS words: told to look for one nobody heard, it found 41% at 1% false.
- **To check a film, listen to its MUTED sound from start to end** and look at every listed word
  heard. Whisper guesses a muted word from its sentence ("shut the ... up"), so one heard inside a
  mute is a leak only if the word's own place in the ORIGINAL lies outside it. Done so on
  2026-12-29: words left audible, shipped edition -> now: Pulp Fiction 22 -> 0, Drive 2 -> 0.

**A word the list does not know is never muted, never listened for again, and the tag VidAngel has
for it silences its whole slot** (`lexicon.DEFAULT_ENTRIES`, extended 2026-12-28: 74 spellings, found
by asking the list about words instead of waiting for a film to say them). Pulp Fiction had three
the old list let through: "Motherfuck!", "Negro" (VidAngel marks it with leaf 97) and "wanker". Left
out on purpose: "tit" (a bird, "tit for tat"), "wop" ("doo-wop" reads as it) and every other word with
an innocent use ("homo sapiens", "the boob tube", a tosser of pancakes): `slotfit.ONLY_WHERE_WRITTEN` and
`ONLY_WHERE_MARKED` mute those only where a tag means them. 49 more spellings came on 2026-12-29, words neither
film says; the rarer of them (`lexicon._SELDOM`) are never what a word with stars is read as while
anything else fits ("b****"). A word added there
needs its place in `pairs.py` (a form of a root there, or a pair of its own): `test_pairs.py` asks for
every one. Look too at what the tags' starred words are read as then: with "pissy" on the list
"p*ssy" was two words.
**"God damn" is one word** (`lexicon.god_damn`, in the transcript and in the subtitles): whisper writes it
apart 8 times in Pulp Fiction, and apart PG-13 muted nothing of it and PG the "God" alone.
**No list has every word built on one**, so six roots that no ordinary English word has inside it
match anywhere ("dumbfuck", "shitstorm"; `lexicon._ROOTS`, held against the Mac's dictionary by
`test_lexicon.py`). Such a form gets its clean word from the root (`sillyword.Table.roots`). Found the same
day: "dickless" (Pulp Fiction) and "half-assed" (Drive) were on no list, so VidAngel's tag on each
silenced its whole slot, 7.5 and 8 s for one word. And a word that breaks off ("You motherf--") is the
one it began, where it can be no other (`lexicon._BEGINNINGS`; "mother--" and "bull--" are ordinary): Pulp
Fiction's "fu--", heard as "f-", had cost its slot too.
**A VidAngel tag that names no word still names its family** ("Racial & Bigoted Slurs", "Sexual
Reference": 33 of Pulp Fiction's 589), and only a word of that family answers for it
(`slotfit.FAMILIES`): "damned" once stood in for a slur nobody had found, and "retard" for "oral
pleasure", which stayed audible. In such a tag's slot, and nowhere else, `slotfit.ONLY_WHERE_MARKED`
says which innocent words are the marked one ("slope", "spook", "penis", "jerk off"); "Jew" is left
out on purpose, a plain word the slur may stand beside. One word answers for one tag, every further
one in the slot is muted too, and **a slot with one tag left unfound stays silent whole**
(`vidalign.named`). An unnamed tag over a stretch (0:26:52, twelve seconds of talk) is never found by
a word in it. Pulp Fiction: 52 whole stretches became 46. A caption hides one or more of a muted
word: whisper wrote "slope's" where the subtitle says "slopes" (`spoken.hush`).

**What a tag's `description` says decides first** (2026-12-29, `slotfit.meaning`; the above is for a tag
without one). Under a word heading VidAngel's people write THE WORD, with stars for some letters
("sh*t", "j*w", "sl*p*") or plain ("Jew", "eggplant"), or a sentence about A REMARK ("Somebody talks
about sex."); read on eight films, 2,184 tags. Four rules came of it:
- **Only the word that was written answers.** "m*ng*l**d" is no longer found by a "retard" beside it,
  and "Jew", "yellow" or "boy", which no list can hold, are found where they stand. One that is only
  in the subtitles ("greasy yellow hands", heard as "greasy other hands") is muted between its
  neighbours (`vidalign._read`).
- **Stars stand for no ordinary word:** "d*ck" fits "duck", "sh*t" fits "shut", and the real one would
  stay audible. A starred word is one our lists know (`ONLY_WHERE_MARKED`, `ONLY_WHERE_WRITTEN`, and
  since 2026-12-29 every word of `slotfit.SPELLED` with its endings) or it counts as not found. Small
  words may stand beside a known one ("scr*w th*s"), and one of stars only is a word left out.
  MEASURED on 5,622 lists: marks that no listen could ever answer 2,172 -> 422 of 233,542, each a
  silent slot. Under the heading of the slurs no milder word answers (`_known_only_there`). A new one
  goes into `SPELLED` with its strength, and black-screen text should have a clean word for it.
- **A mark that is only written in the picture** (`seen` without `said`, vidangel.extract_tags) is no
  word tag at all (`slotfit.word_tags`): nothing is pinned to it, listened for or muted.
- **A remark is its whole sentence** (`engine/remark.py`), never one word in it, and takes no word from
  the tag that names it (Drive 0:31:33 lost eight seconds to that). The six-second slot is drawn in
  only to a line that can be SEEN to be sexual, by a listed word or by a few ways of naming an act that
  mean nothing else (`remark._ACT`: a line taken wrongly leaves the marked one audible); an innuendo, or a remark about anything else, keeps
  its slot, and so does each end of a longer tag without such a line. Where two people make
  comments, one such line is not enough: the other's may be of ordinary words. The mute carries
  `vidangel.remark` and `vidangel.lines`.
- "G*d" beside "d*mn" where only "damn" was heard is "goddamn": muted from half a second before.
- **A word no list has is weighed too** (`slotfit.SPELLED`, `slotfit.spelled`): "scr*w", "bl**dy", "b*lls",
  "shut up" are G's, "p*n*s" and "l*rd" are PG's as well, a slur is every level's. Only a description that
  is all known words is weighed; with one nobody knows it is muted at every level, as before. MEASURED on
  the lists of 5,455 films and episodes: 16,329 of the 18,631 such marks have a level now. Nothing is
  looked for in a film because it stands in that table.

MEASURED, whole stretches muted because a tag had no word, PG: Pulp Fiction 46 -> 36 (394 -> 280 s),
Drive 1 -> 0. What is audible again, 59 s and 8 s, was read line by line: nothing marked is in it.

**The finished sound is heard once more before it is sent** (`engine/lastlisten.py`, 2026-12-29). `muteqc`
asks whether the mutes are silent; this asks whether a listed word still stands BESIDE one, or in a made
voice. `hear` runs the same recogniser over the finished track, cut at other places than the first time
(`asr.cut_spans(apart=)`, 3 s off every first cut), and `judge` answers with cards for the map
(`decision_source` "last listen") and with the made lines to say again. `verdict`: clean, again, or stop with
the word's time, for a place that still says its word after two tries. A word first heard in a later round
is muted like any other and its place heard once more, at most `LAST_ROUND` rounds (until 2026-12-29 any
word in the third stopped the film). Only the changed places are heard again. What lies under a line whisper looped over is heard again by itself, as in the first pass.
- Any such word is muted, sound or unsure alike. The one thing that is not a word: whisper writes the
  swear word that would go into a silence. MEASURED on 58 listed words it wrote over both films' muted
  sound: every one that was really audible had 0.09 s or more of the film's own exact word (`placed`)
  outside the mutes, every one it only thought of had none. So one silent word of the film explains ONE
  word heard, if it is the same word or the mute covers it; the aligner, sure of a third of the real ones
  and of no other, speaks first.
- **A find nobody else has is heard in short cuts before a round starts for it** (`imagined`, 2026-12-29):
  `last_listen.lone`, neither the first pass nor the caption has a listed word there. One of the twelve
  `SHORT_CUTS` that has any is enough, and so is a hearing that did not work; none at all, and the word was
  imagined. MEASURED: 27 real words the first pass had missed are in 2 to 12 of the twelve, all kept; of five
  written into noises three go. The other two stay, among them the "God." in a door's alarm that cost Drive a
  round of eight minutes: one cut of twelve writes it too. Asking for two would drop that one and leave a real
  word (Drive 0:54:55, 2 of 12) no room at all.
- `last_listen.doubtful` on a card: the first pass and the caption both have another word there ("yet",
  heard as "shit"). The mute is right, a clean word in it is not: background only.
- It found a word every other check had passed: the "Goddamn it" of Pulp Fiction's 1:55:42, written down as
  "I said" by the first pass and muted half a second early, by its subtitle. Harmless mutes it adds: 1 on
  Drive at G (1 s; it was 6 before loops were listened to again) and 3 on Pulp Fiction at PG (2 s).

**A word nobody marked is kept a film** (`engine/unmarked.py`, 2026-12-29): no list has it, no subtitle, and not
every hearing. `~/.expurgate/unmarked/<fingerprint>.json` holds the word, its two edges and who heard it; every
Start puts it into the transcript as a word measured in the sound, so level, clean word and last listen treat
it like any other. A place somebody hears in a finished edition goes in there too (`python3 unmarked.py`). One
word an entry, and a listed one. A file that cannot be read stops the film: as an empty one it would leave the
word in. Never in the repository.

**Whisper writes some swear words with stars** ("Oh, f***.", MEASURED 2026-12-29 on short stretches
of Drive), and nothing after it knows that word. `lexicon.unstarred` reads it as the word it stands
for, in `asr.words_from_tokens`, so everything downstream gets "fuck".

**Which subtitles a film has, over all 806 films** (headers read 2026-12-29): 30 have their English ones
only as DVD pictures (VobSub), which nothing could read until then (`engine/vobsub.py` makes them the
same pictures `pgs.py` does, for the same reader); 11 more had a track that was passed over, because
nobody wrote its language down (kept when its words are English, `subtitles.in_english`; of several,
a quarter of an hour of all of them in one pass tells which: A Star Is Born has 25) or because it
carries the "forced" mark though every line is in it. 49 have none in the file. A sound track
called "Audio Description" is never the film's sound (`probe.pick_english_audio`; The Red Turtle).

**What is read as a prayer is HEARD in the film** (`lexicon.reverent_use`): "God bless you" keeps its
God, unless VidAngel has a tag on it. The rule was a word like "hand", "love" or "will" within two
words, written for a reviewer who looked at the card, and nobody does now. So "with a goddamn hand
cannon" was a prayer (Pulp Fiction 1:53:46; only VidAngel's own tag muted it), and "God, I love this
song" and "Holy Christ!" too. Since 2026-12-28 everyday words count only in a prayer's own order
("the hand of God", "God loves you"), stops and commas are read (`subtitles._said` keeps them for a
line that was only read), "goddamn" never is one, and doubt means muted.
**So is a man called Dick** (`lexicon.name_use`, 2026-12-29), unless VidAngel has a tag on it: a film about one
went silent at every mention. Only with the capital of a name in mid-sentence or another name behind it, and
never after "a", "you" or any word nobody puts before a name.

**A listed word that is read and never heard is muted wherever it can be** (`subtitles.reach`,
the row's `within`). Until 2026-12-28 it got half a second at a GUESS, and Pulp Fiction had 44.
- From the heard word before it to the one after it, else its whole line and 0.5 s either side
  (98 to 99 of 100 heard listed words lie inside that). Not where the transcript has a hole:
  whisper mostly wrote something ELSE there ("Shut up" for "Clean this shit up").
- One line in a hundred comes up later than that, so its range begins up to 1.2 s before it, as far as
  nobody else is heard there (`subtitles._begins`, 2026-12-29): twice on Pulp Fiction the first 0.16 and
  0.34 s of the word were audible. It costs 4 s on that film, and nobody's words.
- Every such line is listened to again first (`REFINE_MAX`, 60 until then: the last nine of
  Pulp Fiction's were never tried). Found there, it is a word's mute like any other.
- **Then in short cuts** (`subtitles.SHORT_CUTS`, `asr.hear_cuts`, 2026-12-29), 1 to 2 s round the line and
  no line told: in a cut of 14 to 28 s whisper passes over a word it hears in one of a few seconds. Two
  of three must agree on whisper's MARK (a START takes in the pause before it), where the same word was
  not heard already: inside the range, else while the line is shown, since the range ends at the
  transcript's next word and that can be misheard ("Goddamn it. I said" heard as "I said", 1:55:42).
  MEASURED on two films: of 18 words the told line had placed, 17 at the same place; of 26 nobody could
  place, 8. A minute for Pulp Fiction's 24 lines.
- "Goddamn" heard as "God damn" IS heard (`subtitles._joined`), and the other way round.
- Left like that after all this: 20 words on Pulp Fiction (39 s) and 2 on Drive (5 s).
- Told the line, whisper writes its word whether it hears it or not. One shorter than `WORD_LEAST_CS`
  is no measurement: 0.06 s long at Pulp Fiction 1:56:08, and the mute stood on the word behind it.

## A stretch of sound heard once is not heard again (asr.WindowMemory)

Decided 2026-12-27: a film should take less processing. MEASURED 2026-12-28 on the Ally: every Start of a film that was already scanned (a second level of the same film, a retry
after a refused render) heard the same looped stretches (15 on Drive), the same subtitle
lines and the same unheard marked words again, 4 to 14 minutes a time on the handheld's
graphics chip, and got the answer it had. The transcript and the subtitle read were already
kept; these three second listens were not.
- What whisper said of a stretch is kept in the scan folder (`subs/windows.json`) under the
  stretch, the prompt and the context flag, in a file that belongs to one WAV, one model and
  one whisper binary (name, size, time): any of them changes and it starts from nothing.
- It is kept RAW, as whisper wrote it. The loop filter and the word timing run on it afresh
  every time, so a change to either needs no new listen. A failed or cancelled listen is
  never kept. `asr.WINDOW_REV` is bumped when the command that asks changes.
- `pass1` makes ONE listener for the film (`asr.remembering`) and hands it to the loop
  repair, the subtitle refinement and the second listen for marked words. A new place that
  hears a stretch again takes that listener, never `asr.transcribe_window` bare.
- MEASURED with the real model on the Mac: three stretches 3.4 s the first run, 0.00 s the
  second, the same words and times.

## The graphics card is shared, and an AI session comes first (engine/card.py)

User-dictated 2026-12-26: while an AI session is on, everything here pauses by itself until it is over.
`runners.AiSessionPause` watches for one and freezes the engine's
children (SIGSTOP). Found 2026-12-28, before it had cost him a chat: a stopped child still
HOLDS what it held. The describing model keeps about 9 GB of the Ally's 16 and the local AI
needs about 12, and the pause only listened on 11435, which answers once the AI's model is
LOADED. So the describing step would have sat there, stopped, keeping out the session it was
waiting for.
- **A session is known when it is on its way**: a process in its unit's cgroup
  (`card.session_in_use`, the same reading Visionary's worker makes), which is there while it
  loads and while it queues for the lock. The port is still asked too.
- **A child on the card is ENDED by the pause, not stopped** (`procs.watchdog(card=True)`,
  `procs.GAVE_WAY`): the describing worker and the fill's. A new worker that uses the card is
  started the same way.
- **So is whatever holds much of the machine's own memory** (`procs.KEEP_MIB`, 2026-12-29). The AI's start
  asks for 9.5 GB of the handheld's 15 and was refused twice for 1.4 and 1.7 GB held by steps that stood still.
  The pause stops every child first, then ends the heaviest until the rest hold 200 MiB together: small
  ones count as a sum, and a pair on one pipe (decoder and x265) goes together. One that does not answer within
  a second is killed (`AT_ONCE_SECONDS`). Each is asked again once the
  session is over and loses the one piece it was on: a stretch of the picture, a check, a reading.
  `procs.run_capture` asks again by itself, so a command given to it must be one that can be run twice; a worker
  started by hand says `watchdog(again=True)` and its caller looks at `procs.gave_way`. One nobody asks again
  is only stopped. The gates that read pictures (`maskqc`, `edgeqc`) and the readers of the raw picture
  stream started their own children and no session had ever stopped those: every child goes through `procs`.
- **What the engine holds ITSELF nothing can end**, so it stays small (MEASURED 2026-12-29 in the first whole
  run). All the black pictures of a stretch were made before it began, one a line of writing: 832 MB in a
  minute of 4K, 218 now that each is made at its turn (`framepipe.switch` takes what makes one). A new step
  reads a film's sound or pictures a piece at a time, or in a child.
- **whisper is ended too, and run again after the session** (`asr._listen`,
  `procs.run_capture(card=True)`; promised to the Ally's chat 2026-12-28). On the
  handheld's own chip it sits in the same 15 GB the chat's model answers from:
  frozen it still held 1.9 GB and the chat stopped mid-answer. whisper.cpp writes its answer
  once, at the end, so an ended listen starts over. It asks `card.take` for the wait alone and
  gives the lock straight back.
- **whisper listens on the NVIDIA card where it can** (`engine/whispercard.py`, 2026-12-29). Homebrew's
  whisper saw only the handheld's own chip: it brings copies of the system's libraries, and NVIDIA's
  driver will not start among those. Started by the system's own loader without them, the same program finds
  the card. MEASURED on 60 cuts of Drive: 19 to 35 times as fast as the film plays against 11, 868 against
  869 of 1,009 subtitle words heard, the same word at the same instant to 0.02 s, 3.3 GB. One at a time:
  the same work shared by two took longer (43 s for 37), by three longer still. The card is held while it
  listens and never waited for: no card, somebody else on it or a run that failed there, and it is the
  handheld's chip as before.
- **The card is taken before it is used** (`card.take`): the Ally's shared background lock
  (`~/.local/state/ally-bg.lock`; the AI's start waits on it for 30 s, Visionary's worker and
  the karaoke worker hold it for each piece of work) and enough free memory for the model
  (`describe.card_need`, read off its manifest). A session is waited out with no limit, any
  other program for an hour (ten minutes for the fill, which then runs on the processor). The
  lock is never held while waiting for room. No lock file, no such unit, no `nvidia-smi`
  (every Mac): the card is simply taken.
- **Whoever waits says so** (`card.WANTED_PATH`, `~/.local/state/ally-bg.wanted`, 2026-12-29): our name, again
  every 45 s, gone when the wait is over. The local AI keeps the card ten minutes after its last
  answer, and one where somebody is named; a mark over 180 s old says nothing. A film that stands still says it
  too, whatever step it is in (`runners.AiSessionPause`); an engine with no film in hand does not.
- MEASURED with a real session on the Ally, 2026-12-29: whisper was gone the moment the AI's process was
  there and heard on 2 s after it left; the describing model let go of 9 GB in the same second, went
  on at 73 of 140 and asked nothing twice.
- **The describing worker writes every answer as it gets it**, and the engine keeps what is
  there however the worker ended: a session, a card that filled up, Deactivate ("it should
  continue where it left off"). Until then one failure lost every answer of the film.
- **The processor is a fallback only with the memory for it** (`run_describe.enough_memory`):
  full floats are twice the file, 18 GB for this model, and the Ally has 14.
- A test never asks for the real card: `EnsureTests` and `RealFfmpeg` stand in for
  `card.take`, and the deploy runs the suites there with the card hidden. On the Ally a test
  that asked would wait for whoever has it. Nor does it ask whether a session is on
  (`test_runners.nobody_on_the_machine`): the first deploy of this was refused by five runner
  tests that had paused themselves for a real one.

## Checking an edition: the debug reel (engine/debugreel.py)

Not a feature and not called by the page (decided 2026-12-27: it is only for testing). `/usr/bin/python3 engine/debugreel.py --map <map> --edition <edition.mkv>
--out <reel.mkv>` cuts a FINISHED edition down to every black screen, whole, plus three muted
words of each kind (heard, on VidAngel's list, found on a second listen, read in the
subtitles, muted as a stretch), each with film either side, at 1080p HDR10. Each clip
is a chapter and carries a subtitle label saying what it is and where it sits in the film.
**One reel a level, G, PG and PG-13, with more film round what is black** (user, 2026-12-29): 30 s before a
black screen and 20 s after, beginning at a shot, never inside a line (`--scan`). `--films <json>` puts
several films in one, or only some scenes of one (`only`, `words`): the same rate, level and kind of
picture, another shape fitted and never stretched. Given the render's `fill.json` and `voices.json`
(link the first before the upload, it leaves with the edition) a label says what the sound of a place IS
now: a made voice and its word, the background, milder, silent and why. `<reel>.times.txt` lists
every moment by the reel's own clock. On the Ally `--encoder hevc_nvenc` makes it on the graphics card (the card's
turn first, like everything there); an edition is never made that way.
**Every clip opens with a card on the picture** saying it is a reel, how much unchanged film
was left out and what the clip shows (user, 2026-12-27: the first reel seemed to skip
things; the edition had every frame, the reel jumped unannounced). Chapter and label
times are MEASURED in the joined file, never summed: sums drifted a frame a join.
**The reel is one picture stream and one sound track, never clips joined by a muxer**
(live-caught 2026-12-27: from the fourth minute on the sound was off, and right again after a pause). Each
clip had its own E-AC3 encode and mkvmerge laid them
end to end: MEASURED, a hole in the sound at each of 26 joins (14 to 82 ms, 1.08 s in all) and
a stalled frame in the picture at each, so the sound crept ahead until a pause re-synced it.
A part is now a bare HEVC stream plus PCM exactly as long as its picture; the pictures are
joined byte for byte and stamped at the frame rate, the sound is joined sample for sample and
encoded once, and `picture_verdict` / `sound_verdict` refuse a finished reel with a hole in
either track. A fault seen in a reel can be the reel's own: check which file has it.
Drive's is 17 minutes. It goes up beside the edition by hand (Magnet), named `{edition-Filtered
<tier> debug reel ...}` so Plex lists it as its own item.

## Checking an edition: the whole film against its source (engine/editioncheck.py)

Not a feature either, and not called by anything. `/usr/bin/python3 engine/editioncheck.py
--map <map> --source <source.mkv> --edition <edition.mkv> [--quick]` reads frames from both
files by frame number, small and grey (the edge gate's reader): sixteen round every black
range, from two seconds before to two seconds after, and 160 through the film. Outside a
black range the frame must be the source's own (identical where copied, under 1.5 apart where
encoded again); inside one it must be dark. Then it listens to the middle of every mute on
every speaker. It is the check that found the repeated frame on 2026-12-28 (479 of 480 right)
and lived in a scratch folder until that evening. MEASURED on the Ally, Pulp Fiction: 896
frames and 421 mutes in 32 minutes, nothing wrong.
- **Both files must be on the engine's own disk, and the engine deletes both**: the download
  when its pass ends, the edition once its upload is verified. Hard-link them somewhere else
  while the render runs (`ln`, no bytes copied) and remove the links afterwards: with them a
  46 GB film leaves too little room for the next one's four-times-its-size check.
- Run it after any change to how the picture or the sound is made, before calling it good.

## A swear word that is SEEN (engine/written.py, engine/seen.py, engine/wordbox.py, 2026-12-29)

A sign, a shirt, a phone, a page. VidAngel marks it like a word that is said, so it muted a second in which
nobody says it, and the word itself stayed on the screen, at G too.
- **Which marks are of that kind** (`written.of`): the leaves 65 to 77, and any mark under a word heading whose
  sentence says that something is written. 2,533 marks on 1,567 lists are only seen, 94 are seen and said; read by
  hand against 668 sentences, no spoken word lost its mute. One that is only seen mutes nothing.
  Captions and subtitles are the talk of the scene written down: seen and said. **A symbol is no word** (`written.symbol`:
  a flag, a sign, a costume; 24 marks): it starts as left in at every level (`plan.starts`), and where somebody switches
  it on the whole screen is black, for there is nothing to read.
- **It is looked for in the film** (`seen.ensure`, before the scan's cards are put together): four pictures a second
  of the time it is marked for, 1,920 wide and from the film itself, and the describing model is asked whether THAT
  WORD is written there. What it says it read is held against the word here; its yes alone counts for nothing.
  MEASURED on 60 pictures of 13 films: the word found in all 28 that show it; 2 false in 63 questions about a word
  that is not there, both on one picture with half of some red letters. Asked to read everything that is written, it
  missed 7 of 41.
- **A place frees nothing until it was read twice, the second time without naming the word** (`seen._sure`). One false
  place (a university's name on a shirt, Pulp Fiction 2:25:46) counted as "found", and the rest of the marked time was let
  go, where the word itself may be. So up to three places a shot are shown from near by and all that is written there is
  asked for; without the word at one of them all of the marked time is black. MEASURED on 40 places: the word at all 29
  a person can read, at none of 4 false ones, and at 1 of 7 looks at a small dark wallet. At the other six it
  made up another word each time, so **other words read there once uncover nothing**.
- **A shot in which something else is plainly written does not have it** (`seen.other_writing`, 2026-12-30). Sure of that
  wallet, the engine laid a box on the shirt in the next shot too, which only the first question had taken for the word. Each
  shot speaks for itself now, and one is let go only where ALL of this is so: the word was read at fewer than half of its looks
  and at three at most, and each of those places was looked at again; from near by, without naming the word, nothing like it is
  read there (a piece of it, one letter off it) and the same two other words are at two pictures; and asked for it by its name
  more of the places say no than not. What has no answer stays covered. MEASURED on the kept looks at 23 shots of twelve
  pieces and at the film itself: that shirt goes, both times, and nothing else. To let a shot go as soon as other writing can
  be read in it would have uncovered five more, the wallet itself among them.
- **Read, it is black while it is there**, half a second more on both sides, and up to the cut where less than a
  second would be left. Other writing in the word's very place, within a second of a look that has it, is the word too
  (`seen.misread`): on that wallet it began half a second earlier than the first look that read it.
- **Not read, or nobody could look: all of the marked time is black.** So is a mark that is a sentence about the
  writing and not the word (844 of 2,909 such marks): nobody can say which writing it means.
- **In place of that black screen stands a black box that goes with the word, wherever one can be proven**
  (`engine/wordbox.py`, decided 2026-12-29; the moment's decision is "box"). It is the one cover here that is not the
  whole screen, and only for a word that is SEEN. A box is never a guess: where one of these has no answer it is black.
  MEASURED before it was switched on (`wordbox.SWITCHED_ON`; off, it is black), on twelve pieces of 40 s of his films with their own
  marks and the model's own looks: the word on none of 4,146 open frames, 1,624 of them with a box, all read by another reader (the
  Mac's) and looked at in steps of a few frames. Ten films have their box, nine of them without a black frame; 744 frames are
  black (a picture full of letters, a word that could not be read again, one that was not found). What does show, for a tenth of a
  second, is the beginning of a word somebody is typing. The model's looks take 8 to 19 minutes a piece on the Mac.
  - *Where it is*: the model's look at a whole picture is up to 40 % off, so a closer one says it, twice a second, and
    `worker/lib/run_follow.py` (`followcore.py`, OpenCV on the processor, no model) carries that place over every
    frame of the shot. Forwards and backwards have to agree, and letters that are out of sight for half a second nobody follows.
    The box stays for as long as the letters are known again, up to the cut (`wordbox._stay`): a person reads them there
    before the model does and after it.
  - *Whether it can still be read*: the boxes are painted into the pictures and the model is asked for every piece of writing
    right beside the black, twice a second and where the follower was least sure, and once a second for the word in the
    whole picture. What can still be read is one more place to cover, once; after that it is black. An answer that broke
    off is none (`seen.complete`) and is asked for once more of another view: once in seventy it counts from 1 to 78.
  - *Painted* by frame number in the frame's own ten bits (`framepipe.paint`). Boxes are in the picture's identity only where
    there are some, so a film without one keeps the edition it has, and none of its checks knows of this.
  - *A gate of its own*, `boxqc`: EVERY frame with a box, and the one on either side, is read from the edition: black under the
    box, the film's own frame round it. MEASURED on 4K HDR film (108 frames of three films): the brightest spot under a box
    1 of 255, refused from 24; round it 0.17 off, refused from 8. Boxes a frame late, or not painted: 139.
    A box it refuses is the whole black screen from then on, and the render walks through once more (`pass2.whole_screen_instead`).
- **Look before covering.** Some films' subtitles are part of the picture in the copy VidAngel plays (Parasite); ours
  has them as a track and nothing in the picture. A mark is let go only where the film's own tracks (never a file beside
  it, which can be another cut's: `seen.of_the_film`) have the word at that time and nobody is heard saying it, or have any line
  for talk in another language there (`seen.explained`), and where at one look a second (`seen.few`: four were hours of
  looking at nothing) nothing of the word is read in the picture, **nor an English line, whatever it says, where a
  subtitle stands** (`seen.subtitled`): then our copy has them in its picture too. The scan's report says how many marks
  were let go so. A line is in our alphabet, crosses the middle and has letters no bigger than a subtitle's: a plaque in
  Korean, one letter and a telephone in a hand had made the first half minute of Parasite's marks black. MEASURED: 40
  real disc lines laid over pictures of ten films, grey and white, up to 1.6 times their size, all 40 told, a letter 7 to
  21 thousandths of the picture wide (the limit is 30); without them 7 of the 40, each for English writing that is there.
  Any line, since another translation has other words: MEASURED on Parasite's 53 such marks, a line of ours is there at
  52 and the very word at 29, so 24 would have been black for nothing.
- The black screen keeps its sound: what is written makes none. Its card is of category "seen", and its reason
  names no word ("Offensive writing").
- What the model answered is kept in the scan's folder (`seen/seen.json`), so a second level asks nothing again. Whoever has
  a question of his own about single pictures of a film asks `seen.answers`, with a folder of his own.
- **Stills of one decode leave a second apart** (`setpts=N/TB`): two neighbours of a film can fall on one tick of
  the encoder's clock, and ffmpeg stops at the second of them with an error that names no reason.
- A film scanned before that day has none of this: it needs a new scan.

## Hard rules (do NOT)

- **Never depend on Visionary.** LocalAngel must work completely on a Mac where Visionary is not
  installed (user-dictated 2026-10-07). Coexistence is optional and benign: the yield lease fails
  harmlessly, Visionary's config is at most a FALLBACK (Plex settings live in
  `~/.expurgate/config.json`), and the page hides Visionary-only controls when it is absent
  (`visionary.presence`). `test_standalone.py` runs without it; keep it green.

- **Never modify or overwrite an original media file.** Every output is a new file or a sidecar.
  The filtered edition is a new file beside the original, never in place (its name: "The
  edition's name" above).
- **Never ship a file that fails a gate.** Inherited verbatim from Visionary's `dvcap.py`
  contract: there is NO uncapped, no-DV, no-frame-matched fallback. RPU missing, encode error,
  frame-count mismatch, DV lost, peak over cap, audio length changed -> the stage FAILS and ships
  nothing. A broken file IS the failure, never a degraded success. Four gates read the EDITION
  itself, because every count can be right and the file still wrong: `maskqc` reads the pixels of
  black screens (both ends and the inside of EIGHT at most, spread through the film), `edgeqc`
  holds the frame before and the frame after EVERY black screen against the source's own
  frame and the black frame next to each to black, `boxqc` reads every frame with a box over a
  written word, and `muteqc` listens to every mute on the speakers it was meant for.
- **A gate's doubt about one pixel is settled by the whole frame, never by moving the
  pixel's line** (live-caught 2026-12-28 on the Ally: Drive at G was refused after 35 minutes
  because the centre pixel of the frame before a scene read Y=70 in the edition and Y=79 in
  the source). The edition was right: read whole, that frame was 0.19 from the source's own
  and the black began on the next frame. It was the third refusal of the kind and the first
  two had each been answered by widening a tolerance; grain moves a dark pixel further than
  a painted frame is from a dim one. `maskqc` now puts a row the source's pixel does not
  settle to the picture (`wants_picture`, `read_pictures`, `PICTURE_MATCH`, the edge gate's
  own reader and measure). A black screen that really spilled still fails: it is as far from
  the source as the source is bright. Before changing a gate's number, READ THE FRAMES
  (`edgeqc._read` on both files, a few frames either side).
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
- **Never put a filter on the picture decode.** MEASURED 2026-12-27 on ffmpeg 8.1.4, 9.1 and the
  Ally's 9.0.2: `drawbox` takes 8-bit video only and ffmpeg converts around it without a word, so
  every frame of a re-encoded stretch lost two bits, covered or not (408 luma codes became 103).
  The decode writes untouched 10-bit y4m; `engine/framepipe.py` stands in the pipe and swaps the
  covered frames, BY FRAME NUMBER, for a ready-made black frame, and paints the boxes that go with a
  written word into a frame's own bytes. Nothing there is a timestamp.
- **Never draw text with ffmpeg.** Homebrew's ffmpeg dropped `drawtext` on 2026-12-14 (no
  libfreetype), which broke every render on the Mac while the setup check stayed green. The
  caption is drawn once by the worker (`worker/lib/run_caption.py`, Pillow) as a coverage map and
  blended into the black frame at HDR reference white (203 nits, BT.2408), not full-scale white,
  which on a PQ frame is the code for 10,000 nits. A caption that cannot be drawn is a cosmetic
  loss with a reason in the report, never a failed render.
- **Never trust where a stream copy begins: prove it.** Live-caught 2026-12-27 (a moment of blood before a
  cut, and sound that was off from the fourth minute on). ffmpeg takes 3/23 s off an input `-ss` when a
  stream has B-frame
  delay (`timing.FFMPEG_SEEK_BACKOFF`). A decode never notices; a COPY starts at whatever
  keyframe it lands on, so every untouched stretch of Drive began a keyframe (24 frames)
  early: the last frames of each hidden scene played after its black screen, and the stretch
  ran a second behind its sound. Every count was right, because a copy is told how many
  packets to take. `pass2.copy_segment` decodes the copy's first picture and compares it with
  the source's frame, tries both seek times, and refuses a stretch that begins with the wrong
  picture or was cut at an open keyframe (`render.copied_structure`). `PICTURE_REV` 5: no
  segment made before this is resumed.
- **Never let ffmpeg keep a clock on a decode that is counted in frames.** Live-caught
  2026-12-28, by comparing a whole edition with its source frame for frame (479 of 480 right;
  the frame after one black screen was the hidden shot's last frame). y4m is a constant-rate
  format, so ffmpeg timed each decoded frame against a steady clock and repeated one to stay
  on it. The midpoint seek starts every stretch half a frame off that clock, exactly where it
  rounds, and Matroska's whole-millisecond timestamps tip it over: MEASURED, 3 of Drive's 20
  re-encoded stretches had their third frame twice, 29 of 99 starts on a synthetic file. The
  count asked for was the count that came and every gate passed; every frame after the repeat
  sat one frame number late, under the wrong black screen, captions and Dolby Vision
  metadata, and the stretch's own last frame was never encoded. The decode carries
  `-fps_mode passthrough`, and `-stats` so the stretch is refused if ffmpeg still says it
  repeated or dropped one (`render.read_decode_log`, `decode_frames_verdict`). `PICTURE_REV`
  7. `test_pass2.TheDecodeOnRealFfmpeg` makes the fault on a real file; it fails in a second
  with the flag gone. The debug reel's clips were never at risk: their graph resets the
  clock at the clip's first frame (`setpts=PTS-STARTPTS`).
- **The counts being right proves nothing about WHICH frames.** Twice now (the copy that began
  a keyframe early, the repeated frame) every count and gate was right and the picture was
  wrong: a frame of the hidden scene shown beside its black screen. The mask gate could not
  see it, because that frame is not black. Since 2026-12-28 every render is held to it
  (`engine/edgeqc.py`): the frame either side of every black range, read small and grey from
  the edition and from the source, refused when it is another picture (a cut) or when it is
  three times nearer the frame next door than its own (a slip inside a moving shot; a
  re-encode leaves a frame nearest the one it was made from). MEASURED on Drive: 38 edges,
  79 s, the film's own frames at 0.11 to 0.30 against 40.8 for the leaked one, and a
  one-frame slip caught at 13 of the 38 (2 by the first rule alone: black screens seldom end
  on a cut). A source that cannot be read refuses nothing and is said in the report. A slip
  in a shot nothing moves in cannot be seen by it, or by a viewer. After a change to how the
  picture is made, still compare a whole edition with its source before calling it good
  (`engine/editioncheck.py`).
  **And the black side of each edge is held to black** (`edgeqc.inside`, 2026-12-28): a
  black screen that began a frame late or ended one early shows a frame of its scene with
  every frame OUTSIDE it right, and the mask gate reads the ends of eight black screens at
  most (Pulp Fiction has 46). How black the frame is cannot be the test: MEASURED on Pulp
  Fiction, hidden frames run from 0 to 100% black (81 and 86% at 30:46) and a black screen
  full of writing would be 86%. Whose picture it is can: lit, and three times nearer one of
  the film's frames than it is to black.
- **Never count a parser's packets as frames.** Live-caught 2026-12-27 on the Ally: Drive's
  disc stream ends its last frame "slice, end of sequence, Dolby Vision RPU". ffprobe closes
  the access unit at the end-of-sequence NAL and counts the RPU behind it as one more packet
  with no picture, so the film's last stretch read 8,184 frames for the 8,183 it holds and an
  hour's render failed on its final segment. `render.hevc_frame_count` counts PICTURES, each at
  its first slice. It had never shown because every copy used to begin a keyframe early and
  stop short of the film's true end.
- **Never leave the mux to guess the frame rate.** `mkvmerge` is given `--default-duration`; a
  spliced stream otherwise takes each stretch's own timing, and `render.picture_length_verdict`
  refuses a picture whose stamped length is not frames / rate.
- **Never build a long ffmpeg expression as a flat sum.** MEASURED 2026-12-27: ffmpeg refuses an
  expression nested more than 100 deep ("Cannot allocate memory"), and `a+b+c+...` is as deep as
  it is long. Use `ffexpr.any_of` (balanced). And regroup audio (`channels.REGROUP`) before any
  `volume=enable=` gate: the gate switches per audio frame, so a mute began up to 90 ms late.
- **Never bundle model weights or ffmpeg.** ONE exception, user-dictated 2026-12-27: the
  describing model's folder (`worker/describer/`, Apache-2.0, a licence that allows it; its
  weights still stay out of git for their size). The fill's `worker/separator/` follows the
  same shape (a pin and small config files in git, weights fetched). The repo is public (since 2026-12-29), so nothing
  goes in that its licence does not allow. nudenet is AGPL in substance (the
  notice is inside the .onnx metadata) and the Homebrew ffmpeg is GPL. Both are installed/invoked on
  the user's machine, never vendored, never shipped.
- **Never commit or print secrets.** `~/.expurgate/config.json` is chmod 600 and gitignored.
- **Respect Visionary.** Before heavy work, take a yield lease on Visionary's `POST /api/yield`.
  The lease MUST have a TTL so a crashed LocalAngel can never wedge the upscaling queue. Never ask
  Visionary to yield mid-`resolve` or mid-`upload`.

## Conventions (inherited from Visionary — keep them)

- Comments state WHY plus the live-caught incident date ("live-caught 2026-09-22: ..."), never what
  the next line does. The file history doubles as the incident log.
- User-dictated rules are tagged "(user-dictated <date>)" and are not softened without Adam.
- Pure decision functions are module-level, marked `PURE`, unit-tested directly, side-effect free.
- Every external command is built by a pure, injectable `build_*_command()` returning an argv list.
  Tests assert on argv, not on behaviour.
- Durable state lives in `~/.expurgate/*.json`. **Tests MUST redirect every one of them** —
  Visionary polluted its live state dir five separate times.
- Atomic publish everywhere: write `x.part`, then `os.replace`. A hard kill must never leave a
  truncated artifact that resume would bless.
- UI (universal, user-dictated): no emojis anywhere; no left accent bars; hide inert controls rather
  than disabling them; state is brightness on the steel ramp, never hue, but for Trust's gold. Decisions are
  distinguished by glyph plus brightness.

## Architecture

- `engine/` — all pipeline logic. **Python 3.9-compatible** (no `match`, no `X | Y` runtime unions)
  so it can run the way Visionary's does.
- `worker/` — a SEPARATE uv-managed venv for inference, invoked as a subprocess over a line-marker
  stdio protocol. The engine never imports it; it never imports the engine. This quarantines the ML
  dependency mess behind one process boundary.
- `engine/web/` — the page: plain HTML, CSS and ES modules. No build step, no package, nothing
  from another site but VidAngel's pictures. `engine/webfront.py` hands it out and says who may in.
- Server on **:8766** (Visionary owns 8765). The page polls `GET /api/state` every 1.5 s while it is looked at.
  **That answer is the queue, the runner and the settings, a few KB, and it reads no map
  that has not changed** (2026-12-28). MEASURED on the Ally with two films before that: every
  poll parsed 11 MB of maps from disk twice (0.2 s of the engine's processor, forty times a
  minute, on the machine that renders) and sent 600 KB, 99% of it a film's every moment for
  review screens that are gone. `dashboard/server._maps` now keeps a map until its
  file's inode, size or time changes (every writer replaces the file), so whatever it hands
  out is READ-ONLY. Anything new on the poll path: time it with real maps first.

## Working on the code

- **Run engine tests with `/usr/bin/python3`, not bare `python3`.** The engine is launched
  with `/usr/bin/python3`, which is CLT Python 3.9.6; bare `python3` on this machine is miniconda
  3.12, which cannot catch a 3.9 incompatibility — so the 3.9 rule above is only enforced by the
  production interpreter.
- Three separate suites, all green before any deploy. `bash deploy/suites.sh` runs all three at
  once, one process a test file, and refuses to call it a pass unless every file was started. A
  long file with `# PARTS 4` near its top is shared out over four. A test that renders a small film
  stands in for the voice model (`voices.model_ready`), or every one of them starts it for real, ten
  seconds each. Each suite by itself (the engine discovery does NOT reach the other two):
  - Engine: `cd engine && /usr/bin/python3 -m unittest discover -p 'test_*.py'`
  - Dashboard: `cd engine/dashboard && /usr/bin/python3 -m unittest test_server`
  - Worker: `cd worker/lib && ../.venv/bin/python -m unittest discover -p 'test_*.py'`
- Preflight: `/usr/bin/python3 engine/preflight.py --json` (exit 0 pass, 1 hard fail, 2 warnings).
- **An engine on a Mac runs ISOLATED: `/usr/bin/python3 -I` with a minimal environment**
  (`deps.engine_launch`; Visionary's lease contract, 2026-10-06). `-I` hides the user
  site-packages, so the engine's third-party imports (numpy) come ONLY from
  `~/discretion/engine-site`, pinned by `engine/requirements-engine.txt` and appended by
  `engine/deps.py`. A new third-party import in the engine must be added there, and
  `test_isolation.py` (the real interpreter with the real flags) must pass — every other suite
  sees the user site and cannot catch it. Live-caught 2026-10-07: a scan died at the gore probe
  an hour in. Nothing on the Mac starts an engine by itself (2026-12-27).
- **The worker loads onnxruntime one way: `from quiet_ort import onnxruntime as ort`**
  (live-caught 2026-12-28, onnxruntime 1.30.0). Imported bare, the library posts telemetry
  to Microsoft, and when the reply lands as Python shuts down the process ABORTS (exit 134)
  with its work done: the worker suite did, once the fill's tests made it nine seconds
  long, and the deploy script reads that as a failed suite. `disable_telemetry_events()`
  does NOT stop it (MEASURED: 7 of 40 runs still aborted); `ORT_DISABLE_TELEMETRY=1` set
  before the import does (0 of 80). A suite that passes and exits non-zero: read the crash
  report in `~/Library/Logs/DiagnosticReports` before blaming a test.
- **Engine and worker edits reach a film only by a deploy to the Ally** ("Where it runs"
  above), and so do the page's. On the machine the engine runs on, it invokes the WORKER by absolute path
  (`~/discretion/worker/...`, `engine/worker.py`), so a half-synced `worker/` there is what
  the next scan runs.

## Where the library is (engine/folders.py)

Decided 2026-12-29: the movie folders and the TV show folders are chosen on the page (Settings, "Library folders"),
each a list, and so is the one folder every finished film goes to instead of beside its original (`deliver_to`).
- **`folders.chosen(kind)` is the only answer to "where"**: the page's choice in settings.json (`movie_folders`,
  `show_folders`), for the shows then config.json's `tv_roots`, and otherwise none. The code names no library folder
  (the three volumes built in until 2026-12-30 are saved on the Ally). With none chosen every page says so, and no title
  is called missing from the NAS.
- **They are changed one at a time through `POST /api/folders`** (`browse`, `add`, `remove`), never through
  `/api/settings`: a folder is read before it is kept, and the last one of a list stays.
- **The NAS lists a folder that is not there as an empty one**, without an error. `folders.listed` steps into a folder
  that came back empty, which is refused when it is not there; list a library folder with that.
- **It reads the path of a listing as a pattern**: a folder with `[ ] * ? { }` in its name was listed as itself, so a
  show with a question mark had no episodes. `transfer.mlsd` and `transfer.nlst` step into such a folder first; never
  call ftplib's own on a library folder.
- **A change counts at once**: a folder just chosen is read on its own (`catalog.library`), one taken off leaves no
  title behind (`series.list_series`), and the page asks again for everything that says what is on the NAS. Films in
  the list keep their paths.
- **No address, user or password of the NAS reaches the page.** What a failed connection says starts with the address:
  `webfront.plainly` takes it out of every sentence, `server._nas_said` the sign-in. A folder's own sentence never
  passes on what the connection said.

## The page (engine/web)

- **Written for a phone first**, widened at 900 px (the films stand beside the page) and for a
  phone on its side. What a finger presses is 44 px at every width: the smaller sizes hang on `pointer: fine`,
  since a tablet and a large phone on its side are wide too. Inputs are 16 px (iOS zooms in on less), nothing
  is said by hovering alone, a film's button stands above the tabs while the switches scroll, and what opens
  over the page is a sheet from the bottom with its X.
- **What is where:** `dom.js` drawing (`h` makes, `morph` changes what is on screen into it, so a
  poll never closes a list, moves the scroll or steals the caret; `still` keeps a large part from
  being made again), `store.js` what the engine says and what is sent, `words.js` wording and a
  film's phase, `picks.js` the switches, `films.js` the list and a film's page, `titles.js`
  VidAngel's pages, `panels.js` settings, add and remove, `places.js` the address after the #.
- A film's switches are the page's until Activate; the engine holds them from then on. Every other
  thing pressed goes to the engine at once and the page shows what it answered, never a guess.
- **The level** is the engine's before the first Start. On a film that was started or is finished it is the
  page's and goes with Start (`films.waits`), and the film is scanned again: moved alone, a scan already made
  would be rendered under a name it was not made for. The level that is already picked, pressed again, takes
  back everything he switched (user-dictated 2026-12-29); a double click does not.
- **What a level changes stands right under it, a switch each** (`films.moves`; user-dictated 2026-12-29), also
  while the list is folded: first what is filtered, then how it is told. The engine says which settings there are,
  at which levels each is on and which entries stand under it (`plan_view`: `settings`, a tag's `set`); the page has
  one line for each (`words.SETTING_SAYS`; a test holds it to the word list). A setting stands on one of four
  (`dom.three`) and says "7 of 18 censored" where the position does not; its press moves all its entries and takes back
  single switches there, also the press on the one it stands on (`picks.moveSetting`). Rows and shelves have the same
  four (`picks.setKind`, `setShelf`); a shelf whose rows differ has none chosen and the ones there are underlined. The
  toggle stands right of the level, set apart (`picks.trustIs`, `trustAll`). What the judge says of an entry comes
  with it (`PG-13`, `PG`, `plain`, `judged`), so nothing is asked of the engine between two presses. One the
  film has nothing under is not shown, except the swear words and God's name, which are also heard unmarked.
  Two filter nothing and stand under "How it is told" with the wording, only while sounds are made
  (`settings.sound_fill`): silly words, and gunshots, with the same four (`words.shotsSay` says what is heard), where the list has a
  black screen for violence (`plan.has_violent_scene`).
  A level, its settings and the list change on the page in ONE draw, when the engine has answered for the new
  level; until then the level pressed is only marked (`p.going`). A setting moved in between is moved again at the
  new level (`p.late`), and Start in between sends the new one.
- **What is being made is one line at the top, in three pieces** (`at_work` in the state: film, step, count), so
  a phone cuts the first two with dots and never the count. It leads to that film's pane, and there is none while no
  film is active: why a film is not being made is said in its own pane.
- **It is open on a phone and a computer at once.** What one of them saved is asked for again by the
  other (a film's `plan` in the poll), or its next Start would write the old switches over them; and
  the engine refuses a level for a film that is being made or done (`server.set_level`).
- **Its policy forbids inline script and style** (`webfront.PAGE_HEADERS`): set a style through
  `h`'s `style`, never a `style=` in the HTML. `test_webfront` reads the files for both, and for
  any address that is not ours.
- **A page on a Home Screen stays open for days.** `/healthz` says which page the engine has
  (`webfront.version`), and one that is older loads itself again when it is next looked at,
  unless switches were moved and not started.
- **Look at it without the Ally:** a stand-in that imports `dashboard/server.py`, answers
  `state_answer`, `plan_view` and `catalog_get` with saved real answers and runs with a throwaway
  HOME. Every state at 375x812, 768x1024 and 1280x800. An iPhone's browser is WebKit, whatever its
  name: draw the pages in a WKWebView too (a hidden window counts as a hidden page, and a hidden
  page asks nothing: tell it `document.hidden` is false).
- Black and white, taken from the thing LocalAngel makes: a black box with white text on it
  (user-dictated 2026-09-24). There is no accent hue: state is brightness only, and red `--bad`
  is one of two exceptions. The other is TRUST'S GOLD, `--trust` (decided 2026-12-30): the position itself, the toggle
  and the count of what stands on it, always on the names of the two ratings, and nothing else. Flat: no gradients, no
  shadows, no glass. Resting surfaces are black with white on them; a LIT surface inverts.
- **The icon is a gold halo on black** (decided 2026-12-30), traced as `engine/web/icon.svg`; the three PNGs are made from
  it, and the file says how. In the page's header it is the halo alone,
  with no rim and no tile around it. A new drawing needs another word after the `?` in its addresses.
