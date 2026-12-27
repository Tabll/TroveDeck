import XCTest

@MainActor
final class KnowledgeCenterUITests: XCTestCase {
    private func capture(_ app: XCUIApplication, _ name: String) {
        let snapshot = name.hasPrefix("mobile-assistant-") ? XCUIScreen.main.screenshot() : app.screenshot()
        let shot = XCTAttachment(screenshot: snapshot)
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    func testBilingualWorkspaceAndLogin() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "-trove.interface.language", "zh-CN"]
        app.launch()
        let settings = app.buttons["设置与个人资料"]
        XCTAssertTrue(settings.waitForExistence(timeout: 20))
        settings.tap()
        let picker = app.buttons["settings.language"].firstMatch
        XCTAssertTrue(picker.waitForExistence(timeout: 6))
        picker.tap()
        app.buttons["English"].firstMatch.tap()
        XCTAssertTrue(app.buttons["Subscription and billing"].waitForExistence(timeout: 6))
        capture(app, "language-settings-en")

        app.launchArguments = ["--demo"]
        app.launch()
        let profile = app.buttons["Settings and profile"]
        XCTAssertTrue(profile.waitForExistence(timeout: 20))
        capture(app, "language-home-en")
        app.buttons["home.assistant"].tap()
        XCTAssertTrue(app.buttons["Plan my day"].waitForExistence(timeout: 6))
        capture(app, "language-assistant-en")
        app.buttons["Plan my day"].tap()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        XCTAssertTrue((prompt.value as? String)?.contains("priority") == true)

        app.launch()
        XCTAssertTrue(profile.waitForExistence(timeout: 20))
        profile.tap()
        let leave = app.buttons["Leave demo"]
        for _ in 0..<4 where !leave.isHittable { app.swipeUp() }
        leave.tap()
        app.buttons["Leave"].firstMatch.tap()
        let toggle = app.buttons["login.language"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
        capture(app, "language-login-en")
        let username = app.textFields["login.username"]
        username.tap()
        username.typeText("TroveDraft")
        toggle.tap()
        XCTAssertTrue(app.buttons["体验演示工作台"].waitForExistence(timeout: 4))
        XCTAssertEqual(username.value as? String, "TroveDraft")
    }

