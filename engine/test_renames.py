"""Following Magnet's rename record (renames.py), ported from Visionary 2026-12-27."""
import ftplib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import renames
import transfer
import worklist

# The line that started this, as Automatic wrote it (line 78 of the record).
DRIVE_OLD = ("/MediaVolume3/Movies/Drive (2011)/Drive (2011) {edition-Theatrical} "
             "[2160p UHD BluRay HEVC 10bit TrueHD 7.1 Atmos].mkv")
DRIVE_NEW = ("/MediaVolume3/Movies/Drive (2011)/Drive (2011) {edition-Theatrical} "
             "[2160p UHD BluRay HDR10 DV HEVC 10bit TrueHD 7.1 Atmos].mkv")


def line(old, new, kind="file", by="rename", at="2026-12-24T05:50:56Z"):
    return json.dumps({"at": at, "old": "/queue" + old, "new": "/queue" + new,
                       "by": by, "kind": kind})


def record(*lines):
    return ("\n".join(lines) + "\n").encode("utf-8")


class ReadsTheLines(unittest.TestCase):
    def test_a_line_names_ftp_paths(self):
        m = renames.parse(line(DRIVE_OLD, DRIVE_NEW))
        self.assertEqual((m.old, m.new, m.kind, m.by), (DRIVE_OLD, DRIVE_NEW, "file", "rename"))
        self.assertEqual(m.at, "2026-12-24T05:50:56Z")

    def test_a_move_to_another_volume_is_followed_too(self):
        m = renames.parse(line("/Media/Movies/A (2000)", "/MediaVolume2/Movies/A (2000)",
                               kind="folder", by="organizer"))
        self.assertEqual(m.new, "/MediaVolume2/Movies/A (2000)")

    def test_a_line_about_somewhere_else_is_skipped(self):
        for old, new in (("/Other/Movies/a.mkv", "/Media/Movies/a.mkv"),
                         ("/Media", "/MediaVolume2"),
                         ("/Media/Movies/../a.mkv", "/Media/Movies/b.mkv"),
                         ("/Media/Movies//a.mkv", "/Media/Movies/b.mkv")):
            self.assertIsNone(renames.parse(line(old, new)), old)
        self.assertIsNone(renames.parse(json.dumps({"old": "/Media/Movies/a.mkv",
                                                    "new": "/Media/Movies/b.mkv",
                                                    "kind": "file"})))      # not relay paths

    def test_a_line_that_changes_nothing_is_skipped(self):
        self.assertIsNone(renames.parse(line("/Media/Movies/a.mkv", "/Media/Movies/a.mkv")))
        self.assertIsNone(renames.parse(line("/Media/Movies/A", "/Media/Movies/A/A",
                                             kind="folder")))
        self.assertIsNone(renames.parse(line("/Media/Movies/a.mkv", "/Media/Movies/b.mkv",
                                             kind="symlink")))

    def test_a_broken_line_is_skipped(self):
        for raw in ("", "{", "[]", "null", '"text"', "{\"old\": 3}"):
            self.assertIsNone(renames.parse(raw), raw)


