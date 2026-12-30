"""Speech recognition with word-level timing, via whisper.cpp.

whisper.cpp 1.9.4 over WhisperX, which the original spec named: WhisperX hard-pins torch~=2.8.0
against the 2.12.1 the vision stack needs, and its CTranslate2 engine has NO Metal or MPS backend
at all (its own README tells Mac users --device cpu). whisper.cpp is MIT end to end, runs on Metal,
is Homebrew-bottled, and is not a Python package — which keeps the heaviest dependency out of the
worker venv entirely.

THE TRAP, measured 2026-09-22: flash attention is ON BY DEFAULT in 1.9.4 and is incompatible with
the DTW path. Run `-dtw` without `-nfa` and EVERY token comes back with t_dtw = -1, with no
warning of any kind — the run "succeeds" and every word timestamp is garbage. `require_dtw` below
exists so that can never pass silently.
"""

import json
import os
import re
import shutil
import subprocess
import wave

import cancel
import card
import lexicon
import procs
import timing
import versions
import whispercard

WHISPER = versions.WHISPER_CLI
DEFAULT_MODEL = os.path.expanduser("~/discretion/worker/models/ggml-large-v3-turbo.bin")
DTW_PRESET = "large.v3.turbo"      # must match the model; whisper.cpp maps it to alignment heads

# Mute padding. Deliberately asymmetric and generous: a slightly long mute is unnoticeable, a
# leaked syllable is the whole failure.
PAD_BEFORE_CS = 8                  # 80 ms
PAD_AFTER_CS = 12                  # 120 ms

# The longest a single spoken word may be before its timing is treated as an alignment failure
# rather than as speech. 2.5 s is generous — it covers a shouted, drawn-out "Nooooo" — and is two
# orders of magnitude below what DTW actually produced on a real film.
MAX_WORD_CS = 250
# Round a word whose edges were measured in the sound (`placed`, wordplace.py), which are its edges
# to about 0.05 s and not whisper's guess: the margin that was measured with them.
PLACED_BEFORE_CS = 20
PLACED_AFTER_CS = 25

# Where a word is, around whisper's mark for the end of its last letter (words_from_tokens).
# MEASURED 2026-12-28 on the 50 words of two films that stand alone in quiet: the mark sits 0.1 s
# before the sound ends, up to 0.9 s before it on a word drawn out. With these the front of none
# was left audible and the tail of 6, against 16 under the rule before, and the listed words of
# Pulp Fiction came to 227 s of mute instead of 444.
WORD_LEAD_CS = 120                 # a word starts at the mark before it, but no further back
WORD_LEAST_CS = 16                 # and is never shorter than this
WORD_TAIL_CS = 60                  # its end where a pause follows
WORD_GAP_CS = 15                   # but this far short of the next word's first mark
# Four words with their marks within 0.06 s of each other were not spoken there: whisper lost its
# place and put the rest of its window on one instant (stacked_runs).
STACK_STEP_CS = 6
STACK_WORDS = 4


def build_transcribe_command(whisper, model, wav, out_prefix, language="en",
                             dtw_preset=DTW_PRESET, threads=None, prompt=None, max_context=None):
    """PURE. `-nfa` is NOT optional — see the module docstring. `-ojf` gives the full JSON with
    per-token t_dtw; plain `-oj` does not. `prompt` primes the decoder (the subtitle refinement
    passes the cue's text, so a short window is heard as the line the subtitles say it is).
    `wav` may be a list: each file is answered beside itself (<file>.json) when `out_prefix` is
    None, and none is primed with the one before it (-mc 0 is the caller's to give)."""
    files = [wav] if isinstance(wav, str) else list(wav)
    cmd = [whisper, "-m", model]
    for path in files:
        cmd += ["-f", path]
    if dtw_preset:
        cmd += ["-dtw", dtw_preset]
    cmd += ["-nfa",                     # MANDATORY with -dtw: flash attention silently kills t_dtw
           # -pp: how far it has got, a line on stderr every few percent (progress_percent).
           # MEASURED 2026-12-27 on whisper.cpp 1.9.x: -np silences the log and leaves these.
           "-ojf", "-np", "-pp", "-l", language]
    if out_prefix is not None:
        cmd += ["-of", out_prefix]
    if threads:
        cmd += ["-t", str(threads)]
    if prompt:
        cmd += ["--prompt", str(prompt)[:400]]
    if max_context is not None:
        cmd += ["-mc", str(int(max_context))]
    return cmd


_PROGRESS = re.compile(r"progress\s*=\s*(\d{1,3})\s*%")


def progress_percent(line):
    """PURE. 0-100 from one of whisper.cpp's `-pp` lines ("whisper_print_progress_callback:
    progress =  39%"), or None for any other line."""
    m = _PROGRESS.search(str(line or ""))
    if not m:
        return None
    pct = int(m.group(1))
    return pct if 0 <= pct <= 100 else None


def _is_special(text):
    return (text or "").startswith("[_")


# A segment text repeated more than this many times across a transcript is a Whisper LOOP, not
# dialogue. Measured on Werewolf by Night (2022): of 232 segments, "there can be peace with you."
# appeared 42 times, "there can be peace without blood." 40 times across two capitalisations, an
# Italian line 16 times, and "We'll be right back." 3 times over the first ninety seconds of a film
# that opens on music. That is 44% of the transcript, invented.
MAX_SEGMENT_REPEATS = 4

# A SECOND SIGNAL WAS TRIED AND DOES NOT WORK, recorded so it is not tried again. The hallucination
# "We'll be right back." appeared only three times — under any sane repeat threshold — and its token
# offsets look degenerate: one token spanning 28.5 s of a 30 s segment and the remaining five
# zero-length, pinned to the segment end. That seemed like a signature until it was profiled against
# genuine segments from the same film, where a real Italian line gives exactly the same shape: 6
# tokens, 2 distinct start offsets, 5 zero-length. whisper.cpp's token OFFSETS are too coarse to
# separate a hallucination from speech. What does bound the damage is MAX_WORD_CS, which caps the
# mute a mis-timed word can produce regardless of why it is mis-timed.


def _loop_key(text):
    """PURE. The form two segments are compared on: case and surrounding punctuation ignored.

    The same hallucination came back as both "There can be peace without blood." and "there can be
    peace without blood.", twenty times each, and a case-sensitive count saw two phrases of twenty
    rather than one of forty."""
    return " ".join((text or "").lower().split()).strip(" .,!?-—\"'")


