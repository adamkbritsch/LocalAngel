#!/usr/bin/python3
"""The last listen: a finished edition's sound is heard through once more before it is sent.

The mute gate (muteqc.py) asks whether the mutes are silent. Nothing asked whether a swear word stands
BESIDE one, or was never found: by hand, 22 listed words could still be heard, whole or in part, in
Pulp Fiction's muted sound and 2 in Drive's. So the finished track is heard with the same recogniser,
cut at other places than the first time so that one mishearing is not repeated (`hear`), and judged:

    judge(...)  -> the words to mute, as cards for the film's map, and the made voices that sound
                   like a listed word
    verdict(..) -> "clean", "again" (make the sound again and hear `places` once more) or "stop",
                   for a place that goes on saying its word after two tries

Only what the edition's own level mutes counts, as plan.py decides it. Any such word is muted, sound or
unsure alike: a harmless word muted is the cheap mistake. ONE THING IS NOT A WORD: whisper writes from
context the swear word that would go into a silence ("What the [silence] is it?"). MEASURED on both
films' muted sound, 58 listed words written: wherever the film says it exactly (`placed`), the ones
that could be heard had 0.09 s or more of the film's own word outside the mutes, and the ones only
thought of had none of it. So the film's own words tell them apart, one silent word for one heard, and
the word aligner (wordplace.py), which was sure of a third of the real ones and of no other. A word the
two leave open is muted.

It earned its place before it was built in: in the map that let no word through by every check there
was, it heard the "Goddamn it" of Pulp Fiction's 1:55:42, which the first pass had written down as
"I said" and muted half a second early, by the subtitle."""
import json
import os
import shutil

import asr
import cancel
import frames as frames_mod
import lexicon
import moments as moments_mod
import muteqc
import plan as plan_mod
import segmap
import starred
import subtitles
import timing
import wordplace

SOURCE = "last listen"
ROUNDS = 2                  # one place gets this many tries (verdict)
LAST_ROUND = 6              # and new places do not go on turning up for ever
NEAR_CS = 120               # whisper is this far out about when a word is said
CORE_CS = 60                # a word it draws out ends where it says, and began at most this long before
AUDIBLE_CS = 3              # less of a word than this is the rounding to whole frames
LOOSE_CS = 10
PLACE_CS = 100              # a changed place, heard again with this much round it
# What only one hearing has is heard in these short cuts, so much before it and after it (imagined). MEASURED:
# 27 real words the first pass had missed are written by 2 to 12 of the twelve; of five that whisper wrote into
# noises three by none and two by one, a different sentence in every cut. Two real ones sit at 2 and 3, so ONE
# keeps it.
SHORT_CUTS = tuple((u, v) for u in (100, 200, 300, 500) for v in (150, 300, 500))


def hear(sound, folder, lx, audio_index=0, until_s=None, first_cuts=(), only=None, cues=(),
         abort=None, on_progress=None, pull=None, listen=None, again=None, place=None):
    """({"words", "cuts"}, why): what is said in a finished sound file (or an edition), or None with
    the reason; a listen that failed is never a clean one.

    `first_cuts` is the "cuts" of the first pass's transcript.json: this hearing is cut elsewhere.
    `only` (places) hears those stretches alone. `cues`, the film's subtitles, tell a line that is
    really said four times from one whisper repeats, and a stretch under such a line is heard again by
    itself, as in the first pass: what was said there was never heard. The sound is counted from the
    first picture, as an edition's is. Heavy: half a minute to minutes of whisper."""
    if only is not None and not only:
        return {"words": [], "cuts": []}, "nothing changed"
    wav, prefix = os.path.join(folder, "last.wav"), os.path.join(folder, "last")
    try:
        ok, why = (pull or frames_mod.extract_audio)(sound, wav, audio_index, abort=abort)
        if not ok:
            return None, why
        words, why = (listen or asr.transcribe)(
            wav, prefix, abort=abort, on_progress=on_progress, only=only,
            until_cs=float(until_s) * 100.0 if until_s else None,
            apart=[a for a, _b in list(first_cuts or [])[1:]])
        if words is None:
            return None, why
        with open(prefix + ".json") as f:
            doc = json.load(f)
        words, loops = asr.repair_loops(doc, wav, os.path.join(folder, "last.again"), abort=abort,
                                        keep=subtitles.make_keep(cues, lexicon) if cues else None,
                                        transcribe=again)
        if loops["regions"]:
            why = "%s; %d looped stretch(es), %d heard again" % (why, loops["regions"], loops["reheard"])
        (place or wordplace.place)(words, lx, wav, os.path.join(folder, "last.place"), abort=abort)
        return ((None, cancel.REASON) if cancel.stopped(abort) else
                ({"words": words, "cuts": doc.get("cuts") or []}, why))
    except (OSError, ValueError) as e:
        return None, "the finished sound could not be heard: %s" % e
    finally:
        shutil.rmtree(os.path.join(folder, "last.place"), ignore_errors=True)
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            if name in ("last.wav", "last.json") or name.startswith("last.again."):
                os.remove(os.path.join(folder, name))


