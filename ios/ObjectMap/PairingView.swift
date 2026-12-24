import AVFoundation
import SwiftUI

/// Первый экран: снять QR с экрана компьютера или ввести адрес и код руками.
struct PairingView: View {
    @Environment(Connection.self) private var connection
    @Environment(\.dismiss) private var dismiss
    @State private var scanning = false
    @State private var typing = false
    @State private var address = ""
    @State private var code = ""
    @State private var problem: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Image("Logo").resizable().frame(width: 72, height: 72).clipShape(.rect(cornerRadius: 18)).accessibilityHidden(true)
                Text("ObjectMap").font(.largeTitle.bold())
                Text("Помнит, где лежит каждый предмет, и ведёт к нему по плану.").font(.title3)
                VStack(alignment: .leading, spacing: 10) {
                    Label("Запустите ObjectMap на компьютере", systemImage: "1.circle.fill")
                    Label("Нажмите там «Телефон»", systemImage: "2.circle.fill")
                    Label("Снимите код с экрана", systemImage: "3.circle.fill")
                }
                if let problem {
                    Text(problem).foregroundStyle(.red).accessibilityIdentifier("problem")
                }
                Button { scan() } label: {
                    Label("Снять код", systemImage: "qrcode.viewfinder").frame(maxWidth: .infinity).padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent).controlSize(.large)
                DisclosureGroup("Ввести адрес и код", isExpanded: $typing) {
                    VStack(spacing: 12) {
                        TextField("Адрес, например 192.168.1.5:8000", text: $address)
                            .keyboardType(.numbersAndPunctuation).accessibilityIdentifier("address")
                        TextField("Код, например ABCD-EFGH", text: $code)
                            .textInputAutocapitalization(.characters).accessibilityIdentifier("code")
                        Button("Подключить") { connect(PairingLink(address: address, code: code)) }
                            .buttonStyle(.bordered).frame(maxWidth: .infinity)
                            .disabled(address.isEmpty || code.isEmpty)
                    }
                    .textFieldStyle(.roundedBorder).autocorrectionDisabled().padding(.top, 12)
                }
                Text("Телефон и компьютер должны быть в одной сети Wi-Fi. Соединение не шифруется, поэтому подключайтесь дома или на работе.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            .padding(24)
        }
        .fullScreenCover(isPresented: $scanning) {
            ScannerView { text in
                scanning = false
                connect(PairingLink(text))
            } onClose: { scanning = false }
        }
    }

    private func scan() {
        problem = nil
        Task {
            guard AVCaptureDevice.default(for: .video) != nil else {
                (problem, typing) = ("Камера недоступна. Введите адрес и код.", true)
                return
            }
            if await AVCaptureDevice.requestAccess(for: .video) {
                scanning = true
            } else {
                (problem, typing) = ("Доступ к камере не разрешён. Введите адрес и код.", true)
            }
        }
    }

    private func connect(_ link: PairingLink?) {
        guard let link else {
            (problem, typing) = ("Это не код подключения ObjectMap. Откройте «Телефон» на компьютере.", true)
            return
        }
        connection.open(link)
        dismiss()
    }
}
