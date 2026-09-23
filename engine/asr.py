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

import timing
import versions

WHISPER = versions.WHISPER_CLI
DEFAULT_MODEL = os.path.expanduser("~/discretion/worker/models/ggml-large-v3-turbo.bin")
DTW_PRESET = "large.v3.turbo"      # must match the model; whisper.cpp maps it to alignment heads

# Mute padding. Deliberately asymmetric and generous: a slightly long mute is unnoticeable, a
# leaked syllable is the whole failure.
PAD_BEFORE_CS = 8                  # 80 ms
PAD_AFTER_CS = 12                  # 120 ms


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


def mute_span_cs(word, pad_before=PAD_BEFORE_CS, pad_after=PAD_AFTER_CS):
    """PURE. A word's padded mute range in centiseconds, clamped at zero."""
    return (max(0.0, word["start_cs"] - pad_before), word["end_cs"] + pad_after)


def transcribe(wav, out_prefix, model=DEFAULT_MODEL, whisper=WHISPER,
               language="en", threads=None, timeout=None):
    """Run whisper.cpp. Returns (words, reason); words is None on failure.

    Fails loudly when the DTW timestamps are missing rather than returning untimed words that
    would silently produce wrong mute ranges."""
    if not os.path.exists(model):
        return None, "whisper model not found at %s" % model
    cmd = build_transcribe_command(whisper, model, wav, out_prefix, language, threads=threads)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as e:
        return None, "whisper failed to start: %s" % e
    if r.returncode != 0:
        return None, "whisper failed: " + "\n".join((r.stderr or "").splitlines()[-4:])
    path = out_prefix + ".json"
    try:
        with open(path) as f:
            doc = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        return None, "whisper json unreadable: %s" % e
    tokens = parse_tokens(doc)
    ok, why = require_dtw(tokens)
    if not ok:
        return None, why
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


def spans_to_frames(spans, rate):
    """PURE. Centisecond mute ranges -> inclusive [start_frame, end_frame] pairs.

    Rounds OUTWARD (floor the start, ceil the end) so a mute never lands one frame short of the
    syllable it exists to cover."""
    import math
    from fractions import Fraction
    r = timing.parse_rate(rate)
    if r is None:
        return []
    out = []
    for lo, hi in spans or []:
        a = int(math.floor(float(Fraction(str(lo)) / 100 * r)))
        b = int(math.ceil(float(Fraction(str(hi)) / 100 * r)))
        out.append((max(0, a), max(0, b)))
    return out
