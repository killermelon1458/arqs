package us.voidpoint.arqs.conventions

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.*
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.Test
import us.voidpoint.arqs.*
import java.time.Instant
import java.util.UUID
import kotlin.test.*

class TransportIntegrationTest {
    @Test fun constructSubmitReceiveDecodeWithoutEnforcingConventionsInTransport(): Unit = runBlocking {
        MockWebServer().use { server ->
            server.start()
            ARQSClient(server.url("/").toString(),"synthetic-integration-key").use { client ->
                val from=UUID.randomUUID(); val to=UUID.randomUUID(); val packetId=UUID.randomUUID(); val deliveryId=UUID.randomUUID()
                val h=buildV1Headers("myapp.sensor.sample.v1","application/json",correlationId=packetId.toString(),extraHeaders=json("""{"x-location":{"room":"lab","values":[true,null]}}"""))
                val data=json("""{"temperature":21.5,"source":"雪"}"""); val meta=buildClientMeta("jvm-test")
                server.enqueue(MockResponse().setBody(ARQSJson.encodeToString(PacketSendResult("accepted",packetId,deliveryId))))
                client.sendPacket(from,to,body="Sensor ready 🌍",data=data,headers=h,meta=meta,packetId=packetId)
                val request=Json.parseToJsonElement(server.takeRequest().body.readUtf8()).jsonObject
                assertEquals(h,request["headers"]); assertEquals(data,request["data"]); assertEquals(meta,request["meta"])
                val now=Instant.parse("2026-01-01T00:00:00Z")
                val delivery=Delivery(deliveryId,to,now,"queued",null,DeliveryPacket(packetId,1,from,to,h,"Sensor ready 🌍",data,meta,now))
                server.enqueue(MockResponse().setBody(buildJsonObject { put("deliveries",ARQSJson.encodeToJsonElement(listOf(delivery))) }.toString()))
                val received=client.pollInbox().single().packet
                assertEquals("Sensor ready 🌍",decodePacketView(received.body,received.headers).bodyText)
                assertEquals("myapp.sensor.sample.v1",getPacketType(received.headers))
                assertEquals("Sensor ready 🌍",renderPacketText(received.body,received.data,received.headers))
                assertEquals(2,server.requestCount) // No implicit ACK, receipt, presence response or other networking.
                server.enqueue(MockResponse().setBody(ARQSJson.encodeToString(PacketSendResult("accepted",packetId))))
                client.sendPacket(from,to,body="independent convention",headers=json("""{"arqs_envelope":"custom-system","custom":[1,null]}"""))
            }
        }
    }
}
