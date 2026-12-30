#!/usr/bin/python3
"""Exactly where a listed word is said, so its mute takes the word and nothing else.

whisper says what is said and is loose about when (asr.words_from_tokens). worker/lib/run_align.py
is told the words round each listed one and finds their edges in the sound to about 0.05 s; when it
is lost it is seconds out and says so only by its score. So its answer is believed only where it is
sure AND lies where whisper's own mark says the word ends (`believe`), and the word then carries the
measured edges (`placed`) instead of whisper's. Every other word keeps whisper's time: this can fail
as a whole, or be missing on a machine, and the film is only muted a little wider."""
import json
import os

import asr
import procs
import slotfit
import worker

MODEL_DIR = os.path.expanduser("~/discretion/worker/aligner")
WEIGHTS = "model.safetensors"
# A line is the listed words with this much talk either side, as whisper wrote it.
CONTEXT_CS = 300
MARGIN_CS = 60
LINE_MAX_CS = 2000
# MEASURED 2026-12-28 on words that stand alone in Drive and Pulp Fiction (the sound itself says
# where those are), with asr.PLACED_BEFORE_CS and PLACED_AFTER_CS round them: at most 0.06 s of a
# word left out.
SURE = -2.0
END_BEFORE_MARK_CS = 40
END_AFTER_MARK_CS = 70
START_AFTER_MARK_CS = 10
LONGEST_CS = 150
# After a pause this long a word begins where its sound does (sound_begins), at most BACK_CS before the
# edge that was found.
PAUSE_CS = 50
BACK_CS = 60
AS_LOUD_DB = 15.0                       # a beginning is this much louder than what lies before it
STEP_CS = 2
TIMEOUT = 3600


def ask(words, lx, also=()):
    """PURE. (lines, which): the stretches of sound to look in, each with its words in order, and for
    every line [(the listed word's place in it, its index in `words`)]. `also`: words on no list that are looked for too."""
    maybe = {i for a, b in slotfit.marked_phrases([w.get("text") for w in words or []],
                                                  slotfit.ONLY_WHERE_MARKED) for i in (a, b)} | set(also)
    marked = [i for i, w in enumerate(words or [])
              if w.get("mark_cs") is not None and (i in maybe or lx.match(w.get("text")))]
    groups = []
    for i in marked:
        at = float(words[i]["mark_cs"])
        if groups and at - float(words[groups[-1][-1]]["mark_cs"]) <= 2 * CONTEXT_CS \
                and at - float(words[groups[-1][0]]["mark_cs"]) <= LINE_MAX_CS:
            groups[-1].append(i)
        else:
            groups.append([i])
    lines, which = [], []
    for g in groups:
        lo = float(words[g[0]]["mark_cs"]) - CONTEXT_CS
        hi = float(words[g[-1]]["mark_cs"]) + CONTEXT_CS
        a, b = g[0], g[-1]
        while a > 0 and float(words[a - 1]["start_cs"]) >= lo:
            a -= 1
        while b + 1 < len(words) and float(words[b + 1]["end_cs"]) <= hi:
            b += 1
        lines.append({"lo": max(0.0, float(words[a]["start_cs"]) - MARGIN_CS) / 100.0,
                      "hi": (float(words[b]["end_cs"]) + MARGIN_CS) / 100.0,
                      "words": [str(w["text"]).strip() for w in words[a:b + 1]]})
        which.append([(i - a, i) for i in g])
    return lines, which


def believe(word, got):
    """PURE. (start_cs, end_cs) of a word the aligner found, or None to keep whisper's."""
    try:
        a, b, score = float(got[0]) * 100.0, float(got[1]) * 100.0, float(got[2])
    except (TypeError, ValueError, IndexError):
        return None
    if word.get("mark_cs") is None:
        return None
    mark = float(word["mark_cs"])
    if score < SURE or not 0 < b - a <= LONGEST_CS or a > mark + START_AFTER_MARK_CS \
            or not mark - END_BEFORE_MARK_CS <= b <= mark + END_AFTER_MARK_CS:
        return None
    return round(a, 1), round(b, 1)


def sound_begins(wav, start_cs, end_cs, before_cs):
    """Where the sound of a word begins that was found at start_cs to end_cs, when that is earlier and the
    word before it ended at `before_cs`, a pause away; else None. The aligner can miss the front of a
    first word (Pulp Fiction 1:28:03, 0.46 s). Sound that is loud all the way back is something else's."""
    if start_cs - before_cs < PAUSE_CS:
        return None
    import wave
    import numpy as np
    try:
        lo = max(float(before_cs), float(start_cs) - BACK_CS, 0.0)
        with wave.open(wav, "rb") as r:
            rate, ch = r.getframerate(), r.getnchannels()
            r.setpos(int(lo / 100.0 * rate))
            x = np.frombuffer(r.readframes(int((end_cs - lo) / 100.0 * rate)), dtype="<i2").reshape(-1, ch)[:, 0]
        step = int(rate * STEP_CS / 100.0)
        x = x[:len(x) // step * step].astype("float64").reshape(-1, step)
        loud = 20.0 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1.0)
    except (OSError, EOFError, ValueError, wave.Error):
        return None
    at = int((start_cs - lo) / STEP_CS)
    if not 2 < at < len(loud):
        return None
    least, first = float(np.percentile(loud[at:], 80)) - AS_LOUD_DB, at
    for n in range(at - 1, -1, -1):
        if loud[n] >= least:
            first = n
        elif first - n >= 3:            # 0.06 s of quiet, not the gap inside a word
            return round(lo + first * STEP_CS, 1) if first < at else None
    return None


