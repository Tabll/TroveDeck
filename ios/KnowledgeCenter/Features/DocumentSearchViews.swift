import SwiftUI

struct DocumentSearchFilters: View {
    @Binding var search: DocumentSearch
    @Environment(\.dismiss) private var dismiss
    @State private var draft: DocumentSearch

    init(search: Binding<DocumentSearch>) {
        _search = search
        _draft = State(initialValue: search.wrappedValue)
    }

    var body: some View {
        NavigationStack {
            Form {
                Picker(tr("查找方式"), selection: $draft.mode) {
                    ForEach(DocumentSearch.Mode.allCases, id: \.rawValue) { mode in Text(mode.label).tag(mode) }
                }
                Picker(tr("文件格式"), selection: $draft.format) {
                    ForEach(DocumentSearch.Format.allCases, id: \.rawValue) { format in Text(format.label).tag(format) }
                }
                Picker(tr("更新时间"), selection: $draft.days) {
                    Text(tr("全部时间")).tag(0)
                    Text(tr("近 7 天")).tag(7)
                    Text(tr("近 30 天")).tag(30)
                    Text(tr("近 90 天")).tag(90)
                }
                TextField(tr("按标签筛选"), text: $draft.label)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                if !draft.ancestor.isEmpty {
                    LabeledContent(tr("本页及子页"), value: draft.ancestorTitle)
                    Button(tr("移除本页范围")) { draft.ancestor = ""; draft.ancestorTitle = "" }
                }
                Button(tr("清除筛选")) { draft = DocumentSearch(term: search.term, library: search.library) }
            }
            .navigationTitle(tr("查找方式")).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(tr("取消")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(tr("完成")) { search = draft; dismiss() }.disabled(draft.label.count > 32)
                }
            }
        }
    }
}

struct DocumentResultRow: View {
    let hit: JSONValue
    @State private var expanded = false

    var body: some View {
        let others = hit["other_matches"].array
        NavigationLink { DocumentView(document: hit) } label: {
            DocumentRow(document: hit)
        }.accessibilityIdentifier("documents.match." + hit.id)
        if !others.isEmpty {
            Button {
                expanded.toggle()
            } label: {
                Label(expanded ? tr("收起其他片段") : tr("另有 {0} 个匹配片段", others.count),
                      systemImage: expanded ? "chevron.up" : "chevron.down").font(.footnote)
            }.buttonStyle(.borderless)
            if expanded {
                ForEach(Array(others.enumerated()), id: \.offset) { _, item in
                    NavigationLink { DocumentView(document: item) } label: { DocumentRow(document: item) }
                }
            }
        }
    }
}

struct PinnedExcerpt: View {
    @Environment(Workspace.self) private var workspace
    let evidence: DocumentEvidence
    let current: () -> Void
    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(tr("固定证据"), systemImage: "pin").font(.headline)
            if let date = evidence.selected["indexed_at"].string.nonempty {
                Text(tr("解析于 {0}", Display.timestamp(date, timezone: workspace.timezone)))
                    .font(.caption).foregroundStyle(KC.muted)
            }
            if let warning = DocumentEvidence.freshness(evidence.selected).nonempty {
                Text(warning).font(.footnote).foregroundStyle(KC.warning)
            }
            ForEach(Array((expanded ? evidence.items : [evidence.selected]).enumerated()), id: \.offset) { _, item in
                let selected = item["chunk_id"] == evidence.selected["chunk_id"]
                VStack(alignment: .leading, spacing: 6) {
                    Text(selected ? tr("命中片段") : tr("相邻片段")).font(.caption.bold()).foregroundStyle(KC.accent)
                    Text(DocumentEvidence.location(item["location"])).font(.caption).foregroundStyle(KC.muted)
                    Text(item["text"].string).textSelection(.enabled).lineSpacing(4)
                }
                .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                .background(selected ? KC.accent.opacity(0.10) : KC.soft, in: RoundedRectangle(cornerRadius: 12))
            }
            if evidence.items.count > 1 {
                Button(expanded ? tr("收起上下文") : tr("查看上下文")) { expanded.toggle() }
                    .accessibilityIdentifier("documents.context")
            }
            if !workspace.isDemo, let url = evidence.link(server: workspace.client.baseURL) {
                ShareLink(item: url) { Label(tr("分享证据链接"), systemImage: "square.and.arrow.up") }
            }
            Button(tr("打开当前文档"), action: current).accessibilityIdentifier("documents.current")
        }.buttonStyle(.bordered)
    }
}
