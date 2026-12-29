import SwiftUI

// Confirming a removal, and saying what it actually costs.
//
// The honest answer is "less than you would assume", and the sheet says so rather than issuing a
// generic are-you-sure. Removal drops the film from the five-slot queue and ARCHIVES its segment
// map — moved into maps/archived/, byte for byte. A confirmation that implied otherwise would
// train the reflex this dialog exists to interrupt — if every prompt overstates its stakes, all of
// them get dismissed at the same speed.
//
// What IS lost is the film's filter switches: they live on its queue entry, and a film added
// back starts them again where its tier starts them. That is the sentence worth reading, so it is
// the only one that gets any emphasis, and only when there is something to lose.

struct RemoveFilmSheet: View {
    let film: FilmDTO
    var onCancel: () -> Void
    var onConfirm: () -> Void

    /// IS THERE A MAP ON DISK? Keyed on the moment counts, not on the state label: `counts` comes
    /// straight from segmap.counts_by_bucket, which cannot produce anything unless a map exists,
    /// and a film can sit at `unscanned` with a perfectly real map beside it.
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
                // The first question about a finished film is whether its edition goes with it.
                if film.state == "done" {
                    row("checkmark.circle", "Its filtered edition stays on the NAS.")
                }
                if hasWork {
                    row("internaldrive", "Its scan is archived, not deleted.")
                } else if film.state != "done" {
                    row("internaldrive", "Nothing has been scanned yet, so there is nothing to keep.")
                }
                if film.plan != nil {
                    row("slider.horizontal.3",
                        "The filter switches set for it are not kept. Adding it back starts them from \(film.tier ?? "PG") again.",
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
