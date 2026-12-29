"""THE MUTE GATE: the finished edition is LISTENED TO before it ships.

The picture has had a gate that looks at pixels since September (maskqc). The sound had gates
that count: one track, the right length. Both pass on an edition whose mutes never happened,
because a dropped filter chain changes neither number, and a film that swears in a file called
"Filtered" is the one failure this tool exists to prevent. Nothing checked for it until
2026-12-27, when a synthetic track through the real audio command turned up a film-sized mute
list ffmpeg refuses outright (ffexpr) and mutes that began a source audio frame late
(channels.REGROUP). Both had passed every argv test for three months.

WHAT IT HEARS. Every muted span, inside its edges, on the speakers that span was muted on:
the dialogue speaker for a word, every speaker for a full mute. One decode pass of the edition
per lane, measuring only the frames inside the windows.

MEASURED, on full-scale white noise in every speaker through the renderer's own command and
E-AC3 at 640k (2026-12-27): a gated dialogue speaker reads -85 dB or lower while its
neighbours play at 0, a full mute reads -103, and the silence runs from 20 ms after the span
starts to its end. Playing sound is tens of dB above the limit and a real mute tens below it.

IT FAILS CLOSED, like every gate here: a window nothing could be read in is a failure, not a
pass, and so is a decode that errors. What it cannot check is said in its report: a span too
short to listen inside is counted, never dropped quietly.
"""
import bisect
import re
import subprocess

import os

import channels
import ffexpr
import probe
import procs
import soundfill
import versions

FFMPEG = versions.FFMPEG

# The limit. See MEASURED above: 25 dB clear of the worst a correct mute read, 40 clear of
# anything a listener would call sound.
SILENT_DB = -60.0
# A mute is in force 20 ms after its start (the shipping codec's own transform smears the edge)
# and holds to its end. The guards are those with room to spare.
START_GUARD_S = 0.05
END_GUARD_S = 0.03
# The measuring frame: 480 samples, which is 10 ms at 48 kHz and at most 15 ms at the lowest
# rate E-AC3 carries. A frame is measured only if ALL of it is inside the window.
FRAME_SAMPLES = 480
FRAME_S = 0.015
# Shorter than this inside its guards and no whole frame is sure to fall in the window.
MIN_WINDOW_S = 0.04
# -inf is not JSON, and the report is stored and sent to the app.
FLOOR_DB = -200.0
LOUD_KEPT = 10


def windows(spans, start_guard=START_GUARD_S, end_guard=END_GUARD_S, min_s=MIN_WINDOW_S):
    """PURE. ([(lo, hi)], skipped): where each muted span is listened to, inside its edges,
    and how many spans were too short to listen inside at all."""
    out, skipped = [], 0
    for lo, hi in spans or []:
        a, b = float(lo) + start_guard, float(hi) - end_guard
        if b - a >= min_s:
            out.append((a, b))
        else:
            skipped += 1
    return sorted(out), skipped


def before(wins, ends):
    """PURE. The windows as far as `ends`, where the film's own sound ends before its picture does
    (render.sound_length_verdict proved the track is that long). None: it does not."""
    if ends is None:
        return wins
    cut = [(lo, min(hi, ends)) for lo, hi in wins]
    return [(lo, hi) for lo, hi in cut if hi - lo >= MIN_WINDOW_S]


def build_listen_command(ffmpeg, path, wins, channel_indexes=None, audio_index=0):
    """PURE. One pass over the edition's sound that prints the peak of every 10 ms frame lying
    wholly inside a window, and of no other frame.

    `channel_indexes` are positions in the SHIPPED track's layout; None listens to every
    speaker. `-v error` is right here although astats itself prints at info (channels.
    build_probe_command): the readings come out through ametadata's own file, not the log."""
    chain = []
    if channel_indexes:
        chain.append("pan=%dc|%s" % (len(channel_indexes),
                                     "|".join("c%d=c%d" % (i, int(c))
                                              for i, c in enumerate(channel_indexes))))
    chain += ["asetnsamples=n=%d:p=0" % FRAME_SAMPLES,
              "aselect='%s'" % ffexpr.any_of(["between(t,%.3f,%.3f)" % (lo, hi - FRAME_S)
                                              for lo, hi in wins]),
              "astats=metadata=1:reset=1",
              "ametadata=mode=print:key=lavfi.astats.Overall.Peak_level:file=-"]
    return [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-i", path,
            "-map", "0:a:%d" % int(audio_index or 0), "-af", ",".join(chain), "-f", "null", "-"]


_READING = re.compile(r"pts_time:\s*(-?[\d.]+)\s*\n\s*lavfi\.astats\.Overall\.Peak_level=(\S+)")


def parse_peaks(text):
    """PURE. [(seconds, peak_db)] from ametadata's print-out; digital silence is -inf."""
    out = []
    for t, v in _READING.findall(str(text or "")):
        try:
            out.append((float(t), float("-inf") if v == "-inf" else float(v)))
        except ValueError:
            continue
    return out


