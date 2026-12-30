"""Tests for preflight.py's pure parts and its exit-code contract."""
import os
import unittest

import preflight

# Frozen evidence for the calibration-evidence findings; see test_floors.JUDGED_2026_09_24.
JUDGED_2026_09_24 = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "judged_labels.2026-09-24.json")


def c(cid, ok, sev="fail"):
    return {"id": cid, "ok": ok, "severity": sev, "detail": "", "fix": ""}


class TestSummarize(unittest.TestCase):
    def test_all_pass(self):
        self.assertEqual(preflight.summarize([c("a", True), c("b", True)]), (True, 0, 0))

    def test_a_hard_failure_clears_hard_ok(self):
        self.assertEqual(preflight.summarize([c("a", True), c("b", False)]), (False, 1, 0))

    def test_a_warning_does_not_clear_hard_ok(self):
        """Visionary not running is a warning, not a gate — there is simply nothing to yield to."""
        self.assertEqual(preflight.summarize([c("a", True), c("b", False, "warn")]), (True, 0, 1))

    def test_counts_both_kinds(self):
        got = preflight.summarize([c("a", False), c("b", False, "warn"), c("c", False)])
        self.assertEqual(got, (False, 2, 1))

    def test_empty_is_passing(self):
        self.assertEqual(preflight.summarize([]), (True, 0, 0))


_ROWS = []


def rows():
    """This machine's real answer, asked for once: it takes ten seconds and more, and the tests that
    call this only read its rows."""
    if not _ROWS:
        _ROWS.extend(preflight.run_all())
    return [dict(c) for c in _ROWS]


class TestCheckShape(unittest.TestCase):
    def test_every_check_carries_the_full_contract(self):
        """The in-app Setup section and the CLI both read these keys; a missing one shows a blank
        row with no fix string, which is worse than a failure."""
        for chk in rows():
            for key in ("id", "ok", "severity", "detail", "fix"):
                self.assertIn(key, chk, chk.get("id"))
            self.assertIn(chk["severity"], ("fail", "warn"), chk["id"])
            self.assertIsInstance(chk["ok"], bool)

    def test_ids_are_unique(self):
        ids = [chk["id"] for chk in rows()]
        self.assertEqual(len(ids), len(set(ids)), "duplicate check ids collapse rows in the UI")

    def test_every_failable_check_offers_a_fix(self):
        """A failing check with no fix string is a dead end for the user and for an agent."""
        for chk in rows():
            if chk["severity"] == "fail":
                self.assertTrue(chk["fix"], "%s has no fix string" % chk["id"])


class VisionOnLinuxTests(unittest.TestCase):
    def test_no_apple_vision_on_linux_is_not_a_finding_at_all(self):
        """It is a fact about the machine and no command fixes it: as a hard failure it kept the
        Ally's gear red for good (found 2026-12-27). Since the Ally reads subtitles with
        Tesseract it costs nothing there, so it is not listed."""
        import subprocess
        from unittest import mock

        class R(object):
            stdout = ('{"numpy": true, "onnxruntime": true, "cv2": true, "nudenet": true, '
                      '"Vision": "No module named \'Vision\'"}')

        with mock.patch.object(preflight.os.path, "exists", return_value=True), \
                mock.patch.object(subprocess, "run", return_value=R()):
            linux = dict((c["id"], c) for c in preflight.check_worker(platform="linux"))
            mac = dict((c["id"], c) for c in preflight.check_worker(platform="darwin"))
        self.assertNotIn("worker:Vision", linux)
        self.assertEqual(linux["worker:numpy"]["severity"], "fail")     # the rest still gate
        self.assertTrue(linux["worker:numpy"]["ok"])
        # On the Mac a missing Vision is a broken install and stays a hard failure.
        self.assertEqual(mac["worker:Vision"]["severity"], "fail")
        self.assertFalse(mac["worker:Vision"]["ok"])


