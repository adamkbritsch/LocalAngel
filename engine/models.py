"""Model registry and downloader. Nothing is vendored; everything is fetched on first run.

The repo is public and two of the artifacts are not ours to redistribute — nudenet's weights carry
`license=AGPL-3.0 License` and `author=Ultralytics` INSIDE their own ONNX metadata (read directly
off the file, 2026-09-22). So the app fetches on the user's machine and ships nothing.

Every entry pins a byte size AND a sha256. That is not belt-and-braces: live-caught 2026-09-22, the
official GitHub release asset for 640m.onnx returns **HTTP 200 with a 47,995-byte HTML sign-in
page** for an anonymous client — GitHub 302s release-asset downloads to
`github.com/login?return_to=...`. A downloader that trusted the status code would have written that
HTML to disk as a model and failed later, confusingly, inside onnxruntime with
"INVALID_PROTOBUF : Protobuf parsing failed". The size check caught it immediately.

Sources are tried in order. The HuggingFace mirror is listed FIRST for exactly that reason: it
serves anonymously and its content-length matches the official asset byte for byte. `gh` is a
fallback for a developer machine, not something a user is expected to have.
"""

import hashlib
import os
import shutil
import subprocess

MODELS_DIR = os.path.expanduser("~/discretion/worker/models")

# name -> (filename, bytes, sha256, [sources])
# A source is ("url", <url>) or ("gh", "<owner/repo>", "<tag>", "<asset>").
REGISTRY = {
    "nudenet-640m": (
        "640m.onnx", 103538690,
        "04fe3d77980780c1f8297dc6d7f942fd5b3abe6942a188f742a85241e4f634eb",
        [("url", "https://huggingface.co/zhangsongbo365/nudenet_onnx/resolve/main/640m.onnx"),
         ("gh", "notAI-tech/NudeNet", "v3.4-weights", "640m.onnx")],
    ),
    "ced-base": (
        "ced-base.onnx", 86870208,
        "1cb33c4300b6c52ae099a5af72058982e673ec79862855961b8b8c10eeaba74c",
        [("url", "https://huggingface.co/mispeech/ced-base/resolve/main/model.onnx")],
    ),
    "arcface-r100": (
        "arcfaceresnet100-8.onnx", 261036388,
        "f3a6bc281e72f88862f5748b53be3d76b3b48f8f1ab1f4a537941bdc4e1b01da",
        [("url", "https://huggingface.co/onnxmodelzoo/arcfaceresnet100-8/resolve/main/"
                 "arcfaceresnet100-8.onnx")],
    ),
    "whisper-large-v3-turbo": (
        "ggml-large-v3-turbo.bin", 1624555275,
        "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
        [("url", "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin")],
    ),
}

# 320n ships inside the nudenet wheel (12,150,158 bytes,
# sha256 c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f) and is never downloaded.
# Discretion does not use it: at 320x320 a letterboxed 2160p frame is a 12x downscale with ~44% of
# the tensor being black padding. 640m is the only detector model (user-dictated 2026-09-22).

CHUNK = 1 << 20


def model_path(name, models_dir=MODELS_DIR):
    """PURE-ish. Where `name` lives on disk. None for an unknown model."""
    entry = REGISTRY.get(name)
    return os.path.join(models_dir, entry[0]) if entry else None


