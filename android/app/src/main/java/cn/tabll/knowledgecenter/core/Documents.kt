package cn.tabll.knowledgecenter.core

import androidx.compose.runtime.*
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.*

fun lifecycle(value: Obj) =
    obj(
        "document_id" to value.id,
        "expected_hash" to value["content_hash"],
        "expected_version" to value["lifecycle_version"],
    )

private enum class DraftState {
    Idle,
    New,
    Saving,
    LocalError,
    SyncError,
    Saved,
    Changed,
    Recovered,
    Conflict,
    Restored,
}

private data class DraftStatus(val state: DraftState, val detail: String? = null) {
    val text: String
        get() =
            when (state) {
                DraftState.Idle -> ""
                DraftState.New -> tr("私人草稿 · 编辑后自动保存")
                DraftState.Saving -> tr("正在保存草稿…")
                DraftState.LocalError -> tr("本机保存未完成：{0}", detail)
                DraftState.SyncError -> tr("保存在本机，尚未同步：{0}", detail)
                DraftState.Saved -> tr("草稿已保存 · {0}", detail)
                DraftState.Changed -> tr("有新改动待保存")
                DraftState.Recovered -> tr("已恢复本机草稿，请核对后同步")
                DraftState.Conflict -> tr("原文已有新版本；内容保留，发布时会核对冲突")
                DraftState.Restored -> tr("已恢复私人草稿")
            }
}

class DocumentsState(private val w: Workspace, private val scope: CoroutineScope) {
    var items by mutableStateOf<List<Obj>>(emptyList())
    var total by mutableIntStateOf(0)
    var search by mutableStateOf(DocumentSearch())
    var library: String
        get() = search.library
        set(value) {
            if (value == library) return
            items = emptyList()
            total = 0
            search = search.copy(library = value, ancestor = "", ancestorTitle = "")
        }
    var trash by mutableStateOf(false)
    var trashQuery by mutableStateOf("")
    var searchRevision by mutableIntStateOf(0)
        private set
    var article by mutableStateOf<Obj?>(null)
    var anchor by mutableStateOf<String?>(null)
        private set
    private val trail = ArrayDeque<PageReference>()
    var evidence by mutableStateOf<DocumentEvidence?>(null)
        private set
    private var opening: Job? = null
    private var listGeneration = 0L
    var editor by mutableStateOf<Obj?>(null)
    var editorKey by mutableStateOf("")
        private set

    var drafts by mutableStateOf<List<Obj>>(emptyList())
    var versions by mutableStateOf<List<Obj>>(emptyList())
    var comparison by mutableStateOf<Obj?>(null)
    private var draftStatus by mutableStateOf(DraftStatus(DraftState.Idle))
    val saveStatus
        get() = draftStatus.text

    val draftSynced
        get() = draftStatus.state == DraftState.Saved

    var localBuffers by mutableStateOf<List<Obj>>(emptyList())
    var saving by mutableStateOf(false)
    var capture: (suspend () -> Pair<String, Int>)? = null
    private var autosave: Job? = null
    private var maximumWait: Job? = null
    private var changes = 0L
    private val mutex = Mutex()
    private val localMutex = Mutex()
    private var pendingSave: Obj? = null
    private val backupName
        get() = "article-buffer:" + w.accountScope

    fun clear() {
        autosave?.cancel()
        maximumWait?.cancel()
        listGeneration++
        editor = null
        closeArticle()
        items = emptyList()
        drafts = emptyList()
        versions = emptyList()
        comparison = null
        pendingSave = null
        localBuffers = emptyList()
        search = DocumentSearch()
        trashQuery = ""
        trash = false
        total = 0
        renewEditor()
    }

    suspend fun reload(more: Boolean = false) {
        val context = Triple(w.accountScope, library, trash)
        val generation = ++listGeneration
        val input =
            obj("limit" to 50, "offset" to if (more) items.size else 0).let {
                if (library.isNotEmpty()) it.with("library_id" to library) else it
            }
        val result = w.api.query(if (trash) "kb_list_trash" else "kb_list_documents", input)
        if (generation != listGeneration || context != Triple(w.accountScope, library, trash)) return
        items = (if (more) items else emptyList()) + result.items()
        total = result.int("total")
        if (!more) searchRevision++
    }