def _key(row):
    """A word heard: (second, text), as its card's last_listen has them."""
    return [round(float(row["start_cs"]) / 100.0, 2), row["text"]]


def imagined(sound, folder, lx, answer, audio_index=0, abort=None, pull=None, hear_cuts=None):
    """[[second, text]]: the finds of judge's `answer` that whisper only imagined. A round costs minutes (the
    fill, the voices, the track), and a find that neither the first pass nor the caption has ("lone") may be a
    word written into a noise. So such a one is heard in SHORT_CUTS of the same sound first. ONE cut
    that has any listed word there is enough to keep it, and so is a hearing that did not work."""
    lone = [[m["last_listen"]["at"], m["text"]] for m in answer["mute"] if m["last_listen"].get("lone")]
    if not lone:
        return []
    wav, prefix = os.path.join(folder, "last.wav"), os.path.join(folder, "last.short")
    try:
        ok, _why = (pull or frames_mod.extract_audio)(sound, wav, audio_index, abort=abort)
        if not ok:
            return []
        cuts = [[max(0.0, at * 100.0 - u), at * 100.0 + v] for at, _t in lone for u, v in SHORT_CUTS]
        got, _why = (hear_cuts or asr.hear_cuts)(wav, cuts, prefix, abort=abort)
        if got is None or cancel.stopped(abort):
            return []
        k, out = len(SHORT_CUTS), []
        for n, (at, text) in enumerate(lone):
            if not any(lx.match_any(w["text"]) and abs(float(w["start_cs"]) - at * 100.0) <= NEAR_CS
                       for words in got[k * n:k * (n + 1)] for w in _timed(words)):
                out.append([at, text])
        return out
    finally:
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            if name == "last.wav" or name.startswith("last.short"):
                os.remove(os.path.join(folder, name))


def _timed(words):
    """PURE. The words that have both their times."""
    return [w for w in words or [] if isinstance(w, dict) and w.get("text")
            and all(isinstance(w.get(k), (int, float)) for k in ("start_cs", "end_cs"))]


def _outside(a, b, spans):
    """PURE. How much of [a, b) lies in none of `spans`."""
    at, left = a, 0.0
    for lo, hi in sorted(spans):
        if hi <= at or lo >= b:
            continue
        left += max(0.0, lo - at)
        at = max(at, hi)
    return left + max(0.0, b - at)


def _core(w):
    """PURE. (start, end) of a word as far as whisper can be believed."""
    a, b = float(w["start_cs"]), float(w["end_cs"])
    return (a, b) if w.get("placed") else (max(a, b - CORE_CS), b)


