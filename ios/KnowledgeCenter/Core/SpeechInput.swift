import Foundation
import Observation

/// The only upload format accepted by the server. Audio stays in bounded memory.
struct SpeechClip: Sendable {
    static let sampleRate = 16_000
    static let maximumSeconds = 120
    static let maximumFileBytes = 8 * 1024 * 1024
    let wav: Data
    let frames: Int
    let waveform: [Double]
    var duration: Double { Double(frames) / Double(Self.sampleRate) }
    var reservedSeconds: Int { (frames + Self.sampleRate - 1) / Self.sampleRate }

    init(pcm: Data, maximumSeconds: Int = Self.maximumSeconds) throws {
        guard (1...Self.maximumSeconds).contains(maximumSeconds), !pcm.isEmpty,
              pcm.count.isMultiple(of: 2), pcm.count <= maximumSeconds * Self.sampleRate * 2 else {
            throw ClientError.message(tr("音频为空或超过单段时长限制，请重新录制或选择较短的音频。"))
        }
        frames = pcm.count / 2
        var header = Data("RIFF".utf8)
        func append<T: FixedWidthInteger>(_ number: T) { var little = number.littleEndian; withUnsafeBytes(of: &little) { header.append(contentsOf: $0) } }
        append(UInt32(pcm.count + 36)); header.append(Data("WAVEfmt ".utf8))
        append(UInt32(16)); append(UInt16(1)); append(UInt16(1)); append(UInt32(Self.sampleRate))
        append(UInt32(Self.sampleRate * 2)); append(UInt16(2)); append(UInt16(16))
        header.append(Data("data".utf8)); append(UInt32(pcm.count)); header.append(pcm)
        wav = header
        waveform = (0..<40).map { bucket in
            let start = bucket * (pcm.count / 2) / 40
            let end = max(start + 1, (bucket + 1) * (pcm.count / 2) / 40)
            var peak = 0.0
            for index in stride(from: start, to: min(pcm.count / 2, end), by: max(1, (end - start) / 128)) {
                let bits = UInt16(pcm[index * 2]) | UInt16(pcm[index * 2 + 1]) << 8
                peak = max(peak, abs(Double(Int16(bitPattern: bits))) / 32768)
            }
            return peak
        }
    }
    static func synthetic() throws -> Self {
        var pcm = Data()
        for i in 0..<(sampleRate * 2) {
            let sample = Int16(sin(Double(i) * 2 * .pi * 220 / Double(sampleRate)) * 2400)
            var little = sample.littleEndian
            withUnsafeBytes(of: &little) { pcm.append(contentsOf: $0) }
        }
        return try Self(pcm: pcm)
    }
}

struct SpeechHTTPError: LocalizedError, Sendable {
    let status: Int
    let message: String
    var errorDescription: String? { message }
}

@MainActor protocol SpeechService: AnyObject {
    func speechCatalog() async throws -> JSONValue
    func speechMembership() async throws -> JSONValue
    func recognizeSpeech(id: String, connection: JSONValue, audio: Data) async throws -> JSONValue
    func speechResult(id: String) async throws -> JSONValue
    func recentSpeech() async throws -> JSONValue
    func clearSpeechResult(id: String) async throws
}

/// One open sheet, bound to the account, server and draft from which it was opened.
/// Late replies cannot insert into another conversation or account. No PUT is retried.
@MainActor @Observable final class SpeechInput {
    enum Phase { case idle, ready, recognizing, pending, result }
    private(set) var phase = Phase.idle
    private(set) var connection: JSONValue = .null
    private(set) var membership: JSONValue = .null
    private(set) var clip: SpeechClip?
    private(set) var requestID = ""
    private(set) var charge: JSONValue = .null
    private(set) var recent: [JSONValue] = []
    private(set) var loading = false
    private(set) var querying = false
    var text = ""
    var error: String?
    var notice: String?
    @ObservationIgnored private let service: any SpeechService
    @ObservationIgnored private let isCurrent: () -> Bool
    @ObservationIgnored private let unauthorized: () -> Void
    @ObservationIgnored private var generation = 0
    @ObservationIgnored private var disposed = false

