import SwiftUI

struct HomeView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.accessibilityReduceMotion) private var reduced
    @Environment(\.dynamicTypeSize) private var typeSize
    @AppStorage private var mark: AssistantMark
    @AppStorage private var reduceMotion: Bool
    @Binding var tab: Int
    @State private var changing: String?
    @State private var completed = 0

    init(tab: Binding<Int>, scope: String) {
        _tab = tab
        let key = AssistantLayout.preferenceKey(scope)
        _mark = AppStorage(wrappedValue: .bloom, key + ".mark")
        _reduceMotion = AppStorage(wrappedValue: false, key + ".reduced")
    }

    private var upcoming: [JSONValue] {
        workspace.todos.filter { !["done", "canceled"].contains($0["status"].string) }
            .sorted { lhs, rhs in
                let left = lhs["due_date"].string.nonempty ?? "9999"
                let right = rhs["due_date"].string.nonempty ?? "9999"
                if left != right { return left < right }
                return lhs["priority"].int > rhs["priority"].int
            }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(workspace.displayName + tr(" · 个人空间")).font(.subheadline)
                            .foregroundStyle(KC.muted).lineLimit(2)
                        (typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading)) : AnyLayout(HStackLayout())) {
                            Text(tr("我的一天")).font(.largeTitle.weight(.semibold)).tracking(-0.8)
                            if !typeSize.isAccessibilitySize { Spacer(minLength: 0) }
                            NavigationLink { CalendarView() } label: {
                                Label(Display.day(timezone: workspace.timezone), systemImage: "calendar")
                                    .font(.subheadline.monospacedDigit()).frame(minHeight: 44)
                            }.accessibilityIdentifier("home.calendar")
                        }
                    }
                    Button { tab = 2 } label: {
                        HStack(spacing: 12) {
                            AgentMark(size: 23, active: workspace.activeRun?["state"].string == "running" && workspace.streamNotice == nil)
                                .environment(\.assistantStyle, AssistantStyle(mark: mark, reduced: reduced || reduceMotion, tint: workspace.accent))
                            Text(workspace.activeRun?["state"].string == "awaiting_approval" ? tr("助手正在等待确认") :
                                 workspace.currentConversation == nil ? tr("和助手对话") : tr("继续和助手对话"))
                            Spacer()
                            Image(systemName: "arrow.right")
                        }.padding(.horizontal, 16).padding(.vertical, 16).font(.body.weight(.medium))
                            .foregroundStyle(workspace.accent)
                            .background(workspace.accent.opacity(0.11), in: .rect(cornerRadius: 16))
                    }.buttonStyle(TouchStyle(reduced: reduceMotion)).accessibilityIdentifier("home.assistant")
                    VStack(spacing: 0) {
                        section(tr("接下来"), action: tr("全部待办"), target: 3)
                        if upcoming.isEmpty { note(tr("暂无待处理事项"), symbol: "checkmark.circle") }
                        ForEach(upcoming.prefix(3)) { item in
                            taskRow(item)
                            Divider().padding(.leading, 45)
                        }
                    }.animation(reduced || reduceMotion ? nil : .smooth(duration: 0.22), value: upcoming.prefix(3).map(\.id))
                    VStack(spacing: 0) {
                        section(tr("最近的资料"), action: tr("查看文档"), target: 1)
                        if workspace.documents.isEmpty { note(tr("还没有资料"), symbol: "doc") }
                        ForEach(workspace.documents.prefix(3)) { doc in
                            NavigationLink { DocumentView(document: doc) } label: {
                                DocumentRow(document: doc, inset: 0)
                            }.buttonStyle(TouchStyle(reduced: reduceMotion))
                            Divider().padding(.leading, 48)
                        }
                    }
                }.padding(.horizontal, 21).padding(.vertical, 16).frame(maxWidth: 720)
            }.frame(maxWidth: .infinity).background(KC.card)
                .navigationTitle(tr("工作台")).navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .principal) {
                        HStack(spacing: 8) {
                            Emblem(size: 27)
                            Text("TroveDeck").font(.headline)
                            if workspace.isDemo { DemoBadge() }
                        }
                    }
                    ToolbarItem(placement: .topBarLeading) {
                        NavigationLink { VaultView() } label: { Image(systemName: "lock.shield") }
                            .accessibilityLabel(tr("凭据")).accessibilityIdentifier("home.vault")
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        NavigationLink { SettingsView() } label: { Image(systemName: "person.crop.circle").font(.title3) }
                            .accessibilityLabel(tr("设置与个人资料"))
                    }
                }.refreshable { await workspace.refresh() }
                .sensoryFeedback(.success, trigger: completed)
        }
    }

    private func section(_ title: String, action: String, target: Int) -> some View {
        VStack(spacing: 2) {
            HStack {
                Text(title).font(.headline).accessibilityAddTraits(.isHeader)
                Spacer()
                Button { tab = target } label: {
                    HStack(spacing: 5) { Text(action); Image(systemName: "arrow.right") }
                        .font(.subheadline).foregroundStyle(KC.muted).frame(minHeight: 44)
                }
            }
            Divider()
        }
    }

    private func note(_ title: String, symbol: String) -> some View {
        Label(title, systemImage: symbol).font(.subheadline).foregroundStyle(KC.muted)
            .frame(maxWidth: .infinity, minHeight: 65, alignment: .leading)
    }

    private func taskRow(_ item: JSONValue) -> some View {
        let manual = item["assignee_type"].string == "human" && item["current_run_id"].string.isEmpty
        let date = item["due_date"].string
        return HStack(spacing: 2) {
            if manual {
                Button { finish(item) } label: {
                    Group {
                        if changing == item.id { ProgressView().controlSize(.small) }
                        else { Image(systemName: "circle").font(.title3).foregroundStyle(KC.muted) }
                    }.frame(width: 44, height: 44).contentShape(Rectangle())
                }.disabled(changing != nil).accessibilityLabel(tr("完成：") + item["title"].string)
            } else {
                Image(systemName: "sparkles").frame(width: 44, height: 44).foregroundStyle(workspace.accent)
            }
            Button { tab = 3 } label: {
                VStack(alignment: .leading, spacing: 5) {
                    Text(item["title"].string).font(.body).lineLimit(2)
                    Text([manual ? tr("由我处理") : tr("AI 协作"), item["overdue"].bool ? tr("已逾期 ") + date : date,
                          item["priority"].int == 3 ? tr("高优先级") : ""].filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(.caption).foregroundStyle(item["overdue"].bool ? KC.warning : KC.muted)
                }.padding(.vertical, 13).frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }.buttonStyle(TouchStyle(reduced: reduceMotion))
        }.transition(.opacity)
    }

    private func finish(_ item: JSONValue) {
        guard changing == nil else { return }
        changing = item.id
        Task {
            defer { changing = nil }
            await workspace.perform {
                _ = try await workspace.command("todo_set_status", ["item_id": .string(item.id),
                    "expected_version": item["version"], "status": "done"])
                completed += 1
                await workspace.refresh()
            }
        }
    }
}

