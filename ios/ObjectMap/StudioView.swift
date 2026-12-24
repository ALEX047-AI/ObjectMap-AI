import SwiftUI
import WebKit

/// Рабочий экран: страница ObjectMap с компьютера. Если он не отвечает, приложение объясняет, что проверить.
struct StudioView: View {
    let address: URL
    @Environment(Connection.self) private var connection
    @State private var failure: String?
    @State private var attempt = 0
    @State private var repairing = false

    var body: some View {
        ZStack {
            StudioPage(address: address, first: connection.takeStart, attempt: attempt, failure: $failure)
                .ignoresSafeArea()
                .opacity(failure == nil ? 1 : 0)
            if let failure { offline(failure) }
        }
        .sheet(isPresented: $repairing) { PairingView() }
        .onChange(of: connection.pending) { _, link in
            if link != nil { retry() }
        }
    }

    private func offline(_ reason: String) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            Image(systemName: "wifi.exclamationmark").font(.system(size: 44)).accessibilityHidden(true)
            Text("Компьютер не отвечает").font(.title.bold())
            Text("Проверьте, что ObjectMap запущен на компьютере, а телефон в той же сети Wi-Fi.")
            Text("\(address.host() ?? "")\(address.port.map { ":\($0)" } ?? ""). \(reason)").font(.footnote).foregroundStyle(.secondary)
            Button { retry() } label: { Text("Повторить").frame(maxWidth: .infinity) }.buttonStyle(.borderedProminent)
            Button { repairing = true } label: { Text("Подключить заново").frame(maxWidth: .infinity) }.buttonStyle(.bordered)
        }
        .controlSize(.large).padding(24).frame(maxWidth: 480)
    }

    private func retry() {
        failure = nil
        attempt += 1
    }
}

private struct StudioPage: UIViewRepresentable {
    let address: URL
    let first: () -> URL?
    let attempt: Int
    @Binding var failure: String?

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let settings = WKWebViewConfiguration()
        settings.allowsInlineMediaPlayback = true
        let page = WKWebView(frame: .zero, configuration: settings)
        page.navigationDelegate = context.coordinator
        page.uiDelegate = context.coordinator
        page.allowsBackForwardNavigationGestures = true
        page.scrollView.contentInsetAdjustmentBehavior = .never
        page.isOpaque = false
        page.backgroundColor = .systemBackground
        load(page, context.coordinator)
        return page
    }

    func updateUIView(_ page: WKWebView, context: Context) {
        context.coordinator.parent = self
        if context.coordinator.attempt != attempt { load(page, context.coordinator) }
    }

    private func load(_ page: WKWebView, _ coordinator: Coordinator) {
        coordinator.attempt = attempt
        // Обычная загрузка по тому же адресу с новым # не перезапустила бы страницу, и код остался бы непрочитанным
        let request = URLRequest(url: first() ?? address, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        if page.url == nil {
            page.load(request)
        } else {
            page.loadHTMLString("", baseURL: nil)
            DispatchQueue.main.async { page.load(request) }
        }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        var parent: StudioPage
        var attempt = 0

        init(_ parent: StudioPage) { self.parent = parent }

        /// Приложение показывает только свой компьютер. Чужие ссылки открывает Safari, если их выбрал человек.
        func webView(_ page: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let url = action.request.url else { return .cancel }
            if url.scheme == "about" || url.scheme == "blob" { return .allow }
            if url.host() == parent.address.host(), url.port == parent.address.port { return .allow }
            if action.navigationType == .linkActivated, url.scheme == "https" { await UIApplication.shared.open(url) }
            return .cancel
        }

        func webView(_ page: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let code = (error as NSError).code
            guard code != NSURLErrorCancelled, code != 102 else { return }
            parent.failure = error.localizedDescription
        }

        func webViewWebContentProcessDidTerminate(_ page: WKWebView) { page.reload() }

        /// Камера внутри страницы: система уже спросила разрешение у приложения.
        func webView(_ page: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin, initiatedBy frame: WKFrameInfo,
                     type: WKMediaCaptureType) async -> WKPermissionDecision {
            origin.host == parent.address.host() ? .prompt : .deny
        }
    }
}
