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
import subprocess

import cancel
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
                             dtw_preset=DTW_PRESET, threads=None):
    """PURE. `-nfa` is NOT optional — see the module docstring. `-ojf` gives the full JSON with
    per-token t_dtw; plain `-oj` does not."""
    cmd = [whisper, "-m", model, "-f", wav,
           "-dtw", dtw_preset,
           "-nfa",                      # MANDATORY with -dtw: flash attention silently kills t_dtw
           "-ojf", "-np", "-l", language, "-of", out_prefix]
    if threads:
        cmd += ["-t", str(threads)]
    return cmd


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


def drop_hallucinated_loops(doc, max_repeats=MAX_SEGMENT_REPEATS):
    """(doc, dropped, phrases) with looped segments removed. The input is not modified.

    WHY THIS IS SAFE, and it is the whole argument for doing it at all: a looped segment's words
    were never spoken, so removing them cannot lose a real word. What it prevents is the mirror —
    muting audio that never contained the word the transcript claims. On a film that opens on
    ninety seconds of music, Whisper wrote "We'll be right back." three times; had it written
    something profane instead, the filter would have silenced the score and called it an edit.

    A high threshold on purpose. Genuine dialogue does repeat — a chant, a refrain, a name called
    across a room — so four identical segments are kept and the fifth is where a line stops being
    speech and starts being a decoder that has lost the audio. The count is reported rather than
    swallowed, because a transcript that lost a third of itself is worth knowing about whichever
    direction the error ran."""
    segs = list((doc or {}).get("transcription") or [])
    counts = {}
    for seg in segs:
        k = _loop_key(seg.get("text"))
        if k:
            counts[k] = counts.get(k, 0) + 1
    looped = {k for k, n in counts.items() if n > max_repeats}
    if not looped:
        return doc, 0, []
    kept = [seg for seg in segs if _loop_key(seg.get("text")) not in looped]
    out = dict(doc or {})
    out["transcription"] = kept
    phrases = sorted(looped, key=lambda k: -counts[k])
    return out, len(segs) - len(kept), [(p, counts[p]) for p in phrases]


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


def transcribe(wav, out_prefix, model=DEFAULT_MODEL, whisper=WHISPER,
               language="en", threads=None, timeout=None, abort=None):
    """Run whisper.cpp. Returns (words, reason); words is None on failure.

    `abort` is a threading.Event; a cancelled transcription reports cancel.REASON so the caller can
    tell "this film left the queue" from "whisper refused this audio".

    Fails loudly when the DTW timestamps are missing rather than returning untimed words that
    would silently produce wrong mute ranges."""
    if not os.path.exists(model):
        return None, "whisper model not found at %s" % model
    cmd = build_transcribe_command(whisper, model, wav, out_prefix, language, threads=threads)
    try:
        r = procs.run_capture(cmd, timeout=timeout, abort=abort)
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
    # LOOPS COME OUT BEFORE THE WORDS GO IN. A hallucinated segment's words were never spoken, so
    # dropping them cannot lose a real one — and leaving them in risks muting audio that never
    # contained the word the transcript claims it did.
    doc, dropped, phrases = drop_hallucinated_loops(doc)
    tokens = parse_tokens(doc)
    ok, why = require_dtw(tokens)
    if not ok:
        return None, why
    if dropped:
        why = ("%s; dropped %d looped segment(s) (%s)"
               % (why, dropped, ", ".join("%dx %r" % (n, p[:32]) for p, n in phrases[:3])))
    return words_from_tokens(tokens), why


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
