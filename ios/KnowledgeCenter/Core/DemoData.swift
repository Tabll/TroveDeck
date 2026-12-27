import Foundation

/// Synthetic data never enters the network client or a real server.
@MainActor
final class DemoData {
    static var reply: String {
        if LanguagePreference.shared.current == .english {
            return """
            ## Turn your notes into action

            Three ideas from your recent reading are worth trying this week.

            ### 01 · Give the content room
            Use spacing and type to show what belongs together. Keep borders for controls and navigation.

            > A quieter page makes the next step easier to find.

            ### 02 · Put one idea to work
            - Add examples to your design system notes.
            - Turn one takeaway into a small task.
            - Review your progress each Friday.

            ### 03 · Try a simple layout
            ```swift
            NavigationStack {
                LibraryView()
            }
            ```

            This **local demo** previews Markdown and streaming. When you connect to your server, the assistant uses the model configured by your admin.
            """
        }
        return """
        ## 让知识，成为下一步行动

        我整理了你最近收藏的资料，发现三个值得继续深入的方向。

        ### 01 · 好的设计，先让内容呼吸
        减少不必要的边框与装饰，建立清晰的层级。把材质留给导航和操作，把空间留给内容。

        > 细节的克制，让重要的事情更容易被看见。

        ### 02 · 从收藏走向实践
        - 阅读《设计系统笔记》，补充组件的使用原则。
        - 把关键结论变成一个可执行的小任务。
        - 每周回顾一次，连接新的想法和已有知识。

        ### 03 · 一个轻量的实践
        ```swift
        NavigationStack {
            LibraryView()
        }
        ```

        这是**本地演示回复**，用于查看 Markdown、流式输出和界面效果。连接你的服务器后，将使用管理员配置的真实模型。
        """
    }
    var documents: [JSONValue] = [
        ["id": "demo-doc-1", "library_id": "demo-library", "title": .string(tr("设计系统笔记")), "source_path": "design.md", "status": "ready", "byte_size": 4832, "updated_at": "2026-10-22T04:20:00Z", "lifecycle_version": 1, "content_hash": .string(String(repeating: "a", count: 64))],
        ["id": "demo-doc-2", "library_id": "demo-library", "title": .string(tr("把阅读变成自己的知识")), "source_path": "reading.md", "status": "ready", "byte_size": 3200, "updated_at": "2026-10-21T13:30:00Z", "lifecycle_version": 1, "content_hash": .string(String(repeating: "b", count: 64))],
        ["id": "demo-doc-3", "library_id": "demo-library", "title": .string(tr("关于长期主义的几个思考")), "source_path": "notes.md", "status": "ready", "byte_size": 2100, "updated_at": "2026-10-20T08:00:00Z", "lifecycle_version": 1, "content_hash": .string(String(repeating: "c", count: 64))]
    ]
    var trash: [JSONValue] = []
    var libraries: [JSONValue] = [["id": "demo-library", "name": .string(tr("个人资料")), "online": true]]
    var lists: [JSONValue] = [["id": "demo-list", "name": .string(tr("我的日常")), "color": "#2b6e5f", "archived": false]]
    var accounts: [JSONValue] = [["id": "demo-account", "book_id": "demo-book", "name": .string(tr("日常账户")), "balance": "42680.50", "currency": "CNY", "kind": "asset"]]
    var todos: [JSONValue] = [
        ["id": "demo-todo-1", "list_id": "demo-list", "title": .string(tr("梳理新一周的阅读计划")), "description": .string(tr("挑选三篇文章，每天留二十分钟给自己。")), "status": "todo", "priority": 2, "version": 1, "due_date": .string(Display.day()), "assignee_type": "human", "updated_at": "2026-10-22T03:00:00Z"],
        ["id": "demo-todo-2", "list_id": "demo-list", "title": .string(tr("完善 TroveDeck 的设计细节")), "description": .string(tr("更少的装饰，更清晰的层级。")), "status": "in_progress", "priority": 3, "version": 1, "due_date": .string(Display.day()), "assignee_type": "human", "updated_at": "2026-10-22T03:00:00Z"],
        ["id": "demo-todo-3", "list_id": "demo-list", "title": .string(tr("回顾本月支出与储蓄")), "description": .string(tr("检查账本，给下一月留一点余地。")), "status": "todo", "priority": 1, "version": 1, "assignee_type": "human", "updated_at": "2026-10-21T03:00:00Z"],
        ["id": "demo-todo-4", "list_id": "demo-list", "title": .string(tr("整理工作台")), "description": "", "status": "done", "priority": 1, "version": 1, "assignee_type": "human", "updated_at": "2026-10-21T03:00:00Z"]
    ]
    var transactions: [JSONValue] = [
        ["id": "demo-tx-1", "book_id": "demo-book", "kind": "expense", "amount": "38.00", "currency": "CNY", "category": .string(tr("餐饮")), "merchant": .string(tr("街角咖啡")), "note": .string(tr("一个安静的下午")), "business_date": .string(Display.day()), "status": "posted", "version": 1],
        ["id": "demo-tx-2", "book_id": "demo-book", "kind": "expense", "amount": "128.00", "currency": "CNY", "category": .string(tr("学习")), "merchant": .string(tr("独立书店")), "note": .string(tr("设计与日常")), "business_date": .string(Display.day()), "status": "posted", "version": 1],
        ["id": "demo-tx-3", "book_id": "demo-book", "kind": "income", "amount": "18600.00", "currency": "CNY", "category": .string(tr("工资")), "merchant": "", "note": .string(tr("十月工资")), "business_date": "2026-10-15", "status": "posted", "version": 1]
    ]
    let connections: [JSONValue] = [["id": "demo-model", "name": "Knowledge Assistant", "model": "Demo · Vision", "kind": "model", "enabled": true, "supports_images": true, "reasoning_options": ["low", "medium", "high"], "default_reasoning": "medium"]]
    let conversations: [JSONValue] = [["id": "demo-conversation", "title": .string(tr("从设计笔记到下一步行动")), "updated_at": "2026-10-22T04:00:00Z", "version": 1, "archived": false]]
    var history: [JSONValue] { [["id": "demo-history", "prompt": .string(tr("帮我整理最近的设计笔记，给我一些行动建议。")), "state": "completed", "model": "Demo · Vision", "created_at": "2026-10-22T04:00:00Z", "blocks": [["key": "answer", "kind": "text", "text": .string(Self.reply)]], "usage": [["id": "demo-usage", "total_tokens": 1834, "input_tokens": 1240, "output_tokens": 594, "cache_read_tokens": 640, "complete": true]]] ] }
    private func demoHit(_ document: JSONValue) -> JSONValue {
        var row = document
        row["document_id"] = row["id"]
        row["chunk_id"] = .string(document.id + "-excerpt")
        row["revision"] = row["content_hash"]
        row["text"] = .string(row["body"].string.nonempty ?? Self.reply)
        row["freshness"] = "current"
        row["location"] = ["chunk_position": 1]
        return row
    }

