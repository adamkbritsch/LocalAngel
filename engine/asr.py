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
import subprocess

import cancel
import card
import procs
import timing
import versions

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


def build_transcribe_command(whisper, model, wav, out_prefix, language="en",
                             dtw_preset=DTW_PRESET, threads=None, prompt=None, max_context=None):
    """PURE. `-nfa` is NOT optional — see the module docstring. `-ojf` gives the full JSON with
    per-token t_dtw; plain `-oj` does not. `prompt` primes the decoder (the subtitle refinement
    passes the cue's text, so a short window is heard as the line the subtitles say it is)."""
    cmd = [whisper, "-m", model, "-f", wav,
           "-dtw", dtw_preset,
           "-nfa",                      # MANDATORY with -dtw: flash attention silently kills t_dtw
           # -pp: how far it has got, a line on stderr every few percent (progress_percent).
           # MEASURED 2026-12-27 on whisper.cpp 1.9.x: -np silences the log and leaves these.
           "-ojf", "-np", "-pp", "-l", language, "-of", out_prefix]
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


def words_from_tokens(tokens):
    """PURE. Merge sub-word tokens into words with a conservative [start_cs, end_cs].

    whisper's BPE splits words, and a leading space marks a word start. Timing takes the UNION of
    both signals available per token: the segment offsets (milliseconds) and t_dtw (centiseconds).
    MEASURED: t_dtw sits ~20-30 ms after offsets.to, i.e. it marks roughly the token END, so
    neither alone is a reliable span. The union over-covers, which is the correct bias for a mute."""
    words, cur = [], None
    prev_dtw = 0
    for text, dtw, off_from, off_to, prob in tokens:
        starts_word = text.startswith(" ") or cur is None
        lo_ms = off_from if off_from is not None else None
        hi_ms = off_to if off_to is not None else None
        d_cs = dtw if (dtw is not None and dtw >= 0) else None

        # Candidate bounds in centiseconds, from whichever signals exist.
        lo = []
        hi = []
        if lo_ms is not None:
            lo.append(lo_ms / 10.0)
        if hi_ms is not None:
            hi.append(hi_ms / 10.0)
        if d_cs is not None:
            hi.append(float(d_cs))
            lo.append(float(prev_dtw))
        if d_cs is not None:
            prev_dtw = d_cs

        if starts_word and cur is not None:
            words.append(cur)
            cur = None
        if cur is None:
            cur = {"text": text.strip(),
                   "start_cs": min(lo) if lo else 0.0,
                   "end_cs": max(hi) if hi else 0.0,
                   "prob": prob}
        else:
            cur["text"] += text
            if lo:
                cur["start_cs"] = min(cur["start_cs"], min(lo))
            if hi:
                cur["end_cs"] = max(cur["end_cs"], max(hi))
    if cur is not None:
        words.append(cur)
    for w in words:
        w["text"] = (w["text"] or "").strip()
        if w["end_cs"] < w["start_cs"]:
            w["end_cs"] = w["start_cs"]
    return [w for w in words if w["text"]]


def mute_span_cs(word, pad_before=PAD_BEFORE_CS, pad_after=PAD_AFTER_CS, cap=MAX_WORD_CS):
    """PURE. A word's padded mute range in centiseconds, clamped at zero and capped in length.

    THE CAP IS NOT TIDINESS. On Werewolf by Night (2022), in a passage of Italian dialogue where the
    English model was struggling, DTW returned "Oh," spanning 27.2 seconds, "my" 14.5 and "God."
    15.0 — all overlapping each other, while the words on either side were a sane two seconds. The
    flagged word was "God.", and muting it as timed would have silenced fifteen seconds of film for
    one syllable, taking the dialogue around it with it.

    Anchored at the START rather than centred or scaled. A word begins when the aligner says it
    begins — the start timestamps in that passage were ordered correctly and plausible — and it is
    the END that drifts, because DTW stretches an uncertain alignment forward into the next
    confident anchor. Clamping forward keeps the muted region over the word that was actually
    spoken.

    Capping can only ever mute LESS than the timestamps claim, so the risk it carries is leaving the
    tail of a genuinely long word audible, at 2.5 seconds. The risk it removes is silencing whole
    conversations."""
    start = float(word["start_cs"])
    end = float(word["end_cs"])
    if cap and end - start > cap:
        end = start + cap
    return (max(0.0, start - pad_before), end + pad_after)


