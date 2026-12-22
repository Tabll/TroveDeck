import AVFoundation
import Foundation

private enum SpeechFailure: Error { case assertion(String) }
private func expect(_ value: @autoclosure () throws -> Bool, _ message: String) throws {
    guard try value() else { throw SpeechFailure.assertion(message) }
}

@MainActor private final class SpeechStub: SpeechService {
    let demo = DemoSpeechService()
    var limit: JSONValue = 600
    var omitLimit = false
    var calls = 0
    var checks = 0
    var failure: Error?
    var hold = false
    var continuation: CheckedContinuation<JSONValue, any Error>?
    var result: JSONValue = ["id": "00000000-0000-4000-8000-000000000044", "state": "settled", "result_available": true,
                             "text": "已识别的文字", "http_status": 200, "charged_seconds": 2]
    func speechCatalog() async throws -> JSONValue { try await demo.speechCatalog() }
    func speechMembership() async throws -> JSONValue { ["entitlement": ["limits": omitLimit ? [:] : ["asr_seconds_limit": limit]], "speech": ["used": 0]] }
    func recognizeSpeech(id: String, connection: JSONValue, audio: Data) async throws -> JSONValue {
        calls += 1
        if hold { return try await withCheckedThrowingContinuation { continuation = $0 } }
        if let failure { throw failure }
        return result
    }
    func speechResult(id: String) async throws -> JSONValue { checks += 1; return result }
    func recentSpeech() async throws -> JSONValue { ["items": [result]] }
    func clearSpeechResult(id: String) async throws { result["result_available"] = false; result["text"] = .null }
}

private final class SpeechProtocol: URLProtocol, @unchecked Sendable {
    static let lock = NSLock()
    nonisolated(unsafe) static var writes: [URLRequest] = []
    nonisolated(unsafe) static var code = 200
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let path = request.url!.path
        var headers = ["Content-Type": "application/json"], code = 200
        var body = "{}"
        if path.hasSuffix("auth/login") { body = "{\"csrf_token\":\"synthetic-csrf\"}"; headers["Set-Cookie"] = "kc_session=synthetic-session; Path=/; HttpOnly; Secure" }
        else if path.hasSuffix("auth/me") { body = "{\"user_id\":\"synthetic-account\"}" }
        else if request.httpMethod == "PUT" {
            code = Self.lock.withLock { Self.writes.append(request); return Self.code }
            body = code == 200 ? "{\"state\":\"settled\",\"text\":\"合成\",\"result_available\":true}" : "{\"error\":{\"message\":\"语音额度不足\"}}"
        } else if path.hasSuffix("/recent") { body = "{\"items\":[]}" }
        else if path.hasSuffix("speech-usage") { body = "{\"items\":[{\"id\":\"00000000-0000-4000-8000-000000000045\",\"state\":\"unknown\",\"purpose\":\"assistant\",\"created_at\":\"2026-11-17T01:00:00Z\"}]}" }
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: headers)!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8)); client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() { }
}

