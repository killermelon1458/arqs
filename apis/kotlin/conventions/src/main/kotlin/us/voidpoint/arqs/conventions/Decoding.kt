package us.voidpoint.arqs.conventions

import kotlinx.serialization.json.*
import java.nio.ByteBuffer
import java.nio.CharBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.Charset
import java.nio.charset.CodingErrorAction
import java.util.Base64
import java.util.Locale

/** Byte limits apply to transfer-decoded input and final output, including legacy packets.
 * GZIP output is bounded while inflating, not after allocation. Callers may lower or
 * explicitly raise these limits; neither limit can disable bounds accidentally.
 */
data class DecodeLimits(val maxTransferBytes: Int = 8 * 1024 * 1024, val maxDecodedBytes: Int = 8 * 1024 * 1024) {
    init { require(maxTransferBytes >= 0 && maxDecodedBytes >= 0) { "Decode limits must be nonnegative" } }
}
enum class DecodeErrorCode {
    UNSUPPORTED_ENVELOPE, MISSING_HEADERS, UNSUPPORTED_ENCRYPTION, UNSUPPORTED_TRANSFER_ENCODING,
    INVALID_BASE64, INVALID_UTF8, UNSUPPORTED_CONTENT_ENCODING, INVALID_GZIP, SIZE_LIMIT,
    UNSUPPORTED_CHARSET, INVALID_TEXT
}
data class DecodingIssue(val code: DecodeErrorCode, val message: String)
/** Body bytes are distinct from text; JSON body text is never implicitly parsed into an application schema.
 * ByteArray uses content equality here. Callers should treat returned byte arrays as read-only.
 */
