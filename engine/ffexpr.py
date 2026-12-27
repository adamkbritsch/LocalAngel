"""ffmpeg expressions built from a list.

FFMPEG REFUSES AN EXPRESSION NESTED MORE THAN 100 DEEP, and what it says when it does is "Cannot
allocate memory". A sum written the obvious way, between(..)+between(..)+..., is as deep as it is
long, so the 101st window was one too many. Measured 2026-12-27 on ffmpeg 8.1.4 (the Mac) and
9.0.2 (the Ally): 100 terms parse, 101 do not; a sum split into bracketed halves parses at 5,000.

Two places wrote the flat sum, and both were waiting for a film long enough:
- the word mutes on the dialogue speaker (channels.build_channel_mute_filter). Pulp Fiction
  mutes 522 words at its defaults; the audio stage comes AFTER the encode, so the film would
  have failed there with hours of x265 already spent;
- the scan's frame windows (frames.window_expr), one per marked scene.
Found on a synthetic track before any film reached either. Every argv test passed throughout:
the command was well formed, ffmpeg just would not take it. test_ffexpr asks ffmpeg itself.
"""

FFMPEG_MAX_DEPTH = 100
# Terms chained at one level before the list is halved into brackets. Far enough under the limit
# that a term with arithmetic of its own, and the levels of brackets above it, still fit.
FLAT = 40


def any_of(terms, flat=FLAT):
    """PURE. The SUM of `terms` as one expression ffmpeg accepts, however many there are; ""
    for none. Up to `flat` terms it is the plain sum, exactly as it was always written; past
    that the list is halved into bracketed sums, so the nesting grows with the logarithm of the
    count instead of the count. The value is the same sum either way: 0 outside every window,
    non-zero inside one."""
    terms = [t for t in terms or [] if t]
    if len(terms) <= flat:
        return "+".join(terms)
    half = len(terms) // 2
    return "(%s)+(%s)" % (any_of(terms[:half], flat), any_of(terms[half:], flat))


def depth(n, flat=FLAT):
    """PURE. How deep any_of nests `n` terms, counted the way the limit was measured: one for
    each term chained at a level, one for each pair of brackets around it."""
    n, levels = int(n), 0
    while n > flat:
        n = (n + 1) // 2
        levels += 1
    return levels + n
