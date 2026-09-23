"""Pass 2's masked render: the same pixels back out, with black rectangles and the source's own RPU.

This is Visionary's proven dvcap/remux path with a mask filter inserted into the decode. Nothing
about the Dolby Vision handling is new, deliberately — it is the part that has already been made
to work, and the four frame-count gates below are the ones that make it safe.

THE TWO SILENT KILLERS, measured 2026-09-23:

  - `ffmpeg -c:v libx265 -dolbyvision 1` misaligns the RPU by EXACTLY 23 frames. The payloads are
    carried but attached to the wrong pictures, so the whole file's L1 brightness and L2/L3/L4 trims
    are about a second out of step and the first 23 RPUs are dropped. No standard verification tool
    catches it.
  - `-dolbyvision auto` — the DEFAULT — silently produces no Dolby Vision at all on a Profile 8.1
    source.

Neither can happen here, by construction: ffmpeg's libx265 wrapper is never used. Decoded frames go
to the standalone x265 binary as y4m, and x265 interleaves the RPU itself from a slice cut for that
exact segment. That is Visionary's key insight — a segment is then byte-for-byte the same kind of
encode as the proven whole-file path, with no post-hoc inject and no RPU-order guessing.

Masking does not change frame count, so the source's RPU lines up one-to-one. If it ever does not,
the gates fail the stage and ship nothing.
"""

import json
import os
import subprocess

import versions

FFMPEG = versions.FFMPEG
FFPROBE = versions.FFPROBE
X265 = versions.X265
DOVI_TOOL = versions.DOVI_TOOL
MKVMERGE = versions.MKVMERGE

X265_PRESET = "slow"
X265_CRF = 16
AUDIO_BITRATE = "640k"          # E-AC3, the one filtered track (user-dictated)
FALLBACK_MASTER_DISPLAY = "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)"


# ---- pure command builders -------------------------------------------------------------

def build_rpu_extract_command(dovi_tool, src, rpu_out, mode=None):
    """PURE. Pull the RPU out of the source. dovi_tool 2.3.0 reads MKV directly.

    `mode=2` rewrites a Profile 7 dual-layer RPU to be 8.1-compatible on the way out, which is how
    a P7 source becomes a maskable single-layer master. `-m` is a GLOBAL flag and must precede the
    subcommand."""
    head = [dovi_tool] + (["-m", str(mode)] if mode is not None else [])
    return head + ["extract-rpu", "-i", src, "-o", rpu_out]


def build_rpu_edit_config(a, b, total):
    """PURE. dovi_tool `editor` config keeping only RPU frames [a, b).

    Empty removes means the whole file, which the caller turns into a plain copy."""
    remove = []
    if a > 0:
        remove.append("0-%d" % (a - 1))
    if b < total:
        remove.append("%d-%d" % (b, total - 1))
    return {"remove": remove}


