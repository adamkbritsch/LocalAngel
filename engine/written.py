"""Which of VidAngel's marks are SEEN in the picture: a word on a sign, a shirt, a phone, a board.

WHY (2026-12-29): the mark of a word says that the word is there, not where. One that is only written
was treated like one that is said: something was muted for nothing, and the word stayed in the picture.
And VidAngel has a heading of its own for a swear word that is seen, which its free list leaves out, so
nothing at all happened with those (TWIN).

What tells the two apart is the sentence VidAngel's people wrote. It is read a clause at a time: who or
what does something (a poster, somebody, a word), and what is done (it is painted somewhere, it is said).
IN DOUBT IT IS SAID AS WELL: taking a mute away from a word that is said is the worse mistake.

Nothing here knows a film, and no sentence of VidAngel's stands in the code or its tests."""
import re

# The hidden heading: a leaf here is the same word as the leaf thirteen before it, seen instead of said.
TWIN = {leaf: leaf - 13 for leaf in range(65, 78)}


def _set(text):
    return frozenset(text.split())


# What can only be read, wherever it stands at the head of a clause.
_THING = _set("""
    sign signs billboard billboards banner banners poster posters placard placards sticker stickers label labels
    card cards note notes notebook notepad letter letters list lists page pages passage passages webpage webpages
    website websites site document documents paper papers book books magazine magazines newspaper newspapers article
    articles headline headlines title titles caption captions subtitle subtitles credit credits cover covers screen
    screens computer phone board blackboard chalkboard whiteboard graffiti writing text texts message messages
    e-mail e-mails email emails post posts tweet tweets meme memes emoji emojis tattoo tattoos flyer flyers leaflet
    pamphlet brochure menu badge mug plate image images picture pictures photo photos photograph photographs drawing
    drawings record form script diary journal ad ads advert adverts advertisement advertisements post-it posting
    postings blog blogs profile profiles textbook textbooks""")
# Words, which are said or written: what is done with them tells.
_WORDS = _set("""
    word words phrase phrases term terms name names slogan slogans comment comments remark remarks statement
    statements joke jokes pun puns innuendo innuendos euphemism euphemisms reference references insult insults slur
    slurs quote quotes line lines number numbers password conversation conversations allegation allegations wording
    lettering description descriptions""")
_VOICE = _set("voice voices song songs lyric lyrics singer singers commercial commercials radio television tv recording")
_CLOTHES = _set("""shirt shirts t-shirt t-shirts tshirt tee sweater sweatshirt hoodie jacket jackets cap caps hat hats
    apron uniform vest costume underwear sweatpants pants dress""")
# On paper for certain, where an advertisement alone may be one on television.
_PRINT = _set("magazine newspaper written printed online internet personal classified")
_ADS = _set("ad ads advert adverts advertisement advertisements")
_NAMES = _set("name names")
_PEOPLE = _set("""man men woman women boy boys girl girls guy guys lady ladies he she they people person somebody
    someone child children kid kids baby babies teen teens teenager teenagers couple crowd group animal animals creature
    creatures robot robots character characters comedian student students teacher teachers officer officers doctor
    doctors nurse nurses soldier soldiers host actor actors actress friend friends father mother son daughter brother
    sister wife husband parents driver guard guards pilot pilots comic""")
_ARTICLES = _set("a an the another his her their two three several some many multiple")
_WORD = _set("word words phrase term")
# Things that are also what somebody does: "a man signs papers", "two signs mention".
_DONE_TOO = _set("signs texts text posts post notes covers records pictures")

_RUDE = _set("""crude rude sexual suggestive derogatory racist bigoted vulgar obscene profane offensive explicit
    inappropriate dirty lewd childish mean insulting written online several multiple many some two three four five
    a an the this that his her their its another other more of social signed sexually""")
_STOP = _set("""on in of by from with about for at between to near behind under over above beside inside into across
    around through during after before without against toward towards , : that which who whose where when and or is are was were be
    been can could has have had does do did will would may might""")

