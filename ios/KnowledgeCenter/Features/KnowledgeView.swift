import SwiftUI
import PhotosUI
import ImageIO
import UniformTypeIdentifiers

struct KnowledgeView: View {
    @Environment(Workspace.self) private var workspace
    @State private var search = ""
    @State private var results: [JSONValue] = []
    @State private var searching = false
    @State private var showEditor = false
    @State private var showDrafts = false
    @State private var showTrash = false
    @State private var importing = false
    @State private var library = ""
    @State private var pendingTrash: JSONValue?
    @State private var newLibraryName = ""
    @State private var showNewLibrary = false
    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        Label(search.isEmpty ? "最近的资料" : "搜索结果", systemImage: "doc.on.doc")
                            .font(.headline)
                        Text("\(visible.count)").font(.footnote.monospacedDigit()).foregroundStyle(KC.muted)
                        Spacer()
                        if workspace.isDemo { DemoBadge() }
                    }.padding(.vertical, 4).listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: 0))
                }
                if workspace.libraries.count > 1 {
                    Picker("资料库", selection: $library) { Text("全部资料").tag(""); ForEach(workspace.libraries) { Text($0["name"].string).tag($0.id) } }
                }
                if searching { ProgressView("正在检索…") }
                ForEach(visible) { document in
                    NavigationLink { DocumentView(document: document) } label: { DocumentRow(document: document) }
                        .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 12))
                        .swipeActions { Button("移入回收站", systemImage: "trash", role: .destructive) { pendingTrash = document } }
                }
                if visible.isEmpty && !searching {
                    EmptyState(symbol: "books.vertical", title: search.isEmpty ? "这里还没有资料" : "没有找到相关资料", message: search.isEmpty ? "写一篇文章，或者上传一份资料。" : "试试其他关键词。")
                        .listRowBackground(Color.clear)
                }
                if workspace.documents.count >= 100 && search.isEmpty { Text("当前显示最近 100 份资料，使用搜索查找更多内容。").font(.caption).foregroundStyle(.secondary) }
            }
            .workspaceList().navigationTitle("知识库")
            .searchable(text: $search, prompt: "搜索文章与想法")
            .task(id: search) {
                let term = search
                results = []
                searching = !term.isEmpty
                guard searching else { return }
                defer { if !Task.isCancelled { searching = false } }
                do {
                    try await Task.sleep(for: .milliseconds(350))
                    let result = try await workspace.query("kb_search", ["query": .string(term)])
                    try Task.checkCancellation()
                    var seen = Set<String>()
                    results = result["items"].array.compactMap { hit in
                        guard let id = hit["document_id"].string.nonempty, seen.insert(id).inserted else { return nil }
                        var document = hit
                        document["id"] = .string(id)
                        return document
                    }
                } catch { if !Task.isCancelled { workspace.error = error.localizedDescription } }
            }
            .refreshable { await workspace.refresh() }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("回收站", systemImage: "trash") { showTrash = true }.labelStyle(.iconOnly) }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button("新建文章", systemImage: "square.and.pencil") { showEditor = true }
                        Button("草稿箱", systemImage: "tray.full") { showDrafts = true }
                        Button("上传资料", systemImage: "arrow.up.doc") { importing = true }
                        Button("新建资料库", systemImage: "folder.badge.plus") { showNewLibrary = true }
                    } label: { Image(systemName: "plus") }.accessibilityLabel("添加资料")
                }
            }
            .sheet(isPresented: $showEditor) { ArticleEditor() }
            .sheet(isPresented: $showDrafts) { ArticleDraftsView() }
            .sheet(isPresented: $showTrash) { TrashView() }
            .confirmationDialog("移入回收站？", isPresented: Binding(get: { pendingTrash != nil }, set: { if !$0 { pendingTrash = nil } }), titleVisibility: .visible) {
                Button("移入回收站", role: .destructive) {
                    if let document = pendingTrash { Task { await workspace.perform { _ = try await workspace.command("kb_trash_document", lifecycle(document)); await workspace.refresh() } } }
                }
            } message: { Text("文章可在回收站中恢复。") }
            .alert("新建资料库", isPresented: $showNewLibrary) {
                TextField("名称", text: $newLibraryName)
                Button("创建") { Task { await workspace.perform { _ = try await workspace.command("kb_create_library", ["name": .string(newLibraryName)]); newLibraryName = ""; await workspace.refresh() } } }.disabled(newLibraryName.trimmingCharacters(in: .whitespaces).isEmpty)
                Button("取消", role: .cancel) { }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: false) { result in
                Task { await workspace.perform {
                    guard let id = library.nonempty ?? workspace.libraries.first?.id else { throw ClientError.message("请先新建资料库") }
                    let url = try result.get().first!
                    guard url.startAccessingSecurityScopedResource() else { throw ClientError.message("无法访问所选文件") }
                    defer { url.stopAccessingSecurityScopedResource() }
                    let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                    guard size <= 20 * 1024 * 1024 else { throw ClientError.message("请选择 20 MiB 以内的文件") }
                    guard !workspace.isDemo else { throw ClientError.message("演示模式不上传文件；请连接服务器后使用") }
                    _ = try await workspace.client.upload("libraries/\(id)/upload", data: Data(contentsOf: url), type: "application/octet-stream", filename: url.lastPathComponent, multipart: true)
                    await workspace.refresh()
                } }
            }
        }
    }
    private var visible: [JSONValue] {
        let rows = search.isEmpty ? workspace.documents : results
        return library.isEmpty ? rows : rows.filter { $0["library_id"].string == library }
    }
}

