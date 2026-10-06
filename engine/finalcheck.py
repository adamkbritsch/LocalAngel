"""The FINAL CHECK's frames: every other source frame of a title, at native resolution.

User-dictated 2026-10-06: "for the final 'check' you need to do a full resolution review on
alternating frames of the entire episode/movie". The ground-truth passes before it read every
SAMPLED frame — stride 12, about two a second — off contact sheets at 640 px a cell, which is how a
borderline region's edge or a small figure in the background gets judged at a resolution that cannot
show it. This module only makes the pictures; the review that reads them is a workflow, and a title's
answer key is final only once that review has read every frame written here.

NAMED BY SOURCE FRAME, from the decode ORDINAL. Each file is `<n>.jpg` with n = ordinal x step, so
n is always a multiple of the step and the stride-12 frames every other tool uses are a subset of
these names. `-frame_pts` is NOT used: its value is in the container timebase, 1 ms for MKV, and a
filename in milliseconds would be read as a frame number by everything downstream.

THE SAME DECODE DECISIONS AS THE SCAN. HDR is taken from the scan's own segment map and tonemapped
with frames.tonemap_chain, so the reviewer sees the picture the detector saw — not a second grade
of it — and the file must have the scan's fingerprint, so a re-download that fetched a different
release is refused rather than reviewed against the wrong answer key.
"""

import json
import os
import shutil
import subprocess
import time

import frames as frames_mod
import probe as probe_mod
import versions

STEP = 2
JPEG_QUALITY = 3        # the scan's detail frames use -q:v 3; the review should not see worse
MANIFEST = "final.json"


def build_dense_command(ffmpeg, src, out_pattern, hdr, step=STEP, hwaccel=True, pix_fmt=None):
    """PURE. Decode once, keep every `step`th frame at native size, tonemap when HDR, write JPEGs
    numbered from 0 by ordinal."""
    chain = "[0:v:0]"
    if step > 1:
        chain += "select='not(mod(n,%d))'," % int(step)
    if hwaccel:
        chain += "hwdownload,format=%s," % frames_mod.hw_download_format(pix_fmt)
    chain += (frames_mod.tonemap_chain() if hdr else "format=yuv420p") + "[out]"
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y"]
    if hwaccel:
        cmd += ["-hwaccel", "videotoolbox", "-hwaccel_output_format", "videotoolbox_vld"]
    cmd += ["-i", src, "-filter_complex", chain, "-map", "[out]", "-fps_mode", "passthrough",
            "-start_number", "0", "-q:v", str(JPEG_QUALITY), out_pattern]
    return cmd


def expected_count(total_frames, step=STEP):
    """PURE. Frames 0, step, 2*step ... below total_frames."""
    total_frames, step = int(total_frames), int(step)
    if total_frames <= 0 or step <= 0:
        return 0
    return (total_frames + step - 1) // step


def name_by_source(tmp_dir, out_dir, step=STEP):
    """Move ordinal-named JPEGs from tmp_dir into out_dir as <ordinal*step>.jpg. Returns the count.

    Ordinals are read from the filenames ffmpeg wrote (0.jpg, 1.jpg ...), not from a sorted listing
    position, so a gap in the output is a gap in the result rather than a silent shift of every frame
    after it onto the wrong number."""
    os.makedirs(out_dir, exist_ok=True)
    n = 0
    for name in os.listdir(tmp_dir):
        stem, ext = os.path.splitext(name)
        if ext.lower() != ".jpg" or not stem.isdigit():
            continue
        os.replace(os.path.join(tmp_dir, name), os.path.join(out_dir, "%d.jpg" % (int(stem) * step)))
        n += 1
    return n


def count_ok(got, expected, slack=1):
    """PURE. A decode may legitimately end one frame early or late against the container's count;
    anything further off means frames were dropped or invented and the numbering cannot be trusted."""
    return expected > 0 and abs(int(got) - int(expected)) <= slack


