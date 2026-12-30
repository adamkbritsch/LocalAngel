# PARTS 3
"""deploy/backend.sh, run for real against a backend that is a folder.

WHY (2026-12-28): six chats edit one tree. The script refused to send anything while any file of
the engine had an unfinished edit, which with six of them is always; and what it had already sent
was tested in the folder films are made from. Every case here runs the script itself, with an
`ssh` that runs the command in a folder of this machine and an `rsync` that copies into it, so
nothing leaves this machine and no engine is touched.

The backend has no deploy/ folder, so there this file has nothing to test.
"""

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "deploy", "backend.sh")

SSH = r'''#!/bin/bash
# ssh [-o X]... host command...: the command, run in the folder that stands for the backend.
while [ "$1" = "-o" ]; do shift 2; done
shift
echo "$*" >> "$FAKE/ssh.log"
case "$*" in
  *"python3 - "*) cat >/dev/null                      # the engine, asked what it is doing
     s="$(head -1 "$FAKE/states")"
     [ "$(wc -l < "$FAKE/states")" -gt 1 ] && sed -i.bak 1d "$FAKE/states"
     echo "$s"; exit 0 ;;
esac
cd "$FAKE/backend" && HOME="$FAKE/backend" exec bash -c "$*"
'''
RSYNC = r'''#!/bin/bash
a=(); for x in "$@"; do case "$x" in boss@backend:*) x="$FAKE/backend/${x#*:}";; esac; a+=("$x"); done
[ -f "$FAKE/no-room" ] && case "$*" in *discretion-next*) echo "no space left" >&2; exit 11;; esac
[ -f "$FAKE/no-way-back" ] && case "$*" in *discretion-backups/was-*) echo "no space left" >&2; exit 11;; esac
exec /usr/bin/rsync "${a[@]}"
'''
CP = r'''#!/bin/bash
if [ -f "$FAKE/no-room-for-the-old" ]; then case "$*" in *discretion-backups/was-*)
  for to; do :; done; /bin/mkdir -p "$to/engine"; echo "half" > "$to/engine/half.py"; echo "no space left" >&2; exit 1;; esac; fi
exec /bin/cp "$@"
'''
SYSTEMCTL = '#!/bin/bash\necho "$*" >> "$FAKE/systemctl.log"\n'

ENGINE_TEST = '''import os, unittest
class T(unittest.TestCase):
    def test_it(self):
        import film
        self.assertEqual(film.NAME, %r)
%s
'''
PLAIN_TEST = "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def read(path):
    with open(path) as f:
        return f.read()


@unittest.skipUnless(os.path.exists(SCRIPT) and shutil.which("git") and
                     os.path.exists("/usr/bin/rsync"),
                     "no deploy/ here (the backend), or no git or rsync")
