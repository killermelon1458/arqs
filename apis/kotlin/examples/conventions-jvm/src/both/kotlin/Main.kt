import us.voidpoint.arqs.*
import us.voidpoint.arqs.conventions.*
import kotlinx.serialization.json.*
import java.time.Instant
import java.util.UUID

fun main() {
    val id=UUID.randomUUID()
    val headers=buildV1Headers("myapp.backup.completed.v1","application/json",correlationId=id.toString())
    val packet=DeliveryPacket(id,1,id,id,headers,"Backup finished 🌍",buildJsonObject { put("ok",true) },buildClientMeta("jvm-example"),Instant.now())
    check(decodePacketView(packet.body,packet.headers).bodyText=="Backup finished 🌍")
    check(getCausationId(buildReceiptHeaders(TYPE_RECEIPT_RECEIVED_V1,packet.headers,packet.packetId))==id.toString())
    ARQSClient("https://example.invalid").use { /* No connection is opened by construction. */ }
    println("Combined transport/conventions consumer passed")
}