# A LOOP IS A CLUSTER, NOT A COUNT (live-caught 2026-10-07 on Drive (2011)). The rule used to count a
# line across the WHOLE film and drop every copy of anything said more than four times. On Drive that
# removed 61% of the transcript's segments: genuine lines repeated across the film ("yeah" at six
# points over half an hour) went, and so did the one real "What the f--- was that" at 85:26, because
# Whisper had looped it four more times in the next fourteen seconds — leaving no language moment for a
# word that was really said. Copies of one line now form a loop only when each falls within this many
# segments AND this many centiseconds of the last; and the FIRST copy stays, because the loop is
# usually Whisper repeating something it really heard.
LOOP_GAP_SEGMENTS = 6
LOOP_GAP_CS = 6000


def _seg_cs(seg, end=False):
    off = (seg or {}).get("offsets") or {}
    v = off.get("to" if end else "from")
    return float(v) / 10.0 if v is not None else 0.0


def loop_clusters(segs, max_repeats=MAX_SEGMENT_REPEATS):
    """PURE. [(key, [segment indices])] for every LOOP: more than `max_repeats` identical segments, each
    within LOOP_GAP_SEGMENTS and LOOP_GAP_CS of the one before. The first index is the cluster's head
    (kept); the rest are its copies. Four in a row is still dialogue (a chant, a name called across a
    room). One line that loops twice minutes apart is TWO clusters (review 2026-10-07: grouping by line
    alone made one region span the real dialogue between them, and re-heard it)."""
    by_key = {}
    for i, seg in enumerate(segs or []):
        k = _loop_key(seg.get("text"))
        if k:
            by_key.setdefault(k, []).append(i)
    out = []
    for key, pos in by_key.items():
        cluster = [pos[0]]
        for i in pos[1:]:
            prev = cluster[-1]
            near = (i - prev <= LOOP_GAP_SEGMENTS
                    and _seg_cs(segs[i]) - _seg_cs(segs[prev], end=True) <= LOOP_GAP_CS)
            if near:
                cluster.append(i)
            else:
                if len(cluster) > max_repeats:
                    out.append((key, cluster))
                cluster = [i]
        if len(cluster) > max_repeats:
            out.append((key, cluster))
    out.sort(key=lambda kc: kc[1][0])
    return out


def loop_copies(segs, max_repeats=MAX_SEGMENT_REPEATS):
    """PURE. {segment index: loop key} for every loop COPY (every cluster member but its head)."""
    return {i: key for key, cluster in loop_clusters(segs, max_repeats) for i in cluster[1:]}


def drop_hallucinated_loops(doc, max_repeats=MAX_SEGMENT_REPEATS, keep=None):
    """(doc, dropped, phrases) with loop copies removed. The input is not modified.

    What it prevents is muting audio that never contained the word the transcript claims: on a film
    that opens on ninety seconds of music, Whisper wrote "We'll be right back." again and again; had it
    written something profane, the filter would have silenced the score and called it an edit.

    What it must NOT do is lose a word that was said — see LOOP_GAP_SEGMENTS for how it did. `keep`
    is a predicate on a segment that overrides the filter: pass1 passes one that asks the subtitles,
    so a copy the subtitles also carry at that moment was really spoken and stays."""
    segs = list((doc or {}).get("transcription") or [])
    copies = loop_copies(segs, max_repeats)
    if keep is not None:
        copies = {i: k for i, k in copies.items() if not keep(segs[i])}
    if not copies:
        return doc, 0, []
    kept = [seg for i, seg in enumerate(segs) if i not in copies]
    out = dict(doc or {})
    out["transcription"] = kept
    counts = {}
    for k in copies.values():
        counts[k] = counts.get(k, 0) + 1
    phrases = sorted(counts, key=lambda k: -counts[k])
    return out, len(copies), [(p, counts[p]) for p in phrases]


def parse_tokens(doc):
    """PURE. whisper.cpp -ojf JSON -> [(text, t_dtw_cs, off_from_ms, off_to_ms, prob)].

    Special tokens ([_BEG_], [_TT_...]) are dropped; they carry no timing."""
    out = []
    for seg in (doc or {}).get("transcription") or []:
        for t in seg.get("tokens") or []:
            text = t.get("text") or ""
            if _is_special(text):
                continue
            off = t.get("offsets") or {}
            out.append((text, t.get("t_dtw"), off.get("from"), off.get("to"), t.get("p")))
    return out


