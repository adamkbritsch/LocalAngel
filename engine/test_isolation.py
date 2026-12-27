"""The engine as the APP runs it: `/usr/bin/python3 -I`, empty environment.

Every other suite imports the engine with the user site-packages visible, which is how a scan that
needed numpy passed every test and then died in production the first time the app ran the engine
isolated (2026-10-07, Drive (2011), after an hour of work). This suite spawns the real interpreter
with the real flags."""

import os
import sys
import unittest

import deps


class IsolatedEngineTests(unittest.TestCase):
    def test_every_scan_module_imports_under_the_production_flags(self):
        ok, detail = deps.check_isolated()
        self.assertTrue(ok, "%s\n  fix: %s" % (detail, " ".join(deps.install_command())))

    def test_without_the_dependency_directory_it_fails_loudly(self):
        """The check must be able to fail, or it proves nothing."""
        if sys.platform == "linux":
            self.skipTest("on Linux numpy is the service interpreter's own, not this directory's")
        ok, detail = deps.check_isolated(site="/nonexistent/engine-site")
        self.assertFalse(ok)
        self.assertIn("numpy", detail)

    def test_on_the_mac_the_interpreter_asked_is_the_apps_own(self):
        self.assertEqual(deps.engine_launch(platform="darwin"), [deps.PYTHON, "-I"])

    def test_on_linux_the_interpreter_asked_is_the_one_the_service_runs(self):
        """The Ally's engine runs on the worker venv's python with no -I. Asked about
        /usr/bin/python3 -I instead, the check called numpy missing on an engine that had just
        scanned a film with it (found 2026-12-27)."""
        self.assertEqual(deps.engine_launch(platform="linux", executable="/v/bin/python",
                                            isolated=False), ["/v/bin/python"])
        self.assertEqual(deps.engine_launch(platform="linux", executable="/v/bin/python",
                                            isolated=True), ["/v/bin/python", "-I"])
        argv = deps.isolated_import_command(["pass1"], "/e", site="/s", launch=["/v/bin/python"])
        self.assertEqual(argv[:2], ["/v/bin/python", "-c"])
        fix = deps.install_command(platform="linux", executable="/v/bin/python")
        self.assertEqual(fix[:5], ["uv", "pip", "install", "--python", "/v/bin/python"])

    def test_the_directory_is_appended_never_prepended(self):
        argv = deps.isolated_import_command(["pass1"], "/e", site="/s")
        self.assertEqual(argv[:2], [deps.PYTHON, "-I"])
        self.assertIn("sys.path.insert(0, '/e')", argv[3])
        self.assertIn("sys.path.append('/s')", argv[3])


if __name__ == "__main__":
    unittest.main()
