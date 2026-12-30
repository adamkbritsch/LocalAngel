"""Pass 2's commands and gates: the film's own pictures back out, black ones where a scene is filtered,
and the source's own RPU.

This is Visionary's proven dvcap/remux path; the black pictures are swapped in behind the decoder
(framepipe.py). Nothing about the Dolby Vision handling is new, deliberately — it is the part that has
already been made to work, and the four frame-count gates below are the ones that make it safe.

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
encode as the proven whole-file path, with no RPU-order guessing. (A film without a mastering display is
the exception: x265 will not open for it, and dovi_tool puts the slice in after, build_rpu_inject_command.)

A black picture stands where a picture stood, so the frame count does not change and the source's RPU
lines up one-to-one. If it ever does not, the gates fail the stage and ship nothing.
"""

import json
import os
import re
import subprocess
import tempfile

import cancel
import procs
import versions

FFMPEG = versions.FFMPEG
FFPROBE = versions.FFPROBE
X265 = versions.X265
DOVI_TOOL = versions.DOVI_TOOL
MKVMERGE = versions.MKVMERGE

# Visionary's measured setting for 4K10 on this exact machine, not a guess — quality is carried by
# CRF plus a generous VBV rather than by preset. Measured here 2026-09-23 on a 4K DV clip:
#   preset fast   7.88 fps  -> 5.8 h for a 115-minute film
#   preset medium 6.70 fps  -> 6.9 h
# `slow` was in this slot for one afternoon and was my own invention; it made the first end-to-end
# render take 1,193 s for 61 seconds of video. Copying Visionary's proven number is the whole point.
X265_PRESET = "fast"
X265_CRF = 16
AUDIO_BITRATE = "640k"          # E-AC3, the one filtered track (user-dictated)

# FALLBACK_MASTER_DISPLAY IS GONE, and the reason is the gate this module already enforces on Dolby
# Vision. It held "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)" — BT.2020
# primaries, D65 white, 1000 nits — and build_x265_command passed it whenever the source carried no
# mastering display of its own.
#
# THE OUTPUT WAS INTERNALLY INCONSISTENT, which is worse than either alternative. A filtered edition is
# part re-encoded and part copied: encode_segment ran x265 and got the fabricated block, while
# copy_segment passes the source bitstream through byte for byte and got whatever the source had, which
# on such a film is nothing. So one file carried two different claims about how it was graded,
# depending on which minutes of it were masked, and which claim reached a player first depended on
# whether the film happened to open on a moment.
#
# AND THE CLAIM WAS NOT HARMLESS. A mastering display block is tone-mapping guidance: telling a display
# the content peaks at 1000 nits when the master was graded at 4000 makes it map to the wrong curve,
# and the picture comes out visibly different from the source. The promise of this project is the film
# with regions covered, not the film regraded.
#
# verify_output has refused exactly this shape of lie since it was written — "a file that arrived
# without an RPU and leaves declaring 8.1 would tell every player to look for an enhancement that is
# not there" — and build_x265_command's own comment refuses `--dolby-vision-profile` without an RPU on
# the same grounds. One line below the fabrication, `--max-cll` was already doing the right thing: it
# is passed only when content_light_to_x265 read one off the source. Two adjacent lines, two policies.
# Now there is one: what the source asserted, the output asserts, and nothing else.
#
# WHAT IT COSTS, stated plainly. A source with no mastering display produces an output with no
# mastering display, so a player that tone-maps better with ST2086 present gets the same treatment it
# already gave the original file — which is the only definition of "unchanged" that holds. If Dolby's
# profile 8.1 specification requires ST2086 in the base layer (I have not been able to verify this, and
# it is the one thing that would argue for fabricating), then a source lacking it was already
# non-conformant, the answer is to REFUSE such a source at the gate rather than to invent its grade,
# and today's mixed state is still worse than either. The alternative of re-encoding every copy segment
# to make the fabrication uniform costs the whole copy optimisation: measured 2026-09-23, 0.09 s to
# copy 1,440 frames of 4K DV against 183 s to re-encode them, so hours per film to make a metadata
# block consistent with itself.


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


