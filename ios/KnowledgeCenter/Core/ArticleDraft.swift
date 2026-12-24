import CryptoKit
import Foundation
import Observation
import Security

/// Account-scoped encrypted recovery buffers. The wrapping key is device-only, never a password.
actor ProtectedDrafts {
    static let shared = ProtectedDrafts()
    private let root: URL
    private let testKey: Data?
    init(root: URL? = nil, key: Data? = nil) {
        self.root = root ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("PrivateDrafts")
        self.testKey = key
    }
    private func name(_ scope: String) -> String { SHA256.hash(data: Data(scope.utf8)).map { String(format: "%02x", $0) }.joined() }
    private func key() throws -> SymmetricKey {
        if let testKey { return SymmetricKey(data: testKey) }
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "cn.tabll.knowledgecenter.drafts", kSecAttrAccount as String: "encryption"]
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query.merging([kSecReturnData as String: true]) { _, b in b } as CFDictionary, &result)
        if status == errSecSuccess, let data = result as? Data { return SymmetricKey(data: data) }
        guard status == errSecItemNotFound else { throw ClientError.message(tr("设备暂无法解锁本机草稿")) }
        let key = SymmetricKey(size: .bits256), data = key.withUnsafeBytes { Data($0) }
        let saved = SecItemAdd(query.merging([kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]) { _, b in b } as CFDictionary, nil)
        guard saved == errSecSuccess else { throw ClientError.message(tr("无法建立受保护的草稿存储")) }
        return key
    }
    func read(scope: String) throws -> [JSONValue] {
        let path = root.appendingPathComponent(name(scope))
        guard FileManager.default.fileExists(atPath: path.path) else { return [] }
        let data = try Data(contentsOf: path)
        guard data.count <= 32 * 1024 * 1024 + 64 else { throw ClientError.message(tr("本机草稿文件超过限制")) }
        let opened = try AES.GCM.open(AES.GCM.SealedBox(combined: data), using: key(), authenticating: Data(scope.utf8))
        return try JSONDecoder().decode([JSONValue].self, from: opened)
    }
    private func write(_ values: [JSONValue], scope: String) throws {
        let data = try JSONEncoder().encode(values)
        guard data.count <= 32 * 1024 * 1024 else { throw ClientError.message(tr("本机草稿缓存已满，请发布或清理旧草稿")) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        var directory = root; var attributes = URLResourceValues(); attributes.isExcludedFromBackup = true
        try directory.setResourceValues(attributes)
        let sealed = try AES.GCM.seal(data, using: key(), authenticating: Data(scope.utf8)).combined!
        #if os(iOS)
        try sealed.write(to: root.appendingPathComponent(name(scope)), options: [.atomic, .completeFileProtection])
        #else
        try sealed.write(to: root.appendingPathComponent(name(scope)), options: [.atomic])
        #endif
    }
    func save(_ value: JSONValue, scope: String) throws {
        var rows = try read(scope: scope).filter { $0["editor"]["draft_id"] != value["editor"]["draft_id"] }
        rows.append(value); try write(rows, scope: scope)
    }
    func remove(id: String, scope: String) throws { try write(read(scope: scope).filter { $0["editor"]["draft_id"].string != id }, scope: scope) }
    func clear(scope: String) throws {
        let path = root.appendingPathComponent(name(scope))
        if FileManager.default.fileExists(atPath: path.path) { try FileManager.default.removeItem(at: path) }
    }
}

