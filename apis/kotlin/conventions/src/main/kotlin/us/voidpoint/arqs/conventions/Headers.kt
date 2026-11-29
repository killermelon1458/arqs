package us.voidpoint.arqs.conventions

import kotlinx.serialization.json.*
import java.util.Locale
import java.util.UUID

/** Core fields override extraHeaders; explicitly supplied optional fields override extras.
 * Absent optional arguments leave existing optional extension values unchanged, like Python.
 * UUIDs accept Python's string forms; pass UUID.toString() from transport models.
 */
fun buildV1Headers(
    arqsType: String, contentType: String,
    contentTransferEncoding: String = "utf-8", contentEncoding: String = "identity", encryption: String = "none",
    receiptRequest: List<*>? = null, correlationId: String? = null, causationId: String? = null,
    extraHeaders: JsonObject? = null,
): JsonObject = buildJsonObject {
    extraHeaders?.forEach { (key, value) -> put(key, value) }
    put(HEADER_ARQS_ENVELOPE, ARQS_ENVELOPE_V1); put(HEADER_ARQS_TYPE, arqsType)
    put(HEADER_CONTENT_TYPE, contentType); put(HEADER_CONTENT_TRANSFER_ENCODING, contentTransferEncoding)
    put(HEADER_CONTENT_ENCODING, contentEncoding); put(HEADER_ENCRYPTION, encryption)
    normalizeReceipts(receiptRequest?.map { item ->
        when (item) { null -> JsonNull; is JsonElement -> item; is Boolean -> JsonPrimitive(item)
            is Number -> JsonPrimitive(item); else -> JsonPrimitive(item.toString()) }
    }?.let(::JsonArray)).takeIf { it.isNotEmpty() }?.let { values -> put(HEADER_RECEIPT_REQUEST, JsonArray(values.map(::JsonPrimitive))) }
    normalizeUuid(correlationId)?.let { put(HEADER_CORRELATION_ID, it) }
    normalizeUuid(causationId)?.let { put(HEADER_CAUSATION_ID, it) }
}

/** Unlike standard headers, extraMeta intentionally has final precedence. */
fun buildClientMeta(client: String, adapter: String? = null, extraMeta: JsonObject? = null): JsonObject = buildJsonObject {
    put("client", client); if (!adapter.isNullOrEmpty()) put("adapter", adapter)
    extraMeta?.forEach { (key, value) -> put(key, value) }
}
fun getPacketType(headers: JsonObject?): String? = normalizedValue(headers?.get(HEADER_ARQS_TYPE))
fun getCorrelationId(headers: JsonObject?): String? = optionalUuid(headers?.get(HEADER_CORRELATION_ID))
fun getCausationId(headers: JsonObject?): String? = optionalUuid(headers?.get(HEADER_CAUSATION_ID))
fun getReceiptRequest(headers: JsonObject?): List<String> = normalizeReceipts(headers?.get(HEADER_RECEIPT_REQUEST))
fun isConventionV1(headers: JsonObject?): Boolean = normalizedValue(headers?.get(HEADER_ARQS_ENVELOPE))?.trim()?.lowercase(Locale.ROOT) == ARQS_ENVELOPE_V1
fun isReceiptType(arqsType: String?): Boolean = arqsType?.startsWith("receipt.") == true
fun isPresencePingType(arqsType: String?): Boolean = arqsType == TYPE_PRESENCE_PING_V1
fun isPresencePongType(arqsType: String?): Boolean = arqsType == TYPE_PRESENCE_PONG_V1
fun shouldIgnoreReceiptRequest(headers: JsonObject?): Boolean = isReceiptType(getPacketType(headers))
fun buildReceiptHeaders(receiptArqsType: String, originalHeaders: JsonObject?, originalPacketId: String): JsonObject =
    buildV1Headers(receiptArqsType, "application/json", correlationId = getCorrelationId(originalHeaders), causationId = originalPacketId)
fun buildReceiptHeaders(receiptArqsType: String, originalHeaders: JsonObject?, originalPacketId: UUID): JsonObject =
    buildReceiptHeaders(receiptArqsType, originalHeaders, originalPacketId.toString())

internal fun normalizeUuid(value: String?): String? {
    if (value.isNullOrEmpty()) return null
    val hex = value.replace("urn:", "").replace("uuid:", "").trim('{', '}').replace("-", "")
    require(hex.matches(Regex("[0-9a-fA-F]{32}"))) { "invalid UUID header value" }
    return UUID.fromString("${hex.substring(0,8)}-${hex.substring(8,12)}-${hex.substring(12,16)}-${hex.substring(16,20)}-${hex.substring(20)}").toString()
}
internal fun optionalUuid(value: JsonElement?): String? = try { normalizeUuid(normalizedValue(value)) } catch (_: IllegalArgumentException) { null }
internal fun normalizeReceipts(value: JsonElement?): List<String> = (value as? JsonArray)?.mapNotNull {
    normalizedValue(it)?.trim()?.takeIf(String::isNotEmpty)
} ?: emptyList()
internal fun normalizedValue(value: JsonElement?): String? = if (value == null || value == JsonNull || value == JsonPrimitive("")) null else pythonString(value)
/** Python-compatible coercion for JSON values in loosely typed reference headers. */
internal fun pythonString(value: JsonElement): String = when (value) {
    JsonNull -> "None"
    is JsonPrimitive -> when { value.isString -> value.content; value.booleanOrNull != null -> if (value.boolean) "True" else "False"; else -> value.content }
    is JsonArray -> value.joinToString(", ", "[", "]") { pythonRepr(it) }
    is JsonObject -> value.entries.joinToString(", ", "{", "}") { (key, item) -> "${pythonRepr(JsonPrimitive(key))}: ${pythonRepr(item)}" }
}
private fun pythonRepr(value: JsonElement): String {
    if (value !is JsonPrimitive || !value.isString) return pythonString(value)
    val text = value.content
    val quote = if ('\'' in text && '"' !in text) '"' else '\''
    return quote + text.replace("\\", "\\\\").replace(quote.toString(), "\\$quote")
        .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + quote
}