    init(service: any SpeechService, isCurrent: @escaping () -> Bool = { true }, unauthorized: @escaping () -> Void = {}) {
        self.service = service; self.isCurrent = isCurrent; self.unauthorized = unauthorized
    }
    var enabled: Bool { !connection.id.isEmpty && connection["enabled"].bool }
    var maximumSeconds: Int { min(120, max(1, connection["asr_max_seconds"].int)) }
    var remainingSeconds: Int? {
        guard membership != .null else { return 0 }
        guard case .object(let limits) = membership["entitlement"]["limits"], let limit = limits["asr_seconds_limit"] else { return 0 }
        return limit == .null ? nil : max(0, limit.int - membership["speech"]["used"].int)
    }
    var canRecognize: Bool {
        enabled && !loading && phase == .ready && clip != nil
            && (remainingSeconds == nil || remainingSeconds! >= clip!.reservedSeconds)
    }
    var quotaDescription: String {
        guard membership != .null else { return tr("额度尚未读取，请刷新后再识别。") }
        if let remainingSeconds { return tr("本周期剩余 {0} 秒 · 已用 {1} 秒", remainingSeconds, membership["speech"]["used"].int) }
        return tr("本周期不限时长 · 仍受单段及全站限制")
    }
    private func valid(_ token: Int) -> Bool { !disposed && isCurrent() && token == generation }
    private func handle(_ problem: Error) {
        if problem as? ClientError == .unauthenticated { dispose(); unauthorized(); return }
        error = problem is URLError ? tr("网络暂不可用，请稍后刷新。") : problem.localizedDescription
    }
    func load() async {
        guard !disposed, isCurrent(), !loading else { return }
        let token = generation; loading = true
        defer { if valid(token) { loading = false } }
        do {
            let catalog = try await service.speechCatalog()
            guard valid(token) else { return }
            connection = catalog["items"].array.first { $0["kind"].string == "speech" && $0["enabled"].bool } ?? .null
            let usage = try await service.speechMembership()
            guard valid(token) else { return }
            membership = usage; error = nil
            await loadRecent()
        } catch { if valid(token) { handle(error) } }
    }
    func loadRecent() async {
        let token = generation
        guard valid(token) else { return }
        do {
            let records = try await service.recentSpeech()
            guard valid(token) else { return }
            recent = Array(records["items"].array.prefix(10))
        } catch { if valid(token) { handle(error) } }
    }
    func prepare(_ audio: SpeechClip) {
        guard !disposed, isCurrent(), phase != .recognizing, !loading else { return }
        reset()
        guard enabled, audio.duration <= Double(maximumSeconds) else { error = tr("语音服务未启用或音频超过当前时长限制。"); return }
        clip = audio; requestID = UUID().uuidString.lowercased(); phase = .ready
    }
    func reset() {
        generation += 1; clip = nil; requestID = ""; charge = .null; text = ""
        error = nil; notice = nil; phase = .idle; querying = false; loading = false
    }
    func dispose() { disposed = true; reset(); recent = []; membership = .null; connection = .null }
    func recognize() async {
        guard isCurrent(), !disposed, canRecognize, let clip else { return }
        let token = generation, id = requestID, config = connection
        phase = .recognizing; error = nil; notice = nil
        do {
            let result = try await service.recognizeSpeech(id: id, connection: config, audio: clip.wav)
            guard valid(token) else { return }
            display(result)
            await refreshUsage(token: token)
        } catch {
            guard valid(token) else { return }
            if error as? ClientError == .unauthenticated { handle(error); return }
            if let http = error as? SpeechHTTPError, (400..<500).contains(http.status), http.status != 408 {
                phase = .ready; self.error = http.message
            } else {
                phase = .pending
                self.error = tr("连接中断，识别可能仍在处理。请查询本次结果，不会自动重复提交。")
            }
        }
    }
    func check(id: String? = nil) async {
        guard !disposed, isCurrent(), !querying, !loading, phase != .recognizing else { return }
        let id = id ?? requestID
        guard UUID(uuidString: id) != nil else { return }
        generation += 1; let token = generation
        querying = true; requestID = id; clip = nil; text = ""; error = nil; notice = nil; phase = .pending
        defer { if valid(token) { querying = false } }
        do {
            let value = try await service.speechResult(id: id)
            guard valid(token) else { return }
            display(value); await refreshUsage(token: token)
        } catch {
            guard valid(token) else { return }
            if let http = error as? SpeechHTTPError, http.status == 404 { self.error = tr("服务器尚无此识别记录。请稍后再查询，避免重复上传。") }
            else { handle(error) }
        }
    }
    private func refreshUsage(token: Int) async {
        do {
            let value = try await service.speechMembership()
            guard valid(token) else { return }; membership = value
            await loadRecent()
        } catch { if valid(token) { handle(error) } }
    }
    private func display(_ value: JSONValue) {
        charge = value; error = nil; notice = nil
        if value["state"].string == "reserved" {
            phase = .pending; notice = tr("正在识别，可稍后查询；关闭面板不会撤回已提交的请求。"); return
        }
        phase = .result
        text = value["result_available"].bool ? value["text"].string : ""
        if value["state"].string == "unknown" { notice = tr("结果待核对，时长暂时预占。请联系管理员核对，不会自动重试。") }
        else if !value["result_available"].bool { notice = tr("转写结果已过期、清除或未生成；用量记录仍保留。") }
        else if text.isEmpty { notice = tr("未识别到文字，本次时长仍按识别记录计入。") }
    }
    func clear(id: String) async {
        guard !disposed, isCurrent(), !querying, phase != .recognizing else { return }
        let token = generation
        querying = true; defer { if valid(token) { querying = false } }
        do {
            try await service.clearSpeechResult(id: id)
            guard valid(token) else { return }
            recent.removeAll { $0.id == id }
            if requestID == id { reset() }
        } catch { if valid(token) { handle(error) } }
    }
    func inserting(into draft: String) throws -> String {
        guard !disposed, isCurrent(), phase == .result, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw ClientError.message(tr("当前对话或登录状态已变化，请重新打开语音输入。"))
        }
        let combined = draft + (draft.isEmpty ? "" : "\n") + text
        // Swift Character groups emoji/combining sequences. The API counts Unicode scalars.
        guard combined.unicodeScalars.count <= 16_000 else { throw ClientError.message(tr("插入后超过 16000 字符，请缩短文字后再插入。")) }
        return combined
    }
}

