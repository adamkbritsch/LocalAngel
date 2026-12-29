"""The film-sound splitter: a stretch of film sound as speech, music and everything else.

A very violent scene's new sound (softscene.py) keeps the music and the room and takes the
blows out, so it needs what the voice separator (separator.py) cannot give: that one was
taught on songs, and calls a gunshot part of the music.

THE MODEL is Bandit v2 (K. N. Watcharasupat and others, 2024), taught on films' own three
kinds of sound in many languages. Its weights are CC BY-SA 4.0 and sit in worker/splitter,
pinned by the MODEL.json there and fetched once a machine (fetch_splitter.py). The network
below is written from its published layout (Apache-2.0, kwatcharasupat/bandit-v2) with nothing
but torch: theirs needs a dozen packages this worker does not have. The sound is cut into 64
overlapping bands, eight pairs of recurrent layers read them along time and then across the
bands, and each part has a mask of its own.

It hears one speaker at a time, at 48 kHz, in overlapping stretches of CHUNK_S seconds.
"""

import os

import numpy as np

RATE = 48000
N_FFT, HOP = 2048, 512
BANDS, EMB, RNN, MLP, PAIRS = 64, 128, 256, 512, 8
STEMS = ("speech", "music", "sfx")               # the weights' own names
PARTS = {"speech": "speech", "music": "music", "sfx": "effects"}
WEIGHTS = "checkpoint-multi.ckpt"
# What it was taught on, and how far apart the stretches are put together from.
CHUNK_S, STEP_S = 8.0, 4.0
BATCH = 4
SILENT = 1e-6


