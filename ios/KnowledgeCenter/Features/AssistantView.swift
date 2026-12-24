import ImageIO
import PhotosUI
import SwiftUI

struct AssistantView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.accessibilityReduceMotion) private var systemReduced
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.verticalSizeClass) private var verticalSize
    @AppStorage private var mark: AssistantMark
    @AppStorage private var layout: AssistantLayout
    @AppStorage private var reduced: Bool
    @State private var showHistory = false
    @State private var showSpeech = false
    @State private var showMotion = false
    @State private var showDetails = false
    @State private var inspectedID: String?
    @State private var photos: [PhotosPickerItem] = []
    @State private var uploading = false
    @FocusState private var focused: Bool
    @State private var following = true
    @State private var atBottom = true

    init(scope: String) {
        let key = AssistantLayout.preferenceKey(scope)
        _mark = AppStorage(wrappedValue: .bloom, key + ".mark")
        _layout = AppStorage(wrappedValue: .flow, key + ".layout")
        _reduced = AppStorage(wrappedValue: false, key + ".reduced")
    }

    private var style: AssistantStyle {
        let theme = workspace.user?["theme_color"].string.lowercased() ?? ""
        var tint = workspace.accent
        if ["", "#2d624c", "#2e6454", "#166953"].contains(theme) {
            if layout == .desk { tint = KC.pair(0x4056AD, 0xB2BEFF) }
            if layout == .quiet { tint = KC.pair(0x995235, 0xF2BFA1) }
        }
        return AssistantStyle(layout: layout, mark: mark, reduced: reduced || systemReduced, tint: tint)
    }

    private var inspected: JSONValue? {
        workspace.runs.first { $0.id == inspectedID } ?? workspace.runs.last
    }

    var body: some View {
        NavigationStack {
            GeometryReader { size in
                let wide = layout.showsColumn(width: size.size.width, largeText: typeSize.isAccessibilitySize)
                HStack(spacing: 0) {
                    VStack(spacing: 0) {
                        transcript(wide: wide)
                        composer(compact: focused && (size.size.height < 190 || verticalSize == .compact))
                    }.frame(maxWidth: .infinity)
                    if wide {
                        Divider()
                        TurnInspector(run: inspected)
                            .frame(width: min(420, size.size.width * 0.41))
                            .transition(.opacity)
                    }
                }.onChange(of: wide) { _, open in if open { showDetails = false } }
            }
            .background(KC.card)
            .navigationTitle(tr("智能助手")).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button(tr("对话记录"), systemImage: "clock.arrow.circlepath") { focused = false; showHistory = true }
                        .labelStyle(.iconOnly).disabled(workspace.busy || uploading)
                }
                ToolbarItem(placement: .principal) { modelMenu }
                ToolbarItem(placement: .topBarTrailing) {
                    Button(tr("新对话"), systemImage: "square.and.pencil") {
                        focused = false
                        workspace.newConversation()
                    }.labelStyle(.iconOnly).disabled(workspace.busy || uploading)
                }
            }
            .sheet(isPresented: $showHistory) { ConversationHistory() }
            .sheet(isPresented: $showSpeech) { SpeechInputView(workspace: workspace) }
            .sheet(isPresented: $showMotion) {
                MotionPicker(mark: $mark, reduced: $reduced)
                    .presentationDetents([.large]).presentationDragIndicator(.visible)
            }
            .sheet(isPresented: $showDetails) {
                NavigationStack {
                    TurnInspector(run: inspected)
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { showDetails = false } } }
                        .navigationBarTitleDisplayMode(.inline)
                }.presentationDetents([.medium, .large]).presentationDragIndicator(.visible)
            }
            .onChange(of: photos) { _, items in
                guard !items.isEmpty else { return }
                Task { await uploadPhotos(items); photos = [] }
            }
            .onChange(of: workspace.selectedModel) { _, _ in workspace.reasoning = "default" }
            .onChange(of: layout) { _, _ in inspectedID = nil }
            .sensoryFeedback(.selection, trigger: layout)
        }.environment(\.assistantStyle, style).tint(style.tint)
    }

    private func transcript(wide: Bool) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 22) {
                    Color.clear.frame(height: 0).id("top")
                    if workspace.runs.isEmpty { welcome }
                    ForEach(workspace.runs) { run in
                        AssistantTurn(run: run, inspect: {
                            inspectedID = run.id
                            if !wide { focused = false; showDetails = true }
                        }, onRead: { following = false })
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal, 18).padding(.bottom, 10)
                .frame(maxWidth: layout == .quiet ? 620 : 740).frame(maxWidth: .infinity)
            }
            .accessibilityIdentifier("assistant.transcript")
            .scrollDismissesKeyboard(.interactively)
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentSize.height - geometry.visibleRect.maxY < 62
            } action: { _, near in atBottom = near }
            .onScrollPhaseChange { _, next in
                if next == .interacting { following = false }
                if next == .idle && atBottom { following = true }
            }
            .onScrollGeometryChange(for: CGSize.self) { geometry in
                CGSize(width: geometry.containerSize.height, height: geometry.contentSize.height)
            } action: { _, _ in
                if following && !workspace.runs.isEmpty { proxy.scrollTo("bottom", anchor: .bottom) }
            }
            .onChange(of: workspace.currentConversation) { _, _ in following = true; inspectedID = nil }
            .onChange(of: workspace.runs.last?.id) { _, last in
                following = true
                inspectedID = nil
                proxy.scrollTo(last == nil ? "top" : "bottom", anchor: last == nil ? .top : .bottom)
            }
            if !atBottom && !following && !workspace.runs.isEmpty {
                Button(tr("回到最新"), systemImage: "arrow.down") {
                    following = true
                    withAnimation(style.transition) { proxy.scrollTo("bottom", anchor: .bottom) }
                }.font(.footnote.weight(.medium)).buttonStyle(.bordered).controlSize(.regular)
                    .frame(minHeight: 44).accessibilityIdentifier("assistant.latest")
            }
        }
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 19) {
            HStack(spacing: 10) {
                AgentMark(size: 30)
                Text("Trove").font(.headline)
                if workspace.isDemo { DemoBadge() }
            }
            Text(tr("今天想处理什么？")).font(.title.weight(.semibold)).tracking(-0.6)
            VStack(spacing: 0) {
                prompt(tr("整理最近的设计笔记"), icon: "doc.text.magnifyingglass", value: tr("帮我整理最近的设计笔记，提炼要点和下一步行动。"))
                Divider()
                prompt(tr("安排今天的待办"), icon: "checklist", value: tr("请查看我的待办，按优先级安排今天的计划。"))
                Divider()
                prompt(tr("回顾本月收支"), icon: "chart.bar", value: tr("按账本和币种分别总结本月收支，列出值得注意的变化。"))
            }
            if workspace.models.isEmpty { Label(tr("管理员配置模型后即可开始对话。"), systemImage: "info.circle").font(.footnote).foregroundStyle(KC.muted) }
        }.padding(.vertical, 8)
    }

    private func prompt(_ title: String, icon: String, value: String) -> some View {
        Button {
            workspace.draft += (workspace.draft.isEmpty ? "" : "\n") + value
            focused = true
        } label: {
            HStack(spacing: 12) {
                Image(systemName: icon).font(.system(size: 18, weight: .medium)).foregroundStyle(style.tint).frame(width: 22).accessibilityHidden(true)
                Text(title).foregroundStyle(.primary).multilineTextAlignment(.leading)
                Spacer(minLength: 4)
                Image(systemName: "arrow.up.left").font(.system(size: 14, weight: .medium)).foregroundStyle(KC.muted).accessibilityHidden(true)
            }.font(.subheadline.weight(.medium)).frame(minHeight: 54).padding(.vertical, typeSize.isAccessibilitySize ? 8 : 2).contentShape(Rectangle())
        }.buttonStyle(TouchStyle(reduced: style.reduced))
            .disabled(workspace.busy || workspace.draft.unicodeScalars.count + value.unicodeScalars.count + (workspace.draft.isEmpty ? 0 : 1) > 16_000)
    }

    private var modelMenu: some View {
        Menu {
            Picker(tr("对话布局"), selection: $layout) {
                ForEach(AssistantLayout.allCases, id: \.self) { choice in
                    Label(choice.title, systemImage: choice == .desk ? "rectangle.split.2x1" : choice == .quiet ? "text.alignleft" : "bubble.left.and.bubble.right")
                        .tag(choice)
                }
            }.pickerStyle(.inline)
            Section(tr("选择模型")) {
                ForEach(workspace.models) { model in
                    Button { workspace.selectedModel = model.id } label: {
                        Label(model["name"].string, systemImage: model.id == workspace.selectedModel ? "checkmark" : "circle")
                    }.disabled(workspace.activeRun != nil || uploading || workspace.busy)
                }
            }
            Section(tr("思考级别")) {
                ForEach(["default"] + workspace.model["reasoning_options"].array.map(\.string).filter { $0 != "default" }, id: \.self) { value in
                    Button { workspace.reasoning = value } label: {
                        Label(effort(value), systemImage: workspace.reasoning == value ? "checkmark" : "circle")
                    }.disabled(workspace.activeRun != nil || workspace.busy)
                }
            }
        } label: {
            VStack(spacing: 2) {
                HStack(spacing: 5) {
                    Text(workspace.model["name"].string.nonempty ?? tr("选择模型"))
                        .font(.subheadline.weight(.semibold)).lineLimit(1).truncationMode(.middle)
                    Image(systemName: "chevron.down").font(.caption2.weight(.semibold))
                }
                Text(layout.title + " · " + effort(workspace.reasoning)).font(.caption2).foregroundStyle(KC.muted).lineLimit(1)
            }.foregroundStyle(.primary).frame(minHeight: 44)
        }
        .accessibilityLabel(tr("模型与对话布局")).accessibilityIdentifier("assistant.options")
        .accessibilityValue("\(workspace.model["name"].string) · \(layout.title) · \(effort(workspace.reasoning))")
    }

    private var dismissKeyboard: some View {
        Button {
            focused = false
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        } label: {
            Image(systemName: "keyboard.chevron.compact.down")
                .font(.system(size: 18)).frame(width: 44, height: 44).foregroundStyle(KC.muted)
                .contentShape(Rectangle())
        }.buttonStyle(TouchStyle(reduced: style.reduced))
            .accessibilityLabel(tr("收起键盘")).accessibilityIdentifier("assistant.dismissKeyboard")
    }

    @ViewBuilder private var submitButton: some View {
        if workspace.activeRun != nil {
            Button { Task { await workspace.stop() } } label: {
                Image(systemName: "stop.fill").frame(width: 44, height: 44)
                    .foregroundStyle(style.tint).background(style.tint.opacity(0.12), in: Circle())
            }.accessibilityLabel(tr("停止回复")).disabled(workspace.busy)
        } else {
            let enabled = workspace.canSend && !uploading && (workspace.attachments.isEmpty || workspace.model["supports_images"].bool)
            Button {
                focused = false
                following = true
                Task { await workspace.send() }
            } label: {
                Image(systemName: "arrow.up").font(.system(size: 19, weight: .semibold))
                    .foregroundStyle(enabled ? KC.card : KC.muted).frame(width: 44, height: 44)
                    .background(enabled ? style.tint : KC.soft, in: Circle())
                    .animation(style.transition, value: enabled)
            }.disabled(!enabled).accessibilityLabel(tr("发送消息")).accessibilityIdentifier("assistant.send")
        }
    }

    private func composer(compact: Bool) -> some View {
        @Bindable var state = workspace
        let uploadSymbol = uploading ? "hourglass" : "plus"
        return VStack(spacing: 6) {
            if let notice = workspace.streamNotice, !compact {
                HStack { Text(notice).font(.caption); Spacer(); Button(tr("继续接收")) { if let run = workspace.activeRun { workspace.resumeStream(run.id) } }.font(.caption.weight(.semibold)) }.padding(12).background(KC.canvas, in: .rect(cornerRadius: 14))
            }
            VStack(alignment: .leading, spacing: 5) {
                if !workspace.attachments.isEmpty && !compact {
                    ScrollView(.horizontal) {
                        HStack(spacing: 10) {
                            ForEach(workspace.attachments) { image in
                                HStack(spacing: 7) {
                                    if let data = workspace.imagePreviews[image.id], let thumbnail = UIImage(data: data) { Image(uiImage: thumbnail).resizable().scaledToFill().frame(width: 50, height: 50).clipShape(.rect(cornerRadius: 9)) }
                                    else { Image(systemName: "photo") }
                                    Button { Task { await workspace.removeAttachment(image.id) } } label: {
                                        Image(systemName: "xmark.circle.fill").font(.title3)
                                            .frame(width: 44, height: 44).contentShape(Rectangle())
                                    }.accessibilityLabel(tr("移除图片")).disabled(workspace.busy || uploading)
                                }.font(.caption).padding(6).background(.quaternary, in: .rect(cornerRadius: 14))
                            }
                        }
                    }
                }
                HStack(spacing: 4) {
                    if focused && compact {
                        dismissKeyboard
                        if !workspace.attachments.isEmpty {
                            Text(tr("{0} 张图片", workspace.attachments.count)).font(.caption)
                        }
                    }
                    TextField(tr("发消息给 Trove…"), text: $state.draft, axis: .vertical)
                        .lineLimit(1...(compact ? 1 : typeSize.isAccessibilitySize ? 2 : 4))
                        .disabled(workspace.busy).font(.body).focused($focused)
                        .padding(.horizontal, 8).padding(.vertical, 6)
                        .accessibilityIdentifier("assistant.prompt")
                    if focused && !compact { dismissKeyboard }
                    if compact {
                        submitButton.buttonStyle(TouchStyle(reduced: style.reduced))
                    }
                }
                if !compact {
                    HStack(spacing: 2) {
                        PhotosPicker(selection: $photos, maxSelectionCount: max(1, 4 - workspace.attachments.count), matching: .images) {
                            Image(systemName: uploadSymbol).font(.system(size: 20, weight: .regular)).frame(width: 44, height: 44)
                        }.disabled(!workspace.model["supports_images"].bool || uploading || workspace.attachments.count >= 4 || workspace.activeRun != nil).accessibilityLabel(tr("添加图片"))
                        Menu {
                            Section(tr("工具范围")) {
                                ForEach([("knowledge", tr("知识库")), ("todos", tr("待办")), ("finance", tr("账本")), ("calendar", tr("日历")), ("secret_metadata", tr("凭据目录"))], id: \.0) { key, label in
                                    Button { if workspace.modules.contains(key) { workspace.modules.remove(key) } else { workspace.modules.insert(key) } } label: { Label(label, systemImage: workspace.modules.contains(key) ? "checkmark" : "circle") }
                                }
                            }
                            if !workspace.externalTools.isEmpty {
                                Section(tr("管理员提供的外部工具")) {
                                    ForEach(workspace.externalTools) { tool in
                                        Button { if workspace.selectedExternal.contains(tool.id) { workspace.selectedExternal.remove(tool.id) } else { workspace.selectedExternal.insert(tool.id) } } label: { Label(tool["name"].string, systemImage: workspace.selectedExternal.contains(tool.id) ? "checkmark" : "circle") }
                                    }
                                }
                            }
                            Text(tr("写入和外部工具操作始终需要审批。"))
                        } label: { Image(systemName: "slider.horizontal.3").font(.system(size: 17)).frame(width: 44, height: 44) }.accessibilityLabel(tr("选择工具范围"))
                        Button { focused = false; showMotion = true } label: {
                            AgentMark(size: 21).frame(width: 44, height: 44).contentShape(Rectangle())
                        }.accessibilityLabel(tr("选择思考动效")).accessibilityIdentifier("assistant.motion")
                        Spacer(minLength: 0)
                        Button { focused = false; showSpeech = true } label: {
                            Image(systemName: "mic").font(.system(size: 18)).frame(width: 44, height: 44)
                        }.disabled(workspace.activeRun != nil || uploading || workspace.busy).accessibilityLabel(tr("语音输入")).accessibilityIdentifier("assistant.speech")
                        submitButton
                    }.buttonStyle(TouchStyle(reduced: style.reduced)).foregroundStyle(KC.muted)
                }
                if workspace.draft.unicodeScalars.count >= 14000 {
                    Text(tr("{0} / 16000 字符", workspace.draft.unicodeScalars.count)).font(.caption).foregroundStyle(workspace.draft.unicodeScalars.count > 16000 ? Color.red : .secondary)
                }
                if !compact && !workspace.attachments.isEmpty && !workspace.model["supports_images"].bool { Text(tr("当前模型不支持图片，请切换模型或移除附件。")).font(.caption).foregroundStyle(.orange) }
            }.padding(compact ? 5 : 9)
                .background(KC.card, in: .rect(cornerRadius: 22))
                .overlay { RoundedRectangle(cornerRadius: 22).strokeBorder(focused ? style.tint : KC.line, lineWidth: 1) }
                .shadow(color: .black.opacity(0.055), radius: 10, y: 3)
                .animation(style.transition, value: focused)
            if !focused && !typeSize.isAccessibilitySize {
                Text(workspace.isDemo ? tr("本地合成演示 · 不调用真实 AI") : tr("AI 可能出错，请核对重要信息"))
                    .font(.caption2).foregroundStyle(KC.muted)
            }
        }.padding(.horizontal, 13).padding(.vertical, compact ? 2 : 7).frame(maxWidth: 740)
    }
    private func effort(_ key: String) -> String { ["default": tr("模型默认"), "none": tr("关闭思考"), "minimal": tr("最少"), "low": tr("低"), "medium": tr("中"), "high": tr("高"), "xhigh": tr("更高"), "max": tr("最高")][key] ?? key }
    private func uploadPhotos(_ items: [PhotosPickerItem]) async {
        uploading = true; defer { uploading = false }
        let ticket = workspace.speechContext
        await workspace.perform {
            guard workspace.model["supports_images"].bool else { throw ClientError.message(tr("此模型尚未启用图片支持")) }
            for item in items {
                guard let raw = try await item.loadTransferable(type: Data.self), raw.count <= 20 * 1024 * 1024,
                      let source = CGImageSourceCreateWithData(raw as CFData, nil),
                      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 1536, kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary),
                      let data = UIImage(cgImage: image).jpegData(compressionQuality: 0.85), data.count <= 5 * 1024 * 1024 else { throw ClientError.message(tr("无法读取图片，请选择较小的图片")) }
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
    @Environment(\.assistantStyle) private var style
    let run: JSONValue
    let inspect: () -> Void
    let onRead: () -> Void
    @State private var showUsage = false
    @State private var copied = false
    private var blocks: [JSONValue] { run["blocks"].array }
    var body: some View {
        let activity = AssistantActivity(run, paused: workspace.streamNotice != nil)
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .trailing, spacing: 10) {
                if !run["images"].array.isEmpty {
                    ScrollView(.horizontal) { HStack { ForEach(run["images"].array) { image in ProtectedImage(id: image.id) } } }
                        .defaultScrollAnchor(.trailing)
                }
                if let prompt = run["prompt"].string.nonempty {
                    HStack {
                        Spacer(minLength: 30)
                        Text(prompt).textSelection(.enabled).font(.body).lineSpacing(4)
                            .padding(.horizontal, 15).padding(.vertical, 11)
                            .background(style.tint.opacity(0.095), in: .rect(cornerRadius: 17))
                    }
                }
                Text(Display.timestamp(run["created_at"].string, timezone: workspace.timezone)).font(.caption2).foregroundStyle(KC.muted)
            }
            AssistantTrace(activity: activity, inline: style.layout != .desk, inspect: inspect, onRead: onRead)
            ForEach(Array(activity.answer.enumerated()), id: \.offset) { _, block in
                MarkdownView(text: AssistantReferences.readable(block["text"].string, sources: run["sources"].array))
            }
            if !run["sources"].array.isEmpty || !run["artifacts"].array.isEmpty {
                Button { onRead(); inspect() } label: {
                    Label(AssistantReferences.summary(run), systemImage: "text.book.closed")
                        .font(.footnote.weight(.medium)).frame(minHeight: 44)
                }.accessibilityIdentifier("assistant.evidence")
            }
            ForEach(blocks.filter { $0["kind"].string == "tool" && $0["state"].string == "pending" }) { tool in ApprovalCard(tool: tool, runID: run.id, onRead: onRead) }
            ForEach(blocks.filter { $0["kind"].string == "tool" && $0["state"].string == "unknown" }) { tool in
                VStack(alignment: .leading, spacing: 10) {
                    Label(tr("操作结果待核对"), systemImage: "exclamationmark.triangle").font(.headline)
                    Text(tr("{0}的结果尚未确认。请先检查实际记录，再决定下一步。", AssistantActivity.title(tool))).font(.subheadline)
                    ForEach(Array(tool["preview"]["targets"].array.enumerated()), id: \.offset) { _, target in
                        Text(target["title"].string.nonempty ?? target.id).font(.footnote)
                    }
                }.foregroundStyle(KC.warning).padding(18).background(KC.warning.opacity(0.07), in: .rect(cornerRadius: 20))
            }
            if let notice = run["notice"].string.nonempty { Text(serviceText(notice)).font(.footnote).foregroundStyle(KC.muted) }
            if let error = run["error"].string.nonempty { Label(serviceText(error), systemImage: "exclamationmark.circle").font(.footnote).foregroundStyle(.orange) }
            if !["queued", "running"].contains(run["state"].string) {
                HStack(spacing: 16) {
                    if let model = run["model"]["name"].string.nonempty ?? run["model"].string.nonempty {
                        Text(model).font(.caption).foregroundStyle(KC.muted).lineLimit(1)
                    }
                    if let label = ["canceled": tr("已停止"), "failed": tr("未完成"), "interrupted": tr("已中断"), "awaiting_approval": tr("等待审批")][run["state"].string] {
                        Text(label).font(.caption).foregroundStyle(KC.muted)
                    }
                    if !activity.answer.isEmpty {
                        Button {
                            let reply = activity.answer.map { $0["text"].string }.joined(separator: "\n\n")
                            UIPasteboard.general.setItems([[UIPasteboard.typeAutomatic: reply]], options: [.localOnly: true, .expirationDate: Date.now.addingTimeInterval(120)])
                            copied = true
                        } label: {
                            Image(systemName: copied ? "checkmark" : "square.on.square").frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                        }.accessibilityLabel(copied ? tr("已复制") : tr("复制回复"))
                        .task(id: copied) {
                            if copied {
                                try? await Task.sleep(for: .seconds(2))
                                if !Task.isCancelled { copied = false }
                            }
                        }
                    }
                    if !run["usage"].array.isEmpty {
                        Button { showUsage = true } label: { Image(systemName: "chart.donut").frame(minWidth: 44, minHeight: 44).contentShape(Rectangle()) }.accessibilityLabel(tr("查看已加载对话的 Token 用量"))
                            .sheet(isPresented: $showUsage) { UsageView(usage: workspace.runs.flatMap { $0["usage"].array }).presentationDetents([.medium, .large]).presentationDragIndicator(.visible) }
                    }
                    Spacer(minLength: 0)
                }.font(.caption).foregroundStyle(.secondary)
            }
        }.padding(.bottom, 4)
    }
}

