import Foundation
import Observation

@MainActor @Observable
final class Workspace {
    let client: APIClient
    init(client: APIClient = APIClient()) { self.client = client }
    var user: JSONValue?
    var isDemo = false
    var isRestoring = true
    var error: String?
    var busy = false
    var libraries: [JSONValue] = []
    var documents: [JSONValue] = []
    var lists: [JSONValue] = []
    var todos: [JSONValue] = []
    var books: [JSONValue] = []
    var accounts: [JSONValue] = []
    var transactions: [JSONValue] = []
    var models: [JSONValue] = []
    var externalTools: [JSONValue] = []
    var selectedExternal = Set<String>()
    var conversations: [JSONValue] = []
    var currentConversation: String?
    var runs: [JSONValue] = []
    var selectedModel = ""
    var reasoning = "default"
    var modules = Set(["knowledge", "todos", "finance", "calendar"])
    var draft = ""
    var foreground = true
    private var unsent: [String: (String, [JSONValue])] = [:]
    var accountScope: String { isDemo ? "local-demo" : client.baseURL.absoluteString + "|" + (user?["user_id"].string ?? "") }
    private func keepDraft() { unsent[currentConversation ?? "new"] = (draft, attachments) }
    private func restoreDraft() {
        let saved = unsent[currentConversation ?? "new"]
        draft = saved?.0 ?? ""; attachments = saved?.1 ?? []
    }
    func setAppearance(color: String, mode: String) async {
        await perform {
            if self.isDemo {
                self.user?["theme_color"] = .string(color); self.user?["theme_mode"] = .string(mode)
            } else {
                _ = try await self.command("appearance_update", ["expected_version": self.user?["theme_version"] ?? 0,
                    "theme_color": .string(color), "theme_mode": .string(mode)])
                self.user = try await self.client.call("auth/me")
            }
        }
    }
    func background() {
        foreground = false
        if !isDemo { streamTask?.cancel(); streamTask = nil }
    }
    func foregrounded() {
        foreground = true
        if !isDemo, let active = activeRun, active["state"].string != "awaiting_approval" { resumeStream(active.id) }
    }
    var attachments: [JSONValue] = []
    var imagePreviews: [String: Data] = [:]
    var streamNotice: String?
    private(set) var speechDraftGeneration = UUID()
    let demoSpeech = DemoSpeechService()
    var speechContext: String { "\(client.sessionGeneration)|\(isDemo)|\(user?["user_id"].string ?? "")|\(speechDraftGeneration)" }
    @ObservationIgnored var streamTask: Task<Void, Never>?
    @ObservationIgnored private var demoData = DemoData()

    var displayName: String { user?["display_name"].string.nonempty ?? user?["username"].string ?? tr("你") }
    var timezone: String { user?["timezone"].string.nonempty ?? "Asia/Shanghai" }
    var model: JSONValue { models.first { $0.id == selectedModel } ?? .null }
    var activeRun: JSONValue? { runs.last { ["queued", "running", "awaiting_approval"].contains($0["state"].string) } }
    var canSend: Bool { draft.unicodeScalars.count <= 16000 && activeRun == nil && !selectedModel.isEmpty && (!draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty) && !busy }