@MainActor enum SpeechTests {
    static func run() async throws -> Int {
        var passed = 0
        func check(_ name: String, _ body: () throws -> Void) throws { try body(); passed += 1; print("PASS speech: \(name)") }
        let clip = try SpeechClip.synthetic()
        try check("canonical WAV bytes, real duration and bounded waveform") {
            try expect(clip.wav.count == 64_044 && clip.frames == 32_000 && clip.reservedSeconds == 2, "WAV length")
            try expect(String(decoding: clip.wav.prefix(4), as: UTF8.self) == "RIFF", "RIFF missing")
            try expect(Array(clip.wav[20..<36]) == [1, 0, 1, 0, 128, 62, 0, 0, 0, 125, 0, 0, 2, 0, 16, 0], "PCM header")
            try expect(clip.waveform.count == 40 && clip.waveform.max()! > 0, "Waveform empty")
            try expect(try SpeechClip(pcm: Data(repeating: 0, count: 32002)).reservedSeconds == 2, "Ceil seconds")
        }
        try check("invalid and oversized PCM rejected before upload") {
            for data in [Data(), Data([0]), Data(repeating: 0, count: 3_840_002)] {
                do { _ = try SpeechClip(pcm: data); throw SpeechFailure.assertion("bad PCM accepted") } catch is ClientError { }
            }
        }
        let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48_000, channels: 2, interleaved: false)!
        let input = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4800)!
        input.frameLength = 4800
        for index in 0..<4800 { input.floatChannelData![0][index] = 0.25; input.floatChannelData![1][index] = -0.25 }
        let converter = try SpeechPCMConverter(format: format, maximumSeconds: 2)
        for _ in 0..<30 { converter.append(input) }
        let mixed = try converter.finish()
        try check("48 kHz stereo is downmixed and capped at two seconds") {
            try expect(mixed.frames == 32000, "Did not cap capture")
            try expect(mixed.waveform.max()! < 0.001, "Stereo was not downmixed")
        }
        try check("a canceled converter cannot yield stale audio") {
            let canceled = try SpeechPCMConverter(format: format, maximumSeconds: 1)
            canceled.append(input); canceled.cancel(); canceled.append(input)
            try expect(canceled.snapshot.seconds == 0, "Canceled audio retained")
            do { _ = try canceled.finish(); throw SpeechFailure.assertion("Canceled conversion yielded audio") } catch is CancellationError { }
        }
        let directory = URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent(".local/qa/ios-speech-20261117/audio-tests")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appendingPathComponent("synthetic.wav")
        try clip.wav.write(to: file)
        let decoded = try await SpeechAudioFile.load(file, maximumSeconds: 2)
        try check("real AVAudioFile decoding produces bounded canonical PCM") {
            try expect(decoded.frames == 32000 && decoded.wav.count == 64044, "File duration drift")
        }
        do { _ = try await SpeechAudioFile.load(file, maximumSeconds: 1); throw SpeechFailure.assertion("Overlong file accepted") }
        catch is ClientError { passed += 1; print("PASS speech: overlong file refused without clipping") }
        let large = directory.appendingPathComponent("synthetic-too-large.wav")
        try Data(repeating: 0, count: SpeechClip.maximumFileBytes + 1).write(to: large)
        do { _ = try await SpeechAudioFile.load(large, maximumSeconds: 120); throw SpeechFailure.assertion("Oversized file decoded") }
        catch is ClientError { passed += 1; print("PASS speech: oversized input file rejected before decoding") }
        try check("permission denial, background and stale permission never start capture") {
            var intent = SpeechCaptureIntent()
            let old = intent.begin(); intent.cancel()
            let current = intent.begin()
            try expect(!intent.accept(old, allowed: true, active: true) && intent.waiting, "Old permission consumed new request")
            try expect(!intent.accept(current, allowed: true, active: false), "Background permission started capture")
            let denied = intent.begin(); try expect(!intent.accept(denied, allowed: false, active: true), "Denied capture")
            let allowed = intent.begin(); try expect(intent.accept(allowed, allowed: true, active: true), "Valid explicit capture blocked")
            try expect(!intent.accept(allowed, allowed: true, active: true), "Repeated permission started twice")
        }
        let service = SpeechStub(), model = SpeechInput(service: SpeechStub())
        await model.load(); model.prepare(clip)
        try check("ready audio needs an explicit recognition action") { try expect(model.phase == .ready && model.canRecognize && model.text.isEmpty, "Premature recognition") }
        let quotaModel = SpeechInput(service: service); service.limit = 1; await quotaModel.load(); quotaModel.prepare(clip)
        await quotaModel.recognize()
        try check("quota blocks upload before consuming provider time") { try expect(service.calls == 0 && !quotaModel.canRecognize, "Quota bypass") }
        service.omitLimit = true; await quotaModel.load()
        try check("legacy membership without an ASR field is disabled") { try expect(quotaModel.remainingSeconds == 0 && !quotaModel.canRecognize, "Missing quota treated as unlimited") }
        service.omitLimit = false; service.limit = .null; await quotaModel.load()
        try check("explicit unlimited entitlement preserves the per-clip limit") { try expect(quotaModel.remainingSeconds == nil && quotaModel.maximumSeconds == 120 && quotaModel.canRecognize, "Unlimited contract") }
        service.limit = 600; await quotaModel.load(); service.failure = URLError(.timedOut)
        await quotaModel.recognize(); await quotaModel.recognize()
        try check("unknown upload never retries PUT") { try expect(service.calls == 1 && quotaModel.phase == .pending, "Unknown request replayed") }
        await quotaModel.check()
        try check("unknown recovery only queries the existing request") { try expect(service.calls == 1 && service.checks == 1 && quotaModel.text == "已识别的文字", "Recovery replayed upload") }
        try check("inserting appends editable text and enforces scalar length") {
            quotaModel.text = "修订后的文字"
            try expect(try quotaModel.inserting(into: "原草稿") == "原草稿\n修订后的文字", "Draft replaced")
            quotaModel.text = String(repeating: "👨‍👩‍👧‍👦", count: 2400)
            do { _ = try quotaModel.inserting(into: ""); throw SpeechFailure.assertion("Unicode quota bypass") } catch is ClientError { }
        }
        service.failure = SpeechHTTPError(status: 403, message: "额度不足")
        quotaModel.reset(); quotaModel.prepare(clip); await quotaModel.recognize()
        try check("definite rejection preserves editable audio and server explanation") { try expect(quotaModel.phase == .ready && quotaModel.error == "额度不足", "Rejection lost") }
        service.failure = nil; service.hold = true
        let late = SpeechInput(service: service); await late.load(); late.prepare(clip)
        let pending = Task { await late.recognize() }
        while service.continuation == nil { await Task.yield() }
        late.reset(); late.prepare(clip); let newID = late.requestID
        service.continuation?.resume(returning: service.result); service.continuation = nil; await pending.value
        try check("late response cannot replace a newer clip") { try expect(late.phase == .ready && late.text.isEmpty && late.requestID == newID, "Late response applied") }
        var current = true
        let isolated = SpeechInput(service: service, isCurrent: { current })
        await isolated.load(); isolated.prepare(clip)
        let inFlight = Task { await isolated.recognize() }
        while service.continuation == nil { await Task.yield() }
        current = false; isolated.dispose()
        service.continuation?.resume(returning: service.result); service.continuation = nil; await inFlight.value
        try check("account or conversation departure clears private state and rejects insertion") {
            try expect(isolated.clip == nil && isolated.text.isEmpty && isolated.recent.isEmpty, "Private state survived")
            do { _ = try isolated.inserting(into: "other account"); throw SpeechFailure.assertion("Cross-context insertion") } catch is ClientError { }
        }
        service.hold = false; service.failure = ClientError.unauthenticated
        var expired = false
        let auth = SpeechInput(service: service, unauthorized: { expired = true }); await auth.load(); auth.prepare(clip); await auth.recognize()
        try check("expired login clears the speech state") { try expect(expired && auth.clip == nil, "Session not fenced") }
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [SpeechProtocol.self]
        let api = APIClient(server: "https://speech.example", restore: false, persist: false, configuration: config)
        _ = try await api.login(server: "https://speech.example", username: "demo", password: "synthetic-password")
        let connection = try await service.speechCatalog()["items"].array[0], id = UUID().uuidString.lowercased()
        _ = try await api.recognizeSpeech(id: id, connection: connection, audio: clip.wav)
        try check("native ASR reuses same-origin cookie/CSRF and the exact UUID and version") {
            let request = SpeechProtocol.lock.withLock { SpeechProtocol.writes.last! }
            try expect(request.httpMethod == "PUT" && request.url!.path.hasSuffix(id), "Wrong endpoint")
            try expect(request.value(forHTTPHeaderField: "Content-Type") == "audio/wav" && request.timeoutInterval >= 150, "Wrong transport bounds")
            try expect(request.value(forHTTPHeaderField: "Cookie") == "kc_session=synthetic-session" && request.value(forHTTPHeaderField: "X-CSRF-Token") == "synthetic-csrf", "Auth missing")
            try expect(request.value(forHTTPHeaderField: "Authorization") == nil && request.value(forHTTPHeaderField: "X-File-Name") == nil, "Provider secret or filename transmitted")
            let query = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)!.queryItems!
            try expect(query.contains(.init(name: "connection_id", value: connection.id)) && query.contains(.init(name: "version", value: "1")), "Version not bound")
        }
        SpeechProtocol.lock.withLock { SpeechProtocol.code = 403 }
        do { _ = try await api.recognizeSpeech(id: id, connection: connection, audio: clip.wav); throw SpeechFailure.assertion("403 accepted") }
        catch let error as SpeechHTTPError { try expect(error.status == 403 && error.message == "语音额度不足", "Lost status"); passed += 1; print("PASS speech: HTTP rejection remains distinguishable from unknown transport") }
        let recoverable = try await api.recentSpeech()
        try check("unknown requests remain discoverable without transcript-cache availability") { try expect(recoverable["items"].array.first?["state"].string == "unknown", "Unknown row hidden") }
        try check("logout changes the native authentication generation") { let old = api.sessionGeneration; api.clear(); try expect(old != api.sessionGeneration, "Old requests not fenced") }
        print("\(passed) speech regression groups passed; microphone and external ASR were not used.")
        return passed
    }
}
