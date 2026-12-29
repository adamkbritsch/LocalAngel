import SwiftUI
import WebKit

// VIDANGEL'S SITE, for the pages that belong to an account (Adam, 2026-12-28: "nearly all of
// vidangel's pages (when vidangel is signed in)"). Watchlist, history, requests, account and
// everything they lead to are not copied: they are shown.
//
// THE SIGN-IN IS BETWEEN ADAM AND VIDANGEL. It is typed on VidAngel's own page, the session stays
// in this app's own web storage as any browser keeps one, and nothing here reads the page, runs a
// script in it, or sends anything about it to the engine. All that is looked at is the address: a
// title's page there gets the same mark, and the same way in, as a title in Browse.

@MainActor final class VidAngelSession: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    static let home = "https://www.vidangel.com"
    /// The off-screen drawing (macapp/smoke) never reaches the network: no site there.
    static var paper = false

    @Published private(set) var address: URL?
    @Published private(set) var busy = false
    @Published private(set) var canBack = false
    @Published private(set) var canForward = false
    @Published private(set) var failed: String?
    /// A web view is a white sheet until its first page arrives: it is kept back until then.
    @Published private(set) var painted = false
    /// One view for as long as the app runs, so a page left for the films is still there after.
    private(set) var view: WKWebView?
    private var watching: [NSKeyValueObservation] = []

    func open(_ path: String) {
        failed = nil
        guard let url = URL(string: Self.home + path) else { return }
        address = url
        guard !Self.paper else { return }
        site().load(URLRequest(url: url))
    }

    func reload() {
        failed = nil
        if let v = view, v.url != nil { v.reload() } else if let a = address { site().load(URLRequest(url: a)) }
    }

    private func site() -> WKWebView {
        if let view { return view }
        let v = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        v.navigationDelegate = self
        v.uiDelegate = self
        v.allowsBackForwardNavigationGestures = true
        // The site changes its address without loading a page, so the address is watched, not the loads.
        watching = [
            v.observe(\.url) { [weak self] v, _ in MainActor.assumeIsolated { if let u = v.url { self?.address = u } } },
            v.observe(\.isLoading) { [weak self] v, _ in MainActor.assumeIsolated { self?.busy = v.isLoading } },
            v.observe(\.canGoBack) { [weak self] v, _ in MainActor.assumeIsolated { self?.canBack = v.canGoBack } },
            v.observe(\.canGoForward) { [weak self] v, _ in MainActor.assumeIsolated { self?.canForward = v.canGoForward } },
        ]
        view = v
        return v
    }

    /// The title an address is about, if it is one's page.
    nonisolated static func title(at url: URL?) -> TitleRef? {
        guard let url, isVidAngel(url) else { return nil }
        let parts = url.path.split(separator: "/").map(String.init)
        guard parts.count >= 2 else { return nil }
        switch parts[0] {
        case "movie", "guide": return TitleRef(kind: "movie", slug: parts[1])
        case "show":           return TitleRef(kind: "show", slug: parts[1])
        default:               return nil
        }
    }

    nonisolated static func isVidAngel(_ url: URL) -> Bool {
        let host = url.host?.lowercased() ?? ""
        return url.scheme == "https" && (host == "vidangel.com" || host.hasSuffix(".vidangel.com"))
    }

    // A link that leaves for somebody else's site opens in his own browser. A page that is SENT
    // elsewhere (a sign-in with another company, and back) stays: that is how such a sign-in works.
    func webView(_ v: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard action.navigationType == .linkActivated, let url = action.request.url,
              ["http", "https"].contains(url.scheme ?? ""), !Self.isVidAngel(url) else { return .allow }
        NSWorkspace.shared.open(url)
        return .cancel
    }

    func webView(_ v: WKWebView, createWebViewWith c: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        // "In a new window" has no window here: the same one, or his browser.
        if let url = action.request.url {
            if Self.isVidAngel(url) { v.load(action.request) } else if ["http", "https"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    func webView(_ v: WKWebView, didStartProvisionalNavigation n: WKNavigation!) { failed = nil }
    func webView(_ v: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { note(e) }
    func webView(_ v: WKWebView, didCommit n: WKNavigation!) { painted = true }
    func webView(_ v: WKWebView, didFail n: WKNavigation!, withError e: Error) { note(e) }
    func webViewWebContentProcessDidTerminate(_ v: WKWebView) { v.reload() }

    private func note(_ e: Error) {
        let e = e as NSError
        // Not failures: a page left before it had loaded, and a link handed to his browser.
        if e.code == NSURLErrorCancelled || e.domain == "WebKitErrorDomain" { return }
        failed = e.localizedDescription
    }

    // Without these a question the site asks ("Delete this profile?") is answered No, unseen.
    func webView(_ v: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo) async {
        _ = await ask(m, ["OK"], v)
    }
    func webView(_ v: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo) async -> Bool {
        await ask(m, ["OK", "Cancel"], v) == .alertFirstButtonReturn
    }
    private func ask(_ words: String, _ buttons: [String], _ v: WKWebView) async -> NSApplication.ModalResponse {
        guard let w = v.window else { return .cancel }
        let a = NSAlert()
        a.messageText = "VidAngel"
        a.informativeText = words
        buttons.forEach { a.addButton(withTitle: $0) }
        return await a.beginSheetModal(for: w)
    }
}

private struct Site: NSViewRepresentable {
    let view: WKWebView
    func makeNSView(context: Context) -> WKWebView { view }
    func updateNSView(_ v: WKWebView, context: Context) {}
}

struct VidAngelPage: View {
    let catalog: Catalog
    @ObservedObject var session: VidAngelSession
    /// The title of the page he is on, when it is a title's.
    @State private var found: TitleDTO?
    @State private var refused: String?

    private var ref: TitleRef? { VidAngelSession.title(at: session.address) }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 4) {
                if session.canBack { tool("chevron.left", "Back") { session.view?.goBack() } }
                if session.canForward { tool("chevron.right", "Forward") { session.view?.goForward() } }
                tool("arrow.clockwise", "Load this page again") { session.reload() }
                Text(shown).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                    .lineLimit(1).truncationMode(.middle).padding(.leading, 6)
                if session.busy { ProgressView().controlSize(.small).tint(DS.steelDim).scaleEffect(0.7) }
                Spacer(minLength: 12)
                if let found, found.ref == ref {
                    if let refused {
                        Text(refused).font(.system(size: 11, weight: .medium)).foregroundStyle(DS.fault)
                            .lineLimit(1).help(refused)
                    }
                    MarkLine(mark: found.mark, size: 12)
                    Button(found.mark == .queued ? "Open" : one(found) != nil ? "Choose filters" : "Open in Expurgate") {
                        if found.mark == .queued {
                            catalog.show(found.path)
                        } else if let path = one(found) {
                            Task { refused = await catalog.add(path).map { "Not added: \($0)." } }
                        } else {
                            catalog.push(.title(found.ref))
                        }
                    }
                    .buttonStyle(SteelButtonStyle(lit: found.mark == .here || found.mark == .queued))
                    .font(.system(size: 12, weight: .semibold))
                    .padding(.leading, 8)
                }
            }
            .padding(.horizontal, 14).frame(height: 48)
            .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
            if let why = session.failed {
                CatalogNote(busy: false, words: "VidAngel's site did not load. " + why) { session.reload() }
            } else if let v = session.view {
                Site(view: v).opacity(session.painted ? 1 : 0)
            } else {
                DS.bg
            }
        }
        .task(id: ref) {
            (found, refused) = (nil, nil)
            guard let ref else { return }
            let got = await catalog.ask(["page": "title", "kind": ref.kind, "slug": ref.slug])
            if !Task.isCancelled { found = got.title }
        }
    }

    /// The one file there is to add. A show, or a film here in two versions, has its own page for that.
    private func one(_ t: TitleDTO) -> String? {
        t.mark == .here && t.files?.count == 1 ? t.files?.first?.path : nil
    }

    /// Whose page this is, always in sight: a sign-in is typed here.
    private var shown: String {
        guard let u = session.address else { return "" }
        return (u.host ?? "") + (u.path == "/" ? "" : u.path)
    }

    private func tool(_ glyph: String, _ help: String, _ act: @escaping () -> Void) -> some View {
        Button(action: act) {
            Image(systemName: glyph).font(.system(size: 12, weight: .semibold)).foregroundStyle(DS.steel)
                .frame(width: 28, height: 26).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(help).accessibilityLabel(help)
    }
}
