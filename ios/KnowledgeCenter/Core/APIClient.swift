import CryptoKit
import Foundation
import Security

struct SessionCredential: Codable {
    var server: String
    var cookie: String
    var csrf: String
}

enum SessionKeychain {
    private static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "cn.tabll.knowledgecenter.session",
         kSecAttrAccount as String: "current"]
    }
    static func load() -> SessionCredential? {
        var q = query; q[kSecReturnData as String] = true; q[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return nil }
        return try? JSONDecoder().decode(SessionCredential.self, from: data)
    }
    static func save(_ credential: SessionCredential) throws {
        let data = try JSONEncoder().encode(credential)
        let attributes: [String: Any] = [kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
        let update = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
        if update == errSecItemNotFound {
            let status = SecItemAdd(query.merging(attributes) { _, new in new } as CFDictionary, nil)
            guard status == errSecSuccess else { throw ClientError.message(tr("无法安全保存登录状态（{0}）", status)) }
        } else if update != errSecSuccess { throw ClientError.message(tr("无法更新安全登录状态（{0}）", update)) }
    }
    static func clear() { SecItemDelete(query as CFDictionary) }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}

@MainActor
final class APIClient {
    static let defaultServer = "https://kb.example.com"
    private(set) var baseURL: URL
    private(set) var sessionGeneration = UUID()
    private var credential: SessionCredential?
    private var pending: [String: String] = [:]
    private let session: URLSession
    private let persist: Bool

    init(server: String = APIClient.defaultServer, restore: Bool = true, persist: Bool = true,
         configuration: URLSessionConfiguration = .ephemeral) {
        self.persist = persist
        let config = configuration
        config.httpShouldSetCookies = false; config.urlCache = nil
        config.urlCredentialStorage = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 30; config.timeoutIntervalForResource = 900
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
        credential = restore ? SessionKeychain.load() : nil
        baseURL = (try? Self.validateServer(credential?.server ?? server)) ?? URL(string: Self.defaultServer)!
    }
    static func validateServer(_ text: String) throws -> URL {
        guard let c = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              let host = c.host, !host.isEmpty, c.user == nil, c.password == nil,
              c.query == nil, c.fragment == nil, c.path.isEmpty || c.path == "/",
              c.scheme == "https" || (c.scheme == "http" && ["localhost", "127.0.0.1", "::1"].contains(host)),
              let url = c.url else { throw ClientError.message(tr("请输入 HTTPS 服务器地址，例如 https://kb.example.com")) }
        return URL(string: url.absoluteString.trimmingCharacters(in: CharacterSet(charactersIn: "/")))!
    }
    func login(server: String, username: String, password: String) async throws -> JSONValue {
        baseURL = try Self.validateServer(server); credential = nil; pending = [:]; sessionGeneration = UUID()
        let body: JSONValue = ["username": .string(username), "password": .string(password)]
        let request = try request("auth/login", method: "POST", payload: body)
        let (data, response) = try await session.data(for: request)
        let value = try decode(data, response, signingIn: true)
        guard let http = response as? HTTPURLResponse else { throw ClientError.message(tr("登录响应无效")) }
        let fields = http.allHeaderFields.reduce(into: [String: String]()) { $0[String(describing: $1.key)] = String(describing: $1.value) }
        let cookies = HTTPCookie.cookies(withResponseHeaderFields: fields, for: baseURL)
        guard let token = cookies.first(where: { $0.name == "kc_session" })?.value,
              !value["csrf_token"].string.isEmpty else { throw ClientError.message(tr("服务器未返回有效会话")) }
        let saved = SessionCredential(server: baseURL.absoluteString, cookie: token, csrf: value["csrf_token"].string)
        if persist { try SessionKeychain.save(saved) }; credential = saved
        return try await call("auth/me")
    }
    func register(server: String, username: String, password: String) async throws -> JSONValue {
        baseURL = try Self.validateServer(server); credential = nil; pending = [:]; sessionGeneration = UUID()
        _ = try await call("auth/register", method: "POST", payload: ["username": .string(username), "password": .string(password)])
        return try await login(server: server, username: username, password: password)
    }
    func clear() { credential = nil; pending = [:]; sessionGeneration = UUID(); if persist { SessionKeychain.clear() }; session.reset {} }
    func logout() async throws { _ = try await call("auth/logout", method: "POST"); clear() }

