import java.io.File
import java.net.ServerSocket
import java.util.UUID
import kotlinx.coroutines.runBlocking
import us.voidpoint.arqs.*

// Compile exclusively against 0.1.0, then run the identical bytecode with 0.1.1.
fun main() = runBlocking {
    ServerSocket(0).use { server ->
        val responder=Thread {
            repeat(2) {
                server.accept().use { socket ->
                    val reader=socket.getInputStream().bufferedReader()
                    while (!reader.readLine().isNullOrEmpty()) { }
                    val body="""{"deliveries":[]}"""
                    socket.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: ${body.length}\r\nConnection: close\r\n\r\n"+body).toByteArray())
                }
            }
        }.apply { start() }
        val base="http://127.0.0.1:${server.localPort}"
        val identity=NodeIdentity(UUID.randomUUID(),"synthetic",UUID.randomUUID())
        ARQSClient(base).use { client ->
            client.adoptIdentity(identity)
            check(client.pollInbox().isEmpty()) // original default-call bridge
            check(client.pollInbox(0,1,1.0).isEmpty()) // original full method
        }
        ARQSClient(base,"synthetic",30.0,"Authorization","old-binary-consumer",TransportPolicy.ALLOW_HTTP,true,null).close()
        val file=File.createTempFile("arqs-binary-consumer-", ".json")
        try {
            identity.save(file)
            ARQSClient.fromIdentityFile(base,file).use { check(it.identity==identity) }
        } finally { file.delete() }
        responder.join(3000);check(!responder.isAlive)
        println("0.1.0-compiled constructor, factory and poll default/full calls execute with 0.1.1")
    }
}
