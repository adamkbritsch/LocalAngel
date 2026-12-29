"""The last listen in a render: its rounds, what each one changes, and what a stop costs.

lastlisten.py hears a finished sound and judges it. Here is what comes of the answer. A listed word that
can still be heard gets a card in the film's own map, a made voice that sounds like one is refused
(voices.ensure), and the render walks through again: everything it had made is kept but the sound. Then
only what changed is heard once more, and that is read off the two files: the sound is E-AC3 at a fixed
rate, so a stretch nobody touched is the same bytes (MEASURED 2026-12-29: half a second silenced in a
minute changed the 16 frames it lies in and no other).

Each round is written down as soon as it is heard (listened.json beside the sound), so a stop costs the
hearing it lands in and nothing else. The rounds belong to one set of choices (`base`) and to a map that
holds their cards: another level, or a film scanned again, is heard from the start."""
import hashlib
import json
import os
import time

import cancel
import lastlisten
import lexicon
import progress
import segmap
import spoken
import voices

FILE_NAME = "listened.json"
BLOCK = 32 * 2560           # bytes compared at a time: 32 frames of E-AC3 at 640 kb/s, 1.02 s
HEARING = "listening to the finished sound"


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save(path, doc):
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)


def prints(path):
    """What a sound file is, a block at a time."""
    out = []
    with open(path, "rb") as f:
        while True:
            piece = f.read(BLOCK)
            if not piece:
                return {"size": os.path.getsize(path), "blocks": out}
            out.append(hashlib.md5(piece).hexdigest()[:12])


def changed(before, now, seconds):
    """PURE. The seconds at which two sounds differ, or None when they cannot be laid side by side."""
    if before["size"] != now["size"] or not now["size"]:
        return None
    each = BLOCK * float(seconds) / now["size"]
    return [at for n, (p, q) in enumerate(zip(before["blocks"], now["blocks"])) if p != q
            for at in (n * each, min(float(seconds), (n + 1) * each))]


def _card(m):
    return (m.get("start_frame"), m.get("end_frame"), m.get("text"))


def _missing(cards, sm):
    have = set(_card(m) for m in sm.get("moments") or [])
    return [m for m in cards if _card(m) not in have]