func lifecycle(_ doc: JSONValue) -> JSONValue {
    ["document_id": .string(doc.id), "expected_version": doc["lifecycle_version"], "expected_hash": doc["content_hash"]]
}

struct DocumentRow: View {
    @Environment(Workspace.self) private var workspace
    let document: JSONValue
    var inset: CGFloat = 14
    var body: some View {
        HStack(spacing: 14) {
            SymbolTile(symbol: document["source_path"].string.lowercased().hasSuffix("pdf") ? "doc.richtext" : "doc.text")
            VStack(alignment: .leading, spacing: 7) {
                Text(document["title"].string).font(.body.weight(.medium)).foregroundStyle(.primary).lineLimit(2)
                Text(document["text"].string.nonempty ?? Display.timestamp(document["updated_at"].string, timezone: workspace.timezone))
                    .font(.caption).foregroundStyle(.secondary).lineLimit(2)
            }
            Spacer(minLength: 0)
        }.padding(.horizontal, inset).padding(.vertical, 11).contentShape(Rectangle())
    }
}

struct DocumentView: View {
    @Environment(Workspace.self) private var workspace
    let document: JSONValue
    @State private var content: JSONValue?
    @State private var showEditor = false
    @State private var loading = true
    @State private var contentHeight: CGFloat = 400
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Text(document["title"].string).font(.title.weight(.semibold)).tracking(-0.8)
                Label(Display.timestamp(document["updated_at"].string, timezone: workspace.timezone), systemImage: "clock").font(.caption).foregroundStyle(.secondary)
                Divider()
                if loading { ProgressView().frame(maxWidth: .infinity).padding(40) }
                else if let content {
                    if content["format"].string == "html" { MobileContentView(bodyText: content["body"].string, onHeight: { contentHeight = $0 }).frame(height: contentHeight) }
                    else { MarkdownView(text: content["body"].string.nonempty ?? content["items"].array.map { $0["text"].string }.joined(separator: "\n\n")) }
                } else { EmptyState(symbol: "doc.text.magnifyingglass", title: "内容暂不可用", message: "请下拉刷新；资料可能仍在导入中。") }
            }.padding(24).frame(maxWidth: 760)
        }.frame(maxWidth: .infinity).background(KC.card)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { if content?["body"].string.nonempty != nil { ToolbarItem(placement: .topBarTrailing) { Button("编辑", systemImage: "square.and.pencil") { showEditor = true }.labelStyle(.iconOnly) } } }
            .task { await load() }.refreshable { await load() }
            .sheet(isPresented: $showEditor, onDismiss: { Task { await load() } }) { ArticleEditor(existing: content) }
    }
    private func load() async {
        loading = true; defer { loading = false }
        await workspace.perform {
            let suffix = URL(fileURLWithPath: document["source_path"].string).pathExtension.lowercased()
            if ["md", "txt", "html", "htm"].contains(suffix) || workspace.isDemo {
                content = try await workspace.query("kb_read_article", ["document_id": .string(document.id)])
            } else {
                var result = try await workspace.query("kb_read_document", ["document_id": .string(document.id)])
                var chunks = result["items"].array
                while result["next_cursor"] != .null {
                    result = try await workspace.query("kb_read_document", ["document_id": .string(document.id), "revision": result["revision"], "cursor": result["next_cursor"]])
                    chunks += result["items"].array
                    if chunks.count > 3000 { break }
                }
                result["items"] = .array(chunks); content = result
            }
        }
    }
}

