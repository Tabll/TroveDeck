import SwiftUI

@main
struct KnowledgeCenterApp: App {
    @State private var workspace = Workspace()
    @State private var purchases = StorePurchases()
    var body: some Scene {
        // SwiftUI can evaluate the lazy scene builder off the main executor.
        // Capture only the root view. Observe account, language and phase in its body.
        let root = WorkspaceWindow(workspace: workspace, purchases: purchases)
        WindowGroup { @Sendable in root }
    }
}

private struct WorkspaceWindow: View {
    let workspace: Workspace
    let purchases: StorePurchases
    @Environment(\.scenePhase) private var phase
    private var appearance: String { workspace.user?["theme_mode"].string ?? "system" }
    var body: some View {
        Group {
            if workspace.isRestoring { ProgressView().tint(KC.accent).task { await workspace.restore() } }
            else if workspace.user != nil { RootView() }
            else { LoginView() }
        }
        .environment(\.locale, Locale(identifier: LanguagePreference.shared.current.rawValue))
        .tint(workspace.accent)
        .environment(\.timeZone, TimeZone(identifier: workspace.timezone) ?? .current)
        .environment(\.openURL, OpenURLAction { url in
            guard ["https", "http"].contains(url.scheme ?? ""), url.user == nil, url.password == nil else { return .discarded }
            return .systemAction
        })
        .preferredColorScheme(appearance == "light" ? .light : appearance == "dark" ? .dark : nil)
        .overlay {
            if phase != .active {
                ZStack { KC.canvas.ignoresSafeArea(); VStack(spacing: 18) { Emblem(size: 64); Text("TroveDeck").font(.headline) } }
                    .accessibilityLabel(tr("内容已隐藏"))
            }
        }
        .onChange(of: phase) { _, next in
            if next == .active { workspace.foregrounded() } else if next == .background { workspace.background() }
        }
        .alert(tr("操作未完成"), isPresented: Binding(get: { workspace.error != nil }, set: { if !$0 { workspace.error = nil } })) {
            Button(tr("知道了"), role: .cancel) { workspace.error = nil }
        } message: { Text(workspace.error ?? "") }
        .environment(workspace)
        .environment(purchases)
        .task(id: workspace.accountScope) { await purchases.observe(workspace) }
    }
}