class SubtitleReaderTests(unittest.TestCase):
    """Live-caught 2026-12-27: the Ally could not read a single subtitle picture and the setup
    check had nothing to say about it."""

    class R(object):
        def __init__(self, stdout, stderr="", returncode=0):
            self.stdout, self.stderr, self.returncode = stdout, stderr, returncode

    def _check(self, result, platform="linux"):
        from unittest import mock
        seen = []

        def run(cmd):
            seen.append(cmd)
            if isinstance(result, Exception):
                raise result
            return result
        with mock.patch.object(preflight.os.path, "exists", return_value=True):
            return preflight.check_subtitle_reader(run=run, platform=platform), seen

    def test_a_reader_that_starts_is_named(self):
        out, seen = self._check(self.R("READER Tesseract 5.5.4\n"))
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["ok"])
        self.assertIn("Tesseract 5.5.4", out[0]["detail"])
        self.assertEqual(seen[0][-1], "--probe")

    def test_no_reader_is_a_warning_that_says_why_and_what_to_do(self):
        out, _ = self._check(self.R("ERR no subtitle reader (tesseract): Tesseract's library is "
                                    "not on this machine: tried libtesseract.so.5\n", returncode=1))
        self.assertFalse(out[0]["ok"])
        self.assertEqual(out[0]["severity"], "warn")
        self.assertIn("not on this machine", out[0]["detail"])
        self.assertIn("tesseract", out[0]["fix"])

    def test_a_worker_that_dies_without_a_word_is_still_a_warning(self):
        import subprocess
        for result in (self.R("", "Traceback (most recent call last):\n  boom\n", 1),
                       subprocess.TimeoutExpired(["x"], 120), OSError("no such file")):
            out, _ = self._check(result)
            self.assertEqual((out[0]["ok"], out[0]["severity"]), (False, "warn"), result)

    def test_a_mac_is_not_asked_twice(self):
        """Its reader is Vision, which check_worker already gates."""
        out, seen = self._check(self.R("READER x\n"), platform="darwin")
        self.assertEqual((out, seen), ([], []))


class RenderNeedsTests(unittest.TestCase):
    def test_the_filters_asked_for_are_the_ones_the_engine_uses(self):
        """The list asked for drawbox and sendcmd and never for drawtext, so the check stayed
        green while no film could be rendered (found 2026-12-27). The picture uses no filter
        now; the sound uses these."""
        import versions
        for gone in ("drawbox", "sendcmd", "drawtext"):
            self.assertNotIn(gone, versions.REQUIRED_FILTERS)
        for need in ("asetnsamples", "volume", "channelsplit", "aselect", "astats", "ametadata",
                     "pan", "select", "cropdetect"):
            self.assertIn(need, versions.REQUIRED_FILTERS)

    def test_every_filter_named_on_a_command_line_is_checked_for(self):
        """Read off the commands themselves, so a new filter cannot be used unchecked."""
        import re
        import muteqc
        import render
        import versions
        cmds = [render.build_audio_command("ffmpeg", "/s.mkv", 0, [(1.0, 2.0)], "/o.eac3",
                                           "24000/1001", full_mutes=[(3.0, 4.0)]),
                render.build_audio_command("ffmpeg", "/s.mkv", 0, [(1.0, 2.0)], "/o.eac3",
                                           "24000/1001", layout="7.1",
                                           channel_mutes={"FC": [(1.0, 2.0)]}, source_channels=8,
                                           full_mutes=[(3.0, 4.0)]),
                muteqc.build_listen_command("ffmpeg", "/o.mkv", [(1.0, 2.0)], [2])]
        used = set()
        for cmd in cmds:
            for flag in ("-af", "-filter_complex"):
                if flag in cmd:
                    used |= set(re.findall(r"(?:^|[,;\]])([a-z][a-z0-9_]*)=",
                                           cmd[cmd.index(flag) + 1]))
        self.assertIn("channelsplit", used)                 # the regex is reading real graphs
        self.assertIn("ametadata", used)
        for f in sorted(used):
            self.assertIn(f, versions.REQUIRED_FILTERS, "%s is used and not checked for" % f)

    def test_the_caption_check_draws_a_real_line_and_only_ever_warns(self):
        rows = preflight.check_captions(font="/nonexistent/font.ttf", run=lambda a, b: (False, "boom"))
        self.assertEqual(rows[0]["id"], "render:captions")
        self.assertEqual(rows[0]["severity"], "warn")
        self.assertFalse(rows[0]["ok"])
        self.assertIn("boom", rows[0]["detail"])
        self.assertTrue(rows[0]["fix"])
        from unittest import mock
        import captions
        with mock.patch.object(captions, "font_path", return_value=None):
            none = preflight.check_captions()
        self.assertIn("no font", none[0]["detail"])
        self.assertEqual(none[0]["severity"], "warn")

    def test_on_this_machine_a_caption_can_be_drawn(self):
        import worker
        if not os.path.exists(worker.WORKER_PY):
            self.skipTest("no worker venv here")
        rows = preflight.check_captions()
        self.assertTrue(rows[0]["ok"], rows[0]["detail"])