def judge(heard, mutes, made, known, moments, rate, lx, tier, plan=None, round=1, shots=(), cues=(), imagined=()):
    """PURE. What the finished sound still says that this edition does not let through.

    `heard`    the words hear() gives, on the film's clock
    `mutes`    [(start, end)] in seconds: every stretch in which the film's own voices are silent
    `made`     [{"id", "start", "end", "text"}] in seconds: the lines and words a made voice says
    `known`    the film's words as the first pass left them (language.json), or the `known` of the
               round before
    `moments`  the edition's map, for the words that are kept by choice
    `cues`     the film's subtitles, for what a word nobody else heard is worth
    `imagined` the words of `heard` that are none (imagined)

    {"mute": [moment], new cards for the map, decided, whose source is "last listen";
     "again": [{"id", "text", "heard", "at", "drop"}], the made voices to make again, or with `drop`
              to leave out: twice is enough, and without one the mute has the film's background;
     "known": the words for the next round, "round", and the counts "words", "heard" (listed ones),
     "inside" (only thought of), "kept" and "imagined"}"""
    fps = float(timing.parse_rate(rate) or 0)
    heard, known, unreal = _timed(heard), _timed(known), [list(i) for i in imagined]
    silent = [(float(a) * 100.0, float(b) * 100.0) for a, b in mutes or []]
    voices = [dict(v, lo=float(v["start"]) * 100.0, hi=float(v["end"]) * 100.0) for v in made or []]
    out = {"mute": [], "again": [], "known": list(known), "round": int(round), "words": len(heard),
           "heard": 0, "inside": 0, "kept": 0, "imagined": len(unreal)}
    heard = [w for w in heard if _key(w) not in unreal]
    keeps = [(m["start_frame"] / fps * 100.0, m["end_frame"] / fps * 100.0, _bases(m.get("text"), lx))
             for m in moments or [] if m.get("category") == "language"
             and m.get("decision") not in (None, "pending", "mute")] if fps else []
    listed = [r for r in lx.flagged(heard, lexicon.EVERY)
              if not (len(r) > 4 and r[4]) and _muted(r, plan, lx, tier)]
    own = [w for w in known if lx.match_any(w["text"])]
    # The film's word each one is, nearest first: one of its words is one of these.
    pairs = sorted((abs(_core(r[1])[1] - _core(w)[1]) + (0 if _bases(w["text"], lx) & {_base(r, lx)} else NEAR_CS),
                    k, n) for k, r in enumerate(listed) for n, w in enumerate(own)
                   if _apart(_core(r[1]), _core(w)) <= NEAR_CS)
    whose, used = {}, set()
    for _far, k, n in pairs:
        if k not in whose and n not in used:
            whose[k] = own[n]
            used.add(n)
    for k, row in enumerate(listed):
        w, mine = row[1], whose.get(k)
        a, b = _core(w)
        out["heard"] += 1
        if any(_apart((a, b), (lo, hi)) <= 0 and _base(row, lx) in bases for lo, hi, bases in keeps):
            out["kept"] += 1
            continue
        voice = max(voices, key=lambda v: min(b, v["hi"]) - max(a, v["lo"]), default=None)
        if voice is not None and 2 * (min(b, voice["hi"]) - max(a, voice["lo"])) < b - a:
            voice = None
        if voice is not None:
            out["again"].append({"id": voice.get("id"), "text": voice.get("text"), "heard": w["text"],
                                 "at": float(w["start_cs"]) / 100.0, "drop": round >= ROUNDS})
        out_of_it = _outside(a, b, silent)
        if mine is not None and _outside(*(_core(mine) + (silent,))) > AUDIBLE_CS:
            find = dict(mine, text=w["text"], said=mine["text"])    # its own edges are the better ones
        elif voice is not None:
            continue
        elif w.get("placed") and out_of_it > (b - a) / 2.0:
            find = w
        elif out_of_it <= LOOSE_CS or (mine is not None and mine.get("placed") and out_of_it <= (b - a) / 2.0
                                       and _base(row, lx) in _bases(mine["text"], lx)):
            out["inside"] += 1
            continue
        else:
            find = w
        still = any(k.get("muted") and _base(row, lx) in _bases(k["text"], lx)
                    and _apart(_core(k), _core(find)) <= NEAR_CS for k in known)
        out["mute"] += _cards(row, find, known, cues, lx, rate, round, shots, still)
        lo, hi = asr.mute_span_cs(find)
        out["known"].append(dict(find, start_cs=lo, end_cs=hi, placed=True, muted=int(round)))
    return out


def _apart(p, q):
    """PURE. The gap between two stretches; less than nothing where they overlap."""
    return max(p[0], q[0]) - min(p[1], q[1])


def _base(row, lx):
    hit = lx.match(row[1]["text"])
    return hit[2] if hit else None


def _bases(text, lx):
    return set(h[2] for h in (lx.match(t) for t in str(text or "").replace("/", " ").split()) if h)


