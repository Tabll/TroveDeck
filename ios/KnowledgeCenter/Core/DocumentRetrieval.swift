import Foundation

/// A search scope is part of the request identity, including while a previous request is in flight.
struct DocumentSearch: Equatable, Sendable {
    enum Mode: String, CaseIterable, Sendable {
        case search, exact, title
        var label: String {
            switch self {
            case .search: tr("综合搜索")
            case .exact: tr("按原词找")
            case .title: tr("仅标题")
            }
        }
    }
    enum Format: String, CaseIterable, Sendable {
        case all, html, markdown, text, pdf, word, slides, sheets, images, code
        var label: String {
            switch self {
            case .all: tr("全部格式")
            case .html: tr("页面")
            case .markdown: "Markdown"
            case .text: tr("文本")
            case .pdf: "PDF"
            case .word: "Word"
            case .slides: "PowerPoint"
            case .sheets: "Excel / CSV"
            case .images: tr("图片")
            case .code: tr("代码与配置")
            }
        }
        var suffixes: [JSONValue] {
            switch self {
            case .all: []
            case .html: ["html", "htm"]
            case .markdown: ["md"]
            case .text: ["txt"]
            case .pdf: ["pdf"]
            case .word: ["docx"]
            case .slides: ["pptx"]
            case .sheets: ["xlsx", "csv"]
            case .images: ["png", "jpg", "jpeg", "webp"]
            case .code: ["py", "js", "ts", "json", "yaml", "yml"]
            }
        }
    }

    var term = ""
    var library = ""
    var mode: Mode = .search
    var format: Format = .all
    var label = ""
    var days = 0
    var ancestor = ""
    var ancestorTitle = ""
    var trimmed: String { term.trimmingCharacters(in: .whitespacesAndNewlines) }
    var active: Bool { !trimmed.isEmpty }
    var filtered: Bool { !ancestor.isEmpty || !label.isEmpty || format != .all || days > 0 }
    var action: String { mode == .title ? "kb_list_documents" : "kb_search" }

    func payload(at date: Date = .now, offset: Int = 0) -> JSONValue {
        var filters: JSONValue = [:]
        if let tag = label.trimmingCharacters(in: .whitespacesAndNewlines).nonempty { filters["labels"] = [.string(tag)] }
        if format != .all { filters["formats"] = .array(format.suffixes) }
        if !ancestor.isEmpty { filters["ancestor_id"] = .string(ancestor) }
        if days > 0 { filters["updated_since"] = .string(date.addingTimeInterval(-86400 * Double(days)).ISO8601Format()) }
        if mode == .title {
            return ["query": .string(trimmed), "library_id": .text(library.nonempty), "filters": filters,
                    "limit": 20, "offset": .number(Double(offset)), "sort": "title"]
        }
        var body: JSONValue = ["query": .string(trimmed), "intent": .string(mode.rawValue), "top_k": 20, "filters": filters]
        if !library.isEmpty { body["library_ids"] = [.string(library)] }
        return body
    }

    func groups(_ result: JSONValue) -> [JSONValue] {
        var rows: [JSONValue] = []
        let titles = result["title_matches"].array
        for var hit in result["items"].array + titles {
            let id = hit["document_id"].string.nonempty ?? hit.id
            guard !id.isEmpty, library.isEmpty || hit["library_id"].string == library else { continue }
            hit["id"] = .string(id)
            if hit["chunk_id"].string.isEmpty { hit["title_only"] = true }
            if let index = rows.firstIndex(where: { $0.id == id }) {
                let row = rows[index]
                guard hit["revision"] == row["revision"], !hit["chunk_id"].string.isEmpty,
                      hit["chunk_id"] != row["chunk_id"],
                      !row["other_matches"].array.contains(where: { $0["chunk_id"] == hit["chunk_id"] }) else { continue }
                rows[index]["other_matches"] = .array(row["other_matches"].array + [hit])
            } else { rows.append(hit) }
        }
        return rows
    }

