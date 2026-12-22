import SwiftUI

struct TodosView: View {
    @Environment(Workspace.self) private var workspace
    @State private var filter = "active"
    @State private var search = ""
    @State private var searchResults: [JSONValue] = []
    @State private var showEditor = false
    @State private var changing = Set<String>()
    @State private var newList = false
    @State private var listName = ""
    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(alignment: .leading, spacing: 16) {
                        Eyebrow(text: "MAKE ROOM FOR PROGRESS")
                        Text("专注于下一件事。").font(.title2.weight(.medium))
                        Picker("查看范围", selection: $filter) { Text("待处理").tag("active"); Text("已完成").tag("done"); Text("全部").tag("all") }.pickerStyle(.segmented)
                    }.padding(.vertical, 6).listRowBackground(Color.clear).listRowInsets(.init(top: 0, leading: 0, bottom: 12, trailing: 0))
                }
                ForEach(visible) { item in
                    HStack(alignment: .top, spacing: 14) {
                        Button { Task { await toggle(item) } } label: {
                            Image(systemName: item["status"].string == "done" ? "checkmark.circle.fill" : "circle")
                                .font(.system(size: 25, weight: .light)).foregroundStyle(item["status"].string == "done" ? workspace.accent : Color.secondary.opacity(0.55))
                                .frame(width: 44, height: 44)
                        }.buttonStyle(.borderless).disabled(changing.contains(item.id)).accessibilityLabel(item["status"].string == "done" ? "重新打开：\(item["title"].string)" : "完成：\(item["title"].string)")
                        VStack(alignment: .leading, spacing: 8) {
                            Text(item["title"].string).font(.body.weight(.medium)).strikethrough(item["status"].string == "done").foregroundStyle(item["status"].string == "done" ? .secondary : .primary)
                            if !item["description"].string.isEmpty { Text(item["description"].string).font(.subheadline).foregroundStyle(.secondary).lineLimit(3) }
                            HStack(spacing: 12) {
                                if !item["due_date"].string.isEmpty { Label(item["due_date"].string, systemImage: "calendar").foregroundStyle(item["overdue"].bool ? Color.red : Color.secondary) }
                                if item["priority"].int >= 2 { Label(item["priority"].int == 3 ? "高优先级" : "重要", systemImage: "flag.fill").foregroundStyle(.orange) }
                                if item["assignee_type"].string == "ai" { Label("AI", systemImage: "sparkles").foregroundStyle(workspace.accent) }
                            }.font(.caption2)
                        }.padding(.vertical, 6)
                    }.padding(.vertical, 8)
                }
                if visible.isEmpty { EmptyState(symbol: "checkmark.seal", title: "给今天留一点余地", message: "新的待办，会在这里等你完成。").listRowBackground(Color.clear) }
            }.listStyle(.insetGrouped).navigationTitle("待办")
                .searchable(text: $search, prompt: "查找待办")
                .task(id: search) {
                    guard !search.isEmpty else { searchResults = []; return }
                    do { try await Task.sleep(for: .milliseconds(300)); searchResults = try await workspace.query("todo_list_items", ["query": .string(search), "limit": 100])["items"].array }
                    catch is CancellationError { } catch { workspace.error = error.localizedDescription }
                }
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Menu { Button("新建待办", systemImage: "plus") { showEditor = true }; Button("新建清单", systemImage: "folder.badge.plus") { newList = true } } label: { Image(systemName: "plus") }.accessibilityLabel("添加待办")
                    }
                }.sheet(isPresented: $showEditor) { TodoEditor() }
                .refreshable { await workspace.refresh() }
                .alert("新建清单", isPresented: $newList) {
                    TextField("清单名称", text: $listName)
                    Button("创建") { Task { await workspace.perform { _ = try await workspace.command("todo_create_list", ["name": .string(listName)]); listName = ""; await workspace.refresh() } } }.disabled(listName.isEmpty)
                    Button("取消", role: .cancel) { }
                }
        }
    }
    private var visible: [JSONValue] {
        (search.isEmpty ? workspace.todos : searchResults).filter { item in
            (filter == "all" || (filter == "done" ? item["status"].string == "done" : !["done", "canceled"].contains(item["status"].string))) && (search.isEmpty || item["title"].string.localizedCaseInsensitiveContains(search))
        }
    }
    private func toggle(_ item: JSONValue) async {
        changing.insert(item.id); defer { changing.remove(item.id) }
        await workspace.perform {
            _ = try await workspace.command("todo_set_status", ["item_id": .string(item.id), "expected_version": item["version"], "status": .string(item["status"].string == "done" ? "todo" : "done")])
            await workspace.refresh()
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
    private var dirty: Bool { !title.isEmpty || !description.isEmpty }
    var body: some View {
        NavigationStack {
            Form {
                Section { TextField("接下来，想完成什么？", text: $title, axis: .vertical).font(.title3.weight(.medium)).lineLimit(2...4).accessibilityIdentifier("todo.title"); TextField("补充一些细节…", text: $description, axis: .vertical).lineLimit(3...6) }
                Section {
                    Picker("清单", selection: $list) { ForEach(workspace.lists.filter { !$0["archived"].bool }) { Text($0["name"].string).tag($0.id) } }
                    Picker("优先级", selection: $priority) { Text("无").tag(0); Text("普通").tag(1); Text("重要").tag(2); Text("紧急").tag(3) }
                    Toggle("设置截止日期", isOn: $hasDate)
                    if hasDate { DatePicker("截止日期", selection: $date, displayedComponents: .date) }
                }
                if workspace.lists.isEmpty { Text("请先从待办页面创建一个清单。").foregroundStyle(.secondary) }
            }.interactiveDismissDisabled(dirty || saving)
                .toolbar { ToolbarItem(placement: .keyboard) { Button("完成编辑") { UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) } } }
                .alert("放弃未提交的内容？", isPresented: $discard) {
                    Button("继续编辑", role: .cancel) {}
                    Button("放弃", role: .destructive) { dismiss() }
                }
                .navigationTitle("新建待办").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("取消") { if dirty { discard = true } else { dismiss() } } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("添加") { Task { await save() } }.fontWeight(.semibold).disabled(saving || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || list.isEmpty).accessibilityIdentifier("todo.save")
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
