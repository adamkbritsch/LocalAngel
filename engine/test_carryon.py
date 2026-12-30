# PARTS 3
"""A render that is stopped late carries on from there (pass2.keep_made, made, prove).

User-dictated 2026-10-07: "it should continue where it left off when re-activated, not at the
beginning of the step". The segments always were kept. Everything after them was not (found by
reading, 2026-12-28): Deactivate during the checks deleted the finished edition, and one during
the sound, the mux or a check had the picture joined, the sound made (about five seconds a
muted word with the fill, and Pulp Fiction has 421 mutes) and the file put together again."""

import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import edgeqc
import maskqc
import muteqc
import pass2
import probe
import render
import segmap
import settings
import soundfill
import versions

W, H, RATE = 320, 180, "24000/1001"
X265 = ("keyint=24:min-keyint=24:open-gop=0:log-level=error:colorprim=bt2020:transfer=smpte2084:"
        "colormatrix=bt2020nc")
STAGES = ("encode_segment", "copy_segment", "keep_picture", "sound_track")


def setUpModule():
    """No render here says anything: the real voice model started for every small film, ten seconds
    each, on whatever machine the suites run on (2026-12-29). test_voices.py is where it is tested."""
    p = mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test"))
    p.start()
    unittest.addModuleCleanup(p.stop)


def have(*tools):
    return all(shutil.which(t) or os.path.exists(t) for t in tools)


class SmallFilm(object):
    """A film a few seconds long, and its map."""

    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.made, True)
        cls.film = os.path.join(cls.made, "Hdr (2020) [2160p HEVC 10bit AC3 2.0].mkv")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=%dx%d:r=%s:d=14" % (W, H, RATE), "-f", "lavfi", "-i",
                        "sine=f=440:r=48000:d=14", "-shortest", "-c:v", "libx265", "-preset",
                        "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params", X265, "-c:a", "ac3",
                        "-metadata:s:a:0", "language=eng", cls.film], check=True)

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(setattr, settings, "STATE_DIR", settings.STATE_DIR)
        settings.STATE_DIR = os.path.join(self.d, "state")
        n = probe.packet_frame_count(self.film)
        sm = segmap.new_map(probe.fingerprint(self.film), os.path.basename(self.film),
                            n * 1001 / 24000.0, RATE, W, H)
        sm["media"].update(total_frames=n, active_area=[W, H, 0, 0], time_base="1/1000")
        sm.update(tier="PG", state="approved", cuts=[])
        base = {"bucket": "review", "coarse_boxes": [], "confidence": .93, "note": "",
                "shot_id": None, "sources": ["vidangel"], "tracks": None}
        sm["moments"] = [
            dict(base, id="m0000", category="violence", label="Graphic Violence", severity=1,
                 decision="blackout+mute", start_frame=100, end_frame=150, peak_frame=100,
                 vidangel={"heading": "Graphic Violence", "tags": [1]}),
            dict(base, id="m0001", category="language", label="profanity", severity=4,
                 decision="mute", start_frame=200, end_frame=212, peak_frame=200, text="damn")]
        self.map = os.path.join(self.d, "map.json")
        segmap.save(sm, self.map, "2026-12-28T00:00:00Z")
        self.out, self.proxy = os.path.join(self.d, "out"), None

    def two_screens(self, out=None, end=290, label="Violence", folder="out"):
        """The film with a second black screen, 250 to `end`, saying `label`; rendered into `folder`."""
        sm, _why = segmap.load(self.map)
        one = [m for m in sm["moments"] if m["id"] != "m0002"]
        sm["moments"] = one + [dict(one[0], id="m0002", start_frame=250, end_frame=end, peak_frame=250, label=label,
                                    vidangel={"heading": label, "tags": [2]})]
        segmap.save(sm, self.map, "2026-12-29T00:00:00Z")
        self.out = os.path.join(self.d, folder)


@unittest.skipUnless(have(versions.FFMPEG, versions.FFPROBE, versions.X265, versions.MKVMERGE),
                     "needs the real tools")
