import Foundation

/// Accept canonical paths only. Always resolve incoming IDs with a fresh authorized query.
struct PageReference: Hashable, Identifiable, Sendable {
    let document: String
    let block: String?
    let embedded: Bool
    var id: String { path }
    var path: String {
        "/app/knowledge?id=" + document + (block.map { "&block=" + $0 } ?? "") + (embedded ? "&embed=1" : "")
    }
    static func valid(_ value: String) -> Bool {
        UUID(uuidString: value)?.uuidString.lowercased() == value
    }
    init?(document: String, block: String? = nil, embedded: Bool = false) {
        guard Self.valid(document), block.map(Self.valid) ?? !embedded else { return nil }
        self.document = document
        self.block = block
        self.embedded = embedded
    }
    init?(_ path: String) {
        guard let items = URLComponents(string: path)?.queryItems, let document = items.first?.value else { return nil }
        self.init(document: document, block: items.first(where: { $0.name == "block" })?.value, embedded: items.count == 3)
        guard path == self.path else { return nil }
    }
    func insertion(_ label: String, format: String) -> String {
        guard format == "markdown" else { return label + " " + path + " " }
        var safe = ""
        for ch in label {
            if "\\`*_[]<>".contains(ch) { safe.append("\\") }
            safe.append(ch.isNewline ? " " : ch)
        }
        return "[" + safe + "](" + path + ")"
    }
}

struct PageLinkInsertion: Identifiable, Equatable {
    let id = UUID()
    let reference: PageReference
    let label: String
    var payload: JSONValue { ["label": .string(label), "href": .string(reference.path)] }

    func inserting(in body: String, format: String, selection: NSRange?) -> (body: String, caret: Int) {
        let target = selection.flatMap { Range($0, in: body) }
        let range = target ?? (body.endIndex..<body.endIndex)
        let prefix = target == nil && !body.isEmpty && !body.hasSuffix("\n") ? "\n" : ""
        let text = prefix + reference.insertion(label, format: format)
        let result = body.replacingCharacters(in: range, with: text)
        return (result, body[..<range.lowerBound].utf16.count + text.utf16.count)
    }
}

enum DocumentBlocks {
    static func baseline(_ doc: JSONValue) -> JSONValue {
        ["document_id": .string(doc.id), "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"]]
    }
    static func template(_ row: JSONValue, values: [String: String]? = nil) -> JSONValue {
        var data: JSONValue = ["template_id": .string(row.id), "template_version": row["version"]]
        if let values { data["values"] = .object(values.mapValues(JSONValue.string)) }
        return data
    }
    static func request(_ doc: JSONValue, blocks: [JSONValue], model: String, instruction: String, ask: Bool) throws -> JSONValue {
        let ids = blocks.map { $0["block_id"].string }
        let prompt = instruction.trimmingCharacters(in: .whitespacesAndNewlines)
        guard (1...20).contains(ids.count), Set(ids).count == ids.count, ids.allSatisfy(PageReference.valid),
              blocks.allSatisfy({ $0["document_id"].string == doc.id && (ask || $0["editable"].bool) }),
              !model.isEmpty, !prompt.isEmpty, prompt.unicodeScalars.count <= 4000, doc["search_enabled"].bool else {
            throw ClientError.message(tr("请检查段落、模型和要求。"))
        }
        var data = baseline(doc)
        data["block_ids"] = .array(ids.map(JSONValue.string))
        data["instruction"] = .string(prompt)
        data["connection_id"] = .string(model)
        data["ask_only"] = .bool(ask)
        return data
    }
    static func decision(_ artifact: JSONValue, selected: Set<Int>, reject: Bool = false) throws -> JSONValue {
        guard artifact["kind"].string == "paragraphs", artifact["state"].string == "proposed" else {
            throw ClientError.message(tr("此提案已处理，请刷新。"))
        }
        var data: JSONValue = ["expected_version": artifact["version"], "fingerprint": artifact["fingerprint"],
                               "operation": reject ? "reject" : "paragraphs", "confirmed": .bool(!reject)]
        if !reject {
            let payload = artifact["payload"]
            guard artifact["conflict"].string.isEmpty, !artifact["source_unavailable"].bool, !selected.isEmpty,
                  selected.allSatisfy(payload["changes"].array.indices.contains) else {
                throw ClientError.message(tr("请先核对并勾选需要采纳的段落。"))
            }
            data["library_id"] = payload["library_id"]
            data["selected"] = .array(selected.sorted().map { .number(Double($0)) })
        }
        return data
    }

    /// Metadata from the read endpoint must not be echoed into draft writes.
    static func editor(_ value: JSONValue, draftID: String, accountID: JSONValue) -> JSONValue {
        var clean: JSONValue = ["draft_id": .string(draftID), "account_id": accountID, "expected_version": value["version"]]
        for key in ["library_id", "document_id", "parent_id", "title", "body", "format", "source_url",
                    "search_enabled", "base_hash", "base_version"] { clean[key] = value[key] }
        return ["id": .string(draftID), "editor": clean]
    }
}

extension Workspace {
    func openPrivateDraft(_ id: String) async throws -> JSONValue {
        let account = user?["user_id"] ?? .null
        let scope = accountScope
        let value = try await query("article_read_draft", ["draft_id": .string(id), "account_id": account])
        guard accountScope == scope, !Task.isCancelled else { throw CancellationError() }
        return DocumentBlocks.editor(value, draftID: id, accountID: account)
    }
}