# What somebody does with the mouth. The second kind is also a thing ("two comments"): the word before it tells.
_SAYS = _set("""
    say says said saying tell tells told telling ask asks asked asking talk talks talked talking speak speaks speaking
    discuss discusses discussing mention mentions mentioning refer refers referring describe describes describing use
    uses using sing sings singing shout shouts shouting yell yells yelling scream screams screaming whisper whispers
    whispering repeat repeats repeating imply implies implying suggest suggests suggesting explain explains explaining
    claim claims accuse accuses threaten threatens warn warns offer offers propose proposes invite invites admit admits
    confess confesses apologize apologizes argue argues arguing complain complains compliment compliments compare
    compares read reads reading recite recites announce announces exclaim exclaims swear swears curse curses mock
    mocks tease teases taunt taunts greet greets reply replies respond responds wonder wonders interpret interprets
    make makes making call calls calling brag brags boast boasts express expresses state states agree agrees order
    orders beg begs demand demands urge urges encourage encourages instruct instructs convince persuade chat chats
    chatting gossip gossips flirt flirts lie lies pretend pretends sound sounds moan moans heard""")
_SAYS_OR_THING = _set("""comment comments joke jokes remark remarks reference references insult insults name names list
    lists quote quotes question questions answer answers label labels nickname nicknames""")
_SILENT = _set("""look looks looking show shows showing hold holds holding walk walks walking stand stands standing
    sit sits sitting see sees watch watches watching kiss kisses point points open opens find finds hand hands give
    gives take takes seen shown visible hang hangs laugh laughs smile smiles wear wears wearing carry carries""")

_SHOWN = (r"(?:seen|visible|shown|displayed|written|printed|painted|typed|listed|spelled|scratched|carved|scrawled|"
          r"scribbled|engraved|tattooed|drawn|posted|projected|stitched)")
_BE = r"(?:is|are|was|were|be|been|being)"
_IS_SHOWN = re.compile(r"\b%s\s+(?:\w+ly\s+|also\s+)?%s\b(?!\s+(?:as|to)\b)" % (_BE, _SHOWN))
_IS_WRITTEN = re.compile(r"\b%s\s+(?:\w+ly\s+|also\s+|seen\s+|shown\s+)?(?:%s)\b"
                         % (_BE, _SHOWN[3:-1].replace("seen|visible|shown|displayed|", "")))
_WRITTEN_ON = re.compile(r"\b(?:written|printed|painted|tattooed|scrawled|scribbled|carved|typed|stitched|drawn)\s+"
                         r"(?:on|in|across|into|over|down)\b")
_IS_HEARD = re.compile(r"\b%s\s+(?:\w+ly\s+)?(?:heard|mentioned|discussed|sung|said|spoken|read|used|made|told|"
                       r"shouted|yelled|referenced|described|called|repeated)\b" % _BE)


def _any(words):
    return r"(?:%s)" % "|".join(sorted((re.escape(w) for w in words), key=len, reverse=True))


_ON_A_THING = re.compile(r"\b(?:on|in|across|inside)\s+(?:(?:a|an|the|his|her|their|its|some|several|two)\s+)?"
                         r"(?:[\w'-]+\s+){0,3}?%s\b" % _any(_THING - _set("form record")))
_PRINTED = re.compile(r"\b(?:shows?|displays?|written|printed)\b")
_FILLS = re.compile(r"\bfills?\s+(?:[\w']+\s+){0,3}(?:screens?|pages?)\b")
_THING_SHOWN = re.compile(r"\b%s\s+(?:can\s+be|could\s+be|%s)\s+(?:\w+ly\s+|also\s+)?%s\b(?!\s+(?:as|to)\b)"
                          % (_any(_THING | _WORDS), _BE, _SHOWN))
_IS_TITLE = re.compile(r"\bis\s+the\s+title\s+of\b")
_LABELLED = re.compile(r"\b%s\s+label+ed\b" % _BE)
_IN_CREDITS = re.compile(r"\bin\s+(?:the|a|some)\s+(?:\w+\s+)?credits\b")
# Somebody wears, holds, shows or has it, and what is worn or held says something.
_SAYS_ON_IT = (r"(?:that\s+\w+|which\s+\w+|saying|reading|with|about|mentioning|referring|of\s+(?:a|an|the)\s+\w+\s+%s)"
               % _any(_WORDS))
_HELD = re.compile(r"\b(?:holds?|holding|carry|carries|carrying|waves?|waving|raises?|raising|shows?|showing|displays?|"
                   r"displaying|hangs?|hanging|has|have|having|puts?)\b.*?\b%s\s+%s\b" % (_any(_THING), _SAYS_ON_IT))