def over_long_words(words, cap=MAX_WORD_CS):
    """PURE. The words whose timing exceeds the cap — an alignment-quality signal, not a fault.

    Reported so a film whose transcript is largely mis-timed can be recognised as such, rather than
    quietly producing mutes that are individually plausible and collectively wrong."""
    return [w for w in (words or [])
            if float(w.get("end_cs") or 0) - float(w.get("start_cs") or 0) > cap]


def _listen(cmd, timeout=None, abort=None, on_line=None):
    """Run one whisper command to its end: a procs.Result, or raises as run_capture does.

    ENDED FOR A LOCAL AI SESSION, AND RUN AGAIN AFTER IT (2026-12-28, promised to the Ally's
    chat). whisper keeps the speech model in the same 15 GB the chat's model answers from:
    frozen by the pause it still held 1.9 GB, and the chat stopped mid-answer. Nothing of an
    ended run is kept (whisper.cpp writes its answer once, at the end), so it starts over.
    card.take is asked for the wait alone: on the Ally whisper runs on the handheld's own chip,
    not on the card the lock is for."""
    while True:
        hold, why = card.take(0, abort=abort, patience=0, free=lambda: None)
        if hold is not None:
            hold.release()
        elif why == cancel.REASON:
            return procs.Result(None, "", "", aborted=True)
        r = procs.run_capture(cmd, timeout=timeout, abort=abort, on_line=on_line, card=True)
        if not r.gave_way:
            return r


def transcribe(wav, out_prefix, model=DEFAULT_MODEL, whisper=WHISPER,
               language="en", threads=None, timeout=None, abort=None, on_progress=None):
    """Run whisper.cpp. Returns (words, reason); words is None on failure.

    `on_progress(percent)` is called as whisper reports how far it has got. Live-caught
    2026-12-27: on the Ally the model runs on the handheld's own graphics chip and a film took
    over a quarter of an hour with nothing on the page to say it was moving.

    `abort` is a threading.Event; a cancelled transcription reports cancel.REASON so the caller can
    tell "this film left the queue" from "whisper refused this audio".

    Fails loudly when the DTW timestamps are missing rather than returning untimed words that
    would silently produce wrong mute ranges."""
    if not os.path.exists(model):
        return None, "whisper model not found at %s" % model
    cmd = build_transcribe_command(whisper, model, wav, out_prefix, language, threads=threads)
    heard = None
    if on_progress is not None:
        def heard(line):
            pct = progress_percent(line)
            if pct is not None:
                on_progress(pct)
    try:
        r = _listen(cmd, timeout=timeout, abort=abort, on_line=heard)
    except (subprocess.SubprocessError, OSError) as e:
        return None, "whisper failed to start: %s" % e
    if r.aborted:
        return None, cancel.REASON
    if r.returncode != 0:
        return None, "whisper failed: " + "\n".join((r.stderr or "").splitlines()[-4:])
    path = out_prefix + ".json"
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        return None, "whisper json unreadable: %s" % e
    # LOOPS COME OUT BEFORE THE WORDS GO IN — leaving them in risks muting audio that never contained
    # the word the transcript claims it did. (pass1 re-reads the words with words_from_doc once the
    # subtitles are known, so a copy the subtitles corroborate is kept.)
    doc, dropped, phrases = drop_hallucinated_loops(doc)
    tokens = parse_tokens(doc)
    ok, why = require_dtw(tokens)
    if not ok:
        return None, why
    if dropped:
        why = ("%s; dropped %d looped segment(s) (%s)"
               % (why, dropped, ", ".join("%dx %r" % (n, p[:32]) for p, n in phrases[:3])))
    return words_from_tokens(tokens), why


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


# A LOOPED STRETCH IS RE-HEARD, NOT JUST DELETED (2026-10-07). Dropping loop copies stops a mute on
# audio that never held the word — but where Whisper looped OVER real dialogue, the dialogue was never
# transcribed at all. On Drive (2011) that left 26 minutes of the film with no words even after the
# cluster fix: 40.8-46.2 min kept 11 words where the subtitles carry 206. The same stretch heard again
# on its own with the decoder's context reset (-mc 0) came back as 214 words, 38 distinct lines and no
# loop, in 14 s. Each looped stretch is re-heard that way and its words replace whatever was there.
LOOP_REGION_PAD_CS = 100        # a little either side, so the first and last words are whole
LOOP_REGION_MERGE_CS = 500      # stretches this close are heard as one
LOOP_REGION_MAX_CS = 60000      # longest single window handed to whisper (10 min)


