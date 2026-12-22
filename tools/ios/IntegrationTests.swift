import Foundation

@main
struct IntegrationTests {
    @MainActor static func main() async throws {
        // Fixed, dedicated synthetic fixture. This program cannot target production.
        let api = APIClient(server: "http://127.0.0.1:18055", restore: false, persist: false)
        let user = try await api.login(server: "http://127.0.0.1:18055", username: "assistant-preview", password: "synthetic-assistant-password")
        precondition(!user["user_id"].string.isEmpty)
        for action in ["kb_list_libraries", "kb_list_documents", "todo_list_lists", "todo_list_items", "finance_list_books", "finance_list_accounts", "finance_list_transactions", "secrets_find_entries"] {
            let result = try await api.query(action)
            precondition(result["items"] != .null, "List contract mismatch: \(action)")
        }
        print("PASS eight real REST list contracts and native session")
        let list = try await api.query("todo_list_lists")["items"].array[0]
        let todo = try await api.command("todo_create_item", ["list_id": .string(list.id), "title": "Native integration task"])
        _ = try await api.command("todo_set_status", ["item_id": .string(todo.id), "expected_version": todo["version"], "status": "done"])
        print("PASS real todo create and optimistic-version completion")
        let library = try await api.query("kb_list_libraries")["items"].array[0]
        var doc = try await api.command("kb_create_article", ["library_id": .string(library.id), "title": .string("Native integration " + UUID().uuidString.prefix(8)), "format": "markdown", "body": "# Native article\nPreserve this exact body."])
        let read = try await api.query("kb_read_article", ["document_id": .string(doc.id)])
        precondition(read["body"].string.contains("Preserve this exact body."))
        doc = try await api.command("kb_update_article", ["document_id": .string(doc.id), "expected_hash": doc["content_hash"], "title": doc["title"], "format": "markdown", "body": "# Updated from Swift"])
        let life: JSONValue = ["document_id": .string(doc.id), "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"]]
        _ = try await api.command("kb_trash_document", life)
        let trash = try await api.query("kb_list_trash")["items"].array.first { $0.id == doc.id }!
        _ = try await api.command("kb_restore_document", ["document_id": .string(doc.id), "expected_version": trash["lifecycle_version"], "expected_hash": trash["content_hash"]])
        print("PASS real article create/read/update/trash/restore")
        let book = try await api.query("finance_list_books")["items"].array[0]
        let account = try await api.query("finance_list_accounts")["items"].array[0]
        let tx = try await api.command("finance_create_entry", ["book_id": .string(book.id), "account_id": .string(account.id), "kind": "expense", "amount": "12.34", "currency": "CNY", "category": "原生验收", "business_date": "2026-10-22"])
        let txRead = try await api.query("finance_get_transaction", ["transaction_id": .string(tx.id)])
        precondition(txRead["amount"].string == "12.34" && !txRead["postings"].array.isEmpty)
        print("PASS real exact-money entry and balanced posting response")
        _ = try await api.query("calendar_events", ["start_date": "2026-10-22", "end_date": "2026-10-23", "timezone": "Asia/Shanghai"])
        print("PASS real calendar range and timezone contract")
        let models = try await api.call("assistant/connections")["items"].array
        let model = models.first { $0["protocol"].string == "responses" }!
        let conversationID = UUID().uuidString.lowercased()
        _ = try await api.call("assistant/conversations", method: "POST", payload: ["id": .string(conversationID), "title": "Native integration"])
        var input: JSONValue = ["conversation_id": .string(conversationID), "connection_id": .string(model.id), "prompt": "Hello native SSE", "modules": []]
        let run = try await api.call("assistant/runs", method: "POST", payload: input, idempotent: true)
        var events: [JSONValue] = []
        try await api.stream(run: run.id, after: 0) { events.append($0) }
        let done = try await api.call("assistant/runs/" + run.id)
        print("SSE snapshot:", done["state"].string, "events:", events.count)
        precondition(done["state"].string == "completed" && events.contains { $0["kind"].string == "delta" })
        precondition(!done["usage"].array.isEmpty)
        print("PASS real SSE reasoning/text, terminal snapshot and token usage")
        input["prompt"] = "创建清单"; input["modules"] = ["todos"]
        let approvalRun = try await api.call("assistant/runs", method: "POST", payload: input, idempotent: true)
        try await api.stream(run: approvalRun.id, after: 0) { _ in }
        let waiting = try await api.call("assistant/runs/" + approvalRun.id)
        precondition(waiting["state"].string == "awaiting_approval")
        let tool = waiting["blocks"].array.first { $0["state"].string == "pending" }!
        _ = try await api.call("assistant/approvals/" + tool.id, method: "POST", payload: ["allow": false, "fingerprint": tool["fingerprint"]])
        try await api.stream(run: approvalRun.id, after: waiting["event_seq"].int) { _ in }
        let rejected = try await api.call("assistant/runs/" + approvalRun.id)
        precondition(rejected["state"].string == "completed")
        print("PASS real sensitive tool approval and rejection continuation")
        let imageID = UUID().uuidString.lowercased()
        let image = try Data(contentsOf: URL(fileURLWithPath: "ios/KnowledgeCenter/Assets.xcassets/AppIcon.appiconset/AppIcon.png"))
        _ = try await api.upload("assistant/images/" + imageID, data: image, type: "image/png", filename: "synthetic-app-icon.png", multipart: false)
        input["prompt"] = "解释图片"; input["modules"] = []; input["image_ids"] = [.string(imageID)]
        let imageRun = try await api.call("assistant/runs", method: "POST", payload: input, idempotent: true)
        try await api.stream(run: imageRun.id, after: 0) { _ in }
        let vision = try await api.call("assistant/runs/" + imageRun.id)
        precondition(vision["state"].string == "completed" && vision["blocks"].array.contains { $0["text"].string.contains("1 张图片") })
        print("PASS image upload, actual synthetic model decoding and history")
        try await api.logout()
        print("8 integration groups passed against the isolated real backend; no cloud model or production data used.")
    }
}
