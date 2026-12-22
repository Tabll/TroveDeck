import SwiftUI

struct HomeView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dynamicTypeSize) private var typeSize
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 26) {
                    VStack(alignment: .leading, spacing: 10) {
                        Eyebrow(text: "A LITTLE SPACE FOR WHAT MATTERS")
                        Text("你好，\(workspace.displayName)。").font(.largeTitle.weight(.semibold)).tracking(-0.8)
                        Text("让想法沉淀，让日常有序。").font(.subheadline).foregroundStyle(.secondary)
                    }.padding(.top, 12)
                    Card {
                        VStack(alignment: .leading, spacing: 24) {
                            HStack { Label("今日焦点", systemImage: "sun.horizon").font(.subheadline.weight(.medium)); Spacer(); Text(Display.day(timezone: workspace.timezone)).font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
                            if let todo = workspace.todos.first(where: { $0["status"].string != "done" && $0["status"].string != "canceled" }) {
                                Text(todo["title"].string).font(.title2.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                                HStack(spacing: 8) { Circle().fill(workspace.accent).frame(width: 6, height: 6); Text(todo["assignee_type"].string == "ai" ? "由 AI 协助" : "留一点时间，专注完成").font(.caption).foregroundStyle(.secondary) }
                            } else { Text("今天也给自己留一点空白。").font(.title2.weight(.medium)) }
                        }
                    }
                    HStack(spacing: 14) {
                        metric("最近资料", value: String(workspace.documents.count), symbol: "doc.text")
                        metric("最近待处理", value: String(workspace.todos.filter { !["done", "canceled"].contains($0["status"].string) }.count), symbol: "checkmark.circle")
                    }
                    SectionTitle(title: "你的空间", subtitle: "重要的记录，始终在手边。")
                    (typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 14)) : AnyLayout(HStackLayout(spacing: 14))) {
                        NavigationLink { CalendarView() } label: { shortcut("日历", detail: "安排与回顾", symbol: "calendar") }.accessibilityIdentifier("home.calendar")
                        NavigationLink { VaultView() } label: { shortcut("凭据", detail: "安全保管", symbol: "lock.shield") }.accessibilityIdentifier("home.vault")
                    }.buttonStyle(.plain)
                    SectionTitle(title: "最近收藏")
                    VStack(spacing: 0) {
                        ForEach(workspace.documents.prefix(3)) { doc in
                            NavigationLink { DocumentView(document: doc) } label: { DocumentRow(document: doc) }.buttonStyle(.plain)
                            if doc.id != workspace.documents.prefix(3).last?.id { Divider().padding(.leading, 78) }
                        }
                        if workspace.documents.isEmpty { Text("从知识库收藏第一份资料").foregroundStyle(.secondary).padding(24) }
                    }.background(KC.card, in: .rect(cornerRadius: KC.radius))
                    HStack { Spacer(); Image(systemName: "leaf").font(.caption); Text("慢慢积累，自有回响。").font(.caption); Spacer() }.foregroundStyle(.tertiary).padding(.vertical, 8)
                }.padding(20).frame(maxWidth: 760)
            }.frame(maxWidth: .infinity).background(KC.canvas)
                .navigationTitle("工作台").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) { Emblem(size: 28) }
                    ToolbarItem(placement: .topBarTrailing) {
                        NavigationLink { SettingsView() } label: { Image(systemName: "person.crop.circle").font(.title3) }.accessibilityLabel("设置与个人资料")
                    }
                    if workspace.isDemo { ToolbarItem(placement: .principal) { DemoBadge() } }
                }.refreshable { await workspace.refresh() }
        }
    }
    private func metric(_ label: String, value: String, symbol: String) -> some View {
        Card { VStack(alignment: .leading, spacing: 14) { Image(systemName: symbol).foregroundStyle(workspace.accent); Text(value).font(.system(size: 30, weight: .medium, design: .rounded)); Text(label).font(.caption).foregroundStyle(.secondary) } }
    }
    private func shortcut(_ title: String, detail: String, symbol: String) -> some View {
        Card { HStack(spacing: 12) { SymbolTile(symbol: symbol); VStack(alignment: .leading, spacing: 5) { Text(title).font(.headline); Text(detail).font(.caption).foregroundStyle(.secondary) }; Spacer(minLength: 0) } }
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
            Section("账户") {
                NavigationLink { SubscriptionView() } label: { Label("订阅与账单", systemImage: "creditcard") }
                if !workspace.isDemo { Link("管理账户找回邮箱", destination: workspace.client.baseURL.appendingPathComponent("app/settings")) }
            }
            Section("偏好") {
                Picker("外观", selection: Binding(get: { appearance }, set: { mode in saveAppearance(mode: mode) })) { Text("跟随系统").tag("system"); Text("浅色").tag("light"); Text("深色").tag("dark") }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 48))], spacing: 8) {
                    ForEach([("#2E6454", "松绿"), ("#2563EB", "海蓝"), ("#7C3AED", "紫罗兰"), ("#B45309", "琥珀"), ("#BE185D", "玫瑰")], id: \.0) { hex, label in
                        Button { saveAppearance(color: hex) } label: {
                            Image(systemName: workspace.user?["theme_color"].string.uppercased() == hex ? "checkmark.circle.fill" : "circle.fill")
                                .font(.title2).frame(width: 48, height: 48)
                                .foregroundStyle(Color(uiColor: UIColor(red: Double(Int(hex.dropFirst().prefix(2), radix: 16)!) / 255, green: Double(Int(hex.dropFirst(3).prefix(2), radix: 16)!) / 255, blue: Double(Int(hex.suffix(2), radix: 16)!) / 255, alpha: 1)))
                        }.buttonStyle(.plain).accessibilityLabel("主题色：" + label)
                    }
                }.disabled(updatingAppearance)
                Text("外观与主题色按账户保存，与其他设备同步。").font(.caption).foregroundStyle(.secondary)
                LabeledContent("时区", value: workspace.timezone)
            }
            Section("连接") {
                LabeledContent("服务器", value: workspace.isDemo ? "本地演示 · 无网络请求" : workspace.client.baseURL.host() ?? "")
                LabeledContent("身份", value: workspace.user?["admin"].bool == true ? "管理员" : "个人用户")
                if !workspace.isDemo && workspace.user?["admin"].bool == true { Link(destination: workspace.client.baseURL.appendingPathComponent("app/admin")) { Label("打开网页管理后台", systemImage: "arrow.up.right.square") } }
            }
            Section {
                Label("会话保存在设备钥匙串", systemImage: "key.horizontal").font(.subheadline)
                Label("后台自动隐藏敏感内容", systemImage: "eye.slash").font(.subheadline)
                Text("iOS 27 原生客户端 · 1.0\n模型、权限、原件与备份由你的服务器统一管理。").font(.caption).foregroundStyle(.secondary).padding(.vertical, 4)
            }
            Section { Button(workspace.isDemo ? "退出演示" : "退出登录", role: .destructive) { confirmLogout = true } }
        }.navigationTitle("设置").navigationBarTitleDisplayMode(.inline)
            .confirmationDialog("退出当前工作台？", isPresented: $confirmLogout, titleVisibility: .visible) { Button("退出", role: .destructive) { Task { await workspace.signOut() } } }
    }
    private func saveAppearance(color: String? = nil, mode: String? = nil) {
        guard !updatingAppearance else { return }; updatingAppearance = true
        Task { await workspace.setAppearance(color: color ?? workspace.user?["theme_color"].string.nonempty ?? "#2E6454", mode: mode ?? appearance); updatingAppearance = false }
    }

}
