@file:UseSerializers(UUIDSerializer::class, InstantSerializer::class)
package us.voidpoint.arqs

import kotlinx.serialization.*
import kotlinx.serialization.descriptors.*
import kotlinx.serialization.encoding.*
import kotlinx.serialization.json.*
import java.io.File
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.util.UUID

/** JSON configuration used for protocol models and Python-compatible identities. */
val ARQSJson = Json { ignoreUnknownKeys = true; encodeDefaults = true }
object UUIDSerializer : KSerializer<UUID> {
    override val descriptor = PrimitiveSerialDescriptor("UUID", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: UUID) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): UUID = UUID.fromString(decoder.decodeString())
}
/** Server-naive timestamps are UTC, matching Python's parser. */
object InstantSerializer : KSerializer<Instant> {
    override val descriptor = PrimitiveSerialDescriptor("UTCInstant", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: Instant) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): Instant {
        val value = decoder.decodeString()
        return try { Instant.parse(value) } catch (_: java.time.format.DateTimeParseException) {
            try { java.time.OffsetDateTime.parse(value).toInstant() }
            catch (_: java.time.format.DateTimeParseException) { LocalDateTime.parse(value).toInstant(ZoneOffset.UTC) }
        }
    }
}
@Serializable enum class LinkMode {
    @SerialName("bidirectional") BIDIRECTIONAL,
    @SerialName("a_to_b") A_TO_B,
    @SerialName("b_to_a") B_TO_A
}
@Serializable enum class AckStatus {
    @SerialName("received") RECEIVED, @SerialName("handled") HANDLED,
    @SerialName("rejected") REJECTED, @SerialName("failed") FAILED,
    @SerialName("invalid") INVALID, @SerialName("unsupported") UNSUPPORTED
}
enum class TransportPolicy { ALLOW_HTTP, PREFER_HTTPS, REQUIRE_HTTPS }

@Serializable
data class NodeIdentity(
    @SerialName("node_id") val nodeId: UUID,
    @SerialName("api_key") val apiKey: String,
    @SerialName("default_endpoint_id") val defaultEndpointId: UUID
) {
    fun toJson(): String = ARQSJson.encodeToString(this)
    fun toDict(): Map<String, String> = mapOf("node_id" to nodeId.toString(), "api_key" to apiKey, "default_endpoint_id" to defaultEndpointId.toString())
    /** Explicit plaintext file storage; prefer application secure storage when available. */
    fun save(file: File): File { file.writeText(toJson() + "\n", Charsets.UTF_8); return file }
    override fun toString(): String = "NodeIdentity(nodeId=$nodeId, apiKey=<redacted>, defaultEndpointId=$defaultEndpointId)"
    companion object {
        fun fromJson(value: String): NodeIdentity = try { ARQSJson.decodeFromString(value) }
            catch (_: Exception) { throw ARQSProtocolError("Invalid identity JSON") }
        fun load(file: File): NodeIdentity = fromJson(file.readText(Charsets.UTF_8))
    }
}

@Serializable
data class RotatedKey(
    @SerialName("node_id") val nodeId: UUID,
    @SerialName("api_key") val apiKey: String
) { override fun toString(): String = "RotatedKey(nodeId=$nodeId, apiKey=<redacted>)" }

@Serializable
data class IdentityDeleteResult(
    @SerialName("deleted") val deleted: Boolean,
    @SerialName("node_id") val nodeId: UUID,
    @SerialName("endpoints_deleted") val endpointsDeleted: Long,
    @SerialName("links_deleted") val linksDeleted: Long,
    @SerialName("routes_deleted") val routesDeleted: Long,
    @SerialName("link_codes_deleted") val linkCodesDeleted: Long,
    @SerialName("packets_deleted") val packetsDeleted: Long,
    @SerialName("deliveries_deleted") val deliveriesDeleted: Long,
    @SerialName("send_events_deleted") val sendEventsDeleted: Long
)