def extract(src, out_dir, sm, step=STEP, ffmpeg=versions.FFMPEG, timeout=None, hwaccel=True):
    """(ok, reason, count). Writes out_dir/<n>.jpg for every `step`th source frame and a manifest.

    Refuses a file whose fingerprint is not the scan's. Writes into a sibling .partial directory and
    only moves frames into place once ffmpeg has exited cleanly, so an interrupted run never leaves a
    directory that looks complete."""
    fp = probe_mod.fingerprint(src)
    if fp != sm.get("fingerprint"):
        return False, "fingerprint %s is not the scan's %s — a different file" % (
            fp, sm.get("fingerprint")), 0
    media = sm.get("media") or {}
    total = int(media.get("total_frames") or 0)
    want = expected_count(total, step)
    if not want:
        return False, "the scan's map has no frame count", 0
    hdr = bool((sm.get("extraction") or {}).get("hdr"))
    vs = probe_mod.video_stream(probe_mod.probe(src)) or {}
    tmp = out_dir.rstrip("/") + ".partial"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    cmd = build_dense_command(ffmpeg, src, os.path.join(tmp, "%d.jpg"), hdr, step,
                              hwaccel=hwaccel, pix_fmt=vs.get("pix_fmt"))
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        shutil.rmtree(tmp, ignore_errors=True)
        return False, "ffmpeg timed out after %ss" % timeout, 0
    if r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        return False, "ffmpeg exited %d: %s" % (r.returncode, (r.stderr or "")[-400:]), 0
    got = len([n for n in os.listdir(tmp) if n.endswith(".jpg")])
    if not count_ok(got, want):
        shutil.rmtree(tmp, ignore_errors=True)
        return False, "decoded %d frame(s), expected %d — numbering cannot be trusted" % (got, want), 0
    n = name_by_source(tmp, out_dir, step)
    shutil.rmtree(tmp, ignore_errors=True)
    with open(os.path.join(out_dir, MANIFEST), "w") as f:
        json.dump({"fingerprint": fp, "source_name": sm.get("source_name"), "step": step,
                   "frames": n, "expected": want, "total_frames": total, "hdr": hdr,
                   "width": media.get("width"), "height": media.get("height"),
                   "seconds": round(time.time() - t0, 1), "created": time.time()}, f, indent=1)
    return True, "%d frame(s) every %d in %.0fs" % (n, step, time.time() - t0), n


def is_complete(out_dir):
    """True when a manifest says the extraction finished."""
    try:
        with open(os.path.join(out_dir, MANIFEST)) as f:
            return int(json.load(f).get("frames") or 0) > 0
    except (OSError, ValueError):
        return False


# ---- the review store: who checked which frames, and what they found ------------------------------
#
# User-dictated 2026-10-06: "that final 'review' should be able to be conducted by the user (user is
# either me or ai)". So the check is not a script's private output: it is one store per title that a
# person in the app and an AI workflow both write to, chunk by chunk, each review stamped with its
# judge. A title's answer key is FINAL when every chunk has at least one review. Mixed is fine — Adam
# can take the scenes he wants and leave the rest to the AI, and the store says which was which.

CHUNK_FRAMES = 30                   # 30 kept frames = 60 source frames = 2.5 s at 24 fps
JUDGES = ("human", "claude")
LABELS = ("FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "FEMALE_GENITALIA_EXPOSED",
          "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED", "gore")
STORE_DIR = os.path.expanduser("~/.expurgate/finalcheck")
STORE_SCHEMA = 1
# Runs of a label are bridged across this many missing kept frames (24 source frames, one second at
# 24 fps — the same second the first pass bridged with one missing sample at stride 12).
BRIDGE_SAMPLES = 11
# A finding within this many source frames of a first-pass region of the same label is the same thing.
NEAR = 24


def store_path(fingerprint, state_dir=STORE_DIR):
    return os.path.join(state_dir, "%s.json" % fingerprint)


def frames_in(final_dir):
    """Sorted source frame numbers present as <n>.jpg."""
    return sorted(int(n[:-4]) for n in os.listdir(final_dir)
                  if n.endswith(".jpg") and n[:-4].isdigit())


