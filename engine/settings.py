"""The page's settings, behind the gear at its top, kept apart from config.

Decided 2026-10-06: settings like Visionary's, its Plex throttle among them. Visionary's engine/settings.py is the model — one JSON file, every
key with a default, validated on write, read at USE time so a change applies to the next decision
without a relaunch. Two deliberate differences:

  - VALIDATED ON READ TOO. Visionary serves the raw file on its state poll, so a hand-edited
    `"plex_throttle": "off"` would arrive as a string where a yes or no is read (its own reader
    flagged this). Here every read goes through the validators, and keys this version does not
    know are dropped rather than echoed forever.
  - NOT config.json. ~/.expurgate/config.json holds the FTP password at chmod 600; a file the UI
    writes on every toggle has no business beside it.

Every default is the behaviour from before the setting existed, so an untouched install behaves
exactly as it did. A switch that arrived WITH its feature ("ai_summaries") starts on.
"""

import json
import os
import threading

STATE_DIR = os.path.expanduser("~/.expurgate")
FILE_NAME = "settings.json"

DEFAULT_SETTINGS = {
    # PLEX THROTTLE (user-dictated toggle 2026-10-06, after Visionary's of 2026-09-30). On: while
    # someone is watching Plex, nothing starts moving a film over the NAS (streamgate), and a
    # transfer already under way when a stream starts slows to streamgate.THROTTLE_BPS. Off: full
    # speed always, stream or not.
    "plex_throttle": True,
    # PAUSE VISIONARY WHILE WORKING. The yield lease (runners._lease) — Visionary stands its Topaz
    # work down while a pass runs. Off: Expurgate shares the machine. Read at every take and renewal,
    # so switching it off hands Visionary back at once (Supervisor.release_now).
    "yield_to_visionary": True,
    # PAUSE FOR A LOCAL AI SESSION (Adam, 2026-12-26, the Ally move). On: while local-ai's backend
    # is awake on 127.0.0.1:11435 (an AI session the model answers between our passes), the runner
    # stops starting work and in-flight subprocesses are frozen (SIGSTOP), so a chat does not fight
    # a 33 GB scan for the GPU. Off: Expurgate processes at full tilt regardless. Read every tick,
    # so switching it off hands the machine back at once.
    "pause_for_ai_session": True,
    # NAS NETWORK (decided 2026-10-07, like Visionary's): which link a transfer to the NAS is bound to — naslink.PRIORITIES. "ethernet" (Ethernet
    # first, then Wi-Fi), "wifi" (the reverse), "ethernet_only" (no cable: a film waits rather than
    # cross the air). Ethernet first is what routing already did on this Mac while the cable's
    # service led the order, so the default changes nothing that worked.
    "nas_network": "ethernet",
    # WHERE A FINISHED EDITION IS SENT (2026-12-27). Empty, the default: beside the original, in
    # its own library folder, which is where Plex shows it as an edition of the same film. A
    # folder on the NAS (as the transfer lane names it, e.g. "/MediaVolume3/expurgate-out"): every
    # edition goes there instead. It exists so a run can be proven end to end without writing into
    # a Plex library — Adam's rule is that nothing lands in the library folders without his yes.
    "deliver_to": "",
    # WHERE THE LIBRARY IS (2026-12-30): the NAS folders the films and the shows are in. Empty, the default: nobody
    # has chosen any, and there is no library until somebody does (folders.chosen). The page changes them through folders.change, which
    # reads a folder before it is kept.
    "movie_folders": [],
    "show_folders": [],
    # TRIES BEFORE A FILM IS SET ASIDE (Visionary's "Retries before skipping", brought over
    # 2026-12-27 with whatever else of its settings is of use here): downloads that fail in a row before the film is parked and the run moves on.
    # Was runners.DOWNLOAD_ATTEMPTS. The only one of Visionary's numbers that means the same
    # thing on whatever machine the engine runs on: its charger and disk-floor settings are
    # about one MacBook, and the engine is as often the Ally.
    "download_attempts": 3,
    # AI SUMMARIES (decided 2026-12-27: optional, with a switch in the settings). On: under the reason, a black screen says in one sentence what is happening
    # behind it (describe.py, the model in worker/describer). Off: the reason alone. On is the
    # default because the summaries were asked for first, the same day. Read as a render starts
    # (runners), so a change applies to the next film without a relaunch, and an edition made
    # the other way is never passed off as this one (pass2.render_digest).
    "ai_summaries": True,
    # THE FILL (decided 2026-12-27: made of sound from outside the word, never of anything heard while it is
    # said). On: where a word is muted, a clean one is said in the same voice (voices.py), or the film's own
    # background from just before and just after it carries through (soundfill.py, the model in
    # worker/separator). Off: plain silence, as every edition before it. On is the default because he asked for the fill;
    # a machine without the model, or a track it cannot be made for, gets the silence and a
    # line in the report. Read as a render starts and part of the edition's identity, like
    # the switch above.
    "sound_fill": True,
}

# (lowest, highest) a number may be set to. The app's steppers use the same bounds.
RANGES = {
    "download_attempts": (1, 20),
}

_WRITE_LOCK = threading.Lock()


def path_for(state_dir=None):
    """The settings file. `state_dir` defaults to the module's STATE_DIR read AT CALL TIME, so a
    test that redirects it really does keep every read and write out of ~/.expurgate."""
    return os.path.join(state_dir or STATE_DIR, FILE_NAME)


def _protective_bool(v):
    """PURE. A hand-edited false/0/"off" turns a protection off; anything unreadable leaves it ON —
    the same rule as Visionary's _valid_plex_throttle, because a setting that fails open would let a
    typo hurt a stream."""
    if isinstance(v, bool):
        return v
    if v in (0, "0", "false", "False", "off", "no"):
        return False
    return True


