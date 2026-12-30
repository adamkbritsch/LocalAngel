import ftplib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import folders
import settings
import transfer

E = "é".encode("utf-8").decode("latin-1")         # one letter as the NAS writes it


class NAS:
    """A tree of folders, speaking as the real one does: a folder that is not there is listed as an empty one, and
    only stepping into it is refused."""

    def __init__(self, tree):
        self.tree, self.down = tree, set()

    def mlsd(self, path):
        if path in self.down:
            raise TimeoutError("timed out")
        for name in self.tree.get(path.rstrip("/") or "/", []):
            yield name.rstrip("/"), {"type": "dir" if name.endswith("/") else "file", "size": "5"}

    def nlst(self, path):
        if path in self.down:
            raise ftplib.error_temp("425 timed out")
        return []

    def cwd(self, path):
        if (path.rstrip("/") or "/") not in self.tree:
            raise ftplib.error_perm("550 no such folder")

    def quit(self):
        pass


class Harness(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "settings.json")
        self.nas = NAS({"/": ["One/", "Two/"], "/One": ["Films/", "Shows/", "Empty/", "Caf" + E + "/", ".hidden/", "@eaDir/", "#recycle/", "#Title/", "a file.mkv"],
                        "/Two": ["Films/"], "/One/Films": ["A Film (2001)/"], "/Two/Films": [], "/One/Shows": ["A Show/"], "/One/Empty": [],
                        "/One/Caf" + E: ["B Film (2002)/"]})
        for p in (mock.patch.object(transfer, "connect", lambda *a, **k: self.nas), mock.patch.object(transfer, "_config", lambda: {})):
            p.start()
            self.addCleanup(p.stop)

    def kept(self):
        return settings.get_settings(self.path)


class ChosenTests(Harness):
    def test_nobody_has_chosen_anything_and_there_is_none(self):
        """The code knows no folder of anybody's NAS by itself."""
        for kind in folders.KEYS:
            self.assertEqual(folders.chosen(kind, self.path), [])
        self.assertEqual(folders.view({}, self.path), {"movies": [], "shows": [], "finished": []})

    def test_the_page_comes_before_the_config_file(self):
        with mock.patch.object(transfer, "_config", lambda: {"tv_roots": ["/Old/Shows/"]}):
            self.assertEqual(folders.chosen("shows", self.path), ["/Old/Shows"])
            self.assertEqual(folders.chosen("movies", self.path), [])
            settings.set_settings({"show_folders": ["/One/Shows"]}, self.path)
            self.assertEqual(folders.chosen("shows", self.path), ["/One/Shows"])

    def test_what_is_handed_out_can_be_changed_without_changing_what_is_kept(self):
        settings.set_settings({"movie_folders": ["/One/Films"]}, self.path)
        folders.chosen("movies", self.path).append("/X")
        self.assertEqual(folders.chosen("movies", self.path), ["/One/Films"])


class BrowseTests(Harness):
    def test_it_shows_folders_alone_and_none_of_the_nas_s_own(self):
        got = folders.browse("/One")
        self.assertIsNone(got["error"])
        self.assertEqual([r["name"] for r in got["rows"]], ["#Title", "Café", "Empty", "Films", "Shows"])
        self.assertEqual({r["name"]: r["path"] for r in got["rows"]}["Café"], "/One/Caf" + E, "the path stays as the NAS writes it")

    def test_the_top_holds_the_shares(self):
        self.assertEqual([r["path"] for r in folders.browse("/")["rows"]], ["/One", "/Two"])

    def test_an_empty_folder_and_one_that_is_not_there_are_told_apart(self):
        self.assertEqual((folders.browse("/One/Empty")["rows"], folders.browse("/One/Empty")["error"]), ([], None))
        self.assertIn("no folder /One/Nothing", folders.browse("/One/Nothing")["error"])

    def test_a_typed_name_is_found_as_it_is_read_and_as_the_nas_writes_it(self):
        for said in ("/One/Café", "One/Café/", "/One/Caf" + E):
            self.assertEqual((folders.browse(said)["path"], folders.browse(said)["error"]), ("/One/Caf" + E, None), said)

    def test_what_failed_is_said_without_what_the_connection_said(self):
        self.nas.down = {"/One"}
        self.assertEqual(folders.browse("/One")["error"], "That folder could not be read. Try it again.")

        def refused(*_a, **_k):
            raise OSError("192.0.2.7:21 refused somebody")
        with mock.patch.object(transfer, "connect", refused):
            self.assertEqual(folders.browse("/One")["error"], "The NAS did not answer. Try it again.")

    def test_no_way_out_of_the_tree_and_no_second_command(self):
        for said in ("/One/../Two", "/One\r\nDELE x"):
            self.assertEqual(folders.browse(said)["error"], "That is no folder on the NAS.")


