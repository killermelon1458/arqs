import us.voidpoint.arqs.conventions.*
import kotlinx.serialization.json.*

fun main() {
    check(runCatching { Class.forName("us.voidpoint.arqs.ARQSClient") }.exceptionOrNull() is ClassNotFoundException)
    check(runCatching { Class.forName("okhttp3.OkHttpClient") }.exceptionOrNull() is ClassNotFoundException)
    val headers=buildV1Headers("myapp.sensor.sample.v1","text/plain",extraHeaders=buildJsonObject { put("x-room","lab") })
    check(decodePacketView("Sensor ready 🌍",headers).bodyText=="Sensor ready 🌍")
    println("Conventions-only consumer passed; no transport or HTTP dependency")
}
