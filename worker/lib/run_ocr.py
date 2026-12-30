"""Worker entry point: read the text off subtitle bitmaps.

Same seam as run_embed.py — files on disk plus line markers on stdout.
Markers: PROGRESS <done>/<total>, OCR <path>, READER <name>, ERR <reason>.

Input: one or more manifests written by engine/pgs.write_pngs ({"track", "cues": [{"cue", "start_cs",
"end_cs", "images": [{"png", ...}]}]}). Output (--out): {"schema", "reader", "revision", "results":
[{"track", "cue", "start_cs", "end_cs", "text", "confidence"}], "failures": [...], "seconds"}. Lines
of one cue are joined top to bottom with a newline; a cue with several bitmaps is read bitmap by
bitmap in the order the manifest gives (top to bottom).

TWO READERS, ONE A PLATFORM (`pick`). The Mac reads with Apple's Vision. Linux (the Ally, which is
the backend) reads with Tesseract's own library, loaded where the system keeps it: nothing is
installed for it and nothing is vendored. Live-caught 2026-12-27: this file imported Vision at the
top, so on the Ally it died on its first line, the scan said "0 subtitle line(s)" for every film,
and the subtitle cross-check and the film's own captions quietly ran on the transcript alone.

Vision, measured 2026-10-07 on Drive (2011)'s PGS: 48 ms an image warm, every sampled line read
correctly at confidence 1.0, and language correction ON changed no line against OFF — including
lines carrying profanity. Correction stays on (it repairs "l've"-style misreads), and the lexicon's
forms are passed as CUSTOM WORDS so the corrector can never "fix" a listed word into an innocent one.

Tesseract, measured 2026-12-27 on the same 1,348 bitmaps against Vision's reading of them: see
TesseractReader. It has no corrector to protect a word from, so the custom words are not used there.
"""

import argparse
import ctypes
import ctypes.util
import json
import os
import sys
import time

REVISION = 3

VISION, TESSERACT = "vision", "tesseract"
READERS = (VISION, TESSERACT)


def pick(platform=None, forced=None):
    """PURE. Which reader this machine uses: Vision on macOS, Tesseract anywhere else. `forced`
    (--reader) is for reading the same bitmaps both ways on one machine."""
    if forced:
        if forced not in READERS:
            raise ValueError("no reader called %r (have %s)" % (forced, ", ".join(READERS)))
        return forced
    return VISION if (platform or sys.platform) == "darwin" else TESSERACT


def tidy(text):
    """PURE. Tesseract's raw text -> its lines, top to bottom, blank ones dropped.

    A SUBTITLE HAS NO UPRIGHT BAR IN IT, so every one is the capital I it was read from.
    MEASURED 2026-12-27 on Drive (2011): of the 243 cues Tesseract read differently from
    Vision, nearly all were an italic "I" that came back as "|" ("| drive.")."""
    return [ln.strip().replace("|", "I") for ln in str(text or "").splitlines() if ln.strip()]


class VisionReader(object):
    name = VISION

    def __init__(self, custom_words=None, revision=REVISION):
        import Quartz
        import Vision
        from Foundation import NSURL
        self._quartz, self._vision, self._url = Quartz, Vision, NSURL
        supported = []
        try:
            supported = list(Vision.VNRecognizeTextRequest.supportedRevisions())
        except Exception:  # noqa: BLE001 — an OS that cannot say is tried, not refused
            pass
        if supported and revision not in supported:
            raise RuntimeError("revision %d unsupported on this OS (has %s)" % (revision, supported))
        self.revision = revision
        self.version = "Vision text recognition, revision %d" % revision
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRevision_(revision)
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setRecognitionLanguages_(["en-US"])
        req.setUsesLanguageCorrection_(True)
        if custom_words:
            req.setCustomWords_(list(custom_words))
        self._req = req

    def read(self, path):
        """(lines top-to-bottom, mean confidence) for one image."""
        Quartz, Vision, req = self._quartz, self._vision, self._req
        src = Quartz.CGImageSourceCreateWithURL(self._url.fileURLWithPath_(path), None)
        if src is None:
            raise IOError("unreadable image")
        cg = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise IOError(str(err))
        rows = []
        for obs in (req.results() or []):
            cand = obs.topCandidates_(1)
            if not cand:
                continue
            top = cand[0]
            rows.append((-float(obs.boundingBox().origin.y), str(top.string()), float(top.confidence())))
        rows.sort()                       # Vision's origin is bottom-left: higher y is higher on screen
        lines = [r[1] for r in rows]
        conf = sum(r[2] for r in rows) / len(rows) if rows else 0.0
        return lines, conf

    def close(self):
        pass


