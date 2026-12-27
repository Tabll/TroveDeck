package cn.tabll.knowledgecenter.core

import cn.tabll.knowledgecenter.BuildConfig
import java.io.IOException
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.serialization.json.*
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.ResponseBody.Companion.toResponseBody

class ApiFailure(
    val status: Int,
    val code: String,
    override val message: String,
    val detail: Obj = obj(),
) : Exception(message)

data class Session(val server: String, val cookie: String, val csrf: String)

fun validateServer(value: String, debug: Boolean): String {
    val uri = value.trim().toHttpUrl()
    require(
        uri.username.isEmpty() &&
            uri.password.isEmpty() &&
            uri.encodedPath == "/" &&
            uri.query == null &&
            uri.fragment == null
    ) {
        tr("请输入 HTTPS 服务器根地址")
    }
    require(
        uri.isHttps || (debug && uri.host in setOf("127.0.0.1", "localhost", "::1", "10.0.2.2"))
    ) {
        tr("服务器必须使用 HTTPS")
    }
    return uri.toString().removeSuffix("/")
}

class Api(private val store: PrivateStore? = null, private val debug: Boolean = BuildConfig.DEBUG) {
    var server: String = "https://kb.example.com"
        private set

    var generation: String = UUID.randomUUID().toString()
        private set

    private var session: Session? = null
    private var pending = obj()
    private val http =
        OkHttpClient.Builder()
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(false)
            .connectTimeout(12, TimeUnit.SECONDS)
            .readTimeout(180, TimeUnit.SECONDS)
            .callTimeout(200, TimeUnit.SECONDS)
            .build()
    val scope: String
        get() = generation + "|" + server

    fun restore(): Boolean {
        val saved = store?.read("session") ?: return false
        val value = wire.parseToJsonElement(saved.decodeToString()).jsonObject
        server = validateServer(value.str("server"), debug)
        session = Session(server, value.str("cookie"), value.str("csrf"))
        pending =
            store.read("pending")?.let { wire.parseToJsonElement(it.decodeToString()).jsonObject }
                ?: obj()
        return true
    }

    fun clear(wipeLocal: Boolean = true) {
        generation = UUID.randomUUID().toString()
        session = null
        pending = obj()
        http.dispatcher.cancelAll()
        http.connectionPool.evictAll()
        if (wipeLocal) store?.clear()
        else {
            store?.remove("session")
            store?.remove("pending")
        }
    }

    suspend fun login(address: String, username: String, password: String): Obj {
        val target = validateServer(address, debug)
        clear(wipeLocal = false)
        server = target
        val version = generation
        val req = request("auth/login", "POST", obj("username" to username, "password" to password))
        val response = await(http.newCall(req))
        return response.use {
            val value = decode(it)
            ensure(version)
            val token =
                Cookie.parseAll(req.url, it.headers)
                    .firstOrNull { c -> c.name == "kc_session" }
                    ?.value ?: throw IOException(tr("服务器未返回登录会话"))
            require(value.str("csrf_token").isNotEmpty()) { tr("登录响应缺少校验令牌") }
            session = Session(server, token, value.str("csrf_token"))
            store?.write(
                "session",
                obj("server" to server, "cookie" to token, "csrf" to value.str("csrf_token"))
                    .toString()
                    .toByteArray(),
            )
            call("auth/me")
        }
    }

    fun configureUnauthenticated(address: String) {
        require(session == null)
        server = validateServer(address, debug)
    }

    fun ensure(version: String) {
        if (version != generation) throw CancellationException(tr("账户已变化"))
    }

