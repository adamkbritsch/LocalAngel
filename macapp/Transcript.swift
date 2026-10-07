import SwiftUI

// THE WHOLE DIALOGUE, at review time (user-dictated 2026-10-06: the reviewer "should also see the
// entire transcribed text of the movie to manually remove innuendos"). The Language tab lists the
// words the lexicon flagged; innuendo is not a word, so this tab is the film read as dialogue —
// select a phrase, give a reason, mute it. The engine turns it into one `innuendo` language moment
// decided `mute`, the same thing an AI makes through the adjudication tools, marked as yours.

struct TranscriptWordDTO: Decodable {
    var t: String
    var s: Double?
    var e: Double?
}

struct TranscriptLineDTO: Decodable {
    var first: Int
    var last: Int
    var start_cs: Double?
    var text: String?
}

struct TranscriptMarkDTO: Decodable {
    var moment: String?
    var label: String?
    var decision: String?
}

struct TranscriptDTO: Decodable {
    var fingerprint: String?
    var source_name: String?
    var tier: String?
    var words: [TranscriptWordDTO]?
    var lines: [TranscriptLineDTO]?
    var marks: [String: TranscriptMarkDTO]?
    var error: String?
    /// The whole-transcript innuendo read the submit gate waits for.
    var required: Bool?
    var reviewed: TranscriptReadDTO?
}

struct TranscriptReadDTO: Decodable {
    var by: String?
    var at: Double?
}

/// Lays words out left to right and wraps them, the way text does — but each word stays its own
/// view, so a click lands on a word rather than a character position.
struct WordFlow: Layout {
    var spacing: CGFloat = 4
    var lineSpacing: CGFloat = 3

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? 600
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0, x + s.width > width { x = 0; y += rowH + lineSpacing; rowH = 0 }
            x += s.width + spacing
            rowH = max(rowH, s.height)
        }
        return CGSize(width: width, height: y + rowH)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowH: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > bounds.minX, x + s.width > bounds.maxX { x = bounds.minX; y += rowH + lineSpacing; rowH = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s))
            x += s.width + spacing
            rowH = max(rowH, s.height)
        }
    }
}

struct TranscriptPane: View {
    @ObservedObject var store: AppStore
    @State private var anchor: Int?
    @State private var end: Int?
    @State private var reason = ""
    /// Set when the LAST line has been on screen. "Mark transcript read" is offered only then: the
    /// gate it releases means "someone read all of it", and a button reachable from the first line
    /// would let it mean "someone opened the tab".
    @State private var reachedEnd = false

    private var doc: TranscriptDTO? { store.transcript }
    private var range: ClosedRange<Int>? {
        guard let a = anchor else { return nil }
        let b = end ?? a
        return min(a, b)...max(a, b)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let d = doc, let lines = d.lines, let words = d.words {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 6) {
                        ForEach(lines.indices, id: \.self) { n in
                            line(lines[n], words, d.marks ?? [:])
                                .onAppear { if n == lines.count - 1 { reachedEnd = true } }
                        }
                    }
                    .padding(.vertical, 4)
                }
                actionBar(words, d.marks ?? [:])
                readBar(d)
            } else {
                Text(doc?.error ?? "Loading the transcript…")
                    .font(.system(size: 12)).foregroundStyle(DS.steelDim)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .onAppear { Task { await store.loadTranscript() } }
    }

    private func line(_ l: TranscriptLineDTO, _ words: [TranscriptWordDTO],
                      _ marks: [String: TranscriptMarkDTO]) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(clock(l.start_cs ?? 0))
                .font(.system(size: 10, design: .monospaced)).foregroundStyle(DS.steelDim)
                .frame(width: 44, alignment: .trailing)
            WordFlow {
                ForEach(l.first...max(l.first, min(l.last, words.count - 1)), id: \.self) { i in
                    word(i, words[i].t, marks["\(i)"])
                }
            }
        }
    }

    /// Selected words are LIT (inverted). Muted words are struck through and dim; flagged words not
    /// yet decided are underlined. Brightness and glyph, never hue — the app's rule.
    private func word(_ i: Int, _ text: String, _ mark: TranscriptMarkDTO?) -> some View {
        let selected = range?.contains(i) ?? false
        let muted = ["mute", "bleep", "skip"].contains(mark?.decision ?? "")
        let pending = mark != nil && (mark?.decision ?? "pending") == "pending"
        return Text(text)
            .font(.system(size: 12))
            .strikethrough(muted, color: DS.steelDim)
            .underline(pending, color: DS.text)
            .foregroundStyle(selected ? DS.graphiteText : (muted ? DS.steelDim : DS.text))
            .padding(.horizontal, 2)
            .background(RoundedRectangle(cornerRadius: 2).fill(selected ? DS.silverBright : .clear))
            .contentShape(Rectangle())
            .onTapGesture {
                if NSEvent.modifierFlags.contains(.shift), anchor != nil { end = i }
                else { anchor = i; end = nil }
            }
            .help(mark.map { "\($0.label ?? "") · \($0.decision ?? "pending")" } ?? "")
    }

    @ViewBuilder
    private func actionBar(_ words: [TranscriptWordDTO], _ marks: [String: TranscriptMarkDTO]) -> some View {
        if let r = range {
            let mine = marks["\(r.lowerBound)"].flatMap { m in
                (m.label == "innuendo" && m.decision == "mute") ? m.moment : nil }
            HStack(spacing: 8) {
                Text("“" + words[r].map(\.t).joined(separator: " ") + "”")
                    .font(.system(size: 11)).foregroundStyle(DS.text).lineLimit(1)
                    .frame(maxWidth: 320, alignment: .leading)
                if let mid = mine {
                    Button("Unmute") {
                        Task { await store.unmuteSpan(mid); anchor = nil; end = nil }
                    }
                    .buttonStyle(SteelButtonStyle(lit: false))
                } else {
                    TextField("why — e.g. sexual double meaning", text: $reason)
                        .textFieldStyle(.roundedBorder).font(.system(size: 11))
                    Button("Mute") {
                        let why = reason
                        Task {
                            if await store.muteSpan(first: r.lowerBound, last: r.upperBound, reason: why) {
                                anchor = nil; end = nil; reason = ""
                            }
                        }
                    }
                    .buttonStyle(SteelButtonStyle(lit: !reason.trimmingCharacters(in: .whitespaces).isEmpty))
                    .disabled(reason.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Button("Clear") { anchor = nil; end = nil }
                    .buttonStyle(SteelButtonStyle(lit: false))
            }
        } else {
            Text("Click a word to start a selection, shift-click to extend it, then give a reason and mute it.")
                .font(.system(size: 10)).foregroundStyle(DS.steelDim)
        }
    }

    @ViewBuilder
    private func readBar(_ d: TranscriptDTO) -> some View {
        if let r = d.reviewed {
            Text("Read for innuendo by \(r.by == "ai" ? "Claude" : "you")")
                .font(.system(size: 10)).foregroundStyle(DS.steelDim)
        } else if d.required == true {
            HStack {
                Text(reachedEnd ? "You have reached the end." : "Read to the last line to mark the transcript read.")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                Spacer()
                if reachedEnd {
                    Button("Mark transcript read") { Task { await store.markTranscriptRead() } }
                        .buttonStyle(SteelButtonStyle(lit: true))
                }
            }
        }
    }

    private func clock(_ cs: Double) -> String {
        let s = Int(cs / 100)
        return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, (s / 60) % 60, s % 60)
                         : String(format: "%d:%02d", s / 60, s % 60)
    }
}
