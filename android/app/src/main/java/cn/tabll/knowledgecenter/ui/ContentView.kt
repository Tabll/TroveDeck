package cn.tabll.knowledgecenter.ui

import android.annotation.SuppressLint
import android.graphics.BitmapFactory
import android.net.Uri
import android.webkit.*
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.webkit.WebViewAssetLoader
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import cn.tabll.knowledgecenter.core.*
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

fun boundedImage(context: android.content.Context, uri: Uri): ByteArray {
    val raw =
        context.contentResolver.openInputStream(uri)?.use { stream ->
            val output = ByteArrayOutputStream()
            val chunk = ByteArray(8192)
            while (true) {
                val count = stream.read(chunk)
                if (count < 0) break
                require(output.size() + count <= 20 * 1024 * 1024) { tr("图片原文件最大 20 MiB") }
                output.write(chunk, 0, count)
            }
            output.toByteArray()
        } ?: error(tr("无法读取图片"))
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(raw, 0, raw.size, bounds)
    require(bounds.outWidth > 0 && bounds.outHeight > 0) { tr("无法解码图片") }
    val options =
        BitmapFactory.Options().apply {
            var size = 1
            while (maxOf(bounds.outWidth, bounds.outHeight) / size > 1536) size *= 2
            inSampleSize = size
        }
    val bitmap = BitmapFactory.decodeByteArray(raw, 0, raw.size, options) ?: error(tr("无法读取图片"))
    return ByteArrayOutputStream().use { output ->
        try {
            bitmap.compress(android.graphics.Bitmap.CompressFormat.JPEG, 88, output)
            require(output.size() <= 5 * 1024 * 1024) { tr("处理后的图片超过 5 MiB") }
            output.toByteArray()
        } finally {
            bitmap.recycle()
        }
    }
}

