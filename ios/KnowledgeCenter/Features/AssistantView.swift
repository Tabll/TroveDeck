import ImageIO
import PhotosUI
import SwiftUI

struct AssistantView: View {
    @Environment(Workspace.self) private var workspace
    @State private var showHistory = false
    @State private var showSpeech = false
    @State private var photos: [PhotosPickerItem] = []
    @State private var uploading = false
    @FocusState private var focused: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var following = true
    @State private var atBottom = true
    var body: some View {
        @Bindable var state = workspace
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 32) {
                        Color.clear.frame(height: 0).id("top")
                        if workspace.runs.isEmpty { welcome }
                        ForEach(workspace.runs) { run in AssistantTurn(run: run) }
                        Color.clear.frame(height: 1).id("bottom")
                    }.padding(.horizontal, 22).padding(.top, 24).padding(.bottom, 20).frame(maxWidth: 800).frame(maxWidth: .infinity)
                }
                .accessibilityIdentifier("assistant.transcript")
                .scrollDismissesKeyboard(.interactively)
                .onScrollGeometryChange(for: Bool.self) { geometry in
                    geometry.contentSize.height - geometry.visibleRect.maxY < 90
                } action: { _, near in atBottom = near }
                .onScrollPhaseChange { _, next in
                    if next == .interacting { following = false }
                    if next == .idle && atBottom { following = true }
                }
                .onScrollGeometryChange(for: CGFloat.self) { $0.contentSize.height } action: { _, _ in
                    if following && !workspace.runs.isEmpty { proxy.scrollTo("bottom", anchor: .bottom) }
                }
                .onChange(of: workspace.currentConversation) { _, _ in following = true }
                .onChange(of: workspace.runs.last?.id) { _, last in
                    following = true
                    proxy.scrollTo(last == nil ? "top" : "bottom", anchor: last == nil ? .top : .bottom)
                }
                .overlay(alignment: .bottom) {
                    if !atBottom && !following && !workspace.runs.isEmpty {
                        Button("回到最新", systemImage: "arrow.down") {
                            following = true
                            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) { proxy.scrollTo("bottom", anchor: .bottom) }
                        }.font(.caption.weight(.medium)).buttonStyle(.glass).padding(.bottom, 10).accessibilityIdentifier("assistant.latest")
                    }
                }
                .safeAreaInset(edge: .bottom, spacing: 0) { composer }
            }
            .background(KC.card)
            .navigationTitle("助手").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("对话记录", systemImage: "clock.arrow.circlepath") { showHistory = true }.labelStyle(.iconOnly) }
                ToolbarItem(placement: .topBarTrailing) { Button("新对话", systemImage: "square.and.pencil") { workspace.newConversation() }.labelStyle(.iconOnly).disabled(workspace.busy) }
                if focused { ToolbarItem(placement: .keyboard) { Button("收起键盘", systemImage: "keyboard.chevron.compact.down") { focused = false } } }
                if workspace.isDemo { ToolbarItem(placement: .principal) { DemoBadge() } }
            }.sheet(isPresented: $showHistory) { ConversationHistory() }
            .sheet(isPresented: $showSpeech) { SpeechInputView(workspace: workspace) }
            .onChange(of: photos) { _, items in Task { await uploadPhotos(items); photos = [] } }
            .onChange(of: workspace.selectedModel) { _, _ in
                workspace.reasoning = "default"
                // Unsaved images are not silently sent to a model that cannot see them.
            }
        }
    }
    private var welcome: some View {
        VStack(alignment: .leading, spacing: 24) {
            Image(systemName: "sparkles").font(.system(size: 34, weight: .light)).foregroundStyle(workspace.accent).padding(.top, 50)
            VStack(alignment: .leading, spacing: 14) {
                Text("从一个好问题开始。").font(.title.weight(.semibold)).tracking(-0.8)
                Text("连接你的知识，\n一起把想法变成下一步。").font(.title3).foregroundStyle(.secondary).lineSpacing(5)
            }
            VStack(spacing: 12) {
                prompt("整理最近的设计笔记", detail: "提炼重点，连接想法", icon: "doc.text.magnifyingglass", value: "帮我整理最近的设计笔记，给我一些行动建议。")
                prompt("为今天排一个轻量计划", detail: "从最重要的事情开始", icon: "checklist", value: "看看我的待办，帮我安排今天的重点。")
                prompt("读懂一张图片", detail: "上传图片，继续聊聊", icon: "photo", value: "")
            }.padding(.top, 14)
            if workspace.models.isEmpty { Label("管理员配置模型后即可开始对话。", systemImage: "info.circle").font(.footnote).foregroundStyle(.secondary) }
        }.frame(maxWidth: .infinity, alignment: .leading).padding(.bottom, 35)
    }
    private func prompt(_ title: String, detail: String, icon: String, value: String) -> some View {
        Button { workspace.draft = value; focused = true } label: {
            HStack(spacing: 14) { Image(systemName: icon).font(.title3).foregroundStyle(workspace.accent).frame(width: 28); VStack(alignment: .leading, spacing: 5) { Text(title).font(.subheadline.weight(.medium)).foregroundStyle(.primary); Text(detail).font(.caption).foregroundStyle(.secondary) }; Spacer(); Image(systemName: "arrow.up.left").font(.caption).foregroundStyle(.tertiary) }
                .padding(17).background(KC.canvas.opacity(0.8), in: .rect(cornerRadius: 19))
        }.buttonStyle(.plain)
    }
    private var composer: some View {
        @Bindable var state = workspace
        let uploadSymbol = uploading ? "hourglass" : "plus"
        return VStack(spacing: 10) {
            if let notice = workspace.streamNotice {
                HStack { Text(notice).font(.caption); Spacer(); Button("继续接收") { if let run = workspace.activeRun { workspace.resumeStream(run.id) } }.font(.caption.weight(.semibold)) }.padding(12).background(KC.canvas, in: .rect(cornerRadius: 14))
            }
            VStack(alignment: .leading, spacing: 10) {
                if !workspace.attachments.isEmpty {
                    ScrollView(.horizontal) {
                        HStack(spacing: 10) {
                            ForEach(workspace.attachments) { image in
                                HStack(spacing: 7) {
                                    if let data = workspace.imagePreviews[image.id], let thumbnail = UIImage(data: data) { Image(uiImage: thumbnail).resizable().scaledToFill().frame(width: 50, height: 50).clipShape(.rect(cornerRadius: 9)) }
                                    else { Image(systemName: "photo") }
                                    Button("移除", systemImage: "xmark.circle.fill") { Task { await workspace.removeAttachment(image.id) } }.labelStyle(.iconOnly)
                                }.font(.caption).padding(6).background(.quaternary, in: .rect(cornerRadius: 14))
                            }
                        }
                    }
                }
                TextField("向助手提问，或分享一个想法…", text: $state.draft, axis: .vertical)
                    .lineLimit(1...5).disabled(workspace.busy).font(.body).focused($focused).padding(.horizontal, 3).padding(.top, 7).accessibilityIdentifier("assistant.prompt")
                HStack(spacing: 7) {
                    PhotosPicker(selection: $photos, maxSelectionCount: max(1, 4 - workspace.attachments.count), matching: .images) {
                        Image(systemName: uploadSymbol).font(.system(size: 20, weight: .regular)).frame(width: 44, height: 44)
                    }.disabled(!workspace.model["supports_images"].bool || uploading || workspace.attachments.count >= 4 || workspace.activeRun != nil).accessibilityLabel("添加图片")
                    Menu {
                        Section("工具范围") {
                            ForEach([("knowledge", "知识库"), ("todos", "待办"), ("finance", "账本"), ("calendar", "日历"), ("secret_metadata", "凭据目录")], id: \.0) { key, label in
                                Button { if workspace.modules.contains(key) { workspace.modules.remove(key) } else { workspace.modules.insert(key) } } label: { Label(label, systemImage: workspace.modules.contains(key) ? "checkmark" : "circle") }
                            }
                            if workspace.webAvailable {
                                Button { if workspace.modules.contains("web") { workspace.modules.remove("web") } else { workspace.modules.insert("web") } } label: { Label("联网搜索与网页读取", systemImage: workspace.modules.contains("web") ? "checkmark" : "circle") }
                            }
                        }
                        if !workspace.externalTools.isEmpty {
                            Section("管理员提供的外部工具") {
                                ForEach(workspace.externalTools) { tool in
                                    Button { if workspace.selectedExternal.contains(tool.id) { workspace.selectedExternal.remove(tool.id) } else { workspace.selectedExternal.insert(tool.id) } } label: { Label(tool["name"].string, systemImage: workspace.selectedExternal.contains(tool.id) ? "checkmark" : "circle") }
                                }
                            }
                        }
                        Text("写入和外部工具操作始终需要审批。")
                    } label: { Image(systemName: "slider.horizontal.3").font(.system(size: 17)).frame(width: 44, height: 44) }.accessibilityLabel("选择工具范围")
                    Spacer(minLength: 0)
                    Menu {
                        Section("选择模型") {
                            ForEach(workspace.models) { model in Button { workspace.selectedModel = model.id } label: { Label(model["name"].string, systemImage: model.id == workspace.selectedModel ? "checkmark" : "circle") } }
                        }
                        Section("思考级别") {
                            Button("模型默认") { workspace.reasoning = "default" }
                            ForEach(workspace.model["reasoning_options"].array.map(\.string).filter { $0 != "default" }, id: \.self) { value in Button(effort(value)) { workspace.reasoning = value } }
                        }
                    } label: {
                        HStack(spacing: 5) { Text(workspace.model["name"].string.nonempty ?? "选择模型").lineLimit(1); if workspace.reasoning != "default" { Text(effort(workspace.reasoning)).foregroundStyle(.secondary) }; Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)) }.font(.caption.weight(.medium)).foregroundStyle(.primary).padding(.horizontal, 5).frame(minHeight: 44).layoutPriority(-1)
                    }.disabled(workspace.activeRun != nil).accessibilityLabel("模型与思考级别").accessibilityValue("\(workspace.model["name"].string) · \(effort(workspace.reasoning))")
                    Button { focused = false; showSpeech = true } label: {
                        Image(systemName: "mic").font(.system(size: 18)).frame(width: 44, height: 44)
                    }.disabled(workspace.activeRun != nil || uploading || workspace.busy).accessibilityLabel("语音输入").accessibilityIdentifier("assistant.speech")
                    if workspace.activeRun != nil {
                        Button { Task { await workspace.stop() } } label: { Image(systemName: "stop.fill").font(.system(size: 14)).frame(width: 44, height: 44) }.buttonStyle(.glass).accessibilityLabel("停止回复")
                    } else {
                        Button { focused = false; following = true; Task { await workspace.send() } } label: { Image(systemName: "arrow.up").font(.system(size: 19, weight: .semibold)).frame(width: 44, height: 44) }.buttonStyle(.glassProminent).disabled(!workspace.canSend || uploading || (!workspace.attachments.isEmpty && !workspace.model["supports_images"].bool)).accessibilityLabel("发送消息").accessibilityIdentifier("assistant.send")
                    }
                }.foregroundStyle(.secondary)
                if workspace.draft.unicodeScalars.count >= 14000 {
                    Text("\(workspace.draft.unicodeScalars.count) / 16000 字符").font(.caption).foregroundStyle(workspace.draft.unicodeScalars.count > 16000 ? Color.red : .secondary)
                }
                if !workspace.attachments.isEmpty && !workspace.model["supports_images"].bool { Text("当前模型不支持图片，请切换模型或移除附件。").font(.caption).foregroundStyle(.orange) }
            }.padding(12).glassEffect(.regular, in: .rect(cornerRadius: 28))
            Text(workspace.isDemo ? "本地合成演示 · 不调用真实 AI" : "AI 可能出错，请核对重要信息。")
                .font(.system(size: 10)).foregroundStyle(.tertiary)
        }.padding(.horizontal, 16).padding(.top, 10).padding(.bottom, 8)
    }
    private func effort(_ key: String) -> String { ["none": "关闭", "minimal": "最少", "low": "低", "medium": "中", "high": "高", "xhigh": "更高", "max": "最高"][key] ?? key }
    private func uploadPhotos(_ items: [PhotosPickerItem]) async {
        uploading = true; defer { uploading = false }
        let ticket = workspace.speechContext
        await workspace.perform {
            guard workspace.model["supports_images"].bool else { throw ClientError.message("此模型尚未启用图片支持") }
            for item in items {
                guard let raw = try await item.loadTransferable(type: Data.self), raw.count <= 20 * 1024 * 1024,
                      let source = CGImageSourceCreateWithData(raw as CFData, nil),
                      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 1536, kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary),
                      let data = UIImage(cgImage: image).jpegData(compressionQuality: 0.85), data.count <= 5 * 1024 * 1024 else { throw ClientError.message("无法读取图片，请选择较小的图片") }
                guard ticket == workspace.speechContext else { return }
                let id = UUID().uuidString.lowercased()
                let attachment: JSONValue
                if workspace.isDemo { attachment = ["id": .string(id), "name": "图片.jpg"] }
                else { attachment = try await workspace.client.upload("assistant/images/" + id, data: data, type: "image/jpeg", filename: "图片.jpg", multipart: false) }
                guard ticket == workspace.speechContext else { return }
                workspace.attachments.append(attachment)
                workspace.imagePreviews[attachment.id] = data
            }
        }
    }
}