    func query(_ action: String, _ payload: JSONValue) throws -> JSONValue {
        switch action {
        case "kb_list_libraries": return ["items": .array(libraries)]
        case "kb_list_documents", "kb_search":
            let matches = documents.filter { item in
                let formats = payload["filters"]["formats"].array
                let suffix = URL(fileURLWithPath: item["source_path"].string).pathExtension.lowercased()
                guard (action != "kb_search" || item["search_enabled"] != false),
                      (payload["library_id"].string.isEmpty || item["library_id"] == payload["library_id"]),
                      (payload["library_ids"] == .null || payload["library_ids"].array.contains(item["library_id"])),
                      (formats.isEmpty || formats.contains(.string(suffix))),
                      payload["filters"]["labels"].array.allSatisfy({ item["labels"].array.contains($0) }),
                      (payload["filters"]["ancestor_id"] == .null || payload["filters"]["ancestor_id"] == item["id"]),
                      item["updated_at"].string >= payload["filters"]["updated_since"].string else { return false }
                let term = payload["query"].string
                return term.isEmpty || item["title"].string.localizedCaseInsensitiveContains(term)
                    || (action == "kb_search" && (item["body"].string.nonempty ?? Self.reply).localizedCaseInsensitiveContains(term))
            }
            if action == "kb_list_documents" {
                let limit = payload["limit"].int
                let rows = matches.dropFirst(payload["offset"].int).prefix(limit > 0 ? limit : matches.count)
                return ["items": .array(Array(rows)), "total": .number(Double(matches.count))]
            }
            let term = payload["query"].string
            let hits = matches.map(demoHit).filter { $0["text"].string.localizedCaseInsensitiveContains(term) }
            let titles = matches.filter { row in !hits.contains { $0.id == row.id } }
            return ["items": .array(hits), "title_matches": .array(titles), "mode": "text-only", "degraded": false]
        case "kb_list_trash": return ["items": .array(trash), "total": .number(Double(trash.count))]
        case "kb_read_chunk":
            guard let row = documents.first(where: { $0.id == payload["document_id"].string && $0["search_enabled"] != false }),
                  demoHit(row)["revision"] == payload["revision"], demoHit(row)["chunk_id"] == payload["chunk_id"] else {
                throw ClientError.message(tr("无法核对这条证据，请重新搜索。"))
            }
            return ["items": .array([demoHit(row)])]
        case "kb_read_article", "kb_read_document", "kb_read_trashed_document":
            guard var doc = (documents + trash).first(where: { $0.id == payload["document_id"].string }) else {
                throw ClientError.message(tr("内容暂不可用"))
            }
            if doc["body"].string.isEmpty { doc["body"] = .string(Self.reply); doc["format"] = "markdown" }
            doc["revision"] = payload["revision"]
            doc["items"] = [["text": doc["body"], "location": .string(tr("正文"))]]
            return doc

        case "todo_list_lists": return ["items": .array(lists)]
        case "todo_list_items": return ["items": .array(todos), "total": .number(Double(todos.count))]
        case "finance_list_books": return ["items": [["id": "demo-book", "name": .string(tr("日常账本")), "currency": "CNY"]]]
        case "finance_list_accounts": return ["items": .array(accounts)]
        case "finance_list_transactions": return ["items": .array(transactions), "total": .number(Double(transactions.count))]
        case "finance_get_transaction": return transactions.first { $0.id == payload["transaction_id"].string } ?? .null
        case "secrets_find_entries": return ["items": [["id": "demo-secret", "name": .string(tr("示例服务")), "kind": "login", "category": .string(tr("个人")), "hint": .string(tr("演示条目，无真实凭据")), "version": 1, "updated_at": "2026-10-22T03:00:00Z"]]]
        case "secrets_view": return ["name": .string(tr("示例服务")), "username": "demo@example.test", "password": "demo-only-no-real-secret", "url": "https://example.test", "notes": .string(tr("仅为本地合成演示"))]
        case "calendar_events": return ["items": []]
        default: throw ClientError.message(tr("演示模式尚未提供此操作"))
        }
    }
    func command(_ action: String, _ payload: JSONValue) throws -> JSONValue {
        switch action {
        case "kb_create_library":
            var item = payload; item["id"] = .string(UUID().uuidString); item["online"] = true; libraries.append(item); return item
        case "todo_create_list":
            var item = payload; item["id"] = .string(UUID().uuidString); item["archived"] = false; lists.append(item); return item
        case "todo_set_status":
            if let i = todos.firstIndex(where: { $0.id == payload["item_id"].string }) { todos[i]["status"] = payload["status"]; todos[i]["version"] = .number(Double(todos[i]["version"].int + 1)); return todos[i] }
        case "todo_create_item":
            var item = payload; item["id"] = .string(UUID().uuidString); item["status"] = "todo"; item["version"] = 1; todos.insert(item, at: 0); return item
        case "kb_create_article":
            var item = payload; item["id"] = .string(UUID().uuidString); item["status"] = "ready"; item["lifecycle_version"] = 1
            item["content_hash"] = .string(String(repeating: "a", count: 64)); item["source_path"] = "article.md"; item["updated_at"] = .string(Date.now.ISO8601Format()); documents.insert(item, at: 0); return item
        case "kb_update_article":
            if let i = documents.firstIndex(where: { $0.id == payload["document_id"].string }) {
                documents[i]["body"] = payload["body"]; documents[i]["title"] = payload["title"]; documents[i]["format"] = payload["format"]
                documents[i]["updated_at"] = .string(Date.now.ISO8601Format()); return documents[i]
            }
        case "kb_trash_document":
            if let i = documents.firstIndex(where: { $0.id == payload["document_id"].string }) { let row = documents.remove(at: i); trash.append(row); return row }
        case "kb_restore_document":
            if let i = trash.firstIndex(where: { $0.id == payload["document_id"].string }) { let row = trash.remove(at: i); documents.append(row); return row }
        case "kb_purge_document": trash.removeAll { $0.id == payload["document_id"].string }; return ["ok": true]
        case "finance_create_entry":
            var item = payload; item["id"] = .string(UUID().uuidString); item["status"] = "posted"; item["version"] = 1; transactions.insert(item, at: 0)
            if let i = accounts.firstIndex(where: { $0.id == payload["account_id"].string }),
               let balance = Decimal(string: accounts[i]["balance"].string), let amount = Decimal(string: payload["amount"].string) {
                accounts[i]["balance"] = .string(NSDecimalNumber(decimal: payload["kind"].string == "expense" ? balance - amount : balance + amount).stringValue)
            }
            return item
        default: break
        }
        throw ClientError.message(tr("此演示操作未完成，请刷新后查看"))
    }
}
