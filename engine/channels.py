"""Per-channel muting: silence the speaker the sound came from, not the whole room.

NOT USED FOR A MUTED WORD ANY MORE (user-dictated 2026-12-27, after hearing Drive's edition: "I
can still hear the swear word, even though it was 'cut', it is quieter but I can still hear it.
All audio tracks should mute when something bad is said"; "don't use any audio that happens at
the same time as the swear word"). A word in the centre speaker is also in the front left and
right of a film mix, about 10 dB down (the measurement below says so itself), and that is what
he heard. pass2 now silences every speaker for a word, the same way it does for a scene muted
whole. What follows is kept for what it measured and for the helpers the renderer still uses
(the regrouping, the downmix order, `gate`).

WHY IT WAS BUILT, user-dictated 2026-09-23: "all mutes should be speaker based, no mute should mute every single
speaker, just the source that the sound comes from". A whole-track mute removes the score, the room
tone and every other voice along with the word — on a 5.1 mix that is five channels of collateral for
one channel of content.

MEASURED, on 90 seconds of a real 7.1 film mix (Arrival, DTS-HD MA 7.1):

    FL -42.8   FR -42.6   FC -32.1   LFE -89.1   BL -46.2   BR -46.9   SL -45.9   SR -46.7  dB RMS

FC sits 10.6 dB above the front L/R average. Dialogue really does live in the centre channel of a film
mix, so a language mute is a CENTRE-CHANNEL mute and everything else keeps playing. Verified end to
end: gating FC over a three-second window and re-encoding put FC at -115 dB inside the window while
FL, FR, BL and BR were unchanged.

THE ONE CASE THIS CANNOT HELP is a stereo source: there is no centre channel to isolate, so a dialogue
mute has to hit both channels, which is every speaker there is. `dialogue_channels` says so in its
return value rather than pretending, and the caller records it — the library is 96.7% TrueHD/DTS
multichannel so it is rare, but a quiet downgrade is not acceptable for the one thing the tool
promises to do carefully.

E-AC3 CAPS AT 5.1, measured off this ffmpeg's own encoder capability list — there is no 7.1 in it. A
7.1 source is therefore downmixed, and the downmix FOLDS rather than drops: BL and BR each gained
4.7 dB (the side channels summed into them) and overall RMS moved 1.4 dB. An explicit hand-built
downmix landed within 0.24 dB of the encoder's own, so the automatic one is used. The plan's claim
that the filtered edition "preserves the 5.1/7.1 channel layout" is wrong for 7.1 and is corrected
where it is stated.
"""

import ffexpr

# A GATE IS SWITCHED PER AUDIO FRAME, at the frame's start: a frame that begins a millisecond
# before a mute plays through whole. So a mute began up to one SOURCE frame late, and that frame
# is the codec's — under a millisecond on TrueHD, 11 ms on DTS, 32 on AC-3 and E-AC-3, 85 on
# FLAC. Measured 2026-12-27 on noise through the real command: +30 ms on AC-3 and +90 ms on
# FLAC, against the 80 ms a word is padded by in front (asr.PAD_BEFORE_CS), so on FLAC the
# word's first sound played. Regrouped into 5 ms frames before any gate, a mute lands within
# 5 ms whatever the source is. It regroups and nothing else: no sample is changed.
GATE_FRAME_SAMPLES = 240
REGROUP = "asetnsamples=n=%d:p=0" % GATE_FRAME_SAMPLES


def gate(ranges):
    """PURE. ONE volume gate that silences every (start_s, end_s) in `ranges`, or None for no
    ranges. One filter however many spans: a filter per span was 900 filters on a long film
    (15 s of work per two minutes of sound, measured 2026-12-27), and one flat expression is
    refused by ffmpeg past 100 terms (ffexpr)."""
    good = sorted((float(a), float(b)) for a, b in ranges or [] if b > a)
    if not good:
        return None
    return "volume=enable='%s':volume=0" % ffexpr.any_of(
        ["between(t,%.3f,%.3f)" % r for r in good])


# ffmpeg's channel order per layout, straight from `ffmpeg -layouts`.
LAYOUTS = {
    "mono": ("FC",),
    "stereo": ("FL", "FR"),
    "2.1": ("FL", "FR", "LFE"),
    "3.0": ("FL", "FR", "FC"),
    "3.0(back)": ("FL", "FR", "BC"),
    "3.1": ("FL", "FR", "FC", "LFE"),
    "4.0": ("FL", "FR", "FC", "BC"),
    "quad": ("FL", "FR", "BL", "BR"),
    "quad(side)": ("FL", "FR", "SL", "SR"),
    "5.0": ("FL", "FR", "FC", "BL", "BR"),
    "5.0(side)": ("FL", "FR", "FC", "SL", "SR"),
    "4.1": ("FL", "FR", "FC", "LFE", "BC"),
    "5.1": ("FL", "FR", "FC", "LFE", "BL", "BR"),
    "5.1(side)": ("FL", "FR", "FC", "LFE", "SL", "SR"),
    "6.1": ("FL", "FR", "FC", "LFE", "BC", "SL", "SR"),
    "7.1": ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"),
    "7.1(wide)": ("FL", "FR", "FC", "LFE", "BL", "BR", "FLC", "FRC"),
}

