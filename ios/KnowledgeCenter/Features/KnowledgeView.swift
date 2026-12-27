import SwiftUI
import PhotosUI
import ImageIO
import UniformTypeIdentifiers

struct KnowledgeView: View {
    @Environment(Workspace.self) private var workspace
    private struct SearchKey: Equatable {
        let request: DocumentSearch
        let account: String
        let refresh: Int
        let offset: Int
    }
    @State private var search = DocumentSearch()
    @State private var searchPresented = false
    @State private var showFilters = false
    @State private var response: JSONValue = .null
    @State private var loaded: SearchKey?
    @State private var refreshSearch = 0
    @State private var searchError = ""
    @State private var titleOffset = 0
    private var key: SearchKey { SearchKey(request: search, account: workspace.accountScope, refresh: refreshSearch, offset: titleOffset) }
    private var library: String { search.library }
    @State private var searching = false
    @State private var showEditor = false
    @State private var showDrafts = false
    @State private var showTrash = false
    @State private var tool: PageTool?
    @State private var importing = false
    @State private var pendingTrash: JSONValue?
    @State private var newLibraryName = ""
    @State private var showNewLibrary = false
    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        Label(search.active ? tr("搜索结果") : tr("最近的资料"), systemImage: "doc.on.doc")
                            .font(.headline)
                        Text("\(visible.count)").font(.footnote.monospacedDigit()).foregroundStyle(KC.muted)
                        Spacer()
                        if workspace.isDemo { DemoBadge() }
                    }.padding(.vertical, 4).listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: 0))
                }
                if workspace.libraries.count > 1 {
                    Picker(tr("资料库"), selection: Binding(get: { library }, set: {
                        search.library = $0; search.ancestor = ""; search.ancestorTitle = ""
                    })) { Text(tr("全部资料")).tag(""); ForEach(workspace.libraries) { Text($0["name"].string).tag($0.id) } }
                }
                if search.active || search.filtered || search.mode != .search {
                    Button { showFilters = true } label: {
                        HStack {
                            Label(search.mode.label, systemImage: "slider.horizontal.3")
                            Spacer()
                            Text([search.ancestorTitle, search.label, search.format == .all ? "" : search.format.label,
                                  search.days == 0 ? "" : tr("近 {0} 天", search.days)]
                                .filter { !$0.isEmpty }.joined(separator: " · "))
                                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                    }
                }
                if searching { ProgressView(tr("正在检索…")) }
                if loaded == key && search.active {
                    if !searchError.isEmpty {
                        Text(searchError).foregroundStyle(KC.warning)
                        Button(tr("重试")) { refreshSearch += 1 }
                    } else {
                        ForEach(DocumentSearch.notices(response), id: \.self) { notice in
                            Text(notice).font(.footnote).foregroundStyle(KC.warning)
                        }
                    }
                }
                ForEach(visible) { document in
                    if search.active {
                        DocumentResultRow(hit: document)
                    } else {
                        NavigationLink { DocumentView(document: document) } label: { DocumentRow(document: document) }
                            .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 12))
                            .swipeActions { Button(tr("移入回收站"), systemImage: "trash", role: .destructive) { pendingTrash = document } }
                            .contextMenu {
                                Button(tr("搜索本页及子页"), systemImage: "text.magnifyingglass") {
                                    search.library = document["library_id"].string
                                    search.ancestor = document.id
                                    search.ancestorTitle = document["title"].string
                                    searchPresented = true
                                }
                            }
                    }
                }
                if loaded == key && search.mode == .title && search.active && searchError.isEmpty
                    && (titleOffset > 0 || response["total"].int > 20) {
                    HStack {
                        Button(tr("上一页")) { titleOffset -= 20 }.disabled(titleOffset == 0)
                        Spacer()
                        Text("\(titleOffset / 20 + 1) / \(max(1, (response["total"].int + 19) / 20))")
                            .font(.footnote.monospacedDigit())
                        Spacer()
                        Button(tr("下一页")) { titleOffset += 20 }
                            .disabled(titleOffset >= 100000 || titleOffset + 20 >= response["total"].int)
                    }.buttonStyle(.borderless)
                }
                if visible.isEmpty && !searching && searchError.isEmpty {
                    EmptyState(symbol: "books.vertical", title: search.active ? tr("没有找到相关资料") : tr("这里还没有资料"), message: search.active ? tr("试试其他关键词。") : tr("写一篇文章，或者上传一份资料。"))
                        .listRowBackground(Color.clear)
                }
                if workspace.documents.count >= 100 && !search.active { Text(tr("当前显示最近 100 份资料，使用搜索查找更多内容。")).font(.caption).foregroundStyle(.secondary) }
            }
            .workspaceList().navigationTitle(tr("知识库"))
            .searchable(text: $search.term, isPresented: $searchPresented,
                        placement: .navigationBarDrawer(displayMode: .always), prompt: tr("搜索文章与想法"))
            .task(id: key) { await retrieve(key) }
            .onChange(of: search) { _, _ in titleOffset = 0 }
            .refreshable { await workspace.refresh(); refreshSearch += 1 }
            .sheet(isPresented: $showFilters) { DocumentSearchFilters(search: $search) }
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button(tr("回收站"), systemImage: "trash") { showTrash = true }.labelStyle(.iconOnly) }
                ToolbarItem(placement: .topBarTrailing) {
                    Button(tr("查找方式"), systemImage: "slider.horizontal.3") { showFilters = true }
                        .labelStyle(.iconOnly).accessibilityIdentifier("documents.filters")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button(tr("新建文章"), systemImage: "square.and.pencil") { showEditor = true }
                        Button(tr("草稿箱"), systemImage: "tray.full") { showDrafts = true }
                        if !workspace.isDemo {
                            Button(tr("空间模板"), systemImage: "doc.on.doc") { tool = .templates(library, nil) }
                            Button(tr("修改建议"), systemImage: "text.badge.checkmark") { tool = .inbox }
                        }
                        Button(tr("上传资料"), systemImage: "arrow.up.doc") { importing = true }
                        Button(tr("新建资料库"), systemImage: "folder.badge.plus") { showNewLibrary = true }
                    } label: { Image(systemName: "plus") }.accessibilityLabel(tr("添加资料"))
                }
            }
            .sheet(isPresented: $showEditor) { ArticleEditor() }
            .sheet(item: $tool) { PageToolSheet(tool: $0) }
            .sheet(isPresented: $showDrafts) { ArticleDraftsView() }
            .sheet(isPresented: $showTrash) { TrashView() }
            .confirmationDialog(tr("移入回收站？"), isPresented: Binding(get: { pendingTrash != nil }, set: { if !$0 { pendingTrash = nil } }), titleVisibility: .visible) {
                Button(tr("移入回收站"), role: .destructive) {
                    if let document = pendingTrash { Task { await workspace.perform { _ = try await workspace.command("kb_trash_document", lifecycle(document)); await workspace.refresh() } } }
                }
            } message: { Text(tr("文章可在回收站中恢复。")) }
            .alert(tr("新建资料库"), isPresented: $showNewLibrary) {
                TextField(tr("名称"), text: $newLibraryName)
                Button(tr("创建")) { Task { await workspace.perform { _ = try await workspace.command("kb_create_library", ["name": .string(newLibraryName)]); newLibraryName = ""; await workspace.refresh() } } }.disabled(newLibraryName.trimmingCharacters(in: .whitespaces).isEmpty)
                Button(tr("取消"), role: .cancel) { }
            }
            .fileImporter(isPresented: $importing, allowedContentTypes: [.data], allowsMultipleSelection: false) { result in
                Task { await workspace.perform {
                    guard let id = library.nonempty ?? workspace.libraries.first?.id else { throw ClientError.message(tr("请先新建资料库")) }
                    let url = try result.get().first!
                    guard url.startAccessingSecurityScopedResource() else { throw ClientError.message(tr("无法访问所选文件")) }
                    defer { url.stopAccessingSecurityScopedResource() }
                    let size = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                    guard size <= 20 * 1024 * 1024 else { throw ClientError.message(tr("请选择 20 MiB 以内的文件")) }
                    guard !workspace.isDemo else { throw ClientError.message(tr("演示模式不上传文件；请连接服务器后使用")) }
                    _ = try await workspace.client.upload("libraries/\(id)/upload", data: Data(contentsOf: url), type: "application/octet-stream", filename: url.lastPathComponent, multipart: true)
                    await workspace.refresh()
                } }
            }
        }
    }
    private var visible: [JSONValue] {
        if search.active { return loaded == key ? search.groups(response) : [] }
        return library.isEmpty ? workspace.documents : workspace.documents.filter { $0["library_id"].string == library }
    }
    private func retrieve(_ request: SearchKey) async {
        guard key == request else { return }
        loaded = nil; response = .null; searchError = ""; searching = request.request.active
        guard searching else { return }
        defer { if key == request && !Task.isCancelled { searching = false } }
        do {
            try await Task.sleep(for: .milliseconds(350))
            let query = request.request
            let result = try await workspace.query(query.action, query.payload(offset: request.offset))
            guard key == request, !Task.isCancelled else { return }
            response = result; loaded = request
        } catch {
            guard key == request, !Task.isCancelled else { return }
            if error as? ClientError == .unauthenticated { workspace.expireSession() }
            searchError = error.localizedDescription; loaded = request
        }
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
                if let why = DocumentEvidence.reasons(document).nonempty {
                    Text(why).font(.caption).foregroundStyle(KC.accent)
                }
                if let text = document["text"].string.nonempty {
                    Text(text).font(.subheadline).foregroundStyle(.secondary).lineLimit(3)
                    Text(DocumentEvidence.location(document["location"])).font(.caption).foregroundStyle(.secondary)
                    if let warning = DocumentEvidence.freshness(document).nonempty {
                        Text(warning).font(.caption).foregroundStyle(KC.warning)
                    }
                } else {
                    if document["title_only"].bool {
                        Text(tr("仅标题匹配，未显示正文证据")).font(.caption).foregroundStyle(.secondary)
                    }
                    if !document["updated_at"].string.isEmpty {
                        Text(Display.timestamp(document["updated_at"].string, timezone: workspace.timezone))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                    }
                }
            }
            Spacer(minLength: 0)
        }.padding(.horizontal, inset).padding(.vertical, 11).contentShape(Rectangle())
    }
}