def new_store(fingerprint, source_name, scan_dir, frames, step=STEP, chunk_frames=CHUNK_FRAMES):
    """PURE. An empty store: the title's kept frames cut into chunks, none reviewed."""
    frames = sorted(int(f) for f in frames)
    chunks = [{"id": "c%05d" % (i // chunk_frames), "frames": frames[i:i + chunk_frames],
               "reviews": []} for i in range(0, len(frames), chunk_frames)]
    return {"schema": STORE_SCHEMA, "fingerprint": fingerprint, "source_name": source_name,
            "scan_dir": scan_dir, "step": int(step), "chunks": chunks, "verdicts": {}}


def chunk_by_id(store, cid):
    for c in store.get("chunks") or []:
        if c["id"] == cid:
            return c
    return None


def record(store, cid, judge, findings, minor=(), seen=None, now=None, note=""):
    """Mutates. (ok, reason). One reviewer's verdict on one whole chunk.

    `seen` is how many of the chunk's frames the reviewer actually looked at, and it must be all of
    them: a review that stopped part-way is not a review of the chunk, and recording it would mark
    frames checked that nobody saw. Findings must name frames of THIS chunk and labels this check
    knows, so a typo or a misread frame number is refused rather than turned into truth."""
    c = chunk_by_id(store, cid)
    if c is None:
        return False, "no chunk %s" % cid
    if judge not in JUDGES:
        return False, "judge must be one of %s" % (JUDGES,)
    if seen is None or int(seen) < len(c["frames"]):
        return False, "reviewer saw %s of %d frame(s) — a partial look is not a review" % (
            seen, len(c["frames"]))
    mine = set(c["frames"])
    rows = []
    for f in findings or []:
        fr, lb = int(f["frame"]), f.get("label")
        if fr not in mine:
            return False, "finding on frame %d, which is not in chunk %s" % (fr, cid)
        if lb not in LABELS:
            return False, "unknown label %r" % lb
        rows.append({"frame": fr, "label": lb, "note": str(f.get("note") or "")[:300],
                     "side": f.get("side") or ""})
    bad_minor = [int(m) for m in minor or () if int(m) not in mine]
    if bad_minor:
        return False, "minor flag on frame(s) %s outside chunk %s" % (bad_minor, cid)
    c["reviews"].append({"judge": judge, "at": now if now is not None else time.time(),
                         "findings": rows, "minor": sorted({int(m) for m in minor or ()}),
                         "note": str(note or "")[:300]})
    return True, "%s recorded %d finding(s) on %s" % (judge, len(rows), cid)


def progress(store):
    """PURE. How far the final check has got."""
    chunks = store.get("chunks") or []
    by_judge = {j: 0 for j in JUDGES}
    checked = frames_checked = n_find = 0
    for c in chunks:
        if c["reviews"]:
            checked += 1
            frames_checked += len(c["frames"])
            for j in {r["judge"] for r in c["reviews"]}:
                by_judge[j] = by_judge.get(j, 0) + 1
            n_find += sum(len(r["findings"]) for r in c["reviews"])
    return {"chunks": len(chunks), "checked": checked, "unchecked": len(chunks) - checked,
            "by_judge": by_judge, "frames": sum(len(c["frames"]) for c in chunks),
            "frames_checked": frames_checked, "findings": n_find,
            "complete": bool(chunks) and checked == len(chunks)}


def next_unchecked(store, after=None):
    """PURE. The first unreviewed chunk (after chunk id `after`, wrapping), or None."""
    chunks = store.get("chunks") or []
    start = 0
    if after:
        ids = [c["id"] for c in chunks]
        start = ids.index(after) + 1 if after in ids else 0
    for c in chunks[start:] + chunks[:start]:
        if not c["reviews"]:
            return c
    return None


def checked_spans(store):
    """PURE. [(lo, hi)] source-frame spans covered by reviewed chunks, merged."""
    step = int(store.get("step") or STEP)
    spans = sorted((c["frames"][0], c["frames"][-1] + step)
                   for c in store.get("chunks") or [] if c["reviews"] and c["frames"])
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(s) for s in out]


def _key(frame, label):
    return "%d|%s" % (int(frame), label)


