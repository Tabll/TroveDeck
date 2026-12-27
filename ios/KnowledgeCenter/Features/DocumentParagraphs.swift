import SwiftUI

enum PageTool: Identifiable {
    case paragraphs(JSONValue, String?)
    case templates(String, JSONValue?)
    case inbox
    case review(String)
    var id: String {
        switch self {
        case let .paragraphs(doc, block): "blocks" + doc.id + (block ?? "")
        case let .templates(library, source): "templates" + library + (source?.id ?? "")
        case .inbox: "inbox"
        case let .review(id): "review" + id
        }
    }
}

struct PageToolSheet: View {
    @Environment(\.dismiss) private var dismiss
    let tool: PageTool
    var body: some View {
        NavigationStack {
            Group {
                switch tool {
                case let .paragraphs(doc, block): DocumentParagraphs(doc: doc, focus: block)
                case let .templates(library, source): SpaceTemplates(initialLibrary: library, source: source)
                case .inbox: ParagraphInbox()
                case let .review(id): ParagraphReview(artifactID: id)
                }
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(tr("关闭")) { dismiss() } } }
        }
    }
}

private struct DocumentParagraphs: View {
    @Environment(Workspace.self) private var workspace
    let doc: JSONValue
    @State var focus: String?
    @State private var operation = PageOperation()
    @State private var query = ""
    @State private var submitted = ""
    @State private var items: [JSONValue] = []
    @State private var selected: [JSONValue] = []
    @State private var next: Int?
    @State private var copied = ""
    private var canAsk: Bool { doc["search_enabled"].bool }
    var body: some View {
        List {
            Section {
                NavigationLink { ParagraphInbox(document: doc.id) } label: {
                    Label(tr("修改建议"), systemImage: "tray.full")
                }
                Text(canAsk ? tr("可选 1 至 20 段提问或润色。段落链接会跟随已发布的修改。") : tr("仅阅读文档可以复制段落链接，不能交给 AI。"))
                    .font(.footnote).foregroundStyle(.secondary)
                if focus != nil { Button(tr("显示全部段落")) { find() } }
                if !copied.isEmpty { Label(tr("段落链接已复制。"), systemImage: "checkmark").font(.caption) }
            }
            PageProgress(operation: operation)
            if items.isEmpty && !operation.busy && operation.message.isEmpty { Text(tr("没有匹配内容")) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                blockRow(item)
            }
            if let next { Button(tr("加载更多")) { Task { await load(next) } }.disabled(operation.busy) }
        }
        .navigationTitle(tr("文档段落"))
        .searchable(text: $query, prompt: tr("查找段落"))
        .onSubmit(of: .search) { find() }
        .onChange(of: query) { if query.isEmpty && !submitted.isEmpty { find() } }
        .safeAreaInset(edge: .bottom) {
            if !selected.isEmpty {
                HStack {
                    Button(tr("清空选择")) { selected.removeAll() }
                    Spacer()
                    NavigationLink { ParagraphAssistant(doc: doc, selected: selected) } label: {
                        Label(tr("交给助手 · {0} 段", selected.count), systemImage: "sparkles")
                    }.buttonStyle(.borderedProminent)
                }.padding().background(.bar)
            }
        }
        .task { if items.isEmpty { await load(0) } }
    }
    @ViewBuilder private func blockRow(_ item: JSONValue) -> some View {
        let id = item["block_id"].string
        let chosen = selected.contains { $0["block_id"].string == id }
        HStack(alignment: .top, spacing: 10) {
            if canAsk && !item["text"].string.isEmpty {
                Button(tr("选择第 {0} 段", item["position"].int + 1), systemImage: chosen ? "checkmark.circle.fill" : "circle") {
                    if chosen { selected.removeAll { $0["block_id"].string == id } }
                    else { selected.append(item) }
                }.labelStyle(.iconOnly).font(.title3).frame(minHeight: 44)
                    .accessibilityAddTraits(chosen ? .isSelected : []).disabled(!chosen && selected.count >= 20)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("\(item["position"].int + 1)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                Text(item["text"].string.nonempty ?? item["kind"].string).textSelection(.enabled)
            }.frame(maxWidth: .infinity, alignment: .leading)
            Button(tr("复制第 {0} 段链接", item["position"].int + 1), systemImage: copied == id ? "checkmark" : "link") {
                if let ref = PageReference(document: doc.id, block: id),
                   let url = URL(string: ref.path, relativeTo: workspace.client.baseURL) {
                    UIPasteboard.general.string = url.absoluteString
                    copied = id
                }
            }.labelStyle(.iconOnly).frame(minHeight: 44)
        }.buttonStyle(.borderless)
    }
    private func find() {
        guard !operation.busy else { return }
        focus = nil
        Task { await load(0) }
    }
    private func load(_ offset: Int) async {
        await operation.perform(workspace) {
            if offset == 0 { items = []; next = nil; submitted = query }
            var data = DocumentBlocks.baseline(doc)
            data["query"] = .string(submitted)
            data["block_id"] = .text(focus)
            data["offset"] = .number(Double(offset))
            let result = try await workspace.query("kb_read_blocks", data)
            items += result["items"].array
            next = result["next_offset"] == .null ? nil : result["next_offset"].int
        }
    }
}

private struct ParagraphAssistant: View {
    @Environment(Workspace.self) private var workspace
    let doc: JSONValue
    let selected: [JSONValue]
    @State private var operation = PageOperation()
    @State private var model = ""
    @State private var ask = false
    @State private var instruction = ""
    @State private var run: JSONValue = .null
    @State private var inspect = false
    @State private var polling = true
    private var canEdit: Bool { selected.allSatisfy { $0["editable"].bool } }
    private var active: Bool { ["queued","running","awaiting_approval"].contains(run["state"].string) }
    var body: some View {
        Form {
            Section {
                ForEach(Array(selected.enumerated()), id: \.offset) { _, row in
                    Text(row["text"].string).font(.subheadline).lineLimit(4).foregroundStyle(.secondary)
                }
            }
            PageProgress(operation: operation)
            if run == .null {
                Section {
                    if canEdit {
                        Picker(tr("段落助手"), selection: $ask) {
                            Text(tr("逐段修改")).tag(false)
                            Text(tr("只问选段")).tag(true)
                        }.pickerStyle(.segmented)
                    } else {
                        Text(tr("链接、表格、代码和长段落可用于问答。修改时请只选择普通文字段落。")).font(.footnote)
                    }
                    if workspace.models.isEmpty { Text(tr("管理员尚未启用模型。配置完成后即可在这里使用。")) }
                    else {
                        Picker(tr("模型"), selection: $model) {
                            ForEach(workspace.models) { item in Text(item["name"].string).tag(item.id) }
                        }
                        TextField(ask ? tr("你的问题") : tr("修改要求"), text: $instruction, axis: .vertical).lineLimit(3...10)
                        Text(tr("发送后将在新对话中向所选模型提供这些段落。草稿、长期记忆和外部工具均不参与。"))
                            .font(.caption).foregroundStyle(.secondary)
                        Button(ask ? tr("发送问题") : tr("生成修改建议"), systemImage: "sparkles") { start() }
                            .disabled(model.isEmpty || instruction.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }.disabled(operation.busy)
            } else {
                Section {
                    if active {
                        Text(tr("助手正在处理，可在对话中继续查看。")).font(.callout)
                        if !polling { Button(tr("重试")) { polling = true } }
                        Button(tr("停止"), role: .destructive) { stop() }.disabled(operation.busy)
                    }
                    if let warning = run["error"].string.nonempty { Text(warning).foregroundStyle(KC.warning) }
                    AssistantTurn(run: run, inspect: { inspect = true }, onRead: {})
                    ForEach(run["artifacts"].array.filter { $0["kind"].string == "paragraphs" }) { artifact in
                        NavigationLink { ParagraphReview(artifactID: artifact.id) } label: {
                            Label(tr("修改建议"), systemImage: "text.badge.checkmark")
                        }
                    }
                }
            }
        }
        .navigationTitle(tr("段落助手"))
        .onAppear {
            if model.isEmpty { model = workspace.selectedModel; ask = !canEdit }
        }
        .task(id: "\(run.id)|\(polling)|\(workspace.foreground)") { await poll() }
        .sheet(isPresented: $inspect) { TurnInspector(run: run) }
    }
    private func start() {
        Task { await operation.perform(workspace) {
            let input = try DocumentBlocks.request(doc, blocks: selected, model: model, instruction: instruction, ask: ask || !canEdit)
            run = try await workspace.client.call("assistant/paragraph-runs", method: "POST", payload: input, idempotent: true)
        } }
    }
    private func stop() {
        Task { await operation.perform(workspace) {
            _ = try await workspace.client.call("assistant/runs/\(run.id)/stop", method: "POST", payload: [:], idempotent: true)
            polling = true
        } }
    }
    private func poll() async {
        guard !workspace.isDemo, polling, workspace.foreground, !run.id.isEmpty else { return }
        let id = run.id, scope = workspace.accountScope
        do {
            while active && !Task.isCancelled && scope == workspace.accountScope {
                try await Task.sleep(for: .seconds(1.2))
                let row = try await workspace.client.call("assistant/runs/" + id)
                guard !Task.isCancelled, id == row.id, scope == workspace.accountScope else { return }
                run = row
            }
            if !Task.isCancelled && scope == workspace.accountScope { await workspace.loadHistory() }
        } catch {
            guard !Task.isCancelled, scope == workspace.accountScope else { return }
            if error as? ClientError == .unauthenticated { workspace.expireSession() }
            operation.message = error.localizedDescription
            polling = false
        }
    }
}

private struct ParagraphInbox: View {
    @Environment(Workspace.self) private var workspace
    var document: String? = nil
    @State private var operation = PageOperation()
    @State private var items: [JSONValue] = []
    @State private var more = false
    var body: some View {
        List {
            PageProgress(operation: operation)
            if items.isEmpty && !operation.busy && operation.message.isEmpty {
                Text(tr("暂无待审阅的段落修改。")).foregroundStyle(.secondary)
            }
            ForEach(items) { row in
                NavigationLink { ParagraphReview(artifactID: row.id) } label: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(row["title"].string).font(.headline)
                        Text((row["origin"].string == "mcp" ? "MCP" : tr("内置助手")) + " · " + tr("{0} 处修改", row["count"].int))
                            .font(.callout)
                        Text(Display.timestamp(row["created_at"].string, timezone: workspace.timezone)).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            if more { Button(tr("加载更多")) { Task { await load(append: true) } }.disabled(operation.busy) }
        }.navigationTitle(tr("修改建议")).task { await load() }.refreshable { await load() }
    }
    private func load(append: Bool = false) async {
        await operation.perform(workspace) {
            let result = try await workspace.query("kb_paragraph_inbox", [
                "document_id": .text(document), "limit": 20, "offset": .number(append ? Double(items.count) : 0)])
            items = (append ? items : []) + result["items"].array
            more = result["has_more"].bool
        }
    }
}

private struct ParagraphReview: View {
    @Environment(Workspace.self) private var workspace
    let artifactID: String
    @State private var operation = PageOperation()
    @State private var artifact: JSONValue?
    @State private var selected = Set<Int>()
    @State private var rejecting = false
    @State private var draft: JSONValue?
    @State private var draftID = ""
    @State private var handled = false
    var body: some View {
        List {
            PageProgress(operation: operation)
            if handled || (artifact != nil && artifact?["state"].string != "proposed") {
                Text(tr("此提案已处理，请刷新。")).foregroundStyle(.secondary)
                if !draftID.isEmpty {
                    Button(tr("打开草稿")) { Task { await operation.perform(workspace) {
                        draft = try await workspace.openPrivateDraft(draftID)
                    } } }.disabled(operation.busy)
                }
            } else if let artifact {
                review(artifact)
            } else if !operation.busy { Button(tr("重试")) { Task { await load() } } }
        }
        .navigationTitle(artifact?["title"].string ?? tr("修改建议"))
        .task { await load() }
        .sheet(item: $draft) { ArticleEditor(restored: $0) }
        .confirmationDialog(tr("确认拒绝整份提案"), isPresented: $rejecting, titleVisibility: .visible) {
            Button(tr("拒绝提案"), role: .destructive) { decide(reject: true) }
            Button(tr("取消"), role: .cancel) { }
        }
    }
    @ViewBuilder private func review(_ artifact: JSONValue) -> some View {
        let payload = artifact["payload"]
        let expiry = try? Date(artifact["expires_at"].string, strategy: .iso8601.time(includingFractionalSeconds: true))
        let blocked = !artifact["conflict"].string.isEmpty || artifact["source_unavailable"].bool || (expiry ?? .distantFuture) <= .now
        Section {
            Text(payload["origin"].string == "mcp" ? tr("来自获准的 MCP 客户端") : tr("来自内置助手")).font(.subheadline.weight(.medium))
            Text(tr("只将勾选的修改另存为私人草稿，其他段落保持原样。")).font(.footnote).foregroundStyle(.secondary)
            if blocked { Text(artifact["conflict"].string.nonempty ?? tr("提案已过期或来源不可用，请重新生成。")).foregroundStyle(KC.warning) }
        }
        ForEach(Array(payload["changes"].array.enumerated()), id: \.offset) { index, change in
            Section {
                Toggle(tr("采纳第 {0} 段修改", change["position"].int + 1), isOn: Binding(
                    get: { selected.contains(index) },
                    set: { if $0 { selected.insert(index) } else { selected.remove(index) } }
                )).disabled(blocked || operation.busy)
                VStack(alignment: .leading, spacing: 7) {
                    Text(tr("原文")).font(.caption).foregroundStyle(.secondary)
                    Text(change["before"].string)
                    Divider()
                    Text(tr("建议")).font(.caption).foregroundStyle(Color.accentColor)
                    Text(change["replacement"].string)
                    if let reason = change["reason"].string.nonempty { Text(reason).font(.footnote).foregroundStyle(.secondary) }
                }.textSelection(.enabled)
            }
        }
        Section {
            Button(tr("采纳 {0} 项并另存草稿", selected.count), systemImage: "doc.badge.plus") { decide(reject: false) }
                .disabled(selected.isEmpty || blocked)
            Button(tr("拒绝提案"), role: .destructive) { rejecting = true }
        }.disabled(operation.busy)
    }
    private func load() async {
        guard !handled else { return }
        await operation.perform(workspace) {
            let current = try await workspace.client.call("assistant/artifacts/" + artifactID)
            guard current.id == artifactID, current["kind"].string == "paragraphs" else { throw ClientError.message(tr("此提案已处理，请刷新。")) }
            selected.removeAll()
            artifact = current
        }
    }
    private func decide(reject: Bool) {
        guard let artifact else { return }
        Task { await operation.perform(workspace) {
            let data = try DocumentBlocks.decision(artifact, selected: selected, reject: reject)
            let response = try await workspace.client.call("assistant/artifacts/" + artifactID + "/decision",
                                                          method: "POST", payload: data, idempotent: true)
            handled = true
            if let id = response["receipt"]["draft_id"].string.nonempty {
                draftID = id
                draft = try await workspace.openPrivateDraft(id)
            }
        } }
    }
}
