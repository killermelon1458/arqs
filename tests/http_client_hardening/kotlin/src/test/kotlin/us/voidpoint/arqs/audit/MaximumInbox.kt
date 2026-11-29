package us.voidpoint.arqs.audit
import java.io.File
import kotlinx.coroutines.runBlocking
import us.voidpoint.arqs.*
/** Invoked only by the disposable-server runner. Credentials never enter arguments or logs. */
fun main() = runBlocking {
    val identity=NodeIdentity.load(File(System.getenv("ARQS_TEST_IDENTITY")))
    ARQSClient(System.getenv("ARQS_TEST_URL")).use { client ->
        client.adoptIdentity(identity)
        val deliveries=client.pollInbox(limit=200)
        check(deliveries.size==200)
        check(deliveries.all { it.packet.body!!.isNotEmpty() })
        // A tighter per-call cap fails without consuming anything or mutating defaults.
        try { client.pollInbox(limit=200,maxResponseBytes=262_144);error("Expected size error") }
        catch (_:ARQSResponseTooLargeError) { }
        check(client.pollInbox(limit=1).size==1)
        println("Kotlin accepted 200 maximum-payload deliveries; oversize recovery preserved queue")
    }
}