def findings_of(store):
    """PURE. [(frame, label, note, judge)] every reviewer reported — minus frames any reviewer flagged
    as a possible minor (excluded entirely, as in the first pass) and minus findings a tie-break
    reader judged absent."""
    minor = set()
    for c in store.get("chunks") or []:
        for r in c["reviews"]:
            minor.update(r.get("minor") or [])
    verdicts = store.get("verdicts") or {}
    out = []
    for c in store.get("chunks") or []:
        for r in c["reviews"]:
            for f in r["findings"]:
                if f["frame"] in minor:
                    continue
                if (verdicts.get(_key(f["frame"], f["label"])) or {}).get("verdict") == "absent":
                    continue
                out.append((f["frame"], f["label"], f.get("note") or "", r["judge"]))
    return out


def disagreements(store, truth):
    """PURE. Where the final check and the first-pass answer key disagree, inside checked spans:

      new          a final-check finding with no first-pass region of the same label within NEAR
      unconfirmed  a first-pass region the final check never reported (same label, within NEAR)

    Each needs a third reader. Already-settled items (a verdict exists) are left out."""
    spans = checked_spans(store)
    inside = lambda a, b: any(lo < b and a < hi for lo, hi in spans)
    verdicts = store.get("verdicts") or {}
    first = [r for r in truth.get("regions") or []
             if not str(r.get("id", "")).startswith("f") and r.get("label") in LABELS]
    found = findings_of(store)
    new, unconfirmed = [], []
    for fr, lb, note, judge in found:
        if _key(fr, lb) in verdicts:
            continue
        if not any(r["label"] == lb and r["start_frame"] - NEAR <= fr < r["end_frame"] + NEAR
                   for r in first):
            new.append({"frame": fr, "label": lb, "note": note, "judge": judge})
    for r in first:
        if not inside(r["start_frame"], r["end_frame"]) or ("region:" + r["id"]) in verdicts:
            continue
        if not any(lb == r["label"] and r["start_frame"] - NEAR <= fr < r["end_frame"] + NEAR
                   for fr, lb, _n, _j in found):
            unconfirmed.append({"region": r["id"], "label": r["label"],
                                "start_frame": r["start_frame"], "end_frame": r["end_frame"],
                                "note": r.get("note") or ""})
    return {"new": new, "unconfirmed": unconfirmed}


def set_verdict(store, key, verdict, judge, reason=""):
    """Mutates. key is "<frame>|<label>" for a final-check finding or "region:<id>" for a first-pass
    region; verdict is present | absent | unsure."""
    if verdict not in ("present", "absent", "unsure"):
        raise ValueError("verdict must be present, absent or unsure")
    store.setdefault("verdicts", {})[key] = {"verdict": verdict, "judge": judge,
                                             "reason": str(reason or "")[:300]}


def to_truth(store, truth):
    """Mutates `truth`. The final check's findings become regions (id prefix "f", provenance "hand"
    when a human reported any frame of the run, else "claude"), earlier final regions are replaced,
    first-pass regions a tie-break judged absent are removed, and every checked span is recorded as
    examined. Returns a report."""
    import truth as truth_mod
    step = int(store.get("step") or STEP)
    found = findings_of(store)
    human = {(f, lb) for f, lb, _n, j in found if j == "human"}
    regions = truth_mod.regions_from_frames(
        [(f, lb, n) for f, lb, n, _j in found], step,
        lambda lb: "violence" if lb == "gore" else "nudity", rid_prefix="f",
        provenance="claude", max_gap=BRIDGE_SAMPLES)
    for r in regions:
        if any(lb == r["label"] and r["start_frame"] <= f < r["end_frame"] for f, lb in human):
            r["provenance"] = "hand"
    verdicts = store.get("verdicts") or {}
    gone = {k.split(":", 1)[1] for k, v in verdicts.items()
            if k.startswith("region:") and v.get("verdict") == "absent"}
    before = truth.get("regions") or []
    removed = [r for r in before if r.get("id") in gone and not str(r.get("id", "")).startswith("f")]
    kept = [r for r in before
            if not str(r.get("id", "")).startswith("f") and r.get("id") not in gone]
    truth["regions"] = kept + regions
    for lo, hi in checked_spans(store):
        truth_mod.add_examined(truth, lo, hi)
    if truth.get("examined_categories") is None:
        truth["examined_categories"] = ["nudity", "violence"]
    truth["final_check"] = progress(store)
    return {"final_regions": len(regions), "removed_first_pass": len(removed),
            "kept_first_pass": len(kept), "progress": truth["final_check"]}