struct ArticleEditor: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    var existing: JSONValue? = nil
    var restored: JSONValue? = nil
    @State private var draft: ArticleDraftSession?
    @State private var confirmPublish = false
    @State private var metadata = false
    @State private var showPhotos = false
    @State private var photo: PhotosPickerItem?
    @State private var imageData: String?
    private enum Field { case title, body }
    @FocusState private var focusedField: Field?
    var body: some View {
        NavigationStack {
            Group {
                if let draft {
                    VStack(alignment: .leading, spacing: 10) {
                        TextField("文章标题", text: binding(draft, "title")).font(.title2.weight(.semibold))
                            .focused($focusedField, equals: .title).submitLabel(.done).onSubmit(hideKeyboard)
                            .padding(.horizontal, 20).accessibilityIdentifier("article.title")
                        HStack(alignment: .top) {
                            Text(draft.status).font(.caption).foregroundStyle(draft.syncError ? Color.orange : .secondary)
                                .fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("article.status")
                            Spacer(minLength: 8)
                            Button(draft.syncError ? "重试同步" : "保存") { Task { await draft.sync() } }.font(.caption)
                        }.padding(.horizontal, 20)
                        DisclosureGroup("文章设置", isExpanded: $metadata) {
                            if draft.value["document_id"] == .null {
                                Picker("资料库", selection: binding(draft, "library_id")) { ForEach(workspace.libraries) { Text($0["name"].string).tag($0.id) } }
                                Toggle("参与检索", isOn: Binding(get: { draft.value["search_enabled"].bool }, set: { draft.change("search_enabled", .bool($0)) }))
                            }
                            Text("私人草稿自动保存，发布后才更新文档。关闭编辑器会保留本机恢复副本。").font(.caption).foregroundStyle(.secondary)
                        }.font(.subheadline).padding(.horizontal, 20)
                        Divider()
                        if draft.format == "html" {
                            MobileContentView(bodyText: draft.value["body"].string, mode: "edit", draft: draft, imageData: imageData,
                                onChange: { html, pending in draft.pendingImages = pending; draft.change("body", .string(html)) },
                                onImage: { showPhotos = true })
                                .padding(.horizontal, 18)
                        } else {
                            TextEditor(text: binding(draft, "body")).font(.body).focused($focusedField, equals: .body)
                                .padding(.horizontal, 14).accessibilityIdentifier("article.body")
                        }
                    }.padding(.top, 12).disabled(draft.publishing)
                } else { ProgressView("准备编辑器…") }
            }
            .background(KC.card).navigationTitle("编辑文章").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("保存并返回", systemImage: "chevron.down") { close() }.labelStyle(.iconOnly)
                        .disabled(draft?.publishing == true).accessibilityIdentifier("article.close")
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("发布") { hideKeyboard(); confirmPublish = true }.fontWeight(.semibold)
                        .disabled(draft == nil || draft?.publishing == true || draft?.value["title"].string.trimmingCharacters(in: .whitespaces).isEmpty == true || draft?.value["body"].string.isEmpty == true || (draft?.pendingImages ?? 0) > 0)
                        .accessibilityIdentifier("article.save")
                }
            }
            .modifier(EditorKeyboardControl(id: "article", editing: focusedField != nil))
            .interactiveDismissDisabled()
            .confirmationDialog("发布这份草稿？", isPresented: $confirmPublish, titleVisibility: .visible) {
                Button("确认发布") { Task { if await draft?.publish() == true { dismiss() } } }
                Button("取消", role: .cancel) {}
            } message: { Text("将保存一个新的正式文档版本。原文如有其他改动，会保留草稿并提示冲突。") }
            .task { if draft == nil { draft = ArticleDraftSession(workspace: workspace, existing: existing, restored: restored) } }
            .onChange(of: phase) { _, next in if next != .active { Task { await draft?.preserve() } } }
            .photosPicker(isPresented: $showPhotos, selection: $photo, matching: .images)
            .onChange(of: photo) { _, item in
                Task { await workspace.perform {
                    guard let item, let draft, draft.valid,
                          let raw = try await item.loadTransferable(type: Data.self), raw.count <= 20 * 1024 * 1024,
                          let source = CGImageSourceCreateWithData(raw as CFData, nil),
                          let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 1536, kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary),
                          let data = UIImage(cgImage: image).jpegData(compressionQuality: 0.85), data.count <= 5 * 1024 * 1024 else { return }
                    guard draft.valid else { return }
                    imageData = "data:image/jpeg;base64," + data.base64EncodedString(); photo = nil
                } }
            }
        }
    }
    private func binding(_ draft: ArticleDraftSession, _ key: String) -> Binding<String> {
        Binding(get: { draft.value[key].string }, set: { draft.change(key, .string($0)) })
    }
    private func hideKeyboard() { focusedField = nil; UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil) }
    private func close() { hideKeyboard(); Task { if await draft?.close() == true { dismiss() } } }
}