    static func notices(_ result: JSONValue) -> [String] {
        let coverage = result["coverage"]
        var notices: [String] = []
        if let notice = result["notice"].string.nonempty { notices.append(serviceText(notice)) }
        else if result["degraded"].bool { notices.append(tr("检索已降级，当前只查原词。")) }
        let missing = coverage["total"].int - coverage["indexed"].int
        if missing > 0 { notices.append(tr("尚无索引的文档数为 {0}。", missing)) }
        if coverage["stale"].int > 0 { notices.append(tr("仍在使用旧版索引的文档数为 {0}。", coverage["stale"].int)) }
        if coverage["unknown"].int > 0 { notices.append(tr("版本未核实的文档数为 {0}。", coverage["unknown"].int)) }
        if coverage["failed"].int > 0 { notices.append(tr("处理失败的文档数为 {0}。", coverage["failed"].int)) }
        if result["candidate_limit_reached"].bool { notices.append(tr("候选结果可能不完整，试试缩小范围。")) }
        return notices
    }
}

struct DocumentEvidence: Sendable {
    let selected: JSONValue
    let items: [JSONValue]

    static func request(_ hit: JSONValue) throws -> JSONValue {
        guard !hit["document_id"].string.isEmpty, !hit["revision"].string.isEmpty, !hit["chunk_id"].string.isEmpty else {
            throw ClientError.message(tr("无法核对这条证据，请重新搜索。"))
        }
        return ["document_id": hit["document_id"], "revision": hit["revision"], "chunk_id": hit["chunk_id"], "neighbors": 1]
    }

    init(hit: JSONValue, response: JSONValue) throws {
        _ = try Self.request(hit)
        let parts = response["items"].array
        let matches = parts.filter { $0["chunk_id"] == hit["chunk_id"] }
        guard matches.count == 1, let match = matches.first,
              parts.allSatisfy({ !$0["chunk_id"].string.isEmpty && $0["revision"] == hit["revision"] && $0["document_id"] == hit["document_id"] }) else {
            throw ClientError.message(tr("无法核对这条证据，请重新搜索。"))
        }
        selected = match
        items = parts
    }

    func link(server: URL) -> URL? {
        guard var components = URLComponents(url: server, resolvingAgainstBaseURL: false) else { return nil }
        components.path = "/app/knowledge"
        components.fragment = nil
        components.user = nil
        components.password = nil
        components.queryItems = [
            URLQueryItem(name: "id", value: selected["document_id"].string),
            URLQueryItem(name: "revision", value: selected["revision"].string),
            URLQueryItem(name: "chunk", value: selected["chunk_id"].string)
        ]
        return components.url
    }

    static func freshness(_ item: JSONValue) -> String {
        switch item["freshness"].string {
        case "stale": return tr("原件已有新版")
        case "unknown": return tr("原件版本未核实")
        default: return item["is_active_revision"] == false || item["historical"].bool ? tr("历史修订") : ""
        }
    }

    static func reasons(_ item: JSONValue) -> String {
        if item["title_only"].bool { return tr("仅标题") }
        return item["match_reasons"].array.compactMap { value -> String? in
            switch value.string {
            case "text": tr("正文原词")
            case "title": tr("标题匹配")
            case "vector": tr("向量匹配")
            default: nil
            }
        }.joined(separator: " · ")
    }

    static func location(_ value: JSONValue) -> String {
        func range(_ first: Int, _ last: Int) -> String { last > first ? "\(first)–\(last)" : String(first) }
        var fields: [String] = []
        let path = value["heading_path"].array.map(\.string).joined(separator: " › ")
        if let heading = path.nonempty ?? value["heading"].string.nonempty ?? value["section"].string.nonempty { fields.append(heading) }
        let page = max(value["page_start"].int, value["page"].int)
        if page > 0 { fields.append(tr("第 {0} 页", range(page, value["page_end"].int))) }
        if value["slide"].int > 0 { fields.append(tr("第 {0} 张", value["slide"].int)) }
        if let sheet = value["sheet"].string.nonempty { fields.append(sheet) }
        if value["table"].int > 0 { fields.append(tr("表 {0}", value["table"].int)) }
        let row = max(value["row"].int, value["row_start"].int)
        if row > 0 { fields.append(tr("第 {0} 行", range(row, value["row_end"].int))) }
        if value["line_start"].int > 0 { fields.append(tr("源文件第 {0} 行", range(value["line_start"].int, value["line_end"].int))) }
        if value["paragraph"].int > 0 { fields.append(tr("段落 {0}", value["paragraph"].int)) }
        if value["chunk_position"].int > 0 { fields.append(tr("片段 {0}", value["chunk_position"].int)) }
        return fields.joined(separator: " · ").nonempty ?? value.string
    }
}