def save_store(store, path):
    """Atomic, like every other durable file here."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(store, f)
    os.replace(tmp, path)
    return path


def load_store(path):
    try:
        with open(path) as f:
            s = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable %s: %s" % (path, e)
    if s.get("schema") != STORE_SCHEMA:
        return None, "schema %s, expected %s" % (s.get("schema"), STORE_SCHEMA)
    return s, "loaded"



# ---- shared access: the app's server and the AI importer both write the store --------------------

class locked(object):
    """`with locked(path) as (store, save):` — load, mutate, save under an exclusive flock.

    The app's server records a person's chunks while an AI import may be recording Claude's into the
    same file; without the lock the later writer silently drops the earlier one's reviews."""

    def __init__(self, path):
        self.path = path
        self.fh = None

    def __enter__(self):
        import fcntl
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.fh = open(self.path + ".lock", "a+")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        store, why = load_store(self.path)
        if store is None:
            self.__exit__(None, None, None)
            raise IOError(why)
        return store, (lambda: save_store(store, self.path))

    def __exit__(self, *exc):
        import fcntl
        if self.fh:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
            self.fh.close()
            self.fh = None
        return False


def chunk_view(store, chunk):
    """PURE. What a reviewer needs to show one chunk: each frame's picture and timecode position,
    plus who has already reviewed it. Paths point at the native-resolution frames."""
    scan = store.get("scan_dir") or ""
    return {"id": chunk["id"],
            "index": next((i for i, c in enumerate(store["chunks"]) if c["id"] == chunk["id"]), 0),
            "frames": [{"frame": f, "path": os.path.join(scan, "final", "%d.jpg" % f)}
                       for f in chunk["frames"]],
            "reviewed_by": sorted({r["judge"] for r in chunk["reviews"]})}


def summary(fingerprint, state_dir=STORE_DIR):
    """The selected film's final-check progress for the app's state poll, or None when this title
    has no final-check frames yet (the app then hides the control rather than showing it inert)."""
    path = store_path(fingerprint, state_dir)
    if not os.path.exists(path):
        return None
    s, _why = load_store(path)
    return progress(s) if s else None

# ---- command line ------------------------------------------------------------------------------

def _scan_store(scan, state_dir=STORE_DIR):
    """(store, path) for a scan dir, created from its final/ frames when absent. Reviews already in
    an existing store are never touched."""
    man = json.load(open(os.path.join(scan, "final", MANIFEST)))
    path = store_path(man["fingerprint"], state_dir)
    if os.path.exists(path):
        s, why = load_store(path)
        if s is None:
            raise SystemExit(why)
        return s, path
    s = new_store(man["fingerprint"], man.get("source_name"), os.path.abspath(scan),
                  frames_in(os.path.join(scan, "final")), step=int(man.get("step") or STEP))
    save_store(s, path)
    return s, path


def _truth_for(scan, store):
    import glob
    import truth as truth_mod
    sm = json.load(open(sorted(glob.glob(os.path.join(scan, "maps", "*.json")))[0]))
    if sm.get("fingerprint") != store["fingerprint"]:
        raise SystemExit("the scan's map is %s but the final check is %s" % (
            sm.get("fingerprint"), store["fingerprint"]))
    tdir = os.path.expanduser("~/.expurgate/truth")
    tpath = truth_mod.truth_path(tdir, store["fingerprint"])
    t, _why = truth_mod.load(tpath) if os.path.exists(tpath) else (None, "")
    if not t:
        media = sm.get("media") or {}
        t = truth_mod.new_truth(sm["fingerprint"], sm.get("source_name"), media.get("rate"),
                                media.get("total_frames"), media.get("active_area"))
    return t, tpath


