import Foundation

// WHAT EACH TIER STARTS THE SWITCHES AT, IN ONE HOVER LINE.
//
// Adam, 2026-12-26: "the filters themselves are not explaining at all, they should directly
// reflect what would show up in VidAngel's editor." A tier is only where a film's switches
// START (the page shows every one of them), and three bare letters said nothing about where
// that is.
//
// THE SOURCE OF TRUTH IS THE ENGINE, NOT THIS FILE, and these lines were read off it on
// 2026-12-28:
//   - words: lexicon.py TIERS (a word is muted when its severity is at or above the tier's
//     floor for its category) over DEFAULT_ENTRIES;
//   - words that share a switch: plan.FAMILIES. VidAngel files damn, goddamn and God under
//     two leaves that share words, so they are ONE switch, on wherever the level mutes any
//     of them. Until 2026-12-28 this text said damn stays at PG and God and damn at PG-13,
//     read off the word table alone; MEASURED that day, the switch is on at all three.
//   - scenes: plan.py SCENES_OFF_BY_DEFAULT, ROWS_OFF_BY_DEFAULT and WORDS_OFF_BY_DEFAULT
//     (every heading VidAngel marks is filtered unless it is listed there for the tier).
// If those tables move, these lines move with them.
//
// Until that day this file described a nudity detector's thresholds ("Blacks out
// full-exposure nudity", "covered flesh survives") and said violence was "chosen per film".
// None of it was what a film got: with VidAngel's list (the only way a film is made since
// 2026-12-27) every marked scene but a kiss was a black screen at all three tiers, and the
// per-category breakdown that said otherwise was drawn nowhere. It is gone.
enum TierGuide {
    /// One line for hover help on a tier button or the film page's tier menu.
    static func blurb(_ tier: String) -> String {
        switch tier {
        case "G":
            return "G: everything VidAngel marks. Every listed word but \u{201C}crap\u{201D} is muted, and every marked scene is a black screen, kisses included."
        case "PG-13":
            return "PG-13: mutes slurs, Jesus, Christ, fuck, the strong sexual words, and goddamn with God and damn (one switch in VidAngel\u{2019}s list); shit, bitch, ass, piss and hell stay. Graphic violence, nudity, sex, drug use and medical scenes are black screens; non-graphic violence, immodesty and kissing stay."
        default:
            return "PG: mutes slurs, God, Jesus, goddamn and damn (one switch in VidAngel\u{2019}s list), sexual words, bitch, shit and stronger; hell, ass and piss stay. Every marked scene is a black screen except kissing."
        }
    }
}