class NewPaths(unittest.TestCase):
    FOLDER = renames.Move("/MediaVolume3/Movies/Warm Bodies (2013)",
                          "/MediaVolume3/movies-automated/Warm Bodies (2013)", "folder")
    FILE = renames.Move(DRIVE_OLD, DRIVE_NEW, "file")

    def test_a_path_under_the_old_folder_moves_and_nothing_else_does(self):
        self.assertEqual(self.FOLDER.path("/MediaVolume3/Movies/Warm Bodies (2013)/film.mkv"),
                         "/MediaVolume3/movies-automated/Warm Bodies (2013)/film.mkv")
        self.assertEqual(self.FOLDER.path("/MediaVolume3/Movies/Warm Bodies (2013)/"),
                         "/MediaVolume3/movies-automated/Warm Bodies (2013)")
        # a whole folder name at a time: a longer name that merely starts the same is another film
        self.assertIsNone(self.FOLDER.path("/MediaVolume3/Movies/Warm Bodies (2013) 2/film.mkv"))
        self.assertIsNone(self.FOLDER.path("/MediaVolume3/Movies/Other (2013)/film.mkv"))
        self.assertIsNone(self.FOLDER.path("/MediaVolume3/Movies"))

    def test_a_file_line_moves_only_that_file(self):
        self.assertEqual(self.FILE.path(DRIVE_OLD), DRIVE_NEW)
        self.assertIsNone(self.FILE.path(DRIVE_OLD + "/inside"))
        self.assertIsNone(self.FILE.path(DRIVE_OLD.replace(".mkv", ".srt")))

    def test_nothing_is_not_a_path(self):
        for p in (None, "", 3):
            self.assertIsNone(self.FILE.path(p))

    def test_a_wire_name_matches_by_its_real_name_and_keeps_its_wire_form(self):
        """A listing hands back smbftpd's bytes read as latin-1, and that is what the queue holds
        for a film added from the picker. The record holds the real name."""
        real_old = "/Media/Movies/Am\u00e9lie \u2013 Uncut (2001)"
        real_new = "/Media/Movies/Am\u00e9lie (2001)"
        m = renames.Move(real_old, real_new, "folder")
        wire = transfer.to_wire(real_old)
        self.assertNotEqual(wire, real_old)
        gb = real_old.encode("gb18030").decode("latin-1")       # what smbftpd's listings hand back
        self.assertEqual(m.path(gb + "/a.mkv"),
                         real_new.encode("gb18030").decode("latin-1") + "/a.mkv")
        self.assertEqual(m.path(wire + "/a.mkv"), transfer.to_wire(real_new) + "/a.mkv")
        # typed by hand as real Unicode, it stays real
        self.assertEqual(m.path(real_old + "/a.mkv"), real_new + "/a.mkv")
        # and the listing's form, which is what a queued film holds, reads back as the real name
        self.assertEqual(transfer.display_name(m.path(gb)), real_new)

    def test_an_ascii_name_given_an_accent_takes_the_listings_form(self):
        m = renames.Move("/Media/Movies/Amelie (2001)", "/Media/Movies/Amélie (2001)", "folder")
        got = m.path("/Media/Movies/Amelie (2001)/a.mkv")
        got.encode("latin-1")                       # it can go on the wire as it is
        self.assertEqual(transfer.display_name(got), "/Media/Movies/Amélie (2001)/a.mkv")


class TheQueueFollows(unittest.TestCase):
    def _list(self, *paths):
        wl = worklist.new_list()
        for p in paths:
            worklist.add(wl, p, "PG")
        return wl

    def test_a_renamed_film_keeps_its_name_and_reads_the_renamed_file(self):
        """Visionary's rule, kept: the row is still the film it was queued as. Its scan folder,
        its local copy and its plan are all found by that name, so nothing under way restarts."""
        wl = self._list(DRIVE_OLD, "/Media/Movies/Other (2000)/o.mkv")
        wl["items"][0]["plan"] = {"groups": {"x": True}}
        changed = worklist.follow_rename(wl, renames.Move(DRIVE_OLD, DRIVE_NEW, "file"))
        self.assertEqual(changed, [DRIVE_OLD])
        it = wl["items"][0]
        self.assertEqual(it["remote_path"], DRIVE_OLD)
        self.assertEqual(it["nas_path"], DRIVE_NEW)
        self.assertEqual(worklist.nas_path(it), DRIVE_NEW)
        self.assertEqual(it["plan"], {"groups": {"x": True}})
        self.assertNotIn("nas_path", wl["items"][1])
        self.assertEqual(worklist.nas_path(wl["items"][1]), "/Media/Movies/Other (2000)/o.mkv")

    def test_the_same_line_again_changes_nothing(self):
        wl = self._list(DRIVE_OLD)
        m = renames.Move(DRIVE_OLD, DRIVE_NEW, "file")
        worklist.follow_rename(wl, m)
        self.assertEqual(worklist.follow_rename(wl, m), [])

    def test_a_second_move_follows_from_where_the_first_left_it(self):
        wl = self._list(DRIVE_OLD)
        worklist.follow_rename(wl, renames.Move(DRIVE_OLD, DRIVE_NEW, "file"))
        folder = renames.Move("/MediaVolume3/Movies/Drive (2011)",
                              "/MediaVolume3/movies-automated/Drive (2011)", "folder")
        self.assertEqual(worklist.follow_rename(wl, folder), [DRIVE_OLD])
        self.assertEqual(wl["items"][0]["nas_path"],
                         DRIVE_NEW.replace("/Movies/", "/movies-automated/"))

    def test_a_move_that_is_undone_leaves_no_trace(self):
        wl = self._list(DRIVE_OLD)
        worklist.follow_rename(wl, renames.Move(DRIVE_OLD, DRIVE_NEW, "file"))
        worklist.follow_rename(wl, renames.Move(DRIVE_NEW, DRIVE_OLD, "file"))
        self.assertNotIn("nas_path", wl["items"][0])

    def test_the_film_cannot_be_queued_a_second_time_under_its_new_name(self):
        wl = self._list(DRIVE_OLD)
        worklist.follow_rename(wl, renames.Move(DRIVE_OLD, DRIVE_NEW, "file"))
        ok, why = worklist.add(wl, DRIVE_NEW, "PG")
        self.assertFalse(ok)
        self.assertIn("already", why)
        self.assertEqual(len(wl["items"]), 1)


