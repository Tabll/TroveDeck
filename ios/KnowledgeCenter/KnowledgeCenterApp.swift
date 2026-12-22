import SwiftUI

@main
struct KnowledgeCenterApp: App {
    @State private var workspace = Workspace()
    @State private var purchases = StorePurchases()
    @Environment(\.scenePhase) private var phase
    private var appearance: String { workspace.user?["theme_mode"].string ?? "system" }
    var body: some Scene {
        WindowGroup {
            Group {
                if workspace.isRestoring { ProgressView().tint(KC.accent).task { await workspace.restore() } }
                else if workspace.user != nil { RootView() }
                else { LoginView() }
            }
            .tint(workspace.accent)
            .environment(\.timeZone, TimeZone(identifier: workspace.timezone) ?? .current)
            .environment(\.openURL, OpenURLAction { url in
                guard ["https", "http"].contains(url.scheme ?? ""), url.user == nil, url.password == nil else { return .discarded }
                return .systemAction
            })
            .preferredColorScheme(appearance == "light" ? .light : appearance == "dark" ? .dark : nil)
            .overlay {
                if phase != .active {
                    ZStack { KC.canvas.ignoresSafeArea(); VStack(spacing: 18) { Emblem(size: 64); Text("KnowledgeCenter").font(.headline) } }
                        .accessibilityLabel("内容已隐藏")
                }
            }
            .onChange(of: phase) { _, next in
                if next == .active { workspace.foregrounded() } else if next == .background { workspace.background() }
            }
            .alert("操作未完成", isPresented: Binding(get: { workspace.error != nil }, set: { if !$0 { workspace.error = nil } })) {
                Button("知道了", role: .cancel) { workspace.error = nil }
            } message: { Text(workspace.error ?? "") }
            .environment(workspace)
            .environment(purchases)
            .task(id: workspace.accountScope) { await purchases.observe(workspace) }
        }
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
                VStack(alignment: .leading, spacing: 34) {
                    HStack(spacing: 12) { Emblem(); Text("KnowledgeCenter").font(.headline) }.padding(.top, 36)
                    VStack(alignment: .leading, spacing: 18) {
                        Eyebrow(text: "YOUR PERSONAL WORKSPACE")
                        Text("知识与生活，\n自有章法。").font(.largeTitle.weight(.semibold)).tracking(-1).fixedSize(horizontal: false, vertical: true)
                        Text("收藏每一个好想法，\n照顾每一件重要的小事。").font(.title3).foregroundStyle(.secondary).lineSpacing(5)
                    }
                    VStack(spacing: 16) {
                        VStack(spacing: 0) {
                            TextField("用户名", text: $username).textContentType(.username).textInputAutocapitalization(.never).autocorrectionDisabled().padding(18).focused($field, equals: "username").submitLabel(.next).onSubmit { field = "password" }.accessibilityIdentifier("login.username")
                            Divider().padding(.horizontal, 18)
                            HStack {
                                Group {
                                    if revealPassword { TextField("密码", text: $password) }
                                    else { SecureField("密码", text: $password) }
                                }.textContentType(registering ? .newPassword : .password).textInputAutocapitalization(.never).autocorrectionDisabled()
                                    .focused($field, equals: "password").submitLabel(.go).onSubmit { submit() }.accessibilityIdentifier("login.password")
                                Button(revealPassword ? "隐藏密码" : "显示密码", systemImage: revealPassword ? "eye.slash" : "eye") { revealPassword.toggle() }
                                    .labelStyle(.iconOnly).frame(minWidth: 44, minHeight: 44)
                            }.padding(.horizontal, 18).padding(.vertical, 5)
                        }.background(KC.card, in: .rect(cornerRadius: 22))
                        Button {
                            submit()
                        } label: {
                            HStack { Spacer(); if loading { ProgressView().tint(.white) } else { Text(registering ? "创建免费账户" : "登录工作台").fontWeight(.semibold); Image(systemName: "arrow.right") }; Spacer() }.padding(.vertical, 12)
                        }.buttonStyle(.glassProminent).disabled(loading || username.trimmingCharacters(in: .whitespaces).isEmpty || password.isEmpty || (registering && password.count < 12)).accessibilityIdentifier("login.submit")
                        Button(registering ? "已有账户，去登录" : "创建免费账户") { registering.toggle() }.font(.subheadline).frame(minHeight: 44)
                        if !registering, let recovery = try? APIClient.validateServer(server).appendingPathComponent("app/recover") { Link("忘记密码？", destination: recovery).font(.subheadline).frame(minHeight: 44) }
                        if registering { Text("密码至少 12 位。注册后即可使用免费套餐，服务是否开放注册由管理员设置。").font(.caption).foregroundStyle(.secondary) }
                        Button("体验演示工作台") { Task { await workspace.enterDemo() } }
                            .font(.subheadline.weight(.medium)).padding(10).accessibilityIdentifier("login.demo")
                    }
                    VStack(alignment: .leading, spacing: 12) {
                        Button { showServer.toggle() } label: { Label("服务器连接", systemImage: "server.rack").font(.footnote) }.foregroundStyle(.secondary)
                        if showServer {
                            TextField("https://kb.example.com", text: $server).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled().font(.footnote).padding(14).background(KC.card, in: .rect(cornerRadius: 14))
                        }
                        Text("登录会话由 iOS 钥匙串安全保管。密码不会保存在设备中。").font(.caption).foregroundStyle(.tertiary).lineSpacing(4)
                    }
                }.padding(.horizontal, 28).padding(.bottom, 40).frame(maxWidth: 520)
            }.frame(maxWidth: .infinity).background(KC.canvas)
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
            Tab("工作台", systemImage: "square.grid.2x2", value: 0) { HomeView() }
            Tab("知识库", systemImage: "books.vertical", value: 1) { KnowledgeView() }
            Tab("助手", systemImage: "sparkles", value: 2) { AssistantView() }
            Tab("待办", systemImage: "checkmark.circle", value: 3) { TodosView() }
            Tab("账本", systemImage: "chart.bar.xaxis", value: 4) { FinanceView() }
        }
        .tabViewStyle(.sidebarAdaptable)
        .tabBarMinimizeBehavior(.never)
        .task {
            if let i = ProcessInfo.processInfo.arguments.firstIndex(of: "--screen"), ProcessInfo.processInfo.arguments.count > i + 1 {
                tab = ["home": 0, "knowledge": 1, "assistant": 2, "todos": 3, "finance": 4][ProcessInfo.processInfo.arguments[i + 1]] ?? 0
            }
        }
    }
}
