package us.voidpoint.arqs

import kotlinx.coroutines.*
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.*
import okhttp3.mockwebserver.*
import org.junit.jupiter.api.Test
import java.io.File
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.test.*

class ClientTest {
    private val id = UUID.fromString("12345678-1234-1234-1234-123456789abc")
    private val other = UUID.fromString("22345678-1234-1234-1234-123456789abc")
    private val time = Instant.parse("2026-01-01T00:00:00Z")
    private val identity get() = NodeIdentity(id, "secret-key", other)
    private val endpoint get() = Endpoint(other, id, null, null, null, time, "active")
    private val packet get() = DeliveryPacket(id, 1, other, other, buildJsonObject { put("unknown", "future.v99") }, "你好 🌍", JsonObject(emptyMap()), JsonObject(emptyMap()), time)
    private val delivery get() = Delivery(other, other, time, "queued", null, packet)
    private fun MockWebServer.json(value: JsonElement) = enqueue(MockResponse().setHeader("Content-Type", "application/json").setBody(value.toString()))
    private inline fun <reified T> MockWebServer.model(value: T) = json(ARQSJson.encodeToJsonElement(value))
    private fun MockWebServer.ok() = json(buildJsonObject { put("ok", true) })
    private fun server(block: suspend (MockWebServer, ARQSClient) -> Unit): Unit = MockWebServer().use { s ->
        s.start(); ARQSClient(s.url("/").toString(), "secret-key").use { c -> runBlocking { block(s, c) } }
    }
    @Test fun identityAndLifecycle() = server { s, c ->
        s.model(identity); assertEquals(identity, c.register()); assertEquals("{}", s.takeRequest().body.readUtf8())
        assertEquals(identity, c.identity)
        val f = File.createTempFile("arqs-identity", ".json")
        try {
            c.saveIdentity(f); assertEquals(identity, NodeIdentity.load(f))
            ARQSClient.fromIdentityFile(s.url("/").toString(), f).use { assertEquals(identity, it.identity) }
            assertEquals(identity.toDict()["node_id"], id.toString())
        } finally { f.delete() }
        s.model(RotatedKey(id, "rotated")); c.rotateKey(); assertEquals("rotated", c.identity!!.apiKey)
        assertEquals("/identity/rotate-key", s.takeRequest().path)
        c.setApiKey("different"); assertNull(c.identity); c.adoptIdentity(identity)
        s.model(IdentityDeleteResult(true, id, 1, 0, 0, 0, 0, 0, 0)); assertTrue(c.deleteIdentity().deleted)
        assertNull(c.identity); assertNull(c.apiKey); assertEquals("DELETE", s.takeRequest().method)
        assertFailsWith<ARQSError> { c.listEndpoints() }
    }
    @Test fun nonAdoptingOperationsAndRacingIdentity() = server { s, c ->
        c.adoptIdentity(identity)
        s.model(identity.copy(apiKey = "unused")); c.register("node", adoptIdentity = false)
        assertEquals("secret-key", c.apiKey); assertEquals("node", ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject["node_name"]!!.jsonPrimitive.content)
        s.model(RotatedKey(id, "unused")); c.rotateKey(false); s.takeRequest(); assertEquals("secret-key", c.apiKey)
        s.enqueue(MockResponse().setBody(ARQSJson.encodeToString(RotatedKey(id, "old-node-key"))).setBodyDelay(150, TimeUnit.MILLISECONDS))
        val rotate = CoroutineScope(currentCoroutineContext()).async { c.rotateKey() }
        withContext(Dispatchers.IO) { assertNotNull(s.takeRequest(2, TimeUnit.SECONDS)) }
        c.adoptIdentity(identity.copy(nodeId = other, apiKey = "new-node")); rotate.await()
        assertEquals("new-node", c.apiKey)
        s.model(IdentityDeleteResult(true, other, 1, 0, 0, 0, 0, 0, 0)); c.deleteIdentity(false)
        assertEquals("new-node", c.apiKey)
    }
    @Test fun endpointsLinksAndWireNulls() = server { s, c ->
        s.model(listOf(endpoint)); assertEquals(endpoint, c.listEndpoints().single()); assertEquals("/endpoints", s.takeRequest().path)
        s.model(endpoint); c.createEndpoint()
        assertEquals(buildJsonObject { put("endpoint_name", JsonNull); put("kind", JsonNull); put("meta", JsonNull) }, ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()))
        s.ok(); c.deleteEndpoint(other); assertEquals("DELETE", s.takeRequest().method)
        for (mode in LinkMode.entries) {
            val code = LinkCode(id, "ABC123", other, mode, time, time, "active")
            s.model(code); assertEquals(code, c.requestLinkCode(other, mode))
            val req = ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject
            assertEquals(ARQSJson.encodeToJsonElement(mode), req["requested_mode"])
        }
        val link = Link(id, id, other, "bidirectional", time, "active")
        s.model(link); assertEquals(link, c.redeemLinkCode(" abc123 ", other))
        assertEquals("ABC123", ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject["code"]!!.jsonPrimitive.content)
        s.model(listOf(link)); assertEquals(listOf(link), c.listLinks()); s.takeRequest()
        s.ok(); c.revokeLink(id); assertEquals("/links/$id", s.takeRequest().path)
    }
    @Test fun packetsArbitraryJsonDuplicatesAndAck() = server { s, c ->
        val arbitrary = ARQSJson.parseToJsonElement("""{"nested":[null,true,9223372036854775807,1.25,{"text":"雪"}]}""").jsonObject
        for (result in listOf("accepted", "duplicate")) {
            s.model(PacketSendResult(result, id, other, null))
            assertEquals(result, c.sendPacket(other, other, data = arbitrary, headers = arbitrary, meta = arbitrary, packetId = id, ttlSeconds = 100).result)
            val request = ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject
            assertEquals(arbitrary, request["headers"]); assertEquals(arbitrary, request["data"]); assertEquals(arbitrary, request["meta"])
            assertEquals(JsonNull, request["body"]); assertEquals(JsonPrimitive(100), request["ttl_seconds"])
        }
        s.model(PacketSendResult("accepted", id)); c.sendPacket(other, other, body = "héllo 🌍", packetId = id)
        assertFalse(ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject.containsKey("ttl_seconds"))
        assertFailsWith<IllegalArgumentException> { c.sendPacket(other, other) }
        repeat(2) { s.json(buildJsonObject { put("deliveries", ARQSJson.encodeToJsonElement(listOf(delivery))) }); assertEquals(delivery, c.pollInbox().single()); assertEquals("/inbox?wait=0&limit=100", s.takeRequest().path) }
        for (status in AckStatus.entries) {
            s.ok(); c.ackDelivery(other, status)
            val r = ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject
            assertEquals(ARQSJson.encodeToJsonElement(status), r["status"]); assertEquals(other.toString(), r["delivery_id"]!!.jsonPrimitive.content)
        }
        s.ok(); c.ackPacket(id); assertEquals(id.toString(), ARQSJson.parseToJsonElement(s.takeRequest().body.readUtf8()).jsonObject["packet_id"]!!.jsonPrimitive.content)
        s.json(buildJsonObject { put("deliveries", JsonArray(emptyList())) }); assertTrue(c.pollInbox().isEmpty())
    }
    @Test fun authenticationObservabilityAndRedaction() = server { s, c ->
        val events = mutableListOf<TraceEvent>(); c.setTraceHook { events.add(it) }
        s.model(identity); c.register(); s.takeRequest()
        assertFalse(events.toString().contains("secret-key")); assertFalse(identity.toString().contains("secret-key")); assertFalse(RotatedKey(id,"secret-key").toString().contains("secret-key"))
        s.model(HealthStatus("ok", time)); c.health(); assertNull(s.takeRequest().getHeader("X-ARQS-API-Key"))
        s.model(HealthStatus("ok", time)); c.health(true); assertEquals("secret-key", s.takeRequest().getHeader("X-ARQS-API-Key"))
        val stats = ServerStats(1, 2, 3, 4, Long.MAX_VALUE, 5, time)
        s.model(stats); assertEquals(Long.MAX_VALUE, c.stats(true).queuedBytesTotal); s.takeRequest()
        ARQSClient(s.url("/").toString(), "Bearer secret", apiKeyHeader = "authorization").use { bearer ->
            s.model(listOf(endpoint)); bearer.listEndpoints(); assertEquals("Bearer secret", s.takeRequest().getHeader("Authorization"))
        }
        for (code in listOf(400,401,403,404,409,422,429,500,503)) {
            s.enqueue(MockResponse().setResponseCode(code).setBody("{\"detail\":{\"secret\":\"secret-key\"}}"))
            val e = assertFailsWith<ARQSHTTPError> { c.listEndpoints() }
            assertEquals(code, e.statusCode); assertNotNull(e.detail); assertNotNull(e.responseJson); assertFalse(e.toString().contains("secret-key")); s.takeRequest()
        }
        assertFalse(events.toString().contains("secret-key"))
        s.enqueue(MockResponse().setResponseCode(502).setBody("not JSON")); assertEquals("not JSON", assertFailsWith<ARQSHTTPError> { c.stats() }.responseText)
    }
    @Test fun cancellationTimeoutAndConcurrency() = server { s, c ->
        s.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        val scope = CoroutineScope(currentCoroutineContext())
        val poll = scope.async { c.pollInbox(wait = 30) }
        withContext(Dispatchers.IO) { assertNotNull(s.takeRequest(2, TimeUnit.SECONDS)) }
        s.model(PacketSendResult("accepted", id)); withTimeout(2000) { c.sendPacket(other, other, body = "send while polling") }
        withContext(Dispatchers.IO) { assertNotNull(s.takeRequest(2, TimeUnit.SECONDS)) }
        poll.cancelAndJoin(); assertTrue(poll.isCancelled)
        s.enqueue(MockResponse().setBody("{\"deliveries\":[]}").setBodyDelay(400, TimeUnit.MILLISECONDS))
        assertFailsWith<ARQSConnectionError> { c.pollInbox(requestTimeout = 0.05) }
        // A short configured timeout must be expanded for a long poll.
        ARQSClient(s.url("/").toString(), "key", timeout = 0.05).use { short ->
            s.enqueue(MockResponse().setBody("{\"deliveries\":[]}").setBodyDelay(150, TimeUnit.MILLISECONDS))
            assertTrue(short.pollInbox(wait = 1).isEmpty())
        }
    }
    @Test fun securityPoliciesRedirectsAndProbe() = server { s, c ->
        for (status in listOf(301,302,303,307,308)) {
            MockWebServer().use { target ->
                target.start(); s.enqueue(MockResponse().setResponseCode(status).setHeader("Location", target.url("/steal")))
                assertEquals(status, assertFailsWith<ARQSHTTPError> { c.listEndpoints() }.statusCode)
                assertEquals(0, target.requestCount); s.takeRequest()
            }
        }
        for (policy in listOf(TransportPolicy.PREFER_HTTPS, TransportPolicy.REQUIRE_HTTPS)) {
            ARQSClient(s.url("/").toString(), "key", transportPolicy = policy, allowLocalHttpAuth = false).use {
                assertFailsWith<ARQSInsecureTransportError> { it.register() }
                assertFailsWith<ARQSInsecureTransportError> { it.listEndpoints() }
            }
        }
        ARQSClient("http://example.com", "key").use { assertFailsWith<ARQSInsecureTransportError> { it.listEndpoints() } }
        ARQSClient(s.url("/").toString(), "key", transportPolicy = TransportPolicy.ALLOW_HTTP, allowLocalHttpAuth = false).use {
            s.model(listOf(endpoint)); it.listEndpoints(); s.takeRequest()
        }
        s.enqueue(MockResponse().setResponseCode(403)); s.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AT_START))
        val probe = c.probeTransport(timeout = 0.2)
        assertTrue(probe.httpAttempt!!.reachable); assertEquals("http_only", probe.classification)
        assertNull(s.takeRequest().getHeader("X-ARQS-API-Key"))
    }
    @Test fun malformedResponsesAndConnectionFailure() = server { s, c ->
        s.enqueue(MockResponse().setBody("not json")); assertFailsWith<ARQSProtocolError> { c.health() }
        s.enqueue(MockResponse().setBody("{}")); assertFailsWith<ARQSProtocolError> { c.health() }
        s.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST)); assertFailsWith<ARQSConnectionError> { c.health() }
        assertEquals(3, s.requestCount)
        c.close(); assertFailsWith<IllegalStateException> { c.health() }
    }
    @Test fun nonIdempotentSubmissionsAreNeverRetried() = server { s, c ->
        s.enqueue(MockResponse().setResponseCode(503).setHeader("Retry-After", "0").setBody("{}"))
        s.model(identity)
        assertEquals(503, assertFailsWith<ARQSHTTPError> { c.register() }.statusCode)
        assertEquals(1, s.requestCount)
        assertEquals(identity, c.register())
        assertEquals(2, s.requestCount)
        c.setApiKey("secret\ninvalid")
        val error = assertFailsWith<IllegalArgumentException> { c.listEndpoints() }
        assertFalse(error.toString().contains("secret"))
    }
    @Test fun tlsValidationIsNotDisabledAndHttpsNeverDowngrades() = runBlocking {
        val certificate = okhttp3.tls.HeldCertificate.Builder().commonName("localhost").addSubjectAlternativeName("localhost").build()
        val credentials = okhttp3.tls.HandshakeCertificates.Builder().heldCertificate(certificate).build()
        MockWebServer().use { s ->
            s.useHttps(credentials.sslSocketFactory(), false); s.start()
            ARQSClient(s.url("/").toString(),timeout=0.5).use { c ->
                assertFailsWith<ARQSConnectionError> { c.health() }
                val probe = c.probeTransport()
                assertEquals("https_failed",probe.classification)
                assertNull(probe.httpAttempt); assertNull(probe.recommendedBaseUrl)
            }
        }
    }
    @Test fun malformedCredentialResponsesCannotLeakThroughExceptionCauses() = server { s, c ->
        val sensitive = """{"node_id":"invalid-uuid","api_key":"returned-secret","default_endpoint_id":"$other"}"""
        s.enqueue(MockResponse().setBody(sensitive))
        val protocol = assertFailsWith<ARQSProtocolError> { c.register() }
        assertFalse(protocol.stackTraceToString().contains("returned-secret"))
        val identity = assertFailsWith<ARQSProtocolError> { NodeIdentity.fromJson(sensitive) }
        assertFalse(identity.stackTraceToString().contains("returned-secret"))
    }
    @Test fun timestampParsingAndConfigurationValidation() {
        for (timestamp in listOf("2026-01-01T00:00:00", "2026-01-01T00:00:00Z", "2026-01-01T01:00:00+01:00")) {
            assertEquals(time, ARQSJson.decodeFromString<HealthStatus>("""{"status":"ok","time":"$timestamp","future":true}""").time)
        }
        assertFailsWith<IllegalArgumentException> { ARQSClient("http://user:password@example.com") }
        assertFailsWith<IllegalArgumentException> { ARQSClient("http://localhost", apiKeyHeader = "Cookie") }
        assertFailsWith<IllegalArgumentException> { ARQSClient("http://localhost", timeout = 0.0) }
    }
}
