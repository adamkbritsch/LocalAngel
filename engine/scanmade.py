"""What a film's map was made from, written on the map, and whether that is still what there is.

Every slow step of a scan is kept with what it was made from (resume.py) and made again when that changed.
The finished map said nothing of the kind: a film scanned and waiting for its render was rendered as it lay
there, whatever a deploy or a new word list had changed meanwhile (2026-12-29: a word added to the ones nobody
had marked, thirteen minutes after the scan, and the film on its way to an edition with that word in it). A map
that is out of date goes through its scan again (runners._run_pass2), where every step that still holds is
taken as it is.

`made_from` on a map: a checksum of the CODE that decides what is in it (the text of pass1 and of everything it
imports, and of the workers a scan runs), of the word list and of the film's own words nobody marked.
Checksums and not numbers somebody has to raise: a number is forgotten. What it costs is a needless scan
of a film that waited across a deploy, some minutes, for a change that did not touch it."""
import ast
import hashlib
import os

import unmarked as unmarked_mod

HERE = os.path.dirname(os.path.abspath(__file__))
WORKERS = os.path.join(os.path.dirname(HERE), "worker", "lib")
WORDS = os.path.expanduser("~/.expurgate/lexicon.json")

# The workers a scan runs, and those that only a render does (test_scanmade: a new one is in one of the two).
SCANNERS = ("run_align", "run_audio", "run_describe", "run_detect", "run_embed", "run_faces", "run_follow", "run_ocr")
# What the code reads beside itself and decides by, no module: the weights of the judge of single sentences (judge.py).
BESIDE = ("judge.json",)
OTHER_WORKERS = ("run_caption", "run_fill", "run_shield", "run_voice")

_CODE = [None]


def _imported(path, folder):
    """The modules of `folder` that the file at `path` imports, wherever in it."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    return [n for n in names if os.path.isfile(os.path.join(folder, n + ".py"))]


def _with_imports(names, folder):
    seen, todo = set(), list(names)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(_imported(os.path.join(folder, name + ".py"), folder))
    return [os.path.join(folder, n + ".py") for n in sorted(seen)]


def files():
    """Every file whose text decides what a scan writes on a map."""
    return _with_imports(("pass1",), HERE) + [os.path.join(HERE, n) for n in BESIDE] + _with_imports(SCANNERS, WORKERS)


def code_of(paths):
    h = hashlib.sha256()
    for path in paths:
        with open(path, "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()[:20]


def code_mark():
    """Of the code as it was when this process first asked: a file changed on the disk later is not what runs."""
    if _CODE[0] is None:
        _CODE[0] = code_of(files())
    return _CODE[0]


def _file(path):
    """A checksum of a file, "" where there is none. One that cannot be read is never the same twice over."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:20]
    except FileNotFoundError:
        return ""
    except OSError as e:
        return "unreadable: %s" % e


def mark(fingerprint, words=None, unmarked=None, code=code_mark):
    """What a scan that begins now is made from. Taken BEFORE the lists are read."""
    return {"code": code(), "words": _file(words or WORDS),
            "unmarked": _file(unmarked_mod._path(fingerprint, unmarked))}


SAID = (("code", "the engine has changed since its scan"), ("words", "the word list has changed since its scan"),
        ("unmarked", "the words nobody marked in it have changed since its scan"))


def older(sm, words=None, unmarked=None, code=code_mark):
    """Why this map is not what a scan would make today, or "" when it is."""
    was = sm.get("made_from")
    if not isinstance(was, dict):
        return "its map does not say what it was made from"
    now = mark(sm.get("fingerprint"), words, unmarked, code)
    return "; ".join(said for key, said in SAID if was.get(key) != now[key])
