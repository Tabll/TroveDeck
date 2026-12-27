import SwiftUI

struct SpaceTemplates: View {
    @Environment(Workspace.self) private var workspace
    let initialLibrary: String
    let source: JSONValue?
    @State private var library = ""
    @State private var operation = PageOperation()
    @State private var rows: [JSONValue] = []
    @State private var more = false
    @State private var archived = false
    @State private var name = ""
    @State private var previous = ""
    @State private var receipt = ""
    @State private var saving = true
    private var target: JSONValue? { rows.first { $0.id == previous } }

    var body: some View {
        Form {
            PageProgress(operation: operation)
            if !receipt.isEmpty { Label(receipt, systemImage: "checkmark.circle") }
            if saving, let source { saveFields(source) }
            else {
                Section {
                    Picker(tr("资料库"), selection: $library) {
                        ForEach(workspace.libraries) { row in Text(row["name"].string).tag(row.id) }
                    }
                    Picker(tr("空间模板"), selection: $archived) {
                        Text(tr("可用模板")).tag(false)
                        Text(tr("已归档")).tag(true)
                    }.pickerStyle(.segmented)
                }.disabled(operation.busy)
                if rows.isEmpty && !operation.busy && operation.message.isEmpty {
                    Text(archived ? tr("暂无归档模板。") : tr("打开一篇已发布的文章，选择“保存为模板”，即可在这里复用。"))
                        .foregroundStyle(.secondary)
                }
                ForEach(rows) { row in
                    Section {
                        templateSummary(row)
                        if !archived {
                            NavigationLink { FillTemplate(row: row) } label: {
                                Label(tr("使用模板"), systemImage: "doc.badge.plus")
                            }
                        }
                        NavigationLink(tr("页面汇总")) { TemplateReport(row: row, history: false) }
                        NavigationLink(tr("版本")) { TemplateReport(row: row, history: true) }
                        Button(archived ? tr("恢复") : tr("归档"), systemImage: archived ? "arrow.uturn.left" : "archivebox") {
                            toggleArchive(row)
                        }.disabled(operation.busy)
                    }
                }
            }
            if more { Button(tr("加载更多")) { Task { await load(append: true) } }.disabled(operation.busy) }
        }
        .navigationTitle(saving && source != nil ? tr("保存为模板") : tr("空间模板"))
        .onAppear {
            if library.isEmpty {
                library = source?["library_id"].string.nonempty ?? workspace.libraries.first(where: { $0.id == initialLibrary })?.id ?? workspace.libraries.first?.id ?? ""
                name = String((source?["title"].string ?? "").prefix(100))
            }
        }
        .task(id: library + String(archived)) { await load() }
        .refreshable { await load() }
    }

    private func saveFields(_ doc: JSONValue) -> some View {
        Section {
            Text(tr("保存当前已发布正文和图片的独立副本。可在正文中使用双花括号标记必填变量，例如 {{负责人}}。"))
                .font(.footnote).foregroundStyle(.secondary)
            Picker(tr("保存方式"), selection: $previous) {
                Text(tr("新建模板")).tag("")
                ForEach(rows) { row in Text("\(row["name"].string) · v\(row["version"].int)").tag(row.id) }
            }.onChange(of: previous) {
                name = String((target?["name"].string ?? doc["title"].string).prefix(100))
            }
            TextField(tr("模板名称"), text: $name)
            if target != nil { Text(tr("会增加一个版本。已有页面和草稿不会变更。")).font(.caption) }
            Button(target == nil ? tr("保存为模板") : tr("保存新版本")) {
                Task { await operation.perform(workspace) {
                    var input = DocumentBlocks.baseline(doc)
                    input["name"] = .string(name.trimmingCharacters(in: .whitespacesAndNewlines))
                    if !previous.isEmpty {
                        guard let target else { throw ClientError.message(tr("请重新选择模板。")) }
                        input["template_id"] = .string(target.id)
                        input["template_version"] = target["version"]
                    }
                    let created = try await workspace.command("kb_save_template", input)
                    receipt = tr("已保存模板 {0} · v{1}", created["name"].string, created["version"].int)
                    saving = false
                    try await list(false)
                } }
            }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name.unicodeScalars.count > 100)
        }.disabled(operation.busy)
    }

    private func toggleArchive(_ row: JSONValue) {
        Task { await operation.perform(workspace) {
            var data = DocumentBlocks.template(row)
            data["archived"] = .bool(!row["archived"].bool)
            data["expected_archived"] = row["archived"]
            _ = try await workspace.command("kb_archive_template", data)
            receipt = ""
            try await list(false)
        } }
    }
    private func load(append: Bool = false) async {
        guard !library.isEmpty else { return }
        await operation.perform(workspace) { try await list(append) }
    }
    private func list(_ append: Bool) async throws {
        if !append { rows = []; more = false }
        let result = try await workspace.query("kb_list_templates", ["library_id": .string(library),
            "archived": .bool(archived), "limit": 30, "offset": .number(Double(rows.count))])
        rows += result["items"].array
        more = result["has_more"].bool
    }
}