def _result_list(path):
    with open(path) as f:
        raw = json.load(f)
    return (raw.get("result") if isinstance(raw, dict) else raw) or []


def _import_ai(store, save, results):
    """Record each AI-reviewed chunk as judge claude. A chunk whose reader did not report reading
    both halves of every frame is refused by record(), so it stays unchecked and gets re-run."""
    by_frames = {tuple(c["frames"]): c["id"] for c in store["chunks"]}
    ok = bad = 0
    for path_in in results:
        for r in _result_list(path_in):
            if not r:
                bad += 1
                continue
            cid = by_frames.get(tuple(r.get("frames") or []))
            if cid is None:
                print("  no chunk has frames %s..%s — skipped" % (
                    (r.get("frames") or ["?"])[0], (r.get("frames") or ["?"])[-1]))
                bad += 1
                continue
            seen = int(r.get("images_read") or 0) // 2   # two halves a frame
            good, why = record(store, cid, "claude", r.get("findings") or [],
                               r.get("minor_concern_frames") or [], seen=seen,
                               note=(r.get("summary") or "")[:300])
            if good:
                ok += 1
            else:
                bad += 1
                print("  %s refused: %s" % (cid, why))
    save()
    print("recorded %d chunk review(s), refused %d; %s" % (ok, bad, json.dumps(progress(store))))
    return 0 if not bad else 1


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="The final check: every other frame, reviewed by a "
                                             "person or by Claude, into the title's answer key")
    ap.add_argument("--state-dir", default=STORE_DIR, help="where final-check stores live")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("init", "progress", "truth"):
        sub.add_parser(name).add_argument("scan")
    ia = sub.add_parser("import-ai", help="record an AI review workflow's chunks as judge claude")
    ia.add_argument("scan")
    ia.add_argument("results", nargs="+")
    dg = sub.add_parser("disagreements", help="what the final check and the first pass disagree on")
    dg.add_argument("scan")
    dg.add_argument("--out", required=True)
    vd = sub.add_parser("verdicts", help="record a tie-break workflow's verdicts")
    vd.add_argument("scan")
    vd.add_argument("results", nargs="+")
    vd.add_argument("--judge", default="claude", choices=JUDGES)
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    store, path = _scan_store(a.scan, a.state_dir)

    if a.cmd == "init":
        p = progress(store)
        print("%s: %d chunk(s), %d frame(s), %d checked\n  %s" % (
            store.get("source_name"), p["chunks"], p["frames"], p["checked"], path))
        return 0
    if a.cmd == "progress":
        print(json.dumps(progress(store), indent=1))
        return 0
    if a.cmd == "import-ai":
        with locked(path) as (store, save):
            return _import_ai(store, save, a.results)
    if a.cmd == "disagreements":
        t, _tp = _truth_for(a.scan, store)
        d = disagreements(store, t)
        with open(a.out, "w") as f:
            json.dump(d, f, indent=1)
        print("%d new finding(s), %d unconfirmed first-pass region(s) -> %s" % (
            len(d["new"]), len(d["unconfirmed"]), a.out))
        return 0
    if a.cmd == "verdicts":
        n = 0
        with locked(path) as (store, save):
            for path_in in a.results:
                for item in _result_list(path_in):
                    for v in (item or {}).get("items") or []:
                        set_verdict(store, v["key"], v["verdict"], a.judge, v.get("reason") or "")
                        n += 1
            save()
        print("recorded %d verdict(s)" % n)
        return 0
    if a.cmd == "truth":
        import truth as truth_mod
        t, tpath = _truth_for(a.scan, store)
        rep = to_truth(store, t)
        truth_mod.save(t, tpath, now=time.time())
        print("final regions %d; first-pass kept %d, removed %d; %d/%d chunk(s) checked%s\n  %s" % (
            rep["final_regions"], rep["kept_first_pass"], rep["removed_first_pass"],
            rep["progress"]["checked"], rep["progress"]["chunks"],
            " — FINAL" if rep["progress"]["complete"] else "", tpath))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
