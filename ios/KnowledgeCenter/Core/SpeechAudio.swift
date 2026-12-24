import AVFoundation
import Foundation
import Observation

/// Used by both streaming microphone capture and chunked file decoding.
/// The audio render callback owns no UI state; the lock also fences stop/cancel.
final class SpeechPCMConverter: @unchecked Sendable {
    private let lock = NSLock()
    private let converter: AVAudioConverter
    private let output: AVAudioPCMBuffer
    private let maximumFrames: Int
    private var pcm = Data()
    private var sealed = false
    private var failure: String?

    init(format: AVAudioFormat, maximumSeconds: Int) throws {
        guard (1...120).contains(maximumSeconds), format.sampleRate.isFinite,
              (8_000...192_000).contains(format.sampleRate), (1...8).contains(format.channelCount),
              let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16_000, channels: 1, interleaved: false),
              let converter = AVAudioConverter(from: format, to: target),
              let buffer = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: 4096) else {
            throw ClientError.message(tr("无法转换此音频格式，请选择 WAV、M4A 或 MP3 音频。"))
        }
        self.converter = converter; output = buffer; maximumFrames = maximumSeconds * 16_000
        converter.downmix = true
        pcm.reserveCapacity(maximumFrames * 2)
    }
    var snapshot: (seconds: Double, full: Bool, error: String?) {
        lock.withLock { (Double(pcm.count) / 32_000, pcm.count / 2 >= maximumFrames, failure) }
    }
    func append(_ buffer: AVAudioPCMBuffer) {
        lock.withLock {
            guard !sealed, failure == nil, pcm.count / 2 < maximumFrames else { return }
            guard buffer.format == converter.inputFormat, buffer.frameLength <= 65_536 else {
                failure = tr("录音格式发生变化，请重新录制。"); return
            }
            convert(buffer)
        }
    }
    private func convert(_ input: AVAudioPCMBuffer?) {
        var supplied = false
        for _ in 0..<64 {
            if pcm.count / 2 >= maximumFrames { return }
            output.frameLength = 0
            var error: NSError?
            let status = converter.convert(to: output, error: &error) { _, state in
                if let input, !supplied { supplied = true; state.pointee = .haveData; return input }
                state.pointee = input == nil ? .endOfStream : .noDataNow
                return nil
            }
            if status == .error || error != nil { failure = tr("音频转换失败，请重新录制或选择其他文件。"); return }
            if let samples = output.floatChannelData?[0] {
                let count = min(Int(output.frameLength), maximumFrames - pcm.count / 2)
                for index in 0..<count {
                    let sample = samples[index].isFinite ? min(1, max(-1, samples[index])) : 0
                    var value = Int16(sample * (sample < 0 ? 32768 : 32767)).littleEndian
                    withUnsafeBytes(of: &value) { pcm.append(contentsOf: $0) }
                }
            }
            if status == .inputRanDry || status == .endOfStream || output.frameLength == 0 { return }
        }
        failure = tr("音频转换没有正常结束，请更换文件。")
    }
    func finish() throws -> SpeechClip {
        try lock.withLock {
            guard !sealed else { throw CancellationError() }
            defer { sealed = true; pcm = Data() }
            convert(nil)
            if let failure { throw ClientError.message(failure) }
            return try SpeechClip(pcm: pcm, maximumSeconds: maximumFrames / 16_000)
        }
    }
    func cancel() { lock.withLock { sealed = true; pcm = Data(); converter.reset() } }
}