@MainActor final class DemoSpeechService: SpeechService {
    private var records: [JSONValue] = []
    func speechCatalog() async throws -> JSONValue {
        ["items": [["id": "00000000-0000-4000-8000-000000000043", "kind": "speech", "enabled": true,
                    "name": .string(tr("Demo · 语音识别")), "version": 1, "asr_max_seconds": 120]]]
    }
    func speechMembership() async throws -> JSONValue {
        ["entitlement": ["limits": ["asr_seconds_limit": 600]], "speech": ["used": .number(Double(records.reduce(0) { $0 + $1["charged_seconds"].int }))]]
    }
    func recognizeSpeech(id: String, connection: JSONValue, audio: Data) async throws -> JSONValue {
        if let record = records.first(where: { $0.id == id }) { return record }
        try await Task.sleep(for: .milliseconds(700))
        let seconds = max(1, (audio.count - 44 + 31999) / 32000)
        let result: JSONValue = ["id": .string(id), "state": "settled", "result_available": true, "http_status": 200,
            "text": .string(tr("把今天的想法整理成一份笔记，再列出下一步行动。\n这是本机合成转写，没有调用真实语音服务。")),
            "duration_ms": .number(Double(seconds * 1000)), "reserved_seconds": .number(Double(seconds)), "charged_seconds": .number(Double(seconds)),
            "created_at": .string(Date.now.ISO8601Format())]
        records.insert(result, at: 0); return result
    }
    func speechResult(id: String) async throws -> JSONValue {
        guard let row = records.first(where: { $0.id == id }) else { throw SpeechHTTPError(status: 404, message: tr("没有此演示记录")) }; return row
    }
    func recentSpeech() async throws -> JSONValue { ["items": .array(Array(records.filter { $0["result_available"].bool }.prefix(5)))] }
    func clearSpeechResult(id: String) async throws {
        if let index = records.firstIndex(where: { $0.id == id }) { records[index]["text"] = .null; records[index]["result_available"] = false }
    }
}