def reader(peaks):
    """What hears build_listen_command's print-out a line at a time and puts parse_peaks' answer into
    `peaks`. Its first frame is the beginning: an AI session ends the listening and it starts over."""
    before_it = [""]

    def heard(line):
        if line.startswith("frame:0 "):
            del peaks[:]
        peaks.extend(parse_peaks(before_it[0] + "\n" + line))
        before_it[0] = line
    return heard


def judge(peaks, wins, limit=SILENT_DB):
    """PURE. {"ok", "windows", "unheard", "peak_db", "loud"} for one lane.

    A window with a frame over the limit is LOUD and is named by its loudest moment. A window
    with no reading at all is UNHEARD and fails the lane just the same: the decode stopped
    short of it, or the track is not the length the map says."""
    peaks = sorted(peaks or [])
    times = [t for t, _d in peaks]
    loud, unheard, top = [], 0, None
    for lo, hi in wins or []:
        i, j = bisect.bisect_left(times, lo - 1e-6), bisect.bisect_right(times, hi + 1e-6)
        if i >= j:
            unheard += 1
            continue
        at, db = max(peaks[i:j], key=lambda p: p[1])
        top = db if top is None else max(top, db)
        if db > limit:
            loud.append({"at": round(at, 3), "db": round(max(db, FLOOR_DB), 1),
                         "from": round(lo, 3), "to": round(hi, 3)})
    loud.sort(key=lambda r: -r["db"])
    return {"ok": not loud and not unheard, "windows": len(wins or []), "unheard": unheard,
            "peak_db": None if top is None else round(max(top, FLOOR_DB), 1),
            "loud_count": len(loud), "loud": loud[:LOUD_KEPT]}


