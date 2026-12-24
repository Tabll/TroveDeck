import AVFoundation
import SwiftUI
import UniformTypeIdentifiers

struct SpeechInputView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    private let workspace: Workspace
    private let context: String
    @State private var speech: SpeechInput
    @State private var recorder = SpeechAudioRecorder()
    @State private var player = SpeechAudioPlayer()
    @State private var importing = false
    @State private var converting = false
    @State private var inserting = false
    @State private var confirmRecognition = false
    @State private var clearID: String?
    @State private var conversion: Task<Void, Never>?
    @State private var mediaGeneration = UUID()
    @FocusState private var transcriptFocused: Bool

    init(workspace: Workspace) {
        self.workspace = workspace; context = workspace.speechContext
        let context = workspace.speechContext
        _speech = State(initialValue: SpeechInput(service: workspace.isDemo ? workspace.demoSpeech : workspace.client,
            isCurrent: { [weak workspace] in workspace?.speechContext == context && workspace?.user != nil },
            unauthorized: { [weak workspace] in workspace?.expireSession() }))
    }
    private var busy: Bool { converting || inserting || recorder.phase != .idle || speech.phase == .recognizing || speech.querying || speech.loading }
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    if speech.loading && speech.connection == .null { ProgressView(tr("读取语音服务…")).frame(maxWidth: .infinity).padding(.vertical, 40) }
                    else if !speech.enabled { unavailable }
                    else {
                        HStack(alignment: .firstTextBaseline) {
                            Label(speech.connection["name"].string, systemImage: "waveform").font(.subheadline.weight(.medium))
                            Spacer()
                            Text(tr("最长 {0} 秒", speech.maximumSeconds)).font(.caption).foregroundStyle(.secondary)
                        }
                        if speech.phase == .idle { capture }
                        if let clip = speech.clip { preview(clip) }
                        if speech.phase == .ready { consent }
                        if speech.phase == .recognizing {
                            HStack(spacing: 12) { ProgressView(); VStack(alignment: .leading, spacing: 5) { Text(tr("正在识别…")).font(.headline); Text(tr("完成后可编辑文字。关闭不会撤回已提交的识别。")).font(.caption).foregroundStyle(.secondary) } }
                                .padding(20).frame(maxWidth: .infinity, alignment: .leading).background(KC.canvas, in: .rect(cornerRadius: 20))
                        }
                        if speech.phase == .pending || speech.phase == .result { result }
                        Text(speech.quotaDescription).font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("speech.quota")
                    }
                    if let message = speech.error ?? recorder.error { Label(message, systemImage: "exclamationmark.circle").font(.footnote).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("speech.error") }
                    recent
                    Text(tr("原音频仅用于本次识别，不另存至知识库。转写可在 1 小时内找回最近 5 条，插入后清除服务器文字缓存；用量记录会保留。"))
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }.padding(24).frame(maxWidth: 620).frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(KC.card)
            .navigationTitle(tr("语音输入")).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(tr("关闭"), systemImage: "xmark") { dismiss() }.labelStyle(.iconOnly).accessibilityIdentifier("speech.close") }
                ToolbarItem(placement: .topBarTrailing) {
                    if transcriptFocused {
                        Button(tr("完成编辑"), systemImage: "keyboard.chevron.compact.down") { transcriptFocused = false }.labelStyle(.iconOnly)
                    } else {
                        Button(tr("刷新语音状态"), systemImage: "arrow.clockwise") { Task { await speech.load() } }
                            .labelStyle(.iconOnly).disabled(busy || speech.phase != .idle)
                    }
                }
            }
            .alert(tr("将这段音频发送给语音识别服务？"), isPresented: $confirmRecognition) {
                Button(tr("确认识别（{0} 秒）", speech.clip?.reservedSeconds ?? 0)) { player.stop(); Task { await speech.recognize() } }.accessibilityIdentifier("speech.confirm")
                Button(tr("取消"), role: .cancel) { }
            } message: { Text(tr("发送给 {0}。按音频时长向上取整预占 {1} 秒；转写文字不会自动发送聊天。", speech.connection["name"].string, speech.clip?.reservedSeconds ?? 0)) }
            .confirmationDialog(tr("清除这段转写文字？"), isPresented: Binding(get: { clearID != nil }, set: { if !$0 { clearID = nil } }), titleVisibility: .visible) {
                if let id = clearID { Button(tr("清除文字"), role: .destructive) { Task { await speech.clear(id: id) }; clearID = nil } }
                Button(tr("取消"), role: .cancel) { clearID = nil }
            } message: { Text(tr("清除本人服务器文字缓存，用量记录仍保留。")) }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.audio], allowsMultipleSelection: false) { selection in
                guard case .success(let urls) = selection, let url = urls.first else { return }
                convert(url)
            }
            .task { await speech.load() }
            .onChange(of: recorder.revision) { _, _ in if let clip = recorder.takeClip() { speech.prepare(clip) } }
            .onChange(of: workspace.speechContext) { _, value in if value != context { cleanup(); dismiss() } }
            .onChange(of: scenePhase) { _, value in
                if value != .active { player.stop(); if recorder.phase == .recording { recorder.stop() } }
                if value == .background && recorder.phase == .permission { recorder.cancel() }
            }
            .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)) { _ in stopForInterruption() }
            .onReceive(NotificationCenter.default.publisher(for: AVAudioSession.routeChangeNotification)) { event in
                let reason = (event.userInfo?[AVAudioSessionRouteChangeReasonKey] as? NSNumber)?.uintValue
                // Activating our own play/record category must not stop a fresh capture.
                if reason == AVAudioSession.RouteChangeReason.oldDeviceUnavailable.rawValue
                    || reason == AVAudioSession.RouteChangeReason.newDeviceAvailable.rawValue { stopForInterruption() }
            }
            .onReceive(NotificationCenter.default.publisher(for: .AVAudioEngineConfigurationChange)) { _ in stopForInterruption() }
            .onDisappear { cleanup() }
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
    }
    private var unavailable: some View {
        VStack(spacing: 16) {
            Image(systemName: "mic.slash").font(.system(size: 38, weight: .light)).foregroundStyle(.secondary)
            Text(tr("语音服务尚未启用")).font(.headline)
            Text(tr("管理员配置语音识别并分配套餐时长后，就可以在这里录音或选择音频。你无需配置 API Key。")).font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
            if workspace.user?["is_admin"].bool == true || workspace.user?["admin"].bool == true {
                Link(tr("打开语音管理"), destination: URL(string: workspace.client.baseURL.absoluteString + "/app/admin#speech-settings")!)
            }
        }.frame(maxWidth: .infinity).padding(.vertical, 32)
    }
    private var capture: some View {
        VStack(spacing: 20) {
            Image(systemName: recorder.phase == .recording ? "waveform" : "mic")
                .font(.system(size: 36, weight: .light)).foregroundStyle(workspace.accent)
                .frame(width: 84, height: 84).background(workspace.accent.opacity(0.08), in: .circle)
                .symbolEffect(.variableColor, isActive: recorder.phase == .recording)
            Text(recorder.phase == .recording ? duration(recorder.elapsed) : recorder.phase == .permission ? tr("等待麦克风权限") : converting ? tr("正在本机处理…") : tr("把想法说出来"))
                .font(.title2.weight(.semibold)).monospacedDigit()
            Text(recorder.phase == .recording ? tr("切到后台或达到时长上限时自动停止。") : tr("录音或选择音频，试听并确认后才会上传。"))
                .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
            if recorder.phase == .recording {
                Button(tr("停止录音"), systemImage: "stop.fill") { recorder.stop() }.prominentAction().controlSize(.large)
            } else if recorder.phase == .permission {
                Button(tr("取消录音")) { recorder.cancel() }.buttonStyle(.glass)
            } else if converting { ProgressView() }
            else {
                if workspace.isDemo {
                    Button(tr("使用演示音频（2 秒）"), systemImage: "waveform") { do { speech.prepare(try .synthetic()) } catch { speech.error = error.localizedDescription } }
                        .prominentAction().controlSize(.large).disabled(busy).accessibilityIdentifier("speech.demo")
                } else {
                    Button(tr("开始录音"), systemImage: "mic.fill") { player.stop(); Task { await recorder.start(maximumSeconds: speech.maximumSeconds) } }
                        .prominentAction().controlSize(.large).disabled(busy || speech.remainingSeconds == 0).accessibilityIdentifier("speech.record")
                }
                Button(tr("选择音频文件"), systemImage: "waveform.badge.plus") { importing = true }
                    .buttonStyle(.plain).disabled(busy || speech.remainingSeconds == 0).accessibilityIdentifier("speech.file")
                Text(tr("WAV、M4A、MP3 等系统支持的音频 · 最大 8 MiB")).font(.caption2).foregroundStyle(.secondary)
            }
        }.frame(maxWidth: .infinity).padding(.vertical, 24)
    }
    private func preview(_ clip: SpeechClip) -> some View {
        HStack(spacing: 16) {
            Button { Task { do { try await player.toggle(clip) } catch { speech.error = tr("无法试听此音频。") } } } label: {
                Image(systemName: player.playing ? "pause.fill" : "play.fill").frame(width: 44, height: 44)
            }.buttonStyle(.glass).accessibilityLabel(player.playing ? tr("停止试听") : tr("试听音频")).disabled(busy)
            HStack(spacing: 2) {
                ForEach(Array(clip.waveform.enumerated()), id: \.offset) { _, peak in Capsule().fill(workspace.accent.opacity(0.7)).frame(maxWidth: .infinity).frame(height: max(4, pow(peak, 0.5) * 36)) }
            }.frame(height: 40).accessibilityHidden(true)
            Text(duration(clip.duration)).font(.subheadline.monospacedDigit()).foregroundStyle(.secondary)
        }.padding(18).background(KC.canvas, in: .rect(cornerRadius: 22))
    }
    private var consent: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(tr("本次预占 {0} 秒", speech.clip?.reservedSeconds ?? 0)).font(.subheadline.weight(.medium))
            Text(tr("识别服务由管理员统一提供。确认后上传这一段音频，聊天记录和其他资料不会随音频发送。")).font(.footnote).foregroundStyle(.secondary)
            Button { confirmRecognition = true } label: { Label(tr("识别为文字"), systemImage: "text.bubble").frame(maxWidth: .infinity).padding(.vertical, 8) }
                .prominentAction().disabled(!speech.canRecognize || busy).accessibilityIdentifier("speech.recognize")
            if !speech.canRecognize && !speech.loading { Text(tr("当前可用时长不足，需调整套餐额度或使用较短音频。")).font(.caption).foregroundStyle(.orange) }
            Button(tr("重新录音或选择文件")) { player.stop(); speech.reset() }.font(.footnote).frame(maxWidth: .infinity).disabled(busy)
        }
    }
    private var result: some View {
        @Bindable var speech = speech
        return VStack(alignment: .leading, spacing: 16) {
            if let notice = speech.notice { Text(notice).font(.footnote).foregroundStyle(.secondary) }
            if speech.charge["result_available"].bool {
                HStack { Text(tr("转写文字")).font(.headline); Spacer(); Text(tr("可以继续编辑")).font(.caption).foregroundStyle(.secondary) }
                TextEditor(text: $speech.text).focused($transcriptFocused).frame(minHeight: 150).padding(10).scrollContentBackground(.hidden)
                    .background(KC.canvas, in: .rect(cornerRadius: 16)).accessibilityLabel(tr("转写文字")).accessibilityIdentifier("speech.transcript")
                Button { insert() } label: { Label(tr("插入输入框"), systemImage: "text.insert").frame(maxWidth: .infinity).padding(.vertical, 8) }
                    .prominentAction().disabled(busy || speech.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || workspace.activeRun != nil)
                    .accessibilityIdentifier("speech.insert")
                Text(tr("插入后仍可修改，点击发送才会开始对话。")).font(.caption).foregroundStyle(.secondary)
            } else {
                Button(tr("查询本次结果"), systemImage: "arrow.clockwise") { Task { await speech.check() } }.buttonStyle(.glass).disabled(busy).accessibilityIdentifier("speech.check")
            }
            if speech.charge != .null {
                Text(speech.charge["state"].string == "reserved" || speech.charge["state"].string == "unknown"
                     ? tr("预占 {0} 秒 · 尚未结算", speech.charge["reserved_seconds"].int) : tr("已计入 {0} 秒", speech.charge["charged_seconds"].int))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Button(tr("使用另一段音频")) { player.stop(); speech.reset() }.font(.footnote).disabled(busy)
        }
    }
    private var recent: some View {
        DisclosureGroup(tr("最近识别结果与待核对请求")) {
            VStack(alignment: .leading, spacing: 16) {
                if speech.recent.isEmpty { Text(tr("暂无可找回的转写结果。")).font(.footnote).foregroundStyle(.secondary) }
                ForEach(speech.recent) { row in
                    HStack(spacing: 12) {
                        Button {
                            player.stop(); Task { await speech.check(id: row.id) }
                        } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                Text(row["state"].string == "unknown" ? tr("结果待核对") : row["state"].string == "reserved" ? tr("识别处理中") : tr("查看转写结果")).font(.subheadline)
                                Text(Display.timestamp(row["created_at"].string, timezone: workspace.timezone)).font(.caption2).foregroundStyle(.secondary)
                            }.frame(maxWidth: .infinity, alignment: .leading)
                        }.buttonStyle(.plain).disabled(busy)
                        if row["result_available"].bool {
                            Button(tr("清除转写"), systemImage: "trash") { clearID = row.id }.labelStyle(.iconOnly).foregroundStyle(.secondary).disabled(busy)
                        }
                    }
                }
            }.padding(.top, 16)
        }.font(.subheadline).accessibilityIdentifier("speech.recent")
    }
    private func duration(_ seconds: Double) -> String { String(format: "%02d:%02d", Int(ceil(seconds)) / 60, Int(ceil(seconds)) % 60) }
    private func convert(_ url: URL) {
        guard !busy, workspace.speechContext == context else { return }
        player.stop(); recorder.cancel(); speech.reset(); converting = true; mediaGeneration = UUID()
        let generation = mediaGeneration, maximum = speech.maximumSeconds
        conversion = Task {
            defer { if generation == mediaGeneration { converting = false } }
            do {
                let clip = try await SpeechAudioFile.load(url, maximumSeconds: maximum)
                guard !Task.isCancelled, generation == mediaGeneration, workspace.speechContext == context else { return }
                speech.prepare(clip)
            } catch is CancellationError { }
            catch { if generation == mediaGeneration { speech.error = tr("无法读取音频。{0}", error.localizedDescription) } }
        }
    }
    private func stopForInterruption() { player.stop(); if recorder.phase == .recording { recorder.stop() } }
    private func insert() {
        guard !busy else { return }
        do {
            let merged = try speech.inserting(into: workspace.draft)
            inserting = true; player.stop(); workspace.draft = merged
            let id = speech.requestID
            Task { await speech.clear(id: id); inserting = false; dismiss() }
        } catch { speech.error = error.localizedDescription }
    }
    private func cleanup() {
        mediaGeneration = UUID(); conversion?.cancel(); conversion = nil
        recorder.cancel(); player.stop(); speech.dispose()
    }
}
