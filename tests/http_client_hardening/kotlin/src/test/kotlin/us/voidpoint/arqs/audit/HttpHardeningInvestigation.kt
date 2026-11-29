package us.voidpoint.arqs.audit

import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import okhttp3.mockwebserver.*
import org.junit.jupiter.api.*
import org.junit.jupiter.api.Test
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.zip.GZIPOutputStream
import us.voidpoint.arqs.*
import kotlin.test.*

@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class HttpHardeningInvestigation {
    private val observations = mutableListOf<JsonObject>()
    private val payloadSize = 256 * 1024
    private val diagnosticCap = 16 * 1024 // Sentinel only; NOT a recommended general-purpose default.
    private val timestamp = "2026-01-01T00:00:00Z"
    private fun jsonResponse(code: Int, body: String, mode: String): MockResponse {
        val response = MockResponse().setResponseCode(code).setHeader("Content-Type", "application/json")
        return when (mode) {
            "length" -> response.setBody(body)
            "chunked" -> response.setChunkedBody(body,4096)
            "eof" -> response.setBody(body).removeHeader("Content-Length").setSocketPolicy(SocketPolicy.DISCONNECT_AT_END)
            "gzip" -> {
                val compressed = ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(body.toByteArray()) } }.toByteArray()
                response.setHeader("Content-Encoding","gzip").setBody(okio.Buffer().write(compressed))
            }
            else -> error("Unknown mode")
        }
    }
    private fun record(vararg pairs: Pair<String,JsonElement>) { observations.add(JsonObject(mapOf(*pairs))) }
    @AfterAll fun saveObservations() {
        val file = File(System.getProperty("audit.evidence")); file.parentFile.mkdirs()
        file.writeText(Json { prettyPrint=true }.encodeToString(JsonArray.serializer(),JsonArray(observations)))
    }
    @Test fun completeBodyMaterializedForSuccessErrorAndCompression(): Unit = runBlocking {
        for (code in listOf(200,503)) for (mode in listOf("length","chunked","eof","gzip")) {
            MockWebServer().use { s ->
                s.start()
                val body = if(code==200) """{"status":"${"x".repeat(payloadSize)}","time":"$timestamp"}""" else """{"detail":"${"x".repeat(payloadSize)}"}"""
                s.enqueue(jsonResponse(code,body,mode))
                ARQSClient(s.url("/").toString(),timeout=2.0).use { c ->
                    val observed = if(code==200) c.health().status.length else assertFailsWith<ARQSHTTPError> { c.health() }.responseText.length
                    assertTrue(observed>diagnosticCap)
                    val request=s.takeRequest()
                    val compressed = ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(body.toByteArray()) } }.toByteArray().size
                    record("compressed_wire_bytes" to if(mode=="gzip") JsonPrimitive(compressed) else JsonNull,"case" to JsonPrimitive("full-read"),"status" to JsonPrimitive(code),"framing" to JsonPrimitive(mode),"json_bytes" to JsonPrimitive(body.toByteArray().size),"retained_characters" to JsonPrimitive(observed),"accept_encoding" to JsonPrimitive(request.getHeader("Accept-Encoding")))
                }
            }
        }
        assertTrue(ARQSClient::class.java.methods.any { it.name == "setMaxResponseBytes" })
    }
    @Test fun cancellationWholeCallDeadlineAndConcurrentSendRemainEffective(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start()
            ARQSClient(s.url("/").toString(),"synthetic-audit-key",timeout=1.0).use { c ->
                s.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
                val poll=async { c.pollInbox(wait=30) }
                withContext(Dispatchers.IO) { assertNotNull(s.takeRequest(2,TimeUnit.SECONDS)) }
                val id=UUID.randomUUID();s.enqueue(MockResponse().setBody("""{"result":"accepted","packet_id":"$id"}"""))
                withTimeout(2000) { c.sendPacket(id,id,body="synthetic",packetId=id) }
                poll.cancelAndJoin();assertTrue(poll.isCancelled)
                s.takeRequest()
                record("case" to JsonPrimitive("cancellation-and-concurrent-send"),"cancelled" to JsonPrimitive(poll.isCancelled),"requests" to JsonPrimitive(s.requestCount))
            }
            ARQSClient(s.url("/").toString(),timeout=0.10).use { c ->
                val body="""{"status":"ok","time":"$timestamp"}"""
                s.enqueue(MockResponse().setBody(body).throttleBody(4,40,TimeUnit.MILLISECONDS))
                val start=System.nanoTime()
                assertFailsWith<ARQSConnectionError> { c.health() }
                record("case" to JsonPrimitive("whole-call-timeout"),"elapsed_ms" to JsonPrimitive((System.nanoTime()-start)/1_000_000))
            }
        }
    }
    @Test fun redirectsNeverReachOtherOriginForEitherCredentialFormat(): Unit = runBlocking {
        for(header in listOf("X-ARQS-API-Key","Authorization")) for(method in listOf("GET","POST","DELETE")) for(status in listOf(301,302,303,307,308)) {
            MockWebServer().use { target -> MockWebServer().use { source ->
                target.start();source.start();source.enqueue(MockResponse().setResponseCode(status).setHeader("Location",target.url("/capture")))
                ARQSClient(source.url("/").toString(),"synthetic-audit-key",apiKeyHeader=header).use { c ->
                    val error=assertFailsWith<ARQSHTTPError> { when(method) {
                        "GET" -> c.listEndpoints()
                        "POST" -> c.createEndpoint()
                        else -> c.deleteEndpoint(UUID.randomUUID())
                    } }
                    assertEquals(status,error.statusCode); assertEquals(0,target.requestCount)
                }
            } }
        }
        record("case" to JsonPrimitive("redirect-matrix"),"combinations" to JsonPrimitive(30),"destination_requests" to JsonPrimitive(0))
    }
    @Test fun trustedHttpsRedirectCannotDowngradeAndDiscoveryDoesNotFollow(): Unit = runBlocking {
        val certificate=okhttp3.tls.HeldCertificate.Builder().commonName("localhost").addSubjectAlternativeName("localhost").build()
        val serverTls=okhttp3.tls.HandshakeCertificates.Builder().heldCertificate(certificate).build()
        val store=java.security.KeyStore.getInstance("PKCS12").apply { load(null,null);setCertificateEntry("audit-ca",certificate.certificate) }
        val file=File.createTempFile("arqs-audit-trust-", ".p12")
        file.outputStream().use { store.store(it,"synthetic-test-password".toCharArray()) }
        val properties=listOf("javax.net.ssl.trustStore","javax.net.ssl.trustStorePassword","javax.net.ssl.trustStoreType")
        val old=properties.associateWith { System.getProperty(it) }
        try {
            System.setProperty(properties[0],file.path);System.setProperty(properties[1],"synthetic-test-password");System.setProperty(properties[2],"PKCS12")
            MockWebServer().use { target -> MockWebServer().use { source ->
                target.start();source.useHttps(serverTls.sslSocketFactory(),false);source.start()
                for(header in listOf("X-ARQS-API-Key","Authorization")) for(status in listOf(301,302,303,307,308)) {
                    source.enqueue(MockResponse().setResponseCode(status).setHeader("Location",target.url("/capture")))
                    ARQSClient(source.url("/").toString(),"synthetic-audit-key",apiKeyHeader=header,transportPolicy=TransportPolicy.REQUIRE_HTTPS).use { c ->
                        assertEquals(status,assertFailsWith<ARQSHTTPError> { c.listEndpoints() }.statusCode)
                    }
                }
                assertEquals(10,source.requestCount);assertEquals(0,target.requestCount)
                repeat(10) { source.takeRequest() }
                source.enqueue(MockResponse().setResponseCode(302).setHeader("Location",target.url("/capture")))
                ARQSClient(source.url("/").toString(),"synthetic-audit-key").use { c ->
                    val result=c.probeTransport();assertTrue(result.httpsAttempt!!.redirected)
                }
                val captured=source.takeRequest()
                assertNull(captured.getHeader("X-ARQS-API-Key"));assertNull(captured.getHeader("Authorization"));assertEquals(0,target.requestCount)
                record("case" to JsonPrimitive("https-to-http-refusal-and-probe"),"authenticated_redirects_refused" to JsonPrimitive(10),"destination_requests" to JsonPrimitive(0))
            } }
        } finally { old.forEach { (key,value) -> if(value==null) System.clearProperty(key) else System.setProperty(key,value) }; file.delete() }
    }
    @Test fun malformedTruncatedAndRetryPaths(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start(); ARQSClient(s.url("/").toString(),timeout=0.2).use { c ->
                s.enqueue(MockResponse().setBody("not json")); assertFailsWith<ARQSProtocolError> { c.health() }
                s.enqueue(MockResponse().setBody("{}")); assertFailsWith<ARQSProtocolError> { c.health() }
                s.enqueue(MockResponse().setBody("{}").setHeader("Content-Length",100).setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
                assertFailsWith<ARQSProtocolError> { c.health() }
                s.enqueue(MockResponse().setResponseCode(503).setHeader("Retry-After","0").setBody("{}"))
                assertFailsWith<ARQSHTTPError> { c.register() }; assertEquals(4,s.requestCount)
                s.enqueue(MockResponse().setBody("""{"status":"ok","time":"$timestamp"}""")); assertEquals("ok",c.health().status)
                record("case" to JsonPrimitive("malformed-truncated-retry-recovery"),"requests" to JsonPrimitive(s.requestCount))
            }
        }
    }
    @Test fun tracesDoNotContainReturnedKeysButErrorBodyIsRetained(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();val events=mutableListOf<TraceEvent>();val id=UUID.randomUUID();val key="synthetic-returned-audit-key"
            ARQSClient(s.url("/").toString(),traceHook={events.add(it)}).use { c ->
                s.enqueue(MockResponse().setBody("""{"node_id":"$id","api_key":"$key","default_endpoint_id":"$id"}"""));c.register()
                s.enqueue(MockResponse().setBody("""{"node_id":"$id","api_key":"$key"}"""));c.rotateKey()
                assertFalse(events.toString().contains(key))
                s.enqueue(MockResponse().setResponseCode(400).setBody("""{"detail":"$key"}"""));val error=assertFailsWith<ARQSHTTPError> { c.health() }
                assertTrue(error.responseText.contains(key));assertFalse(error.toString().contains(key))
                record("case" to JsonPrimitive("trace-secrets"),"trace_contains_returned_key" to JsonPrimitive(false),"explicit_error_data_contains_key" to JsonPrimitive(true),"error_message_contains_key" to JsonPrimitive(false))
            }
        }
    }
    @Test fun malformedUtf8AndNegativeLengthAreInvestigatedWithoutHeapPressure(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();ARQSClient(s.url("/").toString(),timeout=0.2).use { c ->
                val body=okio.Buffer().writeUtf8("{\"status\":\"").writeByte(255).writeUtf8("\",\"time\":\"$timestamp\"}")
                s.enqueue(MockResponse().setBody(body))
                assertFailsWith<ARQSProtocolError> { c.health() }
                s.enqueue(MockResponse().setBody("{}").setHeader("Content-Length","-2").setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
                assertFailsWith<ARQSProtocolError> { withTimeout(700) { c.health() } }
                record("case" to JsonPrimitive("malformed-response-completion"),"stranded" to JsonPrimitive(false))
            }
        }
    }
    @Test fun modestConcurrentBodiesHaveNoAggregateResponseBudget(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();s.dispatcher=object:Dispatcher(){ override fun dispatch(request:RecordedRequest):MockResponse =
                MockResponse().setBody("""{"status":"${"x".repeat(128*1024)}","time":"$timestamp"}""").setBodyDelay(100,TimeUnit.MILLISECONDS) }
            ARQSClient(s.url("/").toString()).use { c ->
                val values=List(4){ async { c.health().status } }.awaitAll()
                assertEquals(512*1024,values.sumOf { it.length })
                record("case" to JsonPrimitive("concurrent-responses"),"calls" to JsonPrimitive(values.size),"retained_characters" to JsonPrimitive(values.sumOf { it.length }))
            }
        }
    }
}

