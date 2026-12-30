"""Put the film-sound splitter's weights in worker/splitter, and prove they are the right ones.

A folder in this repo like the other models (fetch_describer.py, fetch_separator.py): the
worker opens it and never the network. The weights (447 MB) are out of git and fetched once a
machine from where their makers published them, Zenodo, which is no model hub: so the manifest
carries the address, and this fetches it.

    ../.venv/bin/python fetch_splitter.py            # fetch what is missing, then verify
    ../.venv/bin/python fetch_splitter.py --check    # verify only, touch nothing
"""

import argparse
import os
import shutil
import sys
import urllib.request

import fetch_describer

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.normpath(os.path.join(HERE, "..", "splitter"))


def _download(row, model_dir):
    """One file, kept under its name only once its checksum is the manifest's."""
    dest = os.path.join(model_dir, row["name"])
    part = dest + ".part"
    try:
        with urllib.request.urlopen(row["url"], timeout=60) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f, 8 * 1024 * 1024)
        if fetch_describer.sha256_of(part) != row["sha256"]:
            raise ValueError("what came does not match its checksum")
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fetch and verify LocalAngel's film-sound splitter")
    ap.add_argument("--dir", default=MODEL_DIR)
    ap.add_argument("--check", action="store_true", help="verify only")
    a = ap.parse_args(argv)
    doc = fetch_describer.load_manifest(a.dir)
    if doc is None:
        print("ERR no %s in %s" % (fetch_describer.MANIFEST, a.dir), flush=True)
        return 1
    if not a.check:
        missing = fetch_describer.missing(doc, a.dir)
        for row in [f for f in doc["files"] if f["name"] in missing]:
            try:
                _download(row, a.dir)
            except Exception as e:  # noqa: BLE001 — whatever stops a download is the report
                print("ERR could not fetch %s: %s" % (row["name"], str(e)[:300]), flush=True)
                return 1
    bad = fetch_describer.verify(doc, a.dir)
    if bad:
        print("ERR %s" % "; ".join("%s %s" % b for b in bad), flush=True)
        return 1
    print("OK %s: %d file(s), licence %s" % (doc["name"], len(doc["files"]), doc["license"]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