struct ApprovalCard: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.assistantStyle) private var style
    let tool: JSONValue
    let runID: String
    let onRead: () -> Void
    @State private var argumentsOpen = false
    @State private var diffOpen = false
    private var preview: JSONValue { tool["preview"] }
    private var diff: JSONValue { preview["diff"] }
    private var destructive: Bool { ["kb_purge_document", "kb_purge_documents"].contains(tool["name"].string) }
    private var changes: [JSONValue] { diff["blocks"].array.filter { $0["kind"].string != "equal" } }
    private var renamed: Bool { diff["title"]["before"] != diff["title"]["after"] }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(tr("需要你的审批"), systemImage: "hand.raised").font(.headline)
            Text(AssistantActivity.title(tool)).font(.subheadline.weight(.semibold))
            if let summary = preview["summary"].string.nonempty, summary != AssistantActivity.title(tool) {
                Text(summary).font(.subheadline)
            }
            ForEach(Array(preview["targets"].array.enumerated()), id: \.offset) { _, target in
                Label(target["title"].string.nonempty ?? target.id, systemImage: "scope")
                    .font(.footnote).textSelection(.enabled)
            }
            if let risk = preview["risk"].string.nonempty {
                Text(serviceText(risk)).font(.footnote).foregroundStyle(KC.warning).fixedSize(horizontal: false, vertical: true)
            }
            if renamed || !changes.isEmpty || diff["images_changed"].bool {
                DisclosureGroup(tr("查看修改差异"), isExpanded: $diffOpen) {
                    VStack(alignment: .leading, spacing: 5) {
                        if renamed { Text(diff["title"]["before"].string + " → " + diff["title"]["after"].string) }
                        if diff["images_changed"].bool { Text(tr("图片也有变化，请核对原文。")) }
                        ForEach(Array(changes.enumerated()), id: \.offset) { _, block in
                            ForEach(Array(block["before"].array.enumerated()), id: \.offset) { _, line in
                                Text("− " + line.string).foregroundStyle(.red)
                            }
                            ForEach(Array(block["after"].array.enumerated()), id: \.offset) { _, line in
                                Text("+ " + line.string).foregroundStyle(style.tint)
                            }
                        }
                    }.font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading).padding(.top, 6)
                }.font(.subheadline).frame(minHeight: 44)
            }
            DisclosureGroup(tr("查看具体操作"), isExpanded: $argumentsOpen) {
                Text(tool["arguments"].pretty).font(.system(.footnote, design: .monospaced))
                    .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(.top, 6)
            }.font(.subheadline).frame(minHeight: 44)
            if let expires = tool["approval_expires_at"].string.nonempty {
                Text(tr("本次授权有效至 ") + Display.timestamp(expires, timezone: workspace.timezone))
                    .font(.caption).foregroundStyle(KC.muted)
            }
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 14) { actions }.fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 10) { actions }
            }.disabled(workspace.busy)
        }
        .padding(17).frame(maxWidth: .infinity, alignment: .leading)
        .background(style.tint.opacity(0.06), in: .rect(cornerRadius: 18))
        .overlay { RoundedRectangle(cornerRadius: 18).stroke(style.tint.opacity(0.16)) }
        .onChange(of: argumentsOpen) { _, _ in onRead() }
        .onChange(of: diffOpen) { _, _ in onRead() }
    }

    @ViewBuilder private var actions: some View {
        Button(tr("拒绝"), role: .cancel) {
            Task { await workspace.approve(tool, allow: false, runID: runID) }
        }.buttonStyle(.glass).frame(minHeight: 44)
        Button(destructive ? tr("允许彻底删除") : tr("允许本次操作"), role: destructive ? .destructive : nil) {
            Task { await workspace.approve(tool, allow: true, runID: runID) }
        }.prominentAction().tint(destructive ? KC.destructive : style.tint).frame(minHeight: 44)
    }
}

struct UsageView: View {
    let usage: [JSONValue]
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text(tr("已加载对话的 Token 用量")).font(.headline)
                ForEach([("input_tokens", tr("输入")), ("output_tokens", tr("输出")), ("cache_read_tokens", tr("缓存读取")), ("cache_write_tokens", tr("缓存写入")), ("reasoning_tokens", tr("思考")), ("total_tokens", tr("合计"))], id: \.0) { key, label in
                    LabeledContent(label) { Text(AssistantUsage.total(usage, key: key)).monospacedDigit() }
                }
                Text(usage.contains { !$0["complete"].bool } ? tr("部分用量未完整返回，以供应商账单为准。") : tr("缓存与思考用量不重复计入合计。"))
                    .font(.footnote).foregroundStyle(KC.muted)
            }.font(.subheadline).padding(24).frame(maxWidth: 520)
        }.background(KC.card)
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
            }.overlay { if workspace.conversations.isEmpty { EmptyState(symbol: "bubble.left.and.bubble.right", title: tr("还没有对话"), message: tr("从一个问题开始，记录会保存在这里。")) } }
                .navigationTitle(tr("对话记录")).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { dismiss() } } }.task { await workspace.loadHistory() }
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