@MainActor @Observable
final class ArticleDraftSession {
    let workspace: Workspace
    let scope: String
    let store: ProtectedDrafts
    private(set) var value: JSONValue
    private var pending: JSONValue = .null
    private var pendingKey = ""
    private var timer: Task<Void, Never>?
    private var maximumWait: Task<Void, Never>?
    private var syncing = false
    var publishing = false
    var capture: (() async throws -> (String, Int))?
    var status = tr("私人草稿 · 编辑后自动保存")
    var pendingImages = 0
    var syncError = false
    var valid: Bool { workspace.accountScope == scope && workspace.user != nil }
    var id: String { value["draft_id"].string }
    var format: String { value["format"].string }
    init(workspace: Workspace, existing: JSONValue? = nil, restored: JSONValue? = nil, store: ProtectedDrafts = .shared) {
        self.workspace = workspace; self.store = store; scope = workspace.accountScope
        if let restored {
            value = restored["editor"]; pending = restored["pending"]; pendingKey = restored["key"].string
            status = tr("已恢复私人草稿，请核对内容后继续")
        } else {
            value = ["draft_id": .string(UUID().uuidString.lowercased()), "account_id": workspace.user?["user_id"] ?? "demo",
                "library_id": existing?["library_id"] ?? .string(workspace.libraries.first?.id ?? ""),
                "document_id": existing.map { .string($0.id) } ?? .null,
                "title": existing?["title"] ?? "", "body": existing?["body"] ?? "",
                "format": existing?["format"] ?? "html", "source_url": existing?["source_url"] ?? "",
                "base_hash": existing?["content_hash"] ?? .null, "base_version": existing?["lifecycle_version"] ?? .null,
                "search_enabled": existing?["search_enabled"] ?? true, "expected_version": 0]
        }
    }
    func change(_ field: String, _ next: JSONValue) {
        guard valid, !publishing, value[field] != next else { return }
        value[field] = next; status = tr("正在保存本机草稿…"); syncError = false
        Task { await preserve() }
        timer?.cancel()
        timer = Task { do { try await Task.sleep(for: .milliseconds(900)); await sync() } catch {} }
        if maximumWait == nil {
            maximumWait = Task { do { try await Task.sleep(for: .seconds(5)); await sync() } catch {}; maximumWait = nil }
        }
    }
    @discardableResult func preserve() async -> Bool {
        guard valid else { return false }
        do {
            try await store.save(["editor": value, "pending": pending, "key": .string(pendingKey)], scope: scope)
            return true
        } catch { status = tr("本机保存失败：") + error.localizedDescription; syncError = true; return false }
    }
    @discardableResult func sync() async -> Bool {
        guard valid else { return false }
        while syncing { do { try await Task.sleep(for: .milliseconds(50)) } catch { return false } }
        guard valid else { return false }
        syncing = true; defer { syncing = false }
        do {
            // Reconcile the exact in-flight body/key first, including after process death.
            for _ in 0..<3 {
                let body = pending == .null ? value : pending
                if pending == .null { pending = body; pendingKey = UUID().uuidString.lowercased() }
                guard await preserve() else { return false }
                let result: JSONValue
                if workspace.isDemo { result = ["version": .number(Double(body["expected_version"].int + 1))] }
                else { result = try await workspace.client.command("article_save_draft", body, key: pendingKey) }
                guard valid else { return false }
                value["expected_version"] = result["version"]; pending = .null; pendingKey = ""
                guard await preserve() else { return false }
                var acknowledged = body; acknowledged["expected_version"] = result["version"]
                if acknowledged == value {
                    status = workspace.isDemo ? tr("草稿已保存在本机演示") : tr("草稿已同步 · ") + Display.timestamp(result["updated_at"].string, timezone: workspace.timezone)
                    syncError = false; return true
                }
            }
            status = tr("本机已保存，仍有改动待同步"); return false
        } catch {
            status = tr("本机草稿已保留，尚未同步：") + error.localizedDescription; syncError = true; return false
        }
    }
    private func captureLatest() async -> Bool {
        do {
            if let capture { let (html, count) = try await capture(); value["body"] = .string(html); pendingImages = count }
            return true
        } catch { status = tr("未能读取最后的编辑内容，请保留页面并重试。"); syncError = true; return false }
    }
    func close() async -> Bool {
        guard await captureLatest() else { return false }
        timer?.cancel(); maximumWait?.cancel()
        return await preserve()
    }
    func publish() async -> Bool {
        guard !publishing, valid, await captureLatest(), pendingImages == 0 else { return false }
        publishing = true; timer?.cancel(); maximumWait?.cancel(); defer { publishing = false }
        guard await sync() else { return false }
        do {
            if workspace.isDemo {
                var payload: JSONValue = ["title": value["title"], "body": value["body"], "format": value["format"], "source_url": value["source_url"]]
                if value["document_id"] != .null { payload["document_id"] = value["document_id"]; payload["expected_hash"] = value["base_hash"] }
                else { payload["library_id"] = value["library_id"] }
                _ = try await workspace.command(value["document_id"] == .null ? "kb_create_article" : "kb_update_article", payload)
            } else {
                _ = try await workspace.command("kb_publish_draft", ["draft_id": .string(id), "account_id": value["account_id"], "expected_version": value["expected_version"]])
            }
            guard valid else { return false }
            try await store.remove(id: id, scope: scope)
            await workspace.refresh(); return true
        } catch { status = tr("尚未发布：") + error.localizedDescription; syncError = true; return false }
    }
}