class ProbeTests(unittest.TestCase):
    def test_an_import_probe_never_starts_the_librarys_telemetry(self):
        env = preflight.probe_env({"PATH": "/usr/bin", "ORT_DISABLE_TELEMETRY": "0"})
        self.assertEqual(env, {"PATH": "/usr/bin", "ORT_DISABLE_TELEMETRY": "1"})
        self.assertEqual(preflight.probe_env()["ORT_DISABLE_TELEMETRY"], "1")
        self.assertNotIn("ORT_DISABLE_TELEMETRY", os.environ, "and this process is not touched")

    def test_the_workers_probe_is_run_with_it(self):
        from unittest import mock
        seen = {}

        def fake(cmd, **k):
            seen.update(k)
            return mock.Mock(stdout="{}", returncode=0)
        with mock.patch.object(preflight.os.path, "exists", return_value=True), \
                mock.patch.object(preflight.subprocess, "run", side_effect=fake):
            preflight.check_worker()
        self.assertEqual(seen["env"]["ORT_DISABLE_TELEMETRY"], "1")


class FillModelTests(unittest.TestCase):
    """The model that takes the voices out for a fill is out of git too. Without it a muted
    word has plain room tone and no better: a warning, and only while the fill is on."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_machine_without_the_model_is_warned_and_told_how_to_fetch_it(self):
        row = preflight.check_sound_fill(on=True, model_dir=os.path.join(self.tmp, "absent"))[0]
        self.assertEqual((row["id"], row["ok"], row["severity"]), ("render:sound_fill", False, "warn"))
        self.assertIn("room tone", row["detail"])
        self.assertIn("fetch_separator.py", row["fix"])
        self.assertEqual(preflight.summarize([row]), (True, 0, 1), "a warning, never a failed setup")

    def test_a_machine_with_the_model_names_it(self):
        import test_describe
        d = test_describe.model_folder(os.path.join(self.tmp, "m"))
        row = preflight.check_sound_fill(on=True, model_dir=d, worker_ok=lambda: (True, ""))[0]
        self.assertTrue(row["ok"])
        self.assertIn("Test-VL-1B@abcdef012345", row["detail"])

    def test_a_model_the_worker_cannot_run_is_warned_of(self):
        import test_describe
        d = test_describe.model_folder(os.path.join(self.tmp, "m"))
        row = preflight.check_sound_fill(on=True, model_dir=d,
                                         worker_ok=lambda: (False, "No module named 'demucs'"))[0]
        self.assertFalse(row["ok"])
        self.assertIn("demucs", row["detail"])
        self.assertIn("requirements.txt", row["fix"])

    def test_a_machine_with_no_splitter_is_warned_that_violent_scenes_keep_their_sound(self):
        import soundfill
        import test_describe
        from unittest import mock
        d = test_describe.model_folder(os.path.join(self.tmp, "m"))
        with mock.patch.object(soundfill, "listener_ready", return_value=("/ced.onnx", "")), \
                mock.patch.object(soundfill, "softener_ready",
                                  return_value=(False, "the film-sound splitter is not on this machine")):
            row = preflight.check_sound_fill(on=True, model_dir=d, worker_ok=lambda: (True, ""))[1]
        self.assertEqual((row["id"], row["ok"], row["severity"]), ("render:violent_sound", False, "warn"))
        self.assertIn("splitter", row["detail"])
        self.assertIn("fetch_splitter.py", row["fix"])

    def test_switched_off_a_missing_model_is_nothing_to_report(self):
        row = preflight.check_sound_fill(on=False, model_dir=os.path.join(self.tmp, "absent"))[0]
        self.assertTrue(row["ok"])
        self.assertIn("switched off", row["detail"])

    def test_setup_asks(self):
        import inspect
        self.assertIn("check_sound_fill()", inspect.getsource(preflight.run_all))


class VoiceModelTests(unittest.TestCase):
    """The generated voices' model is out of git as well, and a film made without it has no voice in
    it at all: nothing fails, so Setup has to say so."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_machine_with_only_the_manifest_is_warned_and_told_how_to_fetch_the_rest(self):
        import test_describe
        d = test_describe.model_folder(os.path.join(self.tmp, "m"))
        for name in os.listdir(d):
            if name != "MODEL.json":
                os.remove(os.path.join(d, name))
        for folder in (d, os.path.join(self.tmp, "absent")):
            row = preflight.check_voices(model_dir=folder)[0]
            self.assertEqual((row["id"], row["ok"], row["severity"]), ("render:voices", False, "warn"))
            self.assertIn("no line and no muted word is said again", row["detail"])
            self.assertIn("fetch_voice.py", row["fix"])
            self.assertEqual(preflight.summarize([row]), (True, 0, 1), "a warning, never a failed setup")

    def test_a_machine_with_the_model_names_it(self):
        import test_describe
        row = preflight.check_voices(model_dir=test_describe.model_folder(os.path.join(self.tmp, "m")))[0]
        self.assertTrue(row["ok"])
        self.assertIn("Test-VL-1B@abcdef012345", row["detail"])

    def test_setup_asks(self):
        from unittest import mock
        with mock.patch.object(preflight, "check_voices", return_value=[{"id": "render:voices"}]) as asked, \
                mock.patch.multiple(preflight, **{n: mock.DEFAULT for n in dir(preflight)
                                                  if n.startswith("check_") and n != "check_voices"}) as rest:
            for m in rest.values():
                m.return_value = []
            self.assertEqual(preflight.run_all(), [{"id": "render:voices"}])
        asked.assert_called_once_with()


