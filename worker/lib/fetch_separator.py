"""Put the separation model's files in worker/separator, and prove they are the right ones.

The model that tells a voice from the room either side of a muted word (separator.py,
run_fill.py) is a folder in this repo like the describing model, for the same reason (user,
2026-12-27, of that one: "have the model itself in the repo, so it's a part of expurgate"):
the worker opens the folder and never the network, and MODEL.json there pins the source, the
revision and every file's size and checksum. Its weights (84 MB) are out of git and fetched
once a machine, by this:

    ../.venv/bin/python fetch_separator.py            # fetch what is missing, then verify
    ../.venv/bin/python fetch_separator.py --check    # verify only, touch nothing
    ../.venv/bin/python fetch_separator.py --pin adefossez/HTDemucs --license mit

Everything it does is fetch_describer's; only the folder, and one more kind of small file
(the .yaml that says which weights make the model), are its own.
"""

import os
import sys

import fetch_describer

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.normpath(os.path.join(HERE, "..", "separator"))
WANTED_SUFFIXES = fetch_describer.WANTED_SUFFIXES + (".yaml",)


def main(argv=None):
    return fetch_describer.main(argv, model_dir=MODEL_DIR, suffixes=WANTED_SUFFIXES,
                                what="separation")


if __name__ == "__main__":
    sys.exit(main())
