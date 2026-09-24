"""The whole library as a calibration set, weak-labelled by the rating it already carries.

WHY LIBRARY-WIDE. Every calibration number before this was an artefact of which titles happened to be
picked. Three sitcoms gave 21.8x separation at the PG tier; six harder titles gave 2.4x; twelve gave
2.4x and BELOW 1.0 at the G tier, meaning clean content fired more often than nudity did. A
hand-picked set cannot measure a base rate, and the base rate is the entire question for a label like
MALE_GENITALIA_EXPOSED, which fired four times more on clean content than on positive content.

THE LABEL IS ALREADY THERE AND IT IS FREE. Plex carries a content rating for essentially every item,
and the rating is a statement about exactly the thing being measured. A film rated G or PG does not
contain nudity — that is what the rating means — so every nudity detection in one is a CERTAIN false
positive. In this library that is 319 films and 36 series, which is two orders of magnitude more
negative evidence than any hand-picked set.

THE TWO SIDES ARE NOT EQUALLY STRONG, and saying so is the point of `weak_label` returning a name
rather than a boolean. `clean` is close to certain. `adult` is a CANDIDATE: plenty of R-rated films
are rated for violence or language and contain no nudity at all, so a detection in one is evidence of
very little by itself. `mid` (PG-13, TV-14) is mostly clean with occasional brief nudity, which makes
it the worst of both and is why it is kept separate rather than folded into either.

PLEX REPORTS CONTAINER PATHS. Its media paths come from inside its Docker container — `/media/Movies`,
`/media/vol3/Movies` — and none of them exist on the host, so a sweep built from them samples nothing
and reports 648 successes with zero bytes. The mount table is the only honest source for the
translation; guessing the prefix would work for one volume and silently fail for the other two.
"""

CLEAN_RATINGS = ("G", "PG", "TV-Y", "TV-Y7", "TV-G", "TV-PG", "Approved")
MID_RATINGS = ("PG-13", "TV-14")
ADULT_RATINGS = ("R", "NC-17", "TV-MA", "Not Rated", "Unrated", "X")


def weak_label(content_rating):
    """PURE. "clean" | "mid" | "adult" | "unknown".

    A name rather than a boolean, because the two sides carry very different weight and collapsing
    them would hide that. See the module docstring."""
    r = (content_rating or "").strip()
    if not r:
        return "unknown"
    if r in CLEAN_RATINGS:
        return "clean"
    if r in MID_RATINGS:
        return "mid"
    if r in ADULT_RATINGS:
        return "adult"
    return "unknown"


def is_certain_negative(content_rating):
    """PURE. Can a nudity detection here be called a false positive without looking at it?

    Only for the clean ratings. This is the one claim in the whole calibration that does not need a
    human to verify frame by frame, and it is what makes a library-wide base rate possible."""
    return weak_label(content_rating) == "clean"


def parse_mounts(text):
    """PURE. [(container_path, host_path)] from `docker inspect --format '{{.Source}}|{{.Destination}}'`.

    Sorted by container path LENGTH, longest first, so `/media/vol3/Movies` is matched before
    `/media` — the shorter prefix also matches and would send every volume-3 title to volume 1."""
    pairs = []
    for line in str(text or "").splitlines():
        if "|" not in line:
            continue
        src, dst = line.split("|", 1)
        src, dst = src.strip().rstrip("/"), dst.strip().rstrip("/")
        if src and dst:
            pairs.append((dst, src))
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs


def translate_path(container_path, mounts):
    """PURE. A Plex media path rewritten to where it lives on the host, or the input unchanged.

    Unchanged rather than None when nothing matches: a path that is already a host path — a library
    added outside the container — must survive."""
    p = str(container_path or "")
    for dst, src in mounts or []:
        if p == dst or p.startswith(dst + "/"):
            return src + p[len(dst):]
    return p


def summarise(items):
    """PURE. {label: count} over [{"rating": ...}] — what a sweep is about to be built from."""
    out = {}
    for i in items or []:
        k = weak_label(i.get("rating") if isinstance(i, dict) else i)
        out[k] = out.get(k, 0) + 1
    return out
