package cn.tabll.knowledgecenter.core

import android.app.Application
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.serialization.json.*

class Workspace(application: Application) : AndroidViewModel(application) {
    val privateStore = PrivateStore(application)
    val api = Api(privateStore)
    var user by mutableStateOf<Obj?>(null)
        private set

    var restoring by mutableStateOf(true)
    var error by mutableStateOf<String?>(null)
    var notice by mutableStateOf<String?>(null)
    var busy by mutableIntStateOf(0)
        private set

    var tab by mutableIntStateOf(0)
    var page by mutableStateOf("")
    var libraries by mutableStateOf<List<Obj>>(emptyList())
    var lists by mutableStateOf<List<Obj>>(emptyList())
    var todos by mutableStateOf<List<Obj>>(emptyList())
    var books by mutableStateOf<List<Obj>>(emptyList())
    var accounts by mutableStateOf<List<Obj>>(emptyList())
    var transactions by mutableStateOf<List<Obj>>(emptyList())
    var membership by mutableStateOf(obj())
    var connections by mutableStateOf<List<Obj>>(emptyList())
    var secrets by mutableStateOf<List<Obj>>(emptyList())
    var revealed by mutableStateOf<Obj?>(null)
    var vaultStatus by mutableStateOf(obj())
    var foreground = true
    val assistant = AssistantState(this, viewModelScope)
    val documents = DocumentsState(this, viewModelScope)
    val speech = SpeechState(this, viewModelScope)
    val name
        get() = user?.str("display_name")?.ifEmpty { user?.str("username").orEmpty() }.orEmpty()

    val account
        get() = user?.str("user_id").orEmpty()

    val accountScope
        get() = api.server + "|" + account

    val timezone
        get() = user?.str("timezone")?.ifEmpty { "Asia/Shanghai" } ?: "Asia/Shanghai"

    val synthetic
        get() = api.server == "http://127.0.0.1:18066"

    init {
        viewModelScope.launch {
            try {
                if (withContext(Dispatchers.IO) { api.restore() }) {
                    user = api.call("auth/me")
                    refresh()
                }
            } catch (e: Exception) {
                if (e is ApiFailure && e.status == 401) api.clear(wipeLocal = false)
                else error = e.message
            } finally {
                restoring = false
            }
        }
    }

    fun task(block: suspend () -> Unit): Job = viewModelScope.launch {
        busy++
        try {
            block()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            fail(e)
        } finally {
            busy--
        }
    }

    fun fail(e: Exception) {
        error = if (e is ApiFailure) e.message else e.message ?: tr("操作未完成，请重试")
        if (e is ApiFailure && e.status == 401) clear(preserveDrafts = true)
    }

    fun login(server: String, username: String, password: String) = task {
        user = api.login(server, username, password)
        refresh()
    }

    fun register(server: String, username: String, password: String) = task {
        api.configureUnauthenticated(server)
        api.call(
            "auth/register",
            "POST",
            obj("username" to username, "password" to password),
            idempotent = true,
        )
        user = api.login(server, username, password)
        refresh()
    }

    fun clear(preserveDrafts: Boolean = false) {
        assistant.clear()
        documents.clear()
        speech.dispose()
        revealed = null
        api.clear(wipeLocal = !preserveDrafts)
        user = null
        libraries = emptyList()
        lists = emptyList()
        todos = emptyList()
        books = emptyList()
        accounts = emptyList()
        transactions = emptyList()
        connections = emptyList()
        secrets = emptyList()
        membership = obj()
        page = ""
        tab = 0
    }

    fun logout() = task {
        // Local access is revoked even if the server cannot be contacted. The server session still
        // expires normally.
        try {
            api.call("auth/logout", "POST")
        } finally {
            clear()
        }
    }

