import SwiftUI

// What VidAngel's list did for the SELECTED film.
//
// VidAngel publishes, per title, where the profanity, nudity and violence are. Expurgate takes
// that list as the authority and pins each entry to the word or scene in THIS file — which only
// works when the file is the same cut VidAngel filtered. So the scan runs a VERSION CHECK first
// (engine/slotfit.py): it looks for the listed words where the list says they are. A file that is
// a different cut is refused outright (user-dictated 2026-12-27), because a list laid over the
// wrong cut mutes and blacks out the wrong seconds with nothing on screen to show it.
//
// None of that is visible in the review itself — a card that came from the list looks exactly
// like one the scan found — so this panel says whether the list was used and on what evidence.
// It is a disclosure, not a control: nothing here is changeable.

struct VidAngelCard: View {
    let info: VidAngelDTO?

    /// The version check in one plain sentence. Shared with the header glyph's hover so the two
    /// can never describe the same film differently.
    static func verdictLine(_ v: VidAngelDTO) -> String {
        let found = v.n_anchors ?? 0
        let listed = v.typed ?? 0
        switch v.verdict ?? "" {
        case "fits":
            return "the same version as VidAngel's: \(found) of \(listed) listed words found where the list says"
        case "different_cut":
            return "a different cut from the one VidAngel filtered, so the list was not used"
        case "no_match":
            return "the listed words are not where the list says, so the list was not used"
        case "unverified":
            return "the version could not be checked (too few listed words were heard), so the list was not relied on"
        default:
            // A record written before the version check existed.
            return "\(v.seeded ?? 0) moments came from the list; this scan predates the version check"
        }
    }

    private var fits: Bool { info?.verdict == "fits" }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if let info = info, info.matched != true {
                Text(info.reason ?? "no reason recorded")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                    .fixedSize(horizontal: false, vertical: true)
            } else if let info = info {
                Text(VidAngelCard.verdictLine(info).prefix(1).uppercased()
                     + VidAngelCard.verdictLine(info).dropFirst() + ".")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(fits ? DS.steel : DS.steelBright)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(rows(info), id: \.0) { row($0.0, $0.1) }
                if let r = info.reasons, !r.isEmpty {
                    Text(r.joined(separator: " · "))
                        .font(.system(size: 9)).foregroundStyle(DS.steelDim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text("VIDANGEL")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
            if let info = info, info.matched == true {
                // Brightness, not hue: a list that was used sits back, one that was refused
                // comes forward, because that is the case a reviewer has to know about.
                Pill(systemImage: fits ? "checkmark" : "exclamationmark.triangle",
                     text: fits ? "list used" : "list not used")
                if fits {
                    Pill(systemImage: "sparkles", text: "\(info.seeded ?? 0) moments from the list")
                }
            } else if info == nil {
                Text("not checked: scanned before the list was used")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            } else {
                Text("no list for this film")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            }
            Spacer()
        }
    }

    /// (label, value) lines in the order a reviewer weighs them: what matched, what the list
    /// holds, and where this file sits against it.
    private func rows(_ info: VidAngelDTO) -> [(String, String)] {
        var out: [(String, String)] = []
        out.append(("title", (info.title ?? "?") + (info.year.map { " (\($0))" } ?? "")))
        let tags = info.tags ?? 0
        let unmapped = info.unmapped_tags ?? 0
        var tagText = "\(tags) entr\(tags == 1 ? "y" : "ies")"
        if unmapped > 0 { tagText += ", \(unmapped) of a kind Expurgate does not filter (kissing, credits)" }
        out.append(("list", tagText))
        if fits, let o = info.offset {
            // The one number the check produces: the same cut is the list's clock plus one fixed
            // offset, and a reader comparing two releases wants to see it.
            out.append(("offset", String(format: "this file runs %+.2f s against the list", o)))
        }
        return out
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Text(label.uppercased())
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
                .frame(width: 64, alignment: .leading)
            Text(value)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(DS.steel)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
