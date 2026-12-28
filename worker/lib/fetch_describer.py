"""Put the describing model's files in worker/describer, and prove they are the right ones.

WHY THIS EXISTS. The model that says what is behind a black screen is PART OF EXPURGATE: it is
a folder in this repo (user-dictated 2026-12-27: "have the model itself in the repo, so it's a
part of expurgate") and the worker opens it with local_files_only, so a render never reaches the
network. Its small files (config, tokenizer, chat template) are in git. Its weights are several
gigabytes ("the model can be big enough for that machine", the same day) and GitHub refuses any
file over 100 MB, so they sit in the same folder, out of git, and THIS is how they get there:
once, from the exact revision worker/describer/MODEL.json pins, checked byte for byte.

    ../.venv/bin/python fetch_describer.py            # fetch what is missing, then verify
    ../.venv/bin/python fetch_describer.py --check    # verify only, touch nothing
    ../.venv/bin/python fetch_describer.py --pin Qwen/Qwen3-VL-4B-Instruct   # choose a model

--pin is how the model is CHANGED: it downloads that model's current revision, hashes every
file and rewrites MODEL.json. Nothing else ever writes MODEL.json.

Markers on stdout, like the other workers: PROGRESS <n>/<total>, OK <text>, ERR <reason>.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys

SCHEMA = 1
HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.normpath(os.path.join(HERE, "..", "describer"))
MANIFEST = "MODEL.json"

# What a model folder needs from the hub: its configuration, its tokenizer and its weights.
# The model card and pictures are not the model.
WANTED_SUFFIXES = (".json", ".safetensors", ".txt", ".jinja", ".model")
WANTED_NAMES = ("LICENSE", "LICENSE.txt", "LICENSE.md", "NOTICE")
# Kept out of git (.gitignore): a weights file is over GitHub's 100 MB limit.
WEIGHT_SUFFIXES = (".safetensors",)


def wanted(name, suffixes=WANTED_SUFFIXES):
    """PURE. Is this hub file part of the model as the worker loads it?"""
    base = os.path.basename(name or "")
    if not base or "/" in (name or "") or base == MANIFEST:
        return False                      # nothing in a sub-folder: quantised copies, examples
    return base in WANTED_NAMES or base.lower().endswith(tuple(suffixes))


def sha256_of(path, block=8 * 1024 * 1024):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(block)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def load_manifest(model_dir=MODEL_DIR):
    """The pinned model, or None when the folder has no readable manifest."""
    try:
        with open(os.path.join(model_dir, MANIFEST)) as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    if doc.get("schema") != SCHEMA or not isinstance(doc.get("files"), list):
        return None
    return doc


def missing(manifest, model_dir=MODEL_DIR):
    """PURE but for a stat. The manifest's files that are not there at their size."""
    out = []
    for f in manifest.get("files") or []:
        p = os.path.join(model_dir, f["name"])
        try:
            if os.path.getsize(p) != int(f["bytes"]):
                out.append(f["name"])
        except OSError:
            out.append(f["name"])
    return out


def verify(manifest, model_dir=MODEL_DIR, on_progress=None):
    """[(name, why)] for every file that is absent, the wrong size or the wrong bytes."""
    bad, files = [], manifest.get("files") or []
    for n, f in enumerate(files, 1):
        p = os.path.join(model_dir, f["name"])
        if not os.path.isfile(p):
            bad.append((f["name"], "missing"))
        elif os.path.getsize(p) != int(f["bytes"]):
            bad.append((f["name"], "is %d bytes, not %d" % (os.path.getsize(p), int(f["bytes"]))))
        elif sha256_of(p) != f["sha256"]:
            bad.append((f["name"], "does not match its checksum"))
        if on_progress:
            on_progress(n, len(files))
    return bad


def build_manifest(source, revision, license_name, rows):
    """PURE. MODEL.json for these files. `rows` is [(name, bytes, sha256)]."""
    return {"schema": SCHEMA, "name": source.split("/")[-1], "source": source,
            "revision": revision, "license": license_name,
            "files": [{"name": n, "bytes": int(b), "sha256": s} for n, b, s in sorted(rows)]}