@Tag("desired")
class DesiredSecurityRegression {
    @Test fun negativeLengthMustCompleteWithTypedErrorInsteadOfStrandingCoroutine(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();s.enqueue(MockResponse().setBody("{}").setHeader("Content-Length","-2").setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
            ARQSClient(s.url("/").toString(),timeout=0.2).use { c ->
                assertFailsWith<ARQSError> { withTimeout(700) { c.health() } }
            }
        }
    }
    @Test fun successBodyShouldBeRejectedAtConfiguredSentinel(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();s.enqueue(MockResponse().setBody("""{"status":"${"x".repeat(65536)}","time":"2026-01-01T00:00:00Z"}"""))
            ARQSClient(s.url("/").toString()).use { c ->
                // Additive property preserves existing constructor descriptors.
                ARQSClient::class.java.methods.firstOrNull { it.name=="setMaxResponseBytes" }?.invoke(c,16384L)
                assertFailsWith<ARQSError> { c.health() }
            }
        }
    }
    @Test fun errorBodyShouldNotRetainMoreThanConfiguredSentinel(): Unit = runBlocking {
        MockWebServer().use { s ->
            s.start();s.enqueue(MockResponse().setResponseCode(503).setBody("""{"detail":"${"x".repeat(65536)}"}"""))
            ARQSClient(s.url("/").toString()).use { c ->
                ARQSClient::class.java.methods.firstOrNull { it.name=="setMaxResponseBytes" }?.invoke(c,16384L)
                val error=assertFailsWith<ARQSError> { c.health() }
                if(error is ARQSHTTPError) assertTrue(error.responseText.toByteArray().size<=16384)
                else assertFalse(error is ARQSConnectionError)
            }
        }
    }
}
