"""Put the voice models' files in worker/voice, and prove they are the right ones.

What says a line in somebody's voice (f5.py) and what tells one voice from another (voiceprint.py)
are a folder in this repo like the other models: the worker opens the folder and never the network.
Three models share it, so MODEL.json pins a source, a revision and a licence for every FILE:
  model.safetensors, vocab.txt   F5-TTS v1 Base        CC BY-NC 4.0: not for anything sold
  vocoder.bin                    Vocos, mel 24 kHz     MIT
  speaker.onnx                   WeSpeaker ResNet34-LM CC BY 4.0
Only the manifest is in git (worker/voice/.gitignore). 1.4 GB, fetched once a machine, by this:

    ../.venv/bin/python fetch_voice.py            # fetch what is missing, then verify
    ../.venv/bin/python fetch_voice.py --check    # verify only, touch nothing
"""

import argparse
import os
import shutil
import sys

import fetch_describer

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.normpath(os.path.join(HERE, "..", "voice"))


def _hub(source, name, revision):
    from huggingface_hub import hf_hub_download
    return hf_hub_download(source, name, revision=revision)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=MODEL_DIR)
    ap.add_argument("--check", action="store_true", help="verify only")
    a = ap.parse_args(argv)
    doc = fetch_describer.load_manifest(a.dir)
    if doc is None:
        print("ERR no readable %s in %s" % (fetch_describer.MANIFEST, a.dir), flush=True)
        return 1
    gone = [] if a.check else fetch_describer.missing(doc, a.dir)
    for f in doc["files"]:
        if f["name"] not in gone:
            continue
        print("fetching %s (%s)" % (f["name"], f["source"]), flush=True)
        got, dest = _hub(f["source"], f["path"], revision=f["revision"]), os.path.join(a.dir, f["name"])
        shutil.copyfile(got, dest + ".part")
        os.replace(dest + ".part", dest)
    bad = fetch_describer.verify(doc, a.dir)
    for name, why in bad:
        print("ERR %s %s" % (name, why), flush=True)
    if not bad:
        print("OK the voice models: %d files, every checksum right" % len(doc["files"]), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