def _switch(key):
    """PURE factory. A validator for the on/off setting `key` that is NOT a protection: a
    true/false is itself, the words a hand edit would use are read, and anything else is the
    key's own default (where _protective_bool always falls to ON)."""
    default = DEFAULT_SETTINGS[key]

    def read(v):
        if isinstance(v, bool):
            return v
        if v in (0, "0", "false", "False", "off", "no"):
            return False
        if v in (1, "1", "true", "True", "on", "yes"):
            return True
        return default
    return read


def _nas_network(v):
    """PURE. One of naslink.PRIORITIES; anything else is the default (Ethernet first)."""
    return v if v in ("ethernet", "wifi", "ethernet_only") else "ethernet"


def _deliver_to(v):
    """PURE. An absolute NAS folder with no parent-directory walks, without a trailing slash; any
    other value is "" (beside the original). A typo must never send a 40 GB edition to a path
    nobody chose, so anything that is not plainly a folder path falls back to the default."""
    if not isinstance(v, str):
        return ""
    v = v.strip()
    if not v.startswith("/") or ".." in v.split("/") or "\n" in v or "\r" in v:
        return ""
    return v.rstrip("/")


def _folder_list(v):
    """PURE. NAS folders, each by _deliver_to's rule and once. What is none is left out; nothing left is a list nobody
    has touched, so a file edited badly never empties the library."""
    kept = [_deliver_to(p) for p in v] if isinstance(v, list) else []
    return list(dict.fromkeys(p for p in kept if p))


def _whole(key):
    """PURE factory. A validator for the whole-number setting `key`: a number outside RANGES is
    pulled to the nearest end (a hand-edited 0 tries becomes one try, not none);
    anything that is not a number, a true/false included, is the default."""
    lo, hi = RANGES[key]
    default = DEFAULT_SETTINGS[key]

    def clamp(v):
        if isinstance(v, bool):
            return default
        try:
            n = int(float(v))
        except (TypeError, ValueError, OverflowError):
            return default
        return max(lo, min(hi, n))
    return clamp


VALIDATORS = {
    "download_attempts": _whole("download_attempts"),
    "deliver_to": _deliver_to,
    "movie_folders": _folder_list,
    "show_folders": _folder_list,
    "plex_throttle": _protective_bool,
    "yield_to_visionary": _protective_bool,
    "pause_for_ai_session": _protective_bool,
    "nas_network": _nas_network,
    "ai_summaries": _switch("ai_summaries"),
    "sound_fill": _switch("sound_fill"),
}


def validate(raw):
    """PURE. Defaults overlaid with whatever `raw` holds for KNOWN keys, each through its validator.
    Unknown keys are dropped."""
    out = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        for k in DEFAULT_SETTINGS:
            if k in raw:
                out[k] = raw[k]
    for k, fn in VALIDATORS.items():
        out[k] = fn(out.get(k, DEFAULT_SETTINGS[k]))
    return out


def get_settings(path=None):
    """Every setting, validated. A missing or unreadable file is the defaults."""
    try:
        with open(path or path_for()) as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    return validate(raw)


def set_settings(updates, path=None):
    """Apply the KNOWN keys of `updates`, validate, write atomically, return the result.

    Under a lock because the server is threaded and two toggles racing a read-modify-write could
    resurrect the value the first one changed. Atomic (.part then os.replace, the house pattern) so a
    hard kill never leaves a truncated file — which would read back as the defaults anyway."""
    target = path or path_for()
    with _WRITE_LOCK:
        cur = get_settings(target)
        for k, v in (updates or {}).items():
            if k in DEFAULT_SETTINGS:
                cur[k] = v
        cur = validate(cur)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".part"
        with open(tmp, "w") as f:
            json.dump(cur, f, indent=2, sort_keys=True)
        os.replace(tmp, target)
        return cur


def plex_throttle(path=None):
    """The live Plex-throttle switch, read at use time. Fails safe to ON."""
    try:
        return get_settings(path)["plex_throttle"]
    except Exception:  # noqa: BLE001 — unreadable: keep protecting the stream
        return True


def deliver_to(path=None):
    """Where a finished edition is sent, read at use time: a NAS folder, or "" for beside the
    original. Unreadable settings mean the default."""
    try:
        return get_settings(path)["deliver_to"]
    except Exception:  # noqa: BLE001
        return ""


def yield_to_visionary(path=None):
    """The live coexistence switch, read at every lease take and renewal. Fails safe to ON."""
    try:
        return get_settings(path)["yield_to_visionary"]
    except Exception:  # noqa: BLE001
        return True


def pause_for_ai_session(path=None):
    """The live AI-session pause switch, read every tick by the watcher (runners). Fails safe to
    ON — a typo should freeze a pass, not fight a chat for the GPU."""
    try:
        return get_settings(path)["pause_for_ai_session"]
    except Exception:  # noqa: BLE001
        return True


def ai_summaries(path=None):
    """The AI-summaries switch, read as a render starts. Unreadable settings mean the default."""
    try:
        return get_settings(path)["ai_summaries"]
    except Exception:  # noqa: BLE001
        return DEFAULT_SETTINGS["ai_summaries"]


def sound_fill(path=None):
    """The fill's switch, read as a render starts. Unreadable settings mean the default."""
    try:
        return get_settings(path)["sound_fill"]
    except Exception:  # noqa: BLE001
        return DEFAULT_SETTINGS["sound_fill"]


def whole(key, path=None):
    """A whole-number setting (RANGES), read at use time. Unreadable settings mean its default."""
    try:
        return get_settings(path)[key]
    except Exception:  # noqa: BLE001
        return DEFAULT_SETTINGS[key]
