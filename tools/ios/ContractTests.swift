import Foundation

private enum Failure: Error { case assertion(String) }
private func require(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
    guard try condition() else { throw Failure.assertion(message) }
}
private final class MockProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var captured: [URLRequest] = []
    nonisolated(unsafe) static var attempt = 0
    nonisolated(unsafe) static var malformedAttempt = 0
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == "server.example" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.captured.append(request)
        let path = request.url!.path
        let body: String
        var code = 200
        var headers = ["Content-Type": "application/json"]
        if path.hasSuffix("auth/login") {
            body = "{\"csrf_token\":\"synthetic-csrf\"}"
            headers["Set-Cookie"] = "kc_session=synthetic-session; Path=/; HttpOnly; Secure; SameSite=Strict"
        } else if path.hasSuffix("auth/me") { body = "{\"user_id\":\"synthetic-user\",\"username\":\"demo\"}" }
        else if path.hasSuffix("query/kb_read_article") {
            let offline = request.url?.query?.contains("offline") == true
            code = offline ? 503 : 404
            body = offline ? #"{"error":{"code":"source_offline"}}"# : #"{"error":{"code":"not_found","message":"denied"}}"#
        }
        else if path.hasSuffix("/events") {
            headers["Content-Type"] = "text/event-stream"
            body = ": heartbeat\r\n\r\nid: 1\r\ndata: {\"seq\":1,\"kind\":\"delta\",\"payload\":{\"delta\":\"中文\"}}\r\n\r\n"
        }
        else if path.hasSuffix("commands/todo_create_item") {
            Self.attempt += 1
            code = Self.attempt == 1 ? 500 : 200
            body = code == 500 ? "{\"error\":{\"message\":\"unknown result\"}}" : "{\"id\":\"synthetic-todo\"}"
        } else if path.hasSuffix("commands/article_save_draft") {
            Self.malformedAttempt += 1
            body = Self.malformedAttempt == 1 ? "{truncated" : "{\"version\":1}"
        } else { body = "{\"items\":[]}" }
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: headers)!, cacheStoragePolicy: .notAllowed)
        let bytes = Data(body.utf8); let pivot = bytes.count / 2
        client?.urlProtocol(self, didLoad: Data(bytes.prefix(pivot)))
        client?.urlProtocol(self, didLoad: Data(bytes.dropFirst(pivot)))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() { }
}

