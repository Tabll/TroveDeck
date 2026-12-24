package cn.tabll.knowledgecenter.core

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.json.Json

enum class InterfaceLanguage(val tag: String, val nativeName: String) {
    Chinese("zh-CN", "简体中文"),
    English("en", "English");

    val other
        get() = if (this == Chinese) English else Chinese
}

object LanguagePreference {
    private const val KEY = "interface.language"
    private const val STORE = "trove.interface"
    private val slot = Regex("""\{([0-9]+)\}""")
    private var service: Map<String, String> = emptyMap()
    private var english: Map<String, String> = emptyMap()
    var current by mutableStateOf(InterfaceLanguage.Chinese)
        private set

    fun restore(context: Context) {
        val saved = context.getSharedPreferences(STORE, Context.MODE_PRIVATE).getString(KEY, null)
        applyLanguage(
            context,
            InterfaceLanguage.entries.firstOrNull { it.tag == saved } ?: InterfaceLanguage.Chinese,
        )
    }

    fun select(context: Context, language: InterfaceLanguage) {
        applyLanguage(context, language)
        context
            .getSharedPreferences(STORE, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY, language.tag)
            .apply()
    }

    private fun applyLanguage(context: Context, language: InterfaceLanguage) {
        if (language == InterfaceLanguage.English && english.isEmpty()) {
            fun catalog(name: String) =
                context.assets.open(name).bufferedReader().use {
                    Json.decodeFromString<Map<String, String>>(it.readText())
                }
            service = catalog("service.en.json")
            english = catalog("interface.en.json")
        }
        current = language
    }

    // Only system messages and built-in tool descriptors use this catalog.
    internal fun serviceText(source: String): String =
        if (current == InterfaceLanguage.English) service[source] ?: source else source

    // Only the original format string is scanned. Arguments are opaque user or server data.
    internal fun render(
        source: String,
        values: Array<out Any?>,
        table: Map<String, String> =
            if (current == InterfaceLanguage.English) english else emptyMap(),
    ): String {
        val singular = if (values.firstOrNull() == 1) table[source + "#one"] else null
        val pattern = singular ?: table[source] ?: source
        if (values.isEmpty()) return pattern
        return slot.replace(pattern) { match ->
            val index = match.groupValues[1].toIntOrNull()
            if (index != null && index in values.indices) values[index].toString() else match.value
        }
    }
}

fun tr(source: String, vararg values: Any?): String = LanguagePreference.render(source, values)

fun serviceText(source: String) = LanguagePreference.serviceText(source)

fun toolLabel(label: String, name: String): String {
    if ((name == "web_search" || name == "web_fetch") && " · " in label) {
        return serviceText(label.substringBefore(" · ")) + " · " + label.substringAfter(" · ")
    }
    return serviceText(label)
}