def loop_regions(segs, clusters):
    """PURE. [(start_cs, end_cs)] covering each loop cluster from its head to its last copy, padded,
    merged where they touch and split where longer than LOOP_REGION_MAX_CS."""
    spans = []
    for _key, cluster in clusters or []:
        spans.append((_seg_cs(segs[cluster[0]]) - LOOP_REGION_PAD_CS,
                      _seg_cs(segs[cluster[-1]], end=True) + LOOP_REGION_PAD_CS))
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


def repair_loops(doc, wav, work_prefix, keep=None, transcribe=None, abort=None, on_region=None):
    """(words, report). The transcript's words with every looped stretch heard again (see
    LOOP_REGION_PAD_CS). Regions come from the loop clusters BEFORE `keep` rescues any copy, so a copy
    the subtitles vouched for is re-heard with the rest of its stretch rather than left to merge with
    the head into one long mute (review 2026-10-07); `keep` only matters where a re-hearing fails, and
    then the filtered words — with the rescued copies — stand. `transcribe` is injectable for tests."""
    transcribe = transcribe or transcribe_window
    segs = list((doc or {}).get("transcription") or [])
    clusters = loop_clusters(segs)
    words, dropped = words_from_doc(doc, keep=keep)
    regions = loop_regions(segs, clusters)
    report = {"dropped": dropped, "regions": len(regions), "reheard": 0, "failed": 0,
              "words_before": len(words), "seconds": 0.0}
    if not regions:
        report["words_after"] = len(words)
        return words, report
    import time as _t
    t0 = _t.time()
    for n, (a, b) in enumerate(regions):
        if cancel.stopped(abort):
            break
        got, _why = transcribe(wav, a, b, "%s.loop%02d" % (work_prefix, n), max_context=0, abort=abort)
        if on_region:
            on_region(n + 1, len(regions))
        if not got:
            report["failed"] += 1
            continue
        # BY MIDPOINT: a word's start can reach back to the previous token's DTW time (the union in
        # words_from_tokens), which left the loop's kept head outside its own region and in the film.
        got = [w for w in got if a <= _mid(w) < b]
        words = [w for w in words if not (a <= _mid(w) < b)] + got
        report["reheard"] += 1
    words.sort(key=lambda w: float(w["start_cs"]))
    report["words_after"] = len(words)
    report["seconds"] = round(_t.time() - t0, 1)
    return words, report


def cut_wav(src, dst, start_cs, end_cs):
    """Copy [start_cs, end_cs) of a PCM WAV to `dst` (standard library `wave`). Returns the true start
    in cs (clamped at 0) — the offset to add back to every word time read from the cut."""
    import wave
    with wave.open(src, "rb") as r:
        rate, n = r.getframerate(), r.getnframes()
        a = max(0, int(float(start_cs) / 100.0 * rate))
        b = min(n, max(a + 1, int(float(end_cs) / 100.0 * rate)))
        r.setpos(a)
        data = r.readframes(b - a)
        params = r.getparams()
    tmp = dst + ".part"
    with wave.open(tmp, "wb") as w:
        w.setparams(params)
        w.writeframes(data)
    os.replace(tmp, dst)
    return a * 100.0 / rate


# A STRETCH HEARD ONCE IS NOT HEARD AGAIN (2026-12-28; user, 2026-12-27: "see if you can get the
# processing down"). MEASURED on the Ally: every Start of a film that was already scanned heard
# the same looped stretches (15 on Drive), the same subtitle lines and the same unheard marked
# words again, 4 to 14 minutes a time, and got the answer it had. The film's WAV does not
# change between runs, so what whisper said of a stretch is kept beside the scan
# (`subs/windows.json`) under everything that decides it: the stretch, the prompt, the context
# flag, and (the file's identity) the WAV, the model and the whisper binary. Kept RAW, as
# whisper wrote it: the loop filter and the word timing are applied to it afresh each time, so
# a change to either needs no new listen. A failed or cancelled listen is never kept.
# Bump WINDOW_REV when the command that asks changes.
WINDOW_REV = 1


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
            offset = cut_wav(wav, cut, start_cs, end_cs)
        except (OSError, EOFError) as e:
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
