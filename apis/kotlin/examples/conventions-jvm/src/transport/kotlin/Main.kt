import us.voidpoint.arqs.*
import kotlinx.coroutines.runBlocking
import java.util.UUID

fun main() = runBlocking {
    check(runCatching { Class.forName("us.voidpoint.arqs.conventions.HeadersKt") }.exceptionOrNull() is ClassNotFoundException)
    val identity=NodeIdentity(UUID.randomUUID(),"synthetic-consumer-key",UUID.randomUUID())
    check(NodeIdentity.fromJson(identity.toJson())==identity)
    ARQSClient("https://example.invalid").use { it.adoptIdentity(identity) }
    println("Transport-only consumer passed; no conventions dependency")
}