struct LoginView: View {
    @Environment(Workspace.self) private var workspace
    @State private var server = APIClient.defaultServer
    @State private var username = ""
    @State private var password = ""
    @State private var loading = false
    @State private var showServer = false
    @State private var registering = false
    @State private var revealPassword = false
    @FocusState private var field: String?
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    HStack(spacing: 10) {
                        Emblem(size: 35)
                        Text("TroveDeck").font(.headline)
                        Spacer()
                        let next = LanguagePreference.shared.current.other
                        Button { LanguagePreference.shared.select(next) } label: {
                            Label(next.name, systemImage: "globe")
                                .font(.subheadline.weight(.medium)).frame(minHeight: 44)
                        }
                        .accessibilityIdentifier("login.language")
                    }.padding(.top, 14)
                    VStack(alignment: .leading, spacing: 9) {
                        Text(registering ? tr("创建你的工作台") : tr("登录工作台")).font(.largeTitle.weight(.semibold)).tracking(-0.8)
                        Text(tr("管理资料、待办和账本，随时与助手对话。")).font(.subheadline).foregroundStyle(KC.muted)
                    }
                    VStack(spacing: 16) {
                        VStack(spacing: 0) {
                            TextField(tr("用户名"), text: $username).textContentType(.username).textInputAutocapitalization(.never).autocorrectionDisabled().padding(18).focused($field, equals: "username").submitLabel(.next).onSubmit { field = "password" }.accessibilityIdentifier("login.username")
                            Divider().padding(.horizontal, 18)
                            HStack {
                                Group {
                                    if revealPassword { TextField(tr("密码"), text: $password) }
                                    else { SecureField(tr("密码"), text: $password) }
                                }.textContentType(registering ? .newPassword : .password).textInputAutocapitalization(.never).autocorrectionDisabled()
                                    .focused($field, equals: "password").submitLabel(.go).onSubmit { submit() }.accessibilityIdentifier("login.password")
                                Button(revealPassword ? tr("隐藏密码") : tr("显示密码"), systemImage: revealPassword ? "eye.slash" : "eye") { revealPassword.toggle() }
                                    .labelStyle(.iconOnly).frame(minWidth: 44, minHeight: 44)
                            }.padding(.horizontal, 18).padding(.vertical, 5)
                        }.background(KC.card, in: .rect(cornerRadius: 16))
                        .overlay { RoundedRectangle(cornerRadius: 16).strokeBorder(field == nil ? KC.line : workspace.accent) }
                        Button {
                            submit()
                        } label: {
                            HStack { Spacer(); if loading { ProgressView().tint(KC.card) } else { Text(registering ? tr("创建免费账户") : tr("登录工作台")).fontWeight(.semibold); Image(systemName: "arrow.right") }; Spacer() }.padding(.vertical, 12)
                        }.prominentAction().disabled(loading || username.trimmingCharacters(in: .whitespaces).isEmpty || password.isEmpty || (registering && password.count < 12)).accessibilityIdentifier("login.submit")
                        Button(registering ? tr("已有账户，去登录") : tr("创建免费账户")) { registering.toggle() }.font(.subheadline).frame(minHeight: 44)
                        if !registering, let recovery = try? APIClient.validateServer(server).appendingPathComponent("app/recover") { Link(tr("忘记密码？"), destination: recovery).font(.subheadline).frame(minHeight: 44) }
                        if registering { Text(tr("密码至少 12 位。注册后即可使用免费套餐，服务是否开放注册由管理员设置。")).font(.caption).foregroundStyle(.secondary) }
                        Button(tr("体验演示工作台")) { Task { await workspace.enterDemo() } }
                            .font(.subheadline.weight(.medium)).padding(10).accessibilityIdentifier("login.demo")
                    }
                    VStack(alignment: .leading, spacing: 12) {
                        Button { showServer.toggle() } label: { Label(tr("服务器连接"), systemImage: "server.rack").font(.footnote) }.foregroundStyle(.secondary)
                        if showServer {
                            TextField("https://kb.example.com", text: $server).accessibilityIdentifier("login.server").keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled().font(.footnote).padding(14).background(KC.card, in: .rect(cornerRadius: 14))
                        }
                        Text(tr("登录会话由 iOS 钥匙串安全保管。密码不会保存在设备中。")).font(.caption).foregroundStyle(.tertiary).lineSpacing(4)
                    }
                }.padding(.horizontal, 22).padding(.bottom, 30).frame(maxWidth: 480)
            }.scrollDismissesKeyboard(.interactively).frame(maxWidth: .infinity).background(KC.canvas)
        }
    }
    private func submit() {
        guard !loading, !username.trimmingCharacters(in: .whitespaces).isEmpty, !password.isEmpty, !registering || password.count >= 12 else { return }
        field = nil; loading = true
        Task {
            if registering { await workspace.register(server: server, username: username.trimmingCharacters(in: .whitespaces), password: password) }
            else { await workspace.login(server: server, username: username.trimmingCharacters(in: .whitespaces), password: password) }
            password = ""; loading = false
        }
    }
}

struct RootView: View {
    @Environment(Workspace.self) private var workspace
    @State private var tab = 0
    var body: some View {
        TabView(selection: $tab) {
            Tab(tr("工作台"), systemImage: "square.grid.2x2", value: 0) { HomeView(tab: $tab, scope: workspace.accountScope).id(workspace.accountScope) }
            Tab(tr("知识库"), systemImage: "books.vertical", value: 1) { KnowledgeView() }
            Tab(tr("助手"), systemImage: "sparkles", value: 2) { AssistantView(scope: workspace.accountScope).id(workspace.accountScope) }
            Tab(tr("待办"), systemImage: "checkmark.circle", value: 3) { TodosView() }
            Tab(tr("账本"), systemImage: "chart.bar.xaxis", value: 4) { FinanceView() }
        }
        .tabViewStyle(.sidebarAdaptable)
        .tabBarMinimizeBehavior(.never)
        .sensoryFeedback(.selection, trigger: tab)
        .task {
            if let i = ProcessInfo.processInfo.arguments.firstIndex(of: "--screen"), ProcessInfo.processInfo.arguments.count > i + 1 {
                tab = ["home": 0, "knowledge": 1, "assistant": 2, "todos": 3, "finance": 4][ProcessInfo.processInfo.arguments[i + 1]] ?? 0
            }
        }
    }
}
