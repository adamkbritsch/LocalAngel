#!/usr/bin/python3
"""What a muted word becomes where the switch "Silly words" is off: the plain word a person would say instead.

Which word stands for a swear word is in pairs.py: one, for all its forms and at every level. The code that puts it in is
sillyword.py's. This is only the other list:
    TABLE   for PG-13 and PG
    MILD    for an edition that mutes "jerk" and "dummy" as well (G): of the words that stand for a slur, a word of the body
            or an everyday word, those that it would mute itself are said milder

THE RULES OF THE LIST
  - Never a word our own list knows (lexicon.py), at any level, and never a double meaning.
  - A slur is one plain word at every level: sillyword.PLAIN.

PURE."""
import everyday
import sillyword

_LIST = (dict(everyday.PHRASES_PLAIN, **sillyword.phrases(False)), sillyword.words(False), "%s", sillyword.off(False), sillyword.roots(False))
TABLE = sillyword.Table(*_LIST + (None, everyday.PLAIN))

# {what a list says at PG: what it says at G}.
MILDER = {
    "jerk": "clown", "jerks": "clowns", "idiot": "oaf", "dummy": "goof", "dummies": "goofs", "fool": "goof",
    "chump": "sap", "chumps": "saps", "twit": "ninny", "twits": "ninnies", "gay": "different",
    "crazy": "wild", "stupid": "silly", "lame": "poor", "weird": "odd", "ugly": "plain", "nasty": "awful",     # "...-ass"
}
MILD = sillyword.Table(*_LIST + (MILDER, everyday.PLAIN))
