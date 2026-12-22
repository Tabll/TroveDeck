import XCTest

@MainActor
final class KnowledgeCenterUITests: XCTestCase {
    func testSubscriptionEntryCannotPurchaseInDemo() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo"]; app.launch()
        XCTAssertTrue(app.buttons["设置与个人资料"].waitForExistence(timeout: 20))
        app.buttons["设置与个人资料"].tap()
        XCTAssertTrue(app.buttons["订阅与账单"].waitForExistence(timeout: 10))
        app.buttons["订阅与账单"].tap()
        XCTAssertTrue(app.staticTexts["订阅服务 · 沙盒阶段"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["测试订阅"].exists)
        XCTAssertFalse(app.buttons["恢复购买"].exists)
        let evidence = XCTAttachment(screenshot: app.screenshot())
        evidence.name = "subscriptions-demo-no-purchase"; evidence.lifetime = .keepAlways; add(evidence)
    }

    func testDraftRecoveryAndConversationDraftIsolation() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "knowledge"]; app.launch()
        XCTAssertTrue(app.buttons["添加资料"].waitForExistence(timeout: 20)); app.buttons["添加资料"].tap(); app.buttons["新建文章"].tap()
        let title = "Mobile recovery " + UUID().uuidString.prefix(6)
        let field = app.textFields["article.title"]
        XCTAssertTrue(field.waitForExistence(timeout: 10)); field.tap(); field.typeText(title)
        let editor = app.webViews.textViews.firstMatch
        XCTAssertTrue(editor.waitForExistence(timeout: 15), app.webViews.debugDescription)
        editor.tap(); editor.typeText("Protected rich draft survives closing.")
        let editing = XCTAttachment(screenshot: app.screenshot()); editing.name = "mobile-rich-editor-keyboard"; editing.lifetime = .keepAlways; add(editing)
        app.buttons["article.close"].tap()
        XCTAssertTrue(app.buttons["添加资料"].waitForExistence(timeout: 10)); app.buttons["添加资料"].tap(); app.buttons["草稿箱"].tap()
        XCTAssertTrue(app.buttons[title].waitForExistence(timeout: 10)); app.buttons[title].tap()
        XCTAssertTrue(field.waitForExistence(timeout: 10)); XCTAssertEqual(field.value as? String, title)
        XCTAssertTrue(app.webViews.textViews.firstMatch.waitForExistence(timeout: 15))
        XCTAssertTrue((app.webViews.textViews.firstMatch.value as? String ?? "").contains("Protected rich draft"))
        let recovered = XCTAttachment(screenshot: app.screenshot()); recovered.name = "mobile-rich-editor-recovered"; recovered.lifetime = .keepAlways; add(recovered)
        app.buttons["article.close"].tap(); app.buttons["完成"].firstMatch.tap()
        app.terminate(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 20)); prompt.tap(); prompt.typeText("Unsent private draft")
        app.buttons["新对话"].tap()
        XCTAssertEqual(prompt.value as? String, "Unsent private draft")
        app.buttons["对话记录"].tap()
        let first = app.buttons.containing(.staticText, identifier: "从设计笔记到下一步行动").firstMatch
        XCTAssertTrue(first.waitForExistence(timeout: 5))
        first.tap(); XCTAssertNotEqual(prompt.value as? String, "Unsent private draft")
        app.buttons["新对话"].tap(); XCTAssertEqual(prompt.value as? String, "Unsent private draft")
    }

    func testAccessibleLayoutsAndTheme() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        XCTAssertTrue(app.buttons["assistant.send"].waitForExistence(timeout: 20))
        XCUIDevice.shared.orientation = .landscapeLeft
        let landscape = XCTAttachment(screenshot: app.screenshot()); landscape.name = "mobile-assistant-landscape"; landscape.lifetime = .keepAlways; add(landscape)
        XCTAssertTrue(app.buttons["assistant.send"].isHittable)
        XCUIDevice.shared.orientation = .portrait
        let phone = XCTAttachment(screenshot: app.screenshot()); phone.name = "mobile-assistant-phone"; phone.lifetime = .keepAlways; add(phone)
    }

    func testSpeechConsentEditingAndInsertionWithoutSending() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 20)); prompt.tap(); prompt.typeText("Existing draft")
        app.buttons["assistant.speech"].tap()
        XCTAssertTrue(app.buttons["speech.demo"].waitForExistence(timeout: 10)); app.buttons["speech.demo"].tap()
        XCTAssertTrue(app.buttons["speech.recognize"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.textViews["speech.transcript"].exists)
        app.buttons["speech.recognize"].tap()
        XCTAssertTrue(app.buttons["确认识别（2 秒）"].waitForExistence(timeout: 5))
        app.alerts.buttons["取消"].firstMatch.tap()
        XCTAssertFalse(app.textViews["speech.transcript"].exists)
        app.buttons["speech.recognize"].tap(); app.alerts.buttons["确认识别（2 秒）"].firstMatch.tap()
        let transcript = app.textViews["speech.transcript"]
        XCTAssertTrue(transcript.waitForExistence(timeout: 8))
        transcript.tap(); transcript.typeText(" Edited on iPhone")
        app.buttons["完成编辑"].tap()
        app.swipeUp()
        XCTAssertTrue(app.buttons["speech.insert"].waitForExistence(timeout: 5))
        let screenshot = XCTAttachment(screenshot: app.screenshot()); screenshot.name = "native-speech-transcript"; screenshot.lifetime = .keepAlways; add(screenshot)
        app.buttons["speech.insert"].tap()
        XCTAssertTrue(app.buttons["assistant.send"].waitForExistence(timeout: 5))
        let value = prompt.value as? String ?? ""
        XCTAssertTrue(value.contains("Existing draft") && value.contains("Edited on iPhone"))
        XCTAssertFalse(app.staticTexts["让知识，成为下一步行动"].exists)
    }
    func testSpeechResultSurvivesSheetCloseAndCanBeCleared() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        XCTAssertTrue(app.buttons["assistant.speech"].waitForExistence(timeout: 20)); app.buttons["assistant.speech"].tap()
        XCTAssertTrue(app.buttons["speech.demo"].waitForExistence(timeout: 10)); app.buttons["speech.demo"].tap()
        app.buttons["speech.recognize"].tap(); app.alerts.buttons["确认识别（2 秒）"].firstMatch.tap()
        XCTAssertTrue(app.textViews["speech.transcript"].waitForExistence(timeout: 8)); app.buttons["speech.close"].tap()
        app.buttons["assistant.speech"].tap()
        XCTAssertTrue(app.buttons["speech.demo"].waitForExistence(timeout: 10))
        app.swipeUp()
        let recent = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "最近识别结果")).firstMatch
        XCTAssertTrue(recent.waitForExistence(timeout: 5)); recent.tap()
        XCTAssertTrue(app.buttons["清除转写"].waitForExistence(timeout: 5)); app.buttons["清除转写"].tap()
        app.buttons["清除文字"].firstMatch.tap()
        XCTAssertTrue(app.staticTexts["暂无可找回的转写结果。"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["本周期剩余 598 秒 · 已用 2 秒"].exists)
    }
    func testNativeTabsAndArticleCreation() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo"]; app.launch()
        // iOS 27 may expose tabs as a side rail on iPhone Duo rather than a TabBar.
        let knowledgeTab = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "知识库")).firstMatch
        XCTAssertTrue(knowledgeTab.waitForExistence(timeout: 20))
        knowledgeTab.tap()
        XCTAssertTrue(app.staticTexts["设计系统笔记"].waitForExistence(timeout: 5))
        app.buttons["添加资料"].tap(); app.buttons["新建文章"].tap()
        let title = app.textFields["article.title"]
        XCTAssertTrue(title.waitForExistence(timeout: 5)); title.tap(); title.typeText("UI acceptance note")
        let body = app.webViews.textViews.firstMatch
        XCTAssertTrue(body.waitForExistence(timeout: 15), app.webViews.debugDescription)
        body.tap(); body.typeText("Native rich article acceptance.")
        app.buttons["article.save"].tap()
        app.buttons["确认发布"].tap()
        XCTAssertTrue(app.staticTexts["UI acceptance note"].waitForExistence(timeout: 5))
        let screenshot = XCTAttachment(screenshot: app.screenshot()); screenshot.name = "native-library"; screenshot.lifetime = .keepAlways; add(screenshot)
    }
    func testAssistantStreamingAndApproval() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 20)); prompt.tap(); prompt.typeText("Hello")
        app.buttons["assistant.send"].tap()
        XCTAssertTrue(app.staticTexts["让知识，成为下一步行动"].waitForExistence(timeout: 25))
        let screenshot = XCTAttachment(screenshot: app.screenshot()); screenshot.name = "native-assistant-stream"; screenshot.lifetime = .keepAlways; add(screenshot)
        XCTAssertTrue(app.buttons["新对话"].waitForExistence(timeout: 20))
        app.buttons["新对话"].tap()
        prompt.tap(); prompt.typeText("delete this article")
        app.buttons["assistant.send"].tap()
        XCTAssertTrue(app.staticTexts["需要你的审批"].waitForExistence(timeout: 10))
        app.buttons["拒绝"].tap()
        XCTAssertTrue(app.staticTexts["已拒绝本次操作，资料保持原样。"].waitForExistence(timeout: 5))
    }
    func testDemoCannotExposeRealCredentials() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo"]; app.launch()
        XCTAssertTrue(app.buttons["home.vault"].waitForExistence(timeout: 20)); app.buttons["home.vault"].tap()
        XCTAssertTrue(app.staticTexts["示例服务"].waitForExistence(timeout: 5)); app.buttons.containing(.staticText, identifier: "示例服务").firstMatch.tap()
        XCTAssertTrue(app.staticTexts["仅为本地合成演示"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["demo-only-no-real-secret"].exists)
    }
}
