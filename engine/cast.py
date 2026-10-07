"""Who is under the black box: an actor's face, cross-referenced to their character through Plex.

THE CROSS-REFERENCE IS ALREADY ON THE NAS. Plex holds, per film, every cast member's name, the
character they play, and a headshot — 60 entries for a 2004 comedy. So the actor-to-character half of
this needs no external service, no API key and no scraping; only the headshot images come from Plex's
own public CDN, and those are cached locally on first use.

WHAT IS MEASURED, and the numbers are why this ships at all (157 frames of one film against its own
cast and a foreign film's cast as a control):

    ArcFace, 5-point aligned        own 0.511 mean, 84% over 0.35
                                    foreign 0.139 mean, 0% over 0.35

Nothing from the wrong film crosses the threshold. The top two matches were the two leads of a
two-hander, at 38% and 22% of all identified faces, and the third was the female lead's father.

NAMING THE WRONG PERSON IS THE FAILURE THAT MATTERS. A caption reading "Lucy Whitmore" over somebody
else's body is a confident false claim about a real person, and it is worse than no caption at all —
worse, specifically, than the generic line the caption would otherwise carry. So identification is
refused unless BOTH hold:

    the best match clears ABSOLUTE_FLOOR, and
    it beats the runner-up by MARGIN.

The margin is the one that guards against the real risk. A foreign cast is an easy control; the
genuine danger is confusing two members of the SAME cast, where the absolute score is high for both.
Requiring daylight between first and second place is what refuses that case instead of guessing it.

A FACE IS NOT AUTOMATICALLY THE PERSON UNDER THE BOX. In a nude scene the face is often outside the
masked region, turned away, or absent. So a face only names a moment when it OVERLAPS or sits
directly above that moment's box — `face_for_box` — and when it does not, the caption stays generic.
"""

import json
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

# Cosine similarity floor for an identification to be offered at all.
ABSOLUTE_FLOOR = 0.35
# ...and how far ahead of the runner-up it must be. Guards same-cast confusion, which the foreign
# control cannot see.
MARGIN = 0.10

CACHE_DIR = os.path.expanduser("~/.expurgate/cast")
TIMEOUT = 20


OWN_CONFIG = os.path.expanduser("~/.expurgate/config.json")
VISIONARY_CONFIG = os.path.expanduser("~/.topaz-pipeline/config.json")


def _read(path):
    try:
        with open(path) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _config(own=None, visionary=None, environ=None):
    """Plex's URL and token — never committed, never printed.

    EXPURGATE'S OWN FIRST (user-dictated 2026-10-07: "this app needs to completely function even if
    visionary isn't on this computer"). It used to read Visionary's config and nothing else, so on a
    Mac without Visionary every film lost its cast names. Order: EXPURGATE_PLEX_URL/_TOKEN, then
    ~/.expurgate/config.json `plex_url`/`plex_token`, then Visionary's config as a fallback only. A
    url and a token are taken from the same place, never mixed across sources."""
    env = os.environ if environ is None else environ
    if env.get("EXPURGATE_PLEX_URL") and env.get("EXPURGATE_PLEX_TOKEN"):
        return env["EXPURGATE_PLEX_URL"], env["EXPURGATE_PLEX_TOKEN"]
    for path in (own or OWN_CONFIG, visionary or VISIONARY_CONFIG):
        c = _read(path)
        if c.get("plex_url") and c.get("plex_token"):
            return c["plex_url"], c["plex_token"]
    return None, None


def config_source(own=None, visionary=None, environ=None):
    """'env' | 'expurgate' | 'visionary' | None — where the Plex settings come from, for preflight.
    Never the values."""
    env = os.environ if environ is None else environ
    if env.get("EXPURGATE_PLEX_URL") and env.get("EXPURGATE_PLEX_TOKEN"):
        return "env"
    for name, path in (("expurgate", own or OWN_CONFIG), ("visionary", visionary or VISIONARY_CONFIG)):
        c = _read(path)
        if c.get("plex_url") and c.get("plex_token"):
            return name
    return None


def build_search_url(base, token, query):
    """PURE."""
    return "%s/search?%s" % (base.rstrip("/"),
                             urllib.parse.urlencode({"query": query, "X-Plex-Token": token}))


def build_metadata_url(base, token, rating_key):
    """PURE."""
    return "%s/library/metadata/%s?%s" % (base.rstrip("/"), rating_key,
                                          urllib.parse.urlencode({"X-Plex-Token": token}))


