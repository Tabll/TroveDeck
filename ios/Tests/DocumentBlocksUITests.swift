import XCTest

/// Runs only on the disposable simulator used with tools.qa.blocks.preview.
/// The regular demo suite never attempts a connection or changes server settings.
@MainActor
final class DocumentBlocksUITests: XCTestCase {
    func testSyntheticParagraphAndTemplateScreens() throws {
        try XCTSkipUnless(ProcessInfo.processInfo.environment["SIMULATOR_DEVICE_NAME"] == "TroveDeck Blocks QA")
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--screen", "knowledge", "-trove.interface.language", "zh-CN"]
        app.launch()
        if app.textFields["login.username"].waitForExistence(timeout: 6) {
            app.buttons["服务器连接"].tap()
            let server = app.textFields["login.server"]
            XCTAssertTrue(server.waitForExistence(timeout: 5))
            server.tap()
            server.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 30))
            server.typeText("http://127.0.0.1:18066")
            XCTAssertEqual(server.value as? String, "http://127.0.0.1:18066")
            let user = app.textFields["login.username"]
            user.tap()
            user.typeText("assistant-preview")
            let password = app.secureTextFields["login.password"]
            password.tap()
            password.typeText("synthetic-assistant-password")
            app.buttons["login.submit"].tap()
            // A fresh simulator can offer to save the synthetic password.
            // Decline only this prompt and never persist a test credential.
            let later = NSPredicate(format: "label IN %@", ["以后", "以后再说", "Not Now"])
            for surface in [XCUIApplication(bundleIdentifier: "com.apple.springboard"), app] {
                let dismiss = surface.buttons.matching(later).firstMatch
                if dismiss.waitForExistence(timeout: 2), dismiss.isHittable {
                    dismiss.tap()
                    break
                }
            }
        }
        let doc = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "季度回顾 · 改进计划")).firstMatch
        // Template copies can push the seed page below the visible part of the list.
        for _ in 0..<6 {
            if doc.waitForExistence(timeout: 3), doc.isHittable { break }
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.6, dy: 0.64))
            let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.6, dy: 0.41))
            start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.1)
        }
        XCTAssertTrue(doc.wait(for: \.isHittable, toEqual: true, timeout: 5))
        doc.tap()
        let blocks = app.buttons["article.blocks"]
        XCTAssertTrue(blocks.waitForExistence(timeout: 8))
        XCTAssertTrue(blocks.wait(for: \.isHittable, toEqual: true, timeout: 5))
        blocks.tap()
        let first = app.buttons["选择第 2 段"]
        XCTAssertTrue(first.waitForExistence(timeout: 8))
        first.tap()
        app.buttons["选择第 3 段"].tap()
        app.buttons["交给助手 · 2 段"].tap()
        let instruction = app.textViews.firstMatch
        if instruction.waitForExistence(timeout: 2) {
            instruction.tap()
            instruction.typeText("Edit both paragraphs")
        } else {
            let field = app.textFields["修改要求"]
            XCTAssertTrue(field.waitForExistence(timeout: 5))
            field.tap()
            field.typeText("Edit both paragraphs")
        }
        app.buttons["生成修改建议"].tap()
        let review = app.buttons["修改建议"].firstMatch
        XCTAssertTrue(review.waitForExistence(timeout: 30))
        review.tap()
        let toggle = app.switches["采纳第 2 段修改"].firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        XCTAssertEqual(toggle.value as? String, "0")
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertEqual(toggle.value as? String, "1")
        let accept = app.buttons["采纳 1 项并另存草稿"]
        if !accept.exists || !accept.isHittable { app.swipeUp() }
        XCTAssertTrue(accept.waitForExistence(timeout: 5))
        accept.tap()
        XCTAssertTrue(app.textFields["article.title"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["article.link"].exists)
        app.buttons["article.link"].tap()
        // Seed pages can fall outside SwiftUI's materialized list after a
        // repeated run. Exercise the title query and insert the actual link.
        let search = app.textFields["按标题查找页面"]
        XCTAssertTrue(search.waitForExistence(timeout: 8))
        XCTAssertTrue(search.wait(for: \.isEnabled, toEqual: true, timeout: 8))
        search.tap()
        search.typeText("售后")
        app.buttons["查找"].firstMatch.tap()
        let link = app.buttons["售后操作指南"]
        XCTAssertTrue(link.wait(for: \.isHittable, toEqual: true, timeout: 10))
        link.tap()
        XCTAssertTrue(search.waitForNonExistence(timeout: 5))
        let save = app.buttons["保存"].firstMatch
        XCTAssertTrue(save.wait(for: \.isHittable, toEqual: true, timeout: 8))
        save.tap()
        let stored = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@", "草稿已同步")).firstMatch
        XCTAssertTrue(stored.waitForExistence(timeout: 10))
        app.buttons["article.close"].tap()
        let close = app.buttons["关闭"].firstMatch
        for _ in 0..<2 where !close.waitForExistence(timeout: 2) {
            let back = app.buttons["BackButton"].firstMatch
            XCTAssertTrue(back.waitForExistence(timeout: 5))
            back.tap()
        }
        close.tap()
        let template = app.buttons["article.saveTemplate"]
        XCTAssertTrue(template.waitForExistence(timeout: 8))
        template.tap()
        XCTAssertTrue(app.textFields["模板名称"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.buttons["保存为模板"].exists)
    }
}