# Where else Tesseract's library lives: the system's own name for it, then Homebrew's folders,
# which ctypes does not search on its own (on a Mac only ever reached with --reader tesseract,
# to read the same bitmaps both ways).
_TESSERACT_ELSEWHERE = ("libtesseract.so.5", "/home/linuxbrew/.linuxbrew/lib/libtesseract.so.5",
                        "/opt/homebrew/lib/libtesseract.5.dylib",
                        "/usr/local/lib/libtesseract.5.dylib")

PSM_SINGLE_BLOCK = 6        # tesseract's PageSegMode: "a single uniform block of text"


def load_tesseract(path=None):
    """Tesseract's C library (its capi.h), with the handful of calls used here typed. Raises
    OSError when the machine has none."""
    names = [path] if path else [ctypes.util.find_library("tesseract")] + list(_TESSERACT_ELSEWHERE)
    lib, tried = None, []
    for n in names:
        if not n:
            continue
        try:
            lib = ctypes.CDLL(n)
            break
        except OSError as e:
            tried.append("%s (%s)" % (n, str(e)[:60]))
    if lib is None:
        raise OSError("Tesseract's library is not on this machine: tried %s" % ("; ".join(tried) or "nothing"))
    vp, cp, ci = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    for name, args, res in (
            ("TessVersion", [], cp),
            ("TessBaseAPICreate", [], vp),
            ("TessBaseAPIInit3", [vp, cp, cp], ci),
            ("TessBaseAPISetVariable", [vp, cp, cp], ci),
            ("TessBaseAPISetPageSegMode", [vp, ci], None),
            ("TessBaseAPISetImage", [vp, cp, ci, ci, ci, ci], None),
            ("TessBaseAPISetSourceResolution", [vp, ci], None),
            ("TessBaseAPIGetUTF8Text", [vp], vp),      # a pointer WE must free, so never c_char_p
            ("TessBaseAPIMeanTextConf", [vp], ci),
            ("TessDeleteText", [vp], None),
            ("TessBaseAPIEnd", [vp], None),
            ("TessBaseAPIDelete", [vp], None)):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, res
    return lib


class TesseractReader(object):
    """Tesseract's LSTM reader through its own library.

    WHAT A SUBTITLE BITMAP NEEDS FIRST (`prepare`). pgs.write_pngs writes mid-grey text with a
    paler outline, cropped to the ink. Tesseract wants ink that is black, an edge it can find
    and white around it, so the picture is stretched to full contrast and given a white border.
    """
    name = TESSERACT
    BORDER = 20
    PPI = 150

    def __init__(self, custom_words=None, lib=None, language="eng", datapath=None):
        self._lib = lib if lib is not None else load_tesseract()
        self.version = "Tesseract %s" % (self._lib.TessVersion() or b"?").decode("ascii", "replace")
        self.revision = self.version
        self._h = self._lib.TessBaseAPICreate()
        if not self._h:
            raise OSError("Tesseract could not be started")
        # Its warnings ("Estimating resolution as ...") go to stderr, which the engine reads for
        # markers line by line: send them nowhere.
        self._lib.TessBaseAPISetVariable(self._h, b"debug_file", os.devnull.encode())
        data = datapath.encode() if datapath else None
        if self._lib.TessBaseAPIInit3(self._h, data, language.encode()) != 0:
            self._lib.TessBaseAPIDelete(self._h)
            self._h = None
            raise OSError("Tesseract has no %r language data on this machine" % language)
        self._lib.TessBaseAPISetPageSegMode(self._h, PSM_SINGLE_BLOCK)

    @classmethod
    def prepare(cls, im):
        """A PIL image -> (bytes, width, height) of 8-bit grey: full contrast, white all round."""
        from PIL import ImageOps
        g = ImageOps.autocontrast(im.convert("L"))
        g = ImageOps.expand(g, border=cls.BORDER, fill=255)
        return g.tobytes(), g.size[0], g.size[1]

    def read(self, path):
        from PIL import Image
        with Image.open(path) as im:
            data, w, h = self.prepare(im)
        lib = self._lib
        lib.TessBaseAPISetImage(self._h, data, w, h, 1, w)
        lib.TessBaseAPISetSourceResolution(self._h, self.PPI)
        ptr = lib.TessBaseAPIGetUTF8Text(self._h)
        if not ptr:
            raise IOError("Tesseract returned nothing")
        try:
            text = ctypes.string_at(ptr).decode("utf-8", "replace")
        finally:
            lib.TessDeleteText(ptr)
        lines = tidy(text)
        conf = max(0, lib.TessBaseAPIMeanTextConf(self._h)) / 100.0 if lines else 0.0
        return lines, conf

    def close(self):
        if self._h:
            self._lib.TessBaseAPIEnd(self._h)
            self._lib.TessBaseAPIDelete(self._h)
            self._h = None