def sha256_file(path, chunk=CHUNK):
    """Full content hash. Only ever run against a size-verified file, so the cost is paid once."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(chunk), b""):
                h.update(block)
    except OSError:
        return None
    return h.hexdigest()


def verify(name, models_dir=MODELS_DIR, deep=True):
    """(ok, reason). Size first (cheap, and the check that catches an HTML error page), then hash."""
    entry = REGISTRY.get(name)
    if not entry:
        return False, "unknown model %r" % name
    filename, want_size, want_sha, _sources = entry
    path = os.path.join(models_dir, filename)
    if not os.path.exists(path):
        return False, "not downloaded"
    size = os.path.getsize(path)
    if size != want_size:
        return False, ("size mismatch: %d bytes on disk, expected %d — a truncated download, or a "
                       "server that answered 200 with an error page" % (size, want_size))
    if not deep:
        return True, "size matches"
    got = sha256_file(path)
    if got != want_sha:
        return False, "sha256 mismatch: %s != %s" % (got, want_sha)
    return True, "verified %d bytes" % size


def build_curl_command(url, out_part):
    """PURE. Resumable, fails on an HTTP error rather than writing the error body.

    `-f` is what makes a 404 or 403 an error instead of a saved error page; it does NOT save us from
    a 200-with-HTML, which is why the size check exists. `-C -` resumes a partial `.part`."""
    return ["curl", "-fsSL", "--retry", "3", "-C", "-",
            "-A", "Discretion/0.1 (+model fetch)", "-o", out_part, url]


def build_gh_command(repo, tag, asset, dest_dir):
    """PURE. The authenticated fallback, for a developer machine that has `gh` logged in."""
    return ["gh", "release", "download", tag, "-R", repo, "-p", asset, "-D", dest_dir, "--clobber"]


def _publish(part, path):
    """Atomic: a hard kill mid-download must never leave a truncated file at the real path, because
    every later check would then have to re-verify instead of trusting presence."""
    os.replace(part, path)


def fetch(name, models_dir=MODELS_DIR, on_progress=None, timeout=3600):
    """Download `name` if it is not already verified. Returns (ok, reason).

    Tries each source in order and verifies each answer before it is put in place, so a mirror that
    serves the wrong bytes is rejected rather than cached."""
    entry = REGISTRY.get(name)
    if not entry:
        return False, "unknown model %r" % name
    filename, want_size, want_sha, sources = entry
    os.makedirs(models_dir, exist_ok=True)
    path = os.path.join(models_dir, filename)

    ok, why = verify(name, models_dir)
    if ok:
        return True, "already present (%s)" % why

    part = path + ".part"
    problems = []
    for src in sources:
        try:
            if src[0] == "url":
                cmd = build_curl_command(src[1], part)
            elif src[0] == "gh":
                if not shutil.which("gh"):
                    problems.append("gh not installed")
                    continue
                cmd = build_gh_command(src[1], src[2], src[3], models_dir)
            else:
                continue
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            if r.returncode != 0:
                problems.append("%s: %s" % (src[0], (r.stderr or "").strip()[:160]))
                continue
            if src[0] == "url":
                if not os.path.exists(part):
                    problems.append("url: nothing written")
                    continue
                got = os.path.getsize(part)
                if got != want_size:
                    # The GitHub sign-in page arrives exactly this way: 200, and 47,995 bytes.
                    problems.append("url: got %d bytes, expected %d (server answered 200 with the "
                                    "wrong body)" % (got, want_size))
                    os.remove(part)
                    continue
                if sha256_file(part) != want_sha:
                    # Asked before it is put in place: the quick look (deep=False) goes by the size.
                    problems.append("url: the right size and the wrong sha256")
                    os.remove(part)
                    continue
                _publish(part, path)
            ok, why = verify(name, models_dir)
            if ok:
                return True, why
            problems.append("%s: %s" % (src[0], why))
            if os.path.exists(path):
                os.remove(path)
        except (subprocess.SubprocessError, OSError) as e:
            problems.append("%s: %s" % (src[0], e))
    # What broke off stays, and the next try goes on from there (`-C -`). A part as long as the file or
    # longer cannot be gone on from.
    try:
        if os.path.getsize(part) >= want_size:
            os.remove(part)
    except OSError:
        pass
    return False, "all sources failed — " + "; ".join(problems)


def status(models_dir=MODELS_DIR, deep=False):
    """{name: (ok, reason)} for every registered model. `deep=False` skips hashing so the UI can
    poll it cheaply."""
    return {name: verify(name, models_dir, deep=deep) for name in REGISTRY}


def downloaded_bytes(name, models_dir=MODELS_DIR):
    """Bytes on disk for `name`, counting a partial download.

    The UI polls this for progress rather than parsing curl's output, because curl's \\r meter never
    reaches a line-buffered reader (the same reason Visionary's borders.py polls on-disk size)."""
    entry = REGISTRY.get(name)
    if not entry:
        return 0
    path = os.path.join(models_dir, entry[0])
    for p in (path, path + ".part"):
        try:
            return os.path.getsize(p)
        except OSError:
            continue
    return 0
