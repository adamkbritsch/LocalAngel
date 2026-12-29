"""Put the word aligner's files in worker/aligner, and prove they are the right ones.

The model that says exactly when a known word is said (run_align.py) is a folder in this repo like
the others: MODEL.json pins the source, the revision and every file's checksum, the weights (378 MB)
are out of git and fetched once a machine, by this:

    ../.venv/bin/python fetch_aligner.py            # fetch what is missing, then verify
    ../.venv/bin/python fetch_aligner.py --check    # verify only, touch nothing

Everything it does is fetch_describer's; only the folder is its own.
"""

import os
import sys

import fetch_describer

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.normpath(os.path.join(HERE, "..", "aligner"))


def main(argv=None):
    return fetch_describer.main(argv, model_dir=MODEL_DIR, what="word alignment")


if __name__ == "__main__":
    sys.exit(main())