def write_manifest(doc, model_dir=MODEL_DIR):
    path = os.path.join(model_dir, MANIFEST)
    with open(path + ".part", "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    os.replace(path + ".part", path)


def _download(source, revision, name, model_dir):
    """One file of the pinned revision into the folder itself (a real file, not a link into a
    cache: the folder is the model)."""
    from huggingface_hub import hf_hub_download
    got = hf_hub_download(source, name, revision=revision)
    dest = os.path.join(model_dir, name)
    shutil.copyfile(got, dest + ".part")
    os.replace(dest + ".part", dest)


def _progress(n, total):
    print("PROGRESS %d/%d" % (n, total), flush=True)


def pin(source, model_dir=MODEL_DIR, revision=None, suffixes=WANTED_SUFFIXES, license_name=None):
    from huggingface_hub import HfApi
    info = HfApi().model_info(source, revision=revision, files_metadata=True)
    names = [s.rfilename for s in info.siblings if wanted(s.rfilename, suffixes)]
    if not any(n.endswith(WEIGHT_SUFFIXES) for n in names):
        print("ERR %s has no weights this worker can load" % source, flush=True)
        return 1
    license_name = license_name or next((t.split(":", 1)[1] for t in (info.tags or [])
                                         if t.startswith("license:")), "unknown")
    os.makedirs(model_dir, exist_ok=True)
    old = load_manifest(model_dir)
    rows = []
    for n, name in enumerate(names, 1):
        _download(source, info.sha, name, model_dir)
        p = os.path.join(model_dir, name)
        rows.append((name, os.path.getsize(p), sha256_of(p)))
        _progress(n, len(names))
    write_manifest(build_manifest(source, info.sha, license_name, rows), model_dir)
    # The last model's weights are not this model's: leave nothing the worker could open by
    # mistake.
    for f in (old or {}).get("files") or []:
        if f["name"] not in names:
            try:
                os.remove(os.path.join(model_dir, f["name"]))
            except OSError:
                pass
    print("OK pinned %s at %s: %d files, %.1f GB, licence %s" % (
        source, info.sha[:12], len(rows), sum(r[1] for r in rows) / 1e9, license_name), flush=True)
    return 0


def main(argv=None, model_dir=MODEL_DIR, suffixes=WANTED_SUFFIXES, what="describing"):
    """`model_dir`, `suffixes` and `what` are another model's (fetch_separator.py): the
    fetching, the pinning and the proof are the same for every model this repo holds."""
    ap = argparse.ArgumentParser(description="Fetch and verify Expurgate's %s model" % what)
    ap.add_argument("--dir", default=model_dir)
    ap.add_argument("--check", action="store_true", help="verify only")
    ap.add_argument("--pin", metavar="REPO", help="choose a model (rewrites MODEL.json)")
    ap.add_argument("--revision", help="with --pin: a commit, else the model's latest")
    ap.add_argument("--license", help="with --pin: the licence, when the hub does not say")
    a = ap.parse_args(argv)
    if a.pin:
        return pin(a.pin, a.dir, a.revision, suffixes, a.license)
    manifest = load_manifest(a.dir)
    if manifest is None:
        print("ERR no %s in %s" % (MANIFEST, a.dir), flush=True)
        return 1
    if not a.check:
        todo = missing(manifest, a.dir)
        for n, name in enumerate(todo, 1):
            try:
                _download(manifest["source"], manifest["revision"], name, a.dir)
            except Exception as e:  # noqa: BLE001 — whatever stops a download is the report
                print("ERR could not fetch %s: %s" % (name, str(e)[:300]), flush=True)
                return 1
            _progress(n, len(todo))
    bad = verify(manifest, a.dir, _progress if a.check else None)
    if bad:
        print("ERR %s" % "; ".join("%s %s" % b for b in bad), flush=True)
        return 1
    print("OK %s at %s: %d files, %.1f GB" % (
        manifest["name"], manifest["revision"][:12], len(manifest["files"]),
        sum(int(f["bytes"]) for f in manifest["files"]) / 1e9), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
