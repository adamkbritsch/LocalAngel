#!/usr/bin/python3
"""engine/vidangel.py — VidAngel's free timeline, fetched, cached, matched to a local film.

The chain (all plain GETs, no auth anywhere, verified 2026-12-25 — docs/VIDANGEL.md research):

  1. https://www.vidangel.com/sitemap.xml          -> movie slugs (the works search index is
                                                      INCOMPLETE: Drive 2011 and Nomadland are
                                                      absent from it entirely)
  2. content/v2/movies/?slug=<slug>                 -> the work record (id, title, year, runtime)
  3. filtering/filter-summary/?catalog_item_id=<id> -> tag_set_id (+ counts; note the param is
                                                      catalog_item_id, work_id is a 400)
  4. bff/filter-preview/<tag_set_id>/               -> THE timeline: runtime + every tag

The bff/ endpoints are undocumented internal API: they can change or start requiring auth
without notice, which is why everything fetched lands in the on-disk cache
(~/.expurgate/vidangel/, .part + os.replace like the rest of the repo). A film whose chain
fails just falls back to a full Expurgate scan — VidAngel is an accelerator, never a
dependency (docs/VIDANGEL.md "Hard-rule collisions").

Tags carry NO word text — only category and timing. The match is by title+year+runtime and
nothing stronger exists (the search index has no IMDB/TMDB ids), so the matcher scores a
confidence and review must show it, not hide it.
"""
import json
import os
import re
import urllib.parse
import urllib.request

BASE = "https://api.vidangel.com/api/"
SITEMAP_URL = "https://www.vidangel.com/sitemap.xml"
UA = "Expurgate (local filter, python-urllib)"
TIMEOUT = 30
DEFAULT_CACHE = os.path.expanduser("~/.expurgate/vidangel")

# Matcher floor. Below this, the film gets a full scan and no seeds.
MIN_SCORE = 0.60

# V0's measured correspondence (docs/VIDANGEL.md "V0 results"): VidAngel top-level titles ->
# Expurgate categories. Keyed by the ROOT title string, so VidAngel renaming a leaf is
# survivable; only a renamed ROOT costs a mapping.
ROOT_MAP = {
    "Language": "language",
    "Nudity": "nudity",
    "Violence": "violence",
}
UNMAPPED = "unmapped"  # leaves under no root at all: the anonymous-tree gap (Babe leaves 13, 26;
#                      Drive leaves 74, 13). Generic label; the scan is the source of truth there.


# ---- PURE --------------------------------------------------------------------------------------------

def normalize_title(title):
    """PURE. Lowercase, drop leading articles, strip 4-digit years and all punctuation.
    'The Drive (2011)' and 'drive' are the same film as far as matching is concerned."""
    t = (title or "").lower().strip()
    t = re.sub(r"^\s*the\s+", "", t)
    t = re.sub(r"\b(19|20)\d{2}\b", " ", t)
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return " ".join(t.split())


def slugify(title):
    """PURE. Normalized title -> the slug head VidAngel uses (space -> dash, alnum only)."""
    return re.sub(r"[^a-z0-9]+", "-", normalize_title(title)).strip("-")


def score_work(local_title, local_year, local_runtime_s, work):
    """PURE. (score 0..1, reasons). Is `work` the film described locally?

    Weights: title exact 0.50 / partial 0.30, year exact 0.25 / +-1 0.10, runtime within 2%
    0.25 / within 10% 0.10, runtime outside 10% SUBTRACTS 0.30 (docs/VIDANGEL.md Risks 3:
    theatrical-vs-extended mismatch is minutes off and no affine map fixes it)."""
    reasons = []
    if not isinstance(work, dict):
        return 0.0, ["no work record"]
    lt = normalize_title(local_title)
    wt = normalize_title(work.get("title"))
    if not lt or not wt:
        return 0.0, ["missing title"]
    score = 0.0
    if lt == wt:
        score += 0.50
        reasons.append("title exact")
    elif lt in wt or wt in lt:
        score += 0.30
        reasons.append("title partial (%r vs %r)" % (lt, wt))
    else:
        reasons.append("title mismatch (%r vs %r)" % (lt, wt))
    try:
        ly = int(local_year)
    except (TypeError, ValueError):
        ly = None
    wy = work.get("year")
    if ly is not None and wy is not None:
        try:
            wy = int(wy)
        except (TypeError, ValueError):
            wy = None
    if ly is not None and wy is not None:
        if wy == ly:
            score += 0.25
            reasons.append("year exact")
        elif abs(wy - ly) <= 1:
            score += 0.10
            reasons.append("year off by one")
        else:
            reasons.append("year mismatch (%s vs %s)" % (wy, ly))
    try:
        lr = float(local_runtime_s)
        wr = float(work.get("runtime"))
        if lr > 0 and wr > 0:
            rel = abs(wr - lr) / lr
            if rel <= 0.02:
                score += 0.25
                reasons.append("runtime within 2%")
            elif rel <= 0.10:
                score += 0.10
                reasons.append("runtime within 10% (%.1f%%)" % (rel * 100))
            else:
                score -= 0.30
                reasons.append("runtime mismatch (%.1f%% off)" % (rel * 100))
    except (TypeError, ValueError):
        reasons.append("runtime unknown")
    return score, reasons


