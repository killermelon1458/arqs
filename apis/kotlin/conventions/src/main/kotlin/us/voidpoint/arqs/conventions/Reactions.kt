package us.voidpoint.arqs.conventions

import kotlinx.serialization.json.*
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

/** Emoji identity priority: platform ID, Unicode glyph, then name with colons removed. */
fun getReactionEmojiIdentity(data: JsonObject?): Pair<String, String>? {
    val id = truthyValue(data?.get("emoji_id"))?.trim().orEmpty()
    if (id.isNotEmpty()) return "emoji_id" to id
    val emoji = truthyValue(data?.get("emoji"))?.trim().orEmpty()
    if (emoji.isNotEmpty()) return "emoji" to emoji
    val name = truthyValue(data?.get("emoji_name"))?.trim()?.trim(':').orEmpty()
    return name.takeIf { it.isNotEmpty() }?.let { "emoji_name" to it }
}
fun buildReactionKey(
    forPacketId: String, sourcePlatform: String, sourceUserId: String,
    emoji: String? = null, emojiName: String? = null, emojiId: String? = null,
): String {
    val identity = getReactionEmojiIdentity(buildJsonObject {
        put("emoji", emoji?.let(::JsonPrimitive) ?: JsonNull)
        put("emoji_name", emojiName?.let(::JsonPrimitive) ?: JsonNull)
        put("emoji_id", emojiId?.let(::JsonPrimitive) ?: JsonNull)
    }) ?: throw IllegalArgumentException("one of emoji_id, emoji, or emoji_name is required")
    val platform = sourcePlatform.trim().lowercase(Locale.ROOT)
    val user = sourceUserId.trim()
    require(platform.isNotEmpty()) { "source_platform is required" }
    require(user.isNotEmpty()) { "source_user_id is required" }
    // Fixed lexicographic key order matches Python json.dumps(sort_keys=True).
    val canonical = buildJsonObject {
        put("emoji_kind", identity.first); put("emoji_value", identity.second)
        put("for_packet_id", normalizeUuid(forPacketId) ?: throw IllegalArgumentException("for_packet_id is required"))
        put("source_platform", platform); put("source_user_id", user)
    }.toString()
    val digest = MessageDigest.getInstance("SHA-256").digest(strictUtf8(canonical))
    return "reaction.v1:" + digest.joinToString("") { (it.toInt() and 255).toString(16).padStart(2, '0') }
}
fun buildReactionKey(forPacketId: UUID, sourcePlatform: String, sourceUserId: String,
    emoji: String? = null, emojiName: String? = null, emojiId: String? = null): String =
    buildReactionKey(forPacketId.toString(), sourcePlatform, sourceUserId, emoji, emojiName, emojiId)
fun getReactionKey(data: JsonObject?): String? {
    truthyValue(data?.get("reaction_key"))?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
    return try {
        buildReactionKey(normalizedValue(data?.get("for_packet_id")).orEmpty(),
            truthyValue(data?.get("source_platform")).orEmpty(), truthyValue(data?.get("source_user_id")).orEmpty(),
            normalizedValue(data?.get("emoji")), normalizedValue(data?.get("emoji_name")), normalizedValue(data?.get("emoji_id")))
    } catch (_: IllegalArgumentException) { null }
}
fun renderReactionText(data: JsonObject?): String? {
    val emoji = normalizedValue(data?.get("emoji"))?.trim()?.takeIf { it.isNotEmpty() }
    val name = truthyValue(data?.get("emoji_name"))?.trim().orEmpty()
    val display = emoji ?: when {
        name.isEmpty() -> return null
        (name.startsWith(':') && name.endsWith(':')) || ' ' in name -> name
        else -> ":$name:"
    }
    return when (truthyValue(data?.get("action"))?.trim()?.lowercase(Locale.ROOT)) {
        "set" -> "reacted with $display"
        "remove" -> "removed reaction $display"
        else -> null
    }
}
internal fun truthyValue(value: JsonElement?): String? {
    if (value == null || value == JsonNull || value == JsonPrimitive("") || value == JsonPrimitive(false)) return null
    if (value is JsonPrimitive && !value.isString && value.doubleOrNull == 0.0) return null
    if (value is JsonArray && value.isEmpty() || value is JsonObject && value.isEmpty()) return null
    return pythonString(value)
}