def build_seg_decode_command(ffmpeg, src, seek_seconds, frames):
    """PURE. Decode [a, a+frames) to 10-bit y4m on stdout, exactly as the decoder makes it.

    NO FILTER, and there must never be one here again. The black screen used to be painted in
    this command by `drawbox`, which accepts 8-bit video only: ffmpeg wrapped it in converters
    without a word and every frame of the stretch, covered or not, lost two bits (measured
    2026-12-27; engine/framepipe.py). Covered frames are now swapped in after the decode, by
    frame number, so what leaves here is the source's picture bit for bit.

    Input `-ss` at the frame's MIDPOINT, never at a/fps: that can round up to frame a+1 and
    silently misalign every RPU in the segment. And no container start_time term — ffmpeg's input
    -ss is already relative to file start, and adding it shifted every non-first segment by ~48
    frames when Visionary tried.

    `-fps_mode passthrough`: FFMPEG KEEPS NO CLOCK HERE (live-caught 2026-12-28 on Drive; a
    check of the whole edition found the frame after one black screen was the hidden shot's
    last frame). y4m is a constant-rate format, so ffmpeg timed every frame against a steady
    clock and repeated or dropped frames to stay on it. The midpoint seek puts each frame
    half a frame off that clock, exactly where it rounds; Matroska keeps whole milliseconds,
    and a timestamp rounded UP tipped it over. MEASURED: 3 of Drive's 20 re-encoded stretches
    had a frame twice (always the fourth), 29 of 99 starts on a synthetic file. The count
    asked for was still the count that came, so every frame after the repeat sat one frame
    number late under its black screen, its captions and its Dolby Vision metadata, and the
    stretch's last frame was never encoded. This pipe counts frames; only the decoder's own
    frames, each once, may come down it. `-stats` is how the proof is read (read_decode_log)."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-stats"]
    if seek_seconds is not None:
        cmd += ["-ss", "%.6f" % seek_seconds]
    cmd += ["-i", src, "-map", "0:v:0", "-frames:v", str(frames), "-fps_mode", "passthrough"]
    cmd += ["-pix_fmt", "yuv420p10le", "-strict", "-1", "-f", "yuv4mpegpipe", "-"]
    return cmd


_STATS_LINE = re.compile(r"^\s*frame=\s*\d+\s")
_DUP_DROP = re.compile(r"\bdup=(\d+)\s+drop=(\d+)")


def read_decode_log(text):
    """PURE. (errors, repeated, dropped) from the decode's stderr.

    With `-stats` ffmpeg writes its progress there too, a line every half second ending in a
    carriage return. Those lines are where it admits to a frame it repeated or dropped ("dup=1
    drop=0", printed only once either is not zero); everything else is what it complained of,
    and that is kept apart so a failed decode's reason never reads "frame= 213 fps= 71"."""
    errors, dup, drop = [], 0, 0
    for line in re.split(r"[\r\n]+", text or ""):
        if _STATS_LINE.match(line):
            m = _DUP_DROP.search(line)
            if m:
                dup, drop = max(dup, int(m.group(1))), max(drop, int(m.group(2)))
        elif line.strip():
            errors.append(line)
    return "\n".join(errors), dup, drop


def decode_frames_verdict(repeated, dropped):
    """PURE. None, or why a decoded stretch cannot be used: a frame the decoder added or left
    out moves every frame after it to another frame number, and the count still comes out
    right. Never a degraded success (the gates' rule): the stretch is refused."""
    if not repeated and not dropped:
        return None
    return ("the decoder repeated %d and dropped %d frame(s) to keep a steady rate: every frame "
            "after it would be on the wrong frame number, under the wrong black screen"
            % (int(repeated), int(dropped)))


def build_seg_copy_command(ffmpeg, src, copy_seek, frames, out_hevc, opening=False):
    """PURE. Copy `frames` packets of the source's own bitstream, starting at a keyframe.

    No decode, no encode, no filter — the packets that come out are byte-for-byte the packets that
    went in, carrying the source's own in-band Dolby Vision RPU NALs with them. Measured 2026-09-23:
    copying 1,440 frames of 4K DV took 0.09 s against 183 s to re-encode them, and the spliced
    result reported 1,460 of 1,460 RPU frames with DV 8.1 intact.

    `copy_seek` MUST come from timing.copy_seek_seconds, not seek_seconds — ffmpeg copies from the
    keyframe at or BEFORE the timestamp, so a decode-style midpoint starts a keyframe early.
    `-frames:v` fixes HOW MANY packets come out and says nothing about WHICH: a copy that began
    a keyframe early is the right length and the wrong film (live-caught 2026-12-27, see
    timing.FFMPEG_SEEK_BACKOFF). pass2.copy_segment reads the first picture to know.

    `opening`: leave out what is shown before the first packet: the film's opening pictures that
    nothing can decode (probe.lead_of). The count is of what is left."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    if copy_seek is not None:
        cmd += ["-ss", "%.6f" % copy_seek]
    cmd += ["-i", src, "-map", "0:v:0", "-c", "copy", "-frames:v", str(frames)]
    if opening:
        cmd += ["-bsf:v", "noise=amount=0:drop='lt(pts,startpts)'"]
    return cmd + ["-f", "hevc", out_hevc]


def build_rpu_convert_command(dovi_tool, hevc, out_hevc):
    """PURE. A stretch copied out of a disc's film, in one layer: its metadata rewritten the way the
    encoded stretches' is (`mode=2` above) and its second layer left behind. The pictures are not
    touched."""
    return [dovi_tool, "-m", "2", "convert", "--discard", "-i", hevc, "-o", out_hevc]


def build_rpu_inject_command(dovi_tool, hevc, rpu, out_hevc):
    """PURE. Put a stretch's Dolby Vision metadata into its encoded pictures, one each."""
    return [dovi_tool, "inject-rpu", "-i", hevc, "--rpu-in", rpu, "-o", out_hevc]


# ---- what a copied stretch is made of -----------------------------------------------------------
#
# A stream copy can only be joined at a CLOSED keyframe. At an open one the pictures stored
# right after the keyframe are SHOWN before it ("leading" pictures): a copy that begins there
# carries frames from before its first frame, which at a splice is the tail of the scene that
# was just blacked out, and one that ends there is missing its last frames. MEASURED
# 2026-12-27: Drive's UHD Blu-ray stream and Pulp Fiction's x265 encode are both closed at
# every keyframe looked at, so nothing here has fired on a real film; it is the check that
# makes the first open-keyframe film a refusal with a reason instead of a wrong edition.
KEYFRAME_NALS = frozenset(range(16, 22))      # BLA, IDR, CRA
LEADING_NALS = frozenset((6, 7, 8, 9))        # RADL, RASL
# Far enough into a stretch to meet its next keyframes too (about half a minute of a UHD disc).
STRUCTURE_SCAN_BYTES = 256 * 1024 * 1024
_START_CODE = b"\x00\x00\x01"


def picture_nal_types(data):
    """PURE. The NAL unit type of each PICTURE in a piece of an Annex B HEVC stream, in stored
    order. A picture is counted at its first slice (first_slice_segment_in_pic_flag); a slice
    whose header is cut off by the end of `data` is left for the next piece."""
    out, n = [], len(data)
    i = data.find(_START_CODE)
    while 0 <= i and i + 5 < n:
        kind = (data[i + 3] >> 1) & 0x3F
        if kind < 32 and data[i + 5] & 0x80:
            out.append(kind)
        i = data.find(_START_CODE, i + 3)
    return out


def structure_verdict(kinds):
    """PURE. None when a copied stretch whose pictures are `kinds` (picture_nal_types) can be
    joined: it begins with a keyframe and holds no leading picture. Else why not."""
    if not kinds:
        return "no picture could be read in it"
    if kinds[0] not in KEYFRAME_NALS:
        return "it does not begin with a keyframe"
    lead = sum(1 for k in kinds if k in LEADING_NALS)
    if lead:
        return ("the source has open keyframes (%d picture(s) stored after a keyframe are "
                "shown before it), and a copy cannot be joined at one" % lead)
    return None


def copied_structure(path, limit=STRUCTURE_SCAN_BYTES, chunk=16 * 1024 * 1024):
    """structure_verdict of the first `limit` bytes of a raw HEVC file, read a piece at a time."""
    kinds, carry, done = [], b"", 0
    try:
        with open(path, "rb") as f:
            while done < limit:
                piece = f.read(min(chunk, limit - done))
                if not piece:
                    break
                done += len(piece)
                data = carry + piece
                kinds.extend(picture_nal_types(data))
                carry = data[-5:]
    except OSError as e:
        return "it could not be read (%s)" % e
    return structure_verdict(kinds)


def _kinds_of(cmd, limit, abort):
    """The kinds of picture in the first `limit` bytes `cmd` writes, or None when it cannot start.
    Read anew when a local AI session ended it (procs.KEEP_MIB)."""
    while True:
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return None
        stop = procs.watchdog(p, abort, again=True)
        kinds, carry, done = [], b"", 0
        try:
            while done < limit and not (abort is not None and abort.is_set()):
                piece = p.stdout.read(min(4 * 1024 * 1024, limit - done))
                if not piece:
                    break
                done += len(piece)
                data = carry + piece
                kinds.extend(picture_nal_types(data))
                carry = data[-5:]
        finally:
            p.kill()
            p.stdout.close()
            p.wait()
            stop()
        if not procs.gave_way(p) or done >= limit:
            return kinds


# How much of a film is read, at each place, to learn whether its keyframes are closed.
JOIN_SCAN_BYTES = 64 * 1024 * 1024


def unjoinable(src, seconds=0.0, ffmpeg=None, abort=None, limit=JOIN_SCAN_BYTES, opening=0):
    """Why this film's own stretches cannot be joined to re-encoded ones, or None when nothing
    says so. Read from its start and from its middle, before anything is encoded.

    x265 leaves its keyframes open unless told otherwise, so a home-made rip usually has them.
    Such a film was given up on at its first copied stretch (copied_structure, which still
    checks every one); it is re-encoded whole instead, which is slower and always possible.

    `opening`: how many pictures it opens with that nothing can decode (probe.lead_of). They are
    left out of the copy, so they say nothing about its other keyframes."""
    for at in (None, seconds / 2.0) if seconds and seconds > 60 else (None,):
        cmd = build_es_command(ffmpeg or FFMPEG, src)
        if at is not None:
            i = cmd.index("-i")
            cmd = cmd[:i] + ["-ss", "%.3f" % at] + cmd[i:]
        kinds = _kinds_of(cmd, limit, abort)
        if kinds is None or (abort is not None and abort.is_set()):
            return None
        if at is None and opening:
            kinds = kinds[:1] + kinds[1 + opening:]
        bad = structure_verdict(kinds) if kinds else None
        if bad:
            return bad
    return None


# Small enough to hash in no time, large enough that two different pictures never agree.
PICTURE_PROBE = "scale=320:180"


def build_picture_md5_command(ffmpeg, src, seek=None):
    """PURE. The checksum of ONE decoded picture: the first of `src`, or the one at the decode
    seek `seek` (timing.seek_seconds). pass2.copy_segment asks it of a copied stretch and of the
    source at the frame the stretch must begin with; the same packets through the same decoder
    and the same scaler give the same bytes, so two answers that agree are the same picture."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"]
    if seek is not None:
        cmd += ["-ss", "%.6f" % seek]
    cmd += ["-i", src, "-map", "0:v:0", "-frames:v", "1", "-an", "-vf", PICTURE_PROBE,
            "-f", "framemd5", "-"]
    return cmd


def picture_md5(stdout):
    """PURE. The checksum in framemd5's output, or None when it holds no frame."""
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        last = line.split(",")[-1].strip()
        if re.match(r"^[0-9a-f]{32}$", last):
            return last
    return None


def build_x265_command(x265, rpu, out_hevc, cap_mbps, master_display=None, max_cll=None,
                       crf=X265_CRF, preset=X265_PRESET, colours=None):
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
           "--repeat-headers", "--aud", "--hrd"]
    # NO RPU MEANS NO DOLBY VISION FLAGS, and this is the whole of the difference. A library is not
    # uniformly Dolby Vision — this one has HDR10-only files that the renderer refused outright on
    # the grounds that there was "nothing to carry through", which confused an ABSENT enhancement
    # with an unusable one. An HDR10 source needs no RPU: the mastering display and MaxCLL below
    # are what carry its grade, and they were already here. Passing --dolby-vision-profile with no
    # RPU would produce a file that CLAIMS Dolby Vision and has none, which is worse than either.
    if rpu:
        cmd += ["--dolby-vision-profile", "8.1", "--dolby-vision-rpu", rpu]
    # THE FILM'S OWN COLOURS (probe.picture_verdict), PQ BT.2020 when not told otherwise. One the
    # film does not name is not named here either.
    import probe
    colours = probe.PQ_COLOURS if colours is None else colours
    cmd += ["--range", "limited"]
    for flag, key in (("--colorprim", "primaries"), ("--transfer", "transfer"),
                      ("--colormatrix", "matrix")):
        if colours.get(key):
            cmd += [flag, colours[key]]
    # BOTH STATIC METADATA BLOCKS ARE PASSED ONLY IF THE SOURCE CARRIED THEM. --max-cll always was;
    # --master-display used to fall back to a fabricated 1000-nit BT.2020 block, which made the
    # re-encoded minutes of a film claim a grade its copied minutes did not. See the note on
    # FALLBACK_MASTER_DISPLAY above. The colour signalling on the lines above is NOT the same thing:
    # primaries, transfer and matrix describe the pixels this encoder is writing. A mastering display
    # describes the monitor the film was graded on, which this pipeline cannot know and must not guess.
    if master_display:
        cmd += ["--master-display", master_display]
    if max_cll:
        cmd += ["--max-cll", max_cll]
    return cmd