    fun closeArticle() {
        opening?.cancel()
        opening = null
        article = null
        anchor = null
        trail.clear()
        evidence = null
    }

    fun toggleTrash() {
        items = emptyList()
        total = 0
        trashQuery = ""
        trash = !trash
        w.task { reload() }
    }

    fun searchWithin(value: Obj) {
        closeArticle()
        search = search.copy(ancestor = value.id, ancestorTitle = value.str("title"))
    }

    fun back() {
        if (trail.isEmpty()) closeArticle()
        else follow(trail.removeLast(), remember = false)
    }

    fun follow(reference: PageReference, remember: Boolean = true) {
        val from = article
        val scope = w.accountScope
        opening?.cancel()
        opening = w.task {
            val nav = w.api.query("kb_document_navigation", obj("document_id" to reference.document))
            currentCoroutineContext().ensureActive()
            if (scope != w.accountScope || article !== from) return@task
            val page = nav.child("document")
            require(page.id == reference.document) { tr("链接已失效或无权访问") }
            if (remember && from != null && evidence == null && PageReference.identifier.matches(from.id)) {
                if (trail.size >= 30) trail.removeFirst()
                trail.addLast(PageReference(from.id, anchor))
            }
            opening = null
            open(page, reference = reference)
        }
    }

    fun open(value: Obj, hit: Obj? = null, reference: PageReference? = null) {
        if (reference == null) closeArticle()
        versions = emptyList()
        comparison = null
        val account = w.accountScope
        val currentSearch = search
        val fromTrash = trash
        opening = w.task {
            val pinned = hit?.let {
                require(value.id == it.str("document_id")) { tr("无法核对这条证据，请重新搜索。") }
                DocumentEvidence.checked(it, w.api.query("kb_read_chunk", DocumentEvidence.request(it)))
            }
            val path = (pinned?.selected ?: value).str("source_path").substringAfterLast('.').lowercase()
            val payload = obj("document_id" to value.id, "revision" to pinned?.selected?.get("revision"))
            val rich = path in listOf("html", "htm", "md", "txt")
            var parsedFallback = false
            val result = try {
                if (rich && pinned == null) w.api.query("kb_read_article", payload.with("with_blocks" to true))
                else w.api.query(if (rich) "kb_read_article" else "kb_read_document", payload)
            } catch (e: ApiFailure) {
                if (!rich || pinned == null || !DocumentEvidence.originalUnavailable(e)) throw e
                currentCoroutineContext().ensureActive()
                if (account != w.accountScope || currentSearch != search || fromTrash != trash) return@task
                parsedFallback = true
                w.api.query("kb_read_document", payload)
            }
            currentCoroutineContext().ensureActive()
            if (account != w.accountScope || currentSearch != search || fromTrash != trash) return@task
            require(result.id == value.id && (pinned == null || result["revision"] == pinned.selected["revision"])) {
                tr("无法核对这条证据，请重新搜索。")
            }
            evidence = pinned
            anchor = reference?.block
            article = if (rich && !parsedFallback) result else result.with(
                "original_unavailable" to parsedFallback,
                "body" to result.items().joinToString("\n\n") { it.str("text") },
                "format" to "text",
                "editable" to false,
                "parsed_preview" to true,
                "preview_cursor" to result["next_cursor"],
                "preview_revision" to result["revision"],
            )
        }
    }

    fun moreArticle() = w.task {
        val value = article ?: return@task
        val result =
            w.api.query(
                "kb_read_document",
                obj(
                    "document_id" to value.id,
                    "revision" to value["preview_revision"],
                    "cursor" to value["preview_cursor"],
                ),
            )
        if (article === value && result.id == value.id && result["revision"] == value["preview_revision"])
            article =
                value.with(
                    "body" to
                        (value.str("body") +
                            "\n\n" +
                            result.items().joinToString("\n\n") { it.str("text") }),
                    "preview_cursor" to result["next_cursor"],
                )
    }

