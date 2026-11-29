import kotlinx.coroutines.runBlocking
import us.voidpoint.arqs.*

fun main(args: Array<String>) = runBlocking {
    require(args.size == 1) { "Usage: run --args='https://your-server'" }
    ARQSClient(args[0], transportPolicy = TransportPolicy.REQUIRE_HTTPS).use { client ->
        println("Health: ${client.health().status}")
    }
}
