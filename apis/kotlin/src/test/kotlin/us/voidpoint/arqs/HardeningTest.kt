package us.voidpoint.arqs

import kotlinx.coroutines.*
import okhttp3.mockwebserver.*
import okio.Buffer
import org.junit.jupiter.api.Test
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit
import java.util.zip.GZIPOutputStream
import kotlin.test.*

class HardeningTest {
    private val json = """{"status":"雪🌍","time":"2026-01-01T00:00:00Z"}"""
    @Test fun responseBoundariesAcrossFramingAndStatus(): Unit = runBlocking {
        for (mode in listOf("length","chunked","eof","gzip")) for (code in listOf(200,503)) for (offset in -1..1) {
            MockWebServer().use { server ->
                server.start()
                val bytes=json.toByteArray()
                val response=MockResponse().setResponseCode(code)
                when(mode) {
                    "length" -> response.setBody(json)
                    "chunked" -> response.setChunkedBody(json,7)
                    "eof" -> response.setBody(json).removeHeader("Content-Length").setSocketPolicy(SocketPolicy.DISCONNECT_AT_END)
                    else -> {
                        val encoded=ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(bytes) } }.toByteArray()
                        response.setBody(Buffer().write(encoded)).setHeader("Content-Encoding","gzip")
                    }
                }
                server.enqueue(response)
                ARQSClient(server.url("/").toString()).use { client ->
                    client.maxResponseBytes=bytes.size.toLong()+offset
                    if(offset<0) {
                        val error=assertFailsWith<ARQSResponseTooLargeError> { client.health() }
                        assertEquals(bytes.size-1L,error.limit);assertEquals(code,error.statusCode)
                        assertFalse(error.toString().contains("雪"))
                    } else if(code==200) assertEquals("雪🌍",client.health().status)
                    else assertEquals(code,assertFailsWith<ARQSHTTPError> { client.health() }.statusCode)
                    assertEquals(1,server.requestCount)
                }
            }
        }
    }
    @Test fun limitsValidateAndPollOverrideDoesNotMutateDefault(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            ARQSClient(server.url("/").toString(),"synthetic").use { client ->
                assertEquals(67_108_864,client.maxResponseBytes)
                for(limit in listOf(0L,-1L,Long.MAX_VALUE,Int.MAX_VALUE.toLong())) {
                    assertFailsWith<IllegalArgumentException> { client.maxResponseBytes=limit }
                    assertFailsWith<IllegalArgumentException> { client.maxWireResponseBytes=limit }
                    assertFailsWith<IllegalArgumentException> { client.pollInbox(maxResponseBytes=limit) }
                }
                client.maxResponseBytes=1
                server.enqueue(MockResponse().setBody("""{"deliveries":[]}"""))
                assertFailsWith<ARQSResponseTooLargeError> { client.pollInbox() }
                server.enqueue(MockResponse().setBody("""{"deliveries":[]}"""))
                assertEquals(emptyList(),client.pollInbox(maxResponseBytes=17))
                assertEquals(1L,client.maxResponseBytes);assertEquals(2,server.requestCount)
            }
        }
    }
    @Test fun gzipExpansionWireBudgetAndRecovery(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            val body="""{"status":"${"x".repeat(65536)}","time":"2026-01-01T00:00:00Z"}"""
            val zipped=ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(body.toByteArray()) } }.toByteArray()
            ARQSClient(server.url("/").toString()).use { client ->
                client.maxResponseBytes=1024
                for(code in listOf(200,503)) {
                    server.enqueue(MockResponse().setResponseCode(code).setHeader("Content-Encoding","gzip").setBody(Buffer().write(zipped)))
                    val error=assertFailsWith<ARQSResponseTooLargeError> { client.health() }
                    assertEquals(1025L,error.observedLength);assertNull(error.declaredLength)
                }
                client.maxWireResponseBytes=1
                server.enqueue(MockResponse().setHeader("Content-Encoding","gzip").setBody(Buffer().write(zipped)))
                assertEquals("wire",assertFailsWith<ARQSResponseTooLargeError> { client.health() }.phase)
                client.maxWireResponseBytes=1024
                server.enqueue(MockResponse().setBody(json));assertEquals("雪🌍",client.health().status)
                assertEquals(4,server.requestCount)
            }
        }
    }
    @Test fun malformedBodyCompletesAndEmptyIsProtocolError(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            ARQSClient(server.url("/").toString(),timeout=0.2).use { client ->
                for(length in listOf("-2","no","9223372036854775808")) {
                    server.enqueue(MockResponse().setBody("{}").setHeader("Content-Length",length).setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
                    assertFailsWith<ARQSError> { withTimeout(700) { client.health() } }
                }
                server.enqueue(MockResponse().setBody(Buffer().writeUtf8("{\"status\":\"").writeByte(255).writeUtf8("\",\"time\":\"2026-01-01T00:00:00Z\"}")))
                assertFailsWith<ARQSProtocolError> { client.health() }
                server.enqueue(MockResponse().setBody(""));assertFailsWith<ARQSProtocolError> { client.health() }
                server.enqueue(MockResponse().setBody("{}").setHeader("Content-Length",100).setSocketPolicy(SocketPolicy.DISCONNECT_AT_END))
                assertFailsWith<ARQSError> { client.health() }
                server.enqueue(MockResponse().setBody(json));assertEquals("雪🌍",client.health().status)
            }
        }
    }
    @Test fun cancellationDuringBodyAndCompletionRaces(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            ARQSClient(server.url("/").toString(),"synthetic").use { client ->
                server.enqueue(MockResponse().setChunkedBody(json,1).throttleBody(1,100,TimeUnit.MILLISECONDS))
                val read=async { client.health() }
                withContext(Dispatchers.IO) { assertNotNull(server.takeRequest(2,TimeUnit.SECONDS)) }
                delay(30);read.cancelAndJoin();assertTrue(read.isCancelled)
                repeat(25) {
                    server.enqueue(MockResponse().setBody(json))
                    val racing=async(start=CoroutineStart.UNDISPATCHED) { client.health() }
                    yield();racing.cancelAndJoin();assertTrue(racing.isCancelled)
                }
            }
        }
    }
    @Test fun compressedHeaderInputIsBoundedAndMalformedGzipCompletes(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            ARQSClient(server.url("/").toString()).use { client ->
                client.maxWireResponseBytes=1024
                // GZIP FNAME can consume input before producing any decoded bytes.
                val header=Buffer().write(byteArrayOf(31,-117,8,8,0,0,0,0,0,0))
                    .writeUtf8("x".repeat(16384)).writeByte(0)
                server.enqueue(MockResponse().setHeader("Content-Encoding","gzip").setChunkedBody(header,128))
                val error=assertFailsWith<ARQSResponseTooLargeError> { withTimeout(2000) { client.health() } }
                assertEquals("wire",error.phase);assertEquals(1025L,error.observedLength)
                server.enqueue(MockResponse().setHeader("Content-Encoding","gzip").setBody("not gzip"))
                assertFailsWith<ARQSConnectionError> { withTimeout(2000) { client.health() } }
                server.enqueue(MockResponse().setChunkedBody("x".repeat(4096),64))
                assertEquals(1025L,assertFailsWith<ARQSResponseTooLargeError> { client.health() }.observedLength)
                server.enqueue(MockResponse().setBody(json));assertEquals("雪🌍",client.health().status)
            }
        }
    }

}