enum SpeechAudioFile {
    static func load(_ url: URL, maximumSeconds: Int) async throws -> SpeechClip {
        let task = Task.detached(priority: .userInitiated) { try decode(url, maximumSeconds: maximumSeconds) }
        return try await withTaskCancellationHandler { try await task.value } onCancel: { task.cancel() }
    }
    static func decode(_ url: URL, maximumSeconds: Int) throws -> SpeechClip {
        guard url.isFileURL else { throw ClientError.message(tr("请选择本地音频文件。")) }
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let values = try url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
        guard values.isRegularFile == true, let size = values.fileSize, (1...SpeechClip.maximumFileBytes).contains(size) else {
            throw ClientError.message(tr("请选择不超过 8 MiB 的音频文件。"))
        }
        let file = try AVAudioFile(forReading: url, commonFormat: .pcmFormatFloat32, interleaved: false)
        let seconds = Double(file.length) / file.processingFormat.sampleRate
        guard seconds.isFinite, seconds > 0, seconds <= Double(maximumSeconds) + 0.0001 else {
            throw ClientError.message(tr("音频超过 {0} 秒或无法读取时长，请先裁剪后再选择。", maximumSeconds))
        }
        let converter = try SpeechPCMConverter(format: file.processingFormat, maximumSeconds: maximumSeconds)
        defer { converter.cancel() }
        guard let input = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 4096) else { throw ClientError.message(tr("无法读取音频。")) }
        while file.framePosition < file.length {
            try Task.checkCancellation()
            try file.read(into: input, frameCount: 4096)
            guard input.frameLength > 0 else { throw ClientError.message(tr("音频内容不完整，请选择其他文件。")) }
            converter.append(input)
            if let error = converter.snapshot.error { throw ClientError.message(error) }
        }
        try Task.checkCancellation()
        return try converter.finish()
    }
}

struct SpeechCaptureIntent {
    private var token = UUID()
    private(set) var waiting = false
    mutating func begin() -> UUID { token = UUID(); waiting = true; return token }
    mutating func cancel() { token = UUID(); waiting = false }
    func matches(_ candidate: UUID) -> Bool { candidate == token }
    mutating func accept(_ candidate: UUID, allowed: Bool, active: Bool) -> Bool {
        guard candidate == token, waiting else { return false }
        waiting = false
        return allowed && active
    }
}

#if os(iOS)
import UIKit

/// Serialize audio-session ownership so a late deactivation cannot stop a new recording.
@MainActor private final class SpeechAudioSession {
    static let shared = SpeechAudioSession()
    private var pending: Task<Void, Never>?
    private var owner: UUID?
    func acquire(recording: Bool) async throws -> UUID {
        let token = UUID(), previous = pending
        let operation = Task {
            await previous?.value
            guard owner == nil else { throw ClientError.message(tr("另一个语音面板正在使用音频设备，请先停止录音或试听。")) }
            let session = AVAudioSession.sharedInstance()
            if recording { try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetoothHFP]) }
            else { try session.setCategory(.playback, mode: .default) }
            guard try await session.activate(options: []) else { throw ClientError.message(tr("音频设备暂不可用。")) }
            owner = token
        }
        pending = Task { _ = try? await operation.value }
        try await operation.value
        return token
    }
    func release(_ token: UUID?) {
        guard let token else { return }
        let previous = pending
        pending = Task {
            await previous?.value
            guard owner == token else { return }
            _ = try? await AVAudioSession.sharedInstance().deactivate(options: .notifyOthersOnDeactivation)
            owner = nil
        }
    }
}

@MainActor @Observable final class SpeechAudioRecorder {
    enum Phase { case idle, permission, recording }
    private(set) var phase = Phase.idle
    private(set) var elapsed = 0.0
    private(set) var completed: SpeechClip?
    private(set) var revision = 0
    var error: String?
    @ObservationIgnored private var intent = SpeechCaptureIntent()
    @ObservationIgnored private var engine: AVAudioEngine?
    @ObservationIgnored private var tapInstalled = false
    @ObservationIgnored private var accumulator: SpeechPCMConverter?
    @ObservationIgnored private var clock: Task<Void, Never>?
    @ObservationIgnored private var audioLease: UUID?