def build_seg_decode_command(ffmpeg, src, seek_seconds, frames, mask_filter=None):
    """PURE. Decode [a, a+frames) to 10-bit y4m on stdout, with the mask painted in.

    The mask goes HERE rather than in a separate pass because an opaque rectangle needs no colour
    management — it is a constant YUV triple — so painting it into the PQ-coded frames before they
    reach the encoder is exact and costs nothing.

    Input `-ss` at the frame's MIDPOINT, never at a/fps: that can round up to frame a+1 and
    silently misalign every RPU in the segment. And no container start_time term — ffmpeg's input
    -ss is already relative to file start, and adding it shifted every non-first segment by ~48
    frames when Visionary tried."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"]
    if seek_seconds is not None:
        cmd += ["-ss", "%.6f" % seek_seconds]
    cmd += ["-i", src, "-map", "0:v:0", "-frames:v", str(frames)]
    if mask_filter:
        cmd += ["-vf", mask_filter]
    cmd += ["-pix_fmt", "yuv420p10le", "-strict", "-1", "-f", "yuv4mpegpipe", "-"]
    return cmd


def build_x265_command(x265, rpu, out_hevc, cap_mbps, master_display=None, max_cll=None,
                       crf=X265_CRF, preset=X265_PRESET):
    """PURE. Native-DV x265: CRF quality under a hard VBV ceiling, RPU interleaved by x265 itself.

    repeat-headers/aud/hrd are DV conformance requirements. `--aud` is also load-bearing for
    verification: it puts one access-unit delimiter per frame, which is what lets the frame count be
    read by a packet scan instead of a full decode.

    The VBV cap is a player guard, not a quality setting — Visionary measured 138.9 Mbps 1-second
    peaks out of a VideoToolbox export, which is what made the SHIELD stutter."""
    cap_kbps = int(cap_mbps) * 1000
    cmd = [x265, "--y4m", "-", "--output", out_hevc,
           "--preset", preset, "--crf", str(crf), "--output-depth", "10",
           "--vbv-maxrate", str(cap_kbps), "--vbv-bufsize", str(cap_kbps),
           "--repeat-headers", "--aud", "--hrd",
           "--dolby-vision-profile", "8.1", "--dolby-vision-rpu", rpu,
           "--range", "limited", "--colorprim", "bt2020",
           "--transfer", "smpte2084", "--colormatrix", "bt2020nc",
           "--master-display", master_display or FALLBACK_MASTER_DISPLAY]
    if max_cll:
        cmd += ["--max-cll", max_cll]
    return cmd


def build_audio_command(ffmpeg, src, audio_index, mute_spans, out_path, rate,
                        bitrate=AUDIO_BITRATE):
    """PURE. The one filtered audio track: E-AC3, with the approved mutes applied.

    A mute changes PCM samples, so the track must be decoded and re-encoded — Atmos survives no
    re-encode, which is why the filtered edition ships one E-AC3 track and the untouched original
    keeps its Atmos (user-dictated). E-AC3 direct-plays on every client in the house.

    Mutes are expressed as `volume=enable=` ranges in SECONDS rather than frames, because audio has
    no frames; the caller converts from the frame-exact spans."""
    parts = []
    for lo, hi in mute_spans or []:
        parts.append("volume=enable='between(t,%.3f,%.3f)':volume=0" % (lo, hi))
    af = ",".join(parts) if parts else "anull"
    return [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", src, "-map", "0:a:%d" % audio_index, "-vn",
            "-af", af, "-c:a", "eac3", "-b:a", bitrate, out_path]


def build_mux_command(mkvmerge, hevc, audio, out, subs_from=None, fps=None):
    """PURE. Mux the injected elementary stream with the filtered audio.

    mkvmerge, not ffmpeg's mp4 muxer: measured 2026-09-23, the mov/mp4 muxer STRIPS the Dolby
    Vision configuration record on a plain stream copy while matroska preserves it. The library is
    96.7% MKV anyway."""
    cmd = [mkvmerge, "-o", out]
    if fps:
        cmd += ["--default-duration", "0:%sfps" % fps]
    cmd += [hevc, audio]
    if subs_from:
        cmd += ["--no-video", "--no-audio", subs_from]
    return cmd


def edition_name(source_name, tier):
    """PURE. The filtered copy's filename, as a Plex EDITION beside the original.

    The tier goes in the name: without it two filtered versions of one film are
    indistinguishable in the client, and Adam can legitimately want both a G and a PG-13 copy."""
    stem, ext = os.path.splitext(os.path.basename(source_name))
    return "%s {edition-Filtered %s}%s" % (stem, tier, ext or ".mkv")


# ---- verification ----------------------------------------------------------------------

def rpu_frame_count(rpu_path, dovi_tool=DOVI_TOOL):
    """GROUND TRUTH frame count — one RPU per coded picture.

    Not the container header: an nb_frames can over-report the decodable tail, and planning against
    it made dovi_tool's remove-ranges go out of range and permanently park an item in Visionary."""
    import re
    if not (rpu_path and os.path.exists(rpu_path)):
        return 0
    r = subprocess.run([dovi_tool, "info", "-i", rpu_path, "-s"],
                       capture_output=True, text=True)
    m = re.search(r"Frames:\s*(\d+)", r.stdout or "")
    return int(m.group(1)) if m else 0


def hevc_frame_count(path, ffprobe=FFPROBE):
    """Frame count of a raw HEVC ES by packet scan — exact because --aud gives one packet per
    frame, and a parse rather than a 30-50 s decode per segment."""
    if not (path and os.path.exists(path)):
        return 0
    r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets",
                        "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    import probe
    return probe.first_int_field(r.stdout)


def verify_output(out_path, source_frames, rpu_frames, ffprobe=FFPROBE):
    """(ok, reason). The ship gate. Inherited verbatim in spirit from Visionary's contract: there is
    NO degraded success. Any mismatch fails the stage and ships nothing, because a misaligned file
    IS the broken file."""
    import probe
    j = probe.probe(out_path, ffprobe)
    vs = probe.video_stream(j)
    if not vs:
        return False, "no video stream in the output"
    n = probe.packet_frame_count(out_path, ffprobe)
    if n != source_frames:
        return False, ("frame count changed: output %d != source %d — the mask filter must not "
                       "add or drop a frame" % (n, source_frames))
    if rpu_frames and n != rpu_frames:
        return False, ("RPU/output frame mismatch: rpu %d != output %d — the RPU donor is not "
                       "frame-aligned with the shipped video (shipped nothing)" % (rpu_frames, n))
    dv = probe.dv_info(vs)
    if not dv:
        return False, "Dolby Vision lost in the render"
    profile, compat, _el, _rpu = dv
    spelled = probe.dv_profile_string(profile, compat)
    if spelled != versions.DV_PROFILE_OUT:
        return False, "expected DV %s, got %s" % (versions.DV_PROFILE_OUT, spelled)
    return True, "verified %d frames, DV %s" % (n, spelled)
