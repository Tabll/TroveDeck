import SwiftUI

struct TodosView: View {
    @Environment(Workspace.self) private var workspace
    @State private var filter = "active"
    @State private var search = ""
    @State private var searchResults: [JSONValue] = []
    @State private var showEditor = false
    @State private var changing = Set<String>()
    @State private var completed = 0
    @State private var searching = false
    @State private var revision = 0
    @State private var newList = false
    @State private var listName = ""
    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(alignment: .leading, spacing: 16) {
                        HStack {
                            Text(tr("我的清单")).font(.headline)
                            Text("\(visible.count)").font(.footnote.monospacedDigit()).foregroundStyle(KC.muted)
                            Spacer()
                            if workspace.isDemo { DemoBadge() }
                        }
                        Picker(tr("查看范围"), selection: $filter) { Text(tr("待处理")).tag("active"); Text(tr("已完成")).tag("done"); Text(tr("全部")).tag("all") }.pickerStyle(.segmented)
                    }.padding(.vertical, 6).listRowBackground(Color.clear).listRowInsets(.init(top: 0, leading: 0, bottom: 12, trailing: 0))
                }
                if searching { ProgressView(tr("正在查找待办…")) }
                ForEach(visible) { item in
                    let closed = ["canceled", "done"].contains(item["status"].string)
                    let running = !item["current_run_id"].string.isEmpty
                    HStack(alignment: .top, spacing: 7) {
                        Button { Task { await toggle(item) } } label: {
                            Group {
                                if changing.contains(item.id) { ProgressView().controlSize(.small) }
                                else {
                                    Image(systemName: running ? "sparkles" : item["status"].string == "canceled" ? "arrow.uturn.backward.circle" : closed ? "checkmark.circle.fill" : "circle")
                                        .font(.system(size: 24, weight: .light))
                                        .foregroundStyle(closed || running ? workspace.accent : KC.muted)
                                }
                            }.frame(width: 44, height: 44).contentShape(Rectangle())
                        }.buttonStyle(.borderless)
                            .disabled(running || changing.contains(item.id))
                            .accessibilityLabel((running ? tr("执行中：") : closed ? tr("重新打开：") : tr("完成：")) + item["title"].string)
                        VStack(alignment: .leading, spacing: 8) {
                            Text(item["title"].string).font(.body.weight(.medium)).strikethrough(closed).foregroundStyle(closed ? .secondary : .primary)
                            if !item["description"].string.isEmpty { Text(item["description"].string).font(.subheadline).foregroundStyle(.secondary).lineLimit(3) }
                            HStack(spacing: 12) {
                                if !item["due_date"].string.isEmpty { Label(item["due_date"].string, systemImage: "calendar").foregroundStyle(item["overdue"].bool ? Color.red : Color.secondary) }
                                if item["status"].string == "canceled" { Text(tr("已取消")) }
                                if item["priority"].int >= 2 { Label(item["priority"].int == 3 ? tr("高优先级") : tr("重要"), systemImage: "flag.fill").foregroundStyle(.orange) }
                                if item["assignee_type"].string == "ai" { Label("AI", systemImage: "sparkles").foregroundStyle(workspace.accent) }
                            }.font(.caption2)
                        }.padding(.vertical, 6)
                    }.padding(.vertical, 4)
                }
                if visible.isEmpty && !searching { EmptyState(symbol: "checkmark.seal", title: search.isEmpty ? tr("当前清单没有待办") : tr("没有匹配的待办"), message: tr("可以切换筛选范围或添加新待办。")).listRowBackground(Color.clear) }
            }.workspaceList().navigationTitle(tr("待办"))
                .searchable(text: $search, prompt: tr("查找待办"))
                .sensoryFeedback(.success, trigger: completed)
                .task(id: String(revision) + "/" + search) {
                    let term = search
                    searchResults = []
                    searching = !term.isEmpty
                    guard searching else { return }
                    defer { if !Task.isCancelled { searching = false } }
                    do {
                        try await Task.sleep(for: .milliseconds(300))
                        let results = try await workspace.query("todo_list_items", ["query": .string(term), "limit": 100])["items"].array
                        try Task.checkCancellation()
                        searchResults = results
                    } catch { if !Task.isCancelled { workspace.error = error.localizedDescription } }
                }
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu { Button(tr("新建待办"), systemImage: "plus") { showEditor = true }; Button(tr("新建清单"), systemImage: "folder.badge.plus") { newList = true } } label: { Image(systemName: "plus") }.accessibilityLabel(tr("添加待办"))
                    }
                }.sheet(isPresented: $showEditor) { TodoEditor() }
                .refreshable { await workspace.refresh(); revision += 1 }
                .alert(tr("新建清单"), isPresented: $newList) {
                    TextField(tr("清单名称"), text: $listName)
                    Button(tr("创建")) { Task { await workspace.perform { _ = try await workspace.command("todo_create_list", ["name": .string(listName)]); listName = ""; await workspace.refresh() } } }.disabled(listName.isEmpty)
                    Button(tr("取消"), role: .cancel) { }
                }
        }
    }
    private var visible: [JSONValue] {
        (search.isEmpty ? workspace.todos : searchResults).filter { item in
            (filter == "all" || (filter == "done" ? item["status"].string == "done" : !["done", "canceled"].contains(item["status"].string))) && (search.isEmpty || item["title"].string.localizedCaseInsensitiveContains(search))
        }
    }
    private func toggle(_ item: JSONValue) async {
        guard item["current_run_id"].string.isEmpty, changing.insert(item.id).inserted else { return }
        defer { changing.remove(item.id) }
        await workspace.perform {
            _ = try await workspace.command("todo_set_status", ["item_id": .string(item.id), "expected_version": item["version"], "status": .string(["done", "canceled"].contains(item["status"].string) ? "todo" : "done")])
            completed += 1
            await workspace.refresh()
            revision += 1
        }
    }
}

