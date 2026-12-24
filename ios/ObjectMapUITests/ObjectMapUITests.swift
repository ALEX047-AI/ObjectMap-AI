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

    @MainActor private func connect(_ code: String) {
        let address = app.textFields["address"]
        if !address.waitForExistence(timeout: 3) { app.buttons["Ввести адрес и код"].tap() }
        XCTAssertTrue(address.waitForExistence(timeout: 5))
        address.tap()
        address.typeText(phoneURL.replacingOccurrences(of: "http://", with: ""))
        app.textFields["code"].tap()
        app.textFields["code"].typeText(code)
        app.buttons["Подключить"].tap()
    }

    @MainActor private func openRoute() {
        let page = app.webViews
        let space = page.buttons.containing(NSPredicate(format: "label CONTAINS 'Технический склад'")).firstMatch
        XCTAssertTrue(space.waitForExistence(timeout: 30))
        Thread.sleep(forTimeInterval: 2) // картинки
        shot("1-помещения")
        space.tap()
        let search = page.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 15))
        Thread.sleep(forTimeInterval: 3) // картинки
        shot("2-поиск")
        search.tap()
        search.typeText("P-014")
        let item = page.buttons.containing(NSPredicate(format: "label CONTAINS 'P-014'")).firstMatch
        XCTAssertTrue(item.waitForExistence(timeout: 15))
        item.tap()
        XCTAssertTrue(page.staticTexts["8 м"].firstMatch.waitForExistence(timeout: 15))
        shot("3-путь")
    }

    @MainActor func testPairFindAndRemember() async throws {
        app.launchArguments = ["-reset"]
        app.launch()
        XCTAssertTrue(app.staticTexts["ObjectMap"].waitForExistence(timeout: 10))
        shot("0-подключение")
        connect(try await invitation())
        openRoute()
        // После перезапуска код больше не нужен
        app.terminate()
        app.launchArguments = []
        app.launch()
        let space = app.webViews.buttons.containing(NSPredicate(format: "label CONTAINS 'Технический склад'")).firstMatch
        XCTAssertTrue(space.waitForExistence(timeout: 30))
    }

    @MainActor func testSilentComputerIsExplained() async throws {
        app.launchArguments = ["-reset"]
        app.launch()
        app.buttons["Ввести адрес и код"].tap()
        let address = app.textFields["address"]
        XCTAssertTrue(address.waitForExistence(timeout: 5))
        address.tap()
        address.typeText("example.com")
        app.textFields["code"].tap()
        app.textFields["code"].typeText("ABCD2345")
        app.buttons["Подключить"].tap()
        XCTAssertTrue(app.staticTexts["problem"].waitForExistence(timeout: 5))
        address.tap()
        address.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 11) + "127.0.0.1:8999")
        app.buttons["Подключить"].tap()
        XCTAssertTrue(app.staticTexts["Компьютер не отвечает"].waitForExistence(timeout: 20))
        shot("4-нет-связи")
        app.buttons["Подключить заново"].tap()
        connect(try await invitation())
        let space = app.webViews.buttons.containing(NSPredicate(format: "label CONTAINS 'Технический склад'")).firstMatch
        XCTAssertTrue(space.waitForExistence(timeout: 30))
    }
}