class ChangeTests(Harness):
    def test_one_is_added_to_none_and_the_next_beside_it(self):
        self.assertIsNone(folders.change("movies", "add", "/One/Films", self.path))
        self.assertEqual(self.kept()["movie_folders"], ["/One/Films"])
        self.assertIsNone(folders.change("movies", "add", "/Two/Films", self.path))
        self.assertEqual(self.kept()["movie_folders"], ["/One/Films", "/Two/Films"])
        self.assertEqual(self.kept()["show_folders"], [], "the other list is untouched")

    def test_one_that_cannot_be_read_is_not_kept(self):
        self.nas.down = {"/Two/Films"}
        self.assertIn("no folder", folders.change("movies", "add", "/One/Nothing", self.path))
        self.assertIn("could not be read", folders.change("movies", "add", "/Two/Films", self.path))
        self.assertFalse(os.path.exists(self.path))

    def test_the_top_is_no_library(self):
        self.assertEqual(folders.change("movies", "add", "/", self.path), "Open a folder first.")

    def test_a_folder_is_on_one_list_once(self):
        folders.change("movies", "add", "/One/Films", self.path)
        self.assertIn("already", folders.change("movies", "add", "/One/Films/", self.path))
        self.assertIn("movie folders", folders.change("shows", "add", "/One/Films", self.path))

    def test_the_last_one_stays(self):
        settings.set_settings({"movie_folders": ["/One/Films", "/Two/Films"]}, self.path)
        self.assertIsNone(folders.change("movies", "remove", "/One/Films", self.path))
        self.assertIn("last folder stays", folders.change("movies", "remove", "/Two/Films", self.path))
        self.assertEqual(self.kept()["movie_folders"], ["/Two/Films"])

    def test_one_goes_also_while_the_nas_is_away(self):
        settings.set_settings({"movie_folders": ["/One/Films", "/Two/Films"]}, self.path)
        with mock.patch.object(transfer, "connect", side_effect=OSError("asleep")):
            self.assertIsNone(folders.change("movies", "remove", "/Two/Films", self.path))
        self.assertEqual(self.kept()["movie_folders"], ["/One/Films"])

    def test_finished_films_go_to_one_folder_or_beside_the_original(self):
        self.assertIsNone(folders.change("finished", "add", "/One/Empty", self.path))
        self.assertIsNone(folders.change("finished", "add", "/Two/Films", self.path))
        self.assertEqual(settings.deliver_to(self.path), "/Two/Films")
        self.assertIsNone(folders.change("finished", "remove", "/Two/Films", self.path))
        self.assertEqual(settings.deliver_to(self.path), "")

    def test_a_word_it_does_not_know_changes_nothing(self):
        for kind, action in (("music", "add"), ("movies", "empty"), (None, None)):
            self.assertEqual(folders.change(kind, action, "/One/Films", self.path), "There is no such change.")
        self.assertFalse(os.path.exists(self.path))


class ViewTests(Harness):
    def test_each_folder_with_how_many_titles_it_had_and_whether_it_answered(self):
        settings.set_settings({"movie_folders": ["/One/Films", "/One/Caf" + E], "show_folders": ["/One/Shows"]}, self.path)
        got = folders.view({"folders": {"/One/Films": {"titles": 1, "away": False}, "/One/Shows": {"titles": None, "away": True}}}, self.path)
        self.assertEqual(got["movies"], [{"path": "/One/Films", "name": "/One/Films", "titles": 1, "away": False}, {"path": "/One/Caf" + E, "name": "/One/Café"}])
        self.assertEqual((got["shows"][0]["away"], got["finished"]), (True, []))
        json.dumps(got)


if __name__ == "__main__":
    unittest.main()
