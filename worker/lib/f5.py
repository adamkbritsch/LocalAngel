"""F5-TTS, the part of it that speaks: a line said in the voice of a few seconds of somebody.

WHY (user-dictated 2026-12-28: "everywhere subtitles appear without voices should now just be
generated voices for those characters"). run_voice.py asks; this answers.

A PORT, NOT THE PACKAGE. `f5-tts` brings a trainer and some eighty packages with it, numba and
librosa among them (they cap numpy below what the worker has: requirements.txt). What saying a
line needs is the network, its sampler and the vocoder: this file, on the torch that is
already there. So a machine needs the weights and nothing installed. CHECKED 2026-12-28
against f5-tts 1.2.1 and vocos 0.1.0: from the same noise the same line, 86 dB of it alike, and
all 2,560 lines of Pulp Fiction spelled alike.

F5-TTS (github.com/SWivid/F5-TTS) and Vocos (github.com/gemelo-ai/vocos) are MIT, Copyright
(c) 2024 Yushen CHEN and Copyright (c) 2023 Charactr Inc. The F5 WEIGHTS are CC BY-NC 4.0
(not for anything sold), the vocoder's MIT; both are pinned by ../voice/MODEL.json and stay
out of git.

HOW IT SPEAKS. It is given the sample's sound, the words of the sample and the words of the
line as ONE text, and a length; it goes on from the sample. So the sample's text must be the
sample's words EXACTLY (live-caught 2026-12-28 in the first ten lines: the text ran four words
past its sound, and every line of that character began with those four words).
"""

import math
import os
import re

import torch
import torch.nn.functional as F
from torch import nn

RATE = 24000
HOP = 256
N_FFT = 1024
MELS = 100
DIM, DEPTH, HEADS, HEAD, TEXT_DIM, TEXT_LAYERS = 1024, 22, 16, 64, 512, 4
STEPS = 16                      # upstream's own short schedule (`epss`), half the work of 32
SCHEDULE = {16: (0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 24, 28, 32)}
GUIDANCE = 2.0
EDGE = 2                        # frames beside a gap that are drawn anew with it: they saw its silence
SWAY = -1.0

WEIGHTS, VOCAB, VOCODER = "model.safetensors", "vocab.txt", "vocoder.bin"

_PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                        "\u2014": "-", "\u2013": "-", "\u2026": ".", ";": ","})
# Words, numbers with their point and percent, and a run of the marks the segmenter keeps whole.
_WORD = r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?:\.\d+)?%?"
_SEGMENT = re.compile(_WORD + r"|[+#&._%-]+|.", re.S)


def characters(text):
    """PURE. The text as the model was taught to read English: letter by letter, with a space
    before a longer word that follows anything but a space, a colon or a quote (what the
    package's segmenter does to "T-shirt")."""
    out = []
    for seg in _SEGMENT.findall(str(text or "").translate(_PLAIN)):
        if out and len(seg) > 1 and out[-1] not in " :'\"":
            out.append(" ")
        out.extend(seg)
    return out


def read_vocab(path):
    with open(path, encoding="utf-8") as f:
        return dict((line[:-1], i) for i, line in enumerate(f))


# --- the network -------------------------------------------------------------------------

def _sinus(x, dim, scale=1000.0):
    half = dim // 2
    f = torch.exp(torch.arange(half, device=x.device).float() * -(math.log(10000) / (half - 1)))
    f = scale * x.float()[:, None] * f[None]
    return torch.cat((f.sin(), f.cos()), dim=-1)


