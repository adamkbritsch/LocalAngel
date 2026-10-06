"""The final check's frames. Each test names the wrong picture or the wrong number it prevents."""

import os
import shutil
import tempfile
import unittest

import finalcheck as fc


class CommandTests(unittest.TestCase):
    def test_keeps_every_other_frame_at_native_size(self):
        cmd = fc.build_dense_command("ffmpeg", "in.mkv", "out/%d.jpg", hdr=False)
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("select='not(mod(n,2))'", graph)
        self.assertNotIn("scale", graph, "a scale would throw away the resolution the check is for")

    def test_hdr_is_tonemapped_like_the_scan_and_sdr_is_not(self):
        hdr = fc.build_dense_command("ffmpeg", "in.mkv", "o/%d.jpg", hdr=True)
        sdr = fc.build_dense_command("ffmpeg", "in.mkv", "o/%d.jpg", hdr=False)
        self.assertIn("tonemap=tonemap=hable", hdr[hdr.index("-filter_complex") + 1])
        self.assertNotIn("tonemap", sdr[sdr.index("-filter_complex") + 1])

    def test_the_download_format_follows_the_bit_depth(self):
        ten = fc.build_dense_command("ffmpeg", "i", "o", False, pix_fmt="yuv420p10le")
        eight = fc.build_dense_command("ffmpeg", "i", "o", False, pix_fmt="yuv420p")
        self.assertIn("format=p010le", ten[ten.index("-filter_complex") + 1])
        self.assertIn("format=nv12", eight[eight.index("-filter_complex") + 1])

    def test_numbered_by_ordinal_from_zero_not_by_pts(self):
        cmd = fc.build_dense_command("ffmpeg", "i", "o/%d.jpg", False)
        self.assertNotIn("-frame_pts", cmd, "MKV pts are milliseconds, not frames")
        self.assertEqual(cmd[cmd.index("-start_number") + 1], "0")
        self.assertEqual(cmd[cmd.index("-fps_mode") + 1], "passthrough")

    def test_software_decode_has_no_hwdownload(self):
        cmd = fc.build_dense_command("ffmpeg", "i", "o", False, hwaccel=False)
        self.assertNotIn("hwdownload", cmd[cmd.index("-filter_complex") + 1])
        self.assertNotIn("-hwaccel", cmd)


class CountTests(unittest.TestCase):
    def test_expected_count_includes_frame_zero(self):
        self.assertEqual(fc.expected_count(87332, 2), 43666)
        self.assertEqual(fc.expected_count(70009, 2), 35005)
        self.assertEqual(fc.expected_count(0, 2), 0)

    def test_one_frame_of_slack_and_no_more(self):
        self.assertTrue(fc.count_ok(43665, 43666))
        self.assertFalse(fc.count_ok(43600, 43666))
        self.assertFalse(fc.count_ok(0, 0))


class NamingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)

    def test_ordinals_become_source_frames(self):
        for k in (0, 1, 2, 10):
            open(os.path.join(self.tmp, "%d.jpg" % k), "w").close()
        self.assertEqual(fc.name_by_source(self.tmp, self.out, 2), 4)
        self.assertEqual(sorted(os.listdir(self.out)), ["0.jpg", "2.jpg", "20.jpg", "4.jpg"])

    def test_a_gap_stays_a_gap_instead_of_shifting_later_frames(self):
        for k in (0, 2):
            open(os.path.join(self.tmp, "%d.jpg" % k), "w").close()
        fc.name_by_source(self.tmp, self.out, 2)
        self.assertEqual(sorted(os.listdir(self.out)), ["0.jpg", "4.jpg"])

    def test_stray_files_are_left_alone(self):
        open(os.path.join(self.tmp, "notes.txt"), "w").close()
        self.assertEqual(fc.name_by_source(self.tmp, self.out, 2), 0)

    def test_complete_only_with_a_manifest(self):
        self.assertFalse(fc.is_complete(self.out))
        with open(os.path.join(self.out, fc.MANIFEST), "w") as f:
            f.write('{"frames": 3}')
        self.assertTrue(fc.is_complete(self.out))


def _store(n=90, chunk=30):
    return fc.new_store("fp", "x.mkv", "/scan", list(range(0, n * 2, 2)), step=2, chunk_frames=chunk)


