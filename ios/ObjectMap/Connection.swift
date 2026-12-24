import Foundation
import Observation

/// К какому компьютеру подключён телефон. Сам вход хранит страница ObjectMap в хранилище приложения.
@Observable
final class Connection {
    private static let key = "computer"
    private let store: UserDefaults
    private(set) var address: URL?
    /// Ссылка с кодом: открывается один раз, сразу после подключения.
    private(set) var pending: URL?

    init(store: UserDefaults = .standard) {
        self.store = store
        if ProcessInfo.processInfo.arguments.contains("-reset") { store.removeObject(forKey: Self.key) }
        address = store.string(forKey: Self.key).flatMap(PairingLink.init)?.origin
    }

    func open(_ link: PairingLink) {
        pending = link.start
        address = link.origin
        store.set(link.origin.absoluteString, forKey: Self.key)
    }

    func takeStart() -> URL? {
        defer { pending = nil }
        return pending ?? address
    }

    func forget() {
        address = nil
        pending = nil
        store.removeObject(forKey: Self.key)
    }
}