data class DecodedPacketView(
    val isConventionV1: Boolean, val arqsType: String?, val contentType: String?,
    val bodyText: String?, val bodyBytes: ByteArray?, val errors: List<String>,
    val issues: List<DecodingIssue> = emptyList(),
) {
    override fun equals(other: Any?): Boolean = other is DecodedPacketView &&
        isConventionV1 == other.isConventionV1 && arqsType == other.arqsType && contentType == other.contentType &&
        bodyText == other.bodyText && (if (bodyBytes == null) other.bodyBytes == null else other.bodyBytes?.contentEquals(bodyBytes) == true) &&
        errors == other.errors && issues == other.issues
    override fun hashCode(): Int = listOf(isConventionV1, arqsType, contentType, bodyText, bodyBytes?.contentHashCode(), errors, issues).hashCode()
    override fun toString(): String = "DecodedPacketView(isConventionV1=$isConventionV1, bytes=${bodyBytes?.size}, errors=${issues.map { it.code }})"
}
private class DecodeFailure(val code: DecodeErrorCode, message: String) : Exception(message)
internal fun failLimit(): Nothing = throw PayloadLimitException()
internal class PayloadLimitException : Exception()
internal fun strictUtf8(text: String): ByteArray {
    val encoded = Charsets.UTF_8.newEncoder().onMalformedInput(CodingErrorAction.REPORT)
        .onUnmappableCharacter(CodingErrorAction.REPORT).encode(CharBuffer.wrap(text))
    return ByteArray(encoded.remaining()).also { encoded.get(it) }
}
/** Missing envelope means legacy; an explicit unknown version or encryption fails closed. */
fun decodePacketView(body: String?, headers: JsonObject?, limits: DecodeLimits = DecodeLimits()): DecodedPacketView {
    val type = getPacketType(headers); val contentType = normalizedValue(headers?.get(HEADER_CONTENT_TYPE))
    val v1 = isConventionV1(headers)
    fun failure(code: DecodeErrorCode, message: String, bytes: ByteArray? = null) =
        DecodedPacketView(v1, type, contentType, null, bytes, listOf(message), listOf(DecodingIssue(code, message)))
    try {
        val envelope = normalizedValue(headers?.get(HEADER_ARQS_ENVELOPE))
        if (envelope != null && !v1) throw DecodeFailure(DecodeErrorCode.UNSUPPORTED_ENVELOPE, "unsupported arqs_envelope: $envelope")
        if (v1) {
            val missing = CORE_V1_HEADERS.filter { normalizedValue(headers?.get(it)) == null }
            if (missing.isNotEmpty()) throw DecodeFailure(DecodeErrorCode.MISSING_HEADERS, "missing required convention header(s): ${missing.joinToString()}")
        }
        val encryption = normalizedValue(headers?.get(HEADER_ENCRYPTION))?.trim()?.lowercase(Locale.ROOT)
        if (encryption != null && encryption != "none") throw DecodeFailure(DecodeErrorCode.UNSUPPORTED_ENCRYPTION, "unsupported encryption: $encryption")
        if (!v1) {
            if (body == null) return DecodedPacketView(false, type, contentType, null, null, emptyList())
            if (body.length > limits.maxTransferBytes) failLimit()
            val bytes = try { strictUtf8(body) } catch (_: CharacterCodingException) { throw DecodeFailure(DecodeErrorCode.INVALID_UTF8, "invalid UTF-8 body") }
            if (bytes.size > limits.maxTransferBytes || bytes.size > limits.maxDecodedBytes) failLimit()
            return DecodedPacketView(false, type, contentType, body, bytes, emptyList())
        }
        val transfer = pythonString(headers!![HEADER_CONTENT_TRANSFER_ENCODING]!!).trim().lowercase(Locale.ROOT)
        val raw = when (transfer) {
            "utf-8" -> {
                if ((body?.length ?: 0) > limits.maxTransferBytes) failLimit()
                try { strictUtf8(body.orEmpty()) } catch (_: CharacterCodingException) { throw DecodeFailure(DecodeErrorCode.INVALID_UTF8, "invalid UTF-8 body") }
            }
            "base64" -> {
                val text = body.orEmpty()
                if (text.length.toLong() > ((limits.maxTransferBytes.toLong() + 2) / 3) * 4) failLimit()
                val padding = text.takeLastWhile { it == '=' }.length
                val payloadLength = text.length - padding
                if (text.length % 4 != 0 || padding > 2 ||
                    text.take(payloadLength).any { it !in 'A'..'Z' && it !in 'a'..'z' && it !in '0'..'9' && it != '+' && it != '/' } ||
                    (padding == 1 && payloadLength % 4 != 3) || (padding == 2 && payloadLength % 4 != 2))
                    throw DecodeFailure(DecodeErrorCode.INVALID_BASE64, "invalid base64 body")
                try { Base64.getDecoder().decode(text) } catch (_: IllegalArgumentException) { throw DecodeFailure(DecodeErrorCode.INVALID_BASE64, "invalid base64 body") }
            }
            else -> throw DecodeFailure(DecodeErrorCode.UNSUPPORTED_TRANSFER_ENCODING, "unsupported content_transfer_encoding: $transfer")
        }
        if (raw.size > limits.maxTransferBytes) failLimit()
        val coding = pythonString(headers[HEADER_CONTENT_ENCODING]!!).trim().lowercase(Locale.ROOT)
        val decoded = when (coding) {
            "identity" -> raw.also { if (it.size > limits.maxDecodedBytes) failLimit() }
            "gzip" -> try { boundedGunzip(raw, limits.maxDecodedBytes) }
                catch (e: PayloadLimitException) { throw e }
                catch (_: Exception) { throw DecodeFailure(DecodeErrorCode.INVALID_GZIP, "invalid gzip payload") }
            else -> throw DecodeFailure(DecodeErrorCode.UNSUPPORTED_CONTENT_ENCODING, "unsupported content_encoding: $coding")
        }
        val lowered = contentType.orEmpty().trim().lowercase(Locale.ROOT)
        if (!(lowered.startsWith("text/") || lowered.startsWith("application/json") || "+json" in lowered))
            return DecodedPacketView(true, type, contentType, null, decoded, emptyList())
        val charsetParameter = contentType.orEmpty().split(';').drop(1).map { it.trim().split('=', limit = 2) }
            .firstOrNull { it.size == 2 && it[0].trim().equals("charset", true) && it[1].trim().isNotEmpty() }
            ?.get(1)
        val charsetName = charsetParameter?.trim()?.trim('"')?.trim('\'')?.takeIf { it.isNotEmpty() } ?: "utf-8"
        val alias = when (charsetName.lowercase(Locale.ROOT).replace('_', '-')) {
            "utf8", "utf-8-sig" -> "UTF-8"
            "latin-1", "latin1", "iso8859-1" -> "ISO-8859-1"
            "utf-16-le", "utf-16le", "utf16le" -> "UTF-16LE"
            "utf-16-be", "utf-16be", "utf16be" -> "UTF-16BE"
            "utf-32-le", "utf-32le", "utf32le" -> "UTF-32LE"
            "utf-32-be", "utf-32be", "utf32be" -> "UTF-32BE"
            else -> charsetName.replace('_', '-')
        }
        val charset = try { Charset.forName(alias) } catch (_: IllegalArgumentException) {
            return failure(DecodeErrorCode.UNSUPPORTED_CHARSET, "unsupported charset: $charsetName", decoded)
        }
        val name = charsetName.lowercase(Locale.ROOT).replace('_', '-')
        try {
            // Generic UTF-16/32 without a BOM is ambiguous; require a BOM or explicit endianness.
            if (name in listOf("utf-16", "utf16") && decoded.isNotEmpty() &&
                !(decoded.size >= 2 && ((decoded[0] == 0xfe.toByte() && decoded[1] == 0xff.toByte()) || (decoded[0] == 0xff.toByte() && decoded[1] == 0xfe.toByte()))))
                throw CharacterCodingException()
            if (name in listOf("utf-32", "utf32") && decoded.isNotEmpty() &&
                !(decoded.size >= 4 && (decoded.take(4) == listOf(0xff.toByte(),0xfe.toByte(),0.toByte(),0.toByte()) ||
                    decoded.take(4) == listOf(0.toByte(),0.toByte(),0xfe.toByte(),0xff.toByte()))))
                throw CharacterCodingException()
            val bytes = if (name == "utf-8-sig" && decoded.size >= 3 && decoded.take(3) == listOf(0xef.toByte(), 0xbb.toByte(), 0xbf.toByte())) decoded.copyOfRange(3, decoded.size) else decoded
            val text = charset.newDecoder().onMalformedInput(CodingErrorAction.REPORT).onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString()
            return DecodedPacketView(true, type, contentType, text, decoded, emptyList())
        } catch (_: CharacterCodingException) {
            return failure(DecodeErrorCode.INVALID_TEXT, "failed to decode text payload with charset $charsetName", decoded)
        }
    } catch (error: DecodeFailure) { return failure(error.code, error.message.orEmpty()) }
    catch (_: PayloadLimitException) { return failure(DecodeErrorCode.SIZE_LIMIT, "payload exceeds configured decode limit") }
}

/** Text first, then the implemented reaction fallback, then JSON data. Errors take
 * precedence over all fallback rendering so rejected/encrypted content cannot look valid.
 */
@OptIn(kotlinx.serialization.ExperimentalSerializationApi::class)
fun renderPacketText(body: String?, data: JsonObject?, headers: JsonObject?, limits: DecodeLimits = DecodeLimits()): String {
    val decoded = decodePacketView(body, headers, limits)
    if (decoded.errors.isNotEmpty()) return "[${decoded.arqsType ?: "packet"}: ${decoded.errors.first()}]"
    if (!decoded.bodyText.isNullOrEmpty()) return decoded.bodyText
    if (decoded.arqsType == TYPE_REACTION_V1 && !data.isNullOrEmpty()) renderReactionText(data)?.let { return it }
    if (!data.isNullOrEmpty()) return Json { prettyPrint = true; prettyPrintIndent = "  " }.encodeToString(JsonObject.serializer(), data)
    return "[empty message]"
}