_WORN = re.compile(r"\b(?:wears?|wearing|wore|in|has|have)\b.*?\b%s\s+%s\b" % (_any(_CLOTHES), _SAYS_ON_IT))
_RUDE_CLOTHES = re.compile(r"\b(?:crude|rude|sexual|suggestive|derogatory|racist|bigoted|vulgar|obscene|profane|"
                           r"offensive|explicit|inappropriate|lewd)\s+%s\b" % _any(_CLOTHES))
# "with a crude phrase on it", "a list on it that includes a lover"
_ON_IT = re.compile(r"\b%s\s+(?:[\w-]+\s+)?on\s+(?:it|them|him|her|his|their)\b" % _any(_WORDS))
_THING_THAT = re.compile(r"\b%s\s+(?:[\w-]+\s+){0,2}(?:that|which)\s+(?:says?|reads?|includes?|mentions?|refers?|"
                         r"references?|contains?|lists?|shows?)\b" % _any(_THING))
_TATTOO = re.compile(r"\btattoos?\b|\btattooed\b")
_SENDS = re.compile(r"\b(?:sends?|sending|exchang(?:es?|ing)|receives?|gets?|types?|typing|writes?|writing)\b"
                    r"(?!.*\bvoice\b).*?\b(?:texts?|messages?|e-?mails?|letters?|notes?)\b")
_WRITES = re.compile(r"\b(?:writes?|types?|typing|scribbles?|scrawls?|tweets?|texting)\b")
_TEXTS = re.compile(r"(?<!\ba)(?<!\bthe)\s(?:texts?|posts?|e-?mails?)\s+(?:a|an|the|his|her|their|another|each|him|"
                    r"them|about|that|to|back)\b")
_BY_LETTER = re.compile(r"\b(?:in\s+(?:a|an|the|his|her|their)|over|via|by|through)\s+(?:[\w-]+\s+)?(?:messages?|texts?|"
                        r"messaging|letters?|e-?mails?|notes?|posts?)\b")
# A SYMBOL IS NO WORD (2026-12-29): a flag, a costume or men in white hoods stand under the headings of the words too. Nobody
# says them and there is nothing to read. What is written beside one is: a slogan, or the three letters on a sheet of paper.
_SYMBOL = re.compile(r"\b(?:swastikas?|kkk|(?:confederate|racial|racist|nazi)\s+flags?|"
                     r"(?:offensive|racist|bigoted|derogatory)\s+costumes?)\b")
_SLOGAN = re.compile(r"\bwhite\s+(?:power|pride)\b")
_LETTERS = re.compile(r"\bkkk\b")
_CAPTIONS = re.compile(r"\b(?:captions|subtitles)\b", re.I)
_VERB = _SAYS | _SILENT | _set("""is are was were has have can could writes write writing types type typing sends
    send exchange exchanges exchanging fill fills contain contains include includes advertise advertises""")
_PARTICIPLE = _set("written seen shown drawn")
_PHRASE = re.compile(r"[a-z0-9*&#$@'-]+|[,:]")


def _tokens(text):
    return _PHRASE.findall(text.lower().replace("\u2019", "'"))


def _verb_here(words, i):
    """Is words[i] what is DONE, when it could be a thing as well ("a man comments", "two comments")? PURE."""
    before = words[i - 1] if i else ""
    return before == "and" or bool(before) and before not in _RUDE and before not in _STOP


def _heads(words):
    """The kinds of what a clause speaks of: "a magazine and a man's voice" is a thing and a voice. PURE."""
    kinds, phrase = [], []

    def close():
        if any(w not in _RUDE for w in phrase):
            kinds.append((_kind(phrase), phrase[-1]))
        del phrase[:]

    for i, w in enumerate(words):
        if w in ("and", "or", ",") and phrase:
            close()
        elif w.endswith(("'s", "s'")):
            del phrase[:]                               # whose it is says nothing about what it is
        elif w in _STOP or _begins_doing(phrase, w, words[i + 1] if i + 1 < len(words) else ""):
            break
        elif w in _ARTICLES and any(p not in _RUDE for p in phrase):
            break                                       # "a teacher grabs | a book": a verb nobody listed
        else:
            phrase.append(w)
    close()
    return kinds or [("somebody", "")]