def _positions(dim, n, theta=10000.0):
    f = 1.0 / (theta ** (torch.arange(0, dim, 2)[: dim // 2].float() / dim))
    f = torch.outer(torch.arange(n).float(), f)
    return torch.cat([f.cos(), f.sin()], dim=-1)


class _Time(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.time_mlp = nn.Sequential(nn.Linear(256, dim), nn.SiLU(), nn.Linear(dim, dim))

    def forward(self, t):
        return self.time_mlp(_sinus(t, 256).to(self.time_mlp[0].weight.dtype))


class _GRN(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.gamma = nn.Parameter(torch.zeros(1, 1, dim))
        self.beta = nn.Parameter(torch.zeros(1, 1, dim))

    def forward(self, x):
        g = torch.norm(x, p=2, dim=1, keepdim=True)
        return self.gamma * (x * (g / (g.mean(dim=-1, keepdim=True) + 1e-6))) + self.beta + x


class _TextBlock(nn.Module):
    def __init__(self, dim, inner):
        super().__init__()
        self.dwconv = nn.Conv1d(dim, dim, kernel_size=7, padding=3, groups=dim)
        self.norm = nn.LayerNorm(dim, eps=1e-6)
        self.pwconv1 = nn.Linear(dim, inner)
        self.act = nn.GELU()
        self.grn = _GRN(inner)
        self.pwconv2 = nn.Linear(inner, dim)

    def forward(self, x):
        y = self.norm(self.dwconv(x.transpose(1, 2)).transpose(1, 2))
        return x + self.pwconv2(self.grn(self.act(self.pwconv1(y))))


class _Text(nn.Module):
    LONGEST = 8192

    def __init__(self, vocab, dim, layers):
        super().__init__()
        self.text_embed = nn.Embedding(vocab + 1, dim)           # 0 is "nothing here"
        self.register_buffer("freqs", _positions(dim, self.LONGEST), persistent=False)
        self.text_blocks = nn.Sequential(*[_TextBlock(dim, dim * 2) for _ in range(layers)])

    def forward(self, text, n, drop=False):
        text = F.pad((text + 1)[:, :n], (0, max(0, n - text.shape[1])), value=0)
        empty = (text == 0)[..., None]
        x = self.text_embed(torch.zeros_like(text) if drop else text)
        x = (x + self.freqs[:n].to(x.dtype)).masked_fill(empty, 0.0)
        for block in self.text_blocks:
            x = block(x).masked_fill(empty, 0.0)
        return x


class _ConvPosition(nn.Module):
    def __init__(self, dim, kernel=31, groups=16):
        super().__init__()
        self.conv1d = nn.Sequential(
            nn.Conv1d(dim, dim, kernel, groups=groups, padding=kernel // 2), nn.Mish(),
            nn.Conv1d(dim, dim, kernel, groups=groups, padding=kernel // 2), nn.Mish())

    def forward(self, x):
        return self.conv1d(x.permute(0, 2, 1)).permute(0, 2, 1)


class _Input(nn.Module):
    def __init__(self, mels, text_dim, dim):
        super().__init__()
        self.proj = nn.Linear(mels * 2 + text_dim, dim)
        self.conv_pos_embed = _ConvPosition(dim)

    def forward(self, x, cond, text):
        x = self.proj(torch.cat((x, cond, text), dim=-1))
        return self.conv_pos_embed(x) + x


class _Modulated(nn.Module):
    def __init__(self, dim, parts):
        super().__init__()
        self.linear = nn.Linear(dim, dim * parts)
        self.parts = parts

    def forward(self, t):
        return self.linear(F.silu(t)).chunk(self.parts, dim=1)


def _turn(x, cos, sin):
    a, b = x[..., 0::2], x[..., 1::2]
    return x * cos + torch.stack((-b, a), dim=-1).flatten(-2) * sin


class _Attention(nn.Module):
    def __init__(self, dim, heads, head):
        super().__init__()
        self.heads = heads
        self.to_q = nn.Linear(dim, heads * head)
        self.to_k = nn.Linear(dim, heads * head)
        self.to_v = nn.Linear(dim, heads * head)
        self.to_out = nn.ModuleList([nn.Linear(heads * head, dim)])

    def forward(self, x, rope):
        b, n, _ = x.shape
        q, k, v = (f(x).view(b, n, self.heads, -1).transpose(1, 2)
                   for f in (self.to_q, self.to_k, self.to_v))
        out = F.scaled_dot_product_attention(_turn(q, *rope), _turn(k, *rope), v)
        return self.to_out[0](out.transpose(1, 2).reshape(b, n, -1))


class _Forward(nn.Module):
    def __init__(self, dim, mult=2):
        super().__init__()
        # The names the weights carry: ff.0.0 and ff.2.
        self.ff = nn.Sequential(nn.Sequential(nn.Linear(dim, dim * mult),
                                              nn.GELU(approximate="tanh")),
                                nn.Identity(), nn.Linear(dim * mult, dim))

    def forward(self, x):
        return self.ff(x)


class _Block(nn.Module):
    def __init__(self, dim, heads, head):
        super().__init__()
        self.attn_norm = _Modulated(dim, 6)
        self.attn = _Attention(dim, heads, head)
        self.ff = _Forward(dim)

    def forward(self, x, t, rope):
        s1, m1, g1, s2, m2, g2 = (v[:, None] for v in self.attn_norm(t))
        plain = lambda y: F.layer_norm(y, y.shape[-1:], eps=1e-6)
        x = x + g1 * self.attn(plain(x) * (1 + m1) + s1, rope)
        return x + g2 * self.ff(plain(x) * (1 + m2) + s2)


class Network(nn.Module):
    """The F5TTS_v1_Base transformer. `vocab` is how many characters it knows."""

    def __init__(self, vocab, dim=DIM, depth=DEPTH, heads=HEADS, head=HEAD, text_dim=TEXT_DIM,
                 text_layers=TEXT_LAYERS, mels=MELS):
        super().__init__()
        self.time_embed = _Time(dim)
        self.text_embed = _Text(vocab, text_dim, text_layers)
        self.input_embed = _Input(mels, text_dim, dim)
        self.transformer_blocks = nn.ModuleList([_Block(dim, heads, head) for _ in range(depth)])
        self.norm_out = _Modulated(dim, 2)
        self.proj_out = nn.Linear(dim, mels)
        self.register_buffer("inv_freq", 1.0 / (10000.0 ** (
            torch.arange(0, head, 2).float() / head)), persistent=False)

    def rope(self, n, dtype):
        f = torch.outer(torch.arange(n, device=self.inv_freq.device).float(),
                        self.inv_freq.float()).repeat_interleave(2, dim=-1)
        return f.cos().to(dtype), f.sin().to(dtype)

    def texts(self, text, n):
        """What it reads, and what it reads with no text at all: once a line, not once a step."""
        return self.text_embed(text, n), self.text_embed(text, n, drop=True)

    def forward(self, x, cond, texts, t, rope):
        """(what it says with the sample and the text, what it says with neither)."""
        with_all = self.input_embed(x, cond, texts[0])
        with_none = self.input_embed(x, torch.zeros_like(cond), texts[1])
        h = torch.cat((with_all, with_none), dim=0)
        e = self.time_embed(t.expand(h.shape[0]))
        for block in self.transformer_blocks:
            h = block(h, e, rope)
        scale, shift = self.norm_out(e)
        h = F.layer_norm(h, h.shape[-1:], eps=1e-6) * (1 + scale)[:, None] + shift[:, None]
        return self.proj_out(h).chunk(2, dim=0)


# --- sound to picture and back ---------------------------------------------------------------

def _mel_bank(n_mels=MELS, n_fft=N_FFT, rate=RATE):
    hz = torch.linspace(0, rate // 2, n_fft // 2 + 1)
    top = 2595.0 * math.log10(1.0 + (rate / 2) / 700.0)
    pts = 700.0 * (10.0 ** (torch.linspace(0.0, top, n_mels + 2) / 2595.0) - 1.0)
    d = pts[1:] - pts[:-1]
    slopes = pts[None] - hz[:, None]
    return torch.clamp(torch.minimum(-slopes[:, :-2] / d[:-1], slopes[:, 2:] / d[1:]), min=0.0)


def mel(wave):
    """[1, n] at 24 kHz -> [1, frames, 100], on the processor."""
    spec = torch.stft(wave, N_FFT, HOP, N_FFT, torch.hann_window(N_FFT), center=True,
                      pad_mode="reflect", return_complex=True).abs()
    return torch.matmul(spec.transpose(1, 2), _mel_bank()).clamp(min=1e-5).log()


class _VocoderBlock(nn.Module):
    def __init__(self, dim, inner):
        super().__init__()
        self.dwconv = nn.Conv1d(dim, dim, kernel_size=7, padding=3, groups=dim)
        self.norm = nn.LayerNorm(dim, eps=1e-6)
        self.pwconv1 = nn.Linear(dim, inner)
        self.pwconv2 = nn.Linear(inner, dim)
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        y = self.norm(self.dwconv(x).transpose(1, 2))
        return x + (self.gamma * self.pwconv2(F.gelu(self.pwconv1(y)))).transpose(1, 2)


class Vocoder(nn.Module):
    """Vocos, charactr/vocos-mel-24khz."""

    def __init__(self, mels=MELS, dim=512, inner=1536, layers=8):
        super().__init__()
        self.backbone = nn.Module()
        self.backbone.embed = nn.Conv1d(mels, dim, kernel_size=7, padding=3)
        self.backbone.norm = nn.LayerNorm(dim, eps=1e-6)
        self.backbone.convnext = nn.ModuleList([_VocoderBlock(dim, inner) for _ in range(layers)])
        self.backbone.final_layer_norm = nn.LayerNorm(dim, eps=1e-6)
        self.head = nn.Module()
        self.head.out = nn.Linear(dim, N_FFT + 2)

    def forward(self, m):
        b = self.backbone
        x = b.norm(b.embed(m.transpose(1, 2)).transpose(1, 2)).transpose(1, 2)
        for block in b.convnext:
            x = block(x)
        size, phase = self.head.out(b.final_layer_norm(x.transpose(1, 2))).transpose(1, 2).chunk(2, 1)
        spec = torch.polar(size.exp().clip(max=1e2).float(), phase.float())
        return torch.istft(spec, N_FFT, HOP, N_FFT, torch.hann_window(N_FFT, device=m.device),
                           center=True)


def times(steps=STEPS, sway=SWAY):
    """PURE. When the sampler looks: closest together at the start, where the voice is found."""
    t = (torch.tensor(SCHEDULE[steps], dtype=torch.float32) / 32 if steps in SCHEDULE
         else torch.linspace(0, 1, steps + 1))
    return t + sway * (torch.cos(math.pi / 2 * t) - 1 + t)


# --- the speaker ---------------------------------------------------------------------------

class Speaker(object):
    def __init__(self, model_dir, device):
        from safetensors.torch import load_file
        self.device = device
        self.vocab = read_vocab(os.path.join(model_dir, VOCAB))
        self.dtype = torch.float16 if device == "cuda" else torch.float32
        prefix = "ema_model.transformer."
        weights = dict((k[len(prefix):], v) for k, v in
                       load_file(os.path.join(model_dir, WEIGHTS)).items() if k.startswith(prefix))
        weights.pop("rotary_embed.inv_freq", None)
        self.net = Network(len(self.vocab))
        self.net.load_state_dict(weights)                       # strict: every weight, no more
        self.net = self.net.to(device=device, dtype=self.dtype).eval()
        self.net.inv_freq = self.net.inv_freq.float()
        got = torch.load(os.path.join(model_dir, VOCODER), map_location="cpu", weights_only=True)
        self.voc = Vocoder()
        self.voc.load_state_dict(dict((k, v) for k, v in got.items()
                                      if not k.startswith(("feature_extractor.", "head.istft."))))
        self.voc.eval()

    def tokens(self, text):
        return torch.tensor([[self.vocab.get(c, 0) for c in characters(text)]])

    def frames(self, seconds):
        return max(1, int(round(float(seconds) * RATE / HOP)))

    def say(self, sample, sample_text, text, seconds, seeds, steps=STEPS, guidance=GUIDANCE):
        """[takes, samples] at 24 kHz: `text` in the voice of `sample` (1-D float32 at 24 kHz,
        about 0.1 rms), one take for each seed, each `seconds` long. Takes of one line are
        made together: they are the same length, so nothing in the batch is padding."""
        cond = mel(torch.as_tensor(sample, dtype=torch.float32)[None])
        ids = self.tokens(sample_text.rstrip() + " " + text)
        n0 = cond.shape[1]
        n = max(n0 + self.frames(seconds), ids.shape[1] + 1)
        x = self._draw(F.pad(cond, (0, 0, 0, n - n0)), ids, seeds, steps, guidance)
        with torch.inference_mode():
            return self.voc(x[:, n0:].float().cpu()).numpy()

    def fill(self, sound, gaps, text, seeds, steps=STEPS, guidance=GUIDANCE):
        """[takes, samples] at 24 kHz: the sentence `sound` (as `say`'s sample) with its `gaps`
        ([(lo, hi)] samples) said anew. `text` is every word of it as it is to be, those in the
        gaps with the rest, and the rest must be what is heard there. What lies in a gap is not
        looked at. The whole sentence comes back, through the vocoder: a gap is cut out of it, and
        how loud the rest came out says how loud the gap did."""
        wave = torch.as_tensor(sound, dtype=torch.float32).clone()
        for lo, hi in gaps:
            wave[int(lo):int(hi)] = 0
        given = mel(wave[None])
        n = given.shape[1]
        keep = torch.ones(n, dtype=torch.bool)
        for lo, hi in gaps:                     # and the frames that saw the edge of the silence
            keep[max(0, int(lo) // HOP - EDGE):int(hi) // HOP + 1 + EDGE] = False
        given = given * keep[None, :, None]
        ids = self.tokens(text)
        if ids.shape[1] >= n:
            raise ValueError("%d letters do not go into %.2f s" % (ids.shape[1], n * HOP / RATE))
        x = self._draw(given, ids, seeds, steps, guidance).float().cpu()
        with torch.inference_mode():
            return self.voc(torch.where(keep[None, :, None], given, x)).numpy()

    def _draw(self, cond, ids, seeds, steps, guidance):
        """[takes, frames, 100]: from noise to the picture of `ids` said, where `cond` ([1, frames,
        100]) is what is given of it, zeros for what is not."""
        n = cond.shape[1]
        noise = []
        for seed in seeds:
            # Drawn on the processor, so one seed is one take on every machine.
            noise.append(torch.randn(n, MELS, generator=torch.Generator().manual_seed(int(seed))))
        k = len(noise)
        x = torch.stack(noise).to(self.device, self.dtype)
        cond = cond.to(self.device, self.dtype).expand(k, -1, -1)
        with torch.inference_mode():
            texts = tuple(v.expand(k, -1, -1) for v in self.net.texts(ids.to(self.device), n))
            rope = self.net.rope(n, self.dtype)
            at = times(steps)
            for a, b in zip(at[:-1].tolist(), at[1:].tolist()):
                yes, no = self.net(x, cond, texts, torch.tensor([a], device=self.device), rope)
                x = x + (b - a) * (yes + (yes - no) * guidance)
        return x