# Anything with a centre can isolate dialogue. Anything without cannot.
CENTRE = "FC"
FRONTS = ("FL", "FR", "FC", "FLC", "FRC")

# A downmix folds sides into backs, so the two names describe the same speaker from the listener's
# point of view. Without this, a mute measured on a 7.1 source's SL was aimed at a channel the shipped
# 5.1 file does not have, and was dropped in silence (caught 2026-09-23).
EQUIVALENT = {"SL": "BL", "BL": "SL", "SR": "BR", "BR": "SR"}


def place(channel, names):
    """PURE. `channel` as it exists in `names`, via the side/back equivalence, or None."""
    if channel in names:
        return channel
    alt = EQUIVALENT.get(channel)
    return alt if alt in names else None


def channel_names(layout, channels=None):
    """PURE. The ordered channel names for a layout, or () when it is not one we know.

    Falls back on the CHANNEL COUNT when the layout string is unfamiliar, because ffprobe reports
    things like "5.1(side)" and "downmix" and an unknown spelling must not silently become mono."""
    if layout in LAYOUTS:
        return LAYOUTS[layout]
    if channels:
        for name, names in LAYOUTS.items():
            if len(names) == int(channels) and "(" not in name:
                return names
    return ()


def dialogue_channels(layout, channels=None):
    """PURE. (channels_to_mute, isolated, note) for a spoken-word mute.

    `isolated` is False when the layout has no centre channel, and the note says what that costs —
    the caller records it rather than discovering later that a stereo film lost its music."""
    names = channel_names(layout, channels)
    if not names:
        return (), False, "unknown channel layout %r — cannot mute by speaker" % layout
    if CENTRE in names:
        return (CENTRE,), True, "centre channel only; music, effects and surrounds keep playing"
    fronts = tuple(n for n in names if n in FRONTS)
    if fronts:
        return fronts, False, ("no centre channel in %s, so a dialogue mute has to take the front "
                               "channels with it — everything audible in front goes quiet" % layout)
    return names, False, "no front channels in %s; muting everything" % layout


def loudest_channels(per_channel_db, within_db=6.0, floor_db=-70.0):
    """PURE. The channels carrying an event, as those within `within_db` of the loudest.

    A gunshot is not confined to one speaker the way dialogue is — it is panned, and its energy sits
    in two or three. Taking everything within 6 dB of the peak is the narrowest rule that does not
    leave an audible remnant in the channel next door, which is the failure that would make a mute
    sound like a glitch rather than an edit.

    `floor_db` drops channels that are effectively silent, so an LFE at -120 dB is never "within 6 dB"
    of anything by accident."""
    live = {k: float(v) for k, v in (per_channel_db or {}).items()
            if v is not None and float(v) > floor_db}
    if not live:
        return ()
    peak = max(live.values())
    return tuple(sorted(k for k, v in live.items() if v >= peak - within_db))


# E-AC3's own capability list tops out here (measured off `ffmpeg -h encoder=eac3`).
MAX_ENCODER_CHANNELS = 6
DOWNMIX_TARGET = "5.1"


def output_layout(layout, channels=None):
    """PURE. The layout the filtered track will actually ship in.

    E-AC3 has no 7.1, so anything wider is downmixed. Knowing this BEFORE choosing which channels to
    mute is the whole point — see build_channel_mute_filter."""
    names = channel_names(layout, channels)
    if names and len(names) > MAX_ENCODER_CHANNELS:
        return DOWNMIX_TARGET
    return layout if names else DOWNMIX_TARGET