def open_reader(name, custom_words=None, revision=REVISION):
    if name == VISION:
        return VisionReader(custom_words, revision)
    return TesseractReader(custom_words)


def main(argv=None):
    ap = argparse.ArgumentParser(description="LocalAngel subtitle OCR worker")
    ap.add_argument("--manifest", action="append")
    ap.add_argument("--out")
    ap.add_argument("--custom-words", default=None, help="a JSON list of words the corrector keeps")
    ap.add_argument("--revision", type=int, default=REVISION)
    ap.add_argument("--reader", default=None, choices=READERS,
                    help="read with this one instead of the platform's own")
    ap.add_argument("--probe", action="store_true",
                    help="start the reader, say which it is, read nothing")
    a = ap.parse_args(argv)
    if not a.probe and not (a.manifest and a.out):
        ap.error("--manifest and --out are required")

    custom = []
    if a.custom_words:
        try:
            with open(a.custom_words) as f:
                custom = [str(w) for w in json.load(f)]
        except (OSError, ValueError) as e:
            print("ERR custom words unreadable: %s" % e, flush=True)
            return 1
    name = pick(forced=a.reader)
    try:
        reader = open_reader(name, custom, a.revision)
    except Exception as e:  # noqa: BLE001 — no reader is a reason on one line, never a traceback
        print("ERR no subtitle reader (%s): %s" % (name, str(e)[:300]), flush=True)
        return 1
    print("READER %s" % reader.version, flush=True)
    if a.probe:
        reader.close()
        return 0

    jobs = []
    for mpath in a.manifest:
        try:
            with open(mpath) as f:
                m = json.load(f)
        except (OSError, ValueError) as e:
            print("ERR manifest unreadable: %s: %s" % (mpath, e), flush=True)
            return 1
        for c in m.get("cues") or []:
            jobs.append((m.get("track"), c))

    t0 = time.time()
    results, failures = [], []
    total = len(jobs)
    for k, (track, c) in enumerate(jobs, 1):
        texts, confs = [], []
        for img in c.get("images") or []:
            try:
                lines, conf = reader.read(img["png"])
            except Exception as e:  # noqa: BLE001 — one bad image is a failure, not a dead worker
                failures.append({"png": img.get("png"), "error": str(e)[:200]})
                continue
            texts.extend(lines)
            if lines:
                confs.append(conf)
        results.append({"track": track, "cue": c.get("cue"), "start_cs": c.get("start_cs"),
                        "end_cs": c.get("end_cs"), "text": "\n".join(texts),
                        "confidence": round(sum(confs) / len(confs), 3) if confs else 0.0})
        if k % 25 == 0 or k == total:
            print("PROGRESS %d/%d" % (k, total), flush=True)
    reader.close()
    if failures and len(failures) == sum(len(c.get("images") or []) for _track, c in jobs):
        # Not "0 subtitle lines": the engine keeps that as an answer (subtitles.was_read).
        print("ERR none of the %d subtitle pictures could be read: %s"
              % (len(failures), failures[0]["error"]), flush=True)
        return 1

    tmp = a.out + ".part"
    with open(tmp, "w") as f:
        json.dump({"schema": 1, "reader": reader.version, "revision": reader.revision,
                   "custom_words": len(custom) if name == VISION else 0,
                   "results": results, "failures": failures,
                   "seconds": round(time.time() - t0, 1)}, f)
    os.replace(tmp, a.out)
    print("OCR %s" % a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