    private fun request(
        path: String,
        method: String = "GET",
        payload: Obj? = null,
        parameters: Map<String, String> = emptyMap(),
        body: RequestBody? = null,
    ): Request {
        require(!path.startsWith('/') && !path.contains("://") && !path.contains(".."))
        val url =
            (server + "/api/v1/" + path)
                .toHttpUrl()
                .newBuilder()
                .apply { parameters.forEach { (k, v) -> addQueryParameter(k, v) } }
                .build()
        val content =
            body
                ?: payload?.toString()?.toRequestBody("application/json".toMediaType())
                ?: if (method in setOf("POST", "PUT", "PATCH"))
                    "{}".toRequestBody("application/json".toMediaType())
                else null
        return Request.Builder()
            .url(url)
            .method(method, content)
            .header("Accept", "application/json")
            .header("Origin", server)
            .header("Cache-Control", "no-store")
            .apply {
                session
                    ?.takeIf { it.server == server }
                    ?.let {
                        header("Cookie", "kc_session=" + it.cookie)
                        header("X-CSRF-Token", it.csrf)
                    }
            }
            .build()
    }

    @Synchronized
    private fun mutationKey(fingerprint: String): String {
        if (pending.str(fingerprint).isEmpty()) {
            pending = pending.with(fingerprint to UUID.randomUUID().toString())
            store?.write("pending", pending.toString().toByteArray())
        }
        return pending.str(fingerprint)
    }

    @Synchronized
    private fun resolved(fingerprint: String) {
        pending = JsonObject(pending.filterKeys { it != fingerprint })
        store?.write("pending", pending.toString().toByteArray())
    }

    suspend fun call(
        path: String,
        method: String = "GET",
        payload: Obj? = null,
        parameters: Map<String, String> = emptyMap(),
        idempotent: Boolean = false,
    ): Obj {
        val version = generation
        val fingerprint =
            digest(server + method + path + parameters.toSortedMap() + payload.toString())
        val request =
            request(path, method, payload, parameters)
                .newBuilder()
                .apply {
                    if (idempotent) header("Idempotency-Key", mutationKey(fingerprint))
                }
                .build()
        return awaitRead(request, version).use {
            ensure(version)
            decodeMutation(it, fingerprint.takeIf { idempotent }).also { ensure(version) }
        }
    }

    suspend fun query(action: String, data: Obj = obj()) =
        if (action in DocumentBlocks.privateQueries || (action == "kb_list_documents" && data.str("query").isNotEmpty()))
            call("query/$action", "POST", data)
        else call("query/$action", parameters = mapOf("params" to data.toString()))

    suspend fun command(action: String, data: Obj) =
        call("commands/$action", "POST", data, idempotent = true)

    suspend fun bytes(path: String, maximum: Int = 8 * 1024 * 1024): ByteArray {
        val version = generation
        return awaitRead(request(path), version).use {
            if (!it.isSuccessful) decode(it)
            val data = bounded(it, maximum)
            ensure(version)
            data
        }
    }

    suspend fun upload(
        path: String,
        data: ByteArray,
        type: String,
        parameters: Map<String, String> = emptyMap(),
        filename: String? = null,
    ): Obj {
        val version = generation
        val body =
            if (filename == null) data.toRequestBody(type.toMediaType())
            else
                MultipartBody.Builder()
                    .setType(MultipartBody.FORM)
                    .addFormDataPart(
                        "file",
                        filename.replace(Regex("[\\r\\n\\\"]"), "_"),
                        data.toRequestBody(type.toMediaType()),
                    )
                    .build()
        val fingerprint = digest(server + path + parameters.toSortedMap() + digest(data))
        val request =
            request(
                    path,
                    if (filename == null) "PUT" else "POST",
                    parameters = parameters,
                    body = body,
                )
                .newBuilder()
                .header("Idempotency-Key", mutationKey(fingerprint))
                .build()
        return await(http.newCall(request)).use {
            ensure(version)
            decodeMutation(it, fingerprint).also { ensure(version) }
        }
    }

