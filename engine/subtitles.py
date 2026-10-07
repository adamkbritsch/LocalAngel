"""Cross-reference the language pass with the film's subtitles.

User-dictated 2026-10-07: "the pipeline should naturally check the language the way it does now, but
then cross reference that with the subtitles, that way we know where specific words are, while making
sure we don't miss certain words".

The audio transcript stays the primary signal; the subtitles are a second, independent reading of the
same dialogue on the same clock (pass1's WAV is pinned to container time 0, and tracks are extracted
with -copyts). For every listed word the subtitles carry:

  - HEARD AND READ: the transcript has the same word (same lexicon entry) in or near that cue. The
    moment keeps the transcript's word-level timing — the precise "where" — and records the cue.
  - READ, NOT HEARD: a word the transcript missed. It becomes a moment of its own, placed by aligning
    the cue's words against the transcript's around it (and, in pass1, refined by re-transcribing that
    window with the cue as a prompt). Measured on Drive (2011): 3 of 8 sampled cues carrying listed
    words had a word the transcript did not.

Words heard but not in the subtitles are left exactly as they are: ordinary subtitles routinely clean
up dialogue, so their silence proves nothing.

Everything here is pure Python on the standard library (the engine runs isolated); the OCR of image
subtitles happens in the worker (worker/lib/run_ocr.py) and arrives here as text.
"""

import difflib
import json
import os
import re

TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")
IMAGE_CODECS = ("hdmv_pgs_subtitle",)
# Cue edges are loose against the words they carry: measured on Drive, a cue's first word started up
# to 1.41 s before the cue and its last word ended up to 1.02 s after. 1.5 s either side covers both.
WINDOW_CS = 150
# A word read but not heard, with no anchor to interpolate from, is given this long.
EST_WORD_CS = 40
# Hits on two tracks (plain and SDH) for the same word within this are one hit.
DEDUPE_CS = 150


# ---- which tracks ---------------------------------------------------------------------------------

def _tag(stream, key):
    return str(((stream.get("tags") or {}).get(key)) or "")


def pick_tracks(streams):
    """PURE. The English subtitle tracks worth reading, as [{index, codec, kind, role, title}].

    Every full English track is used — plain AND SDH, because SDH is usually closer to verbatim and a
    plain track sometimes catches a line the SDH one paraphrased. FORCED tracks are skipped (they only
    carry the foreign-language lines), and so are commentary tracks. VobSub and anything unknown are
    reported with kind "unsupported" so the reason is visible rather than silent."""
    out = []
    for s in streams or []:
        if s.get("codec_type") not in (None, "subtitle"):
            continue
        lang = _tag(s, "language").lower()
        if lang not in ("eng", "en", "en-us", "en-gb"):
            continue
        title = _tag(s, "title")
        disp = s.get("disposition") or {}
        tl = title.lower()
        if disp.get("forced") or "forced" in tl or "commentary" in tl or disp.get("comment"):
            continue
        codec = str(s.get("codec_name") or "")
        if codec in TEXT_CODECS:
            kind = "text"
        elif codec in IMAGE_CODECS:
            kind = "pgs"
        else:
            kind = "unsupported"
        role = "sdh" if (disp.get("hearing_impaired") or "sdh" in tl or "hearing" in tl) else "full"
        out.append({"index": int(s.get("index")), "codec": codec, "kind": kind, "role": role,
                    "title": title})
    return out