class SummaryModelTests(unittest.TestCase):
    """The AI summaries' model is out of git, so Setup says when a machine does not have it:
    as a warning, and only while the summaries are switched on."""

    def setUp(self):
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_machine_without_the_model_is_warned_and_told_how_to_fetch_it(self):
        row = preflight.check_summaries(on=True, model_dir=os.path.join(self.tmp, "absent"))[0]
        self.assertEqual((row["id"], row["ok"], row["severity"]), ("render:summaries", False, "warn"))
        self.assertIn("reason alone", row["detail"])
        self.assertIn("fetch_describer.py", row["fix"])
        self.assertEqual(preflight.summarize([row]), (True, 0, 1), "a warning, never a failed setup")

    def test_a_machine_with_the_model_names_it(self):
        import test_describe
        d = test_describe.model_folder(os.path.join(self.tmp, "m"))
        row = preflight.check_summaries(on=True, model_dir=d)[0]
        self.assertTrue(row["ok"])
        self.assertIn("Test-VL-1B@abcdef012345", row["detail"])

    def test_switched_off_a_missing_model_is_nothing_to_report(self):
        row = preflight.check_summaries(on=False, model_dir=os.path.join(self.tmp, "absent"))[0]
        self.assertTrue(row["ok"])
        self.assertIn("switched off", row["detail"])


