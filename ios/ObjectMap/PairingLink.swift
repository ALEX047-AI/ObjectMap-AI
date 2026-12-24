import Foundation

/// Адрес компьютера с ObjectMap и, если есть, одноразовый код. Берётся из QR или вводится руками.
///
/// Содержимое QR недоверенное: принимается только HTTP-адрес внутри своей сети, без пути, имени пользователя и параметров.
struct PairingLink: Equatable {
    let origin: URL
    let code: String?

    /// Что открыть первым: страница сама обменяет код на вход и уберёт его из адреса.
    var start: URL {
        guard let code else { return origin }
        return URL(string: "/#pair=\(code)", relativeTo: origin)!.absoluteURL
    }

    init?(_ text: String) {
        var text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !text.contains("://") { text = "http://" + text }
        guard let parts = URLComponents(string: text),
              parts.scheme == "http" || parts.scheme == "https",
              let host = parts.host, Self.isHome(host),
              parts.user == nil, parts.password == nil, parts.query == nil,
              parts.path.isEmpty || parts.path == "/"
        else { return nil }
        var origin = URLComponents()
        origin.scheme = parts.scheme
        origin.host = host
        origin.port = parts.port
        guard let url = origin.url else { return nil }
        self.origin = url
        if let fragment = parts.fragment, !fragment.isEmpty {
            guard fragment.hasPrefix("pair="), let code = Self.cleanCode(String(fragment.dropFirst(5))) else { return nil }
            self.code = code
        } else {
            code = nil
        }
    }

    init?(address: String, code: String) {
        guard let link = PairingLink(address), let code = Self.cleanCode(code) else { return nil }
        origin = link.origin
        self.code = code
    }

    /// Восемь знаков без I, L, O, 0 и 1. Дефис и регистр при вводе не важны.
    static func cleanCode(_ text: String) -> String? {
        let code = text.uppercased().filter { !$0.isWhitespace && $0 != "-" }
        let letters = Set("ABCDEFGHJKMNPQRSTUVWXYZ23456789")
        return code.count == 8 && code.allSatisfy(letters.contains) ? code : nil
    }

    /// Частные адреса IPv4, адрес этого устройства и имена .local.
    static func isHome(_ host: String) -> Bool {
        if host == "localhost" || (host.hasSuffix(".local") && host.count > 6) { return true }
        let bytes = host.split(separator: ".", omittingEmptySubsequences: false).map { UInt8($0) }
        guard bytes.count == 4, let a = bytes[0], let b = bytes[1], bytes[2] != nil, bytes[3] != nil else { return false }
        return a == 10 || a == 127 || (a == 192 && b == 168) || (a == 172 && (16...31).contains(b))
    }
}