def _muted(row, plan, lx, tier):
    """PURE. Does this edition mute the word? Asked as the map's own cards are (plan.decide)."""
    card = {"category": "language", "label": row[2], "severity": row[3], "text": row[1]["text"]}
    plan_mod.decide([card], [], plan, lx, tier)
    return card.get("decision") == "mute"


def _cards(row, word, known, cues, lx, rate, turn, shots, still):
    """PURE. The card a find goes into the film's map as, in the shape every other word has.
    `last_listen` says when it was heard, what the first pass wrote there, and whether that was
    another word and the caption has no listed one either ("yet", heard as "shit"): such a mute is
    right, but a clean word in it is not. `lone`: nobody else has a listed word there, whether the first
    pass wrote another or nothing (imagined). `still`: a round before muted the word at this place."""
    at = _core(row[1])
    first = [k["text"] for k in known if _apart(_core(k), at) < 0]
    read = " ".join(str(c.get("text")) for c in cues or [] if isinstance(c, dict)
                    and _apart((float(c["start_cs"]), float(c["end_cs"])), at) < 0)
    lone = not any(lx.match_any(t) for t in first + subtitles.clean(read).split() + [str(word.get("said") or "")])
    out = []
    for m in moments_mod.language_moments([(None, dict(word, sources=[SOURCE]), row[2], row[3])], rate,
                                          list(shots or [])):
        m["text"] = row[1]["text"]
        m = segmap.shape_moment(None, m)
        m.update(decision="mute", decision_source=SOURCE,
                 last_listen={"round": int(turn), "at": _key(row[1])[0], "first": " ".join(first),
                              "doubtful": bool(first) and lone, "still": bool(still), "lone": lone})
        out.append(m)
    return out


def places(answer, cuts, rate):
    """PURE. [[start_cs, end_cs]]: the cuts of the last hearing that hold a place that changes. The
    same ones again, so that nothing but the change is different in them."""
    fps = float(timing.parse_rate(rate) or 0)
    at = [(m["start_frame"] / fps * 100.0, m["end_frame"] / fps * 100.0)
          for m in (answer or {}).get("mute") or []] if fps else []
    at += [(float(v["at"]) * 100.0, float(v["at"]) * 100.0) for v in (answer or {}).get("again") or []]
    return [[a, b] for a, b in cuts or []
            if any(lo - PLACE_CS < b and hi + PLACE_CS > a for lo, hi in at)]


def verdict(answer):
    """PURE. ("clean", ""), ("again", "") or ("stop", why). A place that says its word after ROUNDS tries
    of muting it stops the film, and the sentence says what and where. A word found for the first time in
    a later round is muted like any other and its place heard once more: one more hearing finds one now
    and then that the ones before missed, and that is no reason to throw a night's work away. A voice that
    is refused by then is left out (judge's "drop")."""
    turn = int(answer["round"])
    mute = sorted(answer["mute"], key=lambda m: not m["last_listen"].get("still"))
    said = ["%s at %s" % (_shown(m.get("text")), muteqc.clock(m["last_listen"]["at"])) for m in mute]
    said += ["%s at %s in a made voice" % (_shown(v["heard"]), muteqc.clock(v["at"])) for v in answer["again"]]
    if not said:
        return "clean", ""
    if turn <= ROUNDS or (turn < LAST_ROUND and not any(m["last_listen"].get("still") for m in mute)):
        return "again", ""
    more = " and %d more" % (len(said) - 3) if len(said) > 3 else ""
    return "stop", ("the finished sound was made again %d times and still says %s%s"
                    % (turn - 1, ", ".join(said[:3]), more))


def _shown(text):
    return starred.starred(str(text or "").strip(".,!?;:- "))


def line(answers):
    """PURE. One plain line for the list of steps, from every round's answer."""
    if not answers:
        return ""
    muted, again = (sum(len(a[k]) for a in answers) for k in ("mute", "again"))
    unreal = sum(a.get("imagined") or 0 for a in answers)
    parts = ["%d more word(s) muted" % muted if muted else "", "%d voice(s) made again" % again if again else "",
             "%d heard once and never again" % unreal if unreal else ""]
    left = "no listed word left" if not (answers[-1]["mute"] or answers[-1]["again"]) else ""
    found = ", ".join(p for p in parts if p)
    return "heard once more, {:,} words: {}".format(answers[0]["words"], "; ".join(p for p in (found, left) if p))