def add_cards(map_path, cards):
    """The finds, into the film's map as it is on the disk now."""
    sm, why = segmap.load(map_path)
    if sm is None or why != "loaded":
        raise OSError("the film's map could not be read again: %s" % why)
    new = _missing(cards, sm)
    if new:
        sm["moments"] = segmap.assign_ids(sorted((sm.get("moments") or []) + [dict(m) for m in new],
                                                 key=lambda m: m.get("start_frame") or 0))
        segmap.save(sm, map_path, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


def _rounds(out_dir, sm, base):
    """The rounds so far of these choices: every card but the last round's is in the map."""
    doc = _load(os.path.join(out_dir, FILE_NAME))
    rounds = doc.get("rounds") if isinstance(doc, dict) and doc.get("base") == base else None
    if not isinstance(rounds, list) or any(_missing(r["answer"]["mute"], sm) for r in rounds[:-1]):
        return []
    return rounds


def refused(out_dir, sm, base):
    """The takes of made voices that sounded like a listed word, for voices.ensure: by their sound,
    because a line's number is another line's once a word more is muted. With "drop" twice was enough."""
    return [{"sha256": v.get("sha256"), "text": v.get("text"), "lo": v.get("lo"), "heard": v.get("heard"),
             "drop": bool(v.get("drop"))} for r in _rounds(out_dir, sm, base) for v in r["answer"]["again"]]


def step(sm, map_path, sound, out_dir, scan_dir, rate, seconds, mutes, lines, base, abort=None):
    """(what, why, line). Hear the finished `sound` and act on it.

    "clean"      nothing of it is left; `line` says so for the report
    "again"      the map has new cards or a voice is refused: make the sound again and come back
    "stop"       `why`: it is still heard after lastlisten.ROUNDS more tries, or could not be heard
    "cancelled"  the film was stopped

    `mutes` are the seconds in which the film's own voices are silent, `lines` what the made voices say
    (soundfill.spoken_lines), `base` one name for the choices the edition is made from."""
    path = os.path.join(out_dir, FILE_NAME)
    rounds, now = _rounds(out_dir, sm, base), prints(sound)
    if rounds and rounds[-1]["sound"] == now:
        last = rounds[-1]
        if last.get("acted") and lastlisten.verdict(last["answer"])[0] == "again":
            os.remove(path)
            return "stop", "%s, and making it again changed nothing" % _still(last["answer"]), ""
    else:
        if rounds and (lastlisten.verdict(rounds[-1]["answer"])[0] != "again"
                       or _missing(rounds[-1]["answer"]["mute"], sm)):
            rounds = []
        last, why = _heard(sm, sound, out_dir, scan_dir, rate, seconds, mutes, lines, rounds, now, abort)
        if last is None:
            if why == cancel.REASON or cancel.stopped(abort):
                return "cancelled", cancel.REASON, ""
            return "stop", "the finished sound could not be listened to: %s" % why, ""
        rounds = rounds + [last]
        _save(path, {"base": base, "rounds": rounds})
    line = lastlisten.line([r["answer"] for r in rounds])
    what, why = lastlisten.verdict(last["answer"])
    if what == "again":
        add_cards(map_path, last["answer"]["mute"])
        last["acted"] = True
        _save(path, {"base": base, "rounds": rounds})
    elif what == "stop":
        os.remove(path)                      # Start again is another set of tries
    return what, why, line


def _still(answer):
    m = (answer["mute"] or [None])[0]
    text, at = (m["text"], m["last_listen"]["at"]) if m else (answer["again"][0]["heard"], answer["again"][0]["at"])
    return "the finished sound says %s at %s" % (lastlisten._shown(text), lastlisten.muteqc.clock(at))


def _heard(sm, sound, out_dir, scan_dir, rate, seconds, mutes, lines, rounds, now, abort):
    """One hearing: (the round, "") or (None, why)."""
    lx, _why = lexicon.load(voices.LEXICON)
    cues, words, _why = spoken.load(scan_dir)
    known, only, cuts = words, None, None
    if rounds:
        before = rounds[-1]
        known, cuts = before["answer"]["known"], rounds[0]["cuts"]
        at = changed(before["sound"], now, seconds)
        if at is not None:
            places = dict(before["answer"], again=before["answer"]["again"] + [{"at": s} for s in at])
            only = lastlisten.places(places, cuts, rate)
    progress.note(HEARING)
    folder = os.path.join(out_dir, "listened")
    os.makedirs(folder, exist_ok=True)
    first = (_load(os.path.join(scan_dir, "transcript.json")) or {}).get("cuts") or []
    try:
        heard, why = lastlisten.hear(
            sound, folder, lx, until_s=seconds, first_cuts=first, only=only, cues=cues,
            abort=abort, on_progress=lambda percent: progress.note("%s (%d%%)" % (HEARING, percent)))
        if heard is None:
            return None, why
        said = [dict(r, start=r["lo"] / float(voices.RATE), end=r["hi"] / float(voices.RATE)) for r in lines or []]

        def judge(imagined=()):
            return lastlisten.judge(heard["words"], mutes, said, known, sm.get("moments"), rate, lx, sm.get("tier"),
                                    plan=sm.get("plan"), round=len(rounds) + 1, shots=sm.get("shots") or (), cues=cues,
                                    imagined=imagined)
        answer = judge()
        unreal = lastlisten.imagined(sound, folder, lx, answer, abort=abort)
        if cancel.stopped(abort):
            return None, cancel.REASON
        answer = judge(unreal) if unreal else answer
    finally:
        try:
            os.rmdir(folder)
        except OSError:                      # something is in it: the next hearing's
            pass
    whose = dict((r.get("id"), r) for r in said)
    for v in answer["again"]:
        v.update(sha256=whose.get(v["id"], {}).get("sha256"), lo=whose.get(v["id"], {}).get("lo"))
    return {"sound": now, "answer": answer, "cuts": cuts or heard["cuts"]}, ""