def build_channel_mute_filter(layout, mutes, channels=None, out_label="a", out_layout=None,
                              audio_index=0):
    """PURE. {"filter", "layout", "muted_channels", "unplaceable"} for the given mutes.

    THE DOWNMIX COMES FIRST, and that ordering is the correction to a version that looked right and
    was measurably wrong. E-AC3 caps at 5.1, so a 7.1 source is downmixed — and the downmix FOLDS side
    channels into the backs. Muting BL in a 7.1 input therefore pulled the shipped SL from -34.7 dB to
    -59.8 dB instead of silencing it: the fold carried BL's silence in, but SL's own content stayed,
    leaving exactly the audible remnant that makes a mute sound like a glitch rather than an edit
    (measured 2026-09-23). Converting to the shipping layout first and gating THAT means a muted
    channel is the channel the listener actually hears.

    FC survives any downmix one-to-one, which is why the dialogue case worked even in the broken
    version — and why it would have been easy to ship this without noticing.

    `mutes` is {channel_name: [(start_seconds, end_seconds), ...]} IN THE SHIPPING LAYOUT. Channels
    with no ranges pass through untouched — literally: split out and rejoined with no filter between,
    so nothing resamples a channel nobody asked to change.

    `audio_index` SELECTS THE STREAM, and it has to be said explicitly. The head used to be a bare
    `[0:a]`, which is input 0's FIRST audio stream whatever the caller had chosen — so on a release
    whose first track is a foreign dub, the per-speaker path filtered and shipped that track while
    every mute time had been computed from a different one. The whole-track fallback beside it used
    `-map 0:a:N` correctly, so the two paths disagreed about which film they were filtering."""
    target = out_layout or output_layout(layout, channels)
    names = channel_names(target)
    if not names:
        return None
    stream = "[0:a:%d]" % int(audio_index or 0)
    # Short frames before any gate (REGROUP): the gates below, and the full mutes the renderer
    # hangs on the joined output, then switch within 5 ms of where they were asked to.
    head = "%s%s," % (stream, REGROUP)
    if target != layout:
        # aformat triggers ffmpeg's own downmix, which measurement showed lands within 0.24 dB of a
        # hand-built matrix — so there is nothing to gain from writing the matrix out.
        head = "%saformat=channel_layouts=%s,%s," % (stream, target, REGROUP)
    # Requested channels are PLACED into the shipping layout, and anything that cannot be placed is
    # returned rather than dropped quietly.
    placed, dropped = {}, []
    for ch, ranges in (mutes or {}).items():
        good = [r for r in (ranges or []) if r and r[1] > r[0]]
        if not good:
            continue
        where = place(ch, names)
        if where is None:
            dropped.append(ch)
            continue
        placed.setdefault(where, []).extend(good)

    parts = ["%schannelsplit=channel_layout=%s%s"
             % (head, target, "".join("[c%s]" % n for n in names))]
    joins = []
    for n in names:
        ranges = sorted(placed.get(n, []))
        if not ranges:
            joins.append("[c%s]" % n)
            continue
        parts.append("[c%s]%s[m%s]" % (n, gate(ranges), n))
        joins.append("[m%s]" % n)
    parts.append("%sjoin=inputs=%d:channel_layout=%s[%s]"
                 % ("".join(joins), len(names), target, out_label))
    return {"filter": ";".join(parts), "layout": target,
            "muted_channels": sorted(placed), "unplaceable": sorted(dropped)}


def build_probe_command(ffprobe_or_ffmpeg, path, stream_index, channel_index, start, duration):
    """PURE. Measure one channel's RMS over one window.

    `astats` prints at INFO level, not ERROR — a `-v error` invocation produces no statistics at all
    and a parser sees an empty string, which is how this looked like a broken filter for a while
    (caught 2026-09-23)."""
    return [ffprobe_or_ffmpeg, "-nostdin", "-v", "info",
            "-ss", "%.3f" % start, "-t", "%.3f" % duration, "-i", path,
            "-map", "0:a:%d" % int(stream_index),
            "-af", "pan=mono|c0=c%d,astats=metadata=1:reset=0" % int(channel_index),
            "-f", "null", "-"]


def parse_rms_db(text):
    """PURE. The last "RMS level dB" astats printed, as a float, or None."""
    import re
    m = re.findall(r"RMS level dB:\s*(-?[\d.]+|-inf)", str(text or ""))
    if not m:
        return None
    if m[-1] == "-inf":
        return float("-inf")
    try:
        return float(m[-1])
    except ValueError:
        return None


def measure_channels(path, stream_index, layout, start, duration, channels=None,
                     ffmpeg=None):
    """{channel_name: rms_db} over one window. One ffmpeg pass per channel, on a short window."""
    import subprocess

    import versions
    ffmpeg = ffmpeg or versions.FFMPEG
    names = channel_names(layout, channels)
    out = {}
    for i, n in enumerate(names):
        try:
            r = subprocess.run(build_probe_command(ffmpeg, path, stream_index, i, start, duration),
                               capture_output=True, text=True, timeout=120)
        except (subprocess.SubprocessError, OSError):
            continue
        out[n] = parse_rms_db(r.stderr)
    return out
