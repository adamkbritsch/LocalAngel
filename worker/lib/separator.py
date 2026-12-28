"""The separation model: which part of a stretch of film sound is somebody's voice.

It is asked ONE thing by the fill (fillcore.py): take the voices out of the sound either
side of a muted word, so the fill is made from the room and the score and not from the
speaker's own colour. MEASURED 2026-12-28 on Drive's 50 muted words: without it the centre
speaker's fill is 12 to 20 dB too loud, a hiss shaped like the voice that was just cut.

THE MODEL IS A FOLDER IN THE REPO (worker/separator, like worker/describer): MODEL.json pins
where it came from and every file's checksum, the weights are out of git and fetched once a
machine (fetch_separator.py), and this never reaches the network. It is HTDemucs (Hybrid
Transformer Demucs, MIT, the `demucs` package), a music separator: its "vocals" stem is
what it takes for a voice, sung or spoken.

It hears two channels at a time. A left and right go in together, any other speaker twice
over (fillcore.pairing); the bass speaker is not sent at all.
"""

import os

import numpy as np

VOICE = "vocals"


def bag_file(model_dir):
    """The one .yaml in the folder: which weights make the model, and how they are mixed."""
    names = sorted(n for n in os.listdir(model_dir) if n.endswith(".yaml"))
    if len(names) != 1:
        raise RuntimeError("the separation model in %s has %d bag files, not one"
                           % (model_dir, len(names)))
    return os.path.join(model_dir, names[0])


def load(model_dir):
    """The model, from the folder alone (demucs.hf.get_hf_model, without the hub)."""
    import yaml
    from demucs.apply import BagOfModels
    from demucs.hf import load_safetensors_model
    with open(bag_file(model_dir)) as f:
        bag = yaml.safe_load(f)
    models = [load_safetensors_model(os.path.join(model_dir, "%s.safetensors" % sig))
              for sig in bag["models"]]
    return BagOfModels(models, bag.get("weights"), bag.get("segment")).eval()


class Separator(object):
    def __init__(self, model_dir, device):
        self.device = device
        self.model = load(model_dir)
        self.rate = int(self.model.samplerate)
        self.voice = list(self.model.sources).index(VOICE)

    def split(self, x, rate, pairs):
        """(background, voice), both [C, T] like `x` (float64, at `rate`). A speaker in no
        pair is all background."""
        import julius
        import torch
        from demucs.apply import apply_model
        n = x.shape[1]
        t = torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))
        mix = torch.stack([torch.stack([t[a], t[b]]) for a, b in pairs])
        mix = julius.resample_frac(mix, int(rate), self.rate)
        # Scaled the way the model's own front end does it (demucs.api.separate_tensor).
        ref = mix.mean(1)
        mean = ref.mean(-1, keepdim=True)[:, None]
        std = ref.std(-1, keepdim=True)[:, None] + 1e-8
        with torch.no_grad():
            out = apply_model(self.model, (mix - mean) / std, shifts=0, split=True,
                              overlap=0.25, device=self.device)
        voc = julius.resample_frac((out[:, self.voice] * std).cpu(), self.rate, int(rate))
        if voc.shape[-1] < n:
            voc = torch.nn.functional.pad(voc, (0, n - voc.shape[-1]))
        voc = voc[..., :n].numpy().astype(np.float64)
        voice = np.zeros((x.shape[0], n))
        for i, (a, b) in enumerate(pairs):
            if a == b:
                voice[a] = voc[i].mean(0)
            else:
                voice[a], voice[b] = voc[i, 0], voc[i, 1]
        return x - voice, voice