def build_extract_command(ffmpeg, src, track, out_path):
    """PURE. ffmpeg argv extracting one subtitle stream.

    -copyts keeps the cue times on the container clock — the same clock as pass1's WAV. Without it
    ffmpeg shifts every cue by the input's start_time (measured: 1.000 s on a test file)."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-copyts", "-i", src,
           "-map", "0:%d" % int(track["index"])]
    if track["kind"] == "pgs":
        cmd += ["-c", "copy", "-f", "sup"]
    else:
        cmd += ["-c:s", "srt", "-f", "srt"]      # ass/ssa/mov_text/webvtt all convert to SRT
    return cmd + [out_path]


# ---- sidecar files ------------------------------------------------------------------------------

SIDECAR_EXT = (".srt",)
_SIDECAR_LANG = re.compile(r"\.(en|eng|english)(\.(sdh|cc|hi))?$", re.I)


def match_sidecars(film_name, names):
    """PURE. Sidecar subtitle files for `film_name` among a directory's file names, as
    [(name, role)]. Plex naming: Film.srt, Film.en.srt, Film.eng.sdh.srt — forced ones are skipped."""
    stem = os.path.splitext(film_name)[0]
    out = []
    for n in names or []:
        base, ext = os.path.splitext(n)
        if ext.lower() not in SIDECAR_EXT or not base.startswith(stem):
            continue
        tail = base[len(stem):]
        if "forced" in tail.lower():
            continue
        if tail == "" or _SIDECAR_LANG.search(tail):
            role = "sdh" if re.search(r"\.(sdh|cc|hi)$", tail, re.I) else "full"
            out.append((n, role))
    return out


# ---- reading cues ---------------------------------------------------------------------------------

_SRT_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})")


def _cs(m):
    h, mi, s, frac = m.groups()
    return (int(h) * 3600 + int(mi) * 60 + int(s)) * 100 + int(frac.ljust(3, "0")[:3]) // 10


def parse_srt(text):
    """PURE. SRT text -> [{start_cs, end_cs, text}] in file order. Tolerant of a missing index line,
    '.' for ',' and a BOM; markup (<i>, {\\an8}) is removed."""
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", (text or "").lstrip("﻿")):
        lines = [l for l in block.splitlines() if l.strip()]
        for k, l in enumerate(lines):
            if "-->" in l:
                a, b = l.split("-->", 1)
                ma, mb = _SRT_TIME.search(a), _SRT_TIME.search(b)
                if not (ma and mb):
                    break
                body = "\n".join(lines[k + 1:])
                body = re.sub(r"<[^>]+>|\{[^}]*\}", "", body)
                out.append({"start_cs": _cs(ma), "end_cs": _cs(mb), "text": body})
                break
    return out


_ANNOT = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_SPEAKER = re.compile(r"^\s*[A-Z][A-Z0-9 .'\-]{1,30}:\s*")


def clean(text):
    """PURE. Cue text -> what was SAID: SDH annotations ([door slams], (laughs)), speaker labels
    ("DRIVER:"), dialogue dashes and music marks removed; sung words (inside the notes) are KEPT —
    Whisper is weakest on lyrics, which is exactly where the subtitles help. Common OCR misreads of
    a capital I ("l've", "|") are repaired."""
    out = []
    for line in (text or "").splitlines():
        line = _ANNOT.sub(" ", line)
        line = _SPEAKER.sub(" ", line)
        line = re.sub(r"^\s*[-–—]\s*", " ", line)
        line = line.replace("♪", " ").replace("#", " ").replace("|", "I")
        line = re.sub(r"\bl(?=['’](ve|ll|m|d)\b)", "I", line)
        line = re.sub(r"(?<![\w'])l(?=\s)", "I", line)
        out.append(line)
    return " ".join(" ".join(out).split())


_TOKEN = re.compile(r"[A-Za-z0-9*#@$%]+(?:['’\-][A-Za-z0-9*#@$%]+)*")


def tokens(text):
    """PURE. Words of cleaned cue text, masks kept ("f***"), apostrophes and hyphens inside a word kept."""
    return _TOKEN.findall(text or "")


# ---- the cross-reference --------------------------------------------------------------------------

def _norm(w, lexicon_mod):
    return lexicon_mod.normalize(w)


# A transcript word longer than this has impossible DTW timing (asr.MAX_WORD_CS, the cap every mute
# already applies) and must not anchor an estimate: on Drive one such word started 11 s before the cue
# it ran into and dragged an estimate 13 s out of its own line.
ANCHOR_MAX_CS = 250


def _anchors(cue_toks, words, idxs, lexicon_mod):
    """{cue token index: transcript word index} for the runs where the two readings agree. Words with
    impossible timing take part in the alignment (so the rest still lines up) but anchor nothing."""
    a = [_norm(t, lexicon_mod) for t in cue_toks]
    b = [_norm(words[i].get("text"), lexicon_mod) for i in idxs]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            w = words[idxs[blk.b + k]]
            if a[blk.a + k] and float(w["end_cs"]) - float(w["start_cs"]) <= ANCHOR_MAX_CS:
                out[blk.a + k] = idxs[blk.b + k]
    return out


def _estimate(k, cue, cue_toks, anchors, words):
    """(start_cs, end_cs, how) for cue token k, which the transcript did not carry — never outside the
    cue it was read in (give or take the loose cue edges)."""
    s, e, how = _estimate_raw(k, cue, cue_toks, anchors, words)
    lo, hi = float(cue["start_cs"]) - 50, float(cue["end_cs"])
    if s < lo or s > hi:
        width = max(EST_WORD_CS, e - s)
        s = min(max(s, lo), hi - EST_WORD_CS)
        e = s + width
    return s, e, how


def _estimate_raw(k, cue, cue_toks, anchors, words):
    before = [j for j in anchors if j < k]
    after = [j for j in anchors if j > k]
    if before and after:
        j1, j2 = max(before), min(after)
        w1, w2 = words[anchors[j1]], words[anchors[j2]]
        lo, hi = float(w1["end_cs"]), float(w2["start_cs"])
        if hi < lo:
            hi = lo
        step = (hi - lo) / (j2 - j1)
        s = lo + step * (k - j1 - 1)
        return s, max(s + EST_WORD_CS, s + step), "between heard words"
    if before:
        j1 = max(before)
        s = float(words[anchors[j1]]["end_cs"]) + 10 + 30 * (k - j1 - 1)
        return s, s + EST_WORD_CS, "after a heard word"
    if after:
        j2 = min(after)
        e = float(words[anchors[j2]]["start_cs"]) - 10 - 30 * (j2 - k - 1)
        return e - EST_WORD_CS, e, "before a heard word"
    # No anchor at all: proportional by position within the cue.
    span = max(1.0, float(cue["end_cs"]) - float(cue["start_cs"]))
    n = max(1, len(cue_toks))
    s = float(cue["start_cs"]) + span * k / n
    return s, min(float(cue["end_cs"]), s + max(EST_WORD_CS, span / n)), "position in the subtitle"


def cross_reference(words, cues, lx, lexicon_mod, tier="PG"):
    """PURE. The two readings compared, for every listed word the subtitles carry at this tier.

    Returns {"corroborated": {word index: cue dict}, "read_only": [hit], "stats": {...}}, where a hit is
    {text, base, category, severity, start_cs, end_cs, how, cue: {track, role, start_cs, end_cs, text}}.
    `lx` is a lexicon.Lexicon; its match_any covers censored forms such as "f***"."""
    thresholds = lexicon_mod.TIERS.get(tier) or lexicon_mod.TIERS["PG"]
    corroborated, read_only = {}, []
    n_flagged = 0
    words = words or []
    for cue in sorted(cues or [], key=lambda c: c["start_cs"]):
        if cue.get("end_cs") is None:
            cue = dict(cue, end_cs=cue["start_cs"] + 300)
        toks = tokens(clean(cue.get("text")))
        if not toks:
            continue
        lo, hi = cue["start_cs"] - WINDOW_CS, cue["end_cs"] + WINDOW_CS
        idxs = [i for i, w in enumerate(words)
                if float(w["end_cs"]) >= lo and float(w["start_cs"]) <= hi]
        anchors = _anchors(toks, words, idxs, lexicon_mod) if idxs else {}
        for k, t in enumerate(toks):
            hit = lx.match_any(t)
            if not hit:
                continue
            cat, sev, base = hit[0], hit[1], hit[2]
            floor = thresholds.get(cat)
            if floor is None or sev < floor:
                continue
            n_flagged += 1
            cue_ref = {"track": cue.get("track"), "role": cue.get("role"),
                       "start_cs": cue["start_cs"], "end_cs": cue["end_cs"],
                       "text": clean(cue.get("text"))[:300]}
            # Heard as this very word (the alignment paired them)?
            j = anchors.get(k)
            if j is None:
                # Or heard as another form of the same entry nearby ("fuckin" against "fucking").
                est = _estimate(k, cue, toks, anchors, words)[0]
                same = [i for i in idxs if (lx.match(words[i].get("text")) or (None, None, None))[2] == base]
                if same:
                    j = min(same, key=lambda i: abs(float(words[i]["start_cs"]) - est))
            if j is not None:
                corroborated.setdefault(j, cue_ref)
                continue
            s, e, how = _estimate(k, cue, toks, anchors, words)
            read_only.append({"text": t, "base": base, "category": cat, "severity": int(sev),
                              "start_cs": round(s, 1), "end_cs": round(e, 1), "how": how,
                              "censored": bool(len(hit) > 3 and hit[3]), "cue": cue_ref})
    # The same line on two tracks is one word.
    read_only.sort(key=lambda h: h["start_cs"])
    kept = []
    for h in read_only:
        if kept and kept[-1]["base"] == h["base"] and h["start_cs"] - kept[-1]["start_cs"] <= DEDUPE_CS:
            continue
        kept.append(h)
    return {"corroborated": corroborated, "read_only": kept,
            "stats": {"cues": len(cues or []), "flagged_in_subtitles": n_flagged,
                      "corroborated": len(corroborated), "read_only": len(kept)}}


REFINE_PAD_CS = 100        # heard with a second either side of the cue
REFINE_MAX = 60            # windows per film; beyond this the estimates stand


def refine(read_only, wav, work_prefix, lx, transcribe, abort=None, limit=REFINE_MAX):
    """Pin down each word read but not heard by hearing its cue again — a few seconds of the film's
    WAV, primed with the cue's own text, with the decoder's context reset. When the re-hearing carries
    the same lexicon entry, the hit takes that word's DTW timing (the same timing every other mute is
    cut from) and is marked `refined`; otherwise its estimate stands and it goes to review as such.
    One window per cue, shared by every hit in it. Mutates and returns `read_only`."""
    by_cue = {}
    for h in read_only:
        c = h["cue"]
        by_cue.setdefault((c["start_cs"], c["end_cs"], c["text"]), []).append(h)
    for n, ((a, b, text), hits) in enumerate(sorted(by_cue.items())[:limit]):
        if abort is not None and abort.is_set():
            break
        got, _why = transcribe(wav, a - REFINE_PAD_CS, b + REFINE_PAD_CS,
                               "%s.cue%03d" % (work_prefix, n), prompt=text, max_context=0, abort=abort)
        for h in hits:
            same = [w for w in (got or [])
                    if (lx.match_any(w.get("text")) or (None, None, None))[2] == h["base"]]
            if same:
                w = min(same, key=lambda x: abs(float(x["start_cs"]) - h["start_cs"]))
                h["start_cs"], h["end_cs"] = round(float(w["start_cs"]), 1), round(float(w["end_cs"]), 1)
                h["how"] = "heard again with the subtitle line"
                h["refined"] = True
                h["prob"] = float(w.get("prob") or 0.0)
            else:
                h["refined"] = False
    return read_only


def corroborates(seg_text, seg_from_cs, seg_to_cs, cues, lexicon_mod, need=0.6):
    """PURE. Does a subtitle cue overlapping this transcript segment say the same thing? Used to KEEP a
    segment the loop filter would drop: a repeated line the subtitles also carry was really said."""
    seg = [lexicon_mod.normalize(t) for t in tokens(seg_text)]
    seg = [t for t in seg if t]
    if not seg:
        return False
    for c in cues or []:
        end = c["end_cs"] if c.get("end_cs") is not None else c["start_cs"] + 300
        if end + WINDOW_CS < seg_from_cs or c["start_cs"] - WINDOW_CS > seg_to_cs:
            continue
        cue = {lexicon_mod.normalize(t) for t in tokens(clean(c.get("text")))}
        if sum(1 for t in seg if t in cue) >= need * len(seg):
            return True
    return False


def flagged_with_sources(words, xref, lx, tier="PG"):
    """PURE. lexicon.flagged() rows for the HEARD words — each marked heard-and-read when a cue agreed —
    plus a row for every word READ but not heard, ready for moments.language_moments. A read-only row
    has index None and a word built from the hit: its refined (or estimated) times, and the cue."""
    corr = (xref or {}).get("corroborated") or {}
    out = []
    for row in lx.flagged(words, tier):
        i, w = row[0], dict(row[1])
        cue = corr.get(i) if i in corr else corr.get(str(i))
        w["sources"] = ["asr", "subtitle"] if cue else ["asr"]
        if cue:
            w["subtitle"] = dict(cue, agreed=True)
        out.append((i, w) + tuple(row[2:]))
    for h in (xref or {}).get("read_only") or []:
        refined = bool(h.get("refined"))
        w = {"text": h["text"], "start_cs": h["start_cs"], "end_cs": h["end_cs"],
             "prob": float(h.get("prob") or (0.5 if refined else 0.3)),
             "sources": ["subtitle"],
             "subtitle": dict(h["cue"], how=h.get("how"), refined=refined,
                              censored=bool(h.get("censored")), agreed=False)}
        out.append((None, w, h["category"], int(h["severity"])))
    return out


def carry_refined(read_only, previous):
    """PURE. Re-derived hits take the timing an earlier pass1 RE-HEARD for the same word in the same
    cue — regroup has no audio, and an estimate must not replace a measurement."""
    done = {(p["base"], p["cue"]["start_cs"]): p for p in previous or [] if p.get("refined")}
    for h in read_only or []:
        p = done.get((h["base"], h["cue"]["start_cs"]))
        if p:
            h.update(start_cs=p["start_cs"], end_cs=p["end_cs"], how=p.get("how"), refined=True,
                     prob=p.get("prob"))
    return read_only


# ---- reading a film's subtitles (pass1, while the source is local) --------------------------------

def read_all(source, streams, work_dir, ffmpeg, ocr, custom_words=None, run=None, abort=None,
             say=None, on_progress=None):
    """(cues, report). Every usable English subtitle the film has: its embedded tracks (text parsed,
    PGS decoded here and read by the OCR worker) and any sidecar .srt the runner fetched into
    <work_dir>/subs/sidecar. A track that fails is reported and skipped — subtitles add recall, so
    their absence must never fail a scan. `ocr(manifests, out_json, custom_words, on_progress, abort)`
    and `run(argv, abort)` (-> object with returncode/stderr/aborted) are injected by pass1."""
    import pgs
    say = say or (lambda m: None)
    sdir = os.path.join(work_dir, "subs")
    os.makedirs(sdir, exist_ok=True)
    tracks = pick_tracks(streams)
    report = {"tracks": [], "cues": 0, "sidecars": 0}
    cues, manifests = [], []
    for t in tracks:
        name = "s%d_%s" % (t["index"], t["role"])
        entry = dict(t, name=name)
        report["tracks"].append(entry)
        if t["kind"] == "unsupported":
            entry["skipped"] = "codec %s cannot be read" % t["codec"]
            continue
        if abort is not None and abort.is_set():
            break
        out = os.path.join(sdir, name + (".sup" if t["kind"] == "pgs" else ".srt"))
        r = run(build_extract_command(ffmpeg, source, t, out), abort)
        if getattr(r, "aborted", False):
            break
        if r.returncode != 0 or not os.path.exists(out):
            entry["skipped"] = "extraction failed: %s" % ((r.stderr or "").strip().splitlines()[-1:] or ["?"])[0][:200]
            continue
        if t["kind"] == "text":
            with open(out, encoding="utf-8", errors="replace") as f:
                got = parse_srt(f.read())
            for c in got:
                c.update(track=name, role=t["role"])
            cues += got
            entry["cues"] = len(got)
        else:
            try:
                m = pgs.write_cues(out, os.path.join(sdir, name), name)
            except (OSError, ValueError) as e:
                entry["skipped"] = "PGS unreadable: %s" % e
                continue
            mpath = os.path.join(sdir, name + ".manifest.json")
            save_json(mpath, m)
            manifests.append((mpath, name, t["role"]))
            entry["images"] = sum(len(c["images"]) for c in m["cues"])
    if manifests and not (abort is not None and abort.is_set()):
        out = os.path.join(sdir, "ocr.json")
        ok, got = ocr([m for m, _n, _r in manifests], out, custom_words, on_progress, abort)
        if ok:
            with open(got) as f:
                results = json.load(f).get("results") or []
            roles = {n: r for _m, n, r in manifests}
            for c in results:
                if (c.get("text") or "").strip():
                    cues.append({"track": c["track"], "role": roles.get(c["track"], "full"),
                                 "start_cs": c["start_cs"], "end_cs": c["end_cs"], "text": c["text"],
                                 "confidence": c.get("confidence")})
            report["ocr_seconds"] = None
        else:
            report["ocr_error"] = got
            say("subtitles: OCR failed — %s" % got)
    side = os.path.join(sdir, "sidecar")
    if os.path.isdir(side):
        for n in sorted(os.listdir(side)):
            if n.lower().endswith(".srt"):
                with open(os.path.join(side, n), encoding="utf-8", errors="replace") as f:
                    got = parse_srt(f.read())
                role = "sdh" if re.search(r"\.(sdh|cc|hi)\.srt$", n, re.I) else "full"
                for c in got:
                    c.update(track="sidecar:" + n, role=role)
                cues += got
                report["sidecars"] += 1
    cues.sort(key=lambda c: c["start_cs"])
    report["cues"] = len(cues)
    return cues, report


def save_json(path, doc):
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)
    return path


# ---- the cache pass1 writes and regroup / the Transcript tab read ---------------------------------

FILE_NAME = "subtitles.json"


def save(work_dir, doc):
    path = os.path.join(work_dir, FILE_NAME)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)
    return path


def load(work_dir):
    """The cached {"tracks": [...], "cues": [...]} for a film, or None."""
    try:
        with open(os.path.join(work_dir, FILE_NAME)) as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None