struct AssistantTurn: View {
    @Environment(Workspace.self) private var workspace
    let run: JSONValue
    @State private var showUsage = false
    @State private var copied = false
    private var blocks: [JSONValue] { run["blocks"].array }
    var body: some View {
        VStack(alignment: .leading, spacing: 25) {
            VStack(alignment: .trailing, spacing: 10) {
                if !run["images"].array.isEmpty { HStack { Spacer(); ForEach(run["images"].array) { image in ProtectedImage(id: image.id) } } }
                HStack { Spacer(minLength: 36); Text(run["prompt"].string).font(.body).lineSpacing(5).padding(.horizontal, 18).padding(.vertical, 14).background(KC.canvas, in: .rect(cornerRadius: 23)) }
                Text(Display.timestamp(run["created_at"].string, timezone: workspace.timezone)).font(.system(size: 10)).foregroundStyle(.tertiary)
            }
            if !blocks.filter({ $0["kind"].string != "text" && $0["state"].string != "pending" }).isEmpty {
                DisclosureGroup {
                    VStack(alignment: .leading, spacing: 12) {
                        ForEach(Array(blocks.filter { $0["kind"].string != "text" && $0["state"].string != "pending" }.enumerated()), id: \.offset) { _, block in
                            if block["kind"].string == "tool" {
                                let title = block["preview"]["label"].string.nonempty ?? block["preview"]["summary"].string.nonempty ?? block["name"].string
                                let risk = block["preview"]["risk"].string
                                Label(title, systemImage: "wrench.and.screwdriver").font(.caption)
                                if !risk.isEmpty { Text(risk).font(.caption2) }
                            }
                            else { Text(block["text"].string).font(.subheadline).textSelection(.enabled) }
                        }
                    }.foregroundStyle(.secondary).padding(.top, 10)
                } label: { Label(run["state"].string == "running" ? "正在思考与处理" : "思考与工具记录", systemImage: "sparkle").font(.caption).foregroundStyle(.secondary) }
            }
            ForEach(Array(blocks.filter { $0["kind"].string == "text" }.enumerated()), id: \.offset) { _, block in MarkdownView(text: block["text"].string) }
            ForEach(blocks.filter { $0["kind"].string == "tool" && $0["state"].string == "pending" }) { tool in ApprovalCard(tool: tool, runID: run.id) }
            ForEach(blocks.filter { $0["kind"].string == "tool" && $0["state"].string == "unknown" }) { tool in
                VStack(alignment: .leading, spacing: 10) {
                    Label("操作结果待核对", systemImage: "exclamationmark.triangle").font(.headline)
                    Text("\(tool["name"].string) 的结果尚未确认。请先检查实际记录，再决定下一步。").font(.subheadline)
                }.foregroundStyle(.orange).padding(18).background(Color.orange.opacity(0.07), in: .rect(cornerRadius: 20))
            }
            if ["queued", "running"].contains(run["state"].string) && blocks.isEmpty { HStack(spacing: 9) { ProgressView().controlSize(.small); Text("正在连接你的知识…").font(.caption).foregroundStyle(.secondary) } }
            if let error = run["error"].string.nonempty { Label(error, systemImage: "exclamationmark.circle").font(.footnote).foregroundStyle(.orange) }
            if !["queued", "running"].contains(run["state"].string) {
                HStack(spacing: 16) {
                    Text(run["model"]["name"].string.nonempty ?? run["model"].string).font(.system(size: 10)).foregroundStyle(.tertiary).lineLimit(1)
                    if let label = ["canceled": "已停止", "failed": "未完成", "interrupted": "已中断", "awaiting_approval": "等待审批"][run["state"].string] { Text(label).font(.system(size: 10)).foregroundStyle(.secondary) }
                    Button {
                        UIPasteboard.general.setItems([[UIPasteboard.typeAutomatic: blocks.filter { $0["kind"].string == "text" }.map { $0["text"].string }.joined(separator: "\n\n")]], options: [.localOnly: true, .expirationDate: Date.now.addingTimeInterval(120)])
                        copied = true
                    } label: { Image(systemName: copied ? "checkmark" : "square.on.square") }.frame(minWidth: 44, minHeight: 44).accessibilityLabel("复制回复")
                    if !run["usage"].array.isEmpty {
                        Button { showUsage = true } label: { Image(systemName: "chart.donut").frame(minWidth: 44, minHeight: 44) }.accessibilityLabel("查看已加载对话的 Token 用量")
                            .sheet(isPresented: $showUsage) { UsageView(usage: workspace.runs.flatMap { $0["usage"].array }).padding(24).presentationDetents([.medium, .large]).presentationDragIndicator(.visible) }
                    }
                    Spacer(minLength: 0)
                }.font(.caption).foregroundStyle(.secondary)
            }
        }.padding(.bottom, 16)
    }
    private var tokenLabel: String {
        let known = run["usage"].array.filter { $0["total_tokens"] != .null }
        guard !known.isEmpty else { return "用量未提供" }
        let total = known.reduce(0) { $0 + $1["total_tokens"].int }
        let partial = known.count != run["usage"].array.count || run["usage"].array.contains { !$0["complete"].bool }
        return "\(total) tokens" + (partial ? " · 未完整" : "")
    }
}

