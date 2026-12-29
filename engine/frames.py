"""Pass 1's single decode: one pass over the film producing every downstream artifact.

Decoding a 4K HEVC 10-bit film is the expensive thing, so it happens ONCE and fans out into the
720p review proxy, the SDR inference frames, and the 16 kHz mono audio for ASR.

Every choice below was MEASURED on this machine on 2026-09-22 against a real 21-minute 4K DV file:

  - VideoToolbox decode is 184 fps on 0.4 cores vs 47.8 fps on 4.3 cores in software. The option
    value is `videotoolbox_vld`; the natural spelling `videotoolbox` fails with a confusing
    format-negotiation error rather than a clear one.
  - Downscale BEFORE tonemapping: 2.4x faster on CPU scale, 4.4x with GPU scale_vt, at 57.9 dB
    PSNR — no measurable quality cost. There is no libplacebo in this ffmpeg, so tonemapping is
    CPU zimg and its cost scales with pixel count.
  - Sequential decode beats per-frame seeking by 13.6-34x (each input seek costs 1.412 s).
  - JPEG, never PNG: PNG cost 265 s / 449 MB against mjpeg's 105 s / 44.5 MB — 2.5x the entire
    rest of the pipeline.
  - The whole measured chain ran the film at 12.16x realtime.
"""

import os
import re
import subprocess
import sys

import cancel
import ffexpr
import procs
import timing
import versions

FFMPEG = versions.FFMPEG

# VideoToolbox exists on macOS only. On Linux (the ROG Ally worker host, 2026-12-26) decoding is
# software and the same graph runs on CPU scale instead of scale_vt, so the hwaccel default
# flips per platform in one place and no caller has to know about it.
DEFAULT_HWACCEL = sys.platform != "linux"

INFER_WIDTH = 640             # what the WHOLE-FRAME detector sees
INFER_HEIGHT = 360

# The DETAIL stream: full-resolution sampled frames for the person-crop tier. 0 means do not scale,
# and that is a MEASURED requirement rather than a preference. On 1,439 real frames of dense content,
# explicit-nudity detections went 3 (whole frame at 640) -> 4 (720p detail) -> 6 (1080p) -> 64
# (native). The curve is that sharp because resolution gates the tier TWICE: Vision itself found 1,086
# people at native against ~485 at 1080, so at reduced detail half the subjects never produce a crop
# at all, and each crop that does carries a quarter of the linear detail. The comment this replaces
# claimed NudeNet "re-crops per person at native res" — nothing did, and nothing could have, because
# the graph's first filter discarded the resolution before any branch could see it.
DETAIL_HEIGHT = 0
PROXY_HEIGHT = 480            # the review proxy: AVPlayer-safe H.264, since AVFoundation cannot open MKV
PROXY_FRAME_DIVISOR = 2       # proxy keeps every 2nd frame (~12 fps). See build_filter_complex.
CROP_SAMPLE_DIVISOR = 12      # cropdetect on every 12th surviving frame: letterboxing is a
                              # property of the whole film and one frame's answer is unreliable
PROXY_CRF = 23
ASR_RATE = 16000
TARGET_SAMPLE_FPS = 2.0
NOMINAL_PEAK_NITS = 100       # npl for the linear-light stage

_FRAME_FILE_RE = re.compile(r"(\d+)\.jpe?g$", re.IGNORECASE)


def filter_path(path):
    """PURE. A file path made safe to embed as a filter option inside a filtergraph.

    TWO LEVELS, per ffmpeg's "Notes on filtergraph escaping": the option parser splits on `:` and
    honours `'` and `\\`, then the graph parser treats `[ ] , ;` as structure. Live-caught
    2026-10-06 on Drive (2011): the scratch directory is named after the release file, so it held
    "[2160p UHD BluRay ...]", and the graph parser read that bracket as a pad label — "Trailing
    garbage after a filter: /cuts.txt[scdout]" — failing the scan the moment its 47 GB download
    finished. Verified against the real ffmpeg with brackets, `;`, `,`, `'` and `:` in the path."""
    lvl1 = "".join("\\" + c if c in "\\':" else c for c in str(path))
    return "".join("\\" + c if c in "\\'[],;" else c for c in lvl1)