class DiskRoomTests(unittest.TestCase):
    """The setup check says how much room there is; it does not hold the disk to a number.

    Live-caught 2026-12-27 on the Ally, the backend: 101 GB free, and the check failed HARD on
    "need 120", a floor taken from one MacBook. Room is asked per film, four times its own size
    (diskroom.py), so a 25 GB film runs there. The app's Setup group read "broken" for a machine
    that works, and the suite failed on the one machine films are made on."""

    def check(self, free):
        from unittest import mock
        with mock.patch.object(preflight.diskroom, "free_gb", return_value=free):
            got = preflight.check_disk()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["id"], "disk:scratch")
        return got[0]

    def test_a_readable_disk_is_never_a_failure_and_says_what_fits(self):
        for free, fits in ((101.4, 30), (742.0, 244), (15.9, 1)):
            got = self.check(free)
            self.assertTrue(got["ok"], free)
            self.assertIn("%d GB free" % int(free), got["detail"])
            self.assertIn("up to %d GB" % fits, got["detail"])
        self.assertNotIn("120", self.check(101.4)["detail"])

    def test_no_room_for_any_film_is_a_warning_never_a_hard_failure(self):
        self.assertIn("up to 0 GB", self.check(12.0)["detail"])
        got = self.check(2.0)
        self.assertFalse(got["ok"])
        self.assertEqual(got["severity"], "warn")
        self.assertIn("2 GB free", got["detail"])
        self.assertEqual(preflight.summarize([got]), (True, 0, 1))

    def test_a_disk_that_cannot_be_read_is_a_warning(self):
        got = self.check(None)
        self.assertFalse(got["ok"])
        self.assertEqual(got["severity"], "warn")
        self.assertIn("could not be read", got["detail"])


class TestExitCodes(unittest.TestCase):
    def test_contract(self):
        """0 all pass, 1 hard failure, 2 warnings only — same as Visionary's, so the same scripts
        and the same agent loop work against both. Output is captured: a test that prints its
        subject's stdout into the suite's makes a green run unreadable."""
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = preflight.main(["--json"])
        # No HARD failure on the machine running the suite. Warnings only (2) is a machine that
        # works with something worth knowing about it, which is the Ally's honest state: it has
        # no Apple Vision and never will.
        self.assertIn(rc, (0, 2))
        self.assertIn("hard_ok", buf.getvalue())


if __name__ == "__main__":
    unittest.main()


class PolicySubstanceTests(unittest.TestCase):
    """Preflight asking about SUBSTANCE, not wiring.

    On 2026-09-24 the lexicon's slur category was declared in CATEGORIES, mapped to severity 1 at
    every tier — the strictest rule in the profile table — and contained no entries. Nothing failed,
    because nothing was wrong with the wiring. A preflight that only asks whether files and binaries
    exist cannot see that."""

    def _with_lexicon(self, entries):
        import json
        import os
        import shutil
        import tempfile
        import preflight as pf
        d = tempfile.mkdtemp()
        p = os.path.join(d, "lexicon.json")
        with open(p, "w") as fh:
            json.dump({"entries": [list(e) for e in entries]}, fh)
        real = os.path.expanduser
        pf.os.path.expanduser = lambda x: p if x.endswith("lexicon.json") else real(x)
        try:
            return {c["id"]: c for c in pf.check_policy()}
        finally:
            pf.os.path.expanduser = real
            shutil.rmtree(d, ignore_errors=True)

    def test_an_empty_slur_category_FAILS_the_preflight(self):
        import lexicon
        rows = self._with_lexicon([e for e in lexicon.DEFAULT_ENTRIES if e[1] != "slur"])
        self.assertFalse(rows["lexicon:slur"]["ok"])
        self.assertEqual(rows["lexicon:slur"]["severity"], "fail")

    def test_a_populated_lexicon_passes(self):
        import lexicon
        rows = self._with_lexicon(lexicon.DEFAULT_ENTRIES)
        for cat in ("slur", "profanity", "deity", "sexual", "crude"):
            self.assertTrue(rows["lexicon:" + cat]["ok"], cat)

    def test_the_count_comes_from_the_INDEX_not_from_the_defaults(self):
        """The first version of this check fell back to DEFAULT_ENTRIES when an attribute was
        missing, so it reported 24 entries for a lexicon containing none — a check that could not
        fail, which is the exact failure it was written to catch."""
        import lexicon
        rows = self._with_lexicon([e for e in lexicon.DEFAULT_ENTRIES if e[1] != "slur"])
        self.assertEqual(rows["lexicon:slur"]["detail"], "0 entries")

    def test_categories_counts_base_words_not_surface_forms(self):
        """"fuck" carries eleven variants; counting those would make one entry look like a
        populated category."""
        import lexicon
        lx = lexicon.Lexicon([("fuck", "profanity", 4, ["fucks", "fucked", "fucking", "fuckin"])])
        self.assertEqual(lx.categories(), {"profanity": 1})

    def test_a_category_that_failed_to_load_reports_empty_rather_than_optimistic(self):
        """Counted off the built index, which is what `match` actually consults."""
        import lexicon
        lx = lexicon.Lexicon([("x", "not_a_category", 3, [])])
        self.assertEqual(lx.categories(), {})


