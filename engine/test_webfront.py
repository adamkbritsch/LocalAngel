"""Who may open the web page, and what is handed out (webfront.py)."""

import ast
import gzip
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import webfront

ME = {"login": "me@example.com", "name": "box.tail1.ts.net"}
RELAY = {"Host": "box.tail1.ts.net", "X-Forwarded-For": "100.1.2.3", "X-Forwarded-Host": "box.tail1.ts.net"}


class UnnamedTests(unittest.TestCase):
    """Nothing one can read or press names where the filters come from (decided 2026-12-29)."""

    def test_the_page_has_no_such_word_and_no_link_to_another_site(self):
        for name in sorted(os.listdir(webfront.WEB)):
            if name.endswith(".png"):
                continue
            with open(os.path.join(webfront.WEB, name), encoding="utf-8") as f:
                lines = [x for x in f.read().split("\n") if not x.strip().startswith(("//", "/*"))]
            for x in lines:
                self.assertNotIn("vidangel", x.split(" // ")[0].lower(), name)
                self.assertNotIn("_blank", x, name)
                self.assertNotIn('href: "http', x, name)

    def test_what_a_film_kept_from_before_is_said_without_it(self):
        said = webfront.plainly({
            "queue": [{"note": "VidAngel has no filters for this title, so there is nothing to filter it with",
                       "steps": [{"key": "vidangel", "title": "VidAngel version check", "detail": "Up (2009): this file matches VidAngel's version (5 of 5)"}],
                       "error": {"message": "Wrong version for VidAngel: it is longer. VidAngel says so."}, "remote_path": "/Media/Movies/VidAngel (2020)/a.mkv"}],
            "events": [{"text": "VidAngel could not be reached."}], "poster": "https://x.vidangel.com/a.jpg", "n": 3, "none": None})
        film = said["queue"][0]
        self.assertEqual(film["note"], "There are no filters for this title, so there is nothing to filter it with")
        self.assertEqual(film["steps"][0], {"key": "vidangel", "title": "Version check", "detail": "Up (2009): this file matches the version the filters were made for (5 of 5)"})
        self.assertEqual(film["error"]["message"], "Wrong version for the filter list: it is longer. The filter list says so.")
        self.assertEqual(said["events"][0]["text"], "The filter list could not be reached.")
        self.assertEqual((film["remote_path"], said["poster"], said["n"], said["none"]), ("/Media/Movies/VidAngel (2020)/a.mkv", "https://x.vidangel.com/a.jpg", 3, None),
                         "a path and an address are not sentences")

    def test_no_sentence_says_where_the_nas_is(self):
        """What a connection says when it fails starts with the address it went to."""
        for said, plain in (("192.0.2.7:21: timed out", "the NAS: timed out"), ("no route to nas-box.local", "no route to the NAS"),
                            ("login at box.tail0.ts.net:21 refused", "login at the NAS refused"),
                            ("the engine is at 127.0.0.1:8766", "the engine is at 127.0.0.1:8766"), ("version 2.0.1 of 3", "version 2.0.1 of 3")):
            self.assertEqual(webfront.plainly({"error": said})["error"], plain)
        self.assertEqual(webfront.plainly({"path": "/A/192.0.2.7", "name": "/A/192.0.2.7"}), {"path": "/A/192.0.2.7", "name": "/A/192.0.2.7"})