def hw_download_format(pix_fmt):
    """PURE. The format a VideoToolbox surface must be downloaded AS, for this source.

    `hwdownload` cannot convert: the format has to match the surface's actual bit depth, so a
    10-bit source downloads as p010le and an 8-bit one as nv12. Getting it wrong is a hard failure
    ("Invalid output format p010le for hwframe download") that takes the whole extraction with it.

    DO NOT "fix" this with a format list. `format=p010le|nv12` looks like the general answer and is
    worse than the bug: measured 2026-09-23 it produces 6 frames from an 8-bit source and ZERO from
    a 10-bit one, while still exiting 0. That would have silently broken 96% of the library — every
    10-bit HEVC title — in a way that reports success.

    An UNKNOWN pix_fmt falls to p010le, not nv12. 96% of this library is 10-bit HEVC, so guessing
    8-bit on a probe failure would break the common case; guessing 10-bit fails loudly on the rare
    8-bit one instead, which is the right direction to be wrong in."""
    if not pix_fmt:
        return "p010le"
    return "nv12" if "10" not in pix_fmt else "p010le"


def is_hdr(color_transfer):
    """PURE. True when the stream needs tonemapping before an SDR-trained model sees it."""
    return (color_transfer or "").lower() in ("smpte2084", "arib-std-b67", "smpte428")


def tonemap_chain(npl=NOMINAL_PEAK_NITS, tonemap="hable", desat=0):
    """PURE. PQ/BT.2020 -> SDR BT.709. THE ORDER IS NOT NEGOTIABLE.

    tonemap only operates on linear light, so the stream must be linearized (zscale t=linear) and
    converted to float (gbrpf32le) first, then re-tagged afterwards. A plain scale+format leaves
    the frame still tagged smpte2084/bt2020 and hands the detector washed-out, wrong-hued garbage
    — which fails as unexplained misses, never as an error."""
    return ",".join([
        "zscale=tin=smpte2084:pin=bt2020:min=bt2020nc:rin=tv:t=linear:npl=%d" % npl,
        "format=gbrpf32le",
        "zscale=p=bt709",
        "tonemap=tonemap=%s:desat=%d" % (tonemap, desat),
        "zscale=t=bt709:m=bt709:r=tv",
        "format=yuv420p",
    ])


