import SwiftUI

/// Each sheet owns its own error and in-flight state. The underlying page
/// can remain open while an assistant run or a template preview is in progress.
@MainActor @Observable
final class PageOperation {
    private(set) var busy = false
    var message = ""
    func perform(_ workspace: Workspace, _ job: () async throws -> Void) async {
        guard !busy, !workspace.isDemo, !Task.isCancelled else { return }
        let scope = workspace.accountScope
        busy = true
        message = ""
        defer { busy = false }
        do { try await job() }
        catch is CancellationError { }
        catch {
            guard workspace.accountScope == scope, !Task.isCancelled else { return }
            if error as? ClientError == .unauthenticated { workspace.expireSession() }
            message = error is URLError ? tr("网络暂不可用。若刚才提交了操作，请刷新核对结果后重试。") : error.localizedDescription
        }
    }
}

struct PageProgress: View {
    let operation: PageOperation
    var body: some View {
        if operation.busy { ProgressView().frame(maxWidth: .infinity) }
        if !operation.message.isEmpty {
            Label(operation.message, systemImage: "exclamationmark.triangle")
                .font(.callout).foregroundStyle(KC.warning).fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct PageDestination: View {
    @Environment(Workspace.self) private var workspace
    let reference: PageReference
    @State private var operation = PageOperation()
    @State private var document: JSONValue?
    var body: some View {
        Group {
            if let document {
                DocumentView(document: document, initialBlock: reference.block)
            } else {
                VStack(spacing: 18) {
                    PageProgress(operation: operation)
                    if !operation.busy { Button(tr("重试")) { Task { await load() } } }
                }.padding()
            }
        }.task(id: reference) { await load() }
    }
    private func load() async {
        document = nil
        await operation.perform(workspace) {
            let info = try await workspace.query("kb_document_navigation", ["document_id": .string(reference.document)])
            guard info["document"].id == reference.document else { throw ClientError.message(tr("链接已失效或无权访问")) }
            document = info["document"]
        }
    }
}

struct PageExcerpt: View {
    @Environment(Workspace.self) private var workspace
    let doc: JSONValue
    let block: String
    @State private var row: JSONValue?
    @State private var operation = PageOperation()
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let row {
                Label(tr("已定位到第 {0} 段 · 当前版本", row["position"].int + 1), systemImage: "text.viewfinder")
                    .font(.caption.weight(.medium)).foregroundStyle(Color.accentColor)
                if row["merged_from"] != .null { Text(tr("原段落已合并，显示合并后的内容。")).font(.caption) }
                Text(row["text"].string.nonempty ?? row["kind"].string).textSelection(.enabled)
            }
            PageProgress(operation: operation)
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding()
        .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 14))
        .task(id: block + doc["content_hash"].string) {
            row = nil
            await operation.perform(workspace) {
                var input = DocumentBlocks.baseline(doc)
                input["block_id"] = .string(block)
                row = try await workspace.query("kb_read_blocks", input)["items"].array.first
            }
        }
    }
}

struct PageRelations: View {
    let document: String
    @State private var refresh = 0
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Divider().padding(.vertical, 6)
            HStack {
                Text(tr("双向链接")).font(.headline)
                Spacer()
                Button(tr("刷新双向链接"), systemImage: "arrow.clockwise") { refresh += 1 }
                    .labelStyle(.iconOnly).frame(minHeight: 44)
            }
            ForEach(["outgoing", "incoming"], id: \.self) { direction in
                PageRelationRows(document: document, direction: direction).id(direction + String(refresh))
            }
        }
    }
}