struct DocumentView: View {
    @Environment(Workspace.self) private var workspace
    let document: JSONValue
    var initialBlock: String? = nil
    @State private var tool: PageTool?
    @State private var link: PageReference?
    @State private var content: JSONValue?
    @State private var excerpt: DocumentEvidence?
    @State private var showCurrent = false
    @State private var showEditor = false
    @State private var loading = true
    @State private var more = false
    @State private var requestID = UUID()
    @State private var loadError = ""
    @State private var contentHeight: CGFloat = 400

    private var pinned: Bool { !showCurrent && !document["chunk_id"].string.isEmpty }
    private var canEdit: Bool {
        !pinned && content?["revision"] == .null && content?["editable"] != false && content?["body"].string.nonempty != nil
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Text(content?["title"].string.nonempty ?? document["title"].string)
                    .font(.title.weight(.semibold)).tracking(-0.8)
                if let excerpt, pinned {
                    PinnedExcerpt(evidence: excerpt) { content = nil; showCurrent = true }
                } else if !pinned, let date = content?["updated_at"].string.nonempty ?? document["updated_at"].string.nonempty {
                    Label(Display.timestamp(date, timezone: workspace.timezone), systemImage: "clock")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if !loadError.isEmpty {
                    Label(loadError, systemImage: "exclamationmark.triangle").foregroundStyle(KC.warning)
                    Button(tr("重试")) { Task { await load() } }
                }
                if loading { ProgressView().frame(maxWidth: .infinity).padding(40) }
                else if let content {
                    if !pinned && !workspace.isDemo && content["body"] != .null {
                        if let initialBlock { PageExcerpt(doc: content, block: initialBlock) }
                        HStack(alignment: .top, spacing: 12) {
                            pageActions(content)
                        }.buttonStyle(.bordered).controlSize(.large).fixedSize(horizontal: false, vertical: true)
                    }
                    Divider()
                    if content["format"].string == "html" {
                        MobileContentView(bodyText: content["body"].string, onReference: { if !workspace.isDemo { link = $0 } }, onHeight: { contentHeight = $0 })
                            .frame(height: contentHeight)
                    } else if let body = content["body"].string.nonempty {
                        MarkdownView(text: body)
                            .environment(\.openURL, OpenURLAction { url in
                                if let reference = PageReference(url.relativeString), !workspace.isDemo {
                                    link = reference
                                    return .handled
                                }
                                return ["https", "http", "mailto"].contains(url.scheme ?? "") ? .systemAction : .discarded
                            })
                    } else if !content["items"].array.isEmpty {
                        if !pinned, let first = content["items"].array.first, let warning = DocumentEvidence.freshness(first).nonempty {
                            Text(warning).foregroundStyle(KC.warning)
                        }
                        ForEach(Array(content["items"].array.enumerated()), id: \.offset) { _, part in
                            VStack(alignment: .leading, spacing: 6) {
                                Text(DocumentEvidence.location(part["location"])).font(.caption).foregroundStyle(KC.muted)
                                Text(part["text"].string).textSelection(.enabled)
                            }
                        }
                        if content["next_cursor"] != .null {
                            Button(tr("继续阅读")) { Task { await loadMore(content) } }.disabled(more)
                        }
                    } else {
                        EmptyState(symbol: "doc.text.magnifyingglass", title: tr("内容暂不可用"), message: tr("请下拉刷新；资料可能仍在导入中。"))
                    }
                }
                if !workspace.isDemo && !pinned && !loading {
                    PageRelations(document: document.id)
                }
            }.padding(24).frame(maxWidth: 760, alignment: .leading)
        }.frame(maxWidth: .infinity).background(KC.card)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { if canEdit { ToolbarItem(placement: .topBarTrailing) {
                Button(tr("编辑"), systemImage: "square.and.pencil") { showEditor = true }.labelStyle(.iconOnly)
            } } }
            .task(id: showCurrent) { await load() }.refreshable { await load() }
            .sheet(isPresented: $showEditor, onDismiss: { Task { await load() } }) { ArticleEditor(existing: content) }
            .sheet(item: $tool, onDismiss: { Task { await load() } }) { PageToolSheet(tool: $0) }
            .navigationDestination(item: $link) { PageDestination(reference: $0) }
    }

    @ViewBuilder private func pageActions(_ article: JSONValue) -> some View {
        Button(article["search_enabled"].bool ? tr("段落与 AI") : tr("段落链接"), systemImage: "text.viewfinder") { tool = .paragraphs(article, initialBlock) }
            .accessibilityIdentifier("article.blocks")
        Button(tr("保存为模板"), systemImage: "doc.on.doc") { tool = .templates(article["library_id"].string, article) }
            .accessibilityIdentifier("article.saveTemplate")
    }

    private func load() async {
        let request = UUID(), scope = workspace.accountScope, fixed = pinned
        requestID = request
        loading = true; loadError = ""; excerpt = nil; content = nil
        defer { if requestID == request { loading = false } }
        do {
            var payload: JSONValue = ["document_id": .string(document.id)]
            var sourcePath = document["source_path"].string
            if fixed {
                let response = try await workspace.query("kb_read_chunk", DocumentEvidence.request(document))
                guard requestID == request, scope == workspace.accountScope, !Task.isCancelled else { return }
                let evidence = try DocumentEvidence(hit: document, response: response)
                excerpt = evidence
                payload["revision"] = evidence.selected["revision"]
                sourcePath = evidence.selected["source_path"].string
            }
            let suffix = URL(fileURLWithPath: sourcePath).pathExtension.lowercased()
            let article = ["md", "txt", "html", "htm"].contains(suffix) || workspace.isDemo
            if article && !fixed && !workspace.isDemo { payload["with_blocks"] = true }
            let value: JSONValue
            do {
                value = try await workspace.query(article ? "kb_read_article" : "kb_read_document", payload)
            } catch ClientError.originalUnavailable where fixed && article {
                guard requestID == request, scope == workspace.accountScope, !Task.isCancelled else { return }
                value = try await workspace.query("kb_read_document", payload)
            }
            guard requestID == request, scope == workspace.accountScope, !Task.isCancelled else { return }
            guard value.id == document.id, !fixed || value["revision"] == document["revision"] else {
                throw ClientError.message(tr("无法核对这条证据，请重新搜索。"))
            }
            content = value
            if fixed && article && value["body"] == .null {
                loadError = tr("原件暂不可读，以下是同一修订的解析文字。")
            }
        } catch {
            guard requestID == request, scope == workspace.accountScope, !Task.isCancelled else { return }
            excerpt = nil
            if error as? ClientError == .unauthenticated { workspace.expireSession() }
            loadError = error.localizedDescription
        }
    }

    private func loadMore(_ page: JSONValue) async {
        guard !more, page["next_cursor"] != .null else { return }
        let request = requestID, scope = workspace.accountScope
        more = true
        defer { more = false }
        await workspace.perform {
            let result = try await workspace.query("kb_read_document", [
                "document_id": .string(document.id), "revision": page["revision"], "cursor": page["next_cursor"]
            ])
            guard requestID == request, scope == workspace.accountScope, !Task.isCancelled else { return }
            guard result.id == document.id, result["revision"] == page["revision"] else {
                throw ClientError.message(tr("无法核对这条证据，请重新搜索。"))
            }
            var combined = result
            combined["items"] = .array(page["items"].array + result["items"].array)
            content = combined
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
    @State private var links = false
    @State private var insertion: PageLinkInsertion?
    @State private var plainSelection: TextSelection?
    @State private var linkRange: NSRange?
    private enum Field { case title, body }
    @FocusState private var focusedField: Field?
    var body: some View {
        NavigationStack {
            Group {
                if let draft {
                    VStack(alignment: .leading, spacing: 10) {
                        TextField(tr("文章标题"), text: binding(draft, "title")).font(.title2.weight(.semibold))
                            .focused($focusedField, equals: .title).submitLabel(.done).onSubmit(hideKeyboard)
                            .padding(.horizontal, 20).accessibilityIdentifier("article.title")
                        HStack(alignment: .top) {
                            Text(draft.status).font(.caption).foregroundStyle(draft.syncError ? Color.orange : .secondary)
                                .fixedSize(horizontal: false, vertical: true).accessibilityIdentifier("article.status")
                            Spacer(minLength: 8)
                            Button(draft.syncError ? tr("重试同步") : tr("保存")) { Task { await draft.sync() } }.font(.caption)
                        }.padding(.horizontal, 20)
                        DisclosureGroup(tr("文章设置"), isExpanded: $metadata) {
                            if draft.value["document_id"] == .null {
                                Picker(tr("资料库"), selection: binding(draft, "library_id")) { ForEach(workspace.libraries) { Text($0["name"].string).tag($0.id) } }
                                Toggle(tr("参与检索"), isOn: Binding(get: { draft.value["search_enabled"].bool }, set: { draft.change("search_enabled", .bool($0)) }))
                            }
                            Text(tr("私人草稿自动保存，发布后才更新文档。关闭编辑器会保留本机恢复副本。")).font(.caption).foregroundStyle(.secondary)
                        }.font(.subheadline).padding(.horizontal, 20)
                        Divider()
                        if draft.format == "html" {
                            MobileContentView(bodyText: draft.value["body"].string, mode: "edit", draft: draft, imageData: imageData, insertion: insertion,
                                onChange: { html, pending in draft.pendingImages = pending; draft.change("body", .string(html)) },
                                onImage: { showPhotos = true })
                                .padding(.horizontal, 18)
                        } else {
                            TextEditor(text: binding(draft, "body"), selection: $plainSelection).font(.body).focused($focusedField, equals: .body)
                                .padding(.horizontal, 14).accessibilityIdentifier("article.body")
                        }
                    }.padding(.top, 12).disabled(draft.publishing)
                } else { ProgressView(tr("准备编辑器…")) }
            }
            .background(KC.card).navigationTitle(tr("编辑文章")).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(tr("保存并返回"), systemImage: "chevron.down") { close() }.labelStyle(.iconOnly)
                        .disabled(draft?.publishing == true).accessibilityIdentifier("article.close")
                }
                if !workspace.isDemo {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button(tr("插入站内链接"), systemImage: "link") {
                            linkRange = nil
                            if let draft, draft.format != "html", case .selection(let range)? = plainSelection?.indices {
                                linkRange = NSRange(range, in: draft.value["body"].string)
                            }
                            hideKeyboard()
                            links = true
                        }
                            .labelStyle(.iconOnly).disabled(draft == nil || draft?.publishing == true)
                            .accessibilityIdentifier("article.link")
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(tr("发布")) { hideKeyboard(); confirmPublish = true }.fontWeight(.semibold)
                        .disabled(draft == nil || draft?.publishing == true || draft?.value["title"].string.trimmingCharacters(in: .whitespaces).isEmpty == true || draft?.value["body"].string.isEmpty == true || (draft?.pendingImages ?? 0) > 0)
                        .accessibilityIdentifier("article.save")
                }
            }
            .sheet(isPresented: $links) {
                if let draft {
                    PageLinkPicker(library: draft.value["library_id"].string) { item in
                        guard draft.valid && !draft.publishing else { return }
                        if draft.format == "html" { insertion = item }
                        else {
                            let result = item.inserting(in: draft.value["body"].string, format: draft.format, selection: linkRange)
                            draft.change("body", .string(result.body))
                            plainSelection = TextSelection(insertionPoint: String.Index(utf16Offset: result.caret, in: result.body))
                        }
                    }
                }
            }
            .modifier(EditorKeyboardControl(id: "article", editing: focusedField != nil))
            .interactiveDismissDisabled()
            .confirmationDialog(tr("发布这份草稿？"), isPresented: $confirmPublish, titleVisibility: .visible) {
                Button(tr("确认发布")) { Task { if await draft?.publish() == true { dismiss() } } }
                Button(tr("取消"), role: .cancel) {}
            } message: { Text(tr("将保存一个新的正式文档版本。原文如有其他改动，会保留草稿并提示冲突。")) }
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
                if loading { ProgressView(tr("正在读取草稿…")) }
                if !local.isEmpty { Section(tr("本机恢复副本")) {
                    ForEach(Array(local.enumerated()), id: \.offset) { _, item in
                        Button { selected = item } label: {
                            Label(item["editor"]["title"].string.nonempty ?? tr("未命名草稿"), systemImage: "doc.badge.clock")
                        }.swipeActions { Button(tr("删除本机副本"), role: .destructive) { deleting = item } }
                    }
                } }
                if !remote.isEmpty { Section(tr("服务器私人草稿")) {
                    ForEach(remote) { item in
                        Button { Task { await workspace.perform {
                            selected = try await workspace.openPrivateDraft(item.id)
                        } } } label: { Label(item["title"].string.nonempty ?? tr("未命名草稿"), systemImage: "cloud") }
                    }
                } }
                if !loading && local.isEmpty && remote.isEmpty { EmptyState(symbol: "tray", title: tr("草稿箱是空的"), message: tr("编辑中的文章会自动保留在这里。")) }
            }.navigationTitle(tr("草稿箱")).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { dismiss() } } }
                .task { await load() }.refreshable { await load() }
                .sheet(item: $selected, onDismiss: { Task { await load() } }) { item in ArticleEditor(restored: item) }
                .confirmationDialog(tr("删除本机恢复副本？"), isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
                    Button(tr("删除本机副本"), role: .destructive) { if let item = deleting { Task { await workspace.perform {
                        try await ProtectedDrafts.shared.remove(id: item["editor"]["draft_id"].string, scope: workspace.accountScope); await load()
                    } } } }
                } message: { Text(tr("尚未同步的改动将丢失，服务器已保存的私人草稿保持不变。")) }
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
                        HStack { Button(tr("恢复"), systemImage: "arrow.uturn.backward") { Task { await workspace.perform { _ = try await workspace.command("kb_restore_document", lifecycle(doc)); await reload(); await workspace.refresh() } } }; Spacer(); Button(tr("彻底删除"), systemImage: "trash", role: .destructive) { pending = doc } }.font(.subheadline).buttonStyle(.borderless)
                    }.padding(.vertical, 8)
                }
                if items.isEmpty { EmptyState(symbol: "trash", title: tr("回收站是空的"), message: tr("移入回收站的文章会显示在这里。")).listRowBackground(Color.clear) }
            }.navigationTitle(tr("回收站")).navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成")) { dismiss() } } }
                .task { await reload() }.refreshable { await reload() }
                .alert(tr("彻底删除这篇文章？"), isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
                    Button(tr("取消"), role: .cancel) { pending = nil }
                    Button(tr("彻底删除"), role: .destructive) {
                        guard let doc = pending else { return }
                        Task { await workspace.perform { var p = lifecycle(doc); p["confirmed"] = true; _ = try await workspace.command("kb_purge_document", p); await reload(); pending = nil } }
                    }
                } message: { Text(tr("原件及索引会永久清除，无法从回收站恢复。")) }
        }
    }
    private func reload() async { await workspace.perform { items = try await workspace.query("kb_list_trash")["items"].array } }
}