def _begins_doing(phrase, w, after):
    """Does `w` begin what is done, behind the words of who does it? `after` is the word behind it. PURE."""
    last = phrase[-1] if phrase else ""
    if last in _RUDE or w in _STOP:
        return False
    if last in _PEOPLE:
        return True
    if w in _DONE_TOO:
        return (bool(last) and last not in _THING and after not in _VERB
                and (w.endswith("s") or after not in _THING | _WORDS)
                and (after not in _STOP or after in ("a", "to", "about", "that")))
    if w in _SAYS_OR_THING:
        return bool(last) and last not in _WORDS and after not in _VERB and (last not in _THING or bool(after))
    if w in _THING | _WORDS:
        return False
    if w in _VERB | _PARTICIPLE:
        return True
    if last in _THING | _WORDS | _VOICE | _CLOTHES:     # "a poster suggests", "two posters suggest", not "a card game"
        return w.endswith(("s", "ing", "ed", "ly")) or last.endswith("s")
    return False


def _kind(phrase):
    """What the words before a verb stand for. PURE."""
    head = phrase[-1]
    if head in _VOICE or _set("voice recorded answering radio television tv") & set(phrase):
        return "voice"
    if head in _THING:
        strange = [w for w in phrase[:-1] if w not in _RUDE | _THING | _WORDS | _PRINT]
        if len(strange) > 1 and any(w.endswith(("s", "ed", "ing")) for w in strange):
            return "somebody"                           # "a baker flings papers", not "a high school sign"
        if head in _ADS and not _PRINT & set(phrase):
            return "ad"
        return "thing"
    if head in _WORDS or _WORD & set(phrase):           # "the word saucy"
        return "thing" if (_THING | _PRINT) & set(phrase) else "words"
    return "clothes" if head in _CLOTHES else "somebody"


def _clauses(sentence):
    """A sentence in the parts that each have their own doer: "... while a sign is shown". PURE."""
    out = [sentence]
    for between in (r"\s+while\s+", r"\s+as\s+(?=(?:an?|the|he|she|they|two|several|another)\b)",
                    r",\s+(?:and|but)\s+(?=(?:an?|the|he|she|they|two|several|another|his|her)\b)",
                    r"\s+and\s+(?=(?:an?|the|two|several)\b[^,]*\b(?:can\s+be|%s)\s+%s\b)" % (_BE, _SHOWN)):
        parts = []
        for clause in out:
            pieces = re.split(between, clause, flags=re.I)
            kept = [pieces[0]]
            for piece in pieces[1:]:
                if _does(kept[-1]) and _does(piece):
                    kept.append(piece)
                else:
                    kept[-1] += " and " + piece
            parts.extend(kept)
        out = parts
    return out


def _does(clause):
    """Is anything done in it at all? PURE."""
    words = _tokens(clause)
    return any(w in _VERB and w not in _THING or _begins_doing(words[:i], w, "".join(words[i + 1:i + 2]))
               for i, w in enumerate(words))


def _all_clauses(tag):
    """Every clause of what was written of a mark. PURE."""
    return [clause for sentence in re.split(r"(?<=[.!?;])\s+", str(tag.get("description") or ""))
            for clause in _clauses(sentence.strip(" .!?;"))]


def _is_written_there(text):
    """Are a slogan or the three letters written there, with nobody saying them? PURE."""
    return bool(_SLOGAN.search(text) and _IS_SHOWN.search(text)
                or _LETTERS.search(text) and (_ON_A_THING.search(text) or _IS_WRITTEN.search(text)))


def _shows_a_symbol(clause):
    """Is a symbol all that a clause shows, with nobody speaking of it and no words beside it? PURE."""
    words, text = _tokens(clause), " ".join(_tokens(clause))
    return (bool(_SYMBOL.search(text)) and not _is_written_there(text)
            and not set(words) & (_SAYS | _SAYS_OR_THING | _WORDS))