    fun events(runId: String, after: Long): Flow<Obj> = callbackFlow {
        val version = generation
        val request =
            request("assistant/runs/$runId/events", parameters = mapOf("after" to after.toString()))
                .newBuilder()
                .header("Accept", "text/event-stream")
                .header("Last-Event-ID", after.toString())
                .build()
        val call =
            http
                .newBuilder()
                .callTimeout(0, TimeUnit.SECONDS)
                .readTimeout(65, TimeUnit.SECONDS)
                .build()
                .newCall(request)
        call.enqueue(
            object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    close(e)
                }

                override fun onResponse(call: Call, response: Response) {
                    try {
                        response.use {
                            if (!it.isSuccessful) decode(it)
                            check(
                                it.header("Content-Type").orEmpty().startsWith("text/event-stream")
                            ) {
                                tr("服务器未返回事件流")
                            }
                            SseReader().read(it.body.byteStream()) { frame ->
                                ensure(version)
                                if (frame.event == "auth-expired")
                                    throw ApiFailure(401, "session_expired", tr("登录已过期，请重新登录"))
                                val event = wire.parseToJsonElement(frame.data).jsonObject
                                if (!trySend(event).isSuccess)
                                    throw IOException(tr("接收缓冲已满，重新同步快照"))
                            }
                        }
                        close()
                    } catch (error: Exception) {
                        close(error)
                    }
                }
            }
        )
        awaitClose { call.cancel() }
    }

    private suspend fun awaitRead(request: Request, version: String): Response {
        try {
            return await(http.newCall(request))
        } catch (error: IOException) {
            if (request.method != "GET") throw error
            ensure(version)
            currentCoroutineContext().ensureActive()
            // A server may close an idle keep-alive connection. Only safe reads are retried.
            http.connectionPool.evictAll()
            return await(http.newCall(request))
        }
    }

    private suspend fun await(call: Call): Response = suspendCancellableCoroutine { continuation ->
        continuation.invokeOnCancellation { call.cancel() }
        call.enqueue(
            object : Callback {
                override fun onFailure(call: Call, e: IOException) {
                    if (continuation.isActive) continuation.resumeWithException(e)
                }

                override fun onResponse(call: Call, response: Response) {
                    try {
                        val loaded = response.use {
                            it.newBuilder()
                                .body(
                                    bounded(it, 24 * 1024 * 1024)
                                        .toResponseBody(it.body.contentType())
                                )
                                .build()
                        }
                        continuation.resume(loaded) { _, value, _ -> value.close() }
                    } catch (error: Exception) {
                        if (continuation.isActive) continuation.resumeWithException(error)
                    }
                }
            }
        )
    }

    private fun bounded(response: Response, maximum: Int): ByteArray {
        require(response.body.contentLength() <= maximum) { tr("响应超过本机处理上限") }
        val source = response.body.source()
        val buffer = okio.Buffer()
        while (source.read(buffer, 8192) != -1L) require(buffer.size <= maximum) {
            tr("响应超过本机处理上限")
        }
        return buffer.readByteArray()
    }

    private fun decodeMutation(response: Response, fingerprint: String?): Obj {
        try {
            // An unreadable 2xx is still an unknown outcome: retain the same key for explicit
            // retry.
            return decode(response).also { if (fingerprint != null) resolved(fingerprint) }
        } catch (error: ApiFailure) {
            if (fingerprint != null && error.status in setOf(400, 401, 403, 404, 422))
                resolved(fingerprint)
            throw error
        }
    }

    private fun decode(response: Response): Obj {
        if (response.code in 300..399)
            throw ApiFailure(response.code, "redirect_rejected", tr("服务器返回重定向，请核对服务器根地址"))
        val raw = bounded(response, 24 * 1024 * 1024)
        val result = runCatching {
            wire.parseToJsonElement(raw.decodeToString()).jsonObject
        }
            .getOrElse { throw IOException(tr("服务器响应格式无效")) }
        if (!response.isSuccessful) {
            val error = result.child("error")
            throw ApiFailure(
                response.code,
                error.str("code"),
                serviceText(error.str("message")).ifEmpty { tr("请求未完成（{0}）", response.code) },
                error,
            )
        }
        return result
    }
}