def pick_work(works, local_title, local_year, local_runtime_s, min_score=MIN_SCORE):
    """PURE. (work, score, reason). The best-scoring candidate above the floor, or (None,
    score, reason) with the best attempt's score so the caller can log a near-miss."""
    best, best_score, best_reason = None, None, "no candidates"
    for w in works or []:
        score, reasons = score_work(local_title, local_year, local_runtime_s, w)
        if best_score is None or score > best_score:
            # track even negative scores: a near-miss candidate is worth reporting
            best, best_score, best_reason = w, score, "; ".join(reasons)
    if best is None:
        return None, 0.0, "no candidates"
    if best_score < min_score:
        return None, best_score, best_reason
    return best, best_score, best_reason


def slug_candidates(index, title):
    """PURE. Sitemap slugs whose title head matches the local title. VidAngel slugs end in a
    disambiguating hash segment (drive-6bfce); strip it and compare slugified titles."""
    want = slugify(title)
    if not want:
        return []
    out = []
    for s in index or []:
        head = re.sub(r"-[0-9a-f]{4,7}$", "", s)
        if head == want:
            out.append(s)
    return out


def root_of(category_id, categories):
    """PURE. Leaf -> top-level category id (the 9 roots), or the id itself if it is already a
    root. Cycle-safe: an anonymous-tree leaf can point nowhere (Drive leaves 74, 13)."""
    by_id = {c.get("id"): c for c in categories or []}
    cid = category_id
    seen = set()
    while cid in by_id and cid not in seen:
        seen.add(cid)
        parent = None
        for c in by_id.values():
            if cid in (c.get("child_ids") or []):
                parent = c.get("id")
                break
        if parent is None:
            return cid
        cid = parent
    return cid


def extract_tags(preview):
    """PURE. Preview JSON -> normalized tag list, each
    {start, end, tag_id, leaf_id, leaf, root, mapped_to}. `mapped_to` is the Expurgate
    category via ROOT_MAP on the ROOT title, or 'unmapped' when the leaf resolves to no
    known root — V0 measured exactly that gap (Drive leaves 74 and 13)."""
    if not isinstance(preview, dict):
        return []
    cats = preview.get("categories") or []
    titles = {c.get("id"): c.get("display_title") for c in cats if isinstance(c, dict)}
    out = []
    for t in preview.get("tags") or []:
        if not isinstance(t, dict):
            continue
        root_id = root_of(t.get("category_id"), cats)
        root_title = titles.get(root_id) or ""
        out.append({
            "start": float(t.get("start_approx", 0) or 0),
            "end": float(t.get("end_approx", 0) or 0),
            "tag_id": t.get("id"),
            "leaf_id": t.get("category_id"),
            "leaf": titles.get(t.get("category_id")) or "",
            "root": root_title,
            "mapped_to": ROOT_MAP.get(root_title, UNMAPPED),
        })
    out.sort(key=lambda x: x["start"])
    return out


def cache_path(cache_dir, key):
    """PURE. Where a fetched response is cached. Key-named so the same tag_set is fetched
    once however it was requested."""
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(key))
    return os.path.join(cache_dir, safe + ".json")


def url_movie_by_slug(slug):
    """PURE. Step 2 of the chain."""
    return BASE + "content/v2/movies/?slug=" + urllib.parse.quote(str(slug))


def url_search(query):
    """PURE. Step 1's weak sibling: works search (index is incomplete, tried first anyway —
    it is one GET and resolves most titles)."""
    return BASE + "content/v2/works/?query=" + urllib.parse.quote(str(query)) + "&limit=20"


def url_summary(catalog_item_id):
    """PURE. Step 3 of the chain."""
    return BASE + "filtering/filter-summary/?catalog_item_id=%s" % urllib.parse.quote(str(catalog_item_id))