    static func encode(_ value: JSONValue) throws -> Data {
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        return try encoder.encode(value)
    }
    func query(_ name: String, _ payload: JSONValue = [:]) async throws -> JSONValue {
        if ["kb_search", "kb_read_blocks", "kb_document_links", "kb_list_templates", "kb_paragraph_inbox",
            "kb_preview_template", "kb_template_pages"].contains(name)
            || (name == "kb_list_documents" && !payload["query"].string.isEmpty) {
            return try await call("query/" + name, method: "POST", payload: payload)
        }
        let data = try Self.encode(payload)
        let encoded = String(decoding: data, as: UTF8.self)
        return try await call("query/" + name, query: [URLQueryItem(name: "params", value: encoded)])
    }
    func command(_ name: String, _ payload: JSONValue, key: String? = nil) async throws -> JSONValue {
        try await call("commands/" + name, method: "POST", payload: payload, idempotent: true, idempotencyKey: key)
    }
    func call(_ path: String, method: String = "GET", payload: JSONValue? = nil,
              query: [URLQueryItem] = [], idempotent: Bool = false, idempotencyKey: String? = nil) async throws -> JSONValue {
        let generation = sessionGeneration
        var r = try request(path, method: method, payload: payload, query: query)
        let fingerprint = SHA256.hash(data: Data((method + path).utf8) + (r.httpBody ?? Data())).map { String(format: "%02x", $0) }.joined()
        if idempotent {
            if pending[fingerprint] == nil { pending[fingerprint] = UUID().uuidString.lowercased() }
            r.setValue(idempotencyKey ?? pending[fingerprint], forHTTPHeaderField: "Idempotency-Key")
        }
        let (data, response) = try await session.data(for: r)
        guard generation == sessionGeneration else { throw CancellationError() }
        let value = try decode(data, response, article: path == "query/kb_read_article")
        pending[fingerprint] = nil
        return value
    }
    func upload(_ path: String, data: Data, type: String, filename: String, multipart: Bool) async throws -> JSONValue {
        let generation = sessionGeneration
        var r = try request(path, method: multipart ? "POST" : "PUT")
        if multipart {
            let boundary = UUID().uuidString
            r.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
            let safe = filename.replacingOccurrences(of: "\"", with: "").replacingOccurrences(of: "\r", with: "").replacingOccurrences(of: "\n", with: "")
            var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(safe)\"\r\nContent-Type: \(type)\r\n\r\n".utf8)
            body.append(data); body.append(Data("\r\n--\(boundary)--\r\n".utf8)); r.httpBody = body
        } else {
            r.setValue(type, forHTTPHeaderField: "Content-Type")
            r.setValue(filename.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed), forHTTPHeaderField: "X-File-Name")
            r.httpBody = data
        }
        let signature = path + ":" + filename + ":" + SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        if pending[signature] == nil { pending[signature] = UUID().uuidString.lowercased() }
        r.setValue(pending[signature], forHTTPHeaderField: "Idempotency-Key")
        let (body, response) = try await session.data(for: r)
        guard generation == sessionGeneration else { throw CancellationError() }
        let value = try decode(body, response); pending[signature] = nil
        return value
    }
    func stream(run: String, after: Int, receive: @MainActor (JSONValue) -> Void) async throws {
        var r = try request("assistant/runs/\(run)/events", query: [.init(name: "after", value: String(after))])
        r.setValue("text/event-stream", forHTTPHeaderField: "Accept"); r.setValue(String(after), forHTTPHeaderField: "Last-Event-ID")
        let (bytes, response) = try await session.bytes(for: r)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            if (response as? HTTPURLResponse)?.statusCode == 401 { throw ClientError.unauthenticated }
            throw ClientError.message(tr("流连接中断，请继续接收"))
        }
        var parser = SSEParser()
        var line = Data()
        // AsyncBytes.lines may omit empty lines. SSE requires those exact frame boundaries.
        for try await byte in bytes {
            try Task.checkCancellation()
            if byte == 10 {
                if line.last == 13 { line.removeLast() }
                guard let text = String(data: line, encoding: .utf8) else { throw ClientError.message(tr("收到无效的流式文本")) }
                if let event = try parser.feed(text) { receive(event) }
                line.removeAll(keepingCapacity: true)
            } else {
                guard line.count < 2 * 1024 * 1024 else { throw ClientError.message(tr("流式事件超过限制")) }
                line.append(byte)
            }
        }
        if !line.isEmpty, let text = String(data: line, encoding: .utf8) { _ = try parser.feed(text) }
        if let event = try parser.feed("") { receive(event) }
    }
    func imageData(_ id: String) async throws -> Data? {
        let r = try request("assistant/images/" + id)
        let (data, response) = try await session.data(for: r)
        guard (response as? HTTPURLResponse)?.statusCode == 200, data.count <= 5 * 1024 * 1024 else { return nil }
        return data
    }
    func request(_ path: String, method: String = "GET", payload: JSONValue? = nil, query: [URLQueryItem] = []) throws -> URLRequest {
        guard !path.contains(".."), !path.hasPrefix("/"), !path.contains(":") else { throw ClientError.message(tr("无效接口路径")) }
        var parts = URLComponents(url: baseURL.appendingPathComponent("api/v1/" + path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { parts.queryItems = query }
        var r = URLRequest(url: parts.url!)
        r.httpMethod = method; r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue(baseURL.absoluteString, forHTTPHeaderField: "Origin")
        r.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if let credential {
            r.setValue("kc_session=" + credential.cookie, forHTTPHeaderField: "Cookie")
            r.setValue(credential.csrf, forHTTPHeaderField: "X-CSRF-Token")
        }
        if let payload { let encoder = JSONEncoder(); encoder.outputFormatting = .sortedKeys; r.httpBody = try encoder.encode(payload) }
        return r
    }
    private func decode(_ data: Data, _ response: URLResponse, signingIn: Bool = false, article: Bool = false) throws -> JSONValue {
        guard let http = response as? HTTPURLResponse else { throw ClientError.message(tr("服务器响应无效")) }
        if http.statusCode == 401 && !signingIn { throw ClientError.unauthenticated }
        let value = (try? JSONDecoder().decode(JSONValue.self, from: data)) ?? .null
        guard (200..<300).contains(http.statusCode) else {
            let text = serviceText(value["error"]["message"].string)
            let code = value["error"]["code"].string
            if article && ((http.statusCode == 503 && code == "source_offline") || (http.statusCode == 404 && code == "revision_not_found")) {
                throw ClientError.originalUnavailable(text.isEmpty ? tr("内容暂不可用") : text)
            }
            throw ClientError.message(text.isEmpty ? tr("请求未完成（{0}）", http.statusCode) : text)
        }
        guard case .object = value else { throw ClientError.message(tr("服务器响应不完整，请先核对操作结果再重试")) }
        return value
    }
}

extension APIClient: SpeechService {
    func speechCatalog() async throws -> JSONValue { try await call("assistant/connections") }
    func speechMembership() async throws -> JSONValue { try await call("membership") }
    func recognizeSpeech(id: String, connection: JSONValue, audio: Data) async throws -> JSONValue {
        guard UUID(uuidString: id) != nil, UUID(uuidString: connection.id) != nil,
              connection["version"].int > 0, (45...3_840_044).contains(audio.count) else {
            throw ClientError.message(tr("语音请求无效，请重新选择音频。"))
        }
        var r = try request("assistant/speech/" + id, method: "PUT", query: [
            .init(name: "connection_id", value: connection.id), .init(name: "version", value: String(connection["version"].int))])
        r.setValue("audio/wav", forHTTPHeaderField: "Content-Type")
        r.httpBody = audio; r.timeoutInterval = 180
        // UUID is the server's durable idempotency key. This method is never automatically retried.
        return try await speechResponse(r)
    }
    func speechResult(id: String) async throws -> JSONValue {
        guard UUID(uuidString: id) != nil else { throw ClientError.message(tr("识别记录无效")) }
        return try await speechResponse(request("assistant/speech/" + id))
    }
    func recentSpeech() async throws -> JSONValue {
        let token = sessionGeneration
        let recent = try await call("assistant/speech/recent")["items"].array
        guard token == sessionGeneration else { throw CancellationError() }
        // Unknown rows have no transcript expiry; the own usage endpoint keeps them discoverable.
        let usage = try await call("membership/speech-usage")["items"].array
        guard token == sessionGeneration else { throw CancellationError() }
        let ids = Set(recent.map(\.id))
        return ["items": .array(Array((recent + usage.filter { !ids.contains($0.id) && $0["purpose"].string == "assistant" && ["unknown", "reserved"].contains($0["state"].string) })
            .sorted { $0["created_at"].string > $1["created_at"].string }.prefix(10)))]
    }
    func clearSpeechResult(id: String) async throws {
        guard UUID(uuidString: id) != nil else { throw ClientError.message(tr("识别记录无效")) }
        _ = try await speechResponse(request("assistant/speech/" + id + "/result", method: "DELETE"))
    }
    private func speechResponse(_ request: URLRequest) async throws -> JSONValue {
        let token = sessionGeneration
        let (stream, response) = try await session.bytes(for: request)
        var data = Data()
        for try await byte in stream {
            try Task.checkCancellation()
            guard data.count < 1024 * 1024 else { throw ClientError.message(tr("语音响应超过限制，请查询本次结果。")) }
            data.append(byte)
        }
        guard token == sessionGeneration else { throw CancellationError() }
        guard let http = response as? HTTPURLResponse else { throw ClientError.message(tr("识别响应无效")) }
        if http.statusCode == 401 { throw ClientError.unauthenticated }
        let value = try? JSONDecoder().decode(JSONValue.self, from: data)
        guard (200..<300).contains(http.statusCode) else {
            let message = serviceText(value?["error"]["message"].string ?? "")
            throw SpeechHTTPError(status: http.statusCode, message: message.isEmpty ? tr("语音请求未完成（{0}）", http.statusCode) : message)
        }
        guard let value, value != .null else { throw ClientError.message(tr("识别响应无效，请查询本次结果。")) }
        return value
    }
}