def parse_cast(xml_text):
    """PURE. [{actor, character, thumb}] from a Plex metadata document, in billing order.

    Billing order is kept because it is the only prior available about who is likely on screen, and
    it is a tiebreak rather than evidence."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for r in root.iter("Role"):
        actor = (r.get("tag") or "").strip()
        if not actor:
            continue
        out.append({"actor": actor, "character": (r.get("role") or "").strip(),
                    "thumb": r.get("thumb") or ""})
    return out


def parse_movie_key(xml_text, year=None):
    """PURE. The ratingKey of the first movie in a Plex search result, preferring a matching year."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    best = None
    for v in root.iter("Video"):
        if v.get("type") != "movie":
            continue
        if year and str(v.get("year")) == str(year):
            return v.get("ratingKey")
        best = best or v.get("ratingKey")
    return best


def fetch_cast(title, year=None, base=None, token=None, timeout=TIMEOUT):
    """(cast, reason). [] on anything unreachable — a missing cast costs a generic caption, not a
    render."""
    if not (base and token):
        base, token = _config()
    if not (base and token):
        return [], "no Plex url/token configured"
    try:
        with urllib.request.urlopen(build_search_url(base, token, title), timeout=timeout) as r:
            key = parse_movie_key(r.read().decode("utf-8", "replace"), year)
        if not key:
            return [], "no movie called %r in Plex" % title
        with urllib.request.urlopen(build_metadata_url(base, token, key), timeout=timeout) as r:
            cast = parse_cast(r.read().decode("utf-8", "replace"))
        return cast, "%d cast member(s)" % len(cast)
    except Exception as e:                      # urllib raises a wide family; none of it is fatal
        return [], "%s: %s" % (type(e).__name__, e)


def thumb_path(cache_dir, actor):
    """PURE. Where an actor's headshot is cached. Named by the actor so two films sharing a cast
    member share the download and the embedding."""
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in actor).strip()
    return os.path.join(cache_dir, "%s.jpg" % (safe or "unknown"))


def cache_thumbs(cast, cache_dir=CACHE_DIR, timeout=TIMEOUT):
    """Download each headshot once. Returns [(actor, character, path)] for those that arrived."""
    os.makedirs(cache_dir, exist_ok=True)
    out = []
    for c in cast or []:
        if not c.get("thumb"):
            continue
        p = thumb_path(cache_dir, c["actor"])
        if not os.path.exists(p):
            try:
                with urllib.request.urlopen(c["thumb"], timeout=timeout) as r:
                    data = r.read()
                if len(data) < 1024:            # an error page is not a headshot
                    continue
                tmp = p + ".part"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, p)
            except Exception:
                continue
        out.append((c["actor"], c.get("character") or "", p))
    return out


# ---- matching ---------------------------------------------------------------------------------

def identify(vector, cast_vectors, names, floor=ABSOLUTE_FLOOR, margin=MARGIN):
    """PURE. (actor, character, score, reason) or (None, None, score, reason).

    Refuses on an ambiguous match rather than taking the top one. Naming the wrong person is a
    confident false claim about somebody real, and it is worse than the generic caption it replaces."""
    import numpy as np
    if cast_vectors is None or len(cast_vectors) == 0:
        return None, None, 0.0, "no cast embeddings"
    sims = np.asarray(cast_vectors, dtype=np.float64) @ np.asarray(vector, dtype=np.float64)
    order = np.argsort(sims)[::-1]
    best = float(sims[order[0]])
    second = float(sims[order[1]]) if len(order) > 1 else -1.0
    if best < floor:
        return None, None, best, "best match %.3f is below the %.2f floor" % (best, floor)
    if best - second < margin:
        return None, None, best, ("%.3f vs %.3f for the runner-up — too close to name anybody"
                                  % (best, second))
    actor, character = names[int(order[0])]
    return actor, character, best, "%.3f, clear of the runner-up by %.3f" % (best, best - second)


def overlap_fraction(a, b):
    """PURE. Intersection over the SMALLER box, both (x, y, w, h) top-left normalised."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    smaller = min(aw * ah, bw * bh)
    return (inter / smaller) if smaller > 0 else 0.0


def face_for_box(box, faces, above_tolerance=0.6):
    """PURE. The face belonging to the body under `box`, or None.

    A face inside the box is the easy case. The common case in a nude scene is a face just ABOVE the
    box — the mask covers a torso and the head is clear of it — so a face is also accepted when it
    sits directly over the box horizontally and within `above_tolerance` of the box's own height
    above it. Anything further away is somebody else in the shot, and attaching their name to this
    body is precisely the mistake worth refusing."""
    bx, by, bw, bh = box
    best, best_score = None, 0.0
    for f in faces or []:
        fx, fy, fw, fh = f
        inside = overlap_fraction(box, f)
        if inside > 0.15:
            if inside > best_score:
                best, best_score = f, inside
            continue
        horizontally_over = (fx + fw) > bx and fx < (bx + bw)
        gap = by - (fy + fh)
        if horizontally_over and 0 <= gap <= bh * above_tolerance:
            score = 0.15 * (1.0 - gap / max(1e-6, bh * above_tolerance))
            if score > best_score:
                best, best_score = f, score
    return best
