import SwiftUI

struct TurnInspector: View {
    @Environment(Workspace.self) private var workspace
    let run: JSONValue?
    @State private var selectedSource: JSONValue?
    @State private var tool: PageTool?
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text(tr("本轮详情")).font(.title3.weight(.semibold))
                if let run {
                    let activity = AssistantActivity(run, paused: workspace.streamNotice != nil)
                    Text(run["prompt"].string.nonempty ?? tr("图片对话"))
                        .font(.subheadline).foregroundStyle(KC.muted).lineLimit(3)
                    if !run["sources"].array.isEmpty {
                        Text(tr("引用来源")).font(.headline)
                        ForEach(Array(run["sources"].array.enumerated()), id: \.element.id) { index, source in
                            Button { selectedSource = source } label: {
                                HStack(spacing: 10) {
                                    Text("\(index + 1)").font(.footnote.monospacedDigit()).foregroundStyle(.secondary)
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(source["available"].bool ? source["title"].string : tr("来源不可用"))
                                            .font(.subheadline.weight(.medium)).multilineTextAlignment(.leading)
                                        if source["available"].bool {
                                            Text(source["kind"].string == "web" ? tr("网页快照") : source["historical"].bool ? tr("引用时版本") : tr("资料片段"))
                                                .font(.caption).foregroundStyle(KC.muted)
                                        }
                                    }
                                    Spacer()
                                    Image(systemName: source["available"].bool ? "chevron.right" : "lock").font(.caption)
                                }.frame(minHeight: 44).contentShape(Rectangle())
                            }.buttonStyle(.plain).disabled(!source["available"].bool)
                        }
                    }
                    if !run["artifacts"].array.isEmpty {
                        Text(tr("对话成果")).font(.headline)
                        ForEach(run["artifacts"].array) { artifact in
                            if artifact["kind"].string == "paragraphs" && !workspace.isDemo {
                                Button(artifact["title"].string.nonempty ?? tr("修改建议"), systemImage: "text.badge.checkmark") {
                                    tool = .review(artifact.id)
                                }
                            } else {
                                Label(artifact["title"].string.nonempty ?? tr("未命名成果"),
                                      systemImage: artifact["kind"].string == "document" ? "doc" : "checklist")
                                    .font(.subheadline)
                            }
                        }
                        if !workspace.isDemo {
                            Link(tr("在网页审阅成果"), destination: workspace.client.baseURL.appendingPathComponent("app/assistant"))
                                .font(.footnote).frame(minHeight: 44)
                        }
                    }
                    if !activity.steps.isEmpty {
                        Text(tr("执行过程")).font(.headline)
                        AssistantTrace(activity: activity, alwaysOpen: true)
                    } else {
                        Text(activity.live ? activity.summary : tr("本轮没有可展开的执行记录。"))
                            .font(.subheadline).foregroundStyle(KC.muted)
                    }
                    if activity.attention {
                        Label(tr("请在对话中核对操作。"), systemImage: "exclamationmark.circle")
                            .font(.footnote).foregroundStyle(KC.warning)
                    }
                } else {
                    Text(tr("开始对话后，可以在这里核对工具记录、来源与成果。")).foregroundStyle(KC.muted)
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(20)
        }.background(KC.canvas).id(run?.id)
            .sheet(item: $tool) { PageToolSheet(tool: $0) }
            .sheet(item: $selectedSource) { source in SourceExcerpt(source: source) }
            .onChange(of: run?.id) { _, _ in selectedSource = nil }
    }
}

private struct SourceExcerpt: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    let source: JSONValue
    @State private var result: JSONValue?
    @State private var failed = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let value = result {
                        Text(value["title"].string).font(.title3.bold())
                        if let location = DocumentEvidence.location(value["location"]).nonempty {
                            Text(location).font(.caption).foregroundStyle(KC.muted)
                        }
                        Text(value["text"].string).lineSpacing(5).textSelection(.enabled)
                        if let warning = DocumentEvidence.freshness(value).nonempty {
                            Text(warning).font(.footnote).foregroundStyle(KC.warning)
                        }
                        if !value["chunk_id"].string.isEmpty && !value["revision"].string.isEmpty {
                            NavigationLink(tr("查看原文与上下文")) {
                                DocumentView(document: [
                                    "id":value["document_id"], "document_id":value["document_id"],
                                    "chunk_id":value["chunk_id"], "revision":value["revision"], "title":value["title"]
                                ])
                            }
                        }
                        if value["kind"].string == "web", let url = URL(string: value["url"].string),
                           ["http", "https"].contains(url.scheme), url.host != nil, url.user == nil, url.password == nil {
                            Link(tr("打开原网页"), destination: url).frame(minHeight: 44)
                        }
                    } else if failed {
                        EmptyState(symbol: "doc.questionmark", title: tr("暂时无法读取引用"), message: tr("请核对连接和原资料的访问权限。"))
                    } else { ProgressView(tr("正在读取引用…")) }
                }.padding(20).frame(maxWidth: 680, alignment: .leading)
            }
            .navigationTitle(tr("引用片段")).navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { dismiss() } } }
            .task(id: source.id) {
                guard !workspace.isDemo, source["available"].bool, UUID(uuidString: source.id) != nil else {
                    failed = true
                    return
                }
                let scope = workspace.accountScope
                do {
                    let detail = try await workspace.client.call("assistant/sources/" + source.id)
                    guard !Task.isCancelled, scope == workspace.accountScope else { return }
                    guard detail.id == source.id, detail["available"].bool else { failed = true; return }
                    result = detail
                } catch {
                    guard !Task.isCancelled, scope == workspace.accountScope else { return }
                    if error as? ClientError == .unauthenticated { workspace.expireSession() }
                    failed = true
                }
            }
        }
    }
}