class DeployTests(unittest.TestCase):
    def setUp(self):
        self.fake = tempfile.mkdtemp(prefix="expurgate-deploy-test-")
        self.addCleanup(shutil.rmtree, self.fake, ignore_errors=True)
        for name, text in (("ssh", SSH), ("rsync", RSYNC), ("systemctl", SYSTEMCTL), ("cp", CP)):
            write(os.path.join(self.fake, "bin", name), text, 0o755)
        self.states("idle")
        self.session, self.wait = os.path.join(self.fake, "no-session"), "1"
        self.tree = os.path.join(self.fake, "home", "discretion")
        self.live = os.path.join(self.fake, "backend", "discretion")
        self.origin = os.path.join(self.fake, "origin.git")
        subprocess.check_call(["git", "init", "-q", "--bare", self.origin])
        subprocess.check_call(["git", "init", "-q", self.tree])
        self.git("checkout", "-q", "-b", "vidangel-plan")
        self.git("remote", "add", "origin", self.origin)
        for name in ("backend.sh", "suites.sh", "expurgate.service"):
            src = os.path.join(HERE, "deploy", name)
            if os.path.exists(src):
                write(os.path.join(self.tree, "deploy", name), read(src))
        write(os.path.join(self.tree, ".gitignore"), ".env\n.venv/\nmodels\n__pycache__/\n")
        write(os.path.join(self.tree, ".env"), "EXPURGATE_BACKEND=boss@backend\n")
        write(os.path.join(self.tree, "engine", "dashboard", "test_server.py"), PLAIN_TEST)
        write(os.path.join(self.tree, "worker", "lib", "test_worker.py"), PLAIN_TEST)
        write(os.path.join(self.tree, "worker", "describer", "MODEL.json"), "{}")
        write(os.path.join(self.tree, "docs", "x.md"), "x")
        write(os.path.join(self.tree, "config.example.json"), "{}")
        self.film("new")
        # What a machine holds and git does not.
        for root in (self.tree, self.live):
            os.makedirs(os.path.join(root, "worker", ".venv", "bin"))
            os.symlink(sys.executable, os.path.join(root, "worker", ".venv", "bin", "python"))
            os.makedirs(os.path.join(root, "worker", "models"))
        # What the backend runs before.
        write(os.path.join(self.live, "engine", "film.py"), "NAME = 'old'\n")
        write(os.path.join(self.live, "engine", "gone.py"), "")
        write(os.path.join(self.live, "worker", "lib", "w.py"), "")
        write(os.path.join(self.live, "docs", "x.md"), "old")
        write(os.path.join(self.live, "config.example.json"), "{}")
        write(os.path.join(self.live, "DEPLOYED"), "before\n")
        self.commit("the first")
        self.git("push", "-q", "origin", "vidangel-plan")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", self.tree, "-c", "user.name=t", "-c", "user.email=t@t",
             "-c", "commit.gpgsign=false"] + list(args), stderr=subprocess.STDOUT).decode().strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "--short", "HEAD")

    def film(self, name, extra=""):
        write(os.path.join(self.tree, "engine", "film.py"), "NAME = %r\n" % name)
        write(os.path.join(self.tree, "engine", "test_film.py"), ENGINE_TEST % (name, extra))

    def states(self, *answers):
        write(os.path.join(self.fake, "states"), "\n".join(answers) + "\n")

    def deploy(self, *args):
        env = {"PATH": os.path.join(self.fake, "bin") + ":" + os.environ.get("PATH", ""),
               "HOME": os.path.join(self.fake, "home"), "FAKE": self.fake,
               "TMPDIR": os.path.join(self.fake, "tmp"), "EXPURGATE_DEPLOY_WAIT": "1",
               "PYTHONUSERBASE": os.environ.get("PYTHONUSERBASE", ""),
               "EXPURGATE_SESSION_PROCS": self.session, "EXPURGATE_SESSION_WAIT": self.wait}
        os.makedirs(env["TMPDIR"], exist_ok=True)
        r = subprocess.run(["/bin/bash", os.path.join(self.tree, "deploy", "backend.sh")]
                           + list(args), env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        self.said = r.stdout.decode()
        self.assertEqual(os.listdir(env["TMPDIR"]), [], "it left its copy behind:\n" + self.said)
        return r.returncode

    def runs(self):
        return read(os.path.join(self.live, "engine", "film.py"))

    def restarts(self):
        try:
            log = read(os.path.join(self.fake, "systemctl.log"))
        except IOError:
            return 0
        return sum(1 for line in log.splitlines() if "restart" in line or " start " in line)

    def unchanged(self):
        self.assertIn("old", self.runs(), self.said)
        self.assertTrue(os.path.exists(os.path.join(self.live, "engine", "gone.py")))
        self.assertEqual(read(os.path.join(self.live, "DEPLOYED")), "before\n")
        self.assertFalse(os.path.exists(os.path.join(self.fake, "backend", "discretion-next")))

    # ---- what goes ----

    def test_what_is_pushed_goes_and_nobody_elses_edits_do(self):
        pushed = self.git("rev-parse", "--short", "HEAD")
        self.film("committed here, not pushed")
        self.commit("not pushed")
        self.film("half-written", extra="    def test_not_finished(self):\n        self.fail()\n")
        write(os.path.join(self.tree, "engine", "test_new.py"), "this is not python yet (")
        self.assertEqual(self.deploy(), 0, self.said)
        self.assertIn("new", self.runs())
        self.assertFalse(os.path.exists(os.path.join(self.live, "engine", "test_new.py")))
        self.assertFalse(os.path.exists(os.path.join(self.live, "engine", "gone.py")))
        self.assertTrue(read(os.path.join(self.live, "DEPLOYED")).startswith(pushed + " "))
        self.assertEqual(self.restarts(), 1)
        # Every test file of the three suites ran, here and there.
        self.assertEqual(self.said.count("suites: 3 tests in 3 files, all pass"), 2, self.said)
        # The shared tree is as it was, and what stayed behind is said.
        self.assertIn("half-written", read(os.path.join(self.tree, "engine", "film.py")))
        self.assertIn("not in it", self.said)

    def test_the_machines_own_things_are_left_alone(self):
        self.assertEqual(self.deploy(), 0, self.said)
        self.assertTrue(os.path.exists(os.path.join(self.live, "worker", ".venv", "bin", "python")))
        self.assertTrue(os.path.isdir(os.path.join(self.live, "worker", "models")))
        self.assertFalse(os.path.exists(os.path.join(self.fake, "backend", "discretion-next")))
        backups = os.listdir(os.path.join(self.fake, "backend", "discretion-backups"))
        self.assertTrue([b for b in backups if b.startswith("deploy-")], backups)

    # ---- what stops it ----

    def test_every_file_of_a_model_is_there_for_the_suites_on_both_machines(self):
        """Found 2026-12-28, before a deploy met it: only *.safetensors were linked into the copy
        and only the models known by name on the backend. The voice model also has a .bin, an
        .onnx and a word list, and its test opened a folder with a third of a model in it."""
        write(os.path.join(self.tree, "worker", "voice", ".gitignore"),
              "*\n!.gitignore\n!MODEL.json\n")
        write(os.path.join(self.tree, "worker", "voice", "MODEL.json"), "{}")
        write(os.path.join(self.tree, "worker", "lib", "test_voice.py"),
              "import os, unittest\n"
              "D = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'voice')\n"
              "class T(unittest.TestCase):\n    def test_it(self):\n"
              "        self.assertEqual(sorted(n for n in os.listdir(D) if n[0] != '.'),\n"
              "                         ['MODEL.json', 'speaker.onnx', 'vocab.txt'])\n")
        self.commit("a voice")
        self.git("push", "-q", "origin", "vidangel-plan")
        for root in (self.tree, self.live):
            for name in ("MODEL.json", "speaker.onnx", "vocab.txt"):
                write(os.path.join(root, "worker", "voice", name), "{}")
        self.assertEqual(self.deploy(), 0, self.said)
        for root in (self.tree, self.live):
            self.assertEqual(read(os.path.join(root, "worker", "voice", "vocab.txt")), "{}",
                             "the copy goes, never what its links lead to")

    def test_a_model_the_backend_has_never_had_gets_its_small_files(self):
        """Found by the first deploy that carried one (2026-12-29): the voice's and the splitter's
        pins are in git, the backend had no such folder, and two suites failed there over a pin that
        was never sent. Its weights still are not: they are fetched there, and the deploy says so."""
        write(os.path.join(self.tree, "worker", "voice", ".gitignore"),
              "*\n!.gitignore\n!MODEL.json\n")
        write(os.path.join(self.tree, "worker", "voice", "MODEL.json"), "the pin")
        write(os.path.join(self.tree, "worker", "describer", "MODEL.json"), "a newer pin")
        write(os.path.join(self.live, "worker", "describer", "MODEL.json"), "the pin of what is there")
        write(os.path.join(self.tree, "worker", "lib", "test_voice.py"),
              "import os, unittest\n"
              "D = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'voice')\n"
              "class T(unittest.TestCase):\n    def test_it(self):\n"
              "        self.assertTrue(os.path.exists(os.path.join(D, 'MODEL.json')))\n")
        self.commit("a voice")
        self.git("push", "-q", "origin", "vidangel-plan")
        write(os.path.join(self.tree, "worker", "voice", "speaker.onnx"), "weights")
        self.assertEqual(self.deploy(), 0, self.said)
        there = os.path.join(self.live, "worker")
        self.assertEqual(read(os.path.join(there, "voice", "MODEL.json")), "the pin")
        self.assertFalse(os.path.lexists(os.path.join(there, "voice", "speaker.onnx")))
        self.assertIn("fetch_voice.py", self.said)
        # One that is there keeps the pin its weights were fetched by.
        self.assertEqual(read(os.path.join(there, "describer", "MODEL.json")), "the pin of what is there")

    def test_the_suites_there_have_the_unit_that_will_be_installed(self):
        """2026-12-30: a test that starts the engine the way its unit says read deploy/expurgate.service, which is here and was
        not in the copy the suites run in there: every test passed here, one could not there, and nothing went."""
        self.film("new", extra="    def test_the_unit(self):\n        import os\n"
                               "        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
                               "        with open(os.path.join(here, 'deploy', 'expurgate.service')) as f:\n"
                               "            self.assertIn('[Service]', f.read())\n")
        self.commit("it reads the unit")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertEqual(self.deploy(), 0, self.said)
        self.assertIn("new", self.runs())
        self.assertFalse(os.path.exists(os.path.join(self.live, "deploy")), "for the suites alone")

    def test_a_test_file_for_another_machine_is_not_a_failure(self):
        """The first deploy after the suites were run a file at a time (2026-12-29): a file that says
        "Apple only" as it is imported is skipped by discovery and an error to a run by name."""
        write(os.path.join(self.tree, "worker", "lib", "test_other.py"),
              "import unittest\nraise unittest.SkipTest('another machine')\n")
        self.commit("for another machine")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertEqual(self.deploy(), 0, self.said)
        self.assertIn("new", self.runs())

    def test_a_suite_that_fails_here_sends_nothing(self):
        self.film("new", extra="    def test_broken(self):\n        self.fail('BROKEN HERE')\n")
        self.commit("broken")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("BROKEN HERE", self.said)
        self.unchanged()

    def test_a_test_file_that_does_not_import_is_a_failure(self):
        write(os.path.join(self.tree, "worker", "lib", "test_other.py"), "import nothing_like_it\n")
        self.commit("broken")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertNotEqual(self.deploy(), 0)
        self.unchanged()

    def suites(self):
        r = subprocess.run(["/bin/bash", os.path.join(self.tree, "deploy", "suites.sh")],
                           env=dict(os.environ, FAKE=self.fake), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=60)
        self.said = r.stdout.decode()
        return r.returncode

    def test_a_long_test_file_is_shared_out_and_every_test_of_it_runs_once(self):
        """Two files of whole small renders took four minutes, one test after another, when all the
        others had long finished (2026-12-29)."""
        many = "".join("    def test_%d(self):\n        open(os.environ['FAKE'] + '/ran', 'a').write("
                       "'%d %%d\\n' %% os.getpid())\n" % (n, n) for n in range(7))
        path = os.path.join(self.tree, "engine", "test_long.py")
        write(path, "# PARTS 3\nimport os, unittest\nclass T(unittest.TestCase):\n" + many)
        self.assertEqual(self.suites(), 0, self.said)
        self.assertIn("suites: 10 tests in 4 files, all pass", self.said)
        ran = [x.split() for x in read(os.path.join(self.fake, "ran")).splitlines()]
        self.assertEqual(sorted(n for n, _pid in ran), list("0123456"))
        self.assertEqual(len({pid for _n, pid in ran}), 3)
        write(path, read(path) + "    def test_9(self):\n        self.fail('IN A PART')\n")
        self.assertNotEqual(self.suites(), 0)
        self.assertIn("IN A PART", self.said)
        self.assertIn("-- FAILS: test_long", self.said)

    def test_what_a_test_leaves_behind_goes_with_the_suites(self):
        """/tmp is memory on the backend: 2,807 forgotten folders held 1.25 GB of it, and the local
        AI that lives in the same memory was stopped for lack of it (2026-12-28)."""
        write(os.path.join(self.tree, "engine", "test_messy.py"),
              "import os, tempfile, unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n"
              "        open(os.environ['FAKE'] + '/left', 'w').write(tempfile.mkdtemp())\n")
        self.assertEqual(self.suites(), 0, self.said)
        left = read(os.path.join(self.fake, "left"))
        self.assertFalse(os.path.exists(left), left)

    def test_a_long_test_file_that_does_not_import_is_a_failure_too(self):
        write(os.path.join(self.tree, "engine", "test_long.py"), "# PARTS 3\nimport nothing_like_it\n")
        self.assertNotEqual(self.suites(), 0)
        self.assertIn("nothing_like_it", self.said)

    def test_suites_that_never_started_are_not_a_pass(self):
        # The first version of suites.sh: xargs refused the lines, two tests ran, "all pass".
        write(os.path.join(self.fake, "bin", "xargs"), "#!/bin/bash\ncat >/dev/null\n", 0o755)
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("were started", self.said)
        self.unchanged()

    def test_the_list_of_packages_goes_too(self):
        """It said what the worker needs on a machine that had never been told (2026-12-29)."""
        write(os.path.join(self.tree, "worker", "requirements.txt"), "demucs==4.1.0\n")
        write(os.path.join(self.live, "worker", "requirements.txt"), "old\n")
        self.commit("a package")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertEqual(self.deploy(), 0, self.said)
        self.assertEqual(read(os.path.join(self.live, "worker", "requirements.txt")), "demucs==4.1.0\n")

    def test_an_engine_that_does_not_come_back_gets_its_old_list_back(self):
        write(os.path.join(self.tree, "worker", "requirements.txt"), "demucs==4.1.0\n")
        write(os.path.join(self.live, "worker", "requirements.txt"), "old\n")
        self.commit("a package")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.states("idle", "idle", "down")
        self.assertNotEqual(self.deploy(), 0)
        self.assertEqual(read(os.path.join(self.live, "worker", "requirements.txt")), "old\n")

    def test_its_suites_wait_there_while_somebody_talks_to_the_local_ai(self):
        """They ran beside it in the same memory, and it was stopped for lack of that (2026-12-28)."""
        procs = os.path.join(self.fake, "session")
        write(procs, "123\n")
        self.session, self.wait = procs, "2"
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("local AI", self.said)
        self.unchanged()
        write(procs, "")
        self.assertEqual(self.deploy(), 0, self.said)

    def test_its_suites_end_there_when_somebody_begins_to_talk_to_it_and_run_again_after(self):
        """Waiting for its end before they begin is not enough: they hold up to 4.9 GB, so a chat opened while they
        ran was refused, or its model was stopped in the middle of an answer (asked for by its chat, 2026-12-29)."""
        self.session, self.wait = os.path.join(self.fake, "session"), "60"
        ran = os.path.join(self.fake, "ran")
        self.film("new", extra="    def test_long(self):\n"
                               "        if 'CUDA_VISIBLE_DEVICES' in os.environ:\n"
                               "            import time\n"
                               "            first = not os.path.exists(%r)\n"
                               "            open(%r, 'a').write('x')\n"
                               "            if first:\n"
                               "                open(%r, 'w').write('123')\n"
                               "                time.sleep(60)\n"
                               "                open(%r, 'a').write('NOT ENDED')\n" % (ran, ran, self.session, ran))
        self.commit("a long one")
        self.git("push", "-q", "origin", "vidangel-plan")
        began, over = time.time(), []

        def chat():
            while not os.path.exists(self.session) and time.time() - began < 60:
                time.sleep(0.1)
            time.sleep(3)
            over.append(read(ran))
            os.unlink(self.session)
        t = threading.Thread(target=chat)
        t.start()
        code = self.deploy()
        t.join()
        self.assertEqual(code, 0, self.said)
        self.assertEqual((over, read(ran)), (["x"], "xx"), self.said)
        self.assertLess(time.time() - began, 50)
        self.assertIn("begin again", self.said)

    def test_a_film_running_there_stops_it(self):
        self.states("running")
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("film is running", self.said)
        self.unchanged()

    def test_a_suite_that_fails_there_leaves_what_runs_there_untouched(self):
        self.film("new", extra="    def test_only_there(self):\n"
                               "        self.assertNotIn('CUDA_VISIBLE_DEVICES', os.environ, 'ONLY THERE')\n")
        self.commit("fails on the backend")
        self.git("push", "-q", "origin", "vidangel-plan")
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("ONLY THERE", self.said)
        self.unchanged()
        self.assertEqual(self.restarts(), 0)

    def test_a_film_started_while_its_suites_ran_there_stops_it(self):
        self.states("idle", "running")
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("film", self.said)
        self.unchanged()
        self.assertEqual(self.restarts(), 0)

    def test_what_could_not_be_sent_changes_nothing(self):
        write(os.path.join(self.fake, "no-room"), "")
        self.assertNotEqual(self.deploy(), 0)
        self.unchanged()
        self.assertEqual(self.restarts(), 0)

    def test_an_engine_that_does_not_come_back_gets_its_old_code_back(self):
        self.states("idle", "idle", "down")
        self.assertNotEqual(self.deploy(), 0)
        self.unchanged()
        self.assertEqual(self.restarts(), 2)

    def test_what_runs_there_is_saved_whole_before_any_of_it_is_replaced(self):
        """The disk there filled up while the old code was being saved: the half that was saved was "put
        back", and what it lacked was deleted from the engine that was running (bug read 2026-12-29)."""
        write(os.path.join(self.fake, "no-room-for-the-old"), "")
        self.assertNotEqual(self.deploy(), 0)
        self.unchanged()
        self.assertFalse(os.path.exists(os.path.join(self.live, "engine", "half.py")))
        self.assertEqual(self.restarts(), 0, "nothing was changed, so there is nothing to restart")
        self.assertIn("could not be saved", self.said)
        self.assertEqual(os.listdir(os.path.join(self.fake, "backend", "discretion-backups")), [])

    def test_old_code_that_cannot_be_put_back_is_said(self):
        """It ended there without a word, on code that had not started."""
        write(os.path.join(self.fake, "no-way-back"), "")
        self.states("idle", "idle", "down")
        self.assertNotEqual(self.deploy(), 0)
        self.assertIn("COULD NOT BE PUT BACK", self.said)
        kept = os.listdir(os.path.join(self.fake, "backend", "discretion-backups"))
        self.assertTrue([k for k in kept if k.startswith("was-") and k in self.said], (kept, self.said))

    def test_an_engine_that_does_not_answer_may_be_making_a_film(self):
        """Ten seconds without an answer counted as "no engine there", and the restart that followed would
        have ended the film it was too busy with to answer."""
        for states in (["silent"], ["idle", "silent"]):
            self.states(*states)
            self.assertNotEqual(self.deploy(), 0, states)
            self.unchanged()
            self.assertEqual(self.restarts(), 0)
            self.assertIn("does not answer", self.said)

    def test_no_engine_and_one_that_does_not_answer_are_told_apart(self):
        ask = read(SCRIPT).split("<<'PY'", 1)[1].split("\n", 1)[1].split("\nPY\n", 1)[0]
        with socket.socket() as busy, socket.socket() as gone:
            for s in (busy, gone):
                s.bind(("127.0.0.1", 0))
            busy.listen(1)
            ports = busy.getsockname()[1], gone.getsockname()[1]
            gone.close()
            for port, want in zip(ports, ("silent", "down")):
                code = ask.replace(":8766/", ":%d/" % port).replace("timeout=10", "timeout=1")
                self.assertEqual(subprocess.check_output([sys.executable, "-c", code]).decode().strip(), want)

    def test_check_does_everything_here_and_nothing_there(self):
        self.assertEqual(self.deploy("--check"), 0, self.said)
        self.unchanged()
        self.assertEqual(self.restarts(), 0)

    def test_a_word_it_does_not_know_deploys_nothing(self):
        self.assertNotEqual(self.deploy("--chekc"), 0)
        self.unchanged()

    def test_status_says_what_runs_there_and_what_is_pushed(self):
        self.assertEqual(self.deploy("--status"), 0, self.said)
        self.assertIn("before", self.said)
        self.assertIn(self.git("rev-parse", "--short", "HEAD"), self.said)
        self.unchanged()


if __name__ == "__main__":
    unittest.main()
