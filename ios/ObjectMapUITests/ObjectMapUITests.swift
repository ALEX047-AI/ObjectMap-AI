import XCTest

/// Настоящий сервер ObjectMap на этом же Mac и приложение в симуляторе iPhone.
/// Перед запуском: python ios/test_server.py. Адрес сервера передаётся в TEST_RUNNER_OBJECTMAP_PHONE.
final class ObjectMapUITests: XCTestCase {
    private var phoneURL: String { ProcessInfo.processInfo.environment["OBJECTMAP_PHONE"] ?? "" }
    private let app = XCUIApplication()

    override func setUp() async throws {
        continueAfterFailure = false
        try XCTSkipIf(phoneURL.isEmpty, "Сервер не запущен")
    }

    private func shot(_ name: String) {
        let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        picture.name = name
        picture.lifetime = .keepAlways
        add(picture)
    }

    /// Код выдаёт только сам компьютер, поэтому запрос идёт на внутренний адрес.
    private func invitation() async throws -> String {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8000/api/v1/phone/invitations")!)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data("{}".utf8)
        let (data, _) = try await URLSession.shared.data(for: request)
        return try XCTUnwrap((JSONSerialization.jsonObject(with: data) as? [String: Any])?["code"] as? String)
    }

    /// Первое появление клавиатуры на холодном симуляторе занимает минуты, и набранное раньше теряется.
    @MainActor private func enter(_ text: String, into field: XCUIElement) throws {
        try see(field)
        for _ in 1...3 {
            field.tap()
            _ = app.keyboards.firstMatch.waitForExistence(timeout: 120)
            let old = field.value as? String ?? ""
            let erase = old == field.placeholderValue ? 0 : old.count
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: erase) + text)
            if field.value as? String == text { return }
        }
        XCTFail("Текст «\(text)» не введён, в поле: \(field.value ?? "")")
        throw Stop()
    }

    private struct Stop: Error {}

    /// В асинхронных тестах continueAfterFailure не останавливает проверку, поэтому останавливает исключение.
    @MainActor private func see(_ element: XCUIElement, _ timeout: TimeInterval = 30) throws {
        if element.waitForExistence(timeout: timeout) { return }
        XCTFail("Не появилось: \(element)")
        throw Stop()
    }

    @MainActor private var space: XCUIElement {
        app.webViews.buttons.containing(NSPredicate(format: "label CONTAINS 'Технический склад'")).firstMatch
    }

    @MainActor private func connect(_ code: String) throws {
        let address = app.textFields["address"]
        if !address.waitForExistence(timeout: 3) { app.buttons["Ввести адрес и код"].tap() }
        try enter(phoneURL.replacingOccurrences(of: "http://", with: ""), into: address)
        try enter(code, into: app.textFields["code"])
        app.buttons["Подключить"].tap()
    }

    @MainActor private func openRoute() throws {
        let page = app.webViews
        try see(space)
        Thread.sleep(forTimeInterval: 2) // картинки
        shot("1-помещения")
        space.tap()
        let search = page.searchFields.firstMatch
        try see(search)
        Thread.sleep(forTimeInterval: 3) // картинки
        shot("2-поиск")
        search.tap()
        search.typeText("P-014")
        let item = page.buttons.containing(NSPredicate(format: "label CONTAINS 'P-014'")).firstMatch
        try see(item)
        item.tap()
        let distance = page.staticTexts.matching(NSPredicate(format: "label MATCHES %@", "8\\p{Z}м")).firstMatch // пробел неразрывный
        try see(distance)
        shot("3-путь")
    }

    @MainActor func testPairFindAndRemember() async throws {
        app.launchArguments = ["-reset"]
        app.launch()
        try see(app.staticTexts["ObjectMap"])
        shot("0-подключение")
        try connect(try await invitation())
        try openRoute()
        // После перезапуска код больше не нужен
        app.terminate()
        app.launchArguments = []
        app.launch()
        try see(space)
    }

    @MainActor func testSilentComputerIsExplained() async throws {
        app.launchArguments = ["-reset"]
        app.launch()
        app.buttons["Ввести адрес и код"].tap()
        let address = app.textFields["address"]
        try enter("example.com", into: address)
        try enter("ABCD2345", into: app.textFields["code"])
        app.buttons["Подключить"].tap()
        try see(app.staticTexts["problem"])
        try enter("127.0.0.1:8999", into: address)
        app.buttons["Подключить"].tap()
        try see(app.staticTexts["Компьютер не отвечает"])
        shot("4-нет-связи")
        app.buttons["Подключить заново"].tap()
        try connect(try await invitation())
        try see(space)
    }
}
