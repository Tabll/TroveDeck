package cn.tabll.knowledgecenter.core

import java.math.BigDecimal
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.serialization.json.*

typealias Obj = JsonObject

val wire = Json { ignoreUnknownKeys = true }

fun obj(vararg pairs: Pair<String, Any?>): Obj =
    JsonObject(pairs.associate { it.first to jsonValue(it.second) })

fun jsonValue(value: Any?): JsonElement =
    when (value) {
        null -> JsonNull
        is JsonElement -> value
        is Boolean -> JsonPrimitive(value)
        is Number -> JsonPrimitive(value)
        is Iterable<*> -> JsonArray(value.map(::jsonValue))
        else -> JsonPrimitive(value.toString())
    }

fun Obj.str(key: String): String = (get(key) as? JsonPrimitive)?.contentOrNull.orEmpty()

fun Obj.int(key: String): Int = (get(key) as? JsonPrimitive)?.intOrNull ?: 0

fun Obj.long(key: String): Long = (get(key) as? JsonPrimitive)?.longOrNull ?: 0L

fun Obj.bool(key: String): Boolean = (get(key) as? JsonPrimitive)?.booleanOrNull ?: false

fun Obj.child(key: String): Obj = get(key) as? Obj ?: obj()

fun Obj.items(key: String = "items"): List<Obj> =
    (get(key) as? JsonArray)?.mapNotNull { it as? Obj } ?: emptyList()

fun Obj.strings(key: String): List<String> =
    (get(key) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull } ?: emptyList()

fun Obj.with(vararg pairs: Pair<String, Any?>) = JsonObject(this + obj(*pairs))

val Obj.id: String
    get() = str("id")

fun money(value: String): String =
    value.toBigDecimalOrNull()?.setScale(2, java.math.RoundingMode.HALF_UP)?.toPlainString() ?: "—"

fun validAmount(value: String): Boolean =
    value.matches(Regex("[0-9]{1,12}(\\.[0-9]{1,2})?")) && value.toBigDecimal() > BigDecimal.ZERO

fun timestamp(value: String, zone: String = "Asia/Shanghai"): String = runCatching {
    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")
        .withZone(ZoneId.of(zone))
        .format(Instant.parse(value))
}
    .getOrDefault(value)

fun readBounded(input: java.io.InputStream, maximum: Int): ByteArray {
    val output = java.io.ByteArrayOutputStream()
    val chunk = ByteArray(8192)
    while (true) {
        val count = input.read(chunk)
        if (count < 0) break
        require(output.size() + count <= maximum) { tr("文件超过本机处理上限") }
        output.write(chunk, 0, count)
    }
    return output.toByteArray()
}
