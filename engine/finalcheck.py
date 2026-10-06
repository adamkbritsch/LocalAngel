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