class State(unittest.TestCase):
    """A state folder of its own, and nothing left over in the module between tests."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(renames, "STATE_DIR", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        renames._STATUS.clear()
        self.said = []
        self.hooked = []
        for name, value in (("SAY", [lambda kind, detail: self.said.append((kind, detail))]),
                            ("FOLLOWED", [lambda move, paths: self.hooked.append((move, paths))])):
            p = mock.patch.object(renames, name, value)
            p.start()
            self.addCleanup(p.stop)

    def queue(self, *paths):
        wl = worklist.new_list()
        for p in paths:
            worklist.add(wl, p, "PG")
        worklist.save(wl, worklist.list_path(self.tmp))

    def items(self):
        wl, _why = worklist.load(worklist.list_path(self.tmp))
        return wl["items"]

    def fetch_of(self, data):
        def fetch(offset):
            return len(data), data[offset:]
        return fetch


class Reader(State):
    A = line("/Media/Movies/A (2000)/a.mkv", "/Media/Movies/A (2000)/a [DV].mkv")
    B = line("/Media/Movies/A (2000)", "/Media/movies-automated/A (2000)", kind="folder",
             by="organizer", at="2026-12-25T01:00:00Z")

    def test_new_lines_apply_in_order_and_the_offset_moves_past_them(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        data = record(self.A, self.B)
        self.assertEqual(renames.poll(self.fetch_of(data)), 2)
        self.assertEqual(self.items()[0]["nas_path"], "/Media/movies-automated/A (2000)/a [DV].mkv")
        self.assertEqual(self.items()[0]["remote_path"], "/Media/Movies/A (2000)/a.mkv")
        v = renames.view()
        self.assertEqual((v["offset"], v["lines"], v["at"]),
                         (len(data), 2, "2026-12-25T01:00:00Z"))
        self.assertIsNone(v["error"])
        self.assertIsNotNone(v["read_at"])

    def test_the_whole_record_is_read_the_first_time(self):
        """Expurgate started following on 2026-12-27 with 315 lines already written, and the film
        that needed one of them had been queued before it. Starting at the end would have left
        Drive pointing at nothing."""
        self.queue(DRIVE_OLD)
        filler = [line("/Media/Movies/F%d (2000)/f.mkv" % i, "/Media/Movies/F%d (2000)/g.mkv" % i)
                  for i in range(77)]
        data = record(*(filler + [line(DRIVE_OLD, DRIVE_NEW)]))
        self.assertEqual(renames.poll(self.fetch_of(data)), 78)
        self.assertEqual(self.items()[0]["nas_path"], DRIVE_NEW)

    def test_a_second_pass_reads_only_what_is_new(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        seen = []
        first = record(self.A)

        def fetch(offset, data=first):
            seen.append(offset)
            return len(data), data[offset:]

        renames.poll(fetch)
        self.assertEqual(renames.poll(fetch), 0)
        self.assertEqual(seen, [0, len(first)])
        both = record(self.A, self.B)
        self.assertEqual(renames.poll(lambda offset: (len(both), both[offset:])), 1)
        self.assertEqual(self.items()[0]["nas_path"], "/Media/movies-automated/A (2000)/a [DV].mkv")

    def test_a_line_still_being_written_waits(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        whole = record(self.A)
        part = whole[:-20]
        self.assertEqual(renames.poll(self.fetch_of(part)), 0)
        self.assertEqual(renames.view()["offset"], 0)
        self.assertNotIn("nas_path", self.items()[0])
        self.assertEqual(renames.poll(self.fetch_of(whole)), 1)

    def test_a_line_that_fails_is_tried_again_and_holds_the_ones_after_it(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        data = record(self.A, self.B)
        with mock.patch.object(renames, "follow_queue", side_effect=OSError("disk full")):
            self.assertEqual(renames.poll(self.fetch_of(data)), 0)
        v = renames.view()
        self.assertEqual((v["offset"], v["lines"]), (0, 0))
        self.assertIn("line 1", v["error"])
        self.assertIn("disk full", v["error"])
        self.assertEqual(renames.poll(self.fetch_of(data)), 2)
        self.assertIsNone(renames.view()["error"])

    def test_a_stuck_reader_says_so_once_not_every_minute(self):
        def down(offset):
            raise OSError("no route to the NAS")
        for _ in range(3):
            self.assertEqual(renames.poll(down), 0)
        stuck = [s for s in self.said if s[0] == "rename_record_stuck"]
        self.assertEqual(len(stuck), 1)
        self.assertIn("no route", stuck[0][1]["why"])
        self.assertIn("no route", renames.view()["error"])
        # and it is news again once it has worked in between
        renames.poll(lambda offset: (0, b""))
        renames.poll(down)
        self.assertEqual(len([s for s in self.said if s[0] == "rename_record_stuck"]), 2)

    def test_a_broken_line_is_passed_and_the_next_one_still_applies(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        data = record("not json at all", self.A)
        self.assertEqual(renames.poll(self.fetch_of(data)), 1)
        self.assertEqual(renames.view()["lines"], 2)
        self.assertIn("nas_path", self.items()[0])
        self.assertTrue([s for s in self.said if s[0] == "rename_record_line_skipped"])

    def test_no_record_yet_is_no_renames(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        self.assertEqual(renames.poll(lambda offset: None), 0)
        self.assertIsNone(renames.view()["error"])

    def test_a_record_shorter_than_what_was_read_stops_the_reader(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        data = record(self.A, self.B)
        renames.poll(self.fetch_of(data))
        short = record(line("/Media/Movies/Z (2000)/z.mkv", "/Media/Movies/Z (2000)/y.mkv"))
        self.assertEqual(renames.poll(self.fetch_of(short)), 0)
        self.assertIn("shorter", renames.view()["error"])
        self.assertEqual(renames.view()["offset"], len(data))

    def test_a_restart_reads_on_from_the_saved_offset(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        data = record(self.A)
        renames.poll(self.fetch_of(data))
        renames._STATUS.clear()                     # a new process
        seen = []
        renames.poll(lambda offset: (seen.append(offset), (len(data), b""))[1])
        self.assertEqual(seen, [len(data)])

    def test_the_state_is_written_whole(self):
        self.queue("/Media/Movies/A (2000)/a.mkv")
        renames.poll(self.fetch_of(record(self.A)))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["queue.json", "renames_state.json"])

    def test_whoever_asked_hears_which_films_moved(self):
        self.queue("/Media/Movies/A (2000)/a.mkv", "/Media/Movies/B (2000)/b.mkv")
        renames.poll(self.fetch_of(record(self.A)))
        self.assertEqual(len(self.hooked), 1)
        move, paths = self.hooked[0]
        self.assertEqual(paths, ["/Media/Movies/A (2000)/a.mkv"])
        self.assertEqual(move.new, "/Media/Movies/A (2000)/a [DV].mkv")
        told = [d for k, d in self.said if k == "film_renamed"]
        self.assertEqual(told, [{"path": "/Media/Movies/A (2000)/a.mkv",
                                 "now": "/Media/Movies/A (2000)/a [DV].mkv"}])

    def test_a_line_about_no_queued_film_tells_nobody(self):
        self.queue("/Media/Movies/B (2000)/b.mkv")
        renames.poll(self.fetch_of(record(self.A)))
        self.assertEqual(self.hooked, [])
        self.assertEqual([k for k, _d in self.said], [])

    def test_a_listener_that_fails_does_not_hold_the_record(self):
        """The queue is already right by then; holding the line would re-apply nothing."""
        self.queue("/Media/Movies/A (2000)/a.mkv")

        def boom(move, paths):
            raise RuntimeError("listener")
        with mock.patch.object(renames, "FOLLOWED", [boom]):
            self.assertEqual(renames.poll(self.fetch_of(record(self.A))), 1)
        self.assertIsNone(renames.view()["error"])
        self.assertTrue([s for s in self.said if s[0] == "rename_listener_failed"])

    def test_with_no_queue_file_the_record_is_still_read_past(self):
        self.assertEqual(renames.poll(self.fetch_of(record(self.A))), 1)
        self.assertFalse(os.path.exists(worklist.list_path(self.tmp)))


class RefreshNow(State):
    def test_it_says_whether_the_film_moved(self):
        self.queue(DRIVE_OLD)
        data = record(line(DRIVE_OLD, DRIVE_NEW))
        self.assertTrue(renames.refresh(DRIVE_OLD, fetch=self.fetch_of(data)))
        self.assertFalse(renames.refresh(DRIVE_OLD, fetch=self.fetch_of(data)))   # nothing new
        self.assertFalse(renames.refresh("/Media/Movies/Gone/g.mkv", fetch=self.fetch_of(data)))


class FakeFTP(object):
    def __init__(self, data=None, size_error=None):
        self.data, self.size_error, self.calls = data, size_error, []

    def voidcmd(self, cmd):
        self.calls.append(cmd)

    def size(self, path):
        self.calls.append("SIZE " + path)
        if self.size_error:
            raise self.size_error
        if self.data is None:
            raise ftplib.error_perm("550 No such file or directory")
        return len(self.data)

    def retrbinary(self, cmd, write, rest=None):
        self.calls.append((cmd, rest))
        write(self.data[rest or 0:])

    def quit(self):
        self.calls.append("QUIT")


class FetchesTheRecord(unittest.TestCase):
    def _fetch(self, ftp, offset, problems=()):
        with mock.patch.object(transfer, "connect", return_value=ftp) as connect, \
                mock.patch.object(transfer, "config_problems", return_value=list(problems)):
            got = renames.fetch_record(offset)
        return got, connect

    def test_no_record_yet_reads_as_none(self):
        ftp = FakeFTP(None)
        got, _c = self._fetch(ftp, 0)
        self.assertIsNone(got)
        self.assertEqual(ftp.calls[-1], "QUIT")

    def test_it_reads_on_from_the_offset(self):
        ftp = FakeFTP(b"0123456789")
        got, _c = self._fetch(ftp, 4)
        self.assertEqual(got, (10, b"456789"))
        self.assertIn(("RETR " + renames.RECORD, 4), ftp.calls)
        self.assertEqual(ftp.calls[0], "TYPE I")

    def test_nothing_new_is_not_fetched(self):
        ftp = FakeFTP(b"0123456789")
        got, _c = self._fetch(ftp, 10)
        self.assertEqual(got, (10, b""))
        self.assertFalse([c for c in ftp.calls if isinstance(c, tuple)])

    def test_any_other_refusal_is_an_error_not_no_record(self):
        ftp = FakeFTP(b"x", size_error=ftplib.error_perm("530 Not logged in"))
        with self.assertRaises(ftplib.error_perm):
            self._fetch(ftp, 0)
        self.assertEqual(ftp.calls[-1], "QUIT")

    def test_a_mac_with_no_nas_set_up_has_no_record_and_never_dials(self):
        """Expurgate must run complete with no NAS configured; that is not a fault to report
        every minute."""
        got, connect = self._fetch(FakeFTP(b"x"), 0, problems=["ftp_hosts"])
        self.assertIsNone(got)
        connect.assert_not_called()

    def test_it_is_magnets_record_at_the_path_visionary_reads(self):
        self.assertEqual(renames.RECORD, "/MediaVolume3/magnet/renames.jsonl")
        self.assertEqual(renames.POLL_SECONDS, 60)


if __name__ == "__main__":
    unittest.main()