class StoppedLateTests(SmallFilm, unittest.TestCase):
    """That film through pass2.run, stopped, and run again."""

    def go(self, abort=None, **patched):
        """One render: (out, report, how often each stage ran). `patched` replaces a stage, or a
        gate as `maskqc`, `edgeqc`, `muteqc`."""
        gates = {"maskqc": maskqc, "edgeqc": edgeqc, "muteqc": muteqc}
        seen, watching = {}, []
        for name in STAGES:
            seen[name] = mock.patch.object(pass2, name,
                                           side_effect=patched.get(name) or getattr(pass2, name))
        for name, mod in gates.items():
            seen[name] = mock.patch.object(mod, "check", side_effect=patched.get(name) or mod.check)
        seen["mux"] = mock.patch.object(render, "build_mux_command",
                                        side_effect=patched.get("mux") or render.build_mux_command)
        calls = {}
        for name, p in seen.items():
            calls[name] = p.start()
            watching.append(p)
        try:
            out, report = pass2.run(self.map, self.film, out_dir=self.out, summaries=False,
                                    sound_fill=False, abort=abort, proxy=self.proxy)
        finally:
            for p in watching:
                p.stop()
        return out, report, dict((k, v.call_count) for k, v in calls.items())

    def stopped(self, **patched):
        out, report, ran = self.go(abort=self.abort, **patched)
        self.assertIsNone(out)
        self.assertTrue(report.get("cancelled"), report)
        return ran

    def stop_in(self, stage):
        """`stage`, with the pipeline switched off in the middle of it. The film is so short that
        a real check or a real mux can be over before it has looked at the flag, so those are
        stood in for: a check that says it was stopped, a mux that never ends."""
        self.abort = threading.Event()

        def stopped(*a, **kw):
            self.abort.set()
            if stage in ("maskqc", "edgeqc", "muteqc"):
                return False, {"error": "cancelled", "cancelled": True}
            if stage == "sound_track":
                return {"error": "cancelled", "cancelled": True}, None, {}
            if stage == "mux":
                return ["/bin/sleep", "20"]
            return self.real_keep(*a, **kw)
        self.real_keep = pass2.keep_picture
        return {stage: stopped}

    def test_the_time_left_is_told_by_the_work_left_and_by_this_runs_speed(self):
        """What the render says of itself, piece by piece: what it made in this run, the seconds that
        took without a pause, and what is still to make. Pieces that were there count as neither."""
        told, held, real = [], [0.0], pass2.encode_segment

        def tell(key, done, total, unit=None, work=None):
            told.append((done, total, work))

        def paused(*a, **kw):
            held[0] += 1000.0
            return real(*a, **kw)
        for p in (mock.patch.object(pass2.progress, "progress", tell),
                  mock.patch.object(pass2.procs, "held_seconds", lambda: held[0])):
            p.start()
            self.addCleanup(p.stop)
        self.stopped(encode_segment=paused, **self.stop_in("keep_picture"))
        first = [w for _d, _t, w in told if w]
        self.assertEqual(len(first), told[0][1])
        self.assertEqual(first[0][:2], (0.0, 0.0))
        for (m0, _s0, l0), (m1, _s1, l1) in zip(first, first[1:]):
            self.assertGreater(m1, m0)
            self.assertAlmostEqual(m1 + l1, m0 + l0)
        self.assertLess(first[-1][1], 0)                  # the made-up pause is taken off
        del told[:]
        self.assertTrue(self.go()[0])
        again = [w for _d, _t, w in told if w]
        self.assertEqual([w[:2] for w in again], [(0.0, 0.0)] * len(first))
        self.assertEqual([w[2] for w in again], [w[2] for w in first])

    def finished(self, ran, *again):
        """The second run made an edition, and only `again` was done again."""
        self.assertEqual(sorted(k for k, n in ran.items() if n), sorted(again))

    def sleepy(self, times, says=""):
        """An x265 that takes every frame and then sleeps for good, `times` times, and is x265
        after that: what the real one did on a busy machine (2026-12-29)."""
        path, count = os.path.join(self.d, "x265"), os.path.join(self.d, "naps")
        with open(path, "w") as f:
            f.write("#!/bin/sh\nn=$(cat '%s' 2>/dev/null || echo 0)\nif [ $n -lt %d ]; then echo $((n+1)) > '%s'\n"
                    "echo '%s' >&2; cat > /dev/null; exec sleep 600; fi\nexec '%s' \"$@\"\n"
                    % (count, times, count, says, versions.X265))
        os.chmod(path, 0o755)
        for patch in (mock.patch.object(versions, "X265", path),
                      mock.patch.object(pass2, "STUCK_SECONDS", 1.5)):
            patch.start()
            self.addCleanup(patch.stop)
        return count

    def test_an_encoder_that_falls_asleep_is_ended_and_its_piece_made_again(self):
        count = self.sleepy(1)
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((open(count).read().strip(), ran["encode_segment"]), ("1", 1))

    def test_one_that_said_why_before_it_slept_is_quoted_and_not_asked_again(self):
        """x265 4.4 that cannot open its encoder prints the reason and never ends."""
        count = self.sleepy(99, says="x265 [error]: this film cannot be encoded")
        out, report, _ran = self.go()
        self.assertIsNone(out)
        self.assertIn("this film cannot be encoded", report["error"])
        self.assertEqual(open(count).read().strip(), "1")

    def test_one_that_always_does_fails_the_film_and_says_so(self):
        self.sleepy(99)
        out, report, _ran = self.go()
        self.assertIsNone(out)
        self.assertIn("stopped working", report["error"])

    def heard(self, *answers):
        """The finished sound says these words, one list a hearing ("stop": switched off there)."""
        scan, self.hearings = os.path.join(self.d, "scan"), 0
        os.makedirs(scan, exist_ok=True)
        with open(os.path.join(scan, "words.json"), "w") as f:
            f.write("[]")
        self.proxy = os.path.join(scan, "proxy.mp4")
        answers = list(answers)

        def hear(sound, folder, lx, **kw):
            got, self.hearings = answers.pop(0), self.hearings + 1
            if got == "stop":
                self.abort.set()
                return None, "cancelled"
            return {"words": [{"text": t, "start_cs": a, "end_cs": b, "p": 0.9, "placed": True}
                              for t, a, b in got], "cuts": [[0, 1400]]}, "heard"
        for patch in (mock.patch.object(pass2.listened.lastlisten, "hear", hear),
                      mock.patch.object(pass2.listened.lastlisten, "imagined", lambda *a, **kw: [])):   # they are said
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_word_the_last_listen_finds_is_muted_and_costs_the_sound_alone(self):
        """The picture of a whole film was to be encoded again for one more muted word: a word is
        no pixel, and the pieces of the picture were kept by a list that held it."""
        self.heard([("shit", 1100, 1140)], [])
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((ran["encode_segment"], ran["keep_picture"], ran["sound_track"], ran["mux"]),
                         (1, 1, 2, 1))
        self.assertEqual(self.hearings, 2)
        self.assertIn("1 more word(s) muted", report["last_listen"])
        words = [m for m in segmap.load(self.map)[0]["moments"] if m["category"] == "language"]
        self.assertEqual([m["text"] for m in words], ["damn", "shit"])
        self.assertEqual(report["stages"]["audio"]["mutes"], 2)

    def test_the_pieces_of_the_sound_are_there_for_a_second_round_and_gone_after_the_last(self):
        self.heard([("shit", 1100, 1140)], [])
        real, there = pass2.sound_track, []
        folder = os.path.join(self.out, pass2.soundfill.DIR_NAME, pass2.soundfill.KEPT)

        def sound(*a, **kw):
            there.append(os.path.isdir(folder))
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "a.npz"), "w"):
                pass
            return real(*a, **kw)
        out, report, _ran = self.go(sound_track=sound)
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual(there, [False, True])
        self.assertFalse(os.path.exists(folder))

    def test_a_stopped_film_is_checked_for_the_mutes_its_sound_was_made_with(self):
        """A clean word can make its mute longer than the map's (voices.widened). The record of the sound says so, in
        the run that made it and in the one after a stop; an old one, or none, means the map's."""
        a, b = 200 * 1001 / 24000.0, 212 * 1001 / 24000.0
        real, path = pass2.sound_track, os.path.join(self.d, "fill.json")
        at = lambda *t: [int(round(x * 48000)) for x in t]

        def sound(longer):
            def made(*k, **kw):
                failed, _fills, info = real(*k, **kw)
                rec = {"rev": pass2.soundfill.FILL_REV, "rate": 48000, "path": path, "scenes": [], "beds": [],
                       "gaps": [{"span": [a, b + longer], "at": at(a, b + longer), "filled": True, "why": ""}],
                       "lines": [dict(zip(("lo", "hi"), at(a, b + longer)), id="w", why="")]}
                with open(path, "w") as f:
                    json.dump(rec, f)
                return failed, rec, info
            return made
        for longer in (0.2, 0.0):
            heard = []

            def gate(path, words, full, *k, **kw):
                heard.append(words)
                return (False, {"error": "cancelled", "cancelled": True}) if len(heard) == 1 else (True, {"verdict": "ok"})
            self.setUp()
            self.stop_in("muteqc")
            with mock.patch.object(pass2.soundfill, "load", side_effect=lambda p: json.load(open(p))):
                self.stopped(sound_track=sound(longer), muteqc=gate)
                out, report, ran = self.go(muteqc=gate)
            self.assertIsNotNone(out, report.get("error"))
            self.assertEqual((ran["sound_track"], len(heard)), (0, 2))
            for words in heard:
                self.assertEqual([(round(p, 3), round(q, 3)) for p, q in words], [(round(a, 3), round(b + longer, 3))])
                self.assertIsInstance(words[0], tuple)

    def test_a_stop_in_the_last_listen_leaves_only_that(self):
        self.abort = threading.Event()
        self.heard("stop", [])
        self.stopped()
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "mux", "maskqc", "edgeqc", "muteqc")

    def test_a_word_that_cannot_be_got_rid_of_ships_nothing(self):
        self.heard(*[[("shit", 1000 + 100 * n, 1040 + 100 * n)] for n in range(3)])
        out, report, ran = self.go()
        self.assertIsNone(out)
        self.assertIn("0:00:12", report["error"])
        self.assertEqual((ran["mux"], ran["encode_segment"]), (0, 1))

    def test_what_the_last_listen_said_is_still_told_after_a_stop_in_a_check(self):
        self.heard([])
        self.stopped(**self.stop_in("muteqc"))
        _out, report, _ran = self.go()
        self.assertIn("no listed word left", report["last_listen"])
        self.assertEqual(self.hearings, 1)

    def boxed(self, down=0):
        """A box that goes with a word on twelve frames of it, so much further `down`."""
        sm = segmap.load(self.map)[0]
        sm["moments"] = [m for m in sm["moments"] if m["id"] != "m0002"]
        sm["moments"].append(dict(sm["moments"][0], id="m0002", category="seen", label="Writing", decision="box",
                                  start_frame=250, end_frame=262, peak_frame=250,
                                  boxes=[[[60 + n, 40 + down, 160 + n, 80 + down]] for n in range(12)]))
        segmap.save(sm, self.map, "2026-12-28T00:00:00Z")

    def seen_card(self):
        return [m for m in segmap.load(self.map)[0]["moments"] if m["category"] == "seen"][0]

    def test_a_box_that_covers_its_word_passes(self):
        self.boxed()
        out, report, _ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((self.seen_card()["decision"], report["box_qc"]["frames"]), ("box", 12))
        self.assertNotIn("box_refused", report)

    def test_a_box_the_gate_refuses_becomes_the_whole_black_screen_and_the_sound_stays(self):
        """Nobody paints it here. Refused and left at that, the film would say the same at every Start, and the rule is the
        whole screen where no box can be had (2026-12-29)."""
        self.boxed()
        with mock.patch.object(pass2.framepipe, "paint", lambda *a, **k: None):
            out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((self.seen_card()["decision"], self.seen_card().get("boxes")), ("blackout", None))
        self.assertEqual((ran["sound_track"], ran["mux"]), (1, 2))
        self.assertIn("not black at frame 250", report["box_refused"])

    def test_a_refusal_no_box_answers_for_ships_nothing(self):
        self.boxed()
        no = (False, {"ok": False, "error": "box QC: another picture", "refused": [[0, 1]]})
        with mock.patch.object(pass2.boxqc, "check", return_value=no):
            out, report, ran = self.go()
        self.assertIsNone(out)
        self.assertIn("another picture", report["error"])
        self.assertEqual((ran["mux"], self.seen_card()["decision"]), (1, "box"))

    def test_a_stop_in_the_last_check_leaves_only_that_check(self):
        self.stopped(**self.stop_in("muteqc"))
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "muteqc")
        # And it says as much as an edition that was never stopped.
        shutil.rmtree(self.out)
        _out, whole, _ran = self.go()
        self.assertEqual(report["verify"], whole["verify"])

    def test_a_stop_in_the_first_check_leaves_the_checks(self):
        ran = self.stopped(**self.stop_in("maskqc"))
        self.assertEqual(ran["edgeqc"] + ran["muteqc"], 0)
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "maskqc", "edgeqc", "muteqc")

    def test_a_stop_as_the_file_is_put_together_keeps_the_picture_and_the_sound(self):
        self.stopped(**self.stop_in("mux"))
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "mux", "maskqc", "edgeqc", "muteqc")

    def test_a_mux_that_failed_leaves_no_half_file_and_says_why(self):
        """2026-12-29, on a full disk: the half stayed, as big as the film, on that very disk; and the
        reason was the three lines mkvmerge greets with."""
        half = ("printf \"mkvmerge v99.0 ('Buka') 64-bit\\n'x': Using the demultiplexer for HEVC.\\n"
                "Progress: 1%%\\rError: Could not write: No space left on device\\n\"; echo half > \"$0\"; exit 2")
        out, rep, _ran = self.go(mux=lambda _m, _v, _a, out, **_k: ["/bin/sh", "-c", half, out])
        self.assertIsNone(out)
        self.assertEqual(rep["error"], "mux failed: Error: Could not write: No space left on device")
        self.assertEqual([n for n in os.listdir(self.out) if n.endswith(".mkv")], [])

    def test_a_stop_while_the_sound_is_made_keeps_the_picture(self):
        self.stopped(**self.stop_in("sound_track"))
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "sound_track", "mux", "maskqc", "edgeqc", "muteqc")

    def test_a_stop_after_the_last_piece_keeps_them_all(self):
        self.stopped(**self.stop_in("keep_picture"))
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "keep_picture", "sound_track", "mux", "maskqc", "edgeqc", "muteqc")

    def test_the_picture_is_not_on_the_disk_a_second_time(self):
        """Until 2026-12-30 the pieces were joined into one stream first, as big as the film, for the one tool that read
        it; with the download and the edition that was four times the file, and The Odyssey (83 GB) had no room."""
        there = []

        def mux(*a, **kw):
            there.append(sorted(n for d, _s, names in os.walk(self.out) for n in names
                                if n.endswith(".hevc") and os.path.basename(d) != "segments"))
            return self.real_mux(*a, **kw)
        self.real_mux = render.build_mux_command
        self.two_screens()
        out, report, ran = self.go(mux=mux)
        self.assertIsNotNone(out, report.get("error"))
        self.assertGreater(ran["encode_segment"] + ran["copy_segment"], 3)
        self.assertEqual(there, [[]])

    def test_the_edition_is_to_the_byte_the_one_a_joined_picture_gives(self):
        beside = os.path.join(self.d, "joined.mkv")

        def mux(tool, pieces, audio, out, **kw):
            whole = os.path.join(self.d, "joined.hevc")
            with open(whole, "wb") as dst:
                for piece in pieces:
                    with open(piece, "rb") as src:
                        shutil.copyfileobj(src, dst)
            subprocess.run(self.real_mux(tool, whole, audio, beside, **kw), check=True, stdout=subprocess.DEVNULL)
            return self.real_mux(tool, pieces, audio, out, **kw)
        self.real_mux = render.build_mux_command
        self.two_screens()
        out, report, _ran = self.go(mux=mux)
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual(pass2.checksum_of(out), pass2.checksum_of(beside))

    def test_a_stream_joined_by_an_older_engine_goes_before_its_room_is_needed(self):
        self.stopped(**self.stop_in("sound_track"))
        old = os.path.join(self.out, "masked.hevc")
        for name in (old, old + pass2.MADE_SUFFIX, old + ".part"):
            with open(name, "w") as f:
                f.write("as big as the film")
        there = []

        def sound(*a, **kw):
            there.extend(n for n in os.listdir(self.out) if n.startswith("masked"))
            return self.real_sound(*a, **kw)
        self.real_sound = pass2.sound_track
        self.assertTrue(self.go(sound_track=sound)[0])
        self.assertEqual(there, [])

    def test_a_piece_that_is_gone_or_cut_short_is_made_again_whatever_the_note_says(self):
        self.two_screens()
        self.stopped(**self.stop_in("sound_track"))
        segs = os.path.join(self.out, "segments")
        one, two = [os.path.join(segs, n) for n in sorted(os.listdir(segs)) if n.startswith("encode") and n.endswith(".hevc")]
        os.unlink(one)
        os.truncate(two, os.path.getsize(two) // 2)
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((ran["encode_segment"], ran["copy_segment"]), (2, 0))

    def test_a_stop_while_finished_pieces_are_counted_throws_none_away(self):
        self.stopped(**self.stop_in("keep_picture"))
        segs = os.path.join(self.out, "segments")
        before = dict((n, os.stat(os.path.join(segs, n)).st_mtime_ns) for n in os.listdir(segs))
        self.abort = threading.Event()

        def count(*_a, **_k):
            self.abort.set()
            return 0
        with mock.patch.object(render, "hevc_frame_count", side_effect=count):
            ran = self.stopped()
        self.assertEqual(ran["encode_segment"] + ran["copy_segment"], 0)
        self.assertEqual(before, dict((n, os.stat(os.path.join(segs, n)).st_mtime_ns)
                                      for n in os.listdir(segs)))

    def pictures(self, path):
        """The checksum of every decoded frame of a film."""
        r = subprocess.run([versions.FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-f", "framemd5", "-"],
                           stdout=subprocess.PIPE, check=True)
        return [ln.split(b",")[-1].strip() for ln in r.stdout.splitlines() if not ln.startswith(b"#")]

    def made_after(self, **changed):
        """How many pieces the changed film made again, its edition held to one made whole."""
        self.two_screens()
        first = self.stopped(**self.stop_in("keep_picture"))
        self.assertEqual(first["encode_segment"], 2)
        self.two_screens(**changed)
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.two_screens(folder="whole", **changed)
        whole, report, all_of_it = self.go()
        self.assertIsNotNone(whole, report.get("error"))
        self.assertEqual(self.pictures(out), self.pictures(whole))
        self.assertGreater(all_of_it["encode_segment"] + all_of_it["copy_segment"], 3)
        return ran["encode_segment"], ran["copy_segment"]

    def test_a_longer_black_screen_makes_only_its_own_piece_again(self):
        """The whole picture was made again for one second: 55 minutes for Pulp Fiction."""
        self.assertEqual(self.made_after(end=300), (1, 0))

    def test_and_so_do_other_words_on_one(self):
        self.assertEqual(self.made_after(label="Gore"), (1, 0))

    def test_a_box_somewhere_else_makes_only_its_own_piece_again(self):
        """A box is painted into the pictures, and the command that makes them says nothing of it."""
        self.boxed()
        first = self.stopped(**self.stop_in("keep_picture"))
        self.assertGreater(first["encode_segment"] + first["copy_segment"], 2)
        self.boxed(down=9)
        again = self.stopped(**self.stop_in("keep_picture"))
        self.assertEqual((again["encode_segment"], again["copy_segment"]), (1, 0))

    def test_a_piece_that_reaches_further_takes_its_neighbour_with_it(self):
        self.assertEqual(self.made_after(end=320), (1, 0))

    def test_a_piece_made_by_other_code_is_made_again(self):
        self.two_screens()
        first = self.stopped(**self.stop_in("keep_picture"))
        with mock.patch.object(pass2, "PICTURE_REV", pass2.PICTURE_REV + 1):
            again = self.stopped(**self.stop_in("keep_picture"))
        self.assertEqual((again["encode_segment"], again["copy_segment"]),
                         (first["encode_segment"], first["copy_segment"]))

    def test_pieces_that_are_no_longer_wanted_go(self):
        """They are as big as the film, and nothing else would ever throw them away."""
        self.two_screens()
        self.stopped(**self.stop_in("keep_picture"))
        segs = os.path.join(self.out, "segments")
        with open(os.path.join(segs, "seg0003.hevc"), "w") as f:
            f.write("a piece nobody can name")
        before = set(n for n in os.listdir(segs) if n.endswith(".hevc"))
        self.two_screens(end=300)
        self.stopped(**self.stop_in("keep_picture"))
        after = set(n for n in os.listdir(segs) if n.endswith(".hevc"))
        self.assertEqual((len(after), len(before - after), len(after - before)), (len(before) - 1, 2, 1))

    def test_a_refusal_keeps_nothing_it_was_made_of_but_the_pieces(self):
        """A check that says no is not a stop: the edition is gone, and Retry (after a fix,
        usually) joins, makes the sound and puts the file together again, every check from the
        first. Only the encoded pieces stay, as they always did."""
        def no(*_a, **_k):
            return False, {"error": "a word can be heard"}
        for gate in ("maskqc", "edgeqc", "muteqc"):
            with self.subTest(gate=gate):
                out, report, _ran = self.go(**{gate: no})
                self.assertIsNone(out)
                self.assertFalse(report.get("cancelled"))
                self.assertIn("a word can be heard (shipped nothing)", report["error"])
                left = os.listdir(self.out)
                self.assertEqual([n for n in left if n.endswith(".mkv") or
                                  n.endswith(pass2.MADE_SUFFIX)], [], left)
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.finished(ran, "keep_picture", "sound_track", "mux", "maskqc", "edgeqc", "muteqc")

    def test_a_proven_edition_of_other_choices_is_not_kept_beside_the_new_one(self):
        """Its upload failed, and the film was started again at another level: another name, so
        nothing writes over it, and nobody will ever send it. It is as big as the film."""
        out, report, _ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertTrue(os.path.exists(out + pass2.VERIFIED_SUFFIX))
        sm, _why = segmap.load(self.map)
        sm["tier"] = "G"
        segmap.save(sm, self.map, "2026-12-29T00:00:01Z")
        new, report, _ran = self.go()
        self.assertIsNotNone(new, report.get("error"))
        self.assertNotEqual(new, out)
        self.assertEqual(sorted(n for n in os.listdir(self.out) if ".mkv" in n),
                         sorted([os.path.basename(new), os.path.basename(new) + pass2.VERIFIED_SUFFIX]))

    def test_a_film_that_cannot_be_counted_is_not_called_another_file(self):
        with mock.patch.object(probe, "packet_frame_count", return_value=0):
            out, report, _ran = self.go()
        self.assertIsNone(out)
        self.assertIn("could not be read from end to end", report["error"])
        self.assertNotIn("changed", report["error"])

    def test_an_edition_from_other_choices_is_not_the_one_carried_on(self):
        self.stopped(**self.stop_in("muteqc"))
        sm, _why = segmap.load(self.map)
        sm["moments"][1]["end_frame"] = 220
        segmap.save(sm, self.map, "2026-12-28T00:00:01Z")
        out, report, ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual((ran["sound_track"], ran["mux"], ran["maskqc"]), (1, 1, 1))

    def test_a_finished_edition_leaves_no_note_behind(self):
        out, report, _ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual([n for n in os.listdir(self.out) if n.endswith(pass2.MADE_SUFFIX)], [])

    def test_a_stop_as_the_file_is_put_together_leaves_no_half_a_file(self):
        self.stopped(**self.stop_in("mux"))
        self.assertEqual([n for n in os.listdir(self.out) if ".mkv" in n], [])

    def test_an_unproven_edition_for_another_level_goes(self):
        """Stopped in its checks at one level, started again at another: nothing would ever have
        proven or removed the first, and it is as big as the film."""
        self.stopped(**self.stop_in("muteqc"))
        sm, _why = segmap.load(self.map)
        sm["tier"] = "G"
        segmap.save(sm, self.map, "2026-12-28T00:00:01Z")
        out, report, _ran = self.go()
        self.assertIsNotNone(out, report.get("error"))
        self.assertEqual([n for n in os.listdir(self.out) if n.endswith(".mkv")],
                         [os.path.basename(out)])


class MadeNoteTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.path = os.path.join(self.d, "masked.hevc")
        with open(self.path, "wb") as f:
            f.write(b"x" * 100)

    def test_only_the_same_file_of_the_same_making_is_kept(self):
        self.assertIsNone(pass2.made(self.path, "a"))
        pass2.keep_made(self.path, "a", frames=7)
        self.assertEqual(pass2.made(self.path, "a")["frames"], 7)
        self.assertIsNone(pass2.made(self.path, "b"))
        with open(self.path, "ab") as f:
            f.write(b"y")
        self.assertIsNone(pass2.made(self.path, "a"), "it was written to since")

    def test_a_note_without_its_file_is_nothing(self):
        pass2.keep_made(self.path, "a")
        os.unlink(self.path)
        self.assertIsNone(pass2.made(self.path, "a"))

    def test_a_forgotten_note_is_gone_and_forgetting_twice_is_harmless(self):
        pass2.keep_made(self.path, "a")
        pass2.forget_made(self.path)
        pass2.forget_made(self.path)
        self.assertIsNone(pass2.made(self.path, "a"))
        self.assertEqual(os.listdir(self.d), ["masked.hevc"])

    def test_filled_sound_is_kept_only_with_what_the_mute_gate_needs(self):
        """The gate holds a filled word to its fill and to the film's own sound from that time.
        Without those files the sound cannot be proven, so it is made again."""
        self.assertEqual(pass2.kept_fills(None), (None, True))
        rec = {"rev": soundfill.FILL_REV, "gaps": []}
        for k in ("fills", "taken"):
            rec[k] = os.path.join(self.d, k)
            open(rec[k], "w").close()
        path = os.path.join(self.d, "fill.json")
        import json
        with open(path, "w") as f:
            json.dump(rec, f)
        self.assertEqual(pass2.kept_fills(path), (rec, True))
        os.unlink(rec["taken"])
        self.assertFalse(pass2.kept_fills(path)[1])
        self.assertFalse(pass2.kept_fills(os.path.join(self.d, "gone.json"))[1])


class HeardWhileReadingTests(unittest.TestCase):
    """Reading a 46 GB film from end to end takes minutes, and Deactivate waited for it."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.slow = os.path.join(self.d, "ffprobe")
        with open(self.slow, "w") as f:
            f.write("#!/bin/sh\nexec sleep 20\n")
        os.chmod(self.slow, 0o755)
        self.abort = threading.Event()

    def soon(self, what):
        t = threading.Timer(0.2, self.abort.set)
        t.start()
        self.addCleanup(t.cancel)
        t0 = time.monotonic()
        got = what()
        self.assertLess(time.monotonic() - t0, 10)
        return got

    def test_a_check_that_could_not_read_because_of_a_stop_is_no_refusal(self):
        """verify_output reads the whole edition, and a read that was stopped counts no frames."""
        self.abort.set()
        out = os.path.join(self.d, "a.mkv")
        open(out, "w").close()
        note = {"identity": "a", "has_dv": False, "mastering": False, "audio": 1}
        with mock.patch.object(render, "verify_output", return_value=(False, "0 frames")):
            got, report = pass2.finish(out, "/film.mkv", {"fingerprint": "f"}, note, {}, RATE, 9,
                                       9, {}, [], (W, H, 0, 0), abort=self.abort)
        self.assertIsNone(got)
        self.assertTrue(report["cancelled"])
        self.assertTrue(os.path.exists(out), "the edition is still there to be checked")

    def test_the_films_frames(self):
        self.assertEqual(self.soon(lambda: probe.packet_frame_count(
            "/film.mkv", ffprobe=self.slow, abort=self.abort)), 0)

    def test_the_films_keyframes(self):
        self.assertEqual(self.soon(lambda: probe.keyframes(
            "/film.mkv", RATE, "1/1000", ffprobe=self.slow, abort=self.abort)), [])

    def test_a_streams_pictures(self):
        path = os.path.join(self.d, "a.hevc")
        with open(path, "wb") as f:
            f.write(b"\0\0\1\x02\x01\x80" * 50)
        self.assertGreater(render.hevc_frame_count(path), 0)
        self.abort.set()
        self.assertEqual(render.hevc_frame_count(path, abort=self.abort), 0)

    def test_the_mask_gate(self):
        read = []

        def frame(*_a, **_k):
            read.append(1)
            self.abort.set()
            return None
        probes = [{"id": "m", "frame": f, "seconds": f / 24.0, "point": (0.5, 0.5), "role": "interior"}
                  for f in range(10, 20)]
        with mock.patch.object(maskqc, "_read_frame", side_effect=frame):
            maskqc.read_probes(self.slow, probes, (W, H, 0, 0), W, H, abort=self.abort)
        self.assertEqual(len(read), 1)


# One render in a process of its own, which ends itself and every tool it started as a lost power does, at the step
# named: no handler runs, nothing is tidied.
ENDS = """
import os, signal, sys
from unittest import mock
import edgeqc, maskqc, muteqc, pass2, render, settings
at, where, film, out, settings.STATE_DIR = sys.argv[1:6]


def end(*_a, **_k):
    os.killpg(0, signal.SIGKILL)


def half(path):
    with open(path, "wb") as f:
        f.write(os.urandom(30000))
    end()


def then(mod, name, nth=1, after=False, first=None):
    real, left = getattr(mod, name), [nth]

    def f(*a, **kw):
        left[0] -= 1
        if left[0] == 0 and not after:
            (first or end)(*a, **kw)
        got = real(*a, **kw)
        return end() if left[0] == 0 else got
    mock.patch.object(mod, name, f).start()


mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test")).start()
steps = {
    "in the first piece": lambda: then(pass2, "encode_segment", first=lambda s, a, b, r, o, **k: half(o + ".part")),
    "after the first piece": lambda: then(pass2, "encode_segment", after=True),
    "in a copied piece": lambda: then(pass2, "copy_segment", nth=2, first=lambda s, a, b, o, *r, **k: half(o + ".part")),
    "after the last piece": lambda: then(pass2, "keep_picture"),
    "with the picture noted": lambda: then(pass2, "keep_picture", after=True),
    "in the sound": lambda: then(pass2, "sound_track", first=lambda *a, **k: half(os.path.join(out, "audio.eac3"))),
    "after the sound": lambda: then(pass2, "sound_track", after=True),
    "in the mux": lambda: then(render, "build_mux_command", first=lambda t, p, a, o, **k: half(o)),
    "in the mask check": lambda: then(maskqc, "check"),
    "in the edge check": lambda: then(edgeqc, "check"),
    "in the mute check": lambda: then(muteqc, "check"),
    "before it is called proven": lambda: then(pass2, "mark_verified"),
    "with the pieces half thrown away": lambda: then(pass2.shutil, "rmtree", first=lambda d, **k: (
        [os.unlink(os.path.join(d, n)) for n in sorted(os.listdir(d))[:2]], end())),
}
if at == "?":
    print("\\n".join(steps))
    sys.exit(0)
if at:
    steps[at]()
got, report = pass2.run(where, film, out_dir=out, summaries=False, sound_fill=False)
print(got or report.get("error"))
sys.exit(0 if got else 3)
"""


@unittest.skipUnless(have(versions.FFMPEG, versions.FFPROBE, versions.X265, versions.MKVMERGE),
                     "needs the real tools")
class LostPowerTests(SmallFilm, unittest.TestCase):
    """The engine is killed at a step, and started again: the edition is to the byte the one nobody interrupted."""

    def one(self, at, name):
        """(how it ended, what it said, the edition's checksum) of a run in `name` that ends at `at`."""
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", ENDS, at, self.map, self.film, os.path.join(self.d, name),
                            settings.STATE_DIR], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           cwd=os.path.dirname(os.path.abspath(pass2.__file__)), start_new_session=True)
        said = r.stdout.strip().split("\n")[-1]
        return r.returncode, said + r.stderr[-300:] * (r.returncode == 3), pass2.checksum_of(said) if r.returncode == 0 and at != "?" else None

    def test_killed_at_every_step_it_ends_with_the_very_same_file(self):
        self.two_screens()
        steps = subprocess.run([sys.executable, "-W", "ignore", "-c", ENDS, "?", "-", "-", "-", "-"], stdout=subprocess.PIPE,
                               cwd=os.path.dirname(os.path.abspath(pass2.__file__)), universal_newlines=True).stdout.split("\n")[:-1]
        self.assertGreater(len(steps), 10)
        code, said, whole = self.one("", "whole")
        self.assertEqual(code, 0, said)

        def killed(n):
            name = "out%d" % n
            first = self.one(steps[n], name)[0]
            code, said, got = self.one("", name)
            left = [x for _d, _s, names in os.walk(os.path.join(self.d, name)) for x in names if x.endswith((".hevc", ".part"))]
            return steps[n], first, code, got == whole or said, left
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for at, first, code, same, left in pool.map(killed, range(len(steps))):
                with self.subTest(at=at):
                    self.assertEqual(first, -signal.SIGKILL, "it was to be killed there")
                    self.assertEqual((code, same, left), (0, True, []))


if __name__ == "__main__":
    unittest.main()