def on_picture_clock(picture_start, seconds=None):
    """PURE. The filter that puts a film's sound on the PICTURE's clock: its first sample is the
    one heard with the first picture, a hole in it stays a hole, and it ends with the picture.
    For a command that reads the file's own timestamps (`-copyts`), first in its chain.

    MEASURED 2026-12-28 on the headers of 790 of Adam's films. 110 have sound that does not start
    at 0 and were refused: a plain re-encode drops the start, and every mute after it is that
    far from its word. 214 end their sound more than 50 ms before or after the picture and were
    refused once the whole picture had been encoded. In 36 the picture is what starts late, two
    of them by 1.9 s: those passed, with the sound that far off the picture. A hole in the
    sound closed up the same way.

    `async=1` fills and trims and never stretches: the samples of a film that starts at 0 are the
    ones it always had. The scan's WAV is made with the same filter (frames.build_audio_command),
    so a word is muted on the clock it was heard on. What plays after the last picture goes: a
    mute is a frame number, and there is no frame there to mute it by."""
    import probe
    start = probe.start_of({"start_time": picture_start})
    # The stamps are moved and `first_pts` stays 0: MEASURED, it counts in the rate that comes IN,
    # which nobody here knows for sure, and 1.9 s of a 48 kHz film was 0.63 s in the scan's WAV.
    chain = ["asetpts=PTS-round(%.6f/TB)" % float(start)] if start else []
    chain.append("aresample=async=1:first_pts=0")
    if seconds:
        chain.append("atrim=end=%.6f" % seconds)
    return ",".join(chain)


AS_IT_IS = ("-c:a", "pcm_f32le")


def one_kind(audio_index, *kinds):
    """PURE. (arguments, labels): the film's track as samples of ONE kind, for the filters of the
    command they are put into, right after its `-i`. Every chain with on_picture_clock begins at a label.

    ffmpeg makes its filters anew when a track changes its samples, its rate or its layout on the way,
    and a new `aresample` begins at 0 again: silence from there to the film's beginning, and everything
    after it that late. LIVE-CAUGHT 2026-12-29 on Pulp Fiction, whose very last packet does it: 932 s
    too long, refused once the picture and every voice were made. So the track is decoded to plain samples
    first (the graph of an output keeps the kind it began with, and the times are the file's own), and
    ffmpeg reads those back itself (`-dec`). MEASURED on seven kinds of track: every sample as it was.

    `kinds`: what each chain is given (one, AS_IT_IS, with none). A track that is wanted with fewer
    channels is folded HERE: an AC-3 track says itself how loud each speaker is in that, and plain samples
    don't (MEASURED 0.3 to 1.8 dB). One chain split for two outputs would share its layout, a mono one's too."""
    args, kinds = [], kinds or (AS_IT_IS,)
    for i, kind in enumerate(kinds):
        args += ["-map", "0:a:%d" % int(audio_index or 0)] + list(kind) + ["-f", "null", "-", "-dec", "%d:0" % i]
    return args, ["[dec:%d]" % i for i in range(len(kinds))]


def build_audio_command(ffmpeg, src, audio_index, mute_spans, out_path, rate,
                        bitrate=AUDIO_BITRATE, layout=None, channel_mutes=None,
                        source_channels=None, full_mutes=None, clock=None):
    """PURE. The one filtered audio track: E-AC3, with the approved mutes applied.

    A mute changes PCM samples, so the track must be decoded and re-encoded — Atmos survives no
    re-encode, which is why the filtered edition ships one E-AC3 track and the untouched original
    keeps its Atmos (user-dictated). E-AC3 direct-plays on every client in the house.

    A MUTED WORD SILENCES EVERY SPEAKER (user-dictated 2026-12-27: "I can still hear the swear
    word ... All audio tracks should mute when something bad is said"). The renderer passes the
    word spans as `mute_spans` and no `channel_mutes`, so the whole track is gated. His rule of
    2026-09-23 ("no mute should mute every single speaker, just the source that the sound comes
    from") took the centre channel alone: MEASURED on a 7.1 mix, dialogue sits 10.6 dB above
    the front left and right, which is quieter there, not absent. `channel_mutes`
    ({channel: [(start_s, end_s)]}) is that older path; nothing in the renderer uses it now.

    `full_mutes` are spans where a SCENE's sound goes (user-dictated 2026-12-27: a picture
    moment is "muted fully and blacked out, or just blacked out"). They are gated on the whole
    mix, after any per-speaker gate, on the shipping layout.

    Mutes are in SECONDS rather than frames, because audio has no frames; the caller converts from the
    frame-exact spans.

    `clock` is on_picture_clock's filter: the seconds are the picture's."""
    import channels as channels_mod
    whole = [g for g in (channels_mod.gate(full_mutes),) if g]
    af, fc = None, None
    if channel_mutes and layout:
        built = channels_mod.build_channel_mute_filter(layout, channel_mutes,
                                                       channels=source_channels,
                                                       audio_index=audio_index,
                                                       out_label="spk" if whole else "a")
        if built and built["filter"]:
            fc = built["filter"]
            if whole:
                fc += ";[spk]%s[a]" % ",".join(whole)
    if fc is None:
        parts = [g for g in (channels_mod.gate(mute_spans),) if g] + whole
        # Regrouped first for the same reason the per-speaker graph is (channels.REGROUP).
        af = ",".join(([clock] if clock else []) + ([channels_mod.REGROUP] + parts if parts else [])
                      ) or "anull"
    elif clock:
        raise ValueError("the per-speaker mutes have no picture clock")
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    cmd += (["-copyts"] if clock else []) + ["-i", src]
    if clock:
        steady, (track,) = one_kind(audio_index)
        cmd += steady + ["-filter_complex", "%s%s[a]" % (track, af), "-map", "[a]"]
    elif fc is not None:
        cmd += ["-filter_complex", fc, "-map", "[a]"]
    else:
        cmd += ["-map", "0:a:%d" % audio_index, "-af", af]
    cmd += ["-vn", "-c:a", "eac3", "-b:a", bitrate, out_path]
    return cmd