struct SettingsView: View {
    @Environment(Workspace.self) private var workspace
    @State private var updatingAppearance = false
    private var appearance: String { workspace.user?["theme_mode"].string.nonempty ?? "system" }
    @State private var confirmLogout = false
    var body: some View {
        List {
            Section {
                HStack(spacing: 16) { SymbolTile(symbol: "person.crop.circle"); VStack(alignment: .leading, spacing: 4) { Text(workspace.displayName).font(.headline); Text(workspace.user?["username"].string ?? "").font(.subheadline).foregroundStyle(.secondary) }; Spacer(); if workspace.isDemo { DemoBadge() } }.padding(.vertical, 8)
            }
            Section(tr("账户")) {
                NavigationLink { SubscriptionView() } label: { Label(tr("订阅与账单"), systemImage: "creditcard") }
                if !workspace.isDemo { Link(tr("管理账户找回邮箱"), destination: workspace.client.baseURL.appendingPathComponent("app/settings")) }
            }
            Section {
                Picker(selection: Binding(get: { LanguagePreference.shared.current },
                                          set: { LanguagePreference.shared.select($0) })) {
                    ForEach(InterfaceLanguage.allCases, id: \.self) { language in
                        Text(verbatim: language.name).tag(language)
                    }
                } label: {
                    Label(tr("界面语言"), systemImage: "globe")
                }
                .accessibilityIdentifier("settings.language")
            } footer: {
                Text(tr("语言仅保存在此设备上。"))
            }
            Section(tr("偏好")) {
                Picker(tr("外观"), selection: Binding(get: { appearance }, set: { mode in saveAppearance(mode: mode) })) { Text(tr("跟随系统")).tag("system"); Text(tr("浅色")).tag("light"); Text(tr("深色")).tag("dark") }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 48))], spacing: 8) {
                    ForEach([("#2d624c", tr("松绿")), ("#2563EB", tr("海蓝")), ("#7C3AED", tr("紫罗兰")), ("#B45309", tr("琥珀")), ("#BE185D", tr("玫瑰"))], id: \.0) { hex, label in
                        Button { saveAppearance(color: hex) } label: {
                            Image(systemName: (workspace.user?["theme_color"].string.nonempty ?? "#2d624c").uppercased() == hex.uppercased() ? "checkmark.circle.fill" : "circle.fill")
                                .font(.title2).frame(width: 48, height: 48)
                                .foregroundStyle(Color(uiColor: UIColor(red: Double(Int(hex.dropFirst().prefix(2), radix: 16)!) / 255, green: Double(Int(hex.dropFirst(3).prefix(2), radix: 16)!) / 255, blue: Double(Int(hex.suffix(2), radix: 16)!) / 255, alpha: 1)))
                        }.buttonStyle(.plain).accessibilityLabel(tr("主题色：") + label)
                    }
                }.disabled(updatingAppearance)
                Text(tr("外观与主题色按账户保存，与其他设备同步。")).font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                LabeledContent(tr("时区"), value: workspace.timezone)
            }
            Section(tr("连接")) {
                LabeledContent(tr("服务器"), value: workspace.isDemo ? tr("本地演示 · 无网络请求") : workspace.client.baseURL.host() ?? "")
                LabeledContent(tr("身份"), value: workspace.user?["admin"].bool == true ? tr("管理员") : tr("个人用户"))
                if !workspace.isDemo && workspace.user?["admin"].bool == true { Link(destination: workspace.client.baseURL.appendingPathComponent("app/admin")) { Label(tr("打开网页管理后台"), systemImage: "arrow.up.right.square") } }
            }
            Section {
                Label(tr("会话保存在设备钥匙串"), systemImage: "key.horizontal").font(.subheadline)
                Label(tr("后台自动隐藏敏感内容"), systemImage: "eye.slash").font(.subheadline)
                Text(tr("iOS 27 原生客户端 · 1.0\n模型、权限、原件与备份由你的服务器统一管理。")).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true).padding(.vertical, 4)
            }
            Section { Button(workspace.isDemo ? tr("退出演示") : tr("退出登录"), role: .destructive) { confirmLogout = true } }
        }.workspaceList().navigationTitle(tr("设置")).navigationBarTitleDisplayMode(.inline)
            .confirmationDialog(tr("退出当前工作台？"), isPresented: $confirmLogout, titleVisibility: .visible) { Button(tr("退出"), role: .destructive) { Task { await workspace.signOut() } } }
    }
    private func saveAppearance(color: String? = nil, mode: String? = nil) {
        guard !updatingAppearance else { return }; updatingAppearance = true
        Task { await workspace.setAppearance(color: color ?? workspace.user?["theme_color"].string.nonempty ?? "#2d624c", mode: mode ?? appearance); updatingAppearance = false }
    }

}
