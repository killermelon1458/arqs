package us.voidpoint.arqs.example

import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.Assert.*
import us.voidpoint.arqs.*
import us.voidpoint.arqs.conventions.*
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import java.net.ServerSocket
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class CombinedSmokeTest {
    @Test fun submitConventionPacketOnMainDispatcher(): Unit = runBlocking {
        val from=UUID.randomUUID(); val to=UUID.randomUUID(); val id=UUID.randomUUID()
        val headers=buildV1Headers("myapp.android.event.v1","text/plain",correlationId=id.toString())
        ServerSocket(0).use { server ->
            var recorded: JsonObject?=null
            val responder=Thread {
                server.accept().use { socket ->
                    val reader=socket.getInputStream().bufferedReader(Charsets.UTF_8)
                    var count=0
                    while (true) {
                        val line=reader.readLine() ?: break
                        if(line.isEmpty()) break
                        if(line.startsWith("Content-Length:",true)) count=line.substringAfter(':').trim().toInt()
                    }
                    // This fixture sends an ASCII body/headers, so char and UTF-8 byte lengths agree.
                    val body=CharArray(count); var offset=0
                    while(offset<count) { val read=reader.read(body,offset,count-offset); check(read>0); offset+=read }
                    recorded=Json.parseToJsonElement(String(body)).jsonObject
                    val reply="""{"result":"accepted","packet_id":"$id"}"""
                    socket.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: ${reply.length}\r\nConnection: close\r\n\r\n"+reply).toByteArray())
                }
            }.apply { start() }
            ARQSClient("http://127.0.0.1:${server.localPort}","synthetic-smoke-key").use { client ->
                val result=withContext(Dispatchers.Main) { client.sendPacket(from,to,body="Android event",headers=headers,packetId=id) }
                assertEquals("accepted",result.result)
            }
            responder.join(3000); assertFalse(responder.isAlive)
            assertEquals(headers,recorded!!["headers"])
            assertEquals("Android event",decodePacketView(recorded!!["body"]!!.jsonPrimitive.content,recorded!!["headers"]!!.jsonObject).bodyText)
        }
    }
}