class StoreTests(unittest.TestCase):
    def test_kept_frames_are_cut_into_chunks_none_reviewed(self):
        s = _store(70)
        self.assertEqual([len(c["frames"]) for c in s["chunks"]], [30, 30, 10])
        self.assertEqual(s["chunks"][1]["frames"][0], 60)
        self.assertFalse(fc.progress(s)["complete"])

    def test_a_partial_look_is_not_a_review(self):
        s = _store()
        ok, why = fc.record(s, "c00000", "human", [], seen=29)
        self.assertFalse(ok)
        self.assertIn("partial", why)
        self.assertEqual(s["chunks"][0]["reviews"], [])

    def test_findings_must_name_this_chunks_frames_and_a_known_label(self):
        s = _store()
        self.assertFalse(fc.record(s, "c00000", "claude",
                                   [{"frame": 60, "label": "gore"}], seen=30)[0])
        self.assertFalse(fc.record(s, "c00000", "claude",
                                   [{"frame": 2, "label": "FACE_FEMALE"}], seen=30)[0])
        self.assertFalse(fc.record(s, "c00000", "robot", [], seen=30)[0])
        self.assertTrue(fc.record(s, "c00000", "claude",
                                  [{"frame": 2, "label": "gore", "note": "x"}], seen=30)[0])

    def test_progress_counts_chunks_by_who_checked_them(self):
        s = _store()
        fc.record(s, "c00000", "human", [], seen=30)
        fc.record(s, "c00001", "claude", [], seen=30)
        fc.record(s, "c00001", "human", [], seen=30)
        p = fc.progress(s)
        self.assertEqual((p["checked"], p["unchecked"]), (2, 1))
        self.assertEqual(p["by_judge"], {"human": 2, "claude": 1})
        fc.record(s, "c00002", "claude", [], seen=30)
        self.assertTrue(fc.progress(s)["complete"])

    def test_next_unchecked_starts_after_the_current_chunk_and_wraps(self):
        s = _store()
        fc.record(s, "c00001", "human", [], seen=30)
        self.assertEqual(fc.next_unchecked(s)["id"], "c00000")
        self.assertEqual(fc.next_unchecked(s, after="c00000")["id"], "c00002")
        self.assertEqual(fc.next_unchecked(s, after="c00002")["id"], "c00000")

    def test_checked_spans_merge_adjacent_chunks(self):
        s = _store()
        fc.record(s, "c00000", "human", [], seen=30)
        fc.record(s, "c00001", "human", [], seen=30)
        self.assertEqual(fc.checked_spans(s), [(0, 120)])

    def test_minor_flagged_frames_and_rejected_findings_never_become_truth(self):
        s = _store()
        fc.record(s, "c00000", "claude", [{"frame": 4, "label": "BUTTOCKS_EXPOSED"},
                                          {"frame": 6, "label": "gore"}], minor=[4], seen=30)
        fc.set_verdict(s, "6|gore", "absent", "claude")
        self.assertEqual(fc.findings_of(s), [])


class ReconcileTests(unittest.TestCase):
    def _truth(self):
        import truth as tm
        t = tm.new_truth("fp", "x.mkv", "24/1", 1000)
        t["regions"] = [tm.new_region("c0001", "nudity", 0, 24, "BUTTOCKS_EXPOSED", provenance="claude"),
                        tm.new_region("c0002", "violence", 100, 112, "gore", provenance="claude"),
                        tm.new_region("c0003", "violence", 900, 912, "gore", provenance="claude")]
        return t

    def test_new_findings_and_unconfirmed_first_pass_regions_are_both_reported(self):
        s = _store()        # frames 0..178, chunks to 180
        fc.record(s, "c00000", "claude", [{"frame": 10, "label": "BUTTOCKS_EXPOSED"},
                                          {"frame": 40, "label": "FEMALE_BREAST_EXPOSED"}], seen=30)
        fc.record(s, "c00001", "claude", [], seen=30)
        d = fc.disagreements(s, self._truth())
        self.assertEqual([(x["frame"], x["label"]) for x in d["new"]], [(40, "FEMALE_BREAST_EXPOSED")])
        self.assertEqual([x["region"] for x in d["unconfirmed"]], ["c0002"],
                         "c0003 lies outside every checked span and is not the check's business")

    def test_a_settled_item_is_not_asked_again(self):
        s = _store()
        fc.record(s, "c00000", "claude", [{"frame": 40, "label": "FEMALE_BREAST_EXPOSED"}], seen=30)
        fc.set_verdict(s, "40|FEMALE_BREAST_EXPOSED", "present", "claude")
        self.assertEqual(fc.disagreements(s, self._truth())["new"], [])

    def test_truth_gets_final_regions_by_judge_and_loses_rejected_first_pass_regions(self):
        s = _store()
        fc.record(s, "c00000", "human", [{"frame": 40, "label": "FEMALE_BREAST_EXPOSED"}], seen=30)
        fc.record(s, "c00001", "claude", [{"frame": 70, "label": "gore"},
                                          {"frame": 72, "label": "gore"}], seen=30)
        fc.set_verdict(s, "region:c0002", "absent", "claude")
        t = self._truth()
        rep = fc.to_truth(s, t)
        ids = {r["id"]: r for r in t["regions"]}
        self.assertNotIn("c0002", ids)
        self.assertIn("c0001", ids)
        prov = sorted((r["label"], r["provenance"]) for r in t["regions"] if r["id"].startswith("f"))
        self.assertEqual(prov, [("FEMALE_BREAST_EXPOSED", "hand"), ("gore", "claude")])
        gore = [r for r in t["regions"] if r["id"].startswith("f") and r["label"] == "gore"][0]
        self.assertEqual((gore["start_frame"], gore["end_frame"]), (70, 74))
        self.assertEqual(rep["removed_first_pass"], 1)
        self.assertEqual(t["examined"], [[0, 120]])

    def test_running_it_twice_replaces_rather_than_stacks(self):
        s = _store()
        fc.record(s, "c00000", "claude", [{"frame": 40, "label": "FEMALE_BREAST_EXPOSED"}], seen=30)
        t = self._truth()
        fc.to_truth(s, t)
        fc.to_truth(s, t)
        self.assertEqual(sum(1 for r in t["regions"] if r["id"].startswith("f")), 1)

    def test_the_store_round_trips_atomically(self):
        d = tempfile.mkdtemp()
        try:
            p = fc.store_path("fp", d)
            fc.save_store(_store(), p)
            s, why = fc.load_store(p)
            self.assertEqual(len(s["chunks"]), 3)
            self.assertFalse(os.path.exists(p + ".part"))
        finally:
            shutil.rmtree(d)


class SharedAccessTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = fc.store_path("fp", self.d)
        fc.save_store(_store(), self.p)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_a_locked_edit_is_saved(self):
        with fc.locked(self.p) as (s, save):
            fc.record(s, "c00000", "human", [], seen=30)
            save()
        s, _ = fc.load_store(self.p)
        self.assertEqual(fc.progress(s)["checked"], 1)

    def test_the_view_points_at_native_frames_and_says_who_reviewed(self):
        s, _ = fc.load_store(self.p)
        fc.record(s, "c00001", "claude", [], seen=30)
        v = fc.chunk_view(s, s["chunks"][1])
        self.assertEqual(v["index"], 1)
        self.assertEqual(v["frames"][0], {"frame": 60, "path": "/scan/final/60.jpg"})
        self.assertEqual(v["reviewed_by"], ["claude"])

    def test_summary_is_none_for_a_title_without_a_final_check(self):
        self.assertIsNone(fc.summary("nope", self.d))
        self.assertEqual(fc.summary("fp", self.d)["chunks"], 3)


class ImportAITests(unittest.TestCase):
    """The AI path end to end: a workflow's chunk results recorded through the command line."""

    def setUp(self):
        import json as _json
        self.d = tempfile.mkdtemp()
        self.scan = os.path.join(self.d, "scan")
        os.makedirs(os.path.join(self.scan, "final"))
        for f in range(0, 120, 2):
            open(os.path.join(self.scan, "final", "%d.jpg" % f), "w").close()
        with open(os.path.join(self.scan, "final", fc.MANIFEST), "w") as fh:
            _json.dump({"fingerprint": "fp", "source_name": "x.mkv", "step": 2, "frames": 60}, fh)
        self.state = os.path.join(self.d, "state")
        frames0 = list(range(0, 60, 2))
        frames1 = list(range(60, 120, 2))
        self.results = os.path.join(self.d, "wf.json")
        with open(self.results, "w") as fh:
            _json.dump({"result": [
                {"frames": frames0, "images_read": 60, "minor_concern_frames": [],
                 "findings": [{"frame": 10, "side": "L", "label": "gore", "note": "blood"}]},
                {"frames": frames1, "images_read": 40, "minor_concern_frames": [], "findings": []},
                None]}, fh)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_complete_chunks_are_recorded_and_a_short_read_is_refused(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fc.main(["--state-dir", self.state, "import-ai", self.scan, self.results])
        self.assertEqual(rc, 1, "one chunk was read short and one result was missing")
        s, _ = fc.load_store(fc.store_path("fp", self.state))
        self.assertEqual([bool(c["reviews"]) for c in s["chunks"]], [True, False])
        self.assertEqual(fc.findings_of(s), [(10, "gore", "blood", "claude")])


if __name__ == "__main__":
    unittest.main()
