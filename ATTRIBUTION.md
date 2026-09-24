# Attribution

Discretion bundles no models and no binaries. Everything below is fetched on the user's own machine
at first run, or is already installed on it. These notices apply to what the tool *uses*, which is
why they are here even though nothing is redistributed.

## AudioSet ontology — CC BY-SA 4.0

The audio event stage reports class names from the **AudioSet ontology**, which is licensed
**CC BY-SA 4.0** (ShareAlike, not plain CC BY). `mispeech/ced-base` ships all 527 display names in
its own `config.json`, so the obligation attaches to any classifier trained on AudioSet, not just
this one.

> AudioSet ontology, Google LLC, licensed under Creative Commons Attribution-ShareAlike 4.0
> International. https://research.google.com/audioset/ontology/index.html

The class names that appear in Discretion's UI and logs (`Gunshot`, `Screaming`, `Shatter`, and the
rest listed in `engine/audioset.py`) are from that ontology.

## Models fetched at runtime

| Model | Licence | Used for |
|---|---|---|
| `mispeech/ced-base` | Apache-2.0 (code and weights) | audio event tagging |
| `nudenet` 3.4.2 + `640m.onnx` | **AGPL-3.0 in substance** — the weights carry `license=AGPL-3.0 License` and `author=Ultralytics` inside their own ONNX metadata, read directly off the file 2026-09-22, despite the wheel's METADATA declaring MIT | nudity detection |
| `ggml-large-v3-turbo.bin` (whisper.cpp) | MIT | speech recognition |

nudenet is `pip install`ed into the worker venv on the user's machine and its weights are downloaded
there. Discretion distributes neither, which is what keeps this repo's own licence unencumbered.

## Frameworks used in place of downloads

Apple's **Vision** framework supplies both the person detector and the frozen image embedder
(`VNGenerateImageFeaturePrintRequest`, revision 2). It ships with macOS, so there is nothing to
fetch and no licence to satisfy — which is part of why it was chosen over siglip2 and roughly 2.5 GB
of torch and transformers.

## GPL tools called, never linked

ffmpeg, x265, dovi_tool and mkvtoolnix are invoked as the user's own Homebrew binaries by absolute
path. The Homebrew ffmpeg here is built `--enable-gpl --enable-version3 --enable-libx265`, so
shipping or linking it inside an application would be GPLv3 distribution. Discretion does what
Visionary does: it calls them and bundles nothing.

## Face identity

| Model | Licence | Used for |
|---|---|---|
| `arcfaceresnet100-8.onnx` (ONNX Model Zoo, LResNet100E-IR) | **Apache-2.0**, with an SPDX identifier in the model's own README rather than only on the mirror's card | matching a face to a cast member |

Cast lists, character names and headshots come from the user's own **Plex** server and Plex's public
image CDN. No third-party API, no key, and the headshots are cached locally on first use.

macOS **Vision** supplies face detection and the five landmarks used to align a face before
embedding. It has no face-identity API of its own — checked against the installed SDK headers — which
is why ArcFace is here at all.