def url_preview(tag_set_id):
    """PURE. Step 4 of the chain."""
    return BASE + "bff/filter-preview/%s/" % urllib.parse.quote(str(tag_set_id))


def parse_sitemap(xml_text):
    """PURE. sitemap.xml -> sorted movie slugs. 3454 slugs as of 2026-12-25."""
    slugs = set()
    for loc in re.findall(r"<loc>([^<]+)</loc>", xml_text or ""):
        m = re.search(r"/movie/([^/]+)/?", loc)
        if m:
            slugs.add(m.group(1))
    return sorted(slugs)


# ---- network (thin; everything cached) ----------------------------------------------------------------

def get_json(url, cache_dir=None, key=None, refresh=False, timeout=TIMEOUT):
    """Fetched once, cached indefinitely — VidAngel's data is static. A corrupt cache file is
    deleted and refetched, never blessed. Cache failures (disk, perms) degrade to no cache."""
    path = cache_path(cache_dir, key) if (cache_dir and key) else None
    if path and not refresh and os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except (ValueError, OSError):
            try:
                os.remove(path)
            except OSError:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    if path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp = path + ".part"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return data


def _get_text(url, cache_dir=None, key=None, refresh=False, timeout=TIMEOUT):
    path = cache_path(cache_dir, key) if (cache_dir and key) else None
    if path and not refresh and os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except (ValueError, OSError):
            try:
                os.remove(path)
            except OSError:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", "replace")
    if path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp = path + ".part"
            with open(tmp, "w") as f:
                json.dump({"xml": text}, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return text


def sitemap_movie_slugs(cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    """The full movie slug index. Cached like everything else; the sitemap changes slowly."""
    try:
        blob = _get_text(SITEMAP_URL, cache_dir, "sitemap", refresh, timeout)
        xml = blob.get("xml", "") if isinstance(blob, dict) else blob
        return parse_sitemap(xml)
    except Exception:
        return []


def search_works(query, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    try:
        d = get_json(url_search(query), cache_dir, "search-%s" % normalize_title(query),
                     refresh, timeout)
        return d.get("results") or []
    except Exception:
        return []


def work_by_slug(slug, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    try:
        d = get_json(url_movie_by_slug(slug), cache_dir, "movie-%s" % slug, refresh, timeout)
        results = d.get("results") or []
        return results[0] if results else None
    except Exception:
        return None


def filter_summary(catalog_item_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    try:
        d = get_json(url_summary(catalog_item_id), cache_dir, "summary-%s" % catalog_item_id,
                     refresh, timeout)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def filter_preview(tag_set_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    try:
        d = get_json(url_preview(tag_set_id), cache_dir, "preview-%s" % tag_set_id,
                     refresh, timeout)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def timeline_for(local_title, local_year, local_runtime_s, cache_dir=DEFAULT_CACHE,
                 refresh=False, timeout=TIMEOUT):
    """(timeline, None) or (None, reason). NEVER raises: a dead chain means scan-only, not a
    failed film. timeline = {work, work_id, tag_set_id, summary, preview, tags} with tags
    from extract_tags (normalized, mapped_to per ROOT_MAP).

    Lookup order: works search first (one GET, resolves most titles), then the sitemap slug
    index for the titles the incomplete search index does not have (Drive, Nomadland)."""
    if not normalize_title(local_title):
        return None, "no title"
    candidates = list(search_works(local_title, cache_dir, refresh, timeout))
    work, score, reason = pick_work(candidates, local_title, local_year, local_runtime_s)
    if work is None:
        for slug in slug_candidates(sitemap_movie_slugs(cache_dir, refresh, timeout),
                                    local_title)[:5]:
            w = work_by_slug(slug, cache_dir, refresh, timeout)
            if w:
                candidates.append(w)
        work, score, reason = pick_work(candidates, local_title, local_year, local_runtime_s)
    if work is None:
        return None, "no VidAngel work matched %r (%s, best score %.2f)" % (
            local_title, reason, score)
    work_id = work.get("id")
    summary = filter_summary(work_id, cache_dir, refresh, timeout)
    tag_set_id = (summary or {}).get("tag_set_id")
    if not tag_set_id:
        return None, "work %s matched but filter-summary returned no tag_set_id" % work_id
    preview = filter_preview(tag_set_id, cache_dir, refresh, timeout)
    if not preview or not preview.get("tags"):
        return None, "tag_set %s returned no tags" % tag_set_id
    return {
        "work": work,
        "work_id": work_id,
        "tag_set_id": tag_set_id,
        "match_score": score,
        "match_reason": reason,
        "summary": summary or {},
        "preview": preview,
        "tags": extract_tags(preview),
    }, None