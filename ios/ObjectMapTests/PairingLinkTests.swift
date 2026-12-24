import Foundation
import Testing
@testable import ObjectMap

struct PairingLinkTests {
    @Test func readsTheCodeFromTheComputerScreen() throws {
        let link = try #require(PairingLink("http://192.168.1.5:8000/#pair=ABCD2345"))
        #expect(link.origin.absoluteString == "http://192.168.1.5:8000")
        #expect(link.code == "ABCD2345")
        #expect(link.start.absoluteString == "http://192.168.1.5:8000/#pair=ABCD2345")
    }

    @Test func acceptsTypedAddressAndCode() throws {
        let link = try #require(PairingLink(address: " 10.0.0.7:8001 ", code: "abcd-2345"))
        #expect(link.start.absoluteString == "http://10.0.0.7:8001/#pair=ABCD2345")
    }

    @Test(arguments: [
        "https://example.com/#pair=ABCD2345", "http://8.8.8.8:8000/#pair=ABCD2345", "http://192.168.1.5@evil.example/",
        "http://192.168.1.5:8000/other", "http://192.168.1.5:8000/?x=1", "http://192.168.1.5:8000/#pair=short",
        "http://192.168.1.5:8000/#other", "javascript:alert(1)", "http://172.32.0.1/", "http://192.168.1/", "http://192.168.1.5.evil.example/", "", "привет",
    ])
    func refusesEverythingElse(_ text: String) {
        #expect(PairingLink(text) == nil)
    }

    @Test func remembersTheComputerButNotTheCode() throws {
        let store = try #require(UserDefaults(suiteName: UUID().uuidString))
        let first = Connection(store: store)
        first.open(try #require(PairingLink("http://192.168.1.5:8000/#pair=ABCD2345")))
        #expect(first.takeStart()?.fragment == "pair=ABCD2345")
        #expect(first.takeStart()?.absoluteString == "http://192.168.1.5:8000")
        let next = Connection(store: store)
        #expect(next.address?.absoluteString == "http://192.168.1.5:8000" && next.pending == nil)
        next.forget()
        #expect(Connection(store: store).address == nil)
    }
}