def window_expr(windows, divisor=1):
    """PURE. The `select` term that is 1 inside any of `windows` — inclusive (first, last) SOURCE
    frames — and 0 outside, or "" for no windows (keep everything). `divisor` rescales to a
    branch that already dropped frames: `n` in a select is the count of frames THAT FILTER has
    seen, so after the proxy's every-2nd-frame select a source frame f arrives as n = f/2. The
    windows must be disjoint (vidalign.frame_windows merges them) so the terms sum to 0 or 1."""
    terms = []
    for lo, hi in windows or []:
        lo, hi = int(lo), int(hi)
        a = -((-lo) // divisor)          # ceil: the first surviving frame at or after lo
        b = hi // divisor
        if b >= a:
            terms.append("between(n,%d,%d)" % (a, b))
    # NOT A FLAT SUM: ffmpeg nests one deeper per term and stops at 100 (ffexpr), and a violent
    # film has more marked scenes than that.
    return ffexpr.any_of(terms)


def build_filter_complex(stride, hdr, infer_w=INFER_WIDTH, infer_h=INFER_HEIGHT,
                         proxy_h=PROXY_HEIGHT, hwaccel=DEFAULT_HWACCEL, proxy_div=PROXY_FRAME_DIVISOR,
                         cuts_file=None, crop_file=None, crop_div=CROP_SAMPLE_DIVISOR,
                         pix_fmt="yuv420p10le", detail=False, detail_h=DETAIL_HEIGHT,
                         windows=None, detail_windows=None):
    """PURE. ONE decode feeding everything Pass 1 needs.

    `windows` / `detail_windows` (2026-12-27, the lean scan): when VidAngel's map fits the file,
    sampled frames are only wanted inside its marked scenes, and full-resolution detail frames
    only inside its nudity scenes. The windows go INTO the existing selects, so the expensive
    part of each branch (a 4K download, tonemap and JPEG per sampled frame) simply does not run
    for the rest of the film. The proxy, the cut detector and the crop detector still see every
    frame: review plays the whole film and shots are a property of all of it.

    Pass 1 used to decode the film THREE times — once to extract, once for cropdetect, once for
    scene scores — and the two structure passes cost more than the extraction they followed
    (measured 38-47 s against 15 s). They are all the same decode, so they are now branches of it.

    Placement is not arbitrary:
      - `scdet` sits on the FULL-RATE, PRE-tonemap branch. Full rate because a cut frame must be
        exact and decimation would put it within +-1 frame; pre-tonemap because it only needs luma
        differences and tonemapping first would cost the thing this change exists to save.
      - `cropdetect` sits AFTER the tonemap, because it looks for BLACK bars and in PQ "black" is
        Y=64 rather than 0, which its 8-bit-scaled `limit` does not expect. It is also heavily
        decimated: letterboxing is a property of the whole film, and one frame's answer is not
        trustworthy anyway.
      - the proxy and inference branches split after the single tonemap, as before."""
    if proxy_div < 1 or stride % proxy_div:
        proxy_div = 1
    inner = stride // proxy_div

    chains = []
    src_label = "[0:v:0]"
    if detail:
        # The detail branch is taken BEFORE the downscale, because that downscale is what threw the
        # resolution away. It is DECIMATED FIRST so the GPU scale, the hwdownload and the tonemap all
        # run only on sampled frames — at the library's 2 fps that is 12x less work than the proxy
        # branch does, and at stride 1 it is the same either way.
        chains.append("[0:v:0]split=2[dsrc][vmain]")
        src_label = "[vmain]"
        dchain = "[dsrc]"
        dwin = window_expr(detail_windows if detail_windows is not None else windows)
        if stride > 1 or dwin:
            dchain += "select='not(mod(n,%d))%s'," % (max(1, stride), ("*(%s)" % dwin) if dwin else "")
        if hwaccel:
            dchain += ("scale_vt=w=-2:h=%d," % detail_h if detail_h else "")
            dchain += "hwdownload,format=%s," % hw_download_format(pix_fmt)
        elif detail_h:
            dchain += "scale=w=-2:h=%d," % detail_h
        dchain += (tonemap_chain() if hdr else "format=yuv420p") + "[detail]"
        chains.append(dchain)

    head = src_label
    if hwaccel:
        head += "scale_vt=w=-2:h=%d,hwdownload,format=%s" % (proxy_h, hw_download_format(pix_fmt))
    else:
        head += "scale=w=-2:h=%d" % proxy_h

    if cuts_file:
        chains.append(head + "[dec]")
        chains.append("[dec]split=2[scd][tm]")
        chains.append("[scd]scdet=threshold=0,metadata=print:file=%s[scdout]" % filter_path(cuts_file))
        tm_in = "[tm]"
    else:
        chains.append(head + "[tm]")
        tm_in = "[tm]"

    tm = tm_in
    if proxy_div > 1:
        tm += "select='not(mod(n,%d))'," % proxy_div
    else:
        tm += ""
    tm += (tonemap_chain() if hdr else "format=yuv420p") + "[sdr]"
    chains.append(tm)

    if crop_file:
        chains.append("[sdr]split=3[p][i][c]")
        chains.append("[c]select='not(mod(n,%d))',cropdetect=limit=24:round=2:reset=0,"
                      "metadata=print:file=%s[cropout]" % (max(1, crop_div), filter_path(crop_file)))
    else:
        chains.append("[sdr]split=2[p][i]")
    chains.append("[p]setpts=PTS-STARTPTS[proxy]")
    iwin = window_expr(windows, proxy_div)
    if inner > 1 or iwin:
        chains.append("[i]select='not(mod(n,%d))%s',scale=w=%d:h=%d[infer]"
                      % (max(1, inner), ("*(%s)" % iwin) if iwin else "", infer_w, infer_h))
    else:
        chains.append("[i]scale=w=%d:h=%d[infer]" % (infer_w, infer_h))
    return ";".join(chains)


# ffmpeg's own progress report: a block of key=value lines every two seconds, to stdout.
# "frame=" counts the pictures written to the FIRST video output, which in the extract command
# is the sampled JPEGs (MEASURED 2026-12-27 on ffmpeg 8.1: the last "frame=" of a run is the
# number of JPEGs in the folder).
PROGRESS_ARGS = ["-nostats", "-stats_period", "2", "-progress", "pipe:1"]
_PROGRESS_FRAME = re.compile(r"^frame=\s*(\d+)\s*$")


def progress_frames(line):
    """PURE. The picture count from one line of ffmpeg's progress report, or None."""
    m = _PROGRESS_FRAME.match(str(line or ""))
    return int(m.group(1)) if m else None


def build_extract_command(ffmpeg, src, frames_dir, proxy_path, audio_path,
                          stride, hdr, audio_index=0, hwaccel=DEFAULT_HWACCEL, with_audio=True,
                          infer_w=INFER_WIDTH, infer_h=INFER_HEIGHT, proxy_h=PROXY_HEIGHT,
                          cuts_file=None, crop_file=None, pix_fmt="yuv420p10le",
                          detail_dir=None, detail_h=DETAIL_HEIGHT, windows=None,
                          detail_windows=None, asr_audio=True, progress=False, picture_start=0):
    """PURE. The single-decode command: inference JPEGs + review proxy + ASR audio in one pass.

    `progress=True` has ffmpeg say how far it is on STDOUT (PROGRESS_ARGS), which this command
    writes nothing else to; its errors stay alone on stderr, where the failure's reason is read.

    `asr_audio=False` leaves the WAV out: since 2026-12-27 the audio is pulled FIRST, by itself
    (build_audio_command), so the transcript and the VidAngel version check exist before this
    decode starts. The proxy keeps its own audio either way.

    EVERY TIME IN IT IS THE FILE'S OWN (`-copyts`), and the readers take the picture's start off
    (shots.parse_cuts, sample_consistency). Without it ffmpeg counts from whichever stream starts
    first, and the cuts of a film whose streams all start at 0.084 came out two frames early. The
    small copy begins at the first picture (`picture_start`), its sound too: it is read at
    frame / rate, and with a picture 1.9 s late that was another scene (2026-12-28).

    `-frame_pts 1` names each JPEG by its SOURCE pts, which is the whole point: combined with
    `-fps_mode passthrough` the sampled frames keep their native timebase, so the filename converts
    straight back to a source frame index. NEVER use the `fps` filter here — MEASURED, it rewrites
    the timebase to 1/N and the source index becomes unrecoverable.

    `with_audio=False` drops the ASR output and the proxy's audio map entirely. A `0:a:0?` optional
    map is NOT sufficient on its own: when the source has no audio the WAV output ends up with zero
    streams and ffmpeg fails the WHOLE command with "Output file does not contain any stream"
    (live-caught 2026-09-22 on a video-only DV excerpt). Silent films, video-only remuxes and
    Visionary's own DV masters all hit this."""
    import render
    clock = render.on_picture_clock(picture_start)
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y"]
    if progress:
        cmd += PROGRESS_ARGS
    if hwaccel:
        cmd += ["-hwaccel", "videotoolbox", "-hwaccel_output_format", "videotoolbox_vld"]
    cmd += ["-copyts", "-i", src,
            "-filter_complex", build_filter_complex(stride, hdr, infer_w, infer_h, proxy_h, hwaccel,
                                                    cuts_file=cuts_file, crop_file=crop_file,
                                                    pix_fmt=pix_fmt, detail=bool(detail_dir),
                                                    detail_h=detail_h, windows=windows,
                                                    detail_windows=detail_windows)]
    # inference frames
    cmd += ["-map", "[infer]", "-fps_mode", "passthrough", "-frame_pts", "1", "-q:v", "3",
            os.path.join(frames_dir, "%d.jpg")]
    # detail frames for the person-crop tier. The SAME -frame_pts naming as the inference stream,
    # which is what lets the two be joined by basename — both branches are decimated by the same
    # stride off the same decode, so a sampled frame has one name in both directories.
    if detail_dir:
        cmd += ["-map", "[detail]", "-fps_mode", "passthrough", "-frame_pts", "1", "-q:v", "3",
                os.path.join(detail_dir, "%d.jpg")]
    # review proxy (video from the shared decode, audio re-encoded alongside when present)
    cmd += ["-map", "[proxy]"]
    if with_audio:
        cmd += ["-map", "0:a:%d" % audio_index]
    cmd += ["-fps_mode", "passthrough",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(PROXY_CRF), "-pix_fmt", "yuv420p"]
    if with_audio:
        # STEREO. A 5.1 source with no channel-layout tag produces an AAC track ffmpeg labels
        # "unknown / 6 channels", and its own native aac DECODER-side encoder then refuses to
        # re-encode it — which made every review preview clip cut from this proxy 0 bytes. A review
        # proxy has no use for surround, and stereo is also what AVPlayer wants.
        cmd += ["-af", clock, "-ac", "2", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-movflags", "+faststart", proxy_path]
    # ASR audio — omitted entirely when there is none, never emitted as an empty output
    if with_audio and asr_audio:
        # The clock pads the head with silence so the WAV's sample 0 IS the first picture. Raw PCM
        # has nowhere to record a start offset, so without this a source whose audio stream starts
        # late (3.000 s on a real release here) yields a transcript on a clock shifted by exactly that
        # much, and every mute in the film is placed that far from its word with nothing to show it.
        # On the common case, both starting at 0, it pads nothing and is a no-op.
        cmd += ["-map", "0:a:%d" % audio_index, "-vn", "-ac", "1", "-ar", str(ASR_RATE),
                "-af", clock, "-c:a", "pcm_s16le", audio_path]
    # The analysis branches produce metadata files, not media; they still need a mapped sink.
    if cuts_file:
        cmd += ["-map", "[scdout]", "-f", "null", "-"]
    if crop_file:
        cmd += ["-map", "[cropout]", "-f", "null", "-"]
    return cmd


def build_audio_command(ffmpeg, src, audio_path, audio_index=0, picture_start=0):
    """PURE. The ASR WAV by itself — no picture decoded at all, so two and a half hours of film
    take about a minute. Mono, 16 kHz, and sample 0 is THE FIRST PICTURE (`picture_start`,
    the picture stream's start_time): the edition's sound is put on that clock too
    (render.on_picture_clock), and a word is muted where it was heard. It was the container's
    start until 2026-12-28, which is the same moment in all but 36 of 790 films."""
    import render
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-copyts", "-i", src,
            "-map", "0:a:%d" % audio_index, "-vn", "-sn", "-dn", "-ac", "1", "-ar", str(ASR_RATE),
            "-af", render.on_picture_clock(picture_start), "-c:a", "pcm_s16le", "-f", "wav",
            audio_path + ".part"]


def extract_audio(src, audio_path, audio_index=0, ffmpeg=FFMPEG, timeout=None, abort=None,
                  picture_start=0):
    """Run it. (ok, reason). Published atomically: a killed run must not leave half a WAV that a
    resume would transcribe as the whole film."""
    cmd = build_audio_command(ffmpeg, src, audio_path, audio_index, picture_start)
    try:
        r = procs.run_capture(cmd, timeout=timeout, abort=abort)
    except (subprocess.SubprocessError, OSError) as e:
        return False, "audio extract failed to start: %s" % e
    if r.aborted:
        return False, cancel.REASON
    part = audio_path + ".part"
    if r.returncode != 0 or not os.path.exists(part) or os.path.getsize(part) < 1024:
        try:
            os.unlink(part)
        except OSError:
            pass
        return False, "audio extract failed: %s" % "\n".join((r.stderr or "").splitlines()[-4:])
    os.replace(part, audio_path)
    return True, "extracted"


def expected_samples_in(total_frames, stride, windows):
    """PURE. expected_samples for a WINDOWED extraction: how many multiples of `stride` below
    total_frames fall inside the (disjoint, inclusive) windows. The coverage check must stay
    exact in the lean scan too — a decode that dies halfway leaves a correct prefix of the
    windows exactly as it leaves a correct prefix of the film."""
    if total_frames <= 0 or stride <= 0:
        return 0
    n = 0
    for lo, hi in windows or []:
        lo, hi = max(0, int(lo)), min(int(hi), int(total_frames) - 1)
        if hi < lo:
            continue
        n += hi // stride - (lo + stride - 1) // stride + 1
    return n


def build_cropdetect_command(ffmpeg, src, stride, hdr, samples=200, hwaccel=DEFAULT_HWACCEL):
    """PURE. Letterbox detection, sampled and accumulated.

    Per-frame cropdetect is NOT trustworthy — MEASURED: one sampled frame reported w=3626 x=214,
    a phantom 214 px crop from a dark scene, with the very next frame reporting the true
    w=3840 x=0. The caller must take the MAXIMUM extent across many samples, never a single frame.
    Runs at full resolution, because cropping is a property of the source geometry."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "info", "-y"]
    if hwaccel:
        cmd += ["-hwaccel", "videotoolbox"]
    vf = "select='not(mod(n,%d))',cropdetect=limit=24:round=2:reset=0" % stride
    cmd += ["-i", src, "-vf", vf, "-frames:v", str(samples), "-an", "-sn", "-f", "null", "-"]
    return cmd


_CROP_RE = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")
_CROP_META_RE = re.compile(r"lavfi\.cropdetect\.(x1|x2|y1|y2|w|h|x|y)=(-?\d+)")


def accumulate_crop_metadata(text, full_w, full_h, sample_w, sample_h):
    """PURE. cropdetect METADATA records -> (w, h, x, y) in SOURCE pixels.

    The folded graph runs cropdetect on the 480p tone-mapped branch, so its numbers are in that
    frame's coordinates and have to be scaled back. Letterbox bars scale proportionally, so this is
    exact up to the sample grid — and with `round=2` the residual is a couple of source pixels,
    which is nothing against a box that gets 35% padding.

    Takes the MAXIMUM extent across all records, never a single frame's answer: one sampled frame
    once reported a phantom 214 px crop from a dark scene while the very next reported the true full
    width. A too-TIGHT crop is the dangerous direction — it shrinks the active area and shifts every
    normalised box."""
    best = None
    cur = {}
    for m in _CROP_META_RE.finditer(text or ""):
        cur[m.group(1)] = int(m.group(2))
        if {"w", "h", "x", "y"} <= set(cur):
            w, h, x, y = cur["w"], cur["h"], cur["x"], cur["y"]
            cur = {}
            if w <= 0 or h <= 0:
                continue
            if best is None:
                best = [w, h, x, y]
                continue
            right = max(best[2] + best[0], x + w)
            bottom = max(best[3] + best[1], y + h)
            best[2] = min(best[2], x)
            best[3] = min(best[3], y)
            best[0] = right - best[2]
            best[1] = bottom - best[3]
    if best is None or not sample_w or not sample_h:
        return (full_w, full_h, 0, 0)
    sx = full_w / float(sample_w)
    sy = full_h / float(sample_h)
    w = min(full_w, int(round(best[0] * sx)))
    h = min(full_h, int(round(best[1] * sy)))
    x = max(0, int(round(best[2] * sx)))
    y = max(0, int(round(best[3] * sy)))
    return (w, h, x, y)


def accumulate_crop(stderr_text, full_w, full_h):
    """PURE. Widest crop seen across all samples -> (w, h, x, y), or the full frame.

    Takes the MAXIMUM extent rather than the last or most common value, because a dark scene
    produces a spuriously tight crop and a spurious crop that is too TIGHT is the one that hurts:
    it would shrink the active picture area and shift every normalised box."""
    best = None
    for m in _CROP_RE.finditer(stderr_text or ""):
        w, h, x, y = (int(g) for g in m.groups())
        if w <= 0 or h <= 0:
            continue
        if best is None:
            best = [w, h, x, y]
            continue
        right = max(best[2] + best[0], x + w)
        bottom = max(best[3] + best[1], y + h)
        best[2] = min(best[2], x)
        best[3] = min(best[3], y)
        best[0] = right - best[2]
        best[1] = bottom - best[3]
    if best is None:
        return (full_w, full_h, 0, 0)
    w, h, x, y = best
    return (min(w, full_w), min(h, full_h), max(0, x), max(0, y))


def pts_from_filename(name):
    """PURE. '12012.jpg' -> 12012. None when the name is not a `-frame_pts` filename."""
    m = _FRAME_FILE_RE.search(os.path.basename(name or ""))
    return int(m.group(1)) if m else None


def sampled_frames(frames_dir, stride):
    """[(source_frame, path)] for every extracted JPEG, ascending.

    The ORDINAL is authoritative, not the filename. `select='not(mod(n,stride))'` selects source
    frames 0, stride, 2*stride, ... deterministically, so the k-th file in numeric order IS source
    frame k*stride.

    The filename is only a cross-check. `-frame_pts 1` writes the pts in the FILTER GRAPH's output
    timebase, and that varies with the graph — live-caught 2026-09-22: the same stride-12 sampling
    produced filenames 0,12012,24024 (native 1/24000) through a plain -vf on a .mov, but 0,12,24
    (pts already equal to the frame index) through the split filter_complex on an .mkv. Deriving
    the index by dividing would have been right in one case and 1001x wrong in the other, silently."""
    try:
        names = os.listdir(frames_dir)
    except OSError:
        return []
    pairs = []
    for n in names:
        pts = pts_from_filename(n)
        if pts is not None:
            pairs.append((pts, os.path.join(frames_dir, n)))
    pairs.sort()
    return [(k * stride, path) for k, (_pts, path) in enumerate(pairs)]


def expected_samples(total_frames, stride):
    """PURE. How many frames `select='not(mod(n,stride))'` must emit for a film this long.

    Frames 0, stride, 2*stride, ... strictly below total_frames — so the count is the ceiling of
    total/stride, spelled without floats.

    This exists as its own function because the check it feeds is the one place Pass 1 has to fail
    closed. A decode that dies partway and still exits 0 leaves a correct PREFIX: every name is
    exactly k*stride, so sample_consistency passes, and Pass 1 reports success having looked at a
    fraction of the film. Nothing downstream can notice — Pass 2's gates are all frame-count
    identities between source, RPU and output, and a short SCAN disturbs none of them."""
    if total_frames <= 0 or stride <= 0:
        return 0
    return (int(total_frames) - 1) // int(stride) + 1


def cuts_frame_count(cuts_file):
    """(count). How many `frame:` lines a cuts.txt written by the scdet metadata=print path holds.

    metadata=print emits a `frame:<n>` line and three `lavfi.scd.*` lines for EVERY decoded frame,
    so a complete cuts.txt holds exactly one `frame:` line per source frame (verified on Saw's
    director's cut 2026-12-26: 147,980 frames, 591,920 lines, every key exactly 147,980 times).
    Only `frame:` is counted because it is the key ffmpeg does not rename between versions.

    Read in binary and counted with Python on purpose: a kill mid-decode leaves a correct PREFIX
    of this file that a size>0 check accepts, and BSD grep -c disagreed with itself by a few lines
    on the 591k-line file while this was being written down."""
    n = 0
    try:
        with open(cuts_file, "rb") as f:
            for raw in f:
                if raw.startswith(b"frame:"):
                    n += 1
    except OSError:
        return 0
    return n


def sample_consistency(frames_dir, stride, rate=None, time_base=None, start_time=None):
    """(ok, reason). Confirms the filenames agree with the ordinal rule under SOME interpretation.

    Accepts either spelling seen in the wild: the pts IS the frame index, or the pts converts to it
    via the container timebase. Disagreement means the graph did something unexpected to the
    timebase and the frame mapping cannot be trusted — which must fail loudly, because every
    detection downstream is anchored to these indices."""
    try:
        names = sorted(p for p in (pts_from_filename(n) for n in os.listdir(frames_dir))
                       if p is not None)
    except OSError:
        return False, "frames directory unreadable"
    if not names:
        return False, "no sampled frames were written"
    as_index = all(pts == k * stride for k, pts in enumerate(names))
    if as_index:
        return True, "pts is the frame index"
    if rate and time_base:
        converted = [timing.pts_to_frame(p, rate, time_base) for p in names]
        if all(c == k * stride for k, c in enumerate(converted) if c is not None):
            return True, "pts converts to the frame index via the container timebase"
    # A VIDEO STREAM THAT STARTS AFTER ZERO (live-caught 2026-10-06, The Sopranos S01E01: pts 1, 13,
    # 25 ...). The names then count from the stream's start, and the ordinal rule still holds — but
    # ONLY when the offset is exactly the container's own start time in frames. The same offset with
    # no start time behind it means the decode DROPPED a leading frame, ordinal k is really source
    # frame k*stride + 1, and every detection would land a frame early; that stays a refusal.
    r = timing.parse_rate(rate) if rate else None
    if r is not None and start_time not in (None, "", "N/A"):
        try:
            from fractions import Fraction
            off = int(round(Fraction(str(start_time)) * r))
        except (ValueError, ZeroDivisionError):
            off = 0
        if off > 0 and all(pts - off == k * stride for k, pts in enumerate(names)):
            return True, ("pts is the frame index counted from the video stream's start "
                          "(%d frame(s) in)" % off)
    return False, ("sampled frame numbering is inconsistent: first pts %s with stride %d"
                   % (names[:4], stride))


def extract(src, frames_dir, proxy_path, audio_path, rate, hdr, stride=None,
            audio_index=0, hwaccel=DEFAULT_HWACCEL, with_audio=True, ffmpeg=FFMPEG, timeout=None,
            cuts_file=None, crop_file=None, pix_fmt="yuv420p10le", detail_dir=None,
            abort=None, windows=None, detail_windows=None, asr_audio=True, on_frames=None,
            picture_start=0):
    """Run the single decode. Returns (ok, reason).

    `on_frames(n)` is called with the number of sampled frames written so far (live-caught
    2026-12-27 on the Ally: twenty-two minutes of "Extract frames" and nothing else).

    `abort` is a threading.Event. The decode is the longest uninterruptible thing in a scan — forty
    minutes for a feature — so it is the one that most needs a handle on it when the film it belongs
    to leaves the queue. A cancelled decode reports cancel.REASON, which the caller distinguishes
    from a failure: nothing is wrong with the film, it simply is not wanted any more."""
    if stride is None:
        stride = timing.sample_stride(rate, TARGET_SAMPLE_FPS)
    if not stride:
        return False, "unusable frame rate — refusing to sample"
    os.makedirs(frames_dir, exist_ok=True)
    if detail_dir:
        os.makedirs(detail_dir, exist_ok=True)
    cmd = build_extract_command(ffmpeg, src, frames_dir, proxy_path, audio_path,
                                stride, hdr, audio_index, hwaccel, with_audio,
                                cuts_file=cuts_file, crop_file=crop_file, pix_fmt=pix_fmt,
                                detail_dir=detail_dir, windows=windows,
                                detail_windows=detail_windows, asr_audio=asr_audio,
                                picture_start=picture_start,
                                progress=on_frames is not None)
    heard = None
    if on_frames is not None:
        def heard(line):
            n = progress_frames(line)
            if n is not None:
                on_frames(n)
    try:
        r = procs.run_capture(cmd, timeout=timeout, abort=abort, on_stdout=heard)
    except (subprocess.SubprocessError, OSError) as e:
        return False, "extract failed to start: %s" % e
    if r.aborted:
        return False, cancel.REASON
    if r.returncode != 0:
        tail = "\n".join((r.stderr or "").splitlines()[-6:])
        return False, "extract failed: %s" % tail
    return True, "extracted"
