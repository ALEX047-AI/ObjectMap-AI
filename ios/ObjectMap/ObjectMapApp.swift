import SwiftUI

@main
struct ObjectMapApp: App {
    @State private var connection = Connection()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(connection)
                // Ссылка objectmap://192.168.1.5:8000/#pair=ABCD2345 открывает приложение из другого места
                .onOpenURL { url in
                    if let link = PairingLink(url.absoluteString.replacingOccurrences(of: "objectmap://", with: "http://")) {
                        connection.open(link)
                    }
                }
        }
    }
}

struct RootView: View {
    @Environment(Connection.self) private var connection

    var body: some View {
        if let address = connection.address {
            StudioView(address: address)
        } else {
            PairingView()
        }
    }
}