def _clause(clause):
    """What one clause says of its word: "seen", "said", both, or neither. PURE."""
    words, text = _tokens(clause), " ".join(_tokens(clause))
    if _is_written_there(text):
        return {"seen"}
    kinds = _heads(words)
    names = {k for k, _h in kinds}
    if not _does(clause):                               # "A rude meme.": there it is, and nothing tells how
        return {"seen", "said"} if "thing" in names and words[0] in ("a", "an", "the", "two", "several") else set()
    shown = bool(_IS_SHOWN.search(text) or _THING_SHOWN.search(text) or re.search(r"\bcan be %s\b" % _SHOWN, text))
    out = set()
    heard = _IS_HEARD.search(text)
    if "thing" in names or "ad" in names:
        if heard and not shown:                         # "is mentioned", unless it is so "in a newspaper"
            return {"seen"} if _ON_A_THING.search(text[heard.end():]) else {"said"}
        out.add("seen")
        if names - {"thing", "ad"} or "ad" in names and not (shown or _PRINTED.search(text) or _ON_A_THING.search(text)):
            out.add("said")
        return out
    if "words" in names or "clothes" in names or "voice" in names:
        if shown or _WRITTEN_ON.search(text) or _FILLS.search(text):
            out.add("seen")
        elif "words" in names and _ON_A_THING.search(text) and not heard:
            out.add("seen")
        elif "clothes" in names and any(w in _WORDS or w in _SAYS for w in words):
            out.add("seen")
        elif "voice" in names and _IN_CREDITS.search(text):
            out |= {"seen"} if re.search(r"\b(?:titles?|named|listed)\b", text) else {"seen", "said"}
        elif any(h in _NAMES for _k, h in kinds) and not heard:
            out |= {"seen", "said"}
        if "somebody" in names or heard and "heard" in words or not out:
            out.add("said")
        return out
    return _somebody(words, text)


def _somebody(words, text):
    """The same where somebody, or something nobody listed, does it. PURE."""
    at = None
    for i, w in enumerate(words):
        if w in _SAYS and not (i and words[i - 1] in ("that", "which") and i > 1
                               and words[i - 2] in _THING | _CLOTHES):
            at = i
        elif w in _SAYS_OR_THING and _verb_here(words, i):
            at = i
        if at is not None:
            break
    before = " ".join(words if at is None else words[:at])
    out = set()
    if _LABELLED.search(before):
        return {"seen", "said"}
    if any(r.search(before) for r in (_IS_WRITTEN, _WRITTEN_ON, _THING_SHOWN, _IS_TITLE, _HELD, _WORN, _RUDE_CLOTHES,
                                      _ON_IT, _THING_THAT, _TATTOO, _SENDS, _WRITES,
                                      _BY_LETTER)) or _TEXTS.search(before + " to"):
        out.add("seen")
    if at is not None:
        rest = " ".join(words[at:])
        if _BY_LETTER.search(rest) or words[at] in ("mentioned",) and _ON_A_THING.search(rest):
            out.add("seen")
        out.add("said")
    elif not out and not any(w in _SILENT for w in words):
        heard = _IS_HEARD.search(text)
        out.add("seen" if heard and _ON_A_THING.search(text[heard.end():]) else "said")
    return out


def of(tag):
    """(it is seen in the picture, it is said) of one of VidAngel's marks, both False for one that is no
    word's. PURE.

    `tag` is a row of vidangel.extract_tags. A word whose mark takes only the sound keeps its mute whatever the
    sentence says, and so does one with no sentence, or one nobody here can read."""
    if not isinstance(tag, dict):
        return (False, False)
    kind = tag.get("type")
    if tag.get("leaf_id") in TWIN:
        return (False, True) if kind == "audio" else (True, kind != "audiovisual")
    if tag.get("mapped_to") != "language":
        return (False, False)
    clauses = _all_clauses(tag)
    symbols = [c for c in clauses if _shows_a_symbol(c)]
    found = set().union(*[_clause(c) for c in clauses if c not in symbols] or [()])
    if symbols and not found and kind == "audiovisual":
        return (True, False)                            # symbol(): nothing is muted for it, and nothing looked for
    if "seen" not in found:
        return (False, True)
    if _CAPTIONS.search(str(tag.get("description"))):
        found.add("said")                               # a film captions talk that is hard to hear or in another language
    return (True, "said" in found or kind != "audiovisual")


def symbol(tag):
    """Is it a symbol that a mark under a word heading is about (a flag, a costume), and nothing that anybody says or that could
    be read? PURE. It is seen (of), so nothing is muted for it. Nothing is looked for either: who wants it gone has the
    whole screen black. At every level it starts as left in, for a film rated G shows the flag of its time."""
    if not isinstance(tag, dict) or tag.get("mapped_to") != "language" or tag.get("type") != "audiovisual" \
            or tag.get("leaf_id") in TWIN:
        return False
    clauses = _all_clauses(tag)
    return any(map(_shows_a_symbol, clauses)) and not any(_clause(c) for c in clauses if not _shows_a_symbol(c))