    suspend fun refresh() {
        libraries = api.query("kb_list_libraries").items()
        lists = api.query("todo_list_lists").items()
        books = api.query("finance_list_books").items()
        accounts = api.query("finance_list_accounts").items()
        todos = api.query("todo_list_items", obj("limit" to 100)).items()
        transactions = api.query("finance_list_transactions", obj("limit" to 100)).items()
        membership = api.call("membership")
        connections = api.call("assistant/connections").items()
        assistant.selectDefaultModel()
        assistant.history()
        documents.reload()
    }

    fun appearance(color: String, mode: String) = task {
        val changed =
            api.command(
                "appearance_update",
                obj(
                    "expected_version" to user?.int("theme_version"),
                    "theme_color" to color,
                    "theme_mode" to mode,
                ),
            )
        user = user?.let { JsonObject(it + changed) }
    }

    fun loadVault() = task {
        vaultStatus = api.query("secrets_status")
        secrets = api.query("secrets_find_entries", obj("query" to "")).items()
    }

    fun reveal(id: String, ticket: String) = task {
        if (ticket != api.scope || !foreground) return@task
        val value = api.query("secrets_view", obj("secret_id" to id))
        if (ticket != api.scope || !foreground) return@task
        revealed = value
        viewModelScope.launch {
            delay(45_000)
            if (revealed === value) revealed = null
        }
    }

    fun onBackground() {
        foreground = false
        revealed = null
        speech.background()
        assistant.pause()
    }

    fun onForeground() {
        foreground = true
        assistant.resumeActive()
    }
}

class AssistantState(private val w: Workspace, private val scope: CoroutineScope) {
    // Memory-only drafts belong to one signed-in account and one conversation. Never Bundle state.
    private val unsent = mutableMapOf<String, Pair<String, List<Obj>>>()

    private fun keepDraft() {
        unsent[conversation ?: "new"] = draft to images
    }

    private fun restoreDraft() {
        val saved = unsent[conversation ?: "new"]
        draft = saved?.first.orEmpty()
        images = saved?.second.orEmpty()
    }

    var conversations by mutableStateOf<List<Obj>>(emptyList())
    var historyMore by mutableStateOf(false)
    var runsMore by mutableStateOf(false)
    var archived by mutableStateOf(false)
    var conversation by mutableStateOf<String?>(null)
    var runs by mutableStateOf<List<Obj>>(emptyList())
    var draft by mutableStateOf("")
    var draftGeneration by mutableStateOf(UUID.randomUUID().toString())
        private set

    var images by mutableStateOf<List<Obj>>(emptyList())
    var changingAttachments by mutableStateOf(false)
        private set

    var modelId by mutableStateOf("")
    var reasoning by mutableStateOf("default")
    var modules by mutableStateOf(setOf("knowledge", "todos", "finance", "calendar"))
    var external by mutableStateOf(setOf<String>())
    var sourceScope by mutableStateOf(obj("mode" to "all"))
    var streamNotice by mutableStateOf<String?>(null)
    var artifacts by mutableStateOf<List<Obj>>(emptyList())
    var sending by mutableStateOf(false)
    var streamJob: Job? = null
    val models
        get() = w.connections.filter { it.str("kind") == "model" && it.bool("enabled") }

    val model
        get() = models.firstOrNull { it.id == modelId } ?: obj()

    val active
        get() = runs.lastOrNull {
            it.str("state") in setOf("queued", "running", "awaiting_approval")
        }

    val ticket
        get() = w.api.scope + "|" + draftGeneration

    fun selectDefaultModel() {
        if (models.none { it.id == modelId }) modelId = models.firstOrNull()?.id.orEmpty()
    }

    private fun changeImages(update: suspend (List<Obj>) -> List<Obj>) = w.task {
        if (changingAttachments || sending) return@task
        val context = ticket
        changingAttachments = true
        try {
            val next = update(images)
            if (context == ticket) images = next
        } finally {
            if (context == ticket) changingAttachments = false
        }
    }

