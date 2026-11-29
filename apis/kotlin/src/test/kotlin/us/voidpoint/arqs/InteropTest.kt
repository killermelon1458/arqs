package us.voidpoint.arqs

import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import okhttp3.mockwebserver.*
import org.junit.jupiter.api.Tag
import org.junit.jupiter.api.Test
import java.io.File
import java.net.ServerSocket
import java.nio.file.Files
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.test.*

private val root = File(System.getProperty("user.dir")).absoluteFile
private val repo = root.parentFile.parentFile
private val python = System.getenv("ARQS_PYTHON") ?: "python3"
private fun peer(args: JsonObject): JsonObject {
    val process = ProcessBuilder(python, File(root, "integration/python_peer.py").path)
        .apply { environment()["PYTHONDONTWRITEBYTECODE"] = "1" }.start()
    process.outputStream.bufferedWriter().use { it.write(args.toString()) }
    // Peer replies and tracebacks are small and bounded by this test fixture. Wait
    // before reading pipes so a stalled peer cannot bypass the process deadline.
    if (!process.waitFor(30, TimeUnit.SECONDS)) {
        process.destroyForcibly().waitFor(5, TimeUnit.SECONDS)
        error("Python peer timed out")
    }
    val output = process.inputStream.bufferedReader().readText()
    val errors = process.errorStream.bufferedReader().readText()
    // Do not include worker output or tracebacks: they may contain identity JSON.
    check(process.exitValue() == 0) { "Python peer failed (exit ${process.exitValue()}, stderr ${errors.length} bytes)" }
    return ARQSJson.parseToJsonElement(output).jsonObject
}
private class IsolatedServer : AutoCloseable {
    val directory = Files.createTempDirectory("arqs-kotlin-server-").toFile()
    private val port = ServerSocket(0).use { it.localPort }
    val url = "http://127.0.0.1:$port"
    private val process: Process
    init {
        val config = File(directory, "config.toml")
        config.writeText("""
            [storage]
            db_path = "${File(directory, "server.sqlite3").path}"
            [network]
            ip_access_mode = "off"
            [observability]
            health_mode = "node_api_key"
            stats_mode = "node_api_key"
        """.trimIndent())
        process = ProcessBuilder(python, "-m", "uvicorn", "app.main:app", "--app-dir", File(repo,"arqs-server").path,
            "--host", "127.0.0.1", "--port", port.toString(), "--no-access-log", "--timeout-keep-alive", "60")
            .directory(directory).redirectErrorStream(true).redirectOutput(File(directory,"server.log"))
            .apply { environment()["ARQS_CONFIG"] = config.path; environment()["PYTHONDONTWRITEBYTECODE"] = "1" }.start()
        try {
            runBlocking {
                ARQSClient(url, timeout = 0.2).use { client ->
                    withTimeout(15000) {
                        while (true) {
                            check(process.isAlive) { "Isolated server exited; inspect ${File(directory,"server.log")}" }
                            try { client.health(); break } catch (e: ARQSHTTPError) { if (e.statusCode == 401) break; throw e }
                            catch (_: ARQSConnectionError) { delay(100) }
                        }
                    }
                }
            }
        } catch (e: Throwable) { close(); throw e }
    }
    override fun close() { process.destroy(); if (!process.waitFor(5,TimeUnit.SECONDS)) process.destroyForcibly().waitFor(); directory.deleteRecursively() }
}

