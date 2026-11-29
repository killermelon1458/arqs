package us.voidpoint.arqs.example

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.runner.RunWith
import org.junit.Test
import org.junit.Assert.*
import kotlinx.coroutines.*
import us.voidpoint.arqs.*
import java.net.ServerSocket
import java.util.UUID

/** Local device-only HTTP fixture: no shared identities or external network traffic. */
@RunWith(AndroidJUnit4::class)
class TransportSmokeTest {
    @Test fun deviceTransportSerializationAndCancellation() = runBlocking {
        val id = NodeIdentity(UUID.randomUUID(), "device-secret", UUID.randomUUID())
        assertEquals(id, NodeIdentity.fromJson(id.toJson()))
        // A one-response fixture exercises actual Android OkHttp sockets and UTC parsing.
        ServerSocket(0).use { server ->
            val responder = Thread {
                server.accept().use { socket ->
                    val reader = socket.getInputStream().bufferedReader()
                    while (!reader.readLine().isNullOrEmpty()) { }
                    val body = """{"status":"ok","time":"2026-01-01T00:00:00"}"""
                    socket.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: ${body.toByteArray().size}\r\nConnection: close\r\n\r\n" + body).toByteArray())
                }
            }.apply { start() }
            ARQSClient("http://127.0.0.1:${server.localPort}", transportPolicy = TransportPolicy.ALLOW_HTTP).use { client ->
                assertEquals("ok", withContext(Dispatchers.Main) { client.health().status })
            }
            responder.join(3000); assertFalse(responder.isAlive)
        }
        ServerSocket(0).use { server ->
            ARQSClient("http://127.0.0.1:${server.localPort}","test", transportPolicy=TransportPolicy.ALLOW_HTTP).use { client ->
                val poll = async { client.pollInbox(wait=30) }
                val socket = withContext(Dispatchers.IO) { server.accept() }
                poll.cancelAndJoin(); assertTrue(poll.isCancelled); socket.close()
            }
        }
    }
    @Test fun deviceResponseLimitRejectsWithoutExposingContent() = runBlocking {
        ServerSocket(0).use { server ->
            val responder = Thread {
                server.accept().use { socket ->
                    val reader=socket.getInputStream().bufferedReader()
                    while (!reader.readLine().isNullOrEmpty()) { }
                    val body="""{"status":"synthetic-sensitive-content","time":"2026-01-01T00:00:00Z"}"""
                    socket.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: ${body.toByteArray().size}\r\nConnection: close\r\n\r\n"+body).toByteArray())
                }
            }.apply { start() }
            ARQSClient("http://127.0.0.1:${server.localPort}",transportPolicy=TransportPolicy.ALLOW_HTTP).use { client ->
                client.maxResponseBytes=16
                try { client.health(); fail("Expected limit rejection") }
                catch (error:ARQSResponseTooLargeError) {
                    assertEquals(16L,error.limit)
                    assertFalse(error.toString().contains("synthetic-sensitive-content"))
                }
            }
            responder.join(3000); assertFalse(responder.isAlive)
        }
    }

}
