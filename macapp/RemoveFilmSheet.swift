import SwiftUI

// Confirming a removal, and saying what it actually costs.
//
// The honest answer is "less than you would assume", and the sheet says so rather than issuing a
// generic are-you-sure. Removal drops the film from the five-slot queue and ARCHIVES its segment
// map — moved into maps/archived/, byte for byte — so the scan, the shot list, the detections and
// every decision survive on disk and can be moved back by hand. A confirmation that implied otherwise would
// train the reflex this dialog exists to interrupt — if every prompt overstates its stakes, all of
// them get dismissed at the same speed.
//
// There IS one real way to lose work, and it is not this one: re-adding the film later and letting
// it scan again writes a fresh map over the old one. That is the sentence worth reading, so it is
// the only one that gets any emphasis, and only when there is something to lose.

struct RemoveFilmSheet: View {
    let film: FilmDTO
    var onCancel: () -> Void
    var onConfirm: () -> Void

    /// IS THERE A MAP ON DISK? Keyed on the moment counts, not on the state label, because the two
    /// disagree and the counts are the ones telling the truth: `counts` comes straight from
    /// segmap.counts_by_bucket, which cannot produce anything unless a map exists. Keying on
    /// `state == "unscanned"` had this sheet claim "nothing has been scanned yet, so there is
    /// nothing to keep" directly above "19 moments are still undecided" — on a film sitting at
    /// `unscanned` with a perfectly real 22-moment map beside it. Two lines of the same dialog
    /// contradicting each other is worse than either being wrong alone.
    private var hasWork: Bool {
        !(film.counts?.isEmpty ?? true)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Remove this film from the queue?")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(DS.text)

            Text(film.display)
                .font(.system(size: 11))
                .foregroundStyle(DS.text2)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Rectangle().fill(DS.bg))
                .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1))

            VStack(alignment: .leading, spacing: 7) {
                row("tray", "It frees one of the five slots.")
                row("internaldrive", hasWork
                    ? "Its scan and decisions are archived, not deleted — the map moves aside, it does not go away."
                    : "Nothing has been scanned yet, so there is nothing to keep.")
                if film.undecided > 0 {
                    row("questionmark.circle", "\(film.undecided) moment\(film.undecided == 1 ? " is" : "s are") still undecided.")
                }
                if hasWork {
                    row("exclamationmark.triangle",
                        "Adding it back and letting it scan again writes a new map over the old one — that is what would lose the review.",
                        tone: DS.text)
                }
            }

            HStack(spacing: 8) {
                Spacer()
                Button(action: onCancel) { Text("Keep it").font(.system(size: 11)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
                    .keyboardShortcut(.cancelAction)
                Button(action: onConfirm) { Text("Remove").font(.system(size: 11, weight: .semibold)) }
                    .buttonStyle(SteelButtonStyle(lit: true))
            }
        }
        .padding(18)
        .frame(width: 430)
        .background(DS.bg2)
    }

    private func row(_ symbol: String, _ text: String, tone: Color = DS.text2) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: symbol)
                .font(.system(size: 10))
                .foregroundStyle(tone == DS.text ? DS.text : DS.muted)
                .frame(width: 13)
            Text(text)
                .font(.system(size: 11))
                .foregroundStyle(tone)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
