import LocalAuthentication
import SwiftUI

struct CalendarView: View {
    @Environment(Workspace.self) private var workspace
    @State private var date = Date.now
    @State private var events: [JSONValue] = []
    @State private var loadedDay: String?
    @State private var failedDay: String?
    @State private var retry = 0
    private var selectedDay: String { Display.day(date, timezone: workspace.timezone) }
    var body: some View {
        List {
            Section { DatePicker(tr("选择日期"), selection: $date, displayedComponents: .date).datePickerStyle(.graphical).labelsHidden() }
            Section(selectedDay) {
                if loadedDay != selectedDay {
                    if failedDay == selectedDay {
                        Button(tr("重新加载这一天"), systemImage: "arrow.clockwise") { retry += 1 }
                    } else {
                        ProgressView(tr("正在读取日程…")).frame(maxWidth: .infinity).padding()
                    }
                }
                ForEach(loadedDay == selectedDay ? events : []) { event in
                    HStack(alignment: .top, spacing: 14) {
                        RoundedRectangle(cornerRadius: 3).fill(workspace.accent).frame(width: 3)
                        VStack(alignment: .leading, spacing: 8) {
                            Text(event["title"].string).font(.headline)
                            Text(event["start_at"].string.isEmpty ? tr("全天") : Display.timestamp(event["start_at"].string, timezone: workspace.timezone)).font(.caption).foregroundStyle(.secondary)
                            if !event["amount"].string.isEmpty { Text(Display.money(event["amount"].string, currency: event["currency"].string)).font(.subheadline) }
                        }
                    }.padding(.vertical, 10)
                }
                if loadedDay == selectedDay && events.isEmpty { EmptyState(symbol: "calendar", title: tr("当天没有日程"), message: tr("有关联日期的待办、交易和日程会出现在这里。")) }
            }
            if !workspace.isDemo { Section { Link(tr("在网页管理周期日程与工资计划"), destination: workspace.client.baseURL.appendingPathComponent("app/calendar")).font(.footnote) } }
        }.workspaceList().navigationTitle(tr("日历")).navigationBarTitleDisplayMode(.inline)
            .toolbar { Button(tr("今天")) { date = .now }.disabled(selectedDay == Display.day(timezone: workspace.timezone)) }
            .task(id: selectedDay + "/" + String(retry)) {
                let day = selectedDay
                failedDay = nil
                loadedDay = nil
                var calendar = Calendar(identifier: .gregorian)
                calendar.timeZone = TimeZone(identifier: workspace.timezone) ?? .current
                guard let end = calendar.date(byAdding: .day, value: 1, to: date) else { failedDay = day; return }
                await workspace.perform {
                    let next = try await workspace.query("calendar_events", [
                        "start_date": .string(day), "end_date": .string(Display.day(end, timezone: workspace.timezone)),
                        "timezone": .string(workspace.timezone)
                    ])["items"].array
                    try Task.checkCancellation()
                    guard selectedDay == day else { return }
                    events = workspace.isDemo ? workspace.todos.filter { $0["due_date"].string == day } : next
                    loadedDay = day
                }
                if !Task.isCancelled && loadedDay != day { failedDay = day }
            }
    }
}

struct VaultView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.scenePhase) private var phase
    @State private var items: [JSONValue] = []
    @State private var search = ""
    @State private var revealed: JSONValue?
    @State private var loading = false
    @State private var authentication: LAContext?
    var body: some View {
        List {
            Section {
                Label(tr("验证设备身份后查看，切到后台会自动隐藏。"), systemImage: "lock.shield").font(.subheadline).foregroundStyle(.secondary).padding(.vertical, 10)
            }.listRowBackground(Color.clear)
            ForEach(items) { item in
                Button { Task { await reveal(item) } } label: {
                    HStack(spacing: 14) { SymbolTile(symbol: "key.horizontal"); VStack(alignment: .leading, spacing: 7) { Text(item["name"].string).font(.headline).foregroundStyle(.primary); Text(item["hint"].string.nonempty ?? item["category"].string).font(.caption).foregroundStyle(.secondary) }; Spacer(); Image(systemName: "lock").foregroundStyle(.tertiary) }.padding(.vertical, 9)
                }.disabled(loading)
            }
            if items.isEmpty { EmptyState(symbol: "key.horizontal", title: tr("凭据妥善收好"), message: tr("在网页中创建的凭据会显示在这里。")).listRowBackground(Color.clear) }
        }.workspaceList().navigationTitle(tr("凭据")).navigationBarTitleDisplayMode(.inline).searchable(text: $search, prompt: tr("搜索凭据目录"))
            .task(id: search) { await workspace.perform { items = try await workspace.query("secrets_find_entries", ["query": .string(search)])["items"].array } }
            .sheet(isPresented: Binding(get: { revealed != nil }, set: { if !$0 { revealed = nil } })) {
                if let value = revealed { SecretSheet(value: value) }
            }
            .onChange(of: phase) { _, next in
                if next != .active { revealed = nil }
                if next == .background { authentication?.invalidate(); authentication = nil }
            }
            .task(id: revealed?.id) {
                guard revealed != nil else { return }
                do { try await Task.sleep(for: .seconds(45)); revealed = nil } catch { }
            }
    }
    private func reveal(_ item: JSONValue) async {
        loading = true; defer { loading = false; authentication = nil }
        let generation = workspace.client.sessionGeneration, scope = workspace.accountScope
        await workspace.perform {
            if !workspace.isDemo {
                let context = LAContext(); authentication = context; var failure: NSError?
                guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &failure) else { throw ClientError.message(tr("请先为 iPhone 设置设备密码后查看凭据")) }
                guard try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: tr("验证本人身份以查看这条凭据")) else { return }
            }
            guard workspace.foreground, generation == workspace.client.sessionGeneration, scope == workspace.accountScope else { return }
            let value = try await workspace.query("secrets_view", ["secret_id": .string(item.id)])
            guard workspace.foreground, generation == workspace.client.sessionGeneration, scope == workspace.accountScope else { return }
            revealed = value
        }
    }
}

struct SecretSheet: View {
    @Environment(\.dismiss) private var dismiss
    let value: JSONValue
    @State private var showPassword = false
    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach([("username", tr("用户名")), ("password", tr("密码")), ("url", tr("地址")), ("notes", tr("备注"))], id: \.0) { key, label in
                        if !value[key].string.isEmpty {
                            VStack(alignment: .leading, spacing: 10) {
                                Text(label).font(.caption).foregroundStyle(.secondary)
                                HStack {
                                    Text(key == "password" && !showPassword ? "••••••••••••" : value[key].string).font(.system(.body, design: key == "password" ? .monospaced : .default))
                                    Spacer()
                                    if key == "password" { Button(tr("显示密码"), systemImage: showPassword ? "eye.slash" : "eye") { showPassword.toggle() }.labelStyle(.iconOnly).buttonStyle(.borderless) }
                                    Button(tr("复制{0}", label), systemImage: "doc.on.doc") { UIPasteboard.general.setItems([[UIPasteboard.typeAutomatic: value[key].string]], options: [.localOnly: true, .expirationDate: Date.now.addingTimeInterval(30)]) }.labelStyle(.iconOnly).buttonStyle(.borderless)
                                }
                            }.padding(.vertical, 6)
                        }
                    }
                }
                Section { Label(tr("45 秒后自动隐藏；复制内容 30 秒后过期。"), systemImage: "lock").font(.caption).foregroundStyle(.secondary) }
            }.privacySensitive().navigationTitle(value["name"].string).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { dismiss() } } }
        }
    }
}