def require_dtw(tokens):
    """PURE. (ok, reason). Fails when the DTW path produced nothing usable.

    whisper.cpp reports t_dtw = -1 for every token when flash attention is enabled, and prints no
    warning. Without this guard the run looks successful and every mute range is wrong."""
    if not tokens:
        return False, "transcript contained no tokens"
    usable = [d for _t, d, _f, _to, _p in tokens if d is not None and d >= 0]
    if not usable:
        return False, ("every token has t_dtw = -1 — whisper was run without -nfa, so flash "
                       "attention disabled the DTW timestamps (this fails silently, see asr.py)")
    if len(usable) < max(1, len(tokens) // 2):
        return False, "only %d of %d tokens carry a DTW timestamp" % (len(usable), len(tokens))
    return True, "%d tokens with DTW timestamps" % len(usable)


def _marks_of(rows):
    """PURE. (first, last) DTW mark in cs of one word's tokens, letters only where there are any:
    a full stop is marked where the pause after the word ends. (None, None) without a mark."""
    marks = [(d, any(c.isalnum() for c in t)) for t, d, _f, _to, _p in rows if d is not None and d >= 0]
    said = [d for d, letters in marks if letters] or [d for d, _l in marks]
    return (said[0], said[-1]) if said else (None, None)


def _by_word(tokens):
    """PURE. The token rows of each word: a leading space starts a new one."""
    out = []
    for row in tokens:
        if row[0].startswith(" ") or not out:
            out.append([])
        out[-1].append(row)
    return out


def _stacks(marks):
    """PURE. [(first, last)] word indices of every run whose end marks sit on one instant."""
    out, i = [], 0
    while i < len(marks):
        j = i
        while (j + 1 < len(marks) and marks[j][1] is not None and marks[j + 1][1] is not None
               and abs(marks[j + 1][1] - marks[j][1]) <= STACK_STEP_CS):
            j += 1
        if j - i + 1 >= STACK_WORDS:
            out.append((i, j))
        i = j + 1
    return out


def _offsets_cs(rows):
    lo = [f / 10.0 for _t, _d, f, _to, _p in rows if f is not None]
    hi = [t / 10.0 for _t, _d, _f, t, _p in rows if t is not None]
    return (min(lo) if lo else None), (max(hi) if hi else None)


def stacked_runs(tokens):
    """PURE. [(start_cs, end_cs)] of the stretches whose words whisper put on one instant: it lost
    its place, and where each word was said is not known. The stretch reaches from the first place
    any signal gives its words to the last."""
    words = _by_word(tokens)
    marks = [_marks_of(w) for w in words]
    out = []
    for i, j in _stacks(marks):
        seen = [marks[k][1] for k in range(i, j + 1)]
        for k in range(i, j + 1):
            seen += [x for x in _offsets_cs(words[k]) if x is not None]
        out.append((float(min(seen)), float(max(seen))))
    return out


def words_from_tokens(tokens):
    """PURE. Merge sub-word tokens into words with the [start_cs, end_cs] each was said in.

    whisper's BPE splits words, and a leading space marks a word start. THE DTW MARK SAYS WHERE A
    TOKEN ENDS, and the mark before it where the last one did; the offsets are whisper's own guess,
    spread along the line. MEASURED 2026-12-28 against the subtitle lines of two films: the union
    of the two (the rule until then) began listed words 0.4 s early on the median and 1.5 s early
    one time in ten, because the pause before a word and the full stop after it counted as the
    word. A mute capped at its first 2.5 s was then over before the word was said.

    So: it ends at the mark of its last LETTER, with a tail where nothing follows; it starts at the
    mark before it, but no further back than a word is long. Only a word with no mark, or in a
    stack (see stacked_runs), takes its offsets."""
    words = _by_word(tokens)
    marks = [_marks_of(w) for w in words]
    lost = {k for i, j in _stacks(marks) for k in range(i, j + 1)}
    out, before = [], 0.0
    for k, rows in enumerate(words):
        first, last = marks[k]
        lo, hi = _offsets_cs(rows)
        if last is None or (k in lost and lo is not None and hi is not None and hi > lo):
            start, end = lo or 0.0, hi or 0.0
        else:
            start = min(max(before, last - WORD_LEAD_CS), last - WORD_LEAST_CS)
            after = next((marks[n][0] for n in range(k + 1, len(words)) if marks[n][0] is not None), None)
            end = last + WORD_TAIL_CS
            if after is not None:
                end = max(last, min(end, after - WORD_GAP_CS))
        seen = [d for _t, d, _f, _to, _p in rows if d is not None and d >= 0]
        if seen:
            before = float(seen[-1])
        text = lexicon.unstarred("".join(r[0] for r in rows).strip())
        if text:
            w = {"text": text, "start_cs": max(0.0, float(start)),
                 "end_cs": max(0.0, float(start), float(end)), "prob": rows[0][4]}
            if last is not None and k not in lost:
                w["mark_cs"] = float(last)      # where its sound ends, without the tail
            both = "%s %s" % (out[-1]["text"], text) if out else ""
            if lexicon.god_damn(both) != both and w["end_cs"] - out[-1]["start_cs"] <= MAX_WORD_CS:
                w.update(text=lexicon.god_damn(both), start_cs=out[-1]["start_cs"],
                         prob=min(out[-1]["prob"] or 0.0, w["prob"] or 0.0))
                out.pop()
            out.append(w)
    return out


def mute_span_cs(word, pad_before=PAD_BEFORE_CS, pad_after=PAD_AFTER_CS, cap=MAX_WORD_CS):
    """PURE. A word's padded mute range in centiseconds, clamped at zero and capped in length.

    THE CAP IS NOT TIDINESS. On Werewolf by Night (2022), in a passage of Italian dialogue where the
    English model was struggling, DTW returned "Oh," spanning 27.2 seconds, "my" 14.5 and "God."
    15.0 — all overlapping each other, while the words on either side were a sane two seconds. The
    flagged word was "God.", and muting it as timed would have silenced fifteen seconds of film for
    one syllable, taking the dialogue around it with it.

    THE END IS KEPT (2026-12-28; the start was, until then). words_from_tokens no longer makes a
    word this long, so this is for the words of a film scanned before: of 1,332 such words on Pulp
    Fiction with a subtitle line to check them by, the line's estimate lay in the last 2.5 s alone
    674 times and in the first 2.5 s alone 41 times. The aligner marks where a word ends, and an
    uncertain one reaches BACK over the pause before it.

    Capping can only ever mute LESS than the timestamps claim, so the risk it carries is leaving the
    front of a genuinely long word audible, at 2.5 seconds. The risk it removes is silencing whole
    conversations.

    A `phrase` of so many words (subtitles.flagged_with_sources) may be that many times as long.

    A word nobody could place (`within`, subtitles.reach: read in a line and never heard) is muted
    wherever it can be, uncapped: those edges are the line's own, with their margin in them."""
    if word.get("within"):
        lo, hi = word["within"]
        return (max(0.0, float(lo)), float(hi))
    if word.get("placed"):
        return (max(0.0, float(word["start_cs"]) - PLACED_BEFORE_CS),
                float(word["end_cs"]) + PLACED_AFTER_CS)
    start = float(word["start_cs"])
    end = float(word["end_cs"])
    cap = cap and cap * int(word.get("phrase") or 1)
    if cap and end - start > cap:
        start = end - cap
    return (max(0.0, start - pad_before), end + pad_after)


def over_long_words(words, cap=MAX_WORD_CS):
    """PURE. The words whose timing exceeds the cap — an alignment-quality signal, not a fault.

    Reported so a film whose transcript is largely mis-timed can be recognised as such, rather than
    quietly producing mutes that are individually plausible and collectively wrong."""
    return [w for w in (words or [])
            if float(w.get("end_cs") or 0) - float(w.get("start_cs") or 0) > cap]


def _listen(cmd, timeout=None, abort=None, on_line=None, on_stdout=None):
    """Run one whisper command to its end: a procs.Result, or raises as run_capture does.

    ENDED FOR A LOCAL AI SESSION, AND RUN AGAIN AFTER IT (2026-12-28, promised to the Ally's
    chat). whisper keeps the speech model in the same 15 GB the chat's model answers from:
    frozen by the pause it still held 1.9 GB, and the chat stopped mid-answer. Nothing of an
    ended run is kept (whisper.cpp writes its answer once, at the end), so it starts over.
    `cmd` may be a function that says what is left to run.

    ON THE NVIDIA CARD WHERE IT CAN BE (whispercard.py), held for as long as it listens. A card
    somebody else has is not waited for, and what failed on it is done on the machine's own chip,
    for which card.take is asked for the session's sake alone."""
    more = {"on_stdout": on_stdout} if on_stdout is not None else {}
    own = False                     # the machine's own chip, whatever card there is
    while True:
        argv = cmd() if callable(cmd) else cmd
        fast = None if own or not whispercard.ready(argv) else whispercard.command(argv)
        hold = None
        if fast:
            hold, why = card.take(whispercard.CARD_MIB, abort=abort, patience=0)
            if hold is None and why != cancel.REASON:
                fast = None
        if not fast:
            hold, why = card.take(0, abort=abort, patience=0, free=lambda: None)
            if hold is not None:
                hold.release()
        if hold is None and why == cancel.REASON:
            return procs.Result(None, "", "", aborted=True)
        try:
            r = procs.run_capture(fast or argv, timeout=timeout, abort=abort, on_line=on_line,
                                  card=True, **more)
        finally:
            if fast and hold is not None:
                hold.release()
        if r.gave_way:
            continue
        if not fast or r.aborted or r.returncode == 0:
            return r
        own = True


# THE FILM IS HEARD IN CUTS, EACH ON ITS OWN (2026-12-28). In one run whisper feeds what it wrote
# into the next half minute, and starts that half minute where it thinks the last line ended: one
# wrong guess over music and it repeats a line for ten minutes, or loses its place and puts a whole
# sentence on one instant. MEASURED on Drive (2011), first listen alone: in one run 66% of the
# subtitles' words were heard, 318 lines had nothing, 50 minutes were looped; in cuts 89%, 37 lines
# and 3 minutes. whisper hears 30 s at a time whatever it is given, so a cut is as long as fits,
# and ends where the sound is lowest so it does not end inside a word.
CUT_MAX_CS = 2800
CUT_MIN_CS = 1400
CUT_HOP_CS = 2                     # the level is taken every 20 ms,
CUT_SMOOTH = 11                    # and averaged over 0.22 s, so a stop inside a word is not quiet
# EVERY CUT IS BROUGHT TO ONE LOUDNESS: a whispered scene is heard as well as a shouted one. On the
# same film 91% then, and 18 lines with nothing. Never by more than thirty times, and a cut whose
# loudest sample is under SILENT_PEAK (-60 dB) is not asked about at all: made loud, the hiss of a
# studio logo came back as "Thank you.".
EVEN_PEAK = 29000.0
EVEN_MOST = 30.0
SILENT_PEAK = 33
# Bump when the cutting or the command changes: cuts heard under another revision are not kept.
CUT_REV = 1
APART_CS = 300                     # a second hearing's cuts are this far from the first one's


def cut_spans(wav, until_cs=None, apart=()):
    """[(start_cs, end_cs, loudest sample)] from the start of a 16-bit mono WAV to its end, or to
    `until_cs`. `apart` are places another hearing was cut at: this one is cut at others."""
    import numpy as np
    with wave.open(wav, "rb") as r:
        rate, n = r.getframerate(), r.getnframes()
        if until_cs is not None:
            n = min(n, max(0, int(float(until_cs) / 100.0 * rate)))
        x = np.frombuffer(r.readframes(n), dtype="<i2").reshape(-1, r.getnchannels())[:, 0]
    hop = max(1, rate * CUT_HOP_CS // 100)
    k = len(x) // hop
    end = len(x) * 100.0 / rate
    if not k:
        return [(0.0, end, int(np.abs(x.astype(int)).max()))] if len(x) else []
    level = np.array([np.sqrt(np.mean(np.square(part.astype(np.float64)), axis=1))
                      for part in np.array_split(x[:k * hop].reshape(k, hop), max(1, k // 5000))
                      ], dtype=object)
    level = np.convolve(np.concatenate(list(level)).astype(np.float64),
                        np.ones(CUT_SMOOTH) / CUT_SMOOTH, "same")
    for cs in apart or ():
        level[max(0, int((cs - APART_CS) // CUT_HOP_CS)):int((cs + APART_CS) // CUT_HOP_CS) + 1] = np.inf
    lo, hi = CUT_MIN_CS // CUT_HOP_CS, CUT_MAX_CS // CUT_HOP_CS
    at = [0]
    while k - at[-1] > hi:
        a = at[-1]
        at.append(a + lo + int(np.argmin(level[a + lo:a + hi])))
    points = [float(i * CUT_HOP_CS) for i in at] + [end]
    edges = [i * hop for i in at] + [len(x)]
    return list(zip(points, points[1:], [_loudest(x[a:b]) for a, b in zip(edges, edges[1:])]))


def _loudest(x):
    return int(max(-int(x.min()), int(x.max()))) if len(x) else 0


def _these_spans(wav, only):
    """cut_spans' answer for the stretches `only`, [[start_cs, end_cs]]."""
    import numpy as np
    out = []
    with wave.open(wav, "rb") as r:
        rate, n, ch = r.getframerate(), r.getnframes(), r.getnchannels()
        for lo, hi in only:
            a, b = (min(n, max(0, int(float(cs) / 100.0 * rate))) for cs in (lo, hi))
            r.setpos(a)
            x = np.frombuffer(r.readframes(max(0, b - a)), dtype="<i2").reshape(-1, ch)[:, 0]
            out.append((float(lo), float(hi), _loudest(x)))
    return out


def _cut_answer(path):
    """What whisper said of one cut, or None: a run ended while it wrote leaves half a file."""
    try:
        with open(path + ".json") as f:
            doc = json.load(f)
        return doc if isinstance(doc.get("transcription"), list) else None
    except (OSError, ValueError, AttributeError):
        return None


def _on_the_films_clock(seg, offset_cs):
    """One segment of a cut's answer, moved to where the cut lies in the film."""
    def moved(row):
        row = {k: v for k, v in row.items() if k != "timestamps"}   # the same times, as text
        off = row.get("offsets") or {}
        row["offsets"] = {k: (int(round(v + offset_cs * 10.0)) if v is not None else None)
                          for k, v in off.items()}
        return row
    out = moved(seg)
    out["tokens"] = []
    for t in seg.get("tokens") or []:
        t = moved(t)
        if t.get("t_dtw") is not None and t["t_dtw"] >= 0:
            t["t_dtw"] = int(round(t["t_dtw"] + offset_cs))
        out["tokens"].append(t)
    return out


def transcribe(wav, out_prefix, model=DEFAULT_MODEL, whisper=WHISPER,
               language="en", threads=None, timeout=None, abort=None, on_progress=None,
               until_cs=None, apart=(), only=None):
    """Hear a film's WAV in cuts (see CUT_MAX_CS). Returns (words, reason); words is None on failure.
    What whisper said is left at `out_prefix`.json, in whisper's own shape, on the film's clock.

    `until_cs` is where the picture ends: sound past it is not heard (Pulp Fiction's runs a quarter
    of an hour on). `apart` are places not to cut at (cut_spans); `only`, [[start_cs, end_cs]], are
    the cuts to hear in place of the whole film's (lastlisten.py). `on_progress(percent)` is called as cuts are finished. Live-caught 2026-12-27:
    on the Ally the model runs on the handheld's own graphics chip and a film took over a quarter
    of an hour with nothing on the page to say it was moving.

    A CUT HEARD IS NOT HEARD AGAIN: a run ended for a local AI session, or killed with the engine,
    goes on with the cuts that have no answer yet. They lie beside the transcript until it is
    written.

    `abort` is a threading.Event; a cancelled transcription reports cancel.REASON so the caller can
    tell "this film left the queue" from "whisper refused this audio".

    Fails loudly when the DTW timestamps are missing rather than returning untimed words that
    would silently produce wrong mute ranges, and when any cut has no answer."""
    if not os.path.exists(model):
        return None, "whisper model not found at %s" % model
    folder = out_prefix + ".cuts"
    ident = {"rev": CUT_REV, "wav": _file_identity(wav), "until": until_cs, "language": language,
             "model": _file_identity(model), "whisper": _file_identity(whisper)}
    if apart:
        ident["apart"] = [round(float(cs), 1) for cs in apart]
    if only is not None:
        if not only:
            return [], "nothing to hear"
        ident["only"] = [[float(a), float(b)] for a, b in only]
    try:
        spans = _these_spans(wav, only) if only is not None else cut_spans(wav, until_cs, apart)
        note = os.path.join(folder, "cuts.json")
        try:
            with open(note) as f:
                same = json.load(f) == ident
        except (OSError, ValueError):
            same = False
        if not same:
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(folder)
            with open(note, "w") as f:
                json.dump(ident, f)
        cuts = []
        for n, (a, b, loud) in enumerate(spans):
            path = os.path.join(folder, "c%05d.wav" % n)
            cuts.append((path, cut_wav(wav, path, a, b, even=True)))
            if loud < SILENT_PEAK:
                with open(path + ".json", "w") as f:
                    json.dump({"transcription": []}, f)
    except (OSError, EOFError, ValueError, wave.Error) as e:
        return None, "could not cut the sound: %s" % e

    def left():
        return [path for path, _at in cuts if _cut_answer(path) is None]

    def heard(line):
        if progress_percent(line) is not None:
            done = sum(1 for name in os.listdir(folder) if name.endswith(".wav.json"))
            on_progress(int(100.0 * done / max(1, len(cuts))))

    marks = DTW_PRESET
    while left():
        # ONE CUT CAN BREAK WHISPER (MEASURED 2026-12-28, whisper.cpp 1.9.4: its DTW filter aborts
        # the process on a line under 0.15 s long). The cut it stopped on is heard by itself
        # without the marks, so its words take their offsets, and the rest goes on.
        before = left()
        ask = (lambda: left()) if marks else (lambda: left()[:1])
        if not marks:
            open(before[0] + ".plain", "w").close()
        try:
            r = _listen(lambda: build_transcribe_command(whisper, model, ask(), None, language,
                                                         dtw_preset=marks, threads=threads,
                                                         max_context=0),
                        timeout=timeout, abort=abort,
                        on_line=heard if on_progress is not None else None)
        except (subprocess.SubprocessError, OSError) as e:
            return None, "whisper failed to start: %s" % e
        if r.aborted:
            return None, cancel.REASON
        if r.returncode == 0 and marks:
            break
        if marks is None and left() == before:
            return None, "whisper failed: " + "\n".join((r.stderr or "").splitlines()[-4:])
        marks = None if marks else DTW_PRESET
    answers = [(_cut_answer(path), at) for path, at in cuts]
    silent = sum(1 for doc, _at in answers if doc is None)
    if silent or not answers:
        return None, "whisper gave no answer for %d of %d cuts of the film" % (silent, len(cuts))
    doc = {"result": answers[0][0].get("result"),
           "cuts": [[round(a, 1), round(b, 1)] for a, b, _loud in spans],
           "transcription": [_on_the_films_clock(seg, at) for got, at in answers
                             for seg in got["transcription"]]}
    try:
        with open(out_prefix + ".json.part", "w") as f:
            json.dump(doc, f)
        os.replace(out_prefix + ".json.part", out_prefix + ".json")
    except OSError as e:
        return None, "the transcript could not be written: %s" % e
    # LOOPS COME OUT BEFORE THE WORDS GO IN — leaving them in risks muting audio that never contained
    # the word the transcript claims it did. (pass1 re-reads the words with words_from_doc once the
    # subtitles are known, so a copy the subtitles corroborate is kept.)
    doc, dropped, phrases = drop_hallucinated_loops(doc)
    tokens = parse_tokens(doc)
    # Asked of the cuts that were heard with the marks. No word at all is no transcript of a film, but a
    # few places where nobody speaks are an answer: the last listen hears a cut again whose one word it
    # had muted, and that stopped the film (found 2026-12-29).
    marked = parse_tokens({"transcription": [seg for (got, _at), (path, _off) in zip(answers, cuts)
                                             if not os.path.exists(path + ".plain")
                                             for seg in got["transcription"]]})
    why = "%d tokens" % len(tokens)
    if marked or (only is None and not tokens):
        ok, why = require_dtw(marked)
        if not ok:
            return None, why
    shutil.rmtree(folder, ignore_errors=True)
    if on_progress is not None:
        on_progress(100)
    if dropped:
        why = ("%s; dropped %d looped segment(s) (%s)"
               % (why, dropped, ", ".join("%dx %r" % (n, p[:32]) for p, n in phrases[:3])))
    return words_from_tokens(tokens), why


def _apart(cuts):
    """PURE. The cuts as runs in which none overlaps another: a line heard in two cuts of one run is taken
    for a loop (drop_hallucinated_loops), and comes out."""
    runs = []
    for a, b in sorted(cuts):
        run = next((r for r in runs if r[-1][1] <= a), None)
        if run is None:
            runs.append([[a, b]])
        else:
            run.append([a, b])
    return runs


def hear_cuts(wav, cuts, prefix, abort=None, listen=None):
    """([the words that start in it] for each of `cuts`, why), or (None, why) when a listen failed.
    They may overlap: every run of whisper takes the ones that do not (_apart). What was heard is kept at
    `prefix`.json, and asked again for the same cuts of the same sound it is read."""
    cuts = [[float(a), float(b)] for a, b in cuts]
    if not cuts:
        return [], "nothing to hear"
    ident = {"rev": CUT_REV, "wav": _file_identity(wav), "model": _file_identity(DEFAULT_MODEL), "cuts": cuts}
    try:
        with open(prefix + ".json") as f:
            kept = json.load(f)
        if kept["ident"] == ident:
            return kept["heard"], "heard before"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    heard = {}
    for n, run in enumerate(_apart(cuts)):
        words, why = (listen or transcribe)(wav, "%s-%d" % (prefix, n), only=run, abort=abort)
        if words is None:
            return None, why
        for a, b in run:
            heard[(a, b)] = [w for w in words if a <= float(w["start_cs"]) < b]
    out = [heard[(a, b)] for a, b in cuts]
    try:
        with open(prefix + ".json.part", "w") as f:
            json.dump({"ident": ident, "heard": out}, f)
        os.replace(prefix + ".json.part", prefix + ".json")
    except OSError:
        pass                            # heard again next time
    return out, "%d cut(s)" % len(cuts)


def legacy_words_from_doc(doc, max_repeats=MAX_SEGMENT_REPEATS):
    """(words, dropped) under the loop rule films were scanned with BEFORE 2026-10-07 — a line counted
    across the whole film, every copy dropped. Kept for exactly one reason: an innuendo mute stores the
    WORD INDICES it covered, and a film scanned before the new rule (no words.json) must keep reading
    the same list, or its Transcript tab marks the wrong words (review 2026-10-07: only 58 of 4,391
    indices named the same word in both lists on Drive)."""
    segs = list((doc or {}).get("transcription") or [])
    counts = {}
    for seg in segs:
        k = _loop_key(seg.get("text"))
        if k:
            counts[k] = counts.get(k, 0) + 1
    kept = [seg for seg in segs if counts.get(_loop_key(seg.get("text")), 0) <= max_repeats]
    out = dict(doc or {})
    out["transcription"] = kept
    return words_from_tokens(parse_tokens(out)), len(segs) - len(kept)


def words_from_doc(doc, keep=None):
    """(words, dropped). Words from a whisper -ojf document with loop copies removed — THE way every
    reader turns a transcript into words (pass1, the Transcript tab, regroup), so they all agree on
    which words exist. `keep` is drop_hallucinated_loops' override (the subtitle corroboration)."""
    doc, dropped, _phrases = drop_hallucinated_loops(doc, keep=keep)
    return words_from_tokens(parse_tokens(doc)), dropped


# Whisper learnt from captions, and over a quiet stretch it writes the credit that ended them. None of
# these is ever said in a film.
_CREDIT = re.compile(r"\b(?:transcription|transcribed|subtitles?|captions?|captioning) by (?:the )?"
                     r"(?:castingwords|amara\.org(?: community)?)\S*|"
                     r"\bfor more information,? (?:please )?visit www\.\S+", re.I)


def without_credits(words):
    """PURE. The words without the credits whisper makes up (_CREDIT)."""
    at, text = [], ""
    for w in words or []:
        t = " ".join(str(w.get("text") or "").split())
        at.append((len(text), len(text) + len(t)))
        text += t + " "
    out = [m.span() for m in _CREDIT.finditer(text)]
    return [w for w, (a, b) in zip(words or [], at) if not any(a < y and b > x for x, y in out)]


# A LOOPED STRETCH IS RE-HEARD, NOT JUST DELETED (2026-10-07). Dropping loop copies stops a mute on
# audio that never held the word — but where Whisper looped OVER real dialogue, the dialogue was never
# transcribed at all. On Drive (2011) that left 26 minutes of the film with no words even after the
# cluster fix: 40.8-46.2 min kept 11 words where the subtitles carry 206. The same stretch heard again
# on its own with the decoder's context reset (-mc 0) came back as 214 words, 38 distinct lines and no
# loop, in 14 s. Each looped stretch is re-heard that way and its words replace whatever was there.
LOOP_REGION_PAD_CS = 100        # heard with a little either side, so the first and last words are whole
LOOP_REGION_EDGE_CS = 30        # of which this much may still hold a word of the stretch
LOOP_REGION_MERGE_CS = 500      # stretches this close are heard as one
LOOP_REGION_MAX_CS = 60000      # longest single window handed to whisper (10 min)


def loop_regions(segs, clusters, stacks=()):
    """PURE. [(start_cs, end_cs)] covering each loop cluster from its head to its last copy, and each
    of `stacks` (stacked_runs), merged where they come close and split where longer than
    LOOP_REGION_MAX_CS."""
    spans = [(float(a), float(b)) for a, b in stacks]
    for _key, cluster in clusters or []:
        spans.append((_seg_cs(segs[cluster[0]]), _seg_cs(segs[cluster[-1]], end=True)))
    spans.sort()
    merged = []
    for a, b in spans:
        a = max(0.0, a)
        if merged and a <= merged[-1][1] + LOOP_REGION_MERGE_CS:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    out = []
    for a, b in merged:
        while b - a > LOOP_REGION_MAX_CS:
            out.append((a, a + LOOP_REGION_MAX_CS))
            a += LOOP_REGION_MAX_CS
        out.append((a, b))
    return out


def _mid(w):
    return (float(w["start_cs"]) + float(w["end_cs"])) / 2.0


def _same_word(a, b):
    def bare(w):
        return "".join(c for c in str(w.get("text") or "").lower() if c.isalnum())
    return bare(a) == bare(b) and abs(_mid(a) - _mid(b)) <= LOOP_REGION_PAD_CS


def repair_loops(doc, wav, work_prefix, keep=None, transcribe=None, abort=None, on_region=None):
    """(words, report). The transcript's words with every looped stretch heard again (see
    LOOP_REGION_PAD_CS), and every stretch whose words were put on one instant (stacked_runs). Regions come from the loop clusters BEFORE `keep` rescues any copy, so a copy
    the subtitles vouched for is re-heard with the rest of its stretch rather than left to merge with
    the head into one long mute (review 2026-10-07); `keep` only matters where a re-hearing fails, and
    then the filtered words — with the rescued copies — stand. `transcribe` is injectable for tests."""
    transcribe = transcribe or transcribe_window
    segs = list((doc or {}).get("transcription") or [])
    clusters = loop_clusters(segs)
    words, dropped = words_from_doc(doc, keep=keep)
    # Of what is left once the copies are out: a loop is mostly stacks, and is a region already.
    stacks = stacked_runs(parse_tokens(drop_hallucinated_loops(doc)[0]))
    regions = loop_regions(segs, clusters, stacks)
    report = {"dropped": dropped, "regions": len(regions), "stacked": len(stacks), "reheard": 0, "failed": 0,
              "words_before": len(words), "seconds": 0.0}
    if not regions:
        words = without_credits(words)
        report["words_after"] = len(words)
        return words, report
    import time as _t
    t0 = _t.time()
    for n, (a, b) in enumerate(regions):
        if cancel.stopped(abort):
            break
        got, _why = transcribe(wav, max(0.0, a - LOOP_REGION_PAD_CS), b + LOOP_REGION_PAD_CS,
                               "%s.loop%02d" % (work_prefix, n), max_context=0, abort=abort)
        if on_region:
            on_region(n + 1, len(regions))
        if not got:
            report["failed"] += 1
            continue
        # ONLY INSIDE THE STRETCH: what is heard in the padding was heard well the first time. By
        # midpoint. Two hearings never put a word at quite the same place, so one just past the
        # edge is taken too, unless it is the word that is still there.
        words = [w for w in words if not (a <= _mid(w) < b)]
        near = [w for w in words if a - LOOP_REGION_PAD_CS <= _mid(w) < b + LOOP_REGION_PAD_CS]
        words += [w for w in got if a - LOOP_REGION_EDGE_CS <= _mid(w) < b + LOOP_REGION_EDGE_CS
                  and (a <= _mid(w) < b
                       or not any(_same_word(w, x) for x in near))]
        report["reheard"] += 1
    words = without_credits(sorted(words, key=lambda w: float(w["start_cs"])))
    report["words_after"] = len(words)
    report["seconds"] = round(_t.time() - t0, 1)
    return words, report


def cut_wav(src, dst, start_cs, end_cs, even=False):
    """Copy [start_cs, end_cs) of a 16-bit PCM WAV to `dst` (standard library `wave`). Returns the
    true start in cs (clamped at 0) — the offset to add back to every word time read from the cut.
    `even` brings the cut to the same loudness as any other (EVEN_PEAK). Past the sound's end it is empty."""
    with wave.open(src, "rb") as r:
        rate, n = r.getframerate(), r.getnframes()
        a = min(n, max(0, int(float(start_cs) / 100.0 * rate)))
        b = min(n, max(a + 1, int(float(end_cs) / 100.0 * rate)))
        r.setpos(a)
        data = r.readframes(b - a)
        params = r.getparams()
    if even:
        import numpy as np
        x = np.frombuffer(data, dtype="<i2").astype(np.float64)
        gain = min(EVEN_MOST, EVEN_PEAK / max(1.0, float(np.abs(x).max()) if len(x) else 1.0))
        data = np.round(x * gain).astype("<i2").tobytes()
    tmp = dst + ".part"
    with wave.open(tmp, "wb") as w:
        w.setparams(params)
        w.writeframes(data)
    os.replace(tmp, dst)
    return a * 100.0 / rate


# A STRETCH HEARD ONCE IS NOT HEARD AGAIN (2026-12-28; a film should take less processing).
# MEASURED on the Ally: every Start of a film that was already scanned heard
# the same looped stretches (15 on Drive), the same subtitle lines and the same unheard marked
# words again, 4 to 14 minutes a time, and got the answer it had. The film's WAV does not
# change between runs, so what whisper said of a stretch is kept beside the scan
# (`subs/windows.json`) under everything that decides it: the stretch, the prompt, the context
# flag, and (the file's identity) the WAV, the model and the whisper binary. Kept RAW, as
# whisper wrote it: the loop filter and the word timing are applied to it afresh each time, so
# a change to either needs no new listen. A failed or cancelled listen is never kept.
# Bump WINDOW_REV when the command that asks, or the sound it is asked about, changes.
WINDOW_REV = 2


def window_key(start_cs, end_cs, prompt, max_context, language="en", dtw_preset=DTW_PRESET):
    """PURE. One stretch as whisper is asked about it (build_transcribe_command's inputs)."""
    return "%.1f|%.1f|%s|%s|%s|%s" % (
        float(start_cs), float(end_cs), "" if max_context is None else int(max_context),
        language, dtw_preset, str(prompt or "")[:400])


def _file_identity(path):
    try:
        st = os.stat(path)
        return [os.path.basename(path), int(st.st_size), int(st.st_mtime)]
    except (OSError, TypeError):
        return [os.path.basename(str(path or "")), None, None]


class WindowMemory(object):
    """What whisper said of each stretch of ONE WAV, on disk beside the scan. Another WAV,
    model or whisper binary starts it from nothing; a file that cannot be read is an empty
    one, and one that cannot be written only costs the next run its listens."""

    def __init__(self, path, wav, model=DEFAULT_MODEL, whisper=WHISPER):
        self.path = path
        self.ident = {"rev": WINDOW_REV, "wav": _file_identity(wav),
                      "model": _file_identity(model), "whisper": _file_identity(whisper)}
        self.windows = {}
        try:
            with open(path) as f:
                doc = json.load(f)
            if doc.get("ident") == self.ident and isinstance(doc.get("windows"), dict):
                self.windows = doc["windows"]
        except (OSError, ValueError, AttributeError):
            pass

    def get(self, key):
        """(whisper's document, the cut's offset in cs) or None."""
        kept = self.windows.get(key)
        if not isinstance(kept, dict) or not isinstance(kept.get("doc"), dict):
            return None
        try:
            return json.loads(json.dumps(kept["doc"])), float(kept.get("offset") or 0.0)
        except (TypeError, ValueError):
            return None

    def put(self, key, doc, offset):
        self.windows[key] = {"doc": doc, "offset": float(offset)}
        try:
            folder = os.path.dirname(self.path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            tmp = self.path + ".part"
            with open(tmp, "w") as f:
                json.dump({"ident": self.ident, "windows": self.windows}, f)
            os.replace(tmp, self.path)
        except (OSError, TypeError, ValueError):
            pass


def remembering(path, wav, model=DEFAULT_MODEL, whisper=WHISPER):
    """transcribe_window for ONE film's WAV, with the memory at `path` behind it. A call for
    any other WAV is heard and not remembered: the memory is that file's."""
    memory = WindowMemory(path, wav, model, whisper)

    def hear(wav_, start_cs, end_cs, work_prefix, **kw):
        kw.setdefault("model", model)
        kw.setdefault("whisper", whisper)
        same = os.path.abspath(str(wav_)) == os.path.abspath(str(wav))
        return transcribe_window(wav_, start_cs, end_cs, work_prefix,
                                 memory=memory if same else None, **kw)
    return hear


def transcribe_window(wav, start_cs, end_cs, work_prefix, prompt=None, model=DEFAULT_MODEL,
                      whisper=WHISPER, timeout=600, abort=None, max_context=None, memory=None):
    """(words, reason) for a short stretch of the film's WAV, with times on the FILM's clock.

    Used to pin down a word the subtitles carry and the full transcript missed: a few seconds heard on
    their own, primed with the cue's text, come back with word-level DTW timing — the same timing every
    other mute is cut from — instead of a position guessed from the cue.

    `memory` is a WindowMemory of this WAV: a stretch it holds is not heard again."""
    key = window_key(start_cs, end_cs, prompt, max_context) if memory is not None else None
    kept = memory.get(key) if memory is not None else None
    if kept is not None:
        raw, offset = kept
    else:
        if not os.path.exists(model):
            return None, "whisper model not found at %s" % model
        cut = work_prefix + ".wav"
        try:
            offset = cut_wav(wav, cut, start_cs, end_cs, even=True)
            with wave.open(cut, "rb") as f:
                if not f.getnframes():
                    return [], "the sound has ended there"
            # whisper leaves no answer to a sound it cannot read, and ends well: what an earlier run left
            # under this name is another stretch's.
            if os.path.exists(work_prefix + ".json"):
                os.remove(work_prefix + ".json")
        except (OSError, EOFError, wave.Error) as e:
            return None, "could not cut the window: %s" % e
        cmd = build_transcribe_command(whisper, model, cut, work_prefix, prompt=prompt,
                                       max_context=max_context)
        try:
            r = _listen(cmd, timeout=timeout, abort=abort)
        except (subprocess.SubprocessError, OSError) as e:
            return None, "whisper failed to start: %s" % e
        if r.aborted:
            return None, cancel.REASON
        if r.returncode != 0:
            return None, "whisper failed on the window"
        try:
            with open(work_prefix + ".json") as f:
                raw = json.load(f)
        except (OSError, ValueError) as e:
            return None, "window json unreadable: %s" % e
    # THE SAME LOOP FILTER as the full transcript (review 2026-10-07): a re-hearing over music can loop
    # again, and its copies went straight into the film's words as "heard".
    doc, dropped, _phrases = drop_hallucinated_loops(json.loads(json.dumps(raw))
                                                     if memory is not None else raw)
    tokens = parse_tokens(doc)
    ok, why = require_dtw(tokens)
    if not ok:
        return None, why
    if memory is not None and kept is None:
        memory.put(key, raw, offset)
    words = words_from_tokens(tokens)
    for w in words:
        w["start_cs"] = float(w["start_cs"]) + offset
        w["end_cs"] = float(w["end_cs"]) + offset
        if w.get("mark_cs") is not None:
            w["mark_cs"] = float(w["mark_cs"]) + offset
    return words, "%d word(s)%s%s" % (len(words),
                                      ("; dropped %d looped" % dropped) if dropped else "",
                                      "; remembered from an earlier listen" if kept is not None else "")


def merge_spans(spans, gap_cs=0.0):
    """PURE. Merge overlapping or near-touching mute ranges into the minimum covering set.

    Padded spans routinely overlap — "Jesus Christ" measured 0-43 and 20-120 cs — and handing an
    audio filter two overlapping enable ranges produces redundant work and, on some chains, a
    click at the seam. `gap_cs` also closes tiny holes between consecutive flagged words, where
    un-muting for two centiseconds would be audible as a chirp rather than as speech."""
    ordered = sorted((float(a), float(b)) for a, b in (spans or []) if b >= a)
    out = []
    for lo, hi in ordered:
        if out and lo <= out[-1][1] + gap_cs:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def spans_to_frames(spans, rate, start_time=0.0):
    """PURE. Centisecond mute ranges -> inclusive [start_frame, end_frame] pairs.

    Rounds OUTWARD (floor the start, ceil the end) so a mute never lands one frame short of the
    syllable it exists to cover.

    `start_time` is the VIDEO stream's container start, subtracted because a transcript timestamp is
    on the audio clock and a frame number is on the picture clock. The two are not the same clock: a
    container can start its video at 0.005 s while its audio starts at 0, and on a release whose audio
    started 3.000 s late every mute in the film landed 72 frames away from its word. shots.parse_cuts
    already takes the same term for the same reason — this had simply never been given it."""
    import math
    from fractions import Fraction
    r = timing.parse_rate(rate)
    if r is None:
        return []
    shift = Fraction(str(start_time or 0)) * 100    # to centiseconds, exactly
    out = []
    for lo, hi in spans or []:
        a = int(math.floor(float((Fraction(str(lo)) - shift) / 100 * r)))
        b = int(math.ceil(float((Fraction(str(hi)) - shift) / 100 * r)))
        out.append((max(0, a), max(0, b)))
    return out