@main
struct ContractTests {
    @MainActor static func main() async throws {
        var passed = 0
        func check(_ description: String, _ operation: () throws -> Void) throws { try operation(); passed += 1; print("PASS \(description)") }
        try check("page references only accept canonical IDs and preserve Markdown labels as data") {
            let doc = UUID().uuidString.lowercased(), block = UUID().uuidString.lowercased()
            let ref = PageReference(document: doc, block: block, embedded: true)!
            try require(PageReference(ref.path) == ref, "Lost reference")
            let insertion = PageLinkInsertion(reference: ref, label: "原文")
            let result = insertion.inserting(in: "🙂改这里。", format: "markdown", selection: NSRange(location: 2, length: 3))
            try require(result.body == "🙂[原文](\(ref.path))。" && result.caret == result.body.utf16.count - 1, "Lost selection")
            let fallback = insertion.inserting(in: "保留", format: "text", selection: nil)
            try require(fallback.body == "保留\n原文 " + ref.path + " ", "Lost text without a cursor")
            try require(PageReference("https://example.org" + ref.path) == nil, "External reference")
            try require(PageReference(ref.path + "&x=1") == nil && PageReference(document: doc, embedded: true) == nil, "Invalid anchor")
            try require(ref.insertion("[a]\nb", format: "markdown") == "[\\[a\\] b](\(ref.path))", "Unsafe label")
            let first = PageLinkInsertion(reference: ref, label: "a")
            try require(first.id != PageLinkInsertion(reference: ref, label: "a").id, "Two insertions were deduplicated")
        }
        try check("paragraph requests bind the baseline and approval only carries selected indices") {
            let doc: JSONValue = ["id": "p", "content_hash": "h", "lifecycle_version": 7, "search_enabled": true]
            let b: JSONValue = ["document_id": "p", "block_id": .string(UUID().uuidString.lowercased()), "editable": true, "text": "secret"]
            let request = try DocumentBlocks.request(doc, blocks: [b], model: "m", instruction: " edit ", ask: false)
            try require(request["block_ids"].array == [b["block_id"]] && request["expected_version"] == 7 && request["expected_hash"] == "h" && request["text"] == .null, "Bad request")
            try require((try? DocumentBlocks.request(doc, blocks: [b,b], model: "m", instruction: "q", ask: true)) == nil, "Duplicate block")
            let a: JSONValue = ["kind": "paragraphs", "state": "proposed", "version": 3, "fingerprint": "f",
                                "payload": ["library_id": "lib", "changes": [[:], [:]]]]
            let accepted = try DocumentBlocks.decision(a, selected: [1])
            try require(accepted["selected"] == [1] && accepted["fingerprint"] == "f" && accepted["library_id"] == "lib", "Wrong approval")
            try require((try? DocumentBlocks.decision(a, selected: [])) == nil, "Empty approval")
            try require((try? DocumentBlocks.decision(a, selected: [2])) == nil, "Unknown change")
            var stale = a
            stale["conflict"] = "changed"
            try require((try? DocumentBlocks.decision(stale, selected: [0])) == nil, "Stale proposal")
            try require(try DocumentBlocks.decision(stale, selected: [0], reject: true)["selected"] == .null, "Reject leaked selection")
        }
        try check("template variables and private draft writes do not echo read metadata") {
            let key = DocumentBlocks.template(["id":"t","version":4], values:["field":"value"])
            try require(key["template_version"] == 4 && key["values"]["field"] == "value", "Wrong template version")
            let draft = DocumentBlocks.editor(["version":5, "title":"A", "owner_id":"owner"], draftID:"d", accountID:"a")["editor"]
            try require(draft["draft_id"] == "d" && draft["expected_version"] == 5 && draft["owner_id"] == .null, "Unsafe write metadata")
        }
        try check("only verified sandbox purchases can complete for the same account") {
            let token = UUID()
            try require(PurchasePolicy.canSubmit(environment: "Sandbox", accountToken: token, expectedToken: token, sameSession: true), "Sandbox denied")
            for environment in ["Production", "Xcode", "LocalTesting", ""] {
                try require(!PurchasePolicy.canSubmit(environment: environment, accountToken: token, expectedToken: token, sameSession: true), "Unsafe receipt submitted")
            }
            try require(!PurchasePolicy.canSubmit(environment: "Sandbox", accountToken: UUID(), expectedToken: token, sameSession: true), "Account transferred")
            try require(!PurchasePolicy.canSubmit(environment: "Sandbox", accountToken: nil, expectedToken: nil, sameSession: true), "Unbound purchase accepted")
            try require(!PurchasePolicy.canFinish(serverVerified: true, environment: "sandbox", sameSession: false), "Old session finished")
            try require(!PurchasePolicy.canFinish(serverVerified: false, environment: "sandbox", sameSession: true), "Unverified purchase finished")
            try require(!PurchasePolicy.canFinish(serverVerified: true, environment: "production", sameSession: true), "Live purchase finished")
            try require(PurchasePolicy.canFinish(serverVerified: true, environment: "sandbox", sameSession: true), "Verified purchase not finished")
        }
        try check("document searches send the selected library and all filters before ranking") {
            var request = DocumentSearch(term: " CL-042 ", library: "lib", mode: .exact, format: .html,
                                         label: "售后", days: 7, ancestor: "root")
            let payload = request.payload(at: Date(timeIntervalSince1970: 604800))
            try require(request.action == "kb_search" && payload["query"] == "CL-042", "Wrong retrieval operation")
            try require(payload["library_ids"] == ["lib"] && payload["intent"] == "exact", "Missing server scope")
            try require(payload["filters"]["ancestor_id"] == "root" && payload["filters"]["labels"] == ["售后"], "Missing metadata")
            try require(payload["filters"]["updated_since"] == "1970-01-01T00:00:00Z", "Incorrect range")
            request.mode = .title
            try require(request.action == "kb_list_documents" && request.payload()["library_id"] == "lib", "Title mode used a model")
            try require(request.payload(offset: 20)["offset"].int == 20, "Missing title page")
            try require(DocumentSearch(term: "x").payload()["library_ids"] == .null, "All libraries must not send an empty list")
        }
        try check("evidence is grouped and verified by document, revision and chunk") {
            let hit: JSONValue = ["document_id":"d","library_id":"lib","chunk_id":"c","revision":"r","text":"evidence"]
            var neighbor = hit; neighbor["chunk_id"] = "next"
            var foreign = hit; foreign["document_id"] = "other"; foreign["library_id"] = "another"
            let result: JSONValue = ["items": .array([hit,hit,neighbor,foreign]),"degraded":true,
                                     "coverage":["total":2,"indexed":1,"stale":1]]
            let groups = DocumentSearch(term: "test", library: "lib").groups(result)
            try require(groups.count == 1 && groups.first?["other_matches"].array.count == 1, "Incorrect deduplication or scope")
            let payload = try DocumentEvidence.request(hit)
            try require(payload["document_id"] == "d" && payload["revision"] == "r" && payload["neighbors"] == 1, "Missing pinned identity")
            let evidence = try DocumentEvidence(hit: hit, response:["items":.array([hit,neighbor])])
            try require(evidence.selected == hit && evidence.items.count == 2, "Lost neighbors")
            let url = evidence.link(server: URL(string:"https://kb.example.com/?q=private#unsafe")!)
            try require(url?.absoluteString == "https://kb.example.com/app/knowledge?id=d&revision=r&chunk=c", "Leaking context in evidence URL")
            try require((try? DocumentEvidence(hit:hit,response:result)) == nil, "Cross-document context accepted")
            try require((try? DocumentEvidence(hit:hit,response:["items":.array([hit,hit])])) == nil, "Ambiguous evidence accepted")
            neighbor["revision"] = "newer"
            try require((try? DocumentEvidence(hit:hit,response:["items":.array([hit,neighbor])])) == nil, "Mixed revisions accepted")
            try require((try? DocumentEvidence(hit:hit,response:["items":[]])) == nil, "Missing chunk accepted")
            try require(DocumentSearch.notices(result).count == 3, "Degradation or incomplete coverage omitted")
            try require(DocumentEvidence.freshness(["freshness":"stale","is_active_revision":true]) == tr("原件已有新版"), "Stale source hidden")
            try require(DocumentEvidence.location(["heading_path":["A","B"],"table":1,"row":4]).contains("A › B"), "No location")
        }
        try check("money remains an exact decimal string") {
            let data = Data("{\"amount\":\"9007199254740993.09\"}".utf8)
            let decoded = try JSONDecoder().decode(JSONValue.self, from: data)
            try require(decoded["amount"].string == "9007199254740993.09", "Money was coerced")
            try require(Display.money("1234.56").contains("1,234.56"), "Money format mismatch")
            try require(Display.money("1.234", currency: "KWD").contains("1.234"), "Three-decimal currency lost precision")
        }
        try check("timestamps use the user's zone and fixed format") {
            try require(Display.timestamp("2026-10-22T04:30:02Z") == "2026-10-22 12:30:02", "Timezone mismatch")
            try require(Display.timestamp("2026-10-22T04:30:02.123Z", timezone: "UTC") == "2026-10-22 04:30:02", "Fractional timestamp mismatch")
        }
        try check("reject insecure, credential-bearing and path-bearing servers") {
            for server in ["http://example.com", "https://user:pass@example.com", "https://example.com/path", "https://example.com?q=key", "file:///tmp"] {
                do { _ = try APIClient.validateServer(server); throw Failure.assertion("Invalid server accepted") }
                catch is ClientError { }
            }
            _ = try APIClient.validateServer("https://server.example/")
            _ = try APIClient.validateServer("http://127.0.0.1:18051")
        }
        try check("SSE buffers multiple data lines and ignores keepalive") {
            var parser = SSEParser()
            try require(try parser.feed(": keepalive") == nil, "Comment produced event")
            _ = try parser.feed("data: {\"seq\":1,")
            _ = try parser.feed("data: \"kind\":\"delta\",\"payload\":{\"delta\":\"你好\"}}")
            let event = try parser.feed("")
            try require(event?["seq"].int == 1 && event?["payload"]["delta"].string == "你好", "SSE corruption")
            try require(try parser.feed("") == nil, "Empty dispatch duplicated event")
        }
        try check("SSE has a bounded event size") {
            var parser = SSEParser()
            do { _ = try parser.feed("data:" + String(repeating: "x", count: 2 * 1024 * 1024 + 1)); throw Failure.assertion("Unbounded event") }
            catch is ClientError { }
        }
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [MockProtocol.self]
        let api = APIClient(server: "https://server.example", restore: false, persist: false, configuration: config)
        let user = try await api.login(server: "https://server.example", username: "demo", password: "synthetic-password")
        try check("native login reuses server cookies and CSRF without persistent passwords") {
            try require(user["username"].string == "demo", "Login failed")
            let r = try api.request("commands/todo_create_item", method: "POST", payload: ["title": "demo"])
            try require(r.value(forHTTPHeaderField: "Origin") == "https://server.example", "Origin mismatch")
            try require(r.value(forHTTPHeaderField: "Cookie") == "kc_session=synthetic-session", "Session missing")
            try require(r.value(forHTTPHeaderField: "X-CSRF-Token") == "synthetic-csrf", "CSRF missing")
        }
        for action in ["kb_search", "kb_list_documents"] {
            _ = try await api.query(action, ["query": "private query"])
            try check(action + " keeps user queries out of API URLs") {
                guard let request = MockProtocol.captured.last else { throw Failure.assertion("Request missing") }
                try require(request.httpMethod == "POST" && request.url?.query == nil, "Unexpected query in URL")
                try require(request.value(forHTTPHeaderField: "X-CSRF-Token") == "synthetic-csrf", "Missing CSRF")
                try require(request.value(forHTTPHeaderField: "Idempotency-Key") == nil, "Read treated as mutation")
            }
        }
        do {
            _ = try await api.query("kb_read_article", ["document_id": "offline"])
            throw Failure.assertion("Missing original accepted")
        } catch ClientError.originalUnavailable { }
        do {
            _ = try await api.query("kb_read_article", ["document_id": "denied"])
            throw Failure.assertion("Denied read accepted")
        } catch ClientError.message(let text) {
            try check("authorization errors cannot trigger parsed fallback") { try require(text == "denied", "Wrong error") }
        }
        let payload: JSONValue = ["title": "same request", "list_id": "demo-list"]
        do { _ = try await api.command("todo_create_item", payload); throw Failure.assertion("500 accepted") } catch is ClientError { }
        _ = try await api.command("todo_create_item", payload)
        try check("a retry after an unknown result retains its idempotency key") {
            let writes = MockProtocol.captured.filter { $0.url!.path.hasSuffix("commands/todo_create_item") }
            try require(writes.count == 2, "Unexpected write count")
            try require(writes[0].value(forHTTPHeaderField: "Idempotency-Key") != nil, "Missing idempotency key")
            try require(writes[0].value(forHTTPHeaderField: "Idempotency-Key") == writes[1].value(forHTTPHeaderField: "Idempotency-Key"), "Retry key changed")
        }
        var streamed: [JSONValue] = []
        do { _ = try await api.command("article_save_draft", payload); throw Failure.assertion("Malformed success accepted") } catch is ClientError { }
        _ = try await api.command("article_save_draft", payload)
        try check("malformed success responses preserve the original write identity") {
            let writes = MockProtocol.captured.filter { $0.url!.path.hasSuffix("commands/article_save_draft") }
            try require(writes.count == 2 && writes[0].value(forHTTPHeaderField: "Idempotency-Key") == writes[1].value(forHTTPHeaderField: "Idempotency-Key"), "Malformed response cleared write identity")
        }
        try await api.stream(run: "test", after: 0) { streamed.append($0) }
        try check("URLSession byte streaming preserves CRLF frame boundaries and Unicode") {
            try require(streamed.count == 1 && streamed[0]["payload"]["delta"].string == "中文", "SSE byte framing lost an event")
        }
        let workspace = Workspace(); await workspace.enterDemo()
        try check("demo data is isolated and includes all modules") {
            try require(workspace.isDemo && workspace.documents.count == 3 && workspace.todos.count == 4 && workspace.accounts.count == 1, "Demo modules unavailable")
        }
        let previewID = UUID().uuidString.lowercased()
        let image: JSONValue = ["id": .string(previewID)]
        workspace.attachments = [image]
        workspace.draft = "Unsent"
        let beforeRemoval = MockProtocol.captured.count
        await workspace.removeAttachment(UUID().uuidString)
        try check("unrelated image cannot be removed from a draft") {
            try require(workspace.attachments == [image] && workspace.draft == "Unsent", "Draft changed")
        }
        await workspace.removeAttachment(previewID)
        try check("demo attachment removal is local and preserves text") {
            try require(workspace.attachments.isEmpty && workspace.draft == "Unsent", "Attachment not removed")
            try require(MockProtocol.captured.count == beforeRemoval, "Demo attempted a remote deletion")
        }
        let removal = Workspace(client: api)
        removal.attachments = [image]
        removal.draft = "Keep"
        await removal.removeAttachment(previewID)
        try check("an unconfirmed image removal keeps the original draft intact") {
            try require(MockProtocol.captured.last?.httpMethod == "DELETE", "Unexpected mutation")
            try require(removal.error != nil && removal.attachments == [image] && removal.draft == "Keep", "Ambiguous removal cleared draft")
        }
        let id = "state-machine-test"
        workspace.runs = [["id": .string(id), "event_seq": 0, "state": "running", "blocks": []]]
        let event: JSONValue = ["seq": 1, "kind": "delta", "payload": ["key": "answer", "type": "text", "delta": "One"]]
        workspace.applyEvent(event, runID: id); workspace.applyEvent(event, runID: id)
        try check("replayed SSE events never duplicate assistant text") {
            try require(workspace.runs[0]["blocks"].array.first?["text"].string == "One", "Duplicate delta")
        }
        workspace.applyEvent(["seq": 3, "kind": "delta", "payload": ["key": "answer", "type": "text", "delta": "wrong"]], runID: id)
        try check("a missing SSE event requests snapshot recovery") {
            try require(workspace.streamNotice != nil && workspace.runs[0]["event_seq"].int == 1, "Gap was accepted")
        }
        let draftWorkspace = Workspace()
        await draftWorkspace.enterDemo()
        draftWorkspace.draft = "new conversation draft"
        await draftWorkspace.openConversation(["id": "demo-history"])
        draftWorkspace.draft = "history draft"
        draftWorkspace.newConversation()
        try check("conversation switching preserves unsent drafts without sharing them") {
            try require(draftWorkspace.draft == "new conversation draft", "New draft was lost")
        }
        await draftWorkspace.openConversation(["id": "demo-history"])
        try check("returning to a conversation restores only its own draft") {
            try require(draftWorkspace.draft == "history draft", "Draft leaked across conversations")
            draftWorkspace.draft = String(repeating: "a", count: 16001)
            try require(!draftWorkspace.canSend, "Oversized prompt accepted")
        }
        try check("SSE snapshots retain known usage when the snapshot omits it") {
            draftWorkspace.runs = [["id": "usage-run", "usage": [["id": "usage", "input_tokens": 12]]]]
            draftWorkspace.replaceRun(["id": "usage-run", "state": "completed"])
            try require(draftWorkspace.runs[0]["usage"].array.first?["input_tokens"].int == 12, "Snapshot lost usage")
        }
        try check("usage distinguishes zero, missing and partially reported counts") {
            let counts: [JSONValue] = [["total_tokens": 2, "input_tokens": 1, "cache_read_tokens": 0],
                                       ["total_tokens": 3, "input_tokens": .null, "cache_read_tokens": 0]]
            try require(AssistantUsage.total(counts, key: "total_tokens") == "5", "Wrong total")
            try require(AssistantUsage.total(counts, key: "cache_read_tokens") == "0", "Zero hidden")
            try require(AssistantUsage.total(counts, key: "input_tokens") == "未完整报告", "Partial count treated as a total")
            try require(AssistantUsage.total(counts, key: "output_tokens") == "未提供", "Missing count treated as zero")
        }
        try check("timeline separates intermediate text, streamed calls and final answer") {
            let run: JSONValue = ["state": "completed", "blocks": [
                ["kind": "text", "key": "0:text", "text": "intro"],
                ["kind": "tool", "key": "0:tool:1", "state": "completed", "result": ["items": [[:], [:]], "has_more": true]],
                ["kind": "tool", "key": "0:tool:2", "state": "failed"],
                ["kind": "text", "key": "1:text", "text": "answer"]]]
            let activity = AssistantActivity(run)
            try require(activity.answer.map { $0["text"].string } == ["answer"], "Duplicated preamble")
            try require(activity.steps.count == 3 && activity.summary == "2 次工具调用 · 1 次失败", "Failed tool not visible")
            try require(AssistantActivity.detail(activity.steps[1]) == "返回 2 项，还有更多", "Missing partial flag")
            try require(AssistantActivity.detail(["state": "completed", "result": ["items": [], "truncated": true]]) == "仅返回部分结果", "Truncated result hidden")
            try require(AssistantActivity(["blocks": [["kind": "text", "key": "answer"]]]).answer.count == 1, "Legacy answer lost")
        }
        try check("approval and unknown results stay outside collapsible traces") {
            let activity = AssistantActivity(["state": "running", "blocks": [
                ["kind": "tool", "state": "unknown"], ["kind": "tool", "state": "pending"]]])
            try require(activity.attention && !activity.live && activity.steps.isEmpty && activity.summary == "结果待核对", "Unsafe grouping")
            let pending = AssistantActivity(["state": "awaiting_approval"])
            try require(pending.attention && pending.summary == "等待你的确认", "Approval misclassified")
            try require(!AssistantActivity(["state": "running"], paused: true).live, "Animating a disconnected run")
        }
        try check("partial arguments stay private, progress preserves zero and active labels") {
            let live = AssistantActivity(["state": "running", "blocks": [
                ["kind": "tool", "state": "executing", "preview": ["label": "查阅账本"],
                 "progress": ["message": "已读取", "progress": 0, "total": 7]]]])
            try require(live.summary == "查阅账本" && AssistantActivity.detail(live.steps[0]) == "已读取 · 0 / 7", "Progress lost")
            let stream: JSONValue = ["kind": "tool_stream", "text": "test-private-input"]
            try require(AssistantActivity.title(stream) == "准备工具" && AssistantActivity.detail(stream).isEmpty, "Partial input leaked")
        }
        try check("layout adapts to readable width and visual preferences are account-scoped") {
            let a = AssistantLayout.preferenceKey("one|account")
            try require(a == AssistantLayout.preferenceKey("one|account") && !a.contains("account"), "Unexpected preference key")
            try require(a != AssistantLayout.preferenceKey("two|account"), "Different servers share preferences")
            try require(!AssistantLayout.desk.showsColumn(width: 430, largeText: false), "Phone must use a sheet")
            try require(AssistantLayout.desk.showsColumn(width: 900, largeText: false), "Tablet did not split")
            try require(!AssistantLayout.desk.showsColumn(width: 900, largeText: true), "Text would be clipped")
        }
        try check("streamed evidence replaces matching metadata and hides stale citation targets") {
            let id = UUID().uuidString.lowercased()
            let text = "source [[source:\(id)]]"
            workspace.runs = [["id": "r", "event_seq": 0, "state": "running"]]
            for n in 1...2 {
                workspace.applyEvent(["seq": .number(Double(n)), "kind": "sources", "payload": [
                    "items": [["id": .string(id), "available": .bool(n == 1)]]]], runID: "r")
                let sources = workspace.runs[0]["sources"].array
                try require(sources.count == 1, "Citation duplicated")
                try require(AssistantReferences.readable(text, sources: sources) == (n == 1 ? "source 〔来源 1〕" : "source 〔来源不可用〕"), "Stale source")
            }
            workspace.applyEvent(["seq": 3, "kind": "notice", "payload": ["message": "提示"]], runID: "r")
            try require(workspace.runs[0]["notice"].string == "提示", "Notice became a reconnect request")
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("kc-drafts-" + UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProtectedDrafts(root: root, key: Data(repeating: 42, count: 32))
        let draft = ArticleDraftSession(workspace: draftWorkspace, store: store)
        draft.change("title", "private synthetic buffer")
        draft.change("body", "<p>Never leave plaintext on disk</p>")
        let closed = await draft.close()
        let buffers = try await store.read(scope: draftWorkspace.accountScope)
        let other = try await store.read(scope: "other-account")
        try check("private recovery buffers persist and isolate accounts") {
            try require(closed && buffers.count == 1 && other.isEmpty, "Draft store lost isolation")
            let file = try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)[0]
            try require(!String(decoding: Data(contentsOf: file), as: UTF8.self).contains("plaintext"), "Draft was not encrypted")
        }
        let recovered = ArticleDraftSession(workspace: draftWorkspace, restored: buffers[0], store: store)
        let synchronized = await recovered.sync()
        try check("recovered edits preserve body, identity and version acknowledgements") {
            try require(recovered.id == draft.id && recovered.value["body"] == draft.value["body"], "Recovery altered draft")
            try require(synchronized && recovered.value["expected_version"].int == 1, "Saved before acknowledgement")
        }
        try await store.clear(scope: draftWorkspace.accountScope)
        draftWorkspace.user = nil
        let staleSave = await recovered.sync()
        try check("a departed account cannot save a stale editor") { try require(!staleSave, "Stale draft saved") }
        try check("interface copy keeps user text opaque and handles English counts") {
            let file = URL(fileURLWithPath: "web/src/locales/shared/interface.en.json")
            let copy = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: file))
            try require(InterfaceCopy.render("{0} 次工具调用", [1], in: copy) == "1 tool call", "singular")
            try require(InterfaceCopy.render("{0} 次工具调用", [3], in: copy) == "3 tool calls", "plural")
            try require(InterfaceCopy.render("复制{0}", ["登录{0}"], in: copy) == "Copy 登录{0}", "literal data")
            try require(InterfaceCopy.render("复制{0}", ["登录"], in: [:]) == "复制登录", "source fallback")
            try require(InterfaceLanguage(rawValue: "fr") == nil, "unknown language")
            let noticesFile = file.deletingLastPathComponent().appendingPathComponent("service.en.json")
            let notices = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: noticesFile))
            try require(notices["用户名或密码不正确"] == "Incorrect username or password.", "sign-in error")
            try require(notices["创建待办清单"] == "Create task list", "tool label")
        }
        passed += try await SpeechTests.run()
        print("\(passed) iOS contract tests passed; no real server was contacted.")
    }
}