    func restore() async {
        defer { isRestoring = false }
        if ProcessInfo.processInfo.arguments.contains("--demo") { await enterDemo(); return }
        do { user = try await client.call("auth/me"); await refresh() }
        catch { if error as? ClientError == .unauthenticated { client.clear() } }
    }
    func login(server: String, username: String, password: String) async {
        await perform {
            self.user = try await self.client.login(server: server, username: username, password: password)
            self.isDemo = false; await self.refresh()
        }
    }
    func register(server: String, username: String, password: String) async {
        await perform {
            self.user = try await self.client.register(server: server, username: username, password: password)
            self.isDemo = false; await self.refresh()
        }
    }
    func enterDemo() async {
        speechDraftGeneration = UUID()
        streamTask?.cancel(); unsent = [:]; draft = ""; attachments = []; imagePreviews = [:]; isDemo = true; demoData = DemoData(); currentConversation = nil; runs = []
        user = ["username": "demo", "display_name": "Alex", "timezone": "Asia/Shanghai", "admin": false]
        await refresh()
    }
    func signOut() async {
        speechDraftGeneration = UUID()
        let oldScope = accountScope
        await perform { if !self.isDemo { try await self.client.logout() } }
        clearPrivateState(); client.clear()
        try? await ProtectedDrafts.shared.clear(scope: oldScope)
    }
    func expireSession() {
        speechDraftGeneration = UUID(); clearPrivateState(); client.clear()
        error = tr("登录已过期，请重新登录。本机文章草稿将在同一账户登录后恢复。")
    }
    private func clearPrivateState() {
        streamTask?.cancel(); streamTask = nil; user = nil; isDemo = false; unsent = [:]
        documents = []; libraries = []; todos = []; lists = []; books = []; accounts = []; transactions = []
        runs = []; conversations = []; attachments = []; imagePreviews = [:]; currentConversation = nil
        draft = ""; models = []; externalTools = []; selectedExternal = []; streamNotice = nil
    }
    func perform(_ operation: () async throws -> Void) async {
        error = nil
        do { try await operation() }
        catch is CancellationError { }
        catch {
            if error as? ClientError == .unauthenticated { expireSession() }
            self.error = (error as? URLError) != nil ? tr("网络暂不可用。若刚才提交了操作，请刷新核对结果后重试。") : error.localizedDescription
        }
    }
    func query(_ name: String, _ payload: JSONValue = [:]) async throws -> JSONValue {
        if isDemo { return try demoData.query(name, payload) }
        return try await client.query(name, payload)
    }
    func command(_ name: String, _ payload: JSONValue) async throws -> JSONValue {
        if isDemo { return try demoData.command(name, payload) }
        return try await client.command(name, payload)
    }
    func refresh() async {
        await perform {
            self.libraries = try await self.query("kb_list_libraries")["items"].array
            self.documents = try await self.query("kb_list_documents", ["limit": 100])["items"].array
            self.lists = try await self.query("todo_list_lists")["items"].array
            self.todos = try await self.query("todo_list_items", ["limit": 100])["items"].array
            self.books = try await self.query("finance_list_books")["items"].array
            self.transactions = try await self.query("finance_list_transactions", ["limit": 100])["items"].array
            self.accounts = try await self.query("finance_list_accounts")["items"].array
            await self.loadModels()
        }
    }
    func loadModels() async {
        await perform {
            let catalog = self.isDemo ? self.demoData.connections : try await self.client.call("assistant/connections")["items"].array
            self.models = catalog.filter { $0["kind"].string == "model" && $0["enabled"].bool }
            self.externalTools = catalog.filter { $0["kind"].string == "mcp" && $0["enabled"].bool }
            self.selectedExternal.formIntersection(Set(self.externalTools.map(\.id)))
            if !self.models.contains(where: { $0.id == self.selectedModel }) { self.selectedModel = self.models.first?.id ?? "" }
            await self.loadHistory()
        }
    }
    func loadHistory() async {
        await perform {
            if self.isDemo { self.conversations = self.demoData.conversations }
            else {
                let result = try await self.client.call("assistant/conversations")
                self.conversations = result["items"].array
                let active = result["active_run"]
                if !active.id.isEmpty && self.runs.isEmpty {
                    self.currentConversation = active["conversation_id"].string
                    self.runs = [active]
                    if active["state"].string != "awaiting_approval" { self.resumeStream(active.id) }
                }
            }
        }
    }
    func openConversation(_ conversation: JSONValue) async {
        guard !busy else { return }; keepDraft()
        speechDraftGeneration = UUID()
        streamTask?.cancel(); currentConversation = conversation.id; runs = []; streamNotice = nil; restoreDraft()
        await perform {
            if self.isDemo { self.runs = self.demoData.history }
            else {
                let result = try await self.client.call("assistant/conversations/" + conversation.id)
                guard self.currentConversation == conversation.id else { return }
                self.runs = result["runs"].array.map { row in
                    var value = row; value["usage"] = .array(result["usage"].array.filter { $0["run_id"].string == row.id }); return value
                }
            }
            if let active = self.activeRun, active["state"].string != "awaiting_approval" { self.resumeStream(active.id) }
        }
    }
    func removeAttachment(_ id: String) async {
        guard !busy, UUID(uuidString: id) != nil, attachments.contains(where: { $0.id == id }) else { return }
        let context = speechContext
        busy = true
        defer { busy = false }
        await perform {
            if !self.isDemo {
                let result = try await self.client.call("assistant/images/" + id, method: "DELETE")
                guard result["removed"].bool else { throw ClientError.message(tr("未能确认图片已移除，请核对后重试。")) }
            }
            guard context == self.speechContext else { return }
            self.attachments.removeAll { $0.id == id }
            self.imagePreviews[id] = nil
        }
    }