    fun addImage(selection: String, read: suspend () -> ByteArray) = changeImages { current ->
        if (
            selection != ticket ||
                active != null ||
                !model.bool("supports_images") ||
                current.size >= 4
        )
            return@changeImages current
        val bytes = read()
        if (selection != ticket) return@changeImages current
        current + w.api.upload("assistant/images/${UUID.randomUUID()}", bytes, "image/jpeg")
    }

    fun removeImage(id: String) = changeImages { current ->
        if (current.none { it.id == id }) return@changeImages current
        val result = w.api.call("assistant/images/$id", "DELETE")
        check(result.bool("removed")) { tr("未能确认图片已移除，请核对后重试。") }
        current.filterNot { it.id == id }
    }

    fun clear() {
        unsent.clear()
        changingAttachments = false
        pause()
        runs = emptyList()
        conversations = emptyList()
        conversation = null
        draft = ""
        images = emptyList()
        artifacts = emptyList()
        sourceScope = obj("mode" to "all")
        external = emptySet()
        archived = false
        reasoning = "default"
        modelId = ""
        historyMore = false
        runsMore = false
        modules = setOf("knowledge", "todos", "finance", "calendar")
        draftGeneration = UUID.randomUUID().toString()
    }

    fun newConversation() {
        if (sending || changingAttachments) return
        keepDraft()
        pause()
        conversation = null
        runs = emptyList()
        images = emptyList()
        draft = ""
        artifacts = emptyList()
        streamNotice = null
        runsMore = false
        draftGeneration = UUID.randomUUID().toString()
        restoreDraft()
        w.speech.dispose()
    }

    suspend fun history(more: Boolean = false) {
        val filter = archived
        val value =
            w.api.call(
                "assistant/conversations",
                parameters =
                    mapOf(
                        "archived" to filter.toString(),
                        "offset" to if (more) conversations.size.toString() else "0",
                    ),
            )
        if (filter != archived) return
        conversations = (if (more) conversations else emptyList()) + value.items()
        historyMore = value.bool("has_more")
        val running = value.child("active_run")
        if (conversation == null && running.id.isNotEmpty()) {
            conversation = running.str("conversation_id")
            runs = listOf(running)
            resumeActive()
        }
    }

    fun open(id: String) = w.task {
        if (sending || changingAttachments) return@task
        keepDraft()
        pause()
        conversation = id
        runs = emptyList()
        artifacts = emptyList()
        restoreDraft()
        draftGeneration = UUID.randomUUID().toString()
        w.speech.dispose()
        val value = w.api.call("assistant/conversations/$id")
        if (conversation == id) {
            runs = withUsage(value)
            runsMore = value.bool("has_more")
            loadArtifacts()
            resumeActive()
        }
    }

    suspend fun loadArtifacts() {
        val id = conversation ?: return
        val value = w.api.call("assistant/conversations/$id/artifacts")
        if (id == conversation) artifacts = value.items()
    }

    private fun withUsage(value: Obj): List<Obj> =
        value.items("runs").map { run ->
            run.with("usage" to value.items("usage").filter { it.str("run_id") == run.id })
        }

    fun older() = w.task {
        val id = conversation ?: return@task
        val first = runs.firstOrNull() ?: return@task
        val value =
            w.api.call(
                "assistant/conversations/$id",
                parameters = mapOf("before" to first.str("created_at")),
            )
        if (id == conversation) {
            runs = (withUsage(value) + runs).distinctBy { it.id }
            runsMore = value.bool("has_more")
        }
    }