    func start(maximumSeconds: Int) async {
        cancel(); error = nil; completed = nil
        let ticket = intent.begin(); phase = .permission
        let allowed = await AVAudioApplication.requestRecordPermission()
        guard intent.matches(ticket) else { return }
        guard intent.accept(ticket, allowed: allowed, active: UIApplication.shared.applicationState == .active && !Task.isCancelled) else {
            if phase == .permission { phase = .idle; error = allowed ? tr("录音已取消，请回到前台后重试。") : tr("麦克风权限未开启，可在系统设置中允许，或选择音频文件。") }
            return
        }
        do {
            let lease = try await SpeechAudioSession.shared.acquire(recording: true)
            guard intent.matches(ticket), UIApplication.shared.applicationState == .active, !Task.isCancelled else {
                SpeechAudioSession.shared.release(lease)
                if intent.matches(ticket) { intent.cancel(); phase = .idle; error = tr("录音已取消，请回到前台后重试。") }
                return
            }
            audioLease = lease
            let recorder = AVAudioEngine()
            let format = recorder.inputNode.outputFormat(forBus: 0)
            let buffer = try SpeechPCMConverter(format: format, maximumSeconds: maximumSeconds)
            accumulator = buffer; engine = recorder
            // iOS 27's error-bearing API avoids an uncaught Objective-C exception.
            try recorder.inputNode.__installTap(onBus: 0, bufferSize: 4096, format: format,
                error: (), block: Self.tap(into: buffer))
            tapInstalled = true
            recorder.prepare(); try recorder.start(); phase = .recording; elapsed = 0
            let started = ContinuousClock.now
            clock = Task { [weak self] in
                while !Task.isCancelled {
                    do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
                    guard let self, self.phase == .recording else { return }
                    let state = buffer.snapshot; self.elapsed = state.seconds
                    if state.full || state.error != nil || started.duration(to: .now) >= .seconds(maximumSeconds) {
                        self.stop(); return
                    }
                }
            }
        } catch { if intent.matches(ticket) { cancel(); self.error = tr("无法开始录音，请检查麦克风是否可用。") } }
    }
    // Construct outside MainActor: the audio thread must never inherit UI actor isolation.
    nonisolated private static func tap(into accumulator: SpeechPCMConverter) -> AVAudioNodeTapBlock {
        { input, _ in accumulator.append(input) }
    }
    private func releaseEngine() {
        clock?.cancel(); clock = nil
        if let engine { engine.stop(); if tapInstalled { engine.inputNode.removeTap(onBus: 0) } }
        engine = nil; tapInstalled = false
        SpeechAudioSession.shared.release(audioLease); audioLease = nil
    }
    func stop() {
        guard phase == .recording else { cancel(); return }
        intent.cancel(); releaseEngine(); phase = .idle
        do { completed = try accumulator?.finish() }
        catch { completed = nil; self.error = error.localizedDescription }
        accumulator = nil; revision += 1
    }
    func takeClip() -> SpeechClip? { defer { completed = nil }; return completed }
    func cancel() {
        intent.cancel(); releaseEngine(); accumulator?.cancel(); accumulator = nil
        phase = .idle; completed = nil; elapsed = 0
    }
}

@MainActor @Observable final class SpeechAudioPlayer {
    private(set) var playing = false
    @ObservationIgnored private var player: AVAudioPlayer?
    @ObservationIgnored private var clock: Task<Void, Never>?
    @ObservationIgnored private var audioLease: UUID?
    @ObservationIgnored private var generation = UUID()
    func toggle(_ clip: SpeechClip) async throws {
        if playing { stop(); return }
        stop(); let token = generation; playing = true
        do {
            let lease = try await SpeechAudioSession.shared.acquire(recording: false)
            guard token == generation, !Task.isCancelled else { SpeechAudioSession.shared.release(lease); return }
            audioLease = lease
            let player = try AVAudioPlayer(data: clip.wav)
            self.player = player
            guard player.play() else { throw ClientError.message(tr("无法试听音频。")) }
            playing = true
            clock = Task { [weak self] in
                while !Task.isCancelled {
                    do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
                    guard let self else { return }
                    if self.player?.isPlaying != true { self.stop(); return }
                }
            }
        } catch { if token == generation { stop(); throw error } }
    }
    func stop() {
        generation = UUID()
        clock?.cancel(); clock = nil; player?.stop(); player = nil; playing = false
        SpeechAudioSession.shared.release(audioLease); audioLease = nil
    }
}
#endif
