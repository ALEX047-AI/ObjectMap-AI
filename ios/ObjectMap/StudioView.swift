import SwiftUI
import WebKit

/// Рабочий экран: страница ObjectMap с компьютера. Если он не отвечает, приложение объясняет, что проверить.
struct StudioView: View {
    let address: URL
    @Environment(Connection.self) private var connection
    @State private var failure: String?
    @State private var attempt = 0
    @State private var repairing = false
    @State private var opened = false

    var body: some View {
        ZStack {
            StudioPage(address: address, first: connection.takeStart, attempt: attempt, failure: $failure, opened: $opened)
                .ignoresSafeArea()
                .opacity(opened && failure == nil ? 1 : 0)
            if !opened, failure == nil { ProgressView("Ищу компьютер…").controlSize(.large) }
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
            Text("Проверьте, что ObjectMap запущен на компьютере.")
            Text("Телефон должен быть в той же сети Wi-Fi.")
            Text("\(address.host() ?? "")\(address.port.map { ":\($0)" } ?? ""). \(reason)").font(.footnote).foregroundStyle(.secondary)
            Button { retry() } label: { Text("Повторить").frame(maxWidth: .infinity) }.buttonStyle(.borderedProminent)
            Button { repairing = true } label: { Text("Подключить заново").frame(maxWidth: .infinity) }.buttonStyle(.bordered)
        }
        .fixedSize(horizontal: false, vertical: true)
        .controlSize(.large).padding(24).frame(maxWidth: 480)
    }

    private func retry() {
        failure = nil
        opened = false
        attempt += 1
    }
}

private struct StudioPage: UIViewRepresentable {
    let address: URL
    let first: () -> URL?
    let attempt: Int
    @Binding var failure: String?
    @Binding var opened: Bool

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
        coordinator.watch()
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

        private var waiting: Task<Void, Never>?

        init(_ parent: StudioPage) { self.parent = parent }

        /// WebKit не всегда сообщает о неудаче, а пустой экран ничего не объясняет.
        func watch() {
            waiting?.cancel()
            waiting = Task { @MainActor [weak self] in
                try? await Task.sleep(for: .seconds(10))
                guard !Task.isCancelled, let self else { return }
                self.parent.failure = "Нет ответа за 10 секунд."
            }
        }

        func webView(_ page: WKWebView, didCommit navigation: WKNavigation!) {
            guard page.url?.host() == parent.address.host() else { return }
            waiting?.cancel()
            parent.failure = nil
            parent.opened = true
        }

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
            waiting?.cancel()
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
