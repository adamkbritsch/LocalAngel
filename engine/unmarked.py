"""The words of a film that nobody marked: no list has them, no subtitle, and not every hearing.

One small file a film, ~/.expurgate/unmarked/<fingerprint>.json, found by what is in the film and not by its
name: {"film": its name when the file was made, "words": [{"word", "from", "to", "by"}]}, seconds from the
first picture. Read at every Start: each entry goes into the transcript as a word measured in the sound
(asr.PLACED_BEFORE_CS), so it is muted at every level that mutes that word, gets its clean word, and the last
listen looks for it. A place somebody hears in a finished edition goes in here too. A mark made in the map
itself is gone with the next Start, which writes a new one.

    python3 unmarked.py "<fingerprint>" 2:18:44.30 2:18:44.65 <word> "<who heard it>"
    python3 unmarked.py "<fingerprint>"                                   what the film has

The files name what is said in somebody's own films: they stay out of the repository."""
import json
import math
import os
import sys

DIR = os.path.expanduser("~/.expurgate/unmarked")
# Longer than this is no word. A shout is some seconds.
LONGEST_S = 10.0
# As near as this, the same word is the same one, heard again.
SAME_WORD_CS = 50


def _path(fingerprint, folder=None):
    return os.path.join(folder or DIR, "%s.json" % fingerprint)


def _checked(row, lx):
    """One entry as it is kept. ValueError, in plain words, for one that would mute nothing."""
    try:
        out = {"word": str(row["word"]).strip(), "from": float(row["from"]), "to": float(row["to"]),
               "by": str(row["by"]).strip()}
    except (KeyError, TypeError, ValueError):
        raise ValueError("an entry needs a word, where it begins and ends in seconds, and who heard it")
    if len(out["word"].split()) != 1 or not lx.match(out["word"]):
        raise ValueError("%r is on no word list, so no level would mute it: write the listed word it stands for"
                         % out["word"])
    if not (math.isfinite(out["from"]) and 0 <= out["from"] < out["to"] <= out["from"] + LONGEST_S):
        raise ValueError("%r has no place: from %s to %s s" % (out["word"], out["from"], out["to"]))
    if not out["by"]:
        raise ValueError("nobody is named who heard %r" % out["word"])
    return out


def load(fingerprint, lx, folder=None):
    """([entry], None), in the film's order; ([], None) for a film without a file. (None, why) for a file that
    cannot be read whole: taken for an empty one, the film would be made with the word in it."""
    path = _path(fingerprint, folder)
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        rows = [_checked(r, lx) for r in doc["words"]]
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, "the words nobody marked in this film could not be read (%s): %s" % (path, e)
    return sorted(rows, key=lambda r: r["from"]), None


def _same(a, b, lx):
    """The gap in seconds between two entries of one word, None for two words."""
    return max(a["from"], b["from"]) - min(a["to"], b["to"]) \
        if lx.match(a["word"])[2] == lx.match(b["word"])[2] else None


def add(fingerprint, film, row, lx, folder=None):
    """Keep one more entry; the same word at the same place is one, as long as both. Every entry of the film.
    ValueError for one that is no use, or a file that cannot be read: nothing is written over that."""
    row = _checked(row, lx)
    rows, why = load(fingerprint, lx, folder)
    if rows is None:
        raise ValueError(why)
    kept = []
    for r in rows:
        gap = _same(r, row, lx)
        if gap is not None and gap < 0:
            row = dict(row, **{"from": min(r["from"], row["from"]), "to": max(r["to"], row["to"])})
        else:
            kept.append(r)
    kept = sorted(kept + [row], key=lambda r: r["from"])
    path = _path(fingerprint, folder)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"film": str(film), "words": kept}, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return kept


def put(words, rows, lx):
    """PURE. The transcript with each entry in it as a word whose edges were measured. One this Start heard
    itself is that word, muted from the first edge of both to the last. No entries: `words` as it was."""
    if not rows:
        return words
    out = [dict(w) for w in words or []]
    for r in rows:
        lo, hi, base = r["from"] * 100.0, r["to"] * 100.0, lx.match(r["word"])[2]
        for w in out:
            hit = lx.match(w.get("text"))
            if hit and hit[2] == base and max(lo, w["start_cs"]) - min(hi, w["end_cs"]) <= SAME_WORD_CS:
                w.update(start_cs=min(lo, w["start_cs"]), end_cs=max(hi, w["end_cs"]), placed=True)
                break
        else:
            out.append({"text": r["word"], "start_cs": lo, "end_cs": hi, "mark_cs": hi, "prob": 1.0,
                        "placed": True, "by": r["by"]})
    return sorted(out, key=lambda w: w["start_cs"])


def _seconds(text):
    """"2:18:44.30", "18:44.3" or "44.3" as seconds."""
    s = 0.0
    for part in str(text).split(":"):
        s = 60.0 * s + float(part)
    return s


def main(argv):
    import lexicon
    lx = lexicon.load(os.path.expanduser("~/.expurgate/lexicon.json"))[0]
    if len(argv) not in (1, 5):
        print(__doc__)
        return 2
    fp = argv[0]
    try:
        with open(os.path.join(os.path.dirname(DIR), "maps", fp + ".json"), encoding="utf-8") as f:
            film = json.load(f).get("source_name") or fp
    except (OSError, ValueError, AttributeError):
        print("no film of that fingerprint has been scanned here: %s" % fp)
        return 1
    try:
        if len(argv) == 5:
            add(fp, film, {"word": argv[3], "from": _seconds(argv[1]), "to": _seconds(argv[2]), "by": argv[4]}, lx)
        rows, why = load(fp, lx)
    except ValueError as e:
        rows, why = None, str(e)
    if rows is None:
        print(why)
        return 1
    print("%s: %d" % (film, len(rows)))
    for r in rows:
        print("  %d:%02d:%05.2f to %05.2f  %s  (%s)" % (r["from"] // 3600, r["from"] % 3600 // 60, r["from"] % 60,
                                                       r["to"] % 60, r["word"], r["by"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