struct ArticleDraftsView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    @State private var local: [JSONValue] = []
    @State private var remote: [JSONValue] = []
    @State private var selected: JSONValue?
    @State private var deleting: JSONValue?
    @State private var loading = true
    var body: some View {
        NavigationStack {
            List {
                if loading { ProgressView("正在读取草稿…") }
                if !local.isEmpty { Section("本机恢复副本") {
                    ForEach(Array(local.enumerated()), id: \.offset) { _, item in
                        Button { selected = item } label: {
                            Label(item["editor"]["title"].string.nonempty ?? "未命名草稿", systemImage: "doc.badge.clock")
                        }.swipeActions { Button("删除本机副本", role: .destructive) { deleting = item } }
                    }
                } }
                if !remote.isEmpty { Section("服务器私人草稿") {
                    ForEach(remote) { item in
                        Button { Task { await workspace.perform {
                            var value = try await workspace.query("article_read_draft", ["draft_id": .string(item.id), "account_id": workspace.user?["user_id"] ?? .null])
                            value["draft_id"] = .string(item.id); value["account_id"] = workspace.user?["user_id"] ?? .null
                            value["expected_version"] = value["version"]
                            // Save accepts only its write schema, not metadata from the read endpoint.
                            let keys = ["draft_id", "account_id", "library_id", "document_id", "parent_id", "title", "body", "format", "source_url", "search_enabled", "base_hash", "base_version", "expected_version"]
                            var clean: JSONValue = [:]; for key in keys { clean[key] = value[key] }
                            selected = ["editor": clean]
                        } } } label: { Label(item["title"].string.nonempty ?? "未命名草稿", systemImage: "cloud") }
                    }
                } }
                if !loading && local.isEmpty && remote.isEmpty { EmptyState(symbol: "tray", title: "草稿箱是空的", message: "编辑中的文章会自动保留在这里。") }
            }.navigationTitle("草稿箱").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } } }
                .task { await load() }.refreshable { await load() }
                .sheet(item: $selected, onDismiss: { Task { await load() } }) { item in ArticleEditor(restored: item) }
                .confirmationDialog("删除本机恢复副本？", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                    Button("删除本机副本", role: .destructive) { if let item = deleting { Task { await workspace.perform {
                        try await ProtectedDrafts.shared.remove(id: item["editor"]["draft_id"].string, scope: workspace.accountScope); await load()
                    } } } }
                } message: { Text("尚未同步的改动将丢失，服务器已保存的私人草稿保持不变。") }
        }
    }
    private func load() async {
        loading = true; defer { loading = false }
        await workspace.perform { local = try await ProtectedDrafts.shared.read(scope: workspace.accountScope).reversed() }
        if !workspace.isDemo { await workspace.perform { remote = try await workspace.query("article_list_drafts", ["limit": 50])["items"].array.filter { row in !local.contains { $0["editor"]["draft_id"].string == row.id } } } }
    }
}

struct TrashView: View {
    @Environment(Workspace.self) private var workspace
    @Environment(\.dismiss) private var dismiss
    @State private var items: [JSONValue] = []
    @State private var pending: JSONValue?
    var body: some View {
        NavigationStack {
            List {
                ForEach(items) { doc in
                    VStack(alignment: .leading, spacing: 14) {
                        Text(doc["title"].string).font(.headline)
                        HStack { Button("恢复", systemImage: "arrow.uturn.backward") { Task { await workspace.perform { _ = try await workspace.command("kb_restore_document", lifecycle(doc)); await reload(); await workspace.refresh() } } }; Spacer(); Button("彻底删除", systemImage: "trash", role: .destructive) { pending = doc } }.font(.subheadline).buttonStyle(.borderless)
                    }.padding(.vertical, 8)
                }
                if items.isEmpty { EmptyState(symbol: "trash", title: "回收站是空的", message: "移入回收站的文章会显示在这里。").listRowBackground(Color.clear) }
            }.navigationTitle("回收站").navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } } }
                .task { await reload() }.refreshable { await reload() }
                .alert("彻底删除这篇文章？", isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
                    Button("取消", role: .cancel) { pending = nil }
                    Button("彻底删除", role: .destructive) {
                        guard let doc = pending else { return }
                        Task { await workspace.perform { var p = lifecycle(doc); p["confirmed"] = true; _ = try await workspace.command("kb_purge_document", p); await reload(); pending = nil } }
                    }
                } message: { Text("原件及索引会永久清除，无法从回收站恢复。") }
        }
    }
    private func reload() async { await workspace.perform { items = try await workspace.query("kb_list_trash")["items"].array } }
}