def build_cut_audio_command(ffmpeg, src, audio_indices, kept, rate, mute_spans, out_path,
                            bitrate=AUDIO_BITRATE):
    """PURE. The cut-mode audio: every source track, trimmed to the KEPT frame ranges and
    concatenated back in order, then muted on the remapped spans.

    Why every track and no channels: in cut mode the frames themselves are removed, so audio
    is cut with them — the plan (docs/VIDANGEL.md) mutes the whole of every track rather than
    isolating speakers, because a per-channel analysis keyed to source timestamps no longer
    describes a timeline the output has. `channel_mutes` is deliberately absent here.

    The trim is per kept range: `atrim` at the ORIGINAL frame bounds (encode slices the
    source there — same rule as the video), `asetpts=PTS-STARTPTS` to rebaseline each piece,
    then `concat` in kept order. Only the concat output is labeled for the mutes, so the
    `volume=enable='between(t,...)'` windows read as CUT-timeline seconds — which is exactly
    what cutlist.remap_spans produces once the caller converts frames to seconds. Mutes are
    applied AFTER concat, never per piece: a mute spanning a cut boundary would otherwise
    need two clipped windows per piece.

    Multi-track output needs a container: one elementary stream cannot hold several tracks,
    so out_path is a Matroska (mkvmerge consumes it and takes every audio track out of it).
    Returns None when `kept` is empty — nothing survived, so there is no audio to build —
    and raises ValueError if the rate does not parse, because seconds cannot be computed
    and a cut render without them would silently ship the untrimmed tracks."""
    import timing
    if not kept:
        return None
    fc = []
    for idx in audio_indices:
        labels = []
        for j, (a, b) in enumerate(kept):
            sa, sb = (timing.frames_to_seconds(a, rate),
                      timing.frames_to_seconds(b, rate))
            if sa is None or sb is None:
                raise ValueError("cannot trim track %d for the cut: rate %r does not parse"
                                 % (idx, rate))
            label = "k%d_%d" % (idx, j)
            fc.append("[%d:a]atrim=start=%.6f:end=%.6f,asetpts=PTS-STARTPTS[%s]"
                      % (idx, sa, sb, label))
            labels.append("[%s]" % label)
        fc.append("".join(labels) + "concat=n=%d:v=0:a=1[c%d]" % (len(kept), idx))
        parts = ["volume=enable='between(t,%.3f,%.3f)':volume=0" % (lo, hi)
                 for lo, hi in mute_spans or []]
        fc.append("[c%d]%s[a%d]" % (idx, ",".join(parts) if parts else "anull", idx))
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-i", src, "-filter_complex", ";".join(fc)]
    for idx in audio_indices:
        cmd += ["-map", "[a%d]" % idx]
    cmd += ["-vn", "-c:a", "eac3", "-b:a", bitrate, out_path]
    return cmd


def mux_error(text):
    """PURE. What went wrong, out of all mkvmerge prints: its "Error:" lines, else the end of it. Its
    first lines greet and name the tracks, and were all a person was shown (2026-12-29)."""
    lines = [x.strip() for x in re.split(r"[\r\n]+", text or "") if x.strip()]
    return (" ".join(x for x in lines if x.startswith("Error:")) or " ".join(lines)[-300:])[:300]


def build_mux_command(mkvmerge, hevc, audio, out, texts=None, fps=None, seed=None,
                      audio_language=None):
    """PURE. Mux the injected elementary stream with the filtered audio. `hevc`: its path, or the paths of its
    pieces in order, which "( a b )" has mkvmerge read as the one file they would be laid end to end.

    mkvmerge, not ffmpeg's mp4 muxer: measured 2026-09-23, the mov/mp4 muxer STRIPS the Dolby
    Vision configuration record on a plain stream copy while matroska preserves it. The library is
    96.7% MKV anyway.

    `seed` -> `--deterministic`: the same inputs mux to the same bytes. Without it mkvmerge writes a
    random SegmentUID and the date near the head, so a re-render of an unchanged film could never
    continue a staged upload of the first one (review 2026-10-07).

    `texts`: the edition's subtitles and chapters (texttracks.make), or None."""
    import texttracks
    whole, last = texttracks.mux_options(texts)
    cmd = [mkvmerge, "-o", out]
    if seed:
        cmd += ["--deterministic", str(seed)]
    cmd += whole
    if fps:
        cmd += ["--default-duration", "0:%sfps" % fps]
    cmd += [hevc] if isinstance(hevc, str) else ["("] + list(hevc) + [")"]
    # A source with no audio track at all is rare but real (silent-era, some extras), and it must
    # mux rather than putting a literal None on the command line.
    if audio:
        # The encoded track is a bare elementary stream and carries no language of its own, so
        # the edition's only sound was "Unknown" in Plex (found 2026-12-27, on the first edition
        # to pass every gate). It is the source track the mutes were made on; it keeps its tag.
        if audio_language and audio_language not in ("und", "unknown"):
            cmd += ["--language", "0:%s" % audio_language]
        cmd += [audio]
    return cmd + last


# ---- the edition's name -----------------------------------------------------------------------
#
# ONE EDITION TAG, AND IT IS THE FILTERED ONE (live-caught 2026-12-27, the first edition to reach
# Plex). Drive's file is "Drive (2011) {edition-Theatrical} [2160p ...].mkv", and the edition was
# named by adding " {edition-Filtered PG}" to the end of that. Plex reads the FIRST tag in a name
# and nothing after it: it filed the filtered copy under "Theatrical", as a second version of
# the original's own item, with nothing on screen to tell a 44 GB film from its filtered copy.
# Asked the same hour (user-dictated): the edition "should say {edition - PG, followed by any
# custom filters}", and of "{edition-Filtered PG}": "this is good starting point, start with
# this and add the custom filters".
#
# So the name carries exactly one tag, where the film's own tag was (at the end when it had
# none): "Filtered <tier>", then the custom filters (plan.custom), then the film's own edition
# in brackets, which is his word for which cut this is and is not ours to drop. MEASURED on his
# Plex that day: with one tag the two files are two items, and an 86-character edition title
# with commas and brackets came back whole.
EDITION_TAG = re.compile(r"\s*\{edition-([^{}]*)\}", re.IGNORECASE)
# A name on the NAS may be 255 BYTES, and the upload stages it under the same name plus ".part".
EDITION_NAME_BYTES = 240
# Past this the title is a paragraph under the poster; the filters are counted, not listed.
EDITION_TITLE_CHARS = 120
_NOT_IN_A_NAME = re.compile(r'[\\/:*?"<>|{}\x00-\x1f]+')


def _in_a_name(text):
    """PURE. `text` with nothing a file name, or the inside of a {tag}, cannot hold."""
    return " ".join(_NOT_IN_A_NAME.sub(" ", str(text if text is not None else "")).split())


def _listed(custom, key):
    row = custom.get(key) if isinstance(custom, dict) else None
    return [n for n in (_in_a_name(x) for x in (row if isinstance(row, (list, tuple)) else []))
            if n]


def edition_title(tier, custom=None, of=None, detail="full"):
    """PURE. What Plex shows as the edition: "Filtered PG", "Filtered PG, also h--l, keeps
    Kissing", "Filtered PG (Theatrical)".

    `custom` is plan.custom's {"also": [...], "keeps": [...]}: what is filtered although the
    tier would leave it, and what is left in although the tier would filter it. "also" reads on
    from "Filtered". "told" is there where he moved how it is told ("silly words", "gentle wording"). `of` is the edition the source file already named. `detail` is "full",
    "count" (the custom filters as a number) or "tier" (none of them)."""
    also, keeps, told = _listed(custom, "also"), _listed(custom, "keeps"), _listed(custom, "told")
    parts = ["Filtered %s" % (_in_a_name(tier) or "PG")]
    if detail == "full":
        if also:
            parts.append("also " + ", ".join(also))
        if keeps:
            parts.append("keeps " + ", ".join(keeps))
        parts += told
    elif detail == "count" and (also or keeps or told):
        n = len(also) + len(keeps) + len(told)
        parts.append("%d custom filter%s" % (n, "" if n == 1 else "s"))
    title = ", ".join(parts)
    of = _in_a_name(of)
    return "%s (%s)" % (title, of) if of else title


def _retagged(stem, title):
    """PURE. `stem` carrying exactly one edition tag, `title`: where its first one was, or at
    the end when it had none. Any other brace tag ({tmdb-603}) is not an edition and stays."""
    tag = "{edition-%s}" % title
    first = EDITION_TAG.search(stem)
    if not first:
        return ("%s %s" % (stem, tag)).strip()
    head = stem[:first.start()]
    return head + (" " if head else "") + tag + EDITION_TAG.sub("", stem[first.end():])