private suspend fun interop(base: String, live: Boolean) {
    val directory = Files.createTempDirectory("arqs-kotlin-interop-").toFile()
    val clients = mutableListOf<ARQSClient>()
    val identities = mutableListOf<NodeIdentity>()
    var primary: Throwable? = null
    fun client() = ARQSClient(base, transportPolicy = if (live) TransportPolicy.REQUIRE_HTTPS else TransportPolicy.PREFER_HTTPS).also { clients.add(it) }
    val name = "kotlin-interop-${UUID.randomUUID()}"
    try {
        val a = client(); val b = client(); val outsider = client()
        val aid = a.register("$name-a").also { identities.add(it) }
        val bid = b.register("$name-b").also { identities.add(it) }
        val oid = outsider.register("$name-c").also { identities.add(it) }
        if (!live) {
            assertEquals(401, assertFailsWith<ARQSHTTPError> { a.health() }.statusCode)
            assertEquals(401, assertFailsWith<ARQSHTTPError> { a.stats() }.statusCode)
            assertEquals("ok", a.health(true).status); assertTrue(a.stats(true).nodesTotal >= 3)
        }
        // Python-created JSON loaded in Kotlin; then Kotlin JSON loaded in Python.
        val pyFile = File(directory, "python.json")
        peer(buildJsonObject { put("operation","register"); put("base_url",base); put("name","$name-python"); put("path",pyFile.path) })
        val pyIdentity = NodeIdentity.load(pyFile).also { identities.add(it) }
        val pyClient = client().apply { adoptIdentity(pyIdentity) }
        val ktFile = File(directory,"kotlin.json"); aid.save(ktFile)
        val loaded = peer(buildJsonObject { put("operation","load"); put("base_url",base); put("identity",ktFile.path) })
        assertEquals(aid.nodeId.toString(), loaded["node_id"]!!.jsonPrimitive.content)
        assertEquals(aid.defaultEndpointId.toString(), loaded["default_endpoint_id"]!!.jsonPrimitive.content)
        assertTrue(aid.apiKey == loaded["api_key"]!!.jsonPrimitive.content, "Identity credential round trip failed")
        val code = a.requestLinkCode(aid.defaultEndpointId)
        pyClient.redeemLinkCode(code.code, pyIdentity.defaultEndpointId)
        val pythonPacket = UUID.randomUUID()
        peer(buildJsonObject { put("operation","send"); put("base_url",base); put("identity",pyFile.path); put("to",aid.defaultEndpointId.toString()); put("packet_id",pythonPacket.toString()) })
        val received = a.pollInbox().single { it.packet.packetId == pythonPacket }
        assertEquals("Python → Kotlin 🌍", received.packet.body)
        assertEquals(ARQSJson.parseToJsonElement("""{"nested":[true,null,{"雪":9223372036854775807}]}"""),received.packet.data)
        assertEquals(received, a.pollInbox().single { it.packet.packetId == pythonPacket })
        a.ackDelivery(received.deliveryId); assertTrue(a.pollInbox().none { it.packet.packetId == pythonPacket })
        val nested = ARQSJson.parseToJsonElement("""{"nested":[true,null,{"雪":9223372036854775807}]}""").jsonObject
        val kotlinPacket = UUID.randomUUID()
        a.sendPacket(aid.defaultEndpointId,pyIdentity.defaultEndpointId,body="Kotlin → Python 🌍",data=nested,packetId=kotlinPacket)
        peer(buildJsonObject { put("operation","receive"); put("base_url",base); put("identity",pyFile.path); put("packet_id",kotlinPacket.toString()) })
        assertTrue(pyClient.pollInbox().isEmpty())
        val extra = b.createEndpoint("extra", "integration", nested)
        val link = b.redeemLinkCode(a.requestLinkCode(aid.defaultEndpointId).code, extra.endpointId)
        assertTrue(a.listLinks().any { it.linkId == link.linkId }); assertTrue(b.listEndpoints().any { it.endpointId == extra.endpointId })
        assertFailsWith<ARQSHTTPError> { outsider.sendPacket(aid.defaultEndpointId,extra.endpointId,body="ownership") }
        assertFailsWith<ARQSHTTPError> { outsider.sendPacket(oid.defaultEndpointId,extra.endpointId,body="unlinked") }
        val packetId = UUID.randomUUID()
        assertEquals("accepted",a.sendPacket(aid.defaultEndpointId,extra.endpointId,body="text",packetId=packetId).result)
        assertEquals("duplicate",a.sendPacket(aid.defaultEndpointId,extra.endpointId,body="text",packetId=packetId).result)
        assertEquals(409,assertFailsWith<ARQSHTTPError> { a.sendPacket(aid.defaultEndpointId,extra.endpointId,body="conflict",packetId=packetId) }.statusCode)
        val queued = b.pollInbox().single { it.packet.packetId == packetId }; assertEquals(extra.endpointId,queued.destinationEndpointId)
        b.ackPacket(packetId); assertTrue(b.pollInbox().isEmpty())
        a.revokeLink(link.linkId); b.deleteEndpoint(extra.endpointId)
        if (!live) {
            coroutineScope {
                val polling = async { pyClient.pollInbox(wait=5) }
                delay(100)
                val sent = a.sendPacket(aid.defaultEndpointId,pyIdentity.defaultEndpointId,body="concurrent")
                val polled = withTimeout(3000) { polling.await() }.single { it.packet.packetId == sent.packetId }
                pyClient.ackDelivery(polled.deliveryId)
                val cancelled = launch { pyClient.pollInbox(wait=30) }
                delay(100); cancelled.cancelAndJoin(); assertTrue(cancelled.isCancelled)
                assertTrue(withTimeout(3000) { pyClient.pollInbox(wait=1) }.isEmpty())
            }
            for (mode in LinkMode.entries) {
                val endpoint = b.createEndpoint("mode-$mode")
                val directional = b.redeemLinkCode(a.requestLinkCode(aid.defaultEndpointId,mode).code,endpoint.endpointId)
                if (mode != LinkMode.B_TO_A) {
                    val p = a.sendPacket(aid.defaultEndpointId,endpoint.endpointId,body="forward")
                    b.ackPacket(p.packetId)
                } else assertFailsWith<ARQSHTTPError> { a.sendPacket(aid.defaultEndpointId,endpoint.endpointId,body="blocked") }
                if (mode != LinkMode.A_TO_B) {
                    val p = b.sendPacket(endpoint.endpointId,aid.defaultEndpointId,body="reverse")
                    a.ackPacket(p.packetId)
                } else assertFailsWith<ARQSHTTPError> { b.sendPacket(endpoint.endpointId,aid.defaultEndpointId,body="blocked") }
                a.revokeLink(directional.linkId); b.deleteEndpoint(endpoint.endpointId)
            }
            val previous = oid.apiKey
            val rotated = outsider.rotateKey(); identities[identities.indexOf(oid)] = outsider.identity!!
            ARQSClient(base,previous).use { assertEquals(401,assertFailsWith<ARQSHTTPError> { it.listEndpoints() }.statusCode) }
            assertEquals(rotated.apiKey,outsider.apiKey)
        }
    } catch (e: Throwable) { primary = e; throw e }
    finally {
        val remaining = mutableListOf<String>()
        withContext(NonCancellable) {
            for (identity in identities.asReversed()) {
                ARQSClient(base, identity.apiKey, transportPolicy = if (live) TransportPolicy.REQUIRE_HTTPS else TransportPolicy.PREFER_HTTPS).use {
                    try { it.deleteIdentity() } catch (_: Exception) { remaining.add("node=${identity.nodeId}, defaultEndpoint=${identity.defaultEndpointId}") }
                }
            }
        }
        clients.forEach { it.close() }; directory.deleteRecursively()
        if (remaining.isNotEmpty()) {
            val failure = AssertionError("Cleanup failed; resources remaining: ${remaining.joinToString()}")
            if (primary != null) primary.addSuppressed(failure) else throw failure
        }
    }
}
class InteropTest {
    @Test @Tag("integration") fun actualServerInteroperability() = runBlocking { IsolatedServer().use { interop(it.url,false) } }
    @Test @Tag("live") fun explicitlyAuthorizedLiveInteroperability() = runBlocking {
        val url = System.getenv("ARQS_LIVE_URL") ?: error("Set ARQS_LIVE_URL explicitly; live tests are opt-in")
        require(url.startsWith("https://"))
        ARQSClient(url, transportPolicy=TransportPolicy.REQUIRE_HTTPS).use { assertEquals("ok",it.health().status) }
        interop(url,true)
    }
    @Test @Tag("integration") fun pythonAndKotlinProduceEquivalentRequests() = runBlocking {
        MockWebServer().use { s ->
            s.start(); val id = UUID.randomUUID(); val requests = mutableListOf<RecordedRequest>()
            s.dispatcher = object: Dispatcher() {
                override fun dispatch(request: RecordedRequest): MockResponse = MockResponse().setResponseCode(400).setBody("{}")
            }
            withContext(Dispatchers.IO) { peer(buildJsonObject { put("operation","requests"); put("base_url",s.url("/").toString()); put("uuid",id.toString()) }) }
            repeat(26) { requests.add(s.takeRequest(3,TimeUnit.SECONDS) ?: error("Missing Python request $it")) }
            ARQSClient(s.url("/").toString(),"wire-key").use { c ->
                suspend fun attempt(block: suspend () -> Unit) { try { block() } catch (_: ARQSHTTPError) {} }
                attempt { c.register() }; attempt { c.register("wire-node",false) }
                attempt { c.createEndpoint() }; attempt { c.createEndpoint("雪","test",ARQSJson.parseToJsonElement("""{"x":[null,true]}""").jsonObject) }
                attempt { c.listEndpoints() }; attempt { c.deleteEndpoint(id) }
                for (m in LinkMode.entries) attempt { c.requestLinkCode(id,m) }
                attempt { c.redeemLinkCode(" abc123 ",id) }; attempt { c.listLinks() }; attempt { c.revokeLink(id) }
                attempt { c.sendPacket(id,id,body="雪",packetId=id,ttlSeconds=12) }
                attempt { c.sendPacket(id,id,data=ARQSJson.parseToJsonElement("""{"x":[null,true]}""").jsonObject,packetId=id) }
                attempt { c.pollInbox(wait=1,limit=2) }
                for (status in AckStatus.entries) attempt { c.ackDelivery(id,status) }
                attempt { c.ackPacket(id) }; attempt { c.health() }; attempt { c.stats() }
                attempt { c.rotateKey(false) }; attempt { c.deleteIdentity(false) }
            }
            for ((index, py) in requests.withIndex()) {
                val kt = s.takeRequest(3,TimeUnit.SECONDS) ?: error("Missing Kotlin request $index")
                assertEquals(py.method,kt.method,"method $index"); assertEquals(py.path,kt.path,"path $index")
                for (header in listOf("Accept","X-ARQS-API-Key","Authorization")) assertEquals(py.getHeader(header),kt.getHeader(header),"$header $index")
                fun body(r: RecordedRequest) = r.body.readUtf8().let { if(it.isEmpty()) JsonNull else ARQSJson.parseToJsonElement(it) }
                assertEquals(body(py),body(kt),"body $index")
            }
        }
    }
}
