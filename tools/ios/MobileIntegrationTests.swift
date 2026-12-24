import Foundation

private enum Failure: Error { case failed(String) }
@main struct MobileIntegrationTests {
    @MainActor static func main() async throws {
        let server = "http://127.0.0.1:18066" // Fixed synthetic Android/mobile preview; no production parameter.
        let api = APIClient(server: server, restore: false, persist: false)
        let workspace = Workspace(client: api)
        await workspace.login(server: server, username: "assistant-member", password: "synthetic-member-password")
        guard let account = workspace.user, account["username"].string == "assistant-member" else { throw Failure.failed("Synthetic member login failed: " + (workspace.error ?? "")) }
        if workspace.libraries.isEmpty {
            _ = try await api.command("kb_create_library", ["name": "iOS 移动体验合成资料库"])
            await workspace.refresh()
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("kc-mobile-integration-" + UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let store = ProtectedDrafts(root: root, key: Data(repeating: 73, count: 32))
        let title = "iOS 移动体验验收 " + UUID().uuidString.prefix(8)
        let draft = ArticleDraftSession(workspace: workspace, store: store)
        draft.change("title", .string(title)); draft.change("body", "<h2>原生富文本</h2><p><strong>保存与恢复</strong></p>")
        guard await draft.sync() else { throw Failure.failed(draft.status) }
        let initial = try await api.query("article_read_draft", ["draft_id": .string(draft.id), "account_id": account["user_id"]])
        guard initial["body"].string.contains("<strong>"), initial["version"].int >= 1 else { throw Failure.failed("Draft round trip changed content") }
        print("PASS native draft uses authenticated REST and preserves rich text")
        draft.change("body", "<h2>恢复后的版本</h2><p>继续编辑</p>")
        guard await draft.close() else { throw Failure.failed("Local preserve failed") }
        let values = try await store.read(scope: workspace.accountScope)
        let restored = ArticleDraftSession(workspace: workspace, restored: values.first!, store: store)
        guard await restored.publish() else { throw Failure.failed(restored.status) }
        let rows = try await api.query("kb_list_documents", ["limit": 100])["items"].array
        guard let published = rows.first(where: { $0["title"].string == title }) else { throw Failure.failed("Published document missing") }
        let article = try await api.query("kb_read_article", ["document_id": .string(published.id)])
        guard article["body"].string.contains("继续编辑") else { throw Failure.failed("Published stale body") }
        print("PASS close/recover/synchronize/publish retains the latest edits")
        let edit = ArticleDraftSession(workspace: workspace, existing: article, store: store)
        edit.change("body", "<p>stale edit that must survive a conflict</p>")
        guard await edit.sync() else { throw Failure.failed(edit.status) }
        _ = try await api.command("kb_update_article", ["document_id": .string(published.id), "expected_hash": article["content_hash"],
            "expected_version": article["lifecycle_version"], "title": .string(title), "body": "<p>another device published</p>", "format": "html", "source_url": ""])
        guard !(await edit.publish()), edit.status.contains("尚未发布") else { throw Failure.failed("Conflict overwrote current article") }
        let afterConflict = try await api.query("kb_read_article", ["document_id": .string(published.id)])
        guard afterConflict["body"].string.contains("another device") else { throw Failure.failed("Conflict lost newer version") }
        print("PASS cross-device publication conflict preserves draft and authoritative article")
        let other = APIClient(server: server, restore: false, persist: false)
        let otherAccount = try await other.login(server: server, username: "assistant-preview", password: "synthetic-assistant-password")
        var blocked = false
        do { _ = try await other.query("article_read_draft", ["draft_id": .string(edit.id), "account_id": otherAccount["user_id"]]) }
        catch let error as ClientError { blocked = error == .message("草稿不存在") }
        guard blocked else { throw Failure.failed("Cross-account draft exposed") }
        print("PASS private drafts cannot be read by another signed-in account")
        let imageID = UUID().uuidString.lowercased()
        let icon = try Data(contentsOf: URL(fileURLWithPath: "ios/KnowledgeCenter/Assets.xcassets/AppIcon.appiconset/AppIcon.png"))
        let attachment = try await api.upload("assistant/images/" + imageID, data: icon,
                                             type: "image/png", filename: "synthetic.png", multipart: false)
        guard attachment.id == imageID, try await api.imageData(imageID) != nil else {
            throw Failure.failed("Synthetic draft image missing")
        }
        workspace.attachments = [attachment]
        workspace.imagePreviews[imageID] = icon
        workspace.draft = "Keep this text"
        await workspace.removeAttachment(imageID)
        guard workspace.error == nil, workspace.attachments.isEmpty, workspace.imagePreviews[imageID] == nil,
              workspace.draft == "Keep this text", try await api.imageData(imageID) == nil else {
            throw Failure.failed("Removing a draft image did not clear only the selected image")
        }
        print("PASS unsent attachment removal, preview cleanup and draft text preservation")
        let beforeTheme = workspace.user!
        await workspace.setAppearance(color: "#2563EB", mode: "dark")
        guard workspace.user?["theme_color"].string.uppercased() == "#2563EB", workspace.user?["theme_mode"].string == "dark" else { throw Failure.failed("Appearance did not synchronize") }
        await workspace.setAppearance(color: beforeTheme["theme_color"].string, mode: beforeTheme["theme_mode"].string)
        guard workspace.user?["theme_mode"] == beforeTheme["theme_mode"],
              workspace.user?["theme_color"] == beforeTheme["theme_color"] else { throw Failure.failed("Appearance was not restored") }
        print("PASS account appearance round trip, original synthetic preference restored")
        _ = try await api.command("article_discard_draft", ["draft_id": .string(edit.id), "account_id": account["user_id"],
            "library_id": edit.value["library_id"], "expected_version": edit.value["expected_version"]])
        _ = try await api.command("kb_trash_document", ["document_id": .string(published.id), "expected_hash": afterConflict["content_hash"], "expected_version": afterConflict["lifecycle_version"]])
        // Retain synthetic original in recycle bin; no unrelated records touched.
        try await api.logout(); try await other.logout()
        print("6 mobile REST integration groups passed on fixed synthetic preview 18066.")
    }
}