class NameTests(unittest.TestCase):
    """The app is called LocalAngel (2026-12-30). What only machines read keeps the old name: server.py, at STATE_DIR."""

    def test_the_name_stays_whole_where_the_other_one_is_taken_out(self):
        """It holds a piece of the name that is never said."""
        for said, plain in (("LocalAngel looks again every day.", "LocalAngel looks again every day."),
                            ("LocalAngel's own config", "LocalAngel's own config"),
                            ("LocalAngel found no filters on VidAngel", "LocalAngel found no filters in the filter list")):
            self.assertEqual(webfront.plainly({"note": said})["note"], plain)
        self.assertIn(b"<title>LocalAngel</title>", webfront.refused_page())

    def test_no_sentence_of_the_engine_has_the_old_one(self):
        """Every piece of text in the code that is no comment and no docstring."""
        engine = os.path.dirname(os.path.abspath(webfront.__file__))
        found = []
        for folder in (engine, os.path.join(engine, "dashboard"), os.path.join(os.path.dirname(engine), "worker", "lib")):
            for name in sorted(os.listdir(folder)):
                if not name.endswith(".py") or name.startswith("test_"):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    tree = ast.parse(f.read())
                alone = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
                found += [(name, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and id(n) not in alone
                          and isinstance(n.value, str) and "Expurgate" in n.value]
        self.assertEqual(found, [("card.py", "Expurgate"), ("server.py", "X-Expurgate-Token")])


class WhoTests(unittest.TestCase):
    def test_a_relayed_request_is_never_this_machine(self):
        """tailscale serve hands every request over from 127.0.0.1."""
        self.assertTrue(webfront.here("127.0.0.1", {"Host": "127.0.0.1:8766"}))
        self.assertTrue(webfront.here("::1", {"Host": "[::1]:8766"}))
        self.assertTrue(webfront.here("127.0.0.1", {}))
        self.assertFalse(webfront.here("127.0.0.1", RELAY))
        for h in webfront.RELAY_HEADERS:
            self.assertFalse(webfront.here("127.0.0.1", {"Host": "localhost:8766", h: "x"}), h)
        self.assertFalse(webfront.here("100.1.2.3", {"Host": "127.0.0.1:8766"}))

    def test_a_name_somebody_pointed_at_this_machine_is_not_this_machine(self):
        self.assertFalse(webfront.here("127.0.0.1", {"Host": "evil.example:8766"}))

    def test_only_the_owner_comes_in_through_the_relay(self):
        def came(login, ip="127.0.0.1", me=ME, **more):
            return webfront.as_owner(ip, dict(RELAY, **dict(more, **{"Tailscale-User-Login": login})), me)
        self.assertTrue(came("Me@Example.com"))
        self.assertTrue(came("me@example.com", Host="Box.tail1.ts.net:443"))
        self.assertFalse(came("you@example.com"))
        self.assertFalse(came(""))                      # a tagged device has no login
        self.assertFalse(webfront.as_owner("127.0.0.1", RELAY, ME))
        self.assertFalse(came("me@example.com", me=None))
        self.assertFalse(came("", me={"login": "", "name": ""}))

    def test_a_login_somebody_wrote_himself_is_worth_nothing(self):
        said = dict(RELAY, **{"Tailscale-User-Login": "me@example.com"})
        for ip in ("192.168.1.9", "100.1.2.3", ""):
            self.assertFalse(webfront.as_owner(ip, said, ME), ip)
        self.assertFalse(webfront.as_owner("127.0.0.1", dict(said, Host="evil.example:8766"), ME))

    def test_another_sites_page_is_refused(self):
        mine = dict(RELAY, Origin="https://box.tail1.ts.net")
        self.assertTrue(webfront.same_site(mine))
        self.assertTrue(webfront.same_site(dict(mine, **{"Sec-Fetch-Site": "same-origin"})))
        self.assertTrue(webfront.same_site({"Host": "127.0.0.1:8766"}))     # a program
        self.assertTrue(webfront.same_site({"Host": "x", "Sec-Fetch-Site": "none"}))     # typed in
        self.assertFalse(webfront.same_site(dict(RELAY, Origin="https://evil.example")))
        self.assertFalse(webfront.same_site(dict(RELAY, Origin="null")))
        # The relay serves https alone: the same name over plain http is not our page.
        self.assertFalse(webfront.same_site(dict(RELAY, Origin="http://" + RELAY["Host"])))
        self.assertFalse(webfront.same_site(dict(RELAY, **{"Sec-Fetch-Site": "cross-site"})))
        self.assertFalse(webfront.same_site(dict(RELAY, **{"Sec-Fetch-Site": "same-site"})))
        # Same name, another port, is another site.
        self.assertFalse(webfront.same_site({"Host": "localhost:8766", "Origin": "http://localhost:3000"}))


class OwnerTests(unittest.TestCase):
    def setUp(self):
        mock.patch.dict(webfront._OWNER, {"at": 0.0, "me": None}).start()
        mock.patch.object(webfront.shutil, "which", return_value="/usr/bin/tailscale").start()
        self.addCleanup(mock.patch.stopall)
        self.asked = 0

    def _says(self, status, code=0):
        def run(argv, **_kw):
            self.asked += 1
            self.assertEqual(argv[1:3], ["status", "--json"])
            return mock.Mock(returncode=code, stdout=json.dumps(status).encode())
        return run

    STATUS = {"Self": {"UserID": 7, "DNSName": "box.tail1.ts.net."}, "User": {"7": {"LoginName": ME["login"]}}}

    def test_it_is_the_login_the_machine_belongs_to_and_is_kept(self):
        run = self._says(self.STATUS)
        self.assertEqual(webfront.owner(run=run, now=lambda: 1000.0), ME)
        self.assertEqual(webfront.owner(run=run, now=lambda: 1500.0), ME)
        self.assertEqual(self.asked, 1)
        webfront.owner(run=run, now=lambda: 1700.0)
        self.assertEqual(self.asked, 2)

    def test_a_tagged_machine_has_no_owner(self):
        tagged = dict(self.STATUS, Self=dict(self.STATUS["Self"], Tags=["tag:x"]))
        self.assertIsNone(webfront.who_is(tagged))
        self.assertIsNone(webfront.who_is({}))

    def test_no_answer_lets_nobody_in_and_is_asked_again_soon(self):
        self.assertIsNone(webfront.owner(run=self._says({}, code=1), now=lambda: 1000.0))
        self.assertEqual(webfront.owner(run=self._says(self.STATUS), now=lambda: 1016.0), ME)
        webfront._OWNER["at"] = 0.0
        self.assertIsNone(webfront.owner(run=mock.Mock(side_effect=OSError("gone")), now=lambda: 2000.0))

    def test_a_machine_without_tailscale_has_no_owner(self):
        webfront.shutil.which.return_value = None
        self.assertIsNone(webfront.owner(run=self._says(self.STATUS), now=lambda: 1000.0))
        self.assertEqual(self.asked, 0)


class DeviceTests(unittest.TestCase):
    """The owner's servers are signed in as the owner too. Only what a person sits at comes in."""

    def setUp(self):
        mock.patch.dict(webfront._SYSTEMS, {}, clear=True).start()
        mock.patch.object(webfront.shutil, "which", return_value="/usr/bin/tailscale").start()
        self.addCleanup(mock.patch.stopall)
        self.asked = []

    def _says(self, system, code=0):
        def run(argv, **_kw):
            self.asked.append(argv[1:])
            return mock.Mock(returncode=code, stdout=json.dumps({"Node": {"Hostinfo": {"OS": system}}}).encode())
        return run

    def test_what_a_person_sits_at_comes_in_and_a_server_does_not(self):
        for system in ("macOS", "iOS", "windows", "android"):
            self.assertIsNone(webfront.turned_away(system), system)
        for system in ("linux", "Linux", "freebsd"):
            self.assertIn(system, webfront.turned_away(system))
        for nothing in ("", None):
            self.assertIn("could not say", webfront.turned_away(nothing))

    def test_the_machine_is_the_one_the_relay_names(self):
        run = self._says("macOS")
        self.assertEqual(webfront.system(RELAY, run=run, now=lambda: 1000.0), "macOS")
        self.assertEqual(self.asked, [["whois", "--json", "100.1.2.3"]])
        self.assertEqual(webfront.system(dict(RELAY, **{"X-Forwarded-For": "fd7a:115c:a1e0::1"}), run=run, now=lambda: 1.0), "macOS")
        self.asked = []
        for wrote in (None, "", "100.1.2.3, 100.9.9.9", "--socket=/tmp/x", "a-name", "100.1.2.3:80"):
            headers = {k: v for k, v in dict(RELAY, **{"X-Forwarded-For": wrote}).items() if v is not None}
            self.assertEqual(webfront.system(headers, run=run, now=lambda: 1000.0), "", wrote)
        self.assertEqual(self.asked, [], "nothing but one plain address is ever asked about")

    def test_an_answer_is_kept_and_none_is_asked_for_again_soon(self):
        self.assertEqual(webfront.system(RELAY, run=self._says("x", code=1), now=lambda: 1000.0), "")
        self.assertEqual(webfront.system(RELAY, run=self._says("iOS"), now=lambda: 1010.0), "")
        self.assertEqual(webfront.system(RELAY, run=self._says("iOS"), now=lambda: 1016.0), "iOS")
        self.assertEqual(webfront.system(RELAY, run=self._says("linux"), now=lambda: 1500.0), "iOS")
        self.assertEqual(webfront.system(RELAY, run=self._says("linux"), now=lambda: 1700.0), "linux")

    def test_when_tailscale_cannot_say_nobody_comes_in(self):
        for bad in (mock.Mock(side_effect=OSError("gone")), mock.Mock(return_value=mock.Mock(returncode=0, stdout=b"[]")),
                    mock.Mock(return_value=mock.Mock(returncode=0, stdout=b'{"Node": null}')), self._says(None), self._says(7)):
            webfront._SYSTEMS.clear()
            self.assertEqual(webfront.system(RELAY, run=bad, now=lambda: 1000.0), "")
        webfront._SYSTEMS.clear()
        webfront.shutil.which.return_value = None
        self.assertEqual(webfront.system(RELAY, run=self._says("macOS"), now=lambda: 1000.0), "")

    def test_what_a_machine_calls_itself_is_only_text_on_the_page(self):
        page = webfront.refused_page(webfront.turned_away("<script>x</script>"))
        self.assertNotIn(b"<script>", page)
        self.assertIn(b"signed in to its owner", webfront.refused_page())


class FileTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        os.mkdir(os.path.join(self.d, "web"))
        for name, text in (("web/index.html", "page"), ("web/app.js", "code"), ("secret.html", "no"),
                           ("web/notes.txt", "no"), ("web/.hidden.html", "no")):
            with open(os.path.join(self.d, name), "w") as f:
                f.write(text)
        self.root = os.path.join(self.d, "web")

    def test_the_page_and_its_files(self):
        self.assertEqual(webfront.page_file("/", self.root)[:2], (b"page", "text/html; charset=utf-8"))
        self.assertEqual(webfront.page_file("/app.js?v=2", self.root)[:2], (b"code", "text/javascript; charset=utf-8"))
        self.assertEqual(webfront.page_file("/", self.root)[2], webfront.page_file("/index.html", self.root)[2])

    def test_nothing_else(self):
        for p in ("/../secret.html", "/%2e%2e/secret.html", "//secret.html/..", "/web/index.html", "/notes.txt",
                  "/.hidden.html", "/gone.js", "/..\\secret.html"):
            self.assertIsNone(webfront.page_file(p, self.root), p)

    def test_the_version_changes_with_any_file(self):
        was = webfront.version(self.root)
        self.assertEqual(webfront.version(self.root), was)
        with open(os.path.join(self.root, "app.js"), "a") as f:
            f.write("!")
        self.assertNotEqual(webfront.version(self.root), was)

    def test_squeezed_only_when_it_is_asked_for_and_worth_it(self):
        big = b"title " * 2000
        self.assertEqual(gzip.decompress(webfront.squeezed(big, "br, gzip")), big)
        self.assertIsNone(webfront.squeezed(big, None))
        self.assertIsNone(webfront.squeezed(b"small", "gzip"))

    def test_the_real_page_asks_nobody_else_for_anything(self):
        """No script, style or font from another address: the page works on the tailnet alone, and
        the policy it is sent with would block it silently."""
        for name in os.listdir(webfront.WEB):
            if name.endswith((".html", ".css", ".js")):
                with open(os.path.join(webfront.WEB, name), encoding="utf-8") as f:
                    text = f.read()
                for bad in ("http://", "@import", "<style", " style=\"", "onclick="):
                    self.assertNotIn(bad, text.replace("http://www.w3.org/", ""), name)


if __name__ == "__main__":
    unittest.main()
