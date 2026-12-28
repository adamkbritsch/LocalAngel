"""CED audio tagging over a 16 kHz mono WAV, windowed.

The engine side (engine/audioset.py) owns every policy decision — which classes matter, what
threshold, how windows become frame spans. This side only turns a waveform into a matrix of
probabilities, because that matrix is the durable artefact: re-thresholding must never re-run
inference, exactly as with the nudity detections.
"""

import wave

import numpy as np

from quiet_ort import onnxruntime as ort    # its telemetry off: quiet_ort.py says why

SAMPLE_RATE = 16000
WINDOW_SECONDS = 2.0
HOP_SECONDS = 1.0


def make_session(model_path, threads=6):
    """CPU is the honest baseline here: the whole pass is 1.5 minutes for a feature film, so there is
    nothing to gain from a provider that might quietly fall back anyway."""
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = int(threads)
    s = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
    got = [i.name for i in s.get_inputs()]
    if got != ["waveform"]:
        raise RuntimeError("unexpected CED input signature %s — refusing to guess" % got)
    return s


def read_wav(path):
    """(samples float32 in [-1, 1], rate). Raises on anything that is not 16 kHz mono PCM16.

    Raises rather than resamples: the ASR stage already writes exactly this file, so a mismatch means
    the wrong file was handed over, and silently resampling it would hide that."""
    w = wave.open(path)
    try:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise RuntimeError("expected mono PCM16, got %d channel(s) at %d byte(s)"
                               % (w.getnchannels(), w.getsampwidth()))
        if w.getframerate() != SAMPLE_RATE:
            raise RuntimeError("expected %d Hz, got %d" % (SAMPLE_RATE, w.getframerate()))
        raw = w.readframes(w.getnframes())
    finally:
        w.close()
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, SAMPLE_RATE


def tag(session, samples, window_seconds=WINDOW_SECONDS, hop_seconds=HOP_SECONDS,
        on_progress=None):
    """(matrix, window_count). One row of 527 PROBABILITIES per window.

    No activation is applied. The output tensor is named `logits` and is not logits — measured
    2026-09-23, it arrives in [0, 1] with the sigmoid already inside the graph, and applying another
    one turns a gunshot probability of 0.00003 into 0.5000."""
    win = int(window_seconds * SAMPLE_RATE)
    hop = int(hop_seconds * SAMPLE_RATE)
    if len(samples) < win:
        # Too short to window. One padded window is still an honest answer for a very short clip.
        samples = np.pad(samples, (0, win - len(samples)))
    starts = list(range(0, max(1, len(samples) - win + 1), hop))
    rows = []
    for k, a in enumerate(starts):
        chunk = samples[a:a + win]
        out = session.run(None, {"waveform": chunk[None, :].astype(np.float32)})[0][0]
        rows.append(out.astype(np.float32))
        if on_progress and (k % 200 == 0 or k + 1 == len(starts)):
            on_progress(k + 1, len(starts))
    return np.vstack(rows), len(starts)