@Serializable
data class Endpoint(
    @SerialName("endpoint_id") val endpointId: UUID,
    @SerialName("node_id") val nodeId: UUID,
    @SerialName("endpoint_name") val endpointName: String? = null,
    @SerialName("kind") val kind: String? = null,
    @SerialName("meta") val meta: JsonObject? = null,
    @SerialName("created_at") val createdAt: Instant,
    @SerialName("status") val status: String
)

@Serializable
data class LinkCode(
    @SerialName("link_code_id") val linkCodeId: UUID,
    @SerialName("code") val code: String,
    @SerialName("source_endpoint_id") val sourceEndpointId: UUID,
    @SerialName("requested_mode") val requestedMode: LinkMode,
    @SerialName("created_at") val createdAt: Instant,
    @SerialName("expires_at") val expiresAt: Instant,
    @SerialName("status") val status: String
)

@Serializable
data class Link(
    @SerialName("link_id") val linkId: UUID,
    @SerialName("endpoint_a_id") val endpointAId: UUID,
    @SerialName("endpoint_b_id") val endpointBId: UUID,
    @SerialName("mode") val mode: String,
    @SerialName("created_at") val createdAt: Instant,
    @SerialName("status") val status: String
)

@Serializable
data class PacketSendResult(
    @SerialName("result") val result: String,
    @SerialName("packet_id") val packetId: UUID,
    @SerialName("delivery_id") val deliveryId: UUID? = null,
    @SerialName("expires_at") val expiresAt: Instant? = null
)

@Serializable
data class DeliveryPacket(
    @SerialName("packet_id") val packetId: UUID,
    @SerialName("version") val version: Int,
    @SerialName("from_endpoint_id") val fromEndpointId: UUID,
    @SerialName("to_endpoint_id") val toEndpointId: UUID,
    @SerialName("headers") val headers: JsonObject,
    @SerialName("body") val body: String? = null,
    @SerialName("data") val data: JsonObject,
    @SerialName("meta") val meta: JsonObject,
    @SerialName("created_at") val createdAt: Instant,
    @SerialName("expires_at") val expiresAt: Instant? = null
)

@Serializable
data class Delivery(
    @SerialName("delivery_id") val deliveryId: UUID,
    @SerialName("destination_endpoint_id") val destinationEndpointId: UUID,
    @SerialName("queued_at") val queuedAt: Instant,
    @SerialName("state") val state: String,
    @SerialName("last_attempt_at") val lastAttemptAt: Instant? = null,
    @SerialName("packet") val packet: DeliveryPacket
)

@Serializable
data class HealthStatus(
    @SerialName("status") val status: String,
    @SerialName("time") val time: Instant
)

@Serializable
data class ServerStats(
    @SerialName("nodes_total") val nodesTotal: Long,
    @SerialName("endpoints_total") val endpointsTotal: Long,
    @SerialName("active_links_total") val activeLinksTotal: Long,
    @SerialName("queued_packets_total") val queuedPacketsTotal: Long,
    @SerialName("queued_bytes_total") val queuedBytesTotal: Long,
    @SerialName("link_codes_active_total") val linkCodesActiveTotal: Long,
    @SerialName("time") val time: Instant
)

@Serializable
data class TransportProbeAttempt(
    @SerialName("requested_url") val requestedUrl: String,
    @SerialName("final_url") val finalUrl: String? = null,
    @SerialName("reachable") val reachable: Boolean,
    @SerialName("redirected") val redirected: Boolean,
    @SerialName("status_code") val statusCode: Long? = null,
    @SerialName("error") val error: String? = null
)

@Serializable
data class TransportProbeResult(
    @SerialName("original_base_url") val originalBaseUrl: String,
    @SerialName("normalized_http_base_url") val normalizedHttpBaseUrl: String? = null,
    @SerialName("normalized_https_base_url") val normalizedHttpsBaseUrl: String? = null,
    @SerialName("http_attempt") val httpAttempt: TransportProbeAttempt? = null,
    @SerialName("https_attempt") val httpsAttempt: TransportProbeAttempt? = null,
    @SerialName("recommended_base_url") val recommendedBaseUrl: String? = null,
    @SerialName("classification") val classification: String
)
