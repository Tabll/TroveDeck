import Foundation

@MainActor
func verifyDocumentBlocks(_ workspace: Workspace, store: ProtectedDrafts) async throws {
    let api = workspace.client
    guard api.baseURL.absoluteString == "http://127.0.0.1:18066",
          workspace.user?["username"].string == "assistant-member", let library = workspace.libraries.first?.id,
          let model = workspace.models.first(where: { $0["name"].string == "Synthetic · Responses" }) else {
        throw ClientError.message("Expected the synthetic mobile preview and model")
    }
    let title = "iOS 段落 \(UUID().uuidString.prefix(7))"
    let doc = try await api.command("kb_create_article", ["library_id": .string(library), "title": .string(title),
        "body": "<h2>季度总结</h2><p>确认<strong>七天</strong>退货。</p><p>负责人 {{姓名}}</p>"])
    let key: JSONValue = ["document_id": .string(doc.id), "with_blocks": true]
    let current = try await api.query("kb_read_article", key)
    let baseline = DocumentBlocks.baseline(current)
    let blocks = try await api.query("kb_read_blocks", baseline)["items"].array
    guard blocks.count == 3, let ref = PageReference(document: doc.id, block: blocks[1]["block_id"].string, embedded: true),
          current["body"].string.contains(ref.block!), current["content_hash"] == doc["content_hash"] else {
        throw ClientError.message("Missing stable editor markers")
    }
    let peer = try await api.command("kb_create_article", ["library_id": .string(library), "title": .string(title + " 链接"),
        "body": .string("<p><a href=\"\(ref.path)\">阅读</a></p>")])
    let incoming = try await api.query("kb_document_links", ["document_id": .string(doc.id), "direction": "incoming"])
    let nav = try await api.query("kb_document_navigation", ["document_id": .string(peer.id)])
    guard incoming["items"].array.first?["document_id"].string == peer.id && nav["document"].id == peer.id else {
        throw ClientError.message("Backlink or authorized resolution failed")
    }
    var save = baseline
    save["name"] = .string(title)
    let template = try await api.command("kb_save_template", save)
    var params = DocumentBlocks.template(template, values: ["姓名": "小林"])
    let preview = try await api.query("kb_preview_template", params)
    guard preview["text"].string.contains("负责人 小林") else { throw ClientError.message("Template preview") }
    params["title"] = .string(title + " 发布")
    params["search_enabled"] = false
    let draft = try await api.command("kb_use_template", params)
    let pending = try await workspace.openPrivateDraft(draft.id)
    let copy = ArticleDraftSession(workspace: workspace, restored: pending, store: store)
    guard await copy.publish() else { throw ClientError.message(copy.status) }
    let rows = try await api.query("kb_template_pages", ["template_id": .string(template.id), "field": "姓名", "value": "小林"])
    guard rows["total"].int == 1, let created = rows["items"].array.first?["document_id"].string else {
        throw ClientError.message("Template rollup failed")
    }
    var archive = DocumentBlocks.template(template)
    archive["archived"] = true
    archive["expected_archived"] = false
    _ = try await api.command("kb_archive_template", archive)
    print("PASS iOS current IDs, reverse links, variable preview, explicit draft publication, rollup and archive")

    let input = try DocumentBlocks.request(current, blocks: [blocks[0], blocks[1]], model: model.id, instruction: "逐段润色", ask: false)
    var run = try await api.call("assistant/paragraph-runs", method: "POST", payload: input, idempotent: true)
    for _ in 0..<100 where ["queued", "running"].contains(run["state"].string) {
        try await Task.sleep(for: .milliseconds(250))
        run = try await api.call("assistant/runs/" + run.id)
    }
    guard run["state"] == "completed", let artifact = run["artifacts"].array.first else {
        throw ClientError.message("No synthetic proposal " + run["state"].string)
    }
    let detail = try await api.call("assistant/artifacts/" + artifact.id)
    let choice = try DocumentBlocks.decision(detail, selected: [1])
    let receipt = try await api.call("assistant/artifacts/" + artifact.id + "/decision", method: "POST", payload: choice, idempotent: true)
    let snapshot = try await workspace.openPrivateDraft(receipt["receipt"]["draft_id"].string)
    let proposal = ArticleDraftSession(workspace: workspace, restored: snapshot, store: store)
    let before = try await api.query("kb_read_article", key)
    guard before["content_hash"] == current["content_hash"], proposal.id != draft.id,
          proposal.value["body"].string.contains("<strong>七天</strong>"), await proposal.publish() else {
        throw ClientError.message("Proposal changed original or lost rich text: " + proposal.status)
    }
    let edited = try await api.query("kb_read_blocks", ["document_id": .string(doc.id)])["items"].array
    let outgoing = try await api.query("kb_document_links", ["document_id": .string(peer.id)])
    guard edited.map({ $0["block_id"] }) == blocks.map({ $0["block_id"] }), edited[0]["text"] == blocks[0]["text"],
          edited[1]["text"].string.hasPrefix("合成建议"), outgoing["items"].array.first?["excerpt"] == edited[1]["text"] else {
        throw ClientError.message("Wrong selected change, lost identity or stale excerpt")
    }
    do {
        _ = try await api.query("kb_read_blocks", baseline)
        throw ClientError.message("Stale version accepted")
    } catch let error as ClientError where error == .message(serviceText("原文或设置已变化，请重新读取段落")) {}
    for id in [created, peer.id, doc.id] {
        let latest = try await api.query("kb_document_navigation", ["document_id": .string(id)])["document"]
        _ = try await api.command("kb_trash_document", DocumentBlocks.baseline(latest))
    }
    print("PASS iOS synthetic proposal, selective adoption, separate draft, preserved formatting, stable live excerpt and conflict")
}