/**
 * Only packaged assets execute script. No session cookies, remote resources, filesystem URLs or
 * arbitrary native bridge.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ContentView(
    w: Workspace,
    body: String,
    mode: String = "markdown",
    modifier: Modifier = Modifier,
    sources: List<Obj> = emptyList(),
    disabled: Boolean = false,
    imageData: String? = null,
    insertion: PageLinkInsertion? = null,
    onChanged: (String, Int) -> Unit = { _, _ -> },
    onImage: () -> Unit = {},
    onLink: (String, String) -> Unit = { _, _ -> },
) {
    val context = LocalContext.current
    val language = LanguagePreference.current.tag
    val fontSize = 16 * LocalDensity.current.fontScale
    val accent = "#%06X".format(MaterialTheme.colorScheme.primary.toArgb() and 0xFFFFFF)
    var height by remember { mutableIntStateOf(80) }
    var ready by remember { mutableStateOf(false) }
    var view: WebView? by remember { mutableStateOf(null) }
    val dark =
        when (w.user?.str("theme_mode")) {
            "dark" -> true
            "light" -> false
            else -> isSystemInDarkTheme()
        }
    val latestChange by rememberUpdatedState(onChanged)
    val latestImage by rememberUpdatedState(onImage)
    val latestLink by rememberUpdatedState(onLink)
    val token = w.documents.editorKey
    val account = w.api.scope
    DisposableEffect(Unit) {
        onDispose {
            if (mode == "edit" && token == w.documents.editorKey) w.documents.capture = null
            view?.apply {
                stopLoading()
                removeAllViews()
                destroy()
            }
            view = null
        }
    }
    LaunchedEffect(insertion?.id, ready) {
        if (ready && insertion != null && mode == "edit" && token == w.documents.editorKey &&
            account == w.api.scope && !disabled) {
            view?.evaluateJavascript("window.kc.insertLink(${insertion.payload})", null)
        }
    }
    LaunchedEffect(imageData, ready) {
        if (ready && imageData != null)
            view?.evaluateJavascript("window.kc.insertImage(${jsonValue(imageData)})", null)
    }
    AndroidView(
        modifier =
            modifier.then(
                if (mode == "edit") Modifier.fillMaxSize()
                else Modifier.fillMaxWidth().height(height.coerceIn(40, 12000).dp)
            ),
        factory = {
            val loader =
                WebViewAssetLoader.Builder()
                    .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(context))
                    .build()
            WebView(context).apply {
                view = this
                setBackgroundColor(android.graphics.Color.TRANSPARENT)
                settings.apply {
                    javaScriptEnabled = true
                    domStorageEnabled = false
                    databaseEnabled = false
                    allowFileAccess = false
                    allowContentAccess = false
                    cacheMode = WebSettings.LOAD_NO_CACHE
                    mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                    safeBrowsingEnabled = true
                    builtInZoomControls = false
                    displayZoomControls = false
                }
                CookieManager.getInstance().setAcceptCookie(false)
                isVerticalScrollBarEnabled = mode == "edit"
                webViewClient =
                    object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(
                            view: WebView,
                            request: WebResourceRequest,
                        ) = true

                        override fun shouldInterceptRequest(
                            view: WebView,
                            request: WebResourceRequest,
                        ): WebResourceResponse =
                            loader.shouldInterceptRequest(request.url)
                                ?: WebResourceResponse(
                                    "text/plain",
                                    "UTF-8",
                                    403,
                                    "Blocked",
                                    emptyMap(),
                                    ByteArrayInputStream(byteArrayOf()),
                                )

                        override fun onReceivedSslError(
                            view: WebView,
                            handler: SslErrorHandler,
                            error: android.net.http.SslError,
                        ) {
                            handler.cancel()
                        }
                    }
                if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                    w.error = tr("请更新 Android System WebView 以安全使用编辑器")
                    return@apply
                }
                WebViewCompat.addWebMessageListener(
                    this,
                    "nativeEditor",
                    setOf("https://appassets.androidplatform.net"),
                ) { _, message, origin, main, _ ->
                    if (
                        !main ||
                            origin.host != "appassets.androidplatform.net" ||
                            account != w.api.scope
                    )
                        return@addWebMessageListener
                    val raw = message.data.orEmpty()
                    if (raw.length > 24 * 1024 * 1024) return@addWebMessageListener
                    val data =
                        runCatching { wire.parseToJsonElement(raw).jsonObject }.getOrNull()
                            ?: return@addWebMessageListener
                    when (data.str("type")) {
                        "ready" -> ready = true
                        "height" ->
                            if (mode != "edit") height = data.int("height").coerceIn(40, 12000) + 8
                        "changed" ->
                            if (mode == "edit" && token == w.documents.editorKey)
                                latestChange(data.str("html"), data.int("pending"))
                        "pickImage" -> if (mode == "edit") latestImage()
                        "link" -> latestLink(data.str("href"), data.str("source"))
                        "image" ->
                            if (mode == "edit" && token == w.documents.editorKey)
                                w.task {
                                    val id = data.str("id")
                                    var result = ""
                                    var error = ""
                                    try {
                                        result =
                                            w.api
                                                .call(
                                                    "libraries/${w.documents.editor?.str("library_id")}/article-images",
                                                    "POST",
                                                    obj("source" to data.str("source")),
                                                )
                                                .str("data_url")
                                    } catch (e: Exception) {
                                        error = e.message ?: tr("图片归档失败")
                                    }
                                    if (account == w.api.scope && token == w.documents.editorKey)
                                        view?.evaluateJavascript(
                                            "window.kc.imageResult(${jsonValue(id)},${jsonValue(result)},${jsonValue(error)})",
                                            null,
                                        )
                                }
                    }
                }
                loadUrl("https://appassets.androidplatform.net/assets/editor/index.html")
            }
        },
        update = { web ->
            if (ready && mode == "edit" && token == w.documents.editorKey && account == w.api.scope)
                w.documents.capture = {
                    suspendCancellableCoroutine { continuation ->
                        web.evaluateJavascript("window.kc.snapshot()") { raw ->
                            if (continuation.isActive) {
                                try {
                                    check(account == w.api.scope && token == w.documents.editorKey)
                                    val content =
                                        wire
                                            .parseToJsonElement(
                                                wire.parseToJsonElement(raw).jsonPrimitive.content
                                            )
                                            .jsonObject
                                    continuation.resume(
                                        content.str("html") to content.int("pending")
                                    )
                                } catch (error: Exception) {
                                    continuation.resumeWithException(error)
                                }
                            }
                        }
                    }
                }
            if (ready)
                web.evaluateJavascript(
                    "window.kc.configure(${obj("language" to language,"documentKey" to if (mode == "edit") token else "read","mode" to mode,"body" to body,"dark" to dark,"fontSize" to fontSize,"accent" to accent,"sources" to sources,"disabled" to disabled,"sourceUrl" to w.documents.editor?.str("source_url"))})",
                    null,
                )
        },
    )
}
