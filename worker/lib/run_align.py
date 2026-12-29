"""Worker entry point: where, in a few seconds of the film's sound, is each word of a known text said?

Same seam as the other workers: files on disk plus line markers on stdout.
Markers: PROGRESS <n>/<total>, ERR <reason>.

WHY (2026-12-28). whisper says WHAT is said and is loose about WHEN: it marks about where a word
ends, and nothing about where it begins, so a muted word took about a second of silence with it.
This model is no use for what is said (it reads letters, and film sound is hard for it), but told
the words it finds their edges to about 0.05 s. MEASURED on words that stand alone in Drive and
Pulp Fiction. When it is lost it is seconds out, so it never has the last word: engine/wordplace.py
believes it only where it is sure AND whisper's own mark agrees.

THE MODEL IS A FOLDER IN THE REPO (worker/aligner, like worker/separator): wav2vec2-base-960h
(Facebook, Apache 2.0; Adam said yes to the download 2026-12-28). MODEL.json pins the revision and
every file's checksum, the weights (378 MB) are out of git and fetched once a machine
(fetch_aligner.py), and this never reaches the network.

Input (--spec): {"wav": 16-bit mono at 16 kHz or a multiple, "model": folder, "lines": [{"lo": s,
"hi": s, "words": [text, ...], "wav": this line's own file (optional)}], "letters": true to get
"letters" beside "lines": for every word [[letter, start_s, end_s], ...]}. Output (--out): {"schema", "lines": [[[start_s, end_s, score], ...] or
null, ...]}, seconds of the film. The score is how much worse the word's letters fit there than the
best letters would, per frame: 0 is certain, below about -2 it is guessing.
"""

import argparse
import json
import os
import sys
import wave

import numpy as np

SCHEMA = 1
RATE = 16000
FRAME_S = 0.02                      # the model answers fifty times a second
LEAST_S = 0.1                       # less sound than this is not asked about
BLANK, BAR = "<pad>", "|"
ANY = -1                            # a letter that may be any letter ("15": how it is said, who knows)
_NEVER = -1e18


def letters(words, vocab):
    """PURE. (letter ids, which word each belongs to), a bar (word -1) between words."""
    ids, own = [], []
    for k, word in enumerate(words):
        text = word.upper().replace("\u2019", "'")
        got = [vocab[c] for c in text if c in vocab and (c.isalpha() or c == "'")]
        if ids:
            ids.append(vocab[BAR])
            own.append(-1)
        for i in got or [ANY]:
            ids.append(i)
            own.append(k)
    return ids, own


