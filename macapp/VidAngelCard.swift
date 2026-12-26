import SwiftUI

// What the VidAngel join did for the SELECTED film (docs/VIDANGEL.md V4).
//
// The join is a piece of invisible machinery: it fetches the free no-auth tag timeline for the
// title parsed out of the file's own path, fits it onto the local timeline (scale + offset), and
// seeds review cards where the local scan found nothing. None of that is visible in the review
// itself — a seeded card looks exactly like a scanned one — so without this panel a reviewer
// cannot tell whether the film was joined at all, how many cards came from it, or, most
// importantly, WHERE the alignment is unreliable and cuts there should lean on the scan alone.
//
// It is a disclosure, not a control, like CalibrationCard: nothing here is changeable. The join
// happens in the scan; this reports it and links the reasoning.

struct VidAngelCard: View {
    let info: VidAngelDTO?

    private var zones: [[Double]] { info?.zones ?? [] }

    /// The whole-film sentinel from engine/align.py: a single zone spanning (0, runtime) means
    /// there were no anchors at all and EVERYTHING is extrapolation — the seeds still map, but
    /// they map by scale alone.
    private var wholeFilmUnreliable: Bool {
        guard zones.count == 1, let z = zones.first, z.count == 2 else { return false }
        return z[0] <= 0.0
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if let info = info, info.matched != true {
                whyNoJoin(info)
            } else if let info = info {
                ForEach(matchedRows(info), id: \.0) { row($0.0, $0.1) }
                if !zones.isEmpty { zoneRow }
                if let r = info.reasons, !r.isEmpty {
                    Text(r.joined(separator: " · "))
                        .font(.system(size: 9))
                        .foregroundStyle(DS.steelDim)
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
                // The count of SEEDED moments first: that is the fact a reader would otherwise
                // have to infer from cards appearing that no detector fired on.
                Pill(systemImage: "sparkles",
                     text: "\(info.seeded ?? 0) seeded")
                // Then how much of the join the alignment can actually stand on. Brightness, not
                // hue: high confidence sits bright, low sits dim, same ramp as every decision.
                if let c = info.confidence {
                    Pill(systemImage: "arrow.left.and.right",
                         text: String(format: "alignment %.2f", c))
                }
            } else if info == nil {
                Text("not joined — scanned before the join existed")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            } else {
                Text("not joined")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            }
            Spacer()
        }
    }

    private func whyNoJoin(_ info: VidAngelDTO) -> some View {
        Text(info.reason ?? "no reason recorded")
            .font(.system(size: 10))
            .foregroundStyle(DS.steelDim)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// (label, value) pairs — the whole matched state as plain report lines, in the order a
    /// reviewer weighs them: what matched, what it produced, how the alignment stands up.
    private func matchedRows(_ info: VidAngelDTO) -> [(String, String)] {
        var rows: [(String, String)] = []
        let title = (info.title ?? "?") + (info.year.map { " (\($0))" } ?? "")
        rows.append(("match", "\(title)  ·  \(info.match_reason ?? "?") "
                        + (info.match_score.map { String(format: "%.2f", $0) } ?? "")))
        let tags = info.tags ?? 0
        let unmapped = info.unmapped_tags ?? 0
        var tagText = "\(tags) tag\(tags == 1 ? "" : "s")"
        if unmapped > 0 { tagText += ", \(unmapped) outside the cut map" }
        rows.append(("tags", tagText))
        rows.append(("anchors", "\(info.n_anchors ?? 0) local anchor\(info.n_anchors == 1 ? "" : "s")"))
        if let s = info.scale, let o = info.offset {
            rows.append(("fit", String(format: "×%.4f, %+.1f s", s, o)))
        }
        return rows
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

    /// WHERE the alignment is extrapolation. The join maps by a single scale+offset pair; outside
    /// the anchor span that mapping is a guess, and a cut landed there is a cut with no local
    /// evidence under it. The zones are named in film time so the reviewer can cross them against
    /// the coverage strip before trusting a seeded card.
    private var zoneRow: some View {
        HStack(alignment: .top, spacing: 8) {
            Text("UNRELIABLE")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
                .frame(width: 64, alignment: .leading)
            VStack(alignment: .leading, spacing: 2) {
                if wholeFilmUnreliable {
                    Text("Whole film — no anchors; every position is scaled, not measured. "
                         + "Lean on the scan for cuts here.")
                        .font(.system(size: 10))
                        .foregroundStyle(DS.steelBright)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    ForEach(Array(zones.enumerated()), id: \.offset) { _, z in
                        if z.count == 2 {
                            Text("\(stamp(z[0])) – \(stamp(z[1]))")
                                .font(.system(size: 10))
                                .foregroundStyle(DS.steelBright)
                        }
                    }
                }
            }
        }
    }

    private func stamp(_ secs: Double) -> String {
        String(format: "%d:%02d", Int(secs) / 60, Int(secs) % 60)
    }
}