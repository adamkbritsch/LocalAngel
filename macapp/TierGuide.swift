import Foundation

// WHAT EACH TIER ACTUALLY FILTERS, IN VIDANGEL'S OWN EDITOR VOCABULARY.
//
// Adam, 2026-12-26: "the filters themselves are not explaining at all, they should directly
// reflect what would show up in VidAngel's editor." The tier picker was three bare letters
// (G / PG / PG-13) and nothing else — a choice nobody can read is not a choice. The category
// names below are the leaf titles VidAngel's editor itself lists, as measured live and pinned
// in engine/vidangel.py ROOT_MAP (Profanity, Blasphemy, Racial & Bigoted Slurs, Sexual
// Reference, Sex, Nudity & Immodesty, ...), so the breakdown reads like the editor Adam knows.
//
// THE SOURCE OF TRUTH IS THE ENGINE, NOT THIS FILE: lexicon.py TIERS (a word is muted when its
// severity is at or above the tier's floor for its category) and nudity_labels.py
// TIER_THRESHOLD (body-part severities 1..5, masked at or above the floor). The wordings below
// were read off DEFAULT_ENTRIES and the nudity severity table on 2026-12-26; if those tables
// move, these lines move with them.
enum TierGuide {
    struct Line: Identifiable {
        let id = UUID()
        let category: String   // the VidAngel editor's own leaf name
        let treatment: String  // what THIS tier does to that category
    }

    // Per-tier breakdown, keyed by tier id. "Crude & Bodily" has no VidAngel leaf of its own —
    // the engine's crude words (crap/ass/piss/shit) are bodily humour; nearest VidAngel
    // neighbour is Medical & Body Process, which is about surgery, not swearing, so the guide
    // names our category plainly rather than mislabel it.
    static let lines: [String: [Line]] = [
        "G": [
            Line(category: "Racial & Bigoted Slurs", treatment: "Every slur, however mild"),
            Line(category: "Blasphemy", treatment: "Every god-term, reverent use still carded"),
            Line(category: "Profanity", treatment: "Even damn and hell"),
            Line(category: "Sexual Reference", treatment: "Every mention, even \u{201C}sexy\u{201D}"),
            Line(category: "Crude & Bodily", treatment: "Ass, piss and up \u{2014} only \u{201C}crap\u{201D} survives"),
            Line(category: "Nudity & Immodesty / Sex", treatment: "All but the mildest \u{2014} covered flesh counts; belly, armpits, feet and male chest survive"),
        ],
        "PG": [
            Line(category: "Racial & Bigoted Slurs", treatment: "Every slur \u{2014} they all rate severity 4\u{2013}5"),
            Line(category: "Blasphemy", treatment: "Every god-term, reverent use still carded"),
            Line(category: "Profanity", treatment: "Bitch and bastard up \u{2014} damn and hell survive"),
            Line(category: "Sexual Reference", treatment: "Every mention \u{2014} the mildest rate severity 2 and are muted"),
            Line(category: "Crude & Bodily", treatment: "Shit and up \u{2014} crap, ass and piss survive"),
            Line(category: "Nudity & Immodesty / Sex", treatment: "Full exposure only \u{2014} covered flesh survives"),
        ],
        "PG-13": [
            Line(category: "Racial & Bigoted Slurs", treatment: "Every slur \u{2014} they all rate severity 4\u{2013}5"),
            Line(category: "Blasphemy", treatment: "Jesus, christ and goddamn \u{2014} a reverent plain \u{201C}god\u{201D} survives"),
            Line(category: "Profanity", treatment: "Fuck and cunt only \u{2014} damn, hell, bitch and bastard survive"),
            Line(category: "Sexual Reference", treatment: "Dick, prick, slut and whore \u{2014} \u{201C}sexy\u{201D} survives"),
            Line(category: "Crude & Bodily", treatment: "Nothing \u{2014} every crude word survives"),
            Line(category: "Nudity & Immodesty / Sex", treatment: "Full exposure only \u{2014} same as PG"),
        ],
    ]

    // Violence is tier-blind in the engine (lexicon.py TIERS has no violence category and
    // TIER_THRESHOLD only gates nudity), so saying nothing about it would read as an omission;
    // one fixed line under the breakdown keeps the comparison to VidAngel's editor honest.
    static let footnote =
        "Violence and gore are the same at every tier: with a VidAngel list they are chosen per "
        + "film, by kind, and without one the scan raises them as cards. A tier only moves language "
        + "and nudity. Nothing is ever cut out \u{2014} words are muted and scenes go to a black "
        + "screen, so the film keeps its length."

    /// One line for hover help where there is no room for the breakdown (the film header's
    /// tier pill / menu).
    static func blurb(_ tier: String) -> String {
        switch tier {
        case "G":
            return "Mutes every slur, every god-term, damn and hell, every sexual mention and ass-and-up crude words. Blacks out all but the mildest nudity."
        case "PG-13":
            return "Mutes every slur, jesus/christ/goddamn, fuck and cunt only, and dick/prick/slut/whore; no crude words. Blacks out full-exposure nudity."
        default:
            return "Mutes every slur, every god-term, bitch-and-up profanity, every sexual mention and shit-and-up crude words. Blacks out full-exposure nudity."
        }
    }
}
