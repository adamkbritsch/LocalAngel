# Attribution

This repository holds no model weights and no programs of others. Everything below is fetched on the user's
own machine, or is already installed there. These notices say what LocalAngel *uses*.

## Models fetched from their makers

Where a model has a folder in `worker/`, its `MODEL.json` pins the version and the checksum of every file.

| Model | Licence | Used for |
|---|---|---|
| whisper large-v3-turbo (`ggml-large-v3-turbo.bin`, whisper.cpp), OpenAI | MIT | hearing what is said |
| wav2vec2-base-960h, Facebook AI | Apache-2.0 | finding the edges of a word |
| Qwen3-VL-4B-Instruct, Alibaba Cloud | Apache-2.0 | saying what happens behind a black screen |
| F5-TTS (`F5TTS_v1_Base`), SWivid | **CC BY-NC 4.0** (non-commercial); its code is MIT | saying a clean word in a character's voice |
| vocos-mel-24khz, Charactr | MIT | the last step of that voice |
| wespeaker-voxceleb-resnet34-LM, WeSpeaker | CC BY 4.0 | telling who is speaking |
| HTDemucs, Alexandre Défossez / Meta | MIT | taking voices out of a background |
| Bandit v2 (multilingual), Karn N. Watcharasupat and others, <https://zenodo.org/records/12701995> | weights CC BY-SA 4.0, code Apache-2.0 | splitting a film's sound into speech, music and effects |
| `mispeech/ced-base` | Apache-2.0 | hearing what a sound is |
| NudeNet 3.4.2, `640m.onnx` | **AGPL-3.0 in substance**: its weights say so in their own metadata, though the package says MIT | the older scan for films without a list |
| `arcfaceresnet100-8.onnx`, ONNX Model Zoo | Apache-2.0 | matching a face to a cast member in that older scan |
| ShieldGemma 2 (`google/shieldgemma-2-4b-it`) | Gemma terms, on request from Google | an optional second look in that older scan |

## AudioSet ontology, CC BY-SA 4.0

The names of sounds in the code and the logs (`Gunshot`, `Screaming`, `Shatter` and the others in
`engine/audioset.py`) are from the AudioSet ontology.

> AudioSet ontology, Google LLC, licensed under Creative Commons Attribution-ShareAlike 4.0
> International. https://research.google.com/audioset/ontology/index.html

## The soft sounds in this repository

The 100 short sounds in `worker/lib/softsounds/` (a distant shot, a thud, a door and so on) were made with Stable
Audio 3 Small SFX, once, and are what the model gave, not the model. It is licensed under the Stability AI
Community License, Copyright (c) Stability AI Ltd. All Rights Reserved. Powered by Stability AI.

## Programs called, never linked or shipped

ffmpeg, x265, dovi_tool, mkvtoolnix and whisper.cpp are run as the user's own installed programs. Subtitles
stored as pictures are read with the system's Tesseract on Linux and with Apple's Vision framework on a Mac.

## Names and pictures

Cast lists, character names and posters come from the user's own Plex server. Filter lists come from
VidAngel. Neither is in this repository.