    fun edit(value: Obj? = null) {
        require(w.libraries.isNotEmpty()) { tr("请先创建资料库") }
        autosave?.cancel()
        maximumWait?.cancel()
        changes = 0
        pendingSave = null
        renewEditor()
        editor =
            obj(
                "draft_id" to UUID.randomUUID().toString(),
                "account_id" to w.account,
                "library_id" to
                    (value?.str("library_id") ?: library.ifEmpty { w.libraries.first().id }),
                "document_id" to value?.id,
                "title" to (value?.str("title") ?: ""),
                "body" to (value?.str("body") ?: ""),
                "format" to (value?.str("format") ?: "html"),
                "source_url" to (value?.str("source_url") ?: ""),
                "search_enabled" to (value?.bool("search_enabled") ?: true),
                "base_hash" to value?.get("content_hash"),
                "base_version" to value?.get("lifecycle_version"),
                "expected_version" to 0,
            )
        draftStatus = DraftStatus(DraftState.New)
    }

    fun change(vararg fields: Pair<String, Any?>) {
        val current = editor ?: return
        if (saving) return
        editor = current.with(*fields)
        changes++
        draftStatus = DraftStatus(DraftState.Saving)
        scope.launch {
            try {
                persist()
            } catch (e: Exception) {
                draftStatus = DraftStatus(DraftState.LocalError, e.message)
            }
        }
        autosave?.cancel()
        autosave = scope.launch {
            delay(900)
            try {
                do {
                    save()
                } while (draftStatus.state == DraftState.Changed)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                draftStatus = DraftStatus(DraftState.SyncError, e.message)
            }
        }
        if (maximumWait?.isActive != true) {
            val token = editorKey
            maximumWait = scope.launch {
                delay(5000)
                if (token == editorKey && !draftSynced) {
                    autosave?.cancelAndJoin()
                    try {
                        do {
                            save()
                        } while (draftStatus.state == DraftState.Changed)
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        draftStatus = DraftStatus(DraftState.SyncError, e.message)
                    }
                }
            }
        }
    }

    private suspend fun persist() = localMutex.withLock {
        val content = editor ?: return@withLock
        val name = backupName
        val account = w.api.scope
        val buffer = obj("editor" to content, "pending" to pendingSave)
        withContext(Dispatchers.IO) {
            if (account == w.api.scope) {
                val entries =
                    readBuffers(name).filterNot {
                        it.child("editor").str("draft_id") == content.str("draft_id")
                    } + buffer
                val data = obj("items" to entries).toString().toByteArray()
                require(data.size <= 32 * 1024 * 1024) { tr("本机草稿缓存已满，请发布或清理旧草稿后重试") }
                w.privateStore.write(name, data)
            }
        }
    }

    private fun readBuffers(name: String): List<Obj> {
        val value =
            w.privateStore.read(name)?.let {
                wire.parseToJsonElement(it.decodeToString()).jsonObject
            } ?: return emptyList()
        return if (value.containsKey("editor")) listOf(value) else value.items()
    }

    suspend fun removeLocal(id: String) = localMutex.withLock {
        val name = backupName
        localBuffers =
            withContext(Dispatchers.IO) {
                readBuffers(name)
                    .filterNot { it.child("editor").str("draft_id") == id }
                    .also {
                        w.privateStore.write(name, obj("items" to it).toString().toByteArray())
                    }
            }
    }

    suspend fun save() = mutex.withLock {
        val token = editorKey
        val account = w.api.scope
        if (editor == null) return@withLock
        // A lost response must be reconciled with the identical payload/key before newer edits are
        // sent.
        val payload = pendingSave ?: editor!!
        pendingSave = payload
        persist()
        val result = w.api.command("article_save_draft", payload)
        if (token != editorKey || account != w.api.scope) return@withLock
        editor = editor?.with("expected_version" to result.int("version"))
        pendingSave = null
        persist()
        draftStatus =
            if (editor == payload.with("expected_version" to result.int("version")))
                DraftStatus(DraftState.Saved, timestamp(result.str("updated_at"), w.timezone))
            else DraftStatus(DraftState.Changed)
    }

    fun saveNow() = w.task {
        autosave?.cancelAndJoin()
        save()
        if (draftStatus.state == DraftState.Changed) save()
    }

    // Compose may dispose the old WebView after an immediate draft reopen.
    // Never invoke a snapshot callback bound to the previous document.
    private fun renewEditor() {
        capture = null
        editorKey = UUID.randomUUID().toString()
    }

    private suspend fun captureLatest(): Int {
        val captured = capture?.invoke() ?: return 0
        editor = editor?.with("body" to captured.first)
        return captured.second
    }