struct ApprovalCard: View {
    @Environment(Workspace.self) private var workspace
    let tool: JSONValue
    let runID: String
    private var title: String {
        tool["preview"]["label"].string.nonempty
            ?? tool["preview"]["summary"].string.nonempty
            ?? tool["name"].string
    }
    private var risk: String { tool["preview"]["risk"].string }
    private var targets: [JSONValue] { tool["preview"]["targets"].array }
    private var diffBlocks: [JSONValue] {
        tool["preview"]["diff"]["blocks"].array.filter { $0["kind"].string != "equal" }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("需要你的审批", systemImage: "hand.raised").font(.headline)
            Text(title).font(.subheadline.weight(.medium))
            if !risk.isEmpty {
                Text(risk).font(.footnote).foregroundStyle(.secondary)
            }
            if !targets.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(targets.enumerated()), id: \.offset) { _, target in
                        Text("• \(target["title"].string.nonempty ?? target.id)")
                            .font(.caption).foregroundStyle(.primary)
                    }
                }
            }
            if !diffBlocks.isEmpty {
                DisclosureGroup("查看修改差异") {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(Array(diffBlocks.prefix(12).enumerated()), id: \.offset) { _, block in
                            ForEach(Array(block["before"].array.enumerated()), id: \.offset) { _, line in
                                Text("− \(line.string)").font(.system(.caption2, design: .monospaced)).foregroundStyle(.red)
                            }
                            ForEach(Array(block["after"].array.enumerated()), id: \.offset) { _, line in
                                Text("+ \(line.string)").font(.system(.caption2, design: .monospaced)).foregroundStyle(.green)
                            }
                        }
                    }.padding(.top, 6)
                }.font(.caption)
            }
            if let expires = tool["approval_expires_at"].string.nonempty {
                Text("仅允许这一次操作 · 有效期至 \(Display.timestamp(expires, timezone: workspace.timezone))")
                    .font(.caption2).foregroundStyle(.secondary)
            }
            DisclosureGroup("查看具体操作") { Text(tool["arguments"].pretty).font(.system(.caption, design: .monospaced)).textSelection(.enabled).padding(.top, 8) }.font(.caption)
            HStack(spacing: 14) {
                Button("拒绝", role: .cancel) { Task { await workspace.approve(tool, allow: false, runID: runID) } }.buttonStyle(.glass)
                Button(tool["name"].string.contains("purge") ? "允许彻底删除" : "允许本次操作") { Task { await workspace.approve(tool, allow: true, runID: runID) } }.buttonStyle(.glassProminent)
            }.disabled(workspace.busy)
        }.padding(20).frame(maxWidth: .infinity, alignment: .leading).background(workspace.accent.opacity(0.06), in: .rect(cornerRadius: 22))
    }
}