# THE NAME SAYS WHAT SOUND THE EDITION HOLDS, NOT THE ORIGINAL'S (live-caught 2026-12-28 by
# Magnet's Automatic, of Drive's two editions on the NAS: both still read "TrueHD 7.1 Atmos").
# The name is the source's own and its square bracket describes the SOURCE's track. The
# edition holds one E-AC3 track (build_audio_command) of at most 5.1: the encoder has no 7.1
# (channels.MAX_ENCODER_CHANNELS, channels.output_layout; the two numbers below are those,
# kept here because this module imports nothing of the engine's but versions). "DDP" is how
# the library's names say E-AC3. Never "Atmos": ffmpeg's encoder writes none.
SOUND_NAME = "DDP"
SOUND_MAX_CHANNELS = 6
SOUND_DOWNMIX = "5.1"
_SOUND_TAG = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:TrueHD|DTS-HD(?:[ .]?(?:MA|HRA|HR))?|DTS[- ]?X|DTS(?:-ES)?|E-?AC-?3|DDP|DD\+|DD|"
    r"AC-?3|AAC|FLAC|L?PCM|Opus|MP3|Vorbis)(?![A-Za-z0-9+])"
    r"(?:[ .]Atmos(?![A-Za-z0-9]))?"
    r"(?:[ .]?(\d\.\d)(?![\d.]))?"
    r"(?:[ .](?:Atmos|DTS[- ]?X)(?![A-Za-z0-9]))?", re.IGNORECASE)
_SQUARE = re.compile(r"\[[^\[\]]*\]")


def edition_sound(width=None):
    """PURE. The edition's one track as a name says it: "DDP 5.1" of a source named "7.1" or
    "5.1", "DDP 2.0" of a "2.0" (a narrower track stays as wide as it was), and "DDP" alone
    when the source's name gives no width: none is invented."""
    m = re.match(r"^(\d)\.(\d)$", str(width or "").strip())
    if not m:
        return SOUND_NAME
    if int(m.group(1)) + int(m.group(2)) > SOUND_MAX_CHANNELS:
        return "%s %s" % (SOUND_NAME, SOUND_DOWNMIX)
    return "%s %s" % (SOUND_NAME, m.group(0))


# THE PICTURE TOO (2026-12-28). A film that is not already 10-bit HEVC is re-encoded whole
# (probe.copyable), so an edition of an "x264" film that kept the word would be wrong about
# itself. In his own spelling, which is "HEVC 10bit".
_PICTURE_TAG = re.compile(r"(?<![A-Za-z0-9])(?:[xh][ .]?264|AVC|VC-?1|AV1|MPEG-?[24]|XviD|DivX)"
                          r"(?![A-Za-z0-9])", re.IGNORECASE)
_DEPTH_TAG = re.compile(r"(?<![A-Za-z0-9])(?:8|10)[ -]?bit(?![A-Za-z0-9])", re.IGNORECASE)


def _repictured(stem):
    """PURE. `stem` with the picture tag in its square brackets saying what the edition holds.
    The same limits as _resounded: brackets only, and only a tag that is recognised."""
    def bracket(found):
        inner = found.group(0)[1:-1]
        if not _PICTURE_TAG.search(inner):
            return found.group(0)
        inner = _DEPTH_TAG.sub("", inner)
        inner = _PICTURE_TAG.sub("HEVC 10bit", inner, count=1)
        return "[%s]" % " ".join(_PICTURE_TAG.sub("", inner).split())
    return _SQUARE.sub(bracket, stem)


def _resounded(stem):
    """PURE. `stem` with the sound tag in its square brackets saying what the edition holds.
    Only inside square brackets (a title is never touched: "Opus (2025)", "DTS Demo Disc"),
    only a tag that is recognised (a name with none is left exactly as it is), and a second
    track's tag goes: the edition has one track."""
    def bracket(found):
        seen = []

        def one(tag):
            if seen:
                return ""
            seen.append(tag)
            return edition_sound(tag.group(1))
        inner = _SOUND_TAG.sub(one, found.group(0)[1:-1])
        return "[%s]" % " ".join(inner.split()) if seen else found.group(0)
    return _SQUARE.sub(bracket, stem)


def edition_name(source_name, tier, custom=None):
    """PURE. The filtered copy's file name, as a Plex EDITION beside the original.

    The tier goes in the name, and so do the custom filters: without them two filtered copies
    of one film are one name, and Adam can legitimately want a G and a PG-13 copy, or two PG
    copies that differ by a switch. A name too long for the NAS gives up detail before it
    gives up anything else: the filters are counted, then left out, and the tier always stays.
    It is never the source's own name: a source already named "Filtered PG" comes out as
    "Filtered PG (Filtered PG)". And its sound and picture tags are the edition's own
    (_resounded, _repictured)."""
    base = os.path.basename(str(source_name or ""))
    stem, ext = os.path.splitext(base)
    if not ext or len(ext) > 5 or " " in ext:      # "Dr. Strangelove (1964)" has no extension
        stem, ext = base, ".mkv"
    stem = _repictured(_resounded(stem))
    of = ", ".join(t for t in (_in_a_name(m.group(1)) for m in EDITION_TAG.finditer(stem)) if t)
    name = None
    for detail in ("full", "count", "tier"):
        title = edition_title(tier, custom, of, detail)
        name = _retagged(stem, title) + ext
        if len(title) <= EDITION_TITLE_CHARS and len(name.encode("utf-8")) <= EDITION_NAME_BYTES:
            break
    return name


# ---- HDR10 mastering carry-through ------------------------------------------------------

def _frac_num(value, denom):
    """PURE. ffprobe spells mastering values as FRACTIONS ("34000/50000"); x265 wants the numerator
    at its own fixed denominator.

    Rescaled rather than split-and-take-the-numerator, because the denominator ffprobe chooses is
    the one in the bitstream and is not guaranteed to be the one x265 expects. A bare number is
    passed through as already being in x265's units — that is the only reading that round-trips a
    value this function itself produced."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            a, b = float(a), float(b)
        except ValueError:
            return None
        return None if b == 0 else int(round(a / b * denom))
    try:
        return int(round(float(s)))
    except ValueError:
        return None


def mastering_to_x265(side_data):
    """PURE. ffprobe's "Mastering display metadata" -> x265's --master-display string, or None.

    None rather than a partial string, and None now means exactly one thing: the source did not tell us
    how it was graded. An incomplete mastering block is how a display ends up being told the content
    peaks at 0 nits, and a half-read block is not weaker evidence than a whole one, it is no evidence —
    the numbers in it are not independently meaningful. Until 2026-09-24 the caller answered None with a
    fabricated 1000-nit block; see the note on FALLBACK_MASTER_DISPLAY."""
    if not side_data:
        return None
    keys = ("green_x", "green_y", "blue_x", "blue_y",
            "red_x", "red_y", "white_point_x", "white_point_y")
    chroma = [_frac_num(side_data.get(k), 50000) for k in keys]
    lmax = _frac_num(side_data.get("max_luminance"), 10000)
    lmin = _frac_num(side_data.get("min_luminance"), 10000)
    if any(v is None for v in chroma) or lmax is None or lmin is None:
        return None
    return "G(%d,%d)B(%d,%d)R(%d,%d)WP(%d,%d)L(%d,%d)" % (tuple(chroma) + (lmax, lmin))


def content_light_to_x265(side_data):
    """PURE. ffprobe's "Content light level metadata" -> x265's --max-cll string, or None."""
    if not side_data:
        return None
    try:
        return "%d,%d" % (int(side_data.get("max_content")), int(side_data.get("max_average")))
    except (TypeError, ValueError):
        return None


def build_mastering_probe_command(ffprobe, path):
    """PURE. Read side data off the FIRST FRAME, not the stream.

    The stream entry is empty for HEVC in Matroska in this ffmpeg build, so a stream-level query
    returns nothing and the fallback silently replaces the film's real mastering display."""
    return [ffprobe, "-v", "error", "-select_streams", "v:0",
            "-read_intervals", "%+#1", "-show_frames",
            "-show_entries", "frame_side_data=side_data_type,red_x,red_y,green_x,green_y,"
                             "blue_x,blue_y,white_point_x,white_point_y,min_luminance,"
                             "max_luminance,max_content,max_average",
            "-of", "json", path]