    fun closeEditor() = w.task {
        captureLatest()
        maximumWait?.cancelAndJoin()
        autosave?.cancelAndJoin()
        persist()
        editor = null
        renewEditor()
        loadDrafts()
    }

    fun publish() = w.task {
        require(captureLatest() == 0) { tr("请等待图片归档完成或移除失败图片") }
        maximumWait?.cancelAndJoin()
        autosave?.cancelAndJoin()
        saving = true
        try {
            save()
            if (draftStatus.state == DraftState.Changed) save()
            val value = editor ?: return@task
            val result =
                w.api.command(
                    "kb_publish_draft",
                    obj(
                        "draft_id" to value.str("draft_id"),
                        "account_id" to w.account,
                        "expected_version" to value.int("expected_version"),
                    ),
                )
            removeLocal(value.str("draft_id"))
            pendingSave = null
            editor = null
            renewEditor()
            closeArticle()
            article =
                w.api.query("kb_read_article", obj("document_id" to result.child("document").id, "with_blocks" to true))
            reload()
            w.notice = tr("文章已发布，新版本已保留")
        } finally {
            saving = false
        }
    }

    suspend fun loadDrafts() {
        val name = backupName
        localBuffers = withContext(Dispatchers.IO) { readBuffers(name).reversed() }
        try {
            drafts = w.api.query("article_list_drafts", obj("limit" to 30)).items()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            w.error = tr("服务器草稿暂不可读，本机备份仍可恢复：{0}", e.message)
        }
    }

    fun recoverLocal(data: Obj) {
        val value = data.child("editor")
        require(value.str("account_id") == w.account) { tr("草稿不属于当前账户") }
        autosave?.cancel()
        maximumWait?.cancel()
        editor = value
        pendingSave = data["pending"] as? Obj
        renewEditor()
        draftStatus = DraftStatus(DraftState.Recovered)
    }

    fun openDraft(id: String) = w.task { loadDraft(id) }

    suspend fun loadDraft(id: String) {
        val account = w.accountScope
        val value =
            w.api.query("article_read_draft", obj("draft_id" to id, "account_id" to w.account))
        currentCoroutineContext().ensureActive()
        if (account != w.accountScope) return
        require(editor == null) { tr("请先关闭当前草稿。") }
        autosave?.cancel()
        maximumWait?.cancel()
        pendingSave = null
        renewEditor()
        editor =
            obj(
                "draft_id" to id,
                "account_id" to w.account,
                "library_id" to value["library_id"],
                "document_id" to value["document_id"],
                "title" to value["title"],
                "body" to value["body"],
                "format" to value["format"],
                "source_url" to value["source_url"],
                "base_hash" to value["base_hash"],
                "base_version" to value["base_version"],
                "expected_version" to value["version"],
                "parent_id" to value["parent_id"],
                "search_enabled" to value["search_enabled"],
            )
        draftStatus =
            DraftStatus(
                if (value.bool("base_changed")) DraftState.Conflict else DraftState.Restored
            )
    }

    fun lifecycleAction(value: Obj, operation: String) = w.task {
        w.api.command(
            operation,
            lifecycle(value).let {
                if (operation == "kb_purge_document") it.with("confirmed" to true) else it
            },
        )
        closeArticle()
        reload()
    }

    fun discardDraft(value: Obj) = w.task {
        w.api.command(
            "article_discard_draft",
            obj(
                "draft_id" to value.id,
                "account_id" to w.account,
                "library_id" to value.str("library_id"),
                "expected_version" to value.int("version"),
            ),
        )
        removeLocal(value.id)
        loadDrafts()
    }

    fun loadVersions() = w.task {
        val id = article?.id ?: return@task
        versions =
            w.api.query("kb_list_source_versions", obj("document_id" to id, "limit" to 100)).items()
    }

    fun compare(id: String) = w.task {
        comparison =
            w.api.query(
                "kb_compare_source_versions",
                obj("document_id" to article?.id, "before" to id, "after" to "current"),
            )
    }

    fun restoreVersion(id: String) = w.task {
        val doc = comparison?.child("document") ?: article ?: return@task
        w.api.command(
            "kb_restore_source_version",
            lifecycle(doc).with("version_id" to id, "confirmed" to true),
        )
        article = w.api.query("kb_read_article", obj("document_id" to doc.id, "with_blocks" to true))
        comparison = null
        loadVersions()
        reload()
    }
}