private func templateSummary(_ row: JSONValue) -> some View {
    let names = row["variables"].array.map(\.string).joined(separator: " / ")
    return VStack(alignment: .leading, spacing: 5) {
        Text(row["name"].string).font(.headline)
        Text("v\(row["version"].int) · \(names.nonempty ?? tr("无变量"))").font(.subheadline).foregroundStyle(.secondary)
    }
}

private struct FillTemplate: View {
    @Environment(Workspace.self) private var workspace
    let row: JSONValue
    @State private var operation = PageOperation()
    @State private var title = ""
    @State private var values: [String: String] = [:]
    @State private var searchable = false
    @State private var preview = ""
    @State private var draft: JSONValue?
    @State private var created = ""
    private var fields: [String] { row["variables"].array.map(\.string) }
    private var invalid: Bool { fields.contains { (values[$0] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty } }
    var body: some View {
        Form {
            templateSummary(row)
            PageProgress(operation: operation)
            if created.isEmpty {
                Section {
                    TextField(tr("新文档标题"), text: $title)
                    ForEach(fields, id: \.self) { key in
                        VStack(alignment: .leading) {
                            Text(key).font(.caption).foregroundStyle(.secondary)
                            TextField(key, text: Binding(get: { values[key] ?? "" }, set: { values[key] = $0; preview = "" }))
                        }
                    }
                    Toggle(tr("发布后参与检索与 AI 读取"), isOn: $searchable)
                    Button(tr("预览文字")) { apply(create: false) }.disabled(invalid)
                    Button(tr("创建私人草稿"), systemImage: "doc.badge.plus") { apply(create: true) }
                        .disabled(invalid || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }.disabled(operation.busy)
                if !preview.isEmpty { Text(preview).textSelection(.enabled) }
            } else {
                Button(tr("打开草稿")) { apply(create: true) }.disabled(operation.busy)
            }
        }
        .navigationTitle(tr("使用模板"))
        .sheet(item: $draft) { ArticleEditor(restored: $0) }
    }
    private func apply(create: Bool) {
        Task { await operation.perform(workspace) {
            var input = DocumentBlocks.template(row, values: values)
            if create {
                if created.isEmpty {
                    input["title"] = .string(title.trimmingCharacters(in: .whitespacesAndNewlines))
                    input["search_enabled"] = .bool(searchable)
                    created = try await workspace.command("kb_use_template", input).id
                }
                draft = try await workspace.openPrivateDraft(created)
            } else {
                let result = try await workspace.query("kb_preview_template", input)
                preview = result["text"].string + (result["truncated"].bool ? "…" : "")
            }
        } }
    }
}

private struct TemplateReport: View {
    @Environment(Workspace.self) private var workspace
    let row: JSONValue
    let history: Bool
    @State private var operation = PageOperation()
    @State private var field = ""
    @State private var value = ""
    @State private var rows: [JSONValue] = []
    @State private var more = false
    @State private var total = 0
    @State private var filters: JSONValue = [:]
    var body: some View {
        List {
            if !history {
                Section {
                    Text(tr("按创建草稿时填写的变量汇总，仅列已发布的页面。")).font(.footnote).foregroundStyle(.secondary)
                    TextField(tr("模板变量"), text: $field)
                    TextField(tr("精确值"), text: $value)
                    Button(tr("查找")) { Task { await load() } }
                }.disabled(operation.busy)
            }
            PageProgress(operation: operation)
            if !history { Text(tr("共 {0} 页", total)).font(.footnote) }
            ForEach(Array(rows.enumerated()), id: \.offset) { _, item in
                if history { templateSummary(item) }
                else if let ref = PageReference(document: item["document_id"].string) {
                    NavigationLink { PageDestination(reference: ref) } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            Text("\(item["title"].string) · v\(item["version"].int)")
                            if case let .object(properties) = item["properties"] {
                                ForEach(properties.keys.sorted(), id: \.self) { key in
                                    Text(key + " · " + item["properties"][key].string).font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                }
            }
            if more { Button(tr("加载更多")) { Task { await load(append: true) } }.disabled(operation.busy) }
        }
        .navigationTitle(history ? tr("版本") : tr("页面汇总"))
        .task { await load() }.refreshable { await load() }
    }
    private func load(append: Bool = false) async {
        await operation.perform(workspace) {
            if !append {
                rows = []; more = false; total = 0
                filters = history ? ["library_id": row["library_id"]] : ["field": .string(field), "value": .string(value)]
            }
            var data = filters
            data["template_id"] = .string(row.id)
            data["offset"] = .number(Double(rows.count))
            data["limit"] = 30
            let result = try await workspace.query(history ? "kb_list_templates" : "kb_template_pages", data)
            rows += result["items"].array
            total = result["total"].int
            more = history ? result["has_more"].bool : rows.count < total
        }
    }
}