    fun send() = w.task {
        if (
            sending ||
                changingAttachments ||
                active != null ||
                modelId.isEmpty() ||
                (draft.isBlank() && images.isEmpty())
        )
            return@task
        require(draft.codePointCount(0, draft.length) <= 16000) { tr("消息不能超过 16000 个字符") }
        require(images.isEmpty() || model.bool("supports_images")) { tr("所选模型不支持图片") }
        sending = true
        try {
            val draftKey = conversation ?: "new"
            if (conversation == null) conversation = UUID.randomUUID().toString()
            val id = conversation!!
            // Client-assigned conversation UUID makes explicit retry safe even if creation response
            // was lost.
            w.api.call(
                "assistant/conversations",
                "POST",
                obj("id" to id, "title" to draft.take(60).ifBlank { tr("图片对话") }),
            )
            val run =
                w.api.call(
                    "assistant/runs",
                    "POST",
                    obj(
                        "conversation_id" to id,
                        "connection_id" to modelId,
                        "prompt" to draft,
                        "image_ids" to images.map { it.id },
                        "reasoning" to reasoning.takeUnless { it == "default" },
                        "modules" to modules.sorted(),
                        "external_ids" to external.sorted(),
                        "source_scope" to sourceScope,
                    ),
                    idempotent = true,
                )
            if (conversation == id) {
                runs = runs.filterNot { it.id == run.id } + run
                unsent.remove(draftKey)
                unsent.remove(id)
                draft = ""
                images = emptyList()
                draftGeneration = UUID.randomUUID().toString()
                w.speech.dispose()
                resume(run.id)
            }
            history()
        } finally {
            sending = false
        }
    }

    fun pause() {
        streamJob?.cancel()
        streamJob = null
    }

    fun resumeActive() {
        active
            ?.takeIf { it.str("state") != "awaiting_approval" }
            ?.let { if (streamJob?.isActive != true) resume(it.id) }
    }

    fun replace(value: Obj) {
        runs = runs.map {
            if (it.id != value.id) it
            else if (!value.containsKey("usage")) value.with("usage" to it.items("usage"))
            else value
        }
    }

    fun resume(id: String) {
        pause()
        val view = conversation
        val account = w.api.scope
        streamJob = scope.launch {
            for (attempt in 0..4) {
                try {
                    if (attempt > 0) {
                        streamNotice = tr("连接中断，正在恢复已有对话…")
                        delay((1L shl attempt) * 500)
                    }
                    val snapshot = w.api.call("assistant/runs/$id")
                    if (view != conversation || account != w.api.scope) return@launch
                    replace(snapshot)
                    if (snapshot.str("state") !in setOf("queued", "running")) {
                        streamNotice = null
                        loadArtifacts()
                        return@launch
                    }
                    streamNotice = null
                    w.api.events(id, snapshot.long("event_seq")).collect { event ->
                        if (view != conversation || account != w.api.scope)
                            throw CancellationException()
                        runs.firstOrNull { it.id == id }?.let { replace(applyEvent(it, event)) }
                    }
                    val final = w.api.call("assistant/runs/$id")
                    replace(final)
                    if (final.str("state") !in setOf("queued", "running")) {
                        loadArtifacts()
                        return@launch
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiFailure) {
                    if (e.status in setOf(401, 403, 404)) {
                        w.fail(e)
                        return@launch
                    }
                } catch (_: Exception) {
                    /* only GET snapshot + events are retried */
                }
            }
            streamNotice = tr("暂时无法接收，点击继续接收。已提交的消息不会重发。")
        }
    }

    fun approve(tool: Obj, allow: Boolean) = w.task {
        val run =
            w.api.call(
                "assistant/approvals/${tool.id}",
                "POST",
                obj("allow" to allow, "fingerprint" to tool["fingerprint"]),
            )
        replace(run)
        resume(run.id)
    }

    fun stop() = w.task {
        active?.let {
            val run = w.api.call("assistant/runs/${it.id}/stop", "POST")
            pause()
            replace(run)
        }
    }

    fun archive(item: Obj) = w.task {
        w.api.call(
            "assistant/conversations/${item.id}",
            "PUT",
            obj(
                "title" to item.str("title"),
                "archived" to !item.bool("archived"),
                "expected_version" to item.int("version"),
            ),
        )
        history()
    }
}