def align(logp, ids, own, n, blank=0):
    """PURE. [(first frame, end frame, score, [(place in `ids`, first, end), ...])] for each of the
    `n` words, or None when there is not the room. The best way through "nothing, letter, nothing, letter ... nothing" (CTC), where what
    comes before the first letter and after the last may be anything at all: other people's words."""
    T, N = len(logp), len(ids)
    if N == 0 or T < N:
        return None
    best = np.delete(logp, blank, axis=1).max(1)
    letter = np.stack([best if i == ANY else logp[:, i] for i in ids], 1)
    free, nothing = logp.max(1), logp[:, blank]
    other = free - 1e-3                     # a frame that fits the word is the word's
    S = 2 * N + 1
    # The same letter twice in a row needs a "nothing" between.
    twice = np.zeros(S, bool)
    twice[3::2] = [ids[k] == ids[k - 1] for k in range(1, N)]
    skip = np.arange(S) % 2 == 1            # only a letter may follow a letter directly
    score = np.full(S, _NEVER)
    score[0] = 0.0
    came = np.zeros((T, S), np.int8)
    for t in range(T):
        here = np.empty(S)
        here[0::2], here[1::2] = nothing[t], letter[t]
        here[0] = here[-1] = other[t]
        stay = score
        step = np.concatenate([[_NEVER], score[:-1]])
        jump = np.where(skip & ~twice, np.concatenate([[_NEVER, _NEVER], score[:-2]]), _NEVER)
        ways = np.stack([stay, step, jump])
        came[t] = ways.argmax(0)
        score = ways.max(0) + here
    at = S - 1 if score[S - 1] >= score[S - 2] else S - 2
    if score[at] < _NEVER / 2:
        return None
    path = np.empty(T, int)
    for t in range(T - 1, -1, -1):
        path[t] = at
        at -= int(came[t][at])
    out = []
    for k in range(n):
        mine = [2 * i + 1 for i, o in enumerate(own) if o == k]
        on = np.flatnonzero((path >= mine[0]) & (path <= mine[-1]) & (path % 2 == 1))
        a, b = int(on[0]), int(on[-1]) + 1
        fit = float(np.mean([letter[t, (path[t] - 1) // 2] for t in on]))
        each = [(i, np.flatnonzero(path == i)) for i in mine]
        out.append((a, b, fit - float(np.mean(free[a:b])),
                    [((i - 1) // 2, int(f[0]), int(f[-1]) + 1) for i, f in each if len(f)]))
    return out


class Model(object):
    def __init__(self, folder, device="cpu"):
        import torch
        from transformers import Wav2Vec2ForCTC
        self.torch, self.device = torch, device
        self.net = Wav2Vec2ForCTC.from_pretrained(folder, use_safetensors=True,
                                                  local_files_only=True).eval().to(device)
        with open(os.path.join(folder, "vocab.json")) as f:
            self.vocab = json.load(f)

    def scores(self, x):
        """[frames, letters] log probabilities of a stretch of sound (float32)."""
        x = (x - x.mean()) / (x.std() + 1e-7)
        with self.torch.no_grad():
            y = self.net(self.torch.from_numpy(x)[None].to(self.device)).logits[0]
            return self.torch.log_softmax(y.float(), -1).cpu().numpy()


def to_rate(x, rate):
    """PURE. Sound at a whole multiple of the model's rate, brought down to it: what lies above half
    the new rate is taken out first, or it would fold down into the speech."""
    n = rate // RATE
    if n == 1:
        return x
    t = np.arange(-24 * n, 24 * n + 1)
    low = np.sinc(t * 0.92 / n) * np.hamming(len(t))
    return np.convolve(x, low / low.sum(), "same")[::n].astype(np.float32)


def run(spec, model, say, letter_times=None):
    """The rows (above). `letter_times`, a list, gets one entry a line: for each word its letters as
    [letter, start_s, end_s], or None. The model speaks up at a letter's onset: a letter lasts to
    about where the next one begins."""
    rows, names = [], {i: c for c, i in model.vocab.items()}
    for n, line in enumerate(spec["lines"], 1):
        with wave.open(line.get("wav") or spec["wav"], "rb") as w:
            rate = w.getframerate()
            if (w.getnchannels(), w.getsampwidth()) != (1, 2) or rate < RATE or rate % RATE:
                raise ValueError("the sound is not 16-bit mono at a multiple of 16 kHz")
            a = max(0, int(float(line["lo"]) * rate))
            b = min(w.getnframes(), int(float(line["hi"]) * rate))
            x = None
            if b - a >= LEAST_S * rate and line["words"]:
                w.setpos(a)
                x = np.frombuffer(w.readframes(b - a), "<i2").astype(np.float32) / 32768.0
        got = None
        if x is not None:
            ids, own = letters(line["words"], model.vocab)
            got = align(model.scores(to_rate(x, rate)), ids, own, len(line["words"]),
                        model.vocab[BLANK])

        def at(frame):
            return round(a / float(rate) + frame * FRAME_S, 3)
        rows.append([[at(p), at(q), round(s, 3)] for p, q, s, _each in got] if got else None)
        if letter_times is not None:
            letter_times.append([[[names.get(ids[k], ""), at(p), at(q)] for k, p, q in each]
                                 for _p, _q, _s, each in got] if got else None)
        if n % 10 == 0 or n == len(spec["lines"]):
            say("PROGRESS %d/%d" % (n, len(spec["lines"])))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.spec) as f:
            spec = json.load(f)
        each = [] if spec.get("letters") else None
        rows = run(spec, Model(spec["model"]), lambda m: print(m, flush=True), each)
        doc = {"schema": SCHEMA, "lines": rows}
        if each is not None:
            doc["letters"] = each
        with open(a.out + ".part", "w") as f:
            json.dump(doc, f)
        os.replace(a.out + ".part", a.out)
    except Exception as e:  # noqa: BLE001 - whatever stops it is the report
        print("ERR %s" % str(e)[:300], flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