def _asked(lines, folder, model, listen, abort, on_progress, **more):
    """The worker's answer to `lines` (its whole document), or (None, why). Never raises."""
    if not os.path.exists(os.path.join(model, WEIGHTS)):
        return None, "the word aligner is not on this machine (worker/lib/fetch_aligner.py)"

    def told(line):
        kind, how_far = worker.parse_marker(line)
        if kind == "progress" and on_progress is not None:
            on_progress(*how_far)
    try:
        os.makedirs(folder, exist_ok=True)
        spec, out = os.path.join(folder, "ask.json"), os.path.join(folder, "found.json")
        if os.path.exists(out):
            os.remove(out)
        with open(spec, "w") as f:
            json.dump(dict(more, model=model, lines=lines), f)
        r = (listen or asr._listen)(worker.build_align_command(spec, out), timeout=TIMEOUT,
                                    abort=abort, on_stdout=told)
        if r.aborted or r.returncode != 0:
            errs = [p for k, p in map(worker.parse_marker, (r.stdout or "").splitlines())
                    if k == "error"]
            return None, errs[-1] if errs else "the word aligner exited %s" % r.returncode
        with open(out) as f:
            doc = json.load(f)
        if not isinstance(doc.get("lines"), list):
            return None, "the word aligner gave no answer"
        return doc, None
    except (OSError, ValueError, AttributeError, TypeError, procs.subprocess.SubprocessError) as e:
        return None, str(e)[:200]


def place(words, lx, wav, folder, model=MODEL_DIR, listen=None, abort=None, on_progress=None, also=()):
    """Mutates `words`: a listed word whose place is sure gets it as start_cs and end_cs, and
    `placed`; the words said beside it keep whisper's times and get theirs as `exact_cs`.
    {"asked", "placed", "why"}; never raises, and whatever goes wrong leaves whisper's. `also`: the places of words on no
    list that are muted too (subtitles.places_unsaid)."""
    lines, which = ask(words, lx, also)
    said = {"asked": sum(map(len, which)), "placed": 0, "why": None}
    if not lines:
        return said
    doc, said["why"] = _asked(lines, folder, model, listen, abort, on_progress, wav=wav)
    for row, mine in zip((doc or {}).get("lines") or [], which):
        first, listed = mine[0][1] - mine[0][0], {i for _k, i in mine}
        for i, got in enumerate(row if isinstance(row, list) else [], first):
            at = believe(words[i], got) if i < len(words) else None
            if at and i in listed:
                words[i].update(start_cs=at[0], end_cs=at[1], placed=True)
                said["placed"] += 1
            elif at:
                words[i]["exact_cs"] = list(at)
    for i in (i for mine in which for _k, i in mine if words[i].get("placed")):
        w, last = words[i], words[i - 1] if i else {}
        before = (last.get("exact_cs") or [0, last.get("end_cs") or 0.0])[1]
        at = sound_begins(wav, w["start_cs"], w["end_cs"], float(before))
        if at is not None:
            w["start_cs"] = at
    return said


# A take is a few seconds; a file longer than this is not one.
TAKE_MAX_S = 60.0


def times(takes, folder, model=MODEL_DIR, listen=None, abort=None, on_progress=None):
    """When each word and letter of FINISHED sound is said (docs/NEW-AUDIO.md: a video step has to
    close the lips on the b). `takes` = [{"wav": 16-bit mono at 16 kHz or a multiple of it (48),
    "text": what is said}]. (rows, why): a row a take, in order, seconds from its start:
    [{"text", "start", "end", "score", "letters": [[letter, start, end], ...]}, ...], or None. A
    score below SURE is a guess: the word is not said the way it is written, or not at all."""
    texts = [str(t.get("text") or "").split() for t in takes]
    mine = [i for i, words in enumerate(texts) if words]
    out = [None] * len(takes)
    if not mine:
        return out, None
    doc, why = _asked([{"wav": takes[i]["wav"], "lo": 0.0, "hi": TAKE_MAX_S, "words": texts[i]}
                       for i in mine], folder, model, listen, abort, on_progress, letters=True)
    doc = doc or {}
    rows, each = doc.get("lines") or [], doc.get("letters") or []
    for i, row, said in zip(mine, rows, each):
        if row and said and len(row) == len(said) == len(texts[i]):
            out[i] = [{"text": w, "start": a, "end": b, "score": s, "letters": l}
                      for w, (a, b, s), l in zip(texts[i], row, said)]
    return out, why