struct UsageView: View {
    let usage: [JSONValue]
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            Text("已加载对话的 Token 用量").font(.headline)
            ForEach([("input_tokens", "输入"), ("output_tokens", "输出"), ("cache_read_tokens", "缓存读取"), ("cache_write_tokens", "缓存写入"), ("reasoning_tokens", "思考"), ("total_tokens", "合计")], id: \.0) { key, label in
                HStack { Text(label).foregroundStyle(.secondary); Spacer(); Text(usage.allSatisfy { $0[key] == .null } ? "未提供" : String(usage.reduce(0) { $0 + $1[key].int })).monospacedDigit() }
            }
            if usage.contains(where: { !$0["complete"].bool }) { Text("部分用量未完整返回，以供应商账单为准。").font(.caption).foregroundStyle(.secondary) }
        }.font(.subheadline).padding(24).frame(width: 270)
    }
}

struct ProtectedImage: View {
    @Environment(Workspace.self) private var workspace
    let id: String
    @State private var image: UIImage?
    var body: some View {
        Group { if let image { Image(uiImage: image).resizable().scaledToFit() } else { Image(systemName: "photo").font(.largeTitle).foregroundStyle(.secondary) } }
            .frame(width: 150, height: 120).background(KC.canvas, in: .rect(cornerRadius: 18)).clipShape(.rect(cornerRadius: 18))
            .task {
                if let data = workspace.imagePreviews[id] { image = UIImage(data: data); return }
                guard !workspace.isDemo else { return }; image = try? await workspace.client.image(id)
            }
    }
}

struct ConversationHistory: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            List(workspace.conversations) { conversation in
                Button { Task { await workspace.openConversation(conversation); dismiss() } } label: {
                    HStack(spacing: 13) { Image(systemName: "bubble").foregroundStyle(workspace.accent); VStack(alignment: .leading, spacing: 7) { Text(conversation["title"].string).font(.body.weight(.medium)).foregroundStyle(.primary); Text(Display.timestamp(conversation["updated_at"].string)).font(.caption).foregroundStyle(.secondary) } }.padding(.vertical, 10)
                }
            }.overlay { if workspace.conversations.isEmpty { EmptyState(symbol: "bubble.left.and.bubble.right", title: "还没有对话", message: "从一个问题开始，记录会保存在这里。") } }
                .navigationTitle("对话记录").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } } }.task { await workspace.loadHistory() }
        }
    }
}

extension JSONValue {
    var pretty: String { let e = JSONEncoder(); e.outputFormatting = [.prettyPrinted, .sortedKeys]; return (try? String(decoding: e.encode(self), as: UTF8.self)) ?? "" }
}

extension APIClient {
    func image(_ id: String) async throws -> UIImage? {
        guard let data = try await imageData(id) else { return nil }
        return UIImage(data: data)
    }
}