class LexiconSourceTests(unittest.TestCase):
    def test_an_unreadable_lexicon_warns_instead_of_passing_silently(self):
        """lexicon.load falls back to the built-in defaults when a file exists and cannot be
        parsed, so Adam's own edits are ignored while the app reports a filtered film — the same
        silent-fallback shape as an unreadable calibration."""
        import os
        import shutil
        import tempfile
        import preflight as pf
        d = tempfile.mkdtemp()
        p = os.path.join(d, "lexicon.json")
        with open(p, "w") as fh:
            fh.write("{ not json")
        real = os.path.expanduser
        pf.os.path.expanduser = lambda x: p if x.endswith("lexicon.json") else real(x)
        try:
            rows = {c["id"]: c for c in pf.check_policy()}
        finally:
            pf.os.path.expanduser = real
            shutil.rmtree(d, ignore_errors=True)
        self.assertFalse(rows["lexicon:source"]["ok"])
        self.assertTrue(rows["lexicon:source"]["fix"])

    def test_the_built_in_defaults_are_not_reported_as_a_problem(self):
        """Running without a lexicon file is the normal case, not a fault."""
        import preflight as pf
        rows = {c["id"]: c for c in pf.check_policy()}
        self.assertTrue(rows["lexicon:source"]["ok"])


