import SwiftUI

// What the measurements decided, said out loud.
//
// A calibration that silently disables a label is indistinguishable, on screen, from a detector
// that looked and found nothing — and the difference is enormous. One means the film is clean; the
// other means the tool declined to look. On this machine MALE_GENITALIA_EXPOSED and
// FEMALE_GENITALIA_EXPOSED are both OFF, on 0 true positives out of 28 detections judged by eye,
// and until this panel existed nothing anywhere in the app said so. A reviewer would have read an
// empty nudity queue as a clean film.
//
// It is a disclosure, not a control. Changing a floor from here would be changing it from the one
// place with the least evidence in front of it; the floors come from the measurements and the
// measurements live in files, so this reports and links the reasoning instead.

struct CalibrationLabelDTO: Decodable, Identifiable {
    var label: String?
    var verdict: String?
    var floor: Double?
    var why: String?
    var judged: String?
    var id: String { label ?? UUID().uuidString }
}

struct CalibrationDTO: Decodable {
    var applied: Bool?
    var detail: String?
    var judged_total: Int?
    var labels: [CalibrationLabelDTO]?
    /// "budget" or "recall" — the POSTURE the floors were solved under, and it changes what the
    /// other verdicts mean. Under budget-first a `review` label was cheap enough to keep and a
    /// label that produced mostly false alarms could be switched off. Under recall-first nothing is
    /// ever off, floors are solved to keep every judged true positive, and `review` means a human
    /// or an AI decides. A panel that lists verdicts without saying which posture produced them
    /// cannot be acted on. Absent means a calibration written before the key existed, which was
    /// always budget-first.
    var mode: String?
}

struct CalibrationCard: View {
    let calibration: CalibrationDTO?
    /// In the header popover the rows are the point, so they are always open and the why/hide
    /// control is not offered — the popover's own dismissal is the "hide".
    var asPopover: Bool = false
    @State private var expanded = false

    private var labels: [CalibrationLabelDTO] { calibration?.labels ?? [] }

    /// NOT LOOKED FOR AT ALL. Only `off` belongs here, and folding `unmeasured` in with it was a
    /// live defect: the engine is explicit that they are different (calibration.is_off returns
    /// False for unmeasured, nudity_labels.is_content returns True, and the detections still
    /// become cards). On the live calibration that made the panel say ANUS_EXPOSED was not being
    /// looked for while it was in fact firing at 0.15 — the most permissive floor of any label.
    /// That is this panel's own purpose inverted: it exists because a silently disabled label is
    /// indistinguishable on screen from a detector that looked and found nothing, and here it was
    /// manufacturing the opposite claim.
    private var off: [CalibrationLabelDTO] { labels.filter { $0.verdict == "off" } }

    /// LOOKED FOR, with nothing behind the floor it is using. A real caveat, just a different one:
    /// the label never fired on positive content, so no floor can be justified for it and it runs
    /// on the built-in default. It still raises cards.
    private var unmeasured: [CalibrationLabelDTO] { labels.filter { $0.verdict == "unmeasured" } }

    private var mode: String { calibration?.mode ?? "budget" }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if expanded || asPopover {
                ForEach(labels) { row(  $0) }
                if let d = calibration?.detail, !d.isEmpty {
                    Text(d)
                        .font(.system(size: 9))
                        .foregroundStyle(DS.steelDim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text("CALIBRATION")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
            if calibration?.applied != true {
                Text("none — built-in floors")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            } else {
                // The POSTURE first, because every verdict below reads differently under it.
                Pill(systemImage: mode == "recall" ? "magnifyingglass" : "slider.horizontal.3",
                     text: mode == "recall" ? "recall-first" : "budget-first")
                // Then the count of DISABLED labels, because that is the fact a reader would
                // otherwise have to infer from an absence.
                if !off.isEmpty {
                    Pill(systemImage: "eye.slash",
                         text: "\(off.count) label\(off.count == 1 ? "" : "s") not looked for")
                }
                // Separate from the line above, never folded into it — see `unmeasured`.
                if !unmeasured.isEmpty {
                    Pill(systemImage: "questionmark.circle",
                         text: "\(unmeasured.count) firing on no evidence")
                }
                if let n = calibration?.judged_total {
                    Text("from \(n) detections judged by eye")
                        .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                }
            }
            Spacer()
            if !asPopover {
                Button { expanded.toggle() } label: {
                    Text(expanded ? "hide" : "why").font(.system(size: 10))
                }
                .buttonStyle(SteelButtonStyle(lit: false))
            }
        }
    }

    /// Verdict is carried by a GLYPH and by brightness, never by hue — the same rule the decision
    /// palette follows, for the same reason: colour is already spoken for by nothing here, and
    /// introducing it for one panel would make the whole window inconsistent.
    private func row(_ r: CalibrationLabelDTO) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: glyph(r.verdict))
                .font(.system(size: 10))
                .foregroundStyle(r.verdict == "mask" ? DS.steelBright : DS.steelDim)
                .frame(width: 14)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(r.label ?? "")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(r.verdict == "mask" ? DS.steelBright : DS.steel)
                    Text(r.verdict ?? "")
                        .font(.system(size: 9))
                        .foregroundStyle(DS.steelDim)
                    if let f = r.floor {
                        Text(String(format: "at %.2f", f))
                            .font(.system(size: 9)).foregroundStyle(DS.steelDim)
                    }
                }
                Text(r.why ?? "")
                    .font(.system(size: 9))
                    .foregroundStyle(DS.steelDim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func glyph(_ verdict: String?) -> String {
        switch verdict {
        case "mask": return "rectangle.inset.filled"
        case "review": return "questionmark.circle"
        case "off": return "eye.slash"
        default: return "minus.circle"
        }
    }
}
