"""Small posters out of Plex (posters.py): which can be asked for, how often Plex is, and what is kept."""
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

import posters

JPEG = b"\xff\xd8\xff" + b"p" * 100


class PosterTests(unittest.TestCase):
    PLEX = {"movie": [{"thumb": "/library/metadata/5/thumb/6"}, {"thumb": None}], "show": [{"thumb": "/library/metadata/7/thumb/8"}]}

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.folder, self.asked, self.answer = os.path.join(self.dir, "posters"), [], JPEG
        posters._away["until"] = 0.0
        self.addCleanup(posters._away.update, until=0.0)

    def fetch(self, thumb):
        self.asked.append(thumb)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def picture(self, of, now=1000.0):
        return posters.picture(of, self.folder, self.PLEX, fetch=self.fetch, now=lambda: now)

    def test_an_address_is_made_of_plex_s_own_numbers_alone(self):
        self.assertEqual(posters.address("/library/metadata/5/thumb/6"), "/api/poster?of=5-6")
        for thumb in (None, "", "https://elsewhere.example/x.jpg", "/library/metadata/5/thumb/6?X=1", "/library/metadata/5/art/6"):
            self.assertIsNone(posters.address(thumb), thumb)

    def test_one_is_fetched_once_and_then_kept(self):
        self.assertEqual(self.picture("5-6"), (JPEG, "image/jpeg"))
        self.assertEqual(self.picture("5-6"), (JPEG, "image/jpeg"))
        self.assertEqual(self.asked, ["/library/metadata/5/thumb/6"])
        self.assertEqual(os.listdir(self.folder), ["5-6"])

    def test_nothing_plex_did_not_name_can_be_asked_for(self):
        for of in ("5-7", "9-9", "", None, "../5-6", "5-6/../x", "http://a.example/", "5-6\n"):
            self.assertIsNone(self.picture(of), of)
        self.assertEqual(self.asked, [])

    def test_what_is_no_small_picture_is_neither_shown_nor_kept(self):
        for self.answer in (b"<html>", b"", None, JPEG + b"x" * posters.MOST_BYTES):
            self.assertIsNone(self.picture("5-6"))
        self.assertFalse(os.path.exists(self.folder))

    def test_a_plex_that_is_away_is_left_alone_for_a_minute_and_one_missing_picture_is_not_that(self):
        self.answer = urllib.error.HTTPError("x", 404, "none", {}, None)
        self.assertIsNone(self.picture("5-6"))
        self.answer = urllib.error.URLError("no route")
        self.assertIsNone(self.picture("7-8"))
        self.answer = JPEG
        self.assertIsNone(self.picture("7-8", now=1059.0))
        self.assertEqual(len(self.asked), 2)
        self.assertEqual(self.picture("7-8", now=1061.0), (JPEG, "image/jpeg"))

    def test_plex_is_asked_for_one_at_a_time(self):
        now, most, lock = [0], [0], threading.Lock()

        def slow(_thumb):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            threading.Event().wait(0.02)
            with lock:
                now[0] -= 1
            return JPEG
        rows = {"movie": [{"thumb": "/library/metadata/%d/thumb/1" % n} for n in range(8)], "show": []}
        all_ = [threading.Thread(target=posters.picture, args=("%d-1" % n, self.folder, rows, slow)) for n in range(8)]
        for t in all_:
            t.start()
        for t in all_:
            t.join()
        self.assertEqual((most[0], len(os.listdir(self.folder))), (1, 8))

    def test_the_longest_unseen_go_when_the_folder_is_full(self):
        os.makedirs(self.folder)
        for n in range(4):
            path = os.path.join(self.folder, "%d-1" % n)
            with open(path, "wb") as f:
                f.write(b"x" * 100)
            os.utime(path, (1000 + n, 1000 + n))
        posters.trim(self.folder, most=250)
        self.assertEqual(sorted(os.listdir(self.folder)), ["2-1", "3-1"])

    def test_the_token_is_in_no_address(self):
        with mock.patch.object(posters.cast, "_config", return_value=("http://plex.example:32400/", "a-token")), mock.patch("urllib.request.urlopen") as web:
            web.return_value.__enter__.return_value.read.return_value = JPEG
            posters._fetch("/library/metadata/5/thumb/6")
        asked = web.call_args[0][0]
        self.assertNotIn("a-token", asked.full_url)
        self.assertEqual(asked.get_header("X-plex-token"), "a-token")
        with mock.patch.object(posters.cast, "_config", return_value=(None, None)):
            self.assertIsNone(posters._fetch("/library/metadata/5/thumb/6"))


if __name__ == "__main__":
    unittest.main()