private struct PageRelationRows: View {
    @Environment(Workspace.self) private var workspace
    let document: String
    let direction: String
    @State private var operation = PageOperation()
    @State private var rows: [JSONValue] = []
    @State private var more: Int?
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(direction == "incoming" ? tr("链接到这里") : tr("本页引用")).font(.subheadline.weight(.medium))
            PageProgress(operation: operation)
            if rows.isEmpty && !operation.busy && operation.message.isEmpty { Text("—").foregroundStyle(.secondary) }
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                if let ref = PageReference(document: row["document_id"].string, block: row["block_id"].string.nonempty),
                   row["status"].string != "unavailable" {
                    NavigationLink {
                        PageDestination(reference: ref)
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Label(row["title"].string, systemImage: row["embedded"].bool ? "text.quote" : "link")
                            if row["merged_from"] != .null { Text(tr("原段落已合并，显示合并后的内容。")).font(.caption) }
                            if let excerpt = row["excerpt"].string.nonempty {
                                Text(excerpt).font(.subheadline).foregroundStyle(.secondary).lineLimit(row["embedded"].bool ? nil : 3)
                            }
                            if row["status"].string == "missing_block" { Text(tr("原段落已移除")).foregroundStyle(KC.warning) }
                            if row["status"].string == "offline" { Text(tr("原件暂不可用")).foregroundStyle(KC.warning) }
                        }.frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    }.multilineTextAlignment(.leading)
                } else { Text(tr("链接已失效或无权访问")).foregroundStyle(.secondary) }
            }
            if let more { Button(tr("加载更多")) { Task { await load(more) } }.disabled(operation.busy) }
        }.task(id: document) { await load(0) }
    }

    private func load(_ offset: Int) async {
        await operation.perform(workspace) {
            let response = try await workspace.query("kb_document_links", ["document_id": .string(document),
                "direction": .string(direction), "offset": .number(Double(offset)), "limit": 12])
            if offset == 0 { rows = [] }
            rows += response["items"].array
            more = response["next_offset"] == .null ? nil : response["next_offset"].int
        }
    }
}

struct PageLinkPicker: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    let library: String
    let pick: (PageLinkInsertion) -> Void
    @State private var operation = PageOperation()
    @State private var all = false
    @State private var embed = false
    @State private var page: JSONValue?
    @State private var term = ""
    @State private var submitted = ""
    @State private var rows: [JSONValue] = []
    @State private var total = 0
    var body: some View {
        NavigationStack {
            List {
                Section {
                    TextField(page == nil ? tr("按标题查找页面") : tr("查找段落"), text: $term)
                        .submitLabel(.search).onSubmit { Task { await load() } }
                    if page == nil {
                        Toggle(tr("跨空间查找"), isOn: $all).onChange(of: all) { Task { await load() } }
                    } else {
                        Toggle(tr("在阅读页同步显示原段落"), isOn: $embed)
                        Text(tr("阅读时按当前权限获取，不复制原文。")).font(.caption).foregroundStyle(.secondary)
                    }
                    Button(tr("查找"), systemImage: "magnifyingglass") { Task { await load() } }
                }.disabled(operation.busy)
                PageProgress(operation: operation)
                if rows.isEmpty && !operation.busy { Text(tr("没有匹配内容")).foregroundStyle(.secondary) }
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    if let page {
                        Button { select(page, block: row) } label: {
                            Text("\(row["position"].int + 1)  \(row["text"].string.nonempty ?? row["kind"].string)")
                                .lineLimit(4).multilineTextAlignment(.leading)
                        }
                    } else {
                        HStack {
                            Button(row["title"].string) { select(row) }.frame(maxWidth: .infinity, alignment: .leading)
                            if ["md","txt","htm","html"].contains((row["source_path"].string as NSString).pathExtension.lowercased()) {
                                Button(tr("选段落")) { choose(row) }.font(.subheadline)
                            }
                        }.buttonStyle(.borderless).disabled(operation.busy)
                    }
                }
                if total > rows.count { Button(tr("加载更多")) { Task { await load(more: true) } }.disabled(operation.busy) }
            }
            .navigationTitle(page?["title"].string ?? tr("插入站内链接")).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if page != nil {
                    ToolbarItem(placement: .topBarLeading) { Button(tr("返回文档")) { choose(nil) }.disabled(operation.busy) }
                }
                ToolbarItem(placement: .cancellationAction) { Button(tr("取消")) { dismiss() } }
            }.task { await load() }
        }
    }
    private func select(_ page: JSONValue, block: JSONValue? = nil) {
        guard let ref = PageReference(document: page.id, block: block?["block_id"].string, embedded: block != nil && embed) else { return }
        let title = page["title"].string
        let label = block.map { embed ? tr("引用段落") : tr("{0} · 段落 {1}", title, $0["position"].int + 1) } ?? title
        pick(PageLinkInsertion(reference: ref, label: label))
        dismiss()
    }
    private func choose(_ row: JSONValue?) {
        page = row
        term = ""
        embed = false
        Task { await load() }
    }
    private func load(more: Bool = false) async {
        await operation.perform(workspace) {
            if !more { rows = []; total = 0; submitted = term }
            var request = page.map(DocumentBlocks.baseline) ?? ["library_id": all ? .null : .text(library.nonempty)]
            request["query"] = .string(submitted)
            request["offset"] = .number(Double(rows.count))
            request["limit"] = 30
            let response = try await workspace.query(page == nil ? "kb_list_documents" : "kb_read_blocks", request)
            total = response["total"].int
            rows += response["items"].array
        }
    }
}