    func testMotionPreviewKeepsDraftAndNeverSends() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "--screen", "assistant"]
        app.launch()
        let menu = app.buttons["assistant.motion"]
        XCTAssertTrue(menu.waitForExistence(timeout: 20))
        capture(app, "assistant-welcome")
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        prompt.tap()
        prompt.typeText("Keep me")
        menu.tap()
        let wave = app.buttons["motion.wave"]
        XCTAssertTrue(wave.waitForExistence(timeout: 6))
        capture(app, "assistant-picker")
        wave.tap()
        XCTAssertTrue(wave.isSelected)
        app.buttons["motion.orbit"].tap()
        XCTAssertTrue(app.buttons["motion.orbit"].isSelected)
        app.buttons["motion.bloom"].tap()
        let toggle = app.switches["motion.reduced"].firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 4))
        let initial = toggle.value as? String
        toggle.tap()
        XCTAssertNotEqual(toggle.value as? String, initial)
        app.buttons["motion.done"].tap()
        XCTAssertTrue(menu.waitForExistence(timeout: 4))
        menu.tap()
        XCTAssertTrue(toggle.waitForExistence(timeout: 4))
        XCTAssertNotEqual(toggle.value as? String, initial)
        toggle.tap()
        app.buttons["motion.done"].tap()
        XCTAssertEqual(prompt.value as? String, "Keep me")
        XCTAssertFalse(app.staticTexts["让知识，成为下一步行动"].exists)
    }

    func testHomeOpensAssistantAndPreservesDraftAcrossLayouts() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo"]
        app.launch()
        let shortcut = app.buttons["home.assistant"]
        XCTAssertTrue(shortcut.waitForExistence(timeout: 20))
        capture(app, "workspace-overview")
        shortcut.tap()
        let menu = app.buttons["assistant.options"]
        XCTAssertTrue(menu.waitForExistence(timeout: 6))
        app.buttons["安排今天的待办"].tap()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        let original = prompt.value as? String
        XCTAssertTrue(original?.contains("优先级") == true)
        for layout in ["专注", "分栏", "对话"] {
            menu.tap()
            let choice = app.buttons[layout].firstMatch
            XCTAssertTrue(choice.waitForExistence(timeout: 4))
            choice.tap()
            XCTAssertEqual(prompt.value as? String, original)
            XCTAssertTrue(app.buttons["assistant.send"].isHittable)
        }
    }

    func testLargerTypeStillHasReachableControls() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "--screen", "assistant",
                               "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityM"]
        app.launch()
        let motion = app.buttons["assistant.motion"]
        XCTAssertTrue(motion.waitForExistence(timeout: 20))
        XCTAssertTrue(motion.isHittable)
        capture(app, "assistant-large-text")
        motion.tap()
        let choice = app.buttons["motion.orbit"]
        XCTAssertTrue(choice.waitForExistence(timeout: 6))
        choice.tap()
        XCTAssertTrue(choice.isSelected)
        capture(app, "motion-large-text")
        app.buttons["motion.bloom"].tap()
        let done = app.buttons["motion.done"]
        XCTAssertTrue(done.isHittable)
        done.tap()
        XCTAssertTrue(app.buttons["assistant.send"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["assistant.send"].isHittable)
    }

    func testHomeCompletionAndCalendar() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo"]
        app.launch()
        let task = app.buttons["完成：完善 TroveDeck 的设计细节"]
        XCTAssertTrue(task.waitForExistence(timeout: 20))
        task.tap()
        XCTAssertTrue(task.waitForNonExistence(timeout: 5))
        app.buttons["home.calendar"].tap()
        XCTAssertTrue(app.navigationBars["日历"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["梳理新一周的阅读计划"].waitForExistence(timeout: 6))
        capture(app, "calendar")
    }

    func testDeskOpensCurrentTurnDetails() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "--screen", "assistant"]
        app.launch()
        let settings = app.buttons["assistant.options"]
        XCTAssertTrue(settings.waitForExistence(timeout: 20))
        settings.tap()
        app.buttons["分栏"].firstMatch.tap()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        prompt.tap()
        prompt.typeText("Hello")
        app.buttons["assistant.send"].tap()
        let heading = app.staticTexts["本轮详情"].firstMatch
        let trace = app.buttons["assistant.trace"].firstMatch
        // The demo streams an answer and follows the bottom edge. Wait for the
        // final row before locating the trace so it cannot move under the tap.
        XCTAssertTrue(app.buttons["复制回复"].waitForExistence(timeout: 15))
        if !heading.exists {
            let transcript = app.scrollViews["assistant.transcript"].firstMatch
            for _ in 0..<4 where !trace.isHittable { transcript.swipeDown() }
            XCTAssertTrue(trace.wait(for: \.isHittable, toEqual: true, timeout: 5))
            trace.tap()
        }
        XCTAssertTrue(heading.waitForExistence(timeout: 6))
        let search = app.buttons.containing(.staticText, identifier: "搜索知识库").firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 8))
        capture(app, "turn-inspector")
        if app.buttons["完成"].exists { app.buttons["完成"].tap() }
        settings.tap()
        app.buttons["对话"].firstMatch.tap()
    }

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

    func testFindAndVerifyDocumentExcerpt() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "--screen", "knowledge", "-trove.interface.language", "zh-CN"]
        app.launch()
        let field = app.searchFields.firstMatch
        guard field.waitForExistence(timeout: 10) else {
            capture(app, "knowledge-search-initial")
            return XCTFail("Missing document search. " + app.debugDescription)
        }
        field.tap(); field.typeText("NavigationStack")
        let hit = app.descendants(matching: .any)["documents.match.demo-doc-1"].firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 10))
        capture(app, "knowledge-evidence-results")
        hit.tap()
        XCTAssertTrue(app.buttons["documents.current"].waitForExistence(timeout: 8))
        XCTAssertFalse(app.buttons["编辑"].exists)
        capture(app, "knowledge-pinned-excerpt")
        app.buttons["documents.current"].tap()
        XCTAssertTrue(app.buttons["编辑"].waitForExistence(timeout: 8))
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

    private func assertTouchTarget(_ control: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        // A rotated accessibility frame can report a 44 pt edge as 43.99999999999997.
        let frame = control.frame
        XCTAssertGreaterThanOrEqual(min(frame.width, frame.height), 44 - 0.001, file: file, line: line)
        XCTAssertTrue(control.isHittable, file: file, line: line)
    }

    func testAccessibleLayoutsAndTheme() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        XCTAssertTrue(app.buttons["assistant.send"].waitForExistence(timeout: 20))
        defer { XCUIDevice.shared.orientation = .portrait }
        XCUIDevice.shared.orientation = .landscapeLeft
        // A folded device or a multitasking window can stay portrait after the device rotates.
        // Check actual controls against the presented keyboard, regardless of the window's shape.
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        prompt.tap()
        let dismissKeyboard = app.buttons["assistant.dismissKeyboard"]
        XCTAssertTrue(dismissKeyboard.waitForExistence(timeout: 5))
        assertTouchTarget(dismissKeyboard)
        // A software keyboard can finish appearing after the first focus event.
        // A connected hardware keyboard may never expose keys.
        let keyboard = app.keyboards.firstMatch
        if keyboard.waitForExistence(timeout: 3) {
            XCTAssertTrue(keyboard.wait(for: \.isHittable, toEqual: true, timeout: 5))
        }
        let text = "Keep after rotation"
        prompt.typeText(text)
        XCTAssertEqual(prompt.value as? String, text, "Input changed before any layout change")
        let send = app.buttons["assistant.send"]
        // XCUITest can briefly switch input methods during typeText. Re-query
        // the software keyboard before sampling the final composer geometry.
        if keyboard.waitForExistence(timeout: 3) {
            XCTAssertTrue(keyboard.wait(for: \.isHittable, toEqual: true, timeout: 5))
            XCTAssertLessThanOrEqual(send.frame.maxY, keyboard.frame.minY + 1)
            XCTAssertLessThanOrEqual(dismissKeyboard.frame.maxY, keyboard.frame.minY + 1)
        }
        assertTouchTarget(send)
        capture(app, "mobile-assistant-keyboard")
        assertTouchTarget(dismissKeyboard)
        dismissKeyboard.tap()
        XCTAssertTrue(dismissKeyboard.waitForNonExistence(timeout: 5))
        let motion = app.buttons["assistant.motion"]
        XCTAssertTrue(motion.waitForExistence(timeout: 6))
        assertTouchTarget(motion)
        XCTAssertEqual(prompt.value as? String, text, "Dismissing the keyboard changed the draft")
        motion.tap()
        app.buttons["motion.done"].tap()
        XCTAssertTrue(send.waitForExistence(timeout: 6))
        XCTAssertEqual(prompt.value as? String, text, "Opening the preview changed the draft")
        capture(app, "mobile-assistant-landscape")
        XCUIDevice.shared.orientation = .portrait
        XCTAssertTrue(motion.waitForExistence(timeout: 6))
        XCTAssertTrue(motion.isHittable)
        XCTAssertEqual(prompt.value as? String, text, "Rotation changed the draft")
        capture(app, "mobile-assistant-phone")
    }

    func testSpeechConsentEditingAndInsertionWithoutSending() throws {
        let app = XCUIApplication(); app.launchArguments = ["--demo", "--screen", "assistant"]; app.launch()
        let prompt = app.descendants(matching: .any).matching(identifier: "assistant.prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 20)); prompt.tap(); prompt.typeText("Existing draft")
        let speech = app.buttons["assistant.speech"]
        XCTAssertTrue(speech.wait(for: \.isHittable, toEqual: true, timeout: 5))
        speech.tap()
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
    func testTaskAndLedgerEditorsProtectUnfinishedInput() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--demo", "--screen", "todos"]
        app.launch()
        func checkEditor(_ name: String, field: String, text: String) {
            let input = app.descendants(matching: .any).matching(identifier: field).firstMatch
            XCTAssertTrue(input.waitForExistence(timeout: 8))
            input.tap()
            input.typeText(text)
            let done = app.buttons[name + ".dismissKeyboard"]
            XCTAssertTrue(done.waitForExistence(timeout: 5))
            done.tap()
            XCTAssertTrue(done.waitForNonExistence(timeout: 6))
            app.buttons["取消"].firstMatch.tap()
            app.alerts.buttons["继续编辑"].firstMatch.tap()
            XCTAssertEqual(input.value as? String, text)
            app.buttons["取消"].firstMatch.tap()
            app.alerts.buttons["放弃"].firstMatch.tap()
            XCTAssertTrue(input.waitForNonExistence(timeout: 5))
        }
        XCTAssertTrue(app.buttons["添加待办"].waitForExistence(timeout: 20))
        capture(app, "native-todos")
        app.buttons["添加待办"].tap()
        app.buttons["新建待办"].firstMatch.tap()
        checkEditor("todo", field: "todo.title", text: "Read later")
        let ledger = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "账本")).firstMatch
        ledger.tap()
        let entry = app.buttons["记一笔"]
        XCTAssertTrue(entry.waitForExistence(timeout: 8))
        capture(app, "native-ledger")
        entry.tap()
        checkEditor("ledger", field: "ledger.amount", text: "128")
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
        let done = app.buttons["article.dismissKeyboard"]
        XCTAssertTrue(done.waitForExistence(timeout: 5))
        XCTAssertTrue(done.isHittable)
        done.tap()
        let body = app.webViews.textViews.firstMatch
        XCTAssertTrue(body.waitForExistence(timeout: 15), app.webViews.debugDescription)
        body.tap(); body.typeText("Native rich article acceptance.")
        capture(app, "article-editor")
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
        XCTAssertTrue(app.staticTexts["移入回收站"].exists)
        XCTAssertTrue(app.staticTexts["演示文章将从资料列表移除，可在回收站恢复。"].exists)
        capture(app, "assistant-approval")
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