def source_mastering(path, ffprobe=FFPROBE):
    """(master_display, max_cll, why). What THIS FILE says about how it was graded, or why we cannot say.

    THREE OUTCOMES, AND THE THIRD IS NOT THE SECOND. `why` empty means the probe ran and the answer is
    whatever came back, which may be (None, None) for a file carrying no static metadata at all — a real
    and supported state, and the output then carries none either. `why` non-empty means the probe DID NOT
    RUN: ffprobe was missing, timed out, or returned something unparseable, and nothing whatever is known
    about the grade.

    Conflating those two is what the deleted fallback did, and it is the dangerous direction. A probe
    failure on a film that DOES carry a 4000-nit master used to substitute a 1000-nit block silently,
    and the shipped file then told every display to tone-map a grade it had never been given. That is a
    degraded success, which this pipeline does not have: the caller fails the stage. `dvcap.py`'s
    contract, applied to colour metadata instead of to the RPU.

    Provenance no longer needs its own flag. It used to, because a BT.2020/1000-nit master IS the
    fallback constant, so a caller comparing the returned string against the constant reported "no
    mastering metadata" about a file that had it (caught 2026-09-23). With no constant to collide with,
    `master_display is not None` means it was read off this file and nothing else can produce a
    non-None value."""
    try:
        r = subprocess.run(build_mastering_probe_command(ffprobe, path),
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:            # it answers "{}" of a file it cannot read
            raise ValueError((r.stderr or "").strip()[-200:] or "ffprobe exited %d" % r.returncode)
        doc = json.loads(r.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return None, None, ("could not read the mastering metadata of %s (%s: %s) — refusing to guess "
                            "a grade" % (os.path.basename(path), type(e).__name__, e))
    md = cll = None
    for frame in doc.get("frames") or []:
        for sd in frame.get("side_data_list") or []:
            kind = (sd.get("side_data_type") or "").lower()
            if "mastering" in kind:
                md = md or mastering_to_x265(sd)
            elif "content light" in kind:
                cll = cll or content_light_to_x265(sd)
    return md, cll, ""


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


def count_pictures(pieces):
    """PURE. How many pictures an Annex B HEVC stream holds, handed over a piece at a time
    (picture_nal_types: each counted at its first slice)."""
    n, carry = 0, b""
    for piece in pieces:
        data = carry + piece
        n += len(picture_nal_types(data))
        # A start code in the last five bytes was left for the next piece; one before
        # them was counted here and is not carried.
        carry = data[-5:]
    return n


def hevc_frame_count(path, ffprobe=None, chunk=16 * 1024 * 1024, abort=None):
    """Frame count of a raw HEVC ES: its PICTURES, counted at each one's first slice
    (picture_nal_types), read a piece at a time. A parse of the bytes, not a decode.

    NOT ffprobe's packet count, which this was until 2026-12-27 (live-caught on the Ally, Drive).
    A packet is what a parser splits off, and a disc stream ends its last frame "slice, end of
    sequence, Dolby Vision RPU": ffprobe closes the access unit at the end-of-sequence NAL and
    counts the RPU behind it as one more packet with no picture ("missing picture in access
    unit with size 160"). The film's last stretch read 8,184 frames for the 8,183 it holds and
    the render failed on its final segment. It had never shown because every copy began a
    keyframe early (timing.FFMPEG_SEEK_BACKOFF) and so stopped short of the film's true end.
    MEASURED on that stretch: 8,183 pictures in 0.47 s, against 8,184 packets in 0.82 s.

    `ffprobe` is unused and kept for callers that still pass it. 0 when stopped (`abort`), as for
    a file that is not there: ask the flag before believing a 0."""
    if not (path and os.path.exists(path)):
        return 0
    try:
        with open(path, "rb") as f:
            n = count_pictures(iter(
                lambda: b"" if abort is not None and abort.is_set() else f.read(chunk), b""))
    except OSError:
        return 0
    return 0 if abort is not None and abort.is_set() else n


def build_es_command(ffmpeg, src):
    """PURE. A film's first video stream on stdout as a raw Annex B HEVC stream, copied."""
    return [ffmpeg, "-hide_banner", "-v", "error", "-i", src, "-map", "0:v:0", "-c", "copy",
            "-bsf:v", "hevc_mp4toannexb", "-f", "hevc", "-"]


def extract_rpu(source, out, mode=None, abort=None):
    """A film's Dolby Vision metadata into `out`, an entry a picture (build_rpu_extract_command).
    (ok, why); why is cancel.REASON when `abort` ended it.

    dovi_tool opens a raw stream or an .mkv and nothing else. A film in another container (an .mp4)
    is handed to it as its raw stream through a pipe: nothing of it lies on the disk twice. So is
    one whose metadata does not lie behind its pictures (probe.strays), put in order on the way."""
    import probe
    stray = probe.strays(source, abort=abort)
    if source.lower().endswith(".mkv") and not stray:
        r = procs.run_capture(build_rpu_extract_command(DOVI_TOOL, source, out, mode), abort=abort)
        if r.aborted:
            return False, cancel.REASON
        return (True, "") if r.returncode == 0 and os.path.exists(out) else (False, (r.stderr or "").strip()[:300])
    while True:
        with tempfile.TemporaryFile() as e1, tempfile.TemporaryFile() as e2:
            film = subprocess.Popen(build_es_command(FFMPEG, source), stdout=subprocess.PIPE, stderr=e1)
            try:
                tool = subprocess.Popen(build_rpu_extract_command(DOVI_TOOL, "-", out, mode),
                                        stdin=subprocess.PIPE if stray else film.stdout,
                                        stdout=subprocess.DEVNULL, stderr=e2)
            except OSError as e:
                film.kill()
                film.stdout.close()
                film.wait()
                return False, "dovi_tool could not be started: %s" % e
            stop = procs.watchdog([tool, film], abort, again=True)
            try:
                try:
                    for piece in tidied(iter(lambda: film.stdout.read(16 * 1024 * 1024), b"")) if stray else ():
                        tool.stdin.write(piece)
                    if stray:
                        tool.stdin.close()
                except OSError:
                    pass                           # the tool has left; its own words say why
                finally:
                    film.stdout.close()            # the tool's alone: ffmpeg must notice when it leaves
                tool.wait()
                film.wait()
            finally:
                stop()
            said = []
            for f in (e2, e1):
                f.seek(0)
                said.append(f.read().decode("utf-8", "replace").strip()[:300])
        if cancel.stopped(abort):
            return False, cancel.REASON
        if procs.gave_way(tool) or procs.gave_way(film):
            continue                               # a session ended it: read it out anew
        if tool.returncode == 0 and film.returncode == 0 and os.path.exists(out):
            return True, ""
        return False, " ".join(x for x in said if x) or "dovi_tool ended with %s" % tool.returncode


_METADATA = _START_CODE + b"\x7c"            # a Dolby Vision unit (type 62)


def _tidy(data):
    """PURE. `data` with each picture's metadata in front of the headers that stand before it."""
    out, done, at = [], 0, data.find(_METADATA)
    while at >= 0:
        first = at
        while True:
            before = data.rfind(_START_CODE, done, first)
            if before < 0 or data[before + 3] >> 1 & 63 not in (32, 33, 34):
                break
            first = before
        if first < at:
            end = data.find(_START_CODE, at + 3)
            end = len(data) if end < 0 else end
            out += [data[done:first], data[at:end], data[first:at]]
            done = end
        at = data.find(_METADATA, at + 4)
    return b"".join(out) + data[done:] if out else data


def tidied(pieces):
    """An Annex B HEVC stream, a piece at a time, with every picture's Dolby Vision metadata right behind
    that picture (probe.strays). Nothing is added and nothing left out."""
    carry = b""
    for piece in pieces:
        data = carry + piece
        cut = data.rfind(_START_CODE, 0, len(data) - 1)
        while cut > 0 and data[cut + 3] >> 1 & 63 >= 32:       # up to a picture: headers and what follows them stay together
            cut = data.rfind(_START_CODE, 0, cut)
        if cut <= 0:
            carry = data
            continue
        yield _tidy(data[:cut])
        carry = data[cut:]
    if carry:
        yield _tidy(carry)


def tidy_copy(path, abort=None, chunk=16 * 1024 * 1024):
    """A copied stretch put in that order, in place. (its pictures, how many of them have metadata)."""
    n, tidy = 0, path + ".tidy"
    with open(path, "rb") as f, open(tidy, "wb") as g:
        for piece in tidied(iter(lambda: b"" if abort is not None and abort.is_set() else f.read(chunk), b"")):
            n += piece.count(_METADATA)
            g.write(piece)
    os.replace(tidy, path)
    return hevc_frame_count(path, abort=abort), n


def source_frame_count(path, ffmpeg=None, abort=None, chunk=16 * 1024 * 1024):
    """How many PICTURES a film's first video stream holds, or None when they cannot be
    counted (no file, not a film, not HEVC, a read that failed, a cancel).

    For a source with NO Dolby Vision, where there is no RPU to give the film's true length
    (pass2.run). The stream is copied out of its container and its pictures are counted as
    hevc_frame_count counts them: never the container's packets, which is the number the map
    already holds (pass1) and the one that read a frame long on Drive. Until 2026-12-28 that
    branch called a function nobody had written."""
    if not (path and os.path.exists(path)):
        return None
    try:
        p = subprocess.Popen(build_es_command(ffmpeg or FFMPEG, path), stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
    except OSError:
        return None
    stop = procs.watchdog(p, abort, again=True)
    stopped = [False]

    def pieces():
        while True:
            if abort is not None and abort.is_set():
                stopped[0] = True
                return
            piece = p.stdout.read(chunk)
            if not piece:
                return
            yield piece

    n = None
    try:
        n = count_pictures(pieces())
    except OSError:
        n = None
    finally:
        # Only a count that was given up on is stopped: at the stream's end ffmpeg is a
        # moment from exiting by itself, and killing it there would make a good count None.
        if stopped[0] or n is None:
            p.kill()
        p.stdout.close()
        code = p.wait()
        stop()
    if code != 0 and procs.gave_way(p) and not (abort is not None and abort.is_set()):
        return source_frame_count(path, ffmpeg, abort, chunk)      # a session ended it: count anew
    if stopped[0] or n is None or code != 0 or n <= 0:
        return None
    return n


def build_audio_span_command(ffprobe, path, index=0):
    """PURE. Every audio packet's pts and duration, in time_base ticks, plus the time_base.

    NOT `stream=duration`, and NOT `format=duration`. Measured 2026-09-23 on a Matroska file whose
    audio ends four seconds before the picture:

        stream=duration  ->  N/A          (the muxer does not write it)
        format=duration  ->  10.000000    (the CONTAINER's length, i.e. the video's)
        last packet      ->  6.019        (the truth)

    `format=duration` is the dangerous one: it reports the longest stream, which is precisely the
    number a short audio track hides behind. A packet scan is the only honest reading, and it is a
    parse rather than a decode."""
    return [ffprobe, "-v", "error", "-select_streams", "a:%d" % index,
            "-show_entries", "stream=time_base:packet=pts,duration", "-of", "csv=p=0", path]


def parse_audio_span(text):
    """PURE. ffprobe's audio packet dump -> end time in SECONDS, or None.

    Integer ticks times the rational time_base, never the float `pts_time` column — the same rule
    the video path follows, for the same reason. The end of the track is the last packet's start
    plus its own duration; a packet's pts alone understates it by one packet."""
    from fractions import Fraction
    tb = None
    last = None
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "/" in line.split(",")[0]:
            try:
                tb = Fraction(line.split(",")[0])
            except (ValueError, ZeroDivisionError):
                tb = None
            continue
        fields = line.split(",")
        try:
            pts = int(fields[0])
            dur = int(fields[1]) if len(fields) > 1 and fields[1].lstrip("-").isdigit() else 0
        except (ValueError, IndexError):
            continue
        last = pts + dur
    if tb is None or last is None:
        return None
    return float(Fraction(last) * tb)


def audio_duration(path, ffprobe=FFPROBE, index=0, timeout=600, abort=None):
    """End time of one audio stream in seconds, or None on anything unreadable, and on a stop."""
    try:
        r = procs.run_capture(build_audio_span_command(ffprobe, path, index), timeout=timeout,
                              abort=abort)
    except (subprocess.SubprocessError, OSError):
        return None
    return None if r.aborted else parse_audio_span(r.stdout)


# A source audio stream may legitimately start a few milliseconds off the video's own start; beyond
# this the delay is real content the re-encode would drop.
AUDIO_START_TOLERANCE_S = 0.001


def audio_preflight(astreams, index, tolerance=AUDIO_START_TOLERANCE_S):
    """PURE. (ok, reason) — can this source's chosen audio track be filtered at all?

    Checked BEFORE the video render, not beside the audio stage. A source whose audio stream starts
    late loses that delay in a plain re-encode while every mute is timed from the VIDEO's frame
    numbers, so the whole track would slide by it — refused rather than silently shifted. `index`
    counts audio streams, the same ordering `-map 0:a:N` uses."""
    try:
        s = astreams[index]
    except (IndexError, TypeError):
        return False, "audio stream %r does not exist in the source" % (index,)
    start = s.get("start_time")
    if start is None:
        return True, "audio stream publishes no start offset"
    try:
        v = float(start)
    except (TypeError, ValueError):
        return True, "audio start offset %r is unreadable — treated as 0" % (start,)
    if abs(v) > tolerance:
        return False, ("source audio stream starts at %ss, not 0 — a plain re-encode drops that "
                       "offset and slides every mute by it" % start)
    return True, "audio starts at %ss" % start


# One E-AC3 frame is 1536 samples; at 48 kHz that is 32 ms, and the encoder can only end on a frame
# boundary. Anything beyond that is a real difference in content, not framing.
AUDIO_TOLERANCE_S = 0.05


# One E-AC3 frame at 44.1 kHz, the longest there is: a track that ends where the film's own does
# still runs to the end of its last frame.
AUDIO_LAST_FRAME_S = 0.035


def sound_length_verdict(got, picture_s, film_s=None):
    """PURE. (ok, reason, the length it should have). Is a track `got` seconds long the whole of
    the film's sound under `picture_s` seconds of picture?

    It is when it is as long as the picture. A SHORTER ONE IS WHOLE ONLY WHERE THE FILM'S OWN IS
    AS SHORT (`film_s`: where the source's sound ends on the picture's clock, measured by its
    packets; None = not known): 92 of 743 films end their sound early, most in silent credits
    (2026-12-28). Until then they were refused as cut off, and a track that really was cut off
    still is. A longer one never is: on_picture_clock ends it with the picture."""
    off = got - picture_s
    if abs(off) <= AUDIO_TOLERANCE_S:
        return True, "as long as the picture", picture_s
    if (off < 0 and film_s is not None
            and -AUDIO_TOLERANCE_S <= got - film_s <= AUDIO_TOLERANCE_S + AUDIO_LAST_FRAME_S):
        return True, "ends %.1f s before the picture, as the film's own sound does" % -off, film_s
    return False, ("filtered audio is %.3fs against %.3fs of picture%s, %.3fs outside the tolerance "
                   "of %.3fs — refusing to mux a track that %s the film"
                   % (got, picture_s, "" if film_s is None or off > 0 else
                      " (the film's own ends at %.3fs)" % film_s, abs(off), AUDIO_TOLERANCE_S,
                      "does not cover" if off < 0 else "runs past the end of")), picture_s


def verify_audio(path, expected_seconds, expected_tracks, ffprobe=FFPROBE):
    """(ok, reason). The gate CLAUDE.md asks for and nothing implemented.

    An E-AC3 encode can exit 0 having written a short track — a truncated source stream, an encoder
    EOF on a damaged tail — and mkvmerge then warns and exits 1, which was accepted. The result is an
    MKV whose audio stops before the picture does. verify_output looks only at video packets, the RPU
    and the DV record, so every gate passed and the file shipped (found 2026-09-23)."""
    import probe
    j = probe.probe(path, ffprobe)
    streams = probe.audio_streams(j)
    if len(streams) != expected_tracks:
        # The reason clause used to assert "exactly one" unconditionally, which reads wrong on a
        # cut-mode output that ships every source track (V3). Each mode gets its own sentence.
        why = ("the filtered edition ships exactly one, because an unfiltered track is a hole in "
               "the filter" if expected_tracks == 1 else
               "nothing is filtered in this edition, so none should be here" if not expected_tracks
               else "cut mode ships every source track, so every one has to survive the encode")
        return False, ("output carries %d audio track(s), expected %d — %s"
                       % (len(streams), expected_tracks, why))
    if not expected_tracks:
        return True, "no audio expected, none present"
    got = audio_duration(path, ffprobe)
    if got is None:
        return False, "output audio duration unreadable — refusing to ship an unverifiable track"
    if abs(got - expected_seconds) > AUDIO_TOLERANCE_S:
        return False, ("audio is %.3fs against %.3fs of picture — a difference of %.3fs, beyond one "
                       "E-AC3 frame of framing slack, means content is missing"
                       % (got, expected_seconds, got - expected_seconds))
    return True, "audio %.3fs matches the picture within %.0f ms" % (got, AUDIO_TOLERANCE_S * 1000)


# How far the picture's stamped length may sit from frames / rate. Two frames: container
# rounding is under one, and the faults this exists for are seconds long.
PICTURE_TOLERANCE_FRAMES = 2


def picture_length_verdict(span_s, frames, rate, tolerance_frames=PICTURE_TOLERANCE_FRAMES):
    """PURE. (ok, reason): do the picture's own timestamps cover its frames at the film's rate?

    THE GATES COUNTED FRAMES AND NEVER TIMED THEM. A render is a splice — the source's own
    packets where nothing is covered, x265's where something is — and mkvmerge stamps an
    elementary stream from the timing each stretch of it declares. Where the two writers
    disagree the frame count is right, the RPU count is right, the sound is the right length,
    and the picture runs long against it. The September test edition did exactly that: 1,460
    frames at 25 a second, stamped across 85.81 s, with every count passing (found 2026-12-27).
    The mux is now told the rate (build_mux_command `fps`); this is what proves it listened."""
    import timing
    want = timing.frames_to_seconds(int(frames or 0), rate)
    r = timing.parse_rate(rate)
    if not want or r is None:
        return False, "the picture's length cannot be checked: no frame count or rate"
    if span_s is None:
        return False, ("the picture's length cannot be read from the output — refusing a file "
                       "whose timing cannot be checked")
    slack = float(tolerance_frames) / float(r)
    if abs(float(span_s) - want) > slack:
        return False, ("the picture is stamped %.2fs long but its %d frames at %s are %.2fs — "
                       "it would run %s against its sound"
                       % (float(span_s), int(frames), rate, want,
                          "slow" if span_s > want else "fast"))
    return True, "picture %.2fs" % float(span_s)


def verify_output(out_path, source_frames, rpu_frames, ffprobe=FFPROBE, expect_dv=True,
                  expect_mastering=None, rate=None, expect_colours=None, abort=None):
    """(ok, reason). The ship gate. Inherited verbatim in spirit from Visionary's contract: there is
    NO degraded success. Any mismatch fails the stage and ships nothing, because a misaligned file
    IS the broken file.

    `expect_mastering` is True when the source carried a mastering display, False when it carried none,
    and None to skip the check (for callers that never read the source's). It is the same shape as
    `expect_dv` and it is here for the same reason: consistent absence has to be VERIFIED, not merely
    coded. The fabricated fallback was removed from build_x265_command, and a check at the far end is
    what keeps it from coming back through some other route — an x265 default, a mkvmerge flag, a
    library upgrade."""
    import probe
    j = probe.probe(out_path, ffprobe)
    vs = probe.video_stream(j)
    if not vs:
        return False, "no video stream in the output"
    n = probe.packet_frame_count(out_path, ffprobe, abort=abort)
    if n != source_frames:
        return False, ("frame count changed: output %d != source %d — an edition must not "
                       "add or drop a frame" % (n, source_frames))
    if rpu_frames and n != rpu_frames:
        return False, ("RPU/output frame mismatch: rpu %d != output %d — the RPU donor is not "
                       "frame-aligned with the shipped video (shipped nothing)" % (rpu_frames, n))
    if rate:
        # TIMED, not only counted (picture_length_verdict). `rate` is optional only so the older
        # callers that never knew it keep working; the renderer always passes it.
        tok, twhy = picture_length_verdict(probe.video_span(out_path, ffprobe), n, rate)
        if not tok:
            return False, twhy
    if expect_colours is not None and probe.colours_of(vs) != expect_colours:
        # What a player is told the numbers mean. Wrong, and the whole film is the wrong colour
        # with every count above still right.
        return False, ("the output names its colours %s, not %s (shipped nothing)"
                       % (probe.colours_of(vs), expect_colours))
    dv = probe.dv_info(vs)
    if not expect_dv:
        # AN HDR10 RENDER MUST NOT CLAIM DOLBY VISION. This is not a skipped check, it is the
        # mirror of the one above: a file that arrived without an RPU and leaves declaring 8.1
        # would tell every player to look for an enhancement that is not there. x265 is given
        # neither flag, and this is what proves it was given neither.
        if dv and dv[0] is not None:
            return False, ("the source had no Dolby Vision and the output declares Profile %s — "
                           "a file that claims DV it does not carry (shipped nothing)" % dv[0])
        ok, why = _mastering_matches(out_path, expect_mastering, ffprobe)
        if not ok:
            return False, why
        kind = "HDR10" if probe.colours_of(vs)["transfer"] == "smpte2084" else "standard range"
        return True, "verified %d frames, %s (no Dolby Vision, as the source)%s" % (n, kind, why)
    if not dv:
        return False, "Dolby Vision lost in the render"
    profile, compat, _el, _rpu = dv
    spelled = probe.dv_profile_string(profile, compat)
    if spelled != versions.DV_PROFILE_OUT:
        return False, "expected DV %s, got %s" % (versions.DV_PROFILE_OUT, spelled)
    ok, why = _mastering_matches(out_path, expect_mastering, ffprobe)
    if not ok:
        return False, why
    return True, "verified %d frames, DV %s%s" % (n, spelled, why)


def _mastering_matches(out_path, expect_mastering, ffprobe=FFPROBE):
    """(ok, note). Does the shipped file claim a mastering display exactly when the source did?

    A FABRICATED CLAIM IS THE FAILURE, and an absent one is too — the output is supposed to carry the
    source's own block through both the re-encoded and the copied segments, so a missing one means the
    encode dropped it.

    Read off the FIRST FRAME, which is where a player reads it to set itself up, and segment 0 always
    starts at frame 0 (plan_render covers the whole span), so the answer is not a sampling artefact. What
    this CANNOT see is a source that writes the block only at file start: a later copy segment then
    carries no repeat of it, and no check short of decoding every keyframe would notice. That is a
    property of stream copy rather than of this pipeline, and it is a smaller lie than the one removed —
    an absent repeat is not a wrong number.

    A probe failure here fails the gate. Not being able to read the file you are about to ship is not a
    pass."""
    if expect_mastering is None:
        return True, ""
    md, _cll, why = source_mastering(out_path, ffprobe)
    if why:
        return False, "cannot verify the shipped mastering metadata: %s" % why
    if expect_mastering and md is None:
        return False, ("the source carried a mastering display and the output carries none — the "
                       "encode dropped how the film was graded (shipped nothing)")
    if not expect_mastering and md is not None:
        return False, ("the source carried NO mastering display and the output claims %s — a file that "
                       "asserts a grade nobody measured (shipped nothing)" % md)
    return True, (", mastering display carried through" if expect_mastering
                  else ", no mastering display, as the source")
