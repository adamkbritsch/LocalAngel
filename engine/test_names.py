"""Every name one engine module takes from another exists there.

Live-caught 2026-12-28: `pass2.run` had called `render.count_hevc_frames` since 2026-09-24, a
function that was never written, on the one branch no test film takes (a source WITHOUT Dolby
Vision). Every suite was green; the first HDR10 film would have died there after its download
and its scan. A name is only looked up when its line runs, so this reads every module's source
and looks each one up now."""
import ast
import importlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def modules(folder):
    return sorted(n[:-3] for n in os.listdir(folder)
                  if n.endswith(".py") and not n.startswith("test_"))


def missing(folder, also=()):
    """[(file, line, 'module.attr')], sorted: every attribute of a sibling module (one in
    `folder`, or in a folder of `also`) that a file of `folder` names and that is not there."""
    local = set(modules(folder))
    for other in also:
        local |= set(modules(other))
    out = set()
    for name in modules(folder):
        path = os.path.join(folder, name + ".py")
        with open(path) as f:
            tree = ast.parse(f.read(), path)
        alias, rebound = {}, set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in local:
                        alias[a.asname or a.name] = a.name
            elif isinstance(node, ast.ImportFrom) and node.module in local and not node.level:
                mod = importlib.import_module(node.module)
                for a in node.names:
                    if a.name != "*" and not hasattr(mod, a.name):
                        out.add((name + ".py", node.lineno, "%s.%s" % (node.module, a.name)))
            # a name bound again in the file (a parameter, a loop variable) is not the module
            elif isinstance(node, (ast.FunctionDef, ast.Lambda)):
                args = node.args
                for a in args.args + args.kwonlyargs + [x for x in (args.vararg, args.kwarg) if x]:
                    rebound.add(a.arg)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                rebound.add(node.id)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in alias and node.value.id not in rebound
                    and isinstance(node.ctx, ast.Load)):
                mod = importlib.import_module(alias[node.value.id])
                if not hasattr(mod, node.attr):
                    out.add((name + ".py", node.lineno, "%s.%s" % (alias[node.value.id], node.attr)))
    return sorted(out)


class NameTests(unittest.TestCase):
    def test_every_name_taken_from_another_engine_module_is_there(self):
        self.assertEqual(missing(HERE), [])

    def test_the_dashboards_too(self):
        dash = os.path.join(HERE, "dashboard")
        sys.path.insert(0, dash)
        try:
            found = missing(dash, also=(HERE,))
        finally:
            sys.path.remove(dash)
        self.assertEqual(found, [])

    def test_it_sees_a_name_that_is_not_there(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        with open(os.path.join(d, "zz_a.py"), "w") as f:
            f.write("def real():\n    return 1\n")
        with open(os.path.join(d, "zz_b.py"), "w") as f:
            f.write("import zz_a\nimport zz_a as other\n\n\ndef go(x):\n"
                    "    return zz_a.real() + zz_a.never_written() + other.nor_this\n")
        sys.path.insert(0, d)
        try:
            self.assertEqual(missing(d), [("zz_b.py", 6, "zz_a.never_written"),
                                          ("zz_b.py", 6, "zz_a.nor_this")])
        finally:
            sys.path.remove(d)
            for n in ("zz_a", "zz_b"):
                sys.modules.pop(n, None)


if __name__ == "__main__":
    unittest.main()