class CalibrationEvidenceTests(unittest.TestCase):
    """The arm gate asking whether the calibration is still TRUE, not whether it parses.

    check_policy already asks the parsing question. This asks the one nothing asked: the judged store
    grows every time somebody judges a sheet, a calibration is a file that outlives the evidence it
    came from, and FEMALE_BREAST_EXPOSED has been masking at 0.60 with precision 0.73 while every
    check in this file reported green.

    EVERY DURABLE PATH IS INJECTED. `state_dir` and `store_path` are arguments precisely so these
    tests cannot read or write ~/.discretion; Visionary polluted its live state dir five times."""

    LIVE = {
        "FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60},
        "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.35},
        "FEMALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None},
        "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None},
        "ANUS_EXPOSED": {"verdict": "unmeasured", "floor": None},
    }

    def setUp(self):
        import shutil
        import tempfile
        import calibration
        self.calibration = calibration
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def rows(self, labels=None, mode="budget", store_path=None, raw=None):
        """The check's output keyed by id, over a calibration written into a temp state dir."""
        path = self.calibration.calibration_path(self.d)
        if raw is not None:
            with open(path, "w") as fh:
                fh.write(raw)
        elif labels is not None:
            self.calibration.save({"schema": self.calibration.SCHEMA_VERSION, "source": "test",
                                   "judged_total": 363, "mode": mode, "labels": labels}, path)
        elif os.path.exists(path):
            os.remove(path)
        # The FROZEN 2026-09-24 store unless a test names another: these assertions are findings
        # measured on that evidence, and the live store grows with every judging session.
        return {c["id"]: c for c in preflight.check_calibration_evidence(
            state_dir=self.d, store_path=store_path or JUDGED_2026_09_24)}

    def test_it_looks_where_the_scan_does(self):
        """It looked in the folder of the engine's old name, and said there was none for ever."""
        from unittest import mock
        with mock.patch.object(self.calibration, "calibration_path", return_value="/nowhere") as path:
            preflight.check_calibration_evidence()
        path.assert_called_once_with(os.path.expanduser("~/.expurgate"))

    def test_no_calibration_is_not_a_problem(self):
        """An uncalibrated machine runs the built-in floors, which is a supported state and carries no
        verdicts to contradict. A gate that failed here would fail on a fresh install."""
        rows = self.rows()
        self.assertEqual(list(rows), ["calibration:evidence"])
        self.assertTrue(rows["calibration:evidence"]["ok"])
        self.assertEqual(rows["calibration:evidence"]["severity"], "warn")

    def test_an_unreadable_calibration_is_left_to_check_policy(self):
        """check_policy already reports it, with the same fix. Saying it twice makes one problem look
        like two, and the reader fixes one and re-runs."""
        rows = self.rows(raw="{ not json")
        self.assertTrue(rows["calibration:evidence"]["ok"])
        self.assertIn("does not load", rows["calibration:evidence"]["detail"])

    def test_an_unreadable_store_is_reported_as_checked_against_nothing(self):
        """Not as a pass. verify.load_labels reads an absent and a corrupt store alike as empty, and a
        row that said "verdicts still follow" here would be claiming a result it never computed."""
        rows = self.rows(self.LIVE, store_path=os.path.join(self.d, "not-a-store.json"))
        self.assertEqual(list(rows), ["calibration:evidence"])
        self.assertIn("checked against nothing", rows["calibration:evidence"]["detail"])
        self.assertTrue(rows["calibration:evidence"]["fix"])

    def test_the_live_calibration_warns_and_does_not_hold_the_gate(self):
        """MEASURED against engine/judged_labels.json. The live file's one contradiction is a mask
        verdict whose precision has drifted to 0.73 — wrong, Adam's to see, and recoverable in review,
        because the label still raises a card. Failing the arm gate over it would stop a scan to
        prevent a fault the scan's own review step already catches, and a check that goes red on a
        correct-enough file is uninstalled within a week."""
        rows = self.rows(self.LIVE)
        self.assertTrue(rows["calibration:evidence"]["ok"])
        drift = rows["calibration:evidence:drift"]
        self.assertFalse(drift["ok"])
        self.assertEqual(drift["severity"], "warn")
        self.assertIn("precision 0.73", drift["detail"])
        self.assertTrue(preflight.summarize(list(rows.values()))[0], "must not hold the arm gate")

    def test_and_it_still_names_the_recall_the_posture_is_conceding(self):
        """Budget-first permits losing a tenth of the judged true detections, so the two floors running
        above six of them are not failures. They are also not nothing: six regions will not become
        cards. "The posture allows it" is a reason it is not a gate, never a reason to leave it
        unsaid — this check exists because a silent concession looks exactly like no concession."""
        detail = self.rows(self.LIVE)["calibration:evidence"]["detail"]
        self.assertIn("BUTTOCKS_EXPOSED, FEMALE_BREAST_EXPOSED", detail)
        self.assertIn("budget posture concedes", detail)

    def test_the_passing_row_never_claims_more_than_it_checked(self):
        """Live-caught while writing this: the row read "5 verdict(s) still follow from 363 judged
        detection(s)" directly above a row reporting that one of them does not. The two rows answer
        different questions and the wording has to say which — this one answers "can it miss"."""
        detail = self.rows(self.LIVE)["calibration:evidence"]["detail"]
        self.assertIn("no verdict here can cause a miss", detail)
        self.assertNotIn("still follow", detail)

    def test_an_off_label_with_judged_true_detections_HOLDS_the_arm_gate(self):
        """THE ONE HARD FAILURE, and the reason the split is by what review can recover rather than by
        kind. An off label produces no moment, so there is no card for Adam to correct and the scan
        about to be spent on a 33 GB film will not look — while the evidence that it should is checked
        into the repo. That is exactly what an arm gate is for."""
        rows = self.rows(dict(self.LIVE, FEMALE_BREAST_EXPOSED={"verdict": "off", "floor": None}))
        hard = rows["calibration:evidence"]
        self.assertFalse(hard["ok"])
        self.assertEqual(hard["severity"], "fail")
        self.assertIn("FEMALE_BREAST_EXPOSED is OFF", hard["detail"])
        self.assertFalse(preflight.summarize(list(rows.values()))[0])

    def test_a_floor_above_a_judged_true_detection_fails_only_where_the_posture_promised_not_to(self):
        """The SAME verdicts, the same store, two postures. Budget-first concedes up to a tenth and
        these floors lose a fifteenth, so it warns; recall-first promises every one, so the identical
        file is a hard failure. A miss is a miss either way — what changes is whether the file already
        admitted it, and a gate that ignored the recorded posture would flag every budget-first
        calibration ever written."""
        self.assertTrue(self.rows(self.LIVE, mode="budget")["calibration:evidence"]["ok"])
        hard = self.rows(self.LIVE, mode="recall")["calibration:evidence"]
        self.assertFalse(hard["ok"])
        self.assertEqual(hard["severity"], "fail")
        self.assertIn("1.00 this posture promises", hard["detail"])
        self.assertIn("--mode recall", hard["fix"])

    def test_a_mask_on_a_label_with_no_true_positive_at_all_warns_rather_than_gates(self):
        """MALE_GENITALIA_EXPOSED: 0 true out of 32 judged across 8 titles. A mask verdict on it places
        a box unasked on nothing, every time — and it is still only a wrong box, which the review step
        recovers. Loud, not blocking. This is the case the precision test cannot reach, because
        judged_support refuses a label with no true side."""
        rows = self.rows(dict(self.LIVE, MALE_GENITALIA_EXPOSED={"verdict": "mask", "floor": 0.36}))
        self.assertIn("no measured true positive", rows["calibration:evidence:drift"]["detail"])
        self.assertTrue(preflight.summarize(list(rows.values()))[0])

    def test_a_calibration_re_derived_from_todays_store_produces_no_bad_row(self):
        """The check has to be satisfiable, or it is noise. Solve the repo's own store under
        recall-first, write that, and every row comes back ok — no drift row at all."""
        import json
        import floors
        with open(JUDGED_2026_09_24) as fh:
            by, titles, _n = floors.judged_store_rows(json.load(fh))
        sol = floors.solve_judged(by, titles, mode="recall")
        rows = self.rows({lb: {"verdict": v["verdict"], "floor": v["floor"]}
                          for lb, v in sol.items()}, mode="recall")
        self.assertEqual([r["id"] for r in rows.values() if not r["ok"]], [])
        self.assertEqual(preflight.summarize(list(rows.values())), (True, 0, 0))

    def test_the_store_path_is_really_injected(self):
        """A check whose evidence path is hard-coded cannot be tested against anything but the repo's
        own store, and would read ~/.discretion on the machine running the suite."""
        import json
        p = os.path.join(self.d, "store.json")
        with open(p, "w") as fh:
            json.dump({"d1": {"label": "FEMALE_BREAST_EXPOSED", "score": 0.9, "true": True,
                              "set": "one film"}}, fh)
        rows = self.rows(dict(self.LIVE, FEMALE_BREAST_EXPOSED={"verdict": "off", "floor": None}),
                         store_path=p)
        self.assertIn("1 judged TRUE", rows["calibration:evidence"]["detail"])

    def test_every_row_carries_the_contract_and_a_fix_when_it_fails_hard(self):
        """Same contract as every other check — the in-app Setup section and the CLI both read these
        keys, and a hard failure with no fix string is a dead end for a person and for an agent."""
        seen = []
        for labels, mode in ((None, "budget"), (self.LIVE, "budget"), (self.LIVE, "recall"),
                             (dict(self.LIVE, FEMALE_BREAST_EXPOSED={"verdict": "off"}), "budget")):
            rows = self.rows(labels, mode=mode)
            self.assertEqual(len(rows), len(set(rows)))
            for c in rows.values():
                seen.append(c["severity"])
                for key in ("id", "ok", "severity", "detail", "fix"):
                    self.assertIn(key, c)
                self.assertIn(c["severity"], ("fail", "warn"))
                self.assertIsInstance(c["ok"], bool)
                self.assertTrue(c["detail"])
                if c["severity"] == "fail":
                    self.assertTrue(c["fix"], c["id"])
        self.assertIn("fail", seen)

    def test_it_is_wired_into_the_arm_gate(self):
        """A check nothing calls is a comment. run_all is what preflight.main and the app's Setup
        section both read."""
        self.assertIn("calibration:evidence", [c["id"] for c in rows()])