struct TodoEditor: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var description = ""
    @State private var list = ""
    @State private var priority = 1
    @State private var hasDate = false
    @State private var date = Date.now
    @State private var saving = false
    @State private var discard = false
    private enum Field { case title, description }
    @FocusState private var focusedField: Field?
    private var dirty: Bool { !title.isEmpty || !description.isEmpty }
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField(tr("接下来，想完成什么？"), text: $title, axis: .vertical)
                        .font(.title3.weight(.medium)).lineLimit(2...4).focused($focusedField, equals: .title)
                        .accessibilityIdentifier("todo.title")
                    TextField(tr("补充一些细节…"), text: $description, axis: .vertical)
                        .lineLimit(3...6).focused($focusedField, equals: .description)
                }
                Section {
                    Picker(tr("清单"), selection: $list) { ForEach(workspace.lists.filter { !$0["archived"].bool }) { Text($0["name"].string).tag($0.id) } }
                    Picker(tr("优先级"), selection: $priority) { Text(tr("无")).tag(0); Text(tr("普通")).tag(1); Text(tr("重要")).tag(2); Text(tr("紧急")).tag(3) }
                    Toggle(tr("设置截止日期"), isOn: $hasDate)
                    if hasDate { DatePicker(tr("截止日期"), selection: $date, displayedComponents: .date) }
                }
                if workspace.lists.isEmpty { Text(tr("请先从待办页面创建一个清单。")).foregroundStyle(.secondary) }
            }.interactiveDismissDisabled(dirty || saving)
                .scrollDismissesKeyboard(.interactively)
                .modifier(EditorKeyboardControl(id: "todo", editing: focusedField != nil))
                .alert(tr("放弃未提交的内容？"), isPresented: $discard) {
                    Button(tr("继续编辑"), role: .cancel) {}
                    Button(tr("放弃"), role: .destructive) { dismiss() }
                }
                .navigationTitle(tr("新建待办")).navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button(tr("取消")) { if dirty { discard = true } else { dismiss() } } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(tr("添加")) { Task { await save() } }.fontWeight(.semibold).disabled(saving || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || list.isEmpty).accessibilityIdentifier("todo.save")
                    }
                }.task { list = workspace.lists.first(where: { !$0["archived"].bool })?.id ?? "" }
        }
    }
    private func save() async {
        saving = true; defer { saving = false }
        await workspace.perform {
            _ = try await workspace.command("todo_create_item", ["list_id": .string(list), "title": .string(title), "description": .string(description), "priority": .number(Double(priority)), "due_date": hasDate ? .string(Display.day(date, timezone: workspace.timezone)) : .null, "timezone": .string(workspace.timezone)])
            await workspace.refresh(); dismiss()
        }
    }
}
