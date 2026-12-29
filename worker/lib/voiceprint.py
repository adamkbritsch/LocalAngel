"""Who is speaking: one short vector for the sound of a voice, and a film's lines sorted by it.

WHY. A generated line is only
right in the voice of the person who says it, and a subtitle does not say who that is. MEASURED
2026-12-28 on 42 lines of the two people in Pulp Fiction's motel room, labelled by hand from what
they say: the vectors put all 42 with the right one of the two, and showed eight of the labels
to be wrong, as had the reading of the first ten generated lines been.

THE MODEL is WeSpeaker's ResNet34-LM (Wespeaker/wespeaker-voxceleb-resnet34-LM, CC-BY-4.0, 26 MB,
trained on VoxCeleb), pinned by ../voice/MODEL.json and run by onnxruntime on the processor: 60 s
for the 2,560 lines of that film. Its ResNet293 did no better in eight times the time.

It is told nothing about the film: voices are found by putting lines that sound alike together
(`group`), and a character whose voice changes with the scene is simply two voices."""

import numpy as np

RATE = 16000
FRAME, STEP, SIZE, MELS = 400, 160, 512, 80
# Less sound than this says nothing about a voice; a shorter line is played over again to fill it.
LEAST_S = 0.4

# Lines this long make the voices; shorter ones are only put with one.
FOUND_BY_S = 1.4
# How alike two groups of lines are for one voice. MEASURED on that film: at .45 every main
# character is one or two clean groups; at .35 two people run together, and at .50 one person's
# scene falls to pieces.
ALIKE = 0.45
# A voice has to say this much to be somebody. MEASURED there: 285 groups, of which 19 say 12 s or
# more and are the film's people; the rest are a shouted or a whispered line each.
SAYS_S = 12.0
# A line outside those is somebody's when it is this much like them, and otherwise nobody's.
LIKE = 0.30
# A room, a phone or a mood changes every voice in it, so a line is held against its own scene as
# well as the whole film: what is said within HERE_S of it, by voices that say HERE_SAYS_S there;
# one that does not is that much less likely. MEASURED on the 42 labelled lines: 39 right by the
# film alone, 42 with the scene, the closest call won by .09; at 120 s for the 60, 41.
HERE_S, HERE_SAYS_S, ELSEWHERE = 60.0, 6.0, 0.10
# How a voice sounds round a line is learned within the first of these many seconds in which it says
# HERE_SAYS_S. Two people can be one voice here (Pulp Fiction: two men, their means .62 alike).
ROUND_S = (60.0, 150.0, 300.0)
HERE_LIKE = 0.15                # and this will do for somebody who talks in this very scene
# Who says a line is known when it is this much like them and this far ahead of the next. MEASURED
# there on 792 pieces of .5 to 1.4 s, each held against the voices made without it: 83% are, and none
# wrongly. With no such rule 2% were somebody else's, a sixth of those under .25.
SURE_LIKE, SURE_BY = 0.25, 0.10
# The whispers and the shouts of everybody make a group too. It is in this many stretches of
# PLACE_S with less than HERE_SAYS_S in each. MEASURED there: one, 141 s in 40 stretches, 3.5 s in each;
# the next least is 5.6 s in 3.
PLACES, PLACE_S = 10, 120.0
ROUNDS = 2


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def _banks():
    edges = np.linspace(_mel(20.0), _mel(RATE / 2.0), MELS + 2)
    f = _mel(np.arange(SIZE // 2) * RATE / float(SIZE))
    out = np.zeros((MELS, SIZE // 2 + 1))
    for i in range(MELS):
        a, b, c = edges[i:i + 3]
        out[i, :SIZE // 2] = np.maximum(0.0, np.minimum((f - a) / (b - a), (c - f) / (c - b)))
    return out


_BANKS = _banks()
_WINDOW = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(FRAME) / (FRAME - 1))


def fbank(x):
    """PURE. [frames, 80]: Kaldi's log mel filterbank of mono 16 kHz sound with its mean taken
    off, which is what the model was taught on."""
    x = np.asarray(x, dtype=np.float64) * 32768.0
    n = (len(x) - FRAME) // STEP + 1
    if n < 1:
        return np.zeros((0, MELS), np.float32)
    fr = np.lib.stride_tricks.sliding_window_view(x, FRAME)[::STEP][:n].copy()
    fr -= fr.mean(axis=1, keepdims=True)
    fr = np.concatenate([fr[:, :1] * (1 - .97), fr[:, 1:] - .97 * fr[:, :-1]], axis=1) * _WINDOW
    power = np.abs(np.fft.rfft(fr, SIZE)) ** 2
    e = np.log(np.maximum(power @ _BANKS.T, np.finfo(np.float32).eps))
    return (e - e.mean(axis=0)).astype(np.float32)


class Print(object):
    """The model. `print_(x)` is the unit vector of 16 kHz mono sound, None for silence."""

    def __init__(self, path, threads=6):
        from quiet_ort import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(threads)
        self.session = ort.InferenceSession(path, sess_options=opts,
                                            providers=["CPUExecutionProvider"])
        self.name = self.session.get_inputs()[0].name

    def __call__(self, x):
        x = np.asarray(x, dtype=np.float32)
        if not len(x) or not np.abs(x).max() > 1e-4:
            return None
        least = int(LEAST_S * RATE)
        if len(x) < least:
            x = np.tile(x, least // len(x) + 1)[:least]
        v = self.session.run(None, {self.name: fbank(x)[None]})[0][0]
        return v / max(float(np.linalg.norm(v)), 1e-9)


def group(E, weight, alike=ALIKE):
    """PURE. A group number for each row of `E` (unit vectors): the two most alike groups become
    one, again and again, until no two are `alike`. A group is the weighted mean of its rows."""
    n = len(E)
    label = np.arange(n)
    if n < 2:
        return label
    total = np.asarray(E, dtype=np.float64) * np.asarray(weight, dtype=np.float64)[:, None]
    unit = total / np.linalg.norm(total, axis=1, keepdims=True)
    S = unit @ unit.T
    np.fill_diagonal(S, -9.0)
    alive, best, arg = np.ones(n, bool), S.max(axis=1), S.argmax(axis=1)
    while True:
        i = int(np.argmax(np.where(alive, best, -9.0)))
        if best[i] < alike:
            return label
        j = int(arg[i])
        total[i] += total[j]
        label[label == j] = i
        alive[j] = False
        unit[i], unit[j] = total[i] / np.linalg.norm(total[i]), 0.0
        s = unit @ unit[i]
        s[~alive] = s[i] = -9.0
        S[i], S[:, i], S[j], S[:, j] = s, s, -9.0, -9.0
        best[j], best[i], arg[i] = -9.0, s.max(), s.argmax()
        for k in np.flatnonzero(alive & ((arg == i) | (arg == j))):
            best[k], arg[k] = S[k].max(), S[k].argmax()
        up = alive & (s > best)
        best[up], arg[up] = s[up], i


def sure(whose):
    """PURE. Is Cast.whose's answer an answer, and not a guess? A guess doesn't speak."""
    return bool(whose) and whose[1] >= SURE_LIKE and whose[2] >= SURE_BY


class Cast(object):
    """The voices of a film. `talk` is everything it says ([{"a", "b", "text"}], seconds) and
    `prints` a unit vector for each (a row of zeros for none).

    `members` is {voice: [indexes into talk]}, `of` the voice of each line of talk, `centre` a
    unit vector for each voice. Voices are named by how much they say: 0 says the most."""

    def __init__(self, talk, prints):
        prints = np.asarray(prints, dtype=np.float64)
        long = np.array([t["b"] - t["a"] for t in talk], dtype=np.float64)
        heard = np.linalg.norm(prints, axis=1) > .5 if len(prints) else np.zeros(0, bool)
        by = np.flatnonzero(heard & (long >= FOUND_BY_S))
        label = group(prints[by], long[by])
        says = dict((k, long[by[label == k]].sum()) for k in set(label))
        names = sorted(says, key=lambda k: (-says[k], k))
        names = [k for k in names if says[k] >= SAYS_S] or names
        self.centre, self.members = {}, {}
        for name, k in enumerate(names):
            mine = by[label == k]
            v = (prints[mine] * long[mine][:, None]).sum(axis=0)
            self.centre[name], self.members[name] = v / np.linalg.norm(v), [int(i) for i in mine]
        self.of = [None] * len(talk)
        for k, m in self.members.items():
            for i in m:
                self.of[i] = k
        for i in np.flatnonzero(heard) if self.centre else ():
            if self.of[i] is None:
                alike, k = max((float(c @ prints[i]), -k) for k, c in self.centre.items())
                if alike >= LIKE:
                    self.of[i] = -k
                    self.members[-k].append(int(i))

        self.mid = np.array([(t["a"] + t["b"]) / 2.0 for t in talk], dtype=np.float64)
        # A way of speaking and not a person: in many places, and in none of them for long.
        for k in [k for k in self.centre if len(self.centre) > 1]:
            places = len(set(self.mid[self.members[k]] // PLACE_S))
            if places >= PLACES and long[self.members[k]].sum() < HERE_SAYS_S * places:
                for i in self.members.pop(k):
                    self.of[i] = None
                del self.centre[k]
        self.a = np.array([t["a"] for t in talk], dtype=np.float64)
        self.b = np.array([t["b"] for t in talk], dtype=np.float64)
        self.prints, self.long, self.heard = prints, long, heard
        for _round in range(ROUNDS if len(self.centre) > 1 else 0):
            got = [self.whose(prints[i], self.a[i], self.b[i]) if heard[i] else None
                   for i in range(len(talk))]
            self.of = [g[0] if g and g[1] >= LIKE else None for g in got]
        self.members = dict((k, [i for i, o in enumerate(self.of) if o == k]) for k in self.centre)

    def near(self, voice, a, b):
        """How this voice sounds round the time from `a` to `b`, a unit vector: what it says there and not in
        the whole film, for a voice may be two people. Its centre where it says too little there."""
        mine = np.array(self.members[voice], dtype=int)
        for reach in ROUND_S:
            there = mine[(self.mid[mine] >= a - reach) & (self.mid[mine] <= b + reach)]
            if self.long[there].sum() >= HERE_SAYS_S:
                return self._mean(there)
        return self.centre[voice]

    def _mean(self, lines):
        v = (self.prints[lines] * self.long[lines][:, None]).sum(axis=0)
        return v / max(float(np.linalg.norm(v)), 1e-9)

    def alike(self, lines, v):
        """How like `v` these lines of the film's talk are, taken together."""
        return float(self._mean(np.array(lines, dtype=int)) @ v)

    def whose(self, v, a, b, reach=300.0):
        """(voice, how alike, by how much it beats the next) for a line heard from `a` to `b` whose
        print is `v`: of the voices that speak within `reach` seconds of it, the one it is most like
        both over the whole film and in this scene (what is said within HERE_S of it, the line
        itself left out). Somebody who does not talk in the scene has to sound LIKE it to be the
        answer. None where nobody does."""
        near = np.abs(self.mid - (a + b) / 2.0)
        there = set(self.of[i] for i in np.flatnonzero(near <= reach)) - {None}
        if v is None or not there:
            return None
        here = {}
        for i in np.flatnonzero((near <= HERE_S) & self.heard & ~((self.a < b) & (self.b > a))):
            here.setdefault(self.of[i], []).append(i)
        score = []
        for k in there:
            alike = float(self.centre[k] @ v)
            mine = here.get(k) or []
            if self.long[mine].sum() >= HERE_SAYS_S:
                c = (self.prints[mine] * self.long[mine][:, None]).sum(axis=0)
                alike, least = (alike + float(c @ v) / float(np.linalg.norm(c))) / 2.0, HERE_LIKE
            else:
                alike, least = alike - ELSEWHERE, LIKE
            score.append((alike, alike >= least, k))
        best = max((s for s in score if s[1]), key=lambda s: (s[0], -s[2]), default=None)
        if best is None:
            return None
        return best[2], best[0], best[0] - max([s[0] for s in score if s is not best] or [0.0])