def bands(n_bands=BANDS, rate=RATE, n_freqs=N_FFT // 2 + 1):
    """PURE. [(first, last + 1, weight)]: the bands, equally far apart in pitch and each
    reaching into its neighbours; the weights of all the bands a frequency is in make one."""
    df = rate / float(N_FFT)
    lo, hi = df, rate / 2.0
    reach = 2.0 ** (np.log2(hi / lo) / n_bands)
    pitch = [12 * np.log2(f / 440.0) + 69 for f in (lo, hi)]
    mid = 440.0 * 2.0 ** ((np.linspace(max(0.0, pitch[0]), pitch[1], n_bands) - 69) / 12)
    first = np.floor(mid / reach / df).astype(int)
    last = np.ceil(mid * reach / df).astype(int)
    table = np.zeros((n_bands, n_freqs))
    for i in range(n_bands):
        table[i, first[i]:last[i] + 1] = 1.0
    table[0, :first[0]] = 1.0
    table[-1, last[-1] + 1:] = 1.0
    weight = table / table.sum(axis=0, keepdims=True)
    rows = []
    for i in range(n_bands):
        k = np.flatnonzero(table[i])
        rows.append((int(k[0]), int(k[-1]) + 1, weight[i, k[0]:k[-1] + 1]))
    return rows


def network():
    """The network, with no weights in it. (Built in a function: the tests of everything else
    here need no torch.) The names of its parts are the checkpoint's."""
    import torch
    from torch import nn

    class Rnn(nn.Module):
        def __init__(self):
            super().__init__()
            self.norm = nn.LayerNorm(EMB)
            self.rnn = nn.GRU(EMB, RNN, 1, batch_first=True, bidirectional=True)
            self.fc = nn.Linear(2 * RNN, EMB)

        def forward(self, z):
            b, u, t, e = z.shape
            return z + self.fc(self.rnn(self.norm(z).reshape(b * u, t, e))[0].reshape(b, u, t, -1))

    class Turn(nn.Module):
        def forward(self, z):
            return z.transpose(1, 2)

    class Reader(nn.Module):
        def __init__(self):
            super().__init__()
            self.seqband = nn.Sequential(*[m for _ in range(2 * PAIRS) for m in (Rnn(), Turn())])

    class BandIn(nn.Module):
        def __init__(self, width):
            super().__init__()
            self.combined = nn.Sequential(nn.LayerNorm(2 * width), nn.Linear(2 * width, EMB))

    class Bands(nn.Module):
        def __init__(self, rows):
            super().__init__()
            self.norm_fc_modules = nn.ModuleList([BandIn(b - a) for a, b, _w in rows])

    class BandOut(nn.Module):
        def __init__(self, width):
            super().__init__()
            self.norm = nn.LayerNorm(EMB)
            self.hidden = nn.Sequential(nn.Linear(EMB, MLP), nn.Tanh())
            self.output = nn.Sequential(nn.Linear(MLP, 4 * width), nn.GLU(dim=-1))

        def forward(self, q):
            return self.output(self.hidden(self.norm(q)))

    class Mask(nn.Module):
        def __init__(self, rows):
            super().__init__()
            self.norm_mlp = nn.ModuleList([BandOut(b - a) for a, b, _w in rows])

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.rows = bands()
            self.band_split = Bands(self.rows)
            self.tf_model = Reader()
            self.mask_estim = nn.ModuleDict({k: Mask(self.rows) for k in STEMS})
            for i, (_a, _b, w) in enumerate(self.rows):
                self.register_buffer("w%d" % i, torch.tensor(w, dtype=torch.float32), persistent=False)
            self.register_buffer("win", torch.hann_window(N_FFT), persistent=False)

        def forward(self, x):
            """{stem: [B, T]} of [B, T]."""
            size = self.win.pow(2).sum().sqrt()
            spec = torch.stft(x, N_FFT, HOP, window=self.win, center=True, pad_mode="reflect",
                              return_complex=True) / size
            turned = spec.transpose(1, 2)
            z = torch.stack([m.combined(torch.view_as_real(turned[:, :, a:b].contiguous())
                                        .reshape(len(x), turned.shape[1], -1))
                             for (a, b, _w), m in zip(self.rows, self.band_split.norm_fc_modules)], 1)
            q = self.tf_model.seqband(z)
            out = {}
            for k in STEMS:
                mask = torch.zeros(spec.shape, dtype=torch.complex64, device=x.device)
                for i, ((a, b, _w), m) in enumerate(zip(self.rows, self.mask_estim[k].norm_mlp)):
                    r = m(q[:, i]).reshape(len(x), spec.shape[2], b - a, 2).contiguous()
                    mask[:, a:b] += (torch.view_as_complex(r).transpose(1, 2)
                                     * getattr(self, "w%d" % i)[:, None])
                out[k] = torch.istft(spec * mask * size, N_FFT, HOP, window=self.win, center=True,
                                     length=x.shape[-1])
            return out

    return Net()


def load(model_dir):
    """The network with its weights in, from the folder alone. Every weight it has must be in
    the file: a layer left as it was made would split nothing and say nothing."""
    import torch
    doc = torch.load(os.path.join(model_dir, WEIGHTS), map_location="cpu", weights_only=True)
    doc = doc.get("state_dict", doc)
    net = network()
    want = set(net.state_dict())
    got = {}
    for name, value in doc.items():
        name = name[len("model."):].replace("_orig_mod.", "") if name.startswith("model.") else name
        if name in want:
            got[name] = value
    net.load_state_dict(got)                  # strict: a missing one raises
    return net.eval()


def apart(net, x, speakers, chunk_s=CHUNK_S, step_s=STEP_S, batch=BATCH):
    """{"speech", "music", "effects"}: [C, T] each like `x` (at RATE), of the speakers asked
    about; the others are zero in all three. `net` takes [B, n] and gives {stem: [B, n]}."""
    x = np.asarray(x, dtype=np.float32)
    n, chunk, step = x.shape[1], int(chunk_s * RATE), int(step_s * RATE)
    pad = chunk - step
    y = np.pad(x[list(speakers)], ((0, 0), (pad, pad + step + (-n) % step)))
    win = np.hanning(chunk + 1)[:chunk].astype(np.float32)
    starts = range(0, y.shape[1] - chunk + 1, step)
    weight = np.zeros(y.shape[1])
    for a in starts:
        weight[a:a + chunk] += win
    jobs = [(i, a) for i in range(len(y)) for a in starts if np.abs(y[i, a:a + chunk]).max() > SILENT]
    sums = dict((s, np.zeros(y.shape)) for s in STEMS)
    for k in range(0, len(jobs), batch):
        now = jobs[k:k + batch]
        got = net(np.stack([y[i, a:a + chunk] for i, a in now]))
        for s in STEMS:
            for (i, a), row in zip(now, got[s]):
                sums[s][i, a:a + chunk] += np.asarray(row) * win
    out = {}
    for s in STEMS:
        whole = np.zeros(x.shape)
        whole[list(speakers)] = (sums[s] / np.maximum(weight, 1e-6))[:, pad:pad + n]
        out[PARTS[s]] = whole
    return out


class Splitter(object):
    def __init__(self, model_dir, device):
        self.device = device
        self.net = load(model_dir).to(device)

    def _ask(self, batch):
        import torch
        with torch.inference_mode():
            got = self.net(torch.from_numpy(batch).to(self.device))
            return dict((s, v.float().cpu().numpy()) for s, v in got.items())

    def parts(self, x, rate, speakers):
        """softscene's `parts`: what of `x` ([C, T] at `rate`) is speech, music and effects."""
        if int(rate) != RATE:
            raise ValueError("the splitter hears %d Hz, not %s" % (RATE, rate))
        return apart(self._ask, x, speakers)

    def to(self, device):
        self.net = self.net.to(device)
        self.device = device