def clock(seconds):
    """PURE. h:mm:ss.s, the way a player's scrub bar reads."""
    s = round(max(0.0, float(seconds)), 1)        # first, or 59.96 reads 0:00:60.0
    return "%d:%02d:%04.1f" % (int(s // 3600), int(s % 3600 // 60), s % 60)


def _listen(path, wins, channel_indexes, ffmpeg, abort, audio_index=0):
    """One lane, run. (verdict, error): the judge's verdict, or None and why it could not listen."""
    if not wins:
        return judge([], []), None
    peaks = []
    try:
        r = procs.run_capture(build_listen_command(ffmpeg, path, wins, channel_indexes, audio_index),
                              abort=abort, on_stdout=reader(peaks), keep_stdout=False)
    except (subprocess.SubprocessError, OSError) as e:
        return None, "could not listen to the edition: %s" % e
    if r.aborted:
        return None, "cancelled"
    if r.returncode != 0:
        return None, ("could not listen to the edition: %s"
                      % ((r.stderr or "").strip()[-200:] or "ffmpeg failed"))
    return judge(peaks, wins), None


def fill_proof(path, fills, ffmpeg=FFMPEG, abort=None, audio_index=0, work_dir=None):
    """(report, error): the filled gaps of the track at `path`, held to this gate's own
    numbers. The question check() asks of the finished edition, asked of the encoded track
    as soon as there is one (soundfill.track's `prove`), so a fill that cannot be proven is
    taken back while the plain track can still be made, and never fails a finished film."""
    return soundfill.listen(
        path, fills, SILENT_DB, START_GUARD_S, END_GUARD_S, MIN_WINDOW_S,
        work_dir or os.path.dirname(str(fills.get("fills") or "")) or os.path.dirname(path),
        ffmpeg=ffmpeg, abort=abort, audio_index=audio_index)


def check(path, word_spans, full_spans, muted_channels, ffmpeg=FFMPEG, abort=None,
          audio_index=0, on_stage=None, fills=None, work_dir=None, ends=None):
    """(ok, report) for a rendered edition against the mutes it was rendered with.

    `on_stage(key, n)` is called before each listen ("words", "full", then "fills") with how
    many spans it is about to hear: each is one pass over the whole track.

    `word_spans` are the spans muted on `muted_channels` (names, as the renderer asked for
    them; empty means the whole mix was muted because no speaker could be isolated).
    `full_spans` are the spans muted on every speaker. Both in seconds, as the audio command
    took them.

    `fills` is the film's fill record (soundfill.track) when its muted words were filled
    from the sound round them. A word span that carries a fill is not silent and is not
    asked to be: it is held to its fill (soundfill.listen), which is the stricter question,
    the film's own sound from that time under THIS gate's limit in what is not the fill.
    Every other span is heard as silence exactly as before, and so is every scene, but for
    what of it was given a sound of its own (the record's `beds`, 2026-12-28: a scene's new
    background, a generated voice in a scene or in a word's mute), which is held to THAT sound
    the same way. Without the record a filled track is refused like any
    track with sound in a mute.

    `ends`: where the sound ends, in seconds, when that is before the picture (before)."""
    carrying = soundfill.filled(fills) if fills else {}
    word_w, word_short = windows(soundfill.left_silent(
        fills, [s for i, s in enumerate(word_spans or []) if i not in carrying]))
    made = soundfill.anything(fills) if fills else False
    full_w, full_short = windows(soundfill.left_silent(fills, full_spans) if fills else full_spans)
    word_w, full_w = before(word_w, ends), before(full_w, ends)
    report = {"ok": True, "error": None, "limit_db": SILENT_DB,
              "channels": list(muted_channels or []),
              "words": dict(judge([], []), too_short=word_short),
              "full": dict(judge([], []), too_short=full_short),
              "fills": None}

    def fail(why):
        report["ok"], report["error"], report["verdict"] = False, why, why
        return False, report

    if fills and len(fills.get("gaps") or []) != len(word_spans or []):
        return fail("mute QC: the fill record is not this edition's (%d row(s) for %d muted "
                    "word span(s))" % (len(fills.get("gaps") or []), len(word_spans or [])))
    if not word_w and not full_w and not made:
        short = word_short + full_short
        report["verdict"] = ("mute QC: nothing was muted — there is nothing to listen for"
                             if not short else
                             "mute QC: %d muted span(s), every one too short to listen inside"
                             % short)
        return True, report

    streams = probe.audio_streams(probe.probe(path))
    if audio_index >= len(streams):
        return fail("mute QC: the edition has no sound track to listen to")
    names = channels.channel_names(streams[audio_index].get("channel_layout"),
                                   streams[audio_index].get("channels"))
    indexes = None
    if muted_channels:
        placed = [channels.place(c, names) for c in muted_channels]
        indexes = sorted(set(names.index(p) for p in placed if p))
        if not indexes:
            return fail("mute QC: the muted speaker (%s) is not in the shipped track (%s)"
                        % (", ".join(muted_channels), ", ".join(names) or "unknown layout"))

    for key, wins, idx in (("words", word_w, indexes), ("full", full_w, None)):
        if on_stage and wins:
            on_stage(key, len(wins))
        verdict, err = _listen(path, wins, idx, ffmpeg, abort, audio_index)
        if verdict is None:
            if err == "cancelled":
                report["cancelled"] = True
            return fail("mute QC: %s" % err)
        report[key].update(verdict)

    if made:
        if on_stage:
            on_stage("fills", sum(1 for g in soundfill._rows(fills) if g.get("filled")))
        heard, err = soundfill.listen(
            path, fills, SILENT_DB, START_GUARD_S, END_GUARD_S, MIN_WINDOW_S,
            work_dir or os.path.dirname(str(fills.get("fills") or "")) or os.path.dirname(path),
            ffmpeg=ffmpeg, abort=abort, audio_index=audio_index,
            edition_channels=len(names) or streams[audio_index].get("channels"))
        report["fills"] = heard
        if err:
            if err == "cancelled":
                report["cancelled"] = True
            return fail("mute QC: %s" % err)

    w, f = report["words"], report["full"]
    if w["loud_count"]:
        worst = w["loud"][0]
        return fail("mute QC: a muted word is audible at %s (%.1f dB on %s)%s"
                    % (clock(worst["at"]), worst["db"],
                       ", ".join(muted_channels) if muted_channels else "the whole mix",
                       " and %d more" % (w["loud_count"] - 1) if w["loud_count"] > 1 else ""))
    if f["loud_count"]:
        worst = f["loud"][0]
        return fail("mute QC: sound is still playing at %s where a full mute was decided "
                    "(%.1f dB)%s" % (clock(worst["at"]), worst["db"],
                                     " and %d more" % (f["loud_count"] - 1)
                                     if f["loud_count"] > 1 else ""))
    if w["unheard"] or f["unheard"]:
        return fail("mute QC: %d muted span(s) could not be heard at all — the sound track "
                    "stops short of them" % (w["unheard"] + f["unheard"]))
    g = report["fills"]
    if g and g.get("bad"):
        worst = g["bad"][0]
        return fail("mute QC: the sound at %s where a muted %s %s%s"
                    % (clock(worst["at"]), "word was filled" if worst.get("scene") is None
                       else "scene was given its background", worst["why"],
                       " and %d more" % (g["bad_count"] - 1) if g["bad_count"] > 1 else ""))
    peaks = [p for p in (w["peak_db"], f["peak_db"]) if p is not None]
    short = word_short + full_short + (g["too_short"] if g else 0)
    said = ""
    if g and g["gaps"]:
        said = ("; %d filled gap(s) held to their fill: %.1f dB clear of it at worst, the "
                "film's own sound under %.1f dB" % (g["gaps"], g["worst_residual_db"],
                                                    g["worst_leak_db"]))
    report["verdict"] = ("mute QC: %d muted word span(s) and %d full mute(s) listened to: silent "
                         "(loudest %.1f dB)%s%s"
                         % (len(word_w), len(full_w), max(peaks) if peaks else FLOOR_DB, said,
                            "; %d too short to listen inside" % short if short else ""))
    return True, report