    func newConversation() {
        guard !busy else { return }; keepDraft()
        speechDraftGeneration = UUID()
        streamTask?.cancel(); currentConversation = nil; runs = []; streamNotice = nil; restoreDraft()
    }
    func send() async {
        guard canSend else { return }
        speechDraftGeneration = UUID()
        busy = true; defer { busy = false }
        await perform {
            let draftKey = self.currentConversation ?? "new"
            if self.currentConversation == nil {
                let id = UUID().uuidString.lowercased()
                let conversation: JSONValue = ["id": .string(id), "title": .string(String(self.draft.prefix(60)).nonempty ?? tr("图片对话"))]
                if !self.isDemo { _ = try await self.client.call("assistant/conversations", method: "POST", payload: conversation) }
                self.currentConversation = id
            }
            let prompt = self.draft
            let run: JSONValue
            if self.isDemo {
                run = ["id": .string(UUID().uuidString), "prompt": .string(prompt), "state": "running", "blocks": [], "event_seq": 0,
                       "images": .array(self.attachments), "model": "Demo · Vision", "created_at": .string(Date.now.ISO8601Format())]
            } else {
                let input: JSONValue = ["conversation_id": .string(self.currentConversation!), "connection_id": .string(self.selectedModel),
                    "prompt": .string(prompt), "image_ids": .array(self.attachments.map { .string($0.id) }),
                    "reasoning": self.reasoning == "default" ? .null : .string(self.reasoning),
                    "modules": .array(self.modules.sorted().map(JSONValue.string)), "external_ids": .array(self.selectedExternal.sorted().map(JSONValue.string))]
                run = try await self.client.call("assistant/runs", method: "POST", payload: input, idempotent: true)
            }
            self.unsent[draftKey] = nil
            if let current = self.currentConversation { self.unsent[current] = nil }
            self.runs.append(run); self.draft = ""; self.attachments = []; self.streamNotice = nil
            if self.isDemo { self.demoStream(run.id, prompt: prompt) } else { self.resumeStream(run.id) }
            await self.loadHistory()
        }
    }
    func resumeStream(_ id: String) {
        streamTask?.cancel(); streamNotice = nil
        let generation = client.sessionGeneration, conversation = currentConversation
        streamTask = Task { [weak self] in
            guard let self else { return }
            for attempt in 0..<5 {
                do {
                    if attempt > 0 {
                        self.streamNotice = tr("连接中断，正在恢复已有对话…")
                        try await Task.sleep(for: .seconds(min(8, 1 << (attempt - 1))))
                    }
                    try Task.checkCancellation()
                    guard self.foreground, generation == self.client.sessionGeneration, conversation == self.currentConversation else { return }
                    let snapshot = try await self.client.call("assistant/runs/" + id)
                    guard conversation == self.currentConversation else { return }
                    self.replaceRun(snapshot)
                    guard ["queued", "running"].contains(snapshot["state"].string) else { self.streamNotice = nil; return }
                    self.streamNotice = nil
                    try await self.client.stream(run: id, after: snapshot["event_seq"].int) { event in
                        if generation == self.client.sessionGeneration && conversation == self.currentConversation { self.applyEvent(event, runID: id) }
                    }
                    if self.runs.first(where: { $0.id == id }).map({ !["queued", "running"].contains($0["state"].string) }) == true { return }
                } catch is CancellationError { return }
                catch {
                    if error as? ClientError == .unauthenticated {
                        self.clearPrivateState(); self.client.clear(); self.error = error.localizedDescription; return
                    }
                }
            }
            if generation == self.client.sessionGeneration && conversation == self.currentConversation {
                self.streamNotice = tr("暂未恢复连接。可继续接收，已提交的消息不会重发。")
            }
        }
    }
    func applyEvent(_ event: JSONValue, runID: String) {
        guard let index = runs.firstIndex(where: { $0.id == runID }) else { return }
        var run = runs[index]; let seq = event["seq"].int
        guard seq > run["event_seq"].int else { return }
        guard seq == run["event_seq"].int + 1 else {
            streamTask?.cancel(); streamNotice = tr("接收进度有变化，请继续接收以核对快照。"); return
        }
        let payload = event["payload"]; var blocks = run["blocks"].array
        switch event["kind"].string {
        case "delta":
            if let i = blocks.firstIndex(where: { $0["key"] == payload["key"] }) {
                blocks[i]["text"] = .string(blocks[i]["text"].string + payload["delta"].string)
            } else { blocks.append(["key": payload["key"], "kind": payload["type"], "text": payload["delta"]]) }
        case "tool":
            var block = payload; block["kind"] = "tool"; block["key"] = payload["preview"]["stream_key"].string.isEmpty ? payload["id"] : payload["preview"]["stream_key"]
            if let i = blocks.firstIndex(where: { $0["key"] == block["key"] }) { blocks[i] = block } else { blocks.append(block) }
        case "status": run["state"] = payload["state"]; run["error"] = payload["error"]
        case "usage":
            var usage = run["usage"].array; usage.removeAll { $0.id == payload.id }; usage.append(payload); run["usage"] = .array(usage)
        case "notice": run["notice"] = payload["message"]
        case "tool_progress":
            if let i = blocks.firstIndex(where: { $0.id == payload.id }) { blocks[i]["progress"] = payload }
        case "sources":
            var items = run["sources"].array
            for source in payload["items"].array {
                if let i = items.firstIndex(where: { $0.id == source.id }) { items[i] = source } else { items.append(source) }
            }
            run["sources"] = .array(items)
        case "artifact":
            var items = run["artifacts"].array
            if let i = items.firstIndex(where: { $0.id == payload.id }) { items[i] = payload } else { items.append(payload) }
            run["artifacts"] = .array(items)
        case "context": run["context_info"] = payload
        case "memory": run["memory_candidate"] = payload
        default: break
        }
        run["blocks"] = .array(blocks); run["event_seq"] = .number(Double(seq)); runs[index] = run
    }
    func replaceRun(_ value: JSONValue) {
        if let i = runs.firstIndex(where: { $0.id == value.id }) {
            var snapshot = value
            if snapshot["usage"] == .null { snapshot["usage"] = runs[i]["usage"] }
            runs[i] = snapshot
        }
    }
    func approve(_ tool: JSONValue, allow: Bool, runID: String) async {
        guard !busy else { return }; busy = true; defer { busy = false }
        await perform {
            if self.isDemo {
                if let i = self.runs.firstIndex(where: { $0.id == runID }) {
                    self.runs[i]["state"] = "completed"
                    self.runs[i]["blocks"] = [["key": "final", "kind": "text", "text": .string(allow ? tr("已按你的审批完成演示操作。真实资料未受影响。") : tr("已拒绝本次操作，资料保持原样。"))]]
                }
            } else {
                let run = try await self.client.call("assistant/approvals/" + tool.id, method: "POST", payload: ["allow": .bool(allow), "fingerprint": tool["fingerprint"]])
                self.replaceRun(run); self.resumeStream(runID)
            }
        }
    }
    func stop() async {
        guard let run = activeRun else { return }
        await perform {
            if self.isDemo { self.streamTask?.cancel(); var changed = run; changed["state"] = "canceled"; self.replaceRun(changed) }
            else { let changed = try await self.client.call("assistant/runs/" + run.id + "/stop", method: "POST"); self.replaceRun(changed); self.streamTask?.cancel() }
        }
    }
    func demoStream(_ id: String, prompt: String) {
        streamTask = Task { [weak self] in
            guard let self else { return }
            guard let index = self.runs.firstIndex(where: { $0.id == id }) else { return }
            self.runs[index]["blocks"] = [["key": "thinking", "kind": "reasoning", "text": .string(tr("正在查找相关资料，整理内容之间的关联。"))]]
            try? await Task.sleep(for: .milliseconds(650))
            guard !Task.isCancelled else { return }
            if prompt.contains("删除") || prompt.contains("移入") || prompt.localizedCaseInsensitiveContains("delete") {
                self.runs[index]["state"] = "awaiting_approval"
                self.runs[index]["blocks"] = [["id": "demo-approval", "key": "approval", "kind": "tool", "name": "kb_trash_document", "state": "pending",
                    "arguments": ["title": .string(tr("设计系统笔记"))], "preview": [
                        "label": .string(tr("移入回收站")), "targets": [["title": .string(tr("设计系统笔记"))]],
                        "risk": .string(tr("演示文章将从资料列表移除，可在回收站恢复。"))
                    ], "fingerprint": .string(String(repeating: "a", count: 64))]]
                return
            }
            let reply = DemoData.reply
            var tool: JSONValue = ["id": "demo-search", "key": "0:tool:0", "kind": "tool", "name": "kb_search",
                "state": "executing", "preview": ["label": .string(tr("搜索知识库")), "summary": .string(tr("查找设计相关笔记"))],
                "progress": ["message": .string(tr("正在阅读资料")), "progress": 1, "total": 3]]
            self.runs[index]["blocks"] = [["key": "0:thinking", "kind": "reasoning", "text": .string(tr("正在查找演示资料。"))], tool]
            try? await Task.sleep(for: .milliseconds(850))
            guard !Task.isCancelled, self.runs.indices.contains(index), self.runs[index].id == id else { return }
            tool["state"] = "completed"
            tool["result"] = ["items": [[:], [:], [:]]]
            self.runs[index]["blocks"] = [["key": "0:thinking", "kind": "reasoning", "text": .string(tr("已阅读 3 份演示资料，以下内容按主题整理。"))], tool, ["key": "1:text", "kind": "text", "text": ""]]
            for part in reply.map(String.init) {
                guard !Task.isCancelled, self.runs.indices.contains(index) else { return }
                var blocks = self.runs[index]["blocks"].array; blocks[2]["text"] = .string(blocks[2]["text"].string + part)
                self.runs[index]["blocks"] = .array(blocks)
                try? await Task.sleep(for: .milliseconds(9))
            }
            guard !Task.isCancelled, self.runs.indices.contains(index), self.runs[index].id == id else { return }
            self.runs[index]["state"] = "completed"
            self.runs[index]["usage"] = [["id": "demo-usage", "total_tokens": 1834, "input_tokens": 1240, "output_tokens": 594, "cache_read_tokens": 640, "complete": true]]
        }
    }
}

extension String { var nonempty: String? { isEmpty ? nil : self } }
