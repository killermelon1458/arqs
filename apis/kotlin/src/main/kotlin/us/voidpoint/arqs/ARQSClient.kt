package us.voidpoint.arqs

import java.io.Closeable
import java.io.File
import java.io.IOException
import java.net.ProtocolException
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import okio.Buffer
import okio.ForwardingSource
import okio.buffer
import java.net.InetAddress
import java.util.Locale
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.*
import kotlinx.serialization.json.*
import okhttp3.*
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Thin, concurrent coroutine transport. No ACKs, dedupe, application decoding or retries are implicit. */
class ARQSClient(
    baseUrl: String,
    apiKey: String? = null,
    val timeout: Double = 30.0,
    apiKeyHeader: String = "X-ARQS-API-Key",
    val userAgent: String = "arqs-kotlin/0.1.1",
    val transportPolicy: TransportPolicy = TransportPolicy.PREFER_HTTPS,
    val allowLocalHttpAuth: Boolean = true,
    traceHook: ARQSTraceHook? = null,
) : Closeable {
    val baseUrl: String = normalize(baseUrl)
    val apiKeyHeader: String = when (apiKeyHeader.trim().lowercase(Locale.ROOT)) {
        "x-arqs-api-key" -> "X-ARQS-API-Key"
        "authorization" -> "Authorization"
        else -> throw IllegalArgumentException("Unsupported API key header")
    }
    private data class Credentials(val key: String?, val identity: NodeIdentity?, val revision: Long)
    private val stateLock = Any()
    @Volatile private var credentials = Credentials(apiKey, null, 0)
    val apiKey: String? get() = credentials.key
    val identity: NodeIdentity? get() = credentials.identity
    @Volatile private var traceHook: ARQSTraceHook? = traceHook
    @Volatile var lastRequest: RequestObservation? = null
        private set
    val lastRequestRequestedUrl: String? get() = lastRequest?.requestedUrl
    val lastRequestFinalUrl: String? get() = lastRequest?.finalUrl
    val lastRequestRedirected: Boolean get() = lastRequest?.redirected ?: false
    /** Parser-delivered bytes, after transparent HTTP gzip expansion. Snapshot per call. */
    @Volatile var maxResponseBytes: Long = DEFAULT_MAX_RESPONSE_BYTES
        set(value) { validateLimit(value); field = value }
    /** Encoded body budget, before HTTP decompression. Independent finite guard. */
    @Volatile var maxWireResponseBytes: Long = DEFAULT_MAX_RESPONSE_BYTES
        set(value) { validateLimit(value); field = value }
    private data class ResponseBudget(val decoded: Long, val wire: Long, val readBody: Boolean)
    private class BudgetIOException(val error: ARQSResponseTooLargeError) : IOException("ARQS response limit exceeded")
    private val lifecycle = Mutex()
    private val closed = AtomicBoolean(false)
    private val http: OkHttpClient
    init {
        require(timeout.isFinite() && timeout > 0) { "timeout must be positive and finite" }
        http = OkHttpClient.Builder()
            .followRedirects(false).followSslRedirects(false).retryOnConnectionFailure(false)
            // OkHttp otherwise follows a 503 Retry-After: 0 even with connection retry disabled.
            .addNetworkInterceptor { chain ->
                val response = chain.proceed(chain.request())
                val budget = chain.request().tag(ResponseBudget::class.java)!!
                val original = response.body
                try {
                    val declared = declaredLength(response)
                    if (!budget.readBody) return@addNetworkInterceptor response
                    if (declared != null && declared > budget.wire) {
                        chain.call().cancel()
                        throw BudgetIOException(ARQSResponseTooLargeError(budget.wire, declared, null, response.code, "wire"))
                    }
                    val wrapped = original?.let { body ->
                        val source = object : ForwardingSource(body.source()) {
                            var observed = 0L
                            override fun read(sink: Buffer, byteCount: Long): Long {
                                val count = super.read(sink, minOf(byteCount, budget.wire - observed + 1))
                                if (count > 0) observed += count
                                if (observed > budget.wire) {
                                    chain.call().cancel()
                                    throw BudgetIOException(ARQSResponseTooLargeError(budget.wire, declared, observed, response.code, "wire"))
                                }
                                return count
                            }
                        }.buffer()
                        object : ResponseBody() {
                            override fun contentType() = body.contentType()
                            override fun contentLength() = body.contentLength()
                            override fun source() = source
                        }
                    }
                    response.newBuilder().body(wrapped).apply {
                        if (response.code == 503) header("Retry-After", "1")
                    }.build()
                } catch (e: Exception) {
                    try { response.close() } catch (close: Exception) { e.addSuppressed(close) }
                    throw e
                }
            }
            .connectTimeout(millis(timeout), TimeUnit.MILLISECONDS)
            .readTimeout(millis(timeout), TimeUnit.MILLISECONDS)
            .callTimeout(millis(timeout), TimeUnit.MILLISECONDS)
            .build()
        // Permit concurrent sends even when many polls occupy dispatcher slots.
        http.dispatcher.maxRequestsPerHost = 64
    }

    fun setApiKey(apiKey: String?) = synchronized(stateLock) {
        val old = credentials
        credentials = Credentials(apiKey, old.identity?.takeIf { it.apiKey == apiKey }, old.revision + 1)
    }
    fun adoptIdentity(identity: NodeIdentity) = synchronized(stateLock) {
        credentials = Credentials(identity.apiKey, identity, credentials.revision + 1)
    }
    fun setTraceHook(traceHook: ARQSTraceHook?) { this.traceHook = traceHook }
    /** Explicit blocking file operation; use Dispatchers.IO or your own secure storage on Android. */
    fun saveIdentity(file: File): File = (identity ?: throw ARQSError("No identity loaded")).save(file)

    suspend fun register(nodeName: String? = null, adoptIdentity: Boolean = true): NodeIdentity = lifecycle.withLock {
        val before = credentials
        val result = decode<NodeIdentity>(request("POST", "/register", obj { if (nodeName != null) put("node_name", nodeName) }))
        if (adoptIdentity) updateIfCurrent(before) { Credentials(result.apiKey, result, it.revision + 1) }
        result
    }
    suspend fun rotateKey(updateClientKey: Boolean = true): RotatedKey = lifecycle.withLock {
        val before = credentials
        val result = decode<RotatedKey>(request("POST", "/identity/rotate-key", auth = true, credential = before.key))
        if (updateClientKey) updateIfCurrent(before) {
            Credentials(result.apiKey, it.identity?.takeIf { id -> id.nodeId == result.nodeId }?.copy(apiKey = result.apiKey), it.revision + 1)
        }
        result
    }
    suspend fun deleteIdentity(clearClientIdentity: Boolean = true): IdentityDeleteResult = lifecycle.withLock {
        val before = credentials
        val result = decode<IdentityDeleteResult>(request("DELETE", "/identity", auth = true, credential = before.key))
        if (clearClientIdentity) updateIfCurrent(before) { Credentials(null, null, it.revision + 1) }
        result
    }
    private fun updateIfCurrent(before: Credentials, change: (Credentials) -> Credentials) = synchronized(stateLock) {
        if (credentials.revision == before.revision) credentials = change(credentials)
    }

    suspend fun listEndpoints(): List<Endpoint> = decode(request("GET", "/endpoints", auth = true))
    suspend fun createEndpoint(endpointName: String? = null, kind: String? = null, meta: JsonObject? = null): Endpoint =
        decode(request("POST", "/endpoints", obj {
            put("endpoint_name", endpointName?.let(::JsonPrimitive) ?: JsonNull)
            put("kind", kind?.let(::JsonPrimitive) ?: JsonNull); put("meta", meta ?: JsonNull)
        }, auth = true))
    suspend fun deleteEndpoint(endpointId: UUID): JsonObject = decode(request("DELETE", "/endpoints/$endpointId", auth = true))
    suspend fun requestLinkCode(sourceEndpointId: UUID, requestedMode: LinkMode = LinkMode.BIDIRECTIONAL): LinkCode =
        decode(request("POST", "/links/request", obj {
            put("source_endpoint_id", sourceEndpointId.toString()); put("requested_mode", ARQSJson.encodeToJsonElement(requestedMode))
        }, auth = true))
    suspend fun redeemLinkCode(code: String, destinationEndpointId: UUID): Link =
        decode(request("POST", "/links/redeem", obj {
            put("code", code.trim().uppercase(Locale.ROOT)); put("destination_endpoint_id", destinationEndpointId.toString())
        }, auth = true))
    suspend fun listLinks(): List<Link> = decode(request("GET", "/links", auth = true))
    suspend fun revokeLink(linkId: UUID): JsonObject = decode(request("DELETE", "/links/$linkId", auth = true))
    suspend fun sendPacket(
        fromEndpointId: UUID, toEndpointId: UUID, body: String? = null,
        data: JsonObject = JsonObject(emptyMap()), headers: JsonObject = JsonObject(emptyMap()),
        meta: JsonObject = JsonObject(emptyMap()), ttlSeconds: Long? = null,
        packetId: UUID = UUID.randomUUID(), version: Int = 1,
    ): PacketSendResult {
        require(!body.isNullOrEmpty() || data.isNotEmpty()) { "At least one of body or non-empty data must be present" }
        return decode(request("POST", "/packets", obj {
            put("version", version); put("packet_id", packetId.toString())
            put("from_endpoint_id", fromEndpointId.toString()); put("to_endpoint_id", toEndpointId.toString())
            put("headers", headers); put("body", body?.let(::JsonPrimitive) ?: JsonNull)
            put("data", data); put("meta", meta); if (ttlSeconds != null) put("ttl_seconds", ttlSeconds)
        }, auth = true))
    }
    // Preserve the original JVM descriptor and its Kotlin default-argument bridge.
    suspend fun pollInbox(wait: Int = 0, limit: Int = 100, requestTimeout: Double? = null): List<Delivery> =
        pollInbox(wait, limit, requestTimeout, maxResponseBytes)

    /** Per-poll parser byte budget; does not change the client's defaults or ACK. */
    suspend fun pollInbox(wait: Int = 0, limit: Int = 100, requestTimeout: Double? = null,
                          maxResponseBytes: Long): List<Delivery> {
        validateLimit(maxResponseBytes)
        val result = request("GET", "/inbox", auth = true,
            query = mapOf("wait" to wait.toString(), "limit" to limit.toString()),
            seconds = requestTimeout ?: maxOf(timeout, wait.toDouble() + 5), responseLimit = maxResponseBytes)
        return decode(decode<JsonObject>(result)["deliveries"] ?: JsonArray(emptyList()))
    }
    suspend fun ackDelivery(deliveryId: UUID, status: AckStatus = AckStatus.HANDLED): JsonObject =
        ack("delivery_id", deliveryId, status)
    suspend fun ackPacket(packetId: UUID, status: AckStatus = AckStatus.HANDLED): JsonObject =
        ack("packet_id", packetId, status)
    private suspend fun ack(field: String, id: UUID, status: AckStatus): JsonObject = decode(request("POST", "/packet_ack", obj {
        put(field, id.toString()); put("status", ARQSJson.encodeToJsonElement(status))
    }, auth = true))
    /** Pass authenticated=true for node_api_key observability mode. Default remains unauthenticated. */
    suspend fun health(authenticated: Boolean = false): HealthStatus = decode(request("GET", "/health", auth = authenticated))
    suspend fun stats(authenticated: Boolean = false): ServerStats = decode(request("GET", "/stats", auth = authenticated))

    suspend fun probeTransport(baseUrl: String = this.baseUrl, timeout: Double = this.timeout): TransportProbeResult {
        val original = normalize(baseUrl); val url = original.toHttpUrl()
        val httpBase = swapScheme(original, "http")
        val httpsBase = swapScheme(original, "https")
        val httpsAttempt: TransportProbeAttempt
        val httpAttempt: TransportProbeAttempt?
        if (url.isHttps) { httpAttempt = null; httpsAttempt = probe(httpsBase, timeout) }
        else { httpAttempt = probe(httpBase, timeout); httpsAttempt = probe(httpsBase, timeout) }
        val classification = when {
            url.isHttps -> if (httpsAttempt.reachable) "https_only" else "https_failed"
            httpAttempt?.redirected == true && httpAttempt.finalUrl?.startsWith("https://") == true -> "http_redirects_to_https"
            httpAttempt?.reachable == true && httpsAttempt.reachable -> "both_http_and_https"
            httpsAttempt.reachable -> "https_only"
            httpAttempt?.reachable == true -> "http_only"
            else -> "unreachable"
        }
        val recommended = when (classification) {
            "https_only", "both_http_and_https" -> httpsBase
            // Only recommend the tested HTTPS origin, never an arbitrary redirect target.
            "http_redirects_to_https" -> if (httpsAttempt.reachable) httpsBase else null
            "http_only" -> httpBase
            else -> null
        }
        return TransportProbeResult(original, httpBase, httpsBase, httpAttempt, httpsAttempt, recommended, classification)
    }
    private suspend fun probe(base: String, seconds: Double): TransportProbeAttempt {
        val url = "$base/health"
        return try {
            val result = execute(Request.Builder().url(url).header("Accept", "application/json").header("User-Agent", userAgent).build(), seconds, readBody = false)
            val final = result.location?.let { safeDestination(url, it) } ?: url
            TransportProbeAttempt(url, final, true, final != url, result.code.toLong(), null)
        } catch (e: ARQSError) { TransportProbeAttempt(url, null, false, false, null, "Connection failed") }
    }

    private suspend fun request(
        method: String, path: String, body: JsonObject? = null, auth: Boolean = false,
        query: Map<String, String> = emptyMap(), seconds: Double = timeout, credential: String? = credentials.key,
        responseLimit: Long = maxResponseBytes,
    ): JsonElement {
        check(!closed.get()) { "Client is closed" }
        if (auth && credential.isNullOrEmpty()) throw ARQSError("This request requires an API key")
        // Registration also returns credentials, so it obeys transport policy even without an existing key.
        if (auth || path == "/register" || path == "/identity/rotate-key") ensureSecureTransport()
        val url = (baseUrl + path).toHttpUrl().newBuilder().apply { query.forEach { (k, v) -> addQueryParameter(k, v) } }.build()
        val builder = Request.Builder().url(url).header("Accept", "application/json").header("User-Agent", userAgent)
        if (auth) {
            val token = credential!!.trim().let { if (it.startsWith("bearer ", true)) it.substring(7).trim() else it }
            val headerValue = if (apiKeyHeader == "Authorization") "Bearer $token" else credential
            require(headerValue.all { it == '\t' || it.code in 32..126 }) { "API key contains invalid header characters" }
            builder.header(apiKeyHeader, headerValue)
        }
        builder.method(method, body?.toString()?.toRequestBody("application/json; charset=utf-8".toMediaType())
            ?: if (method == "POST") ByteArray(0).toRequestBody(null) else null)
        emit(TraceEvent("http_request", method, tracePath(path)))
        val result = try { execute(builder.build(), seconds, responseLimit) } catch (e: ARQSError) {
            lastRequest = RequestObservation(url.toString(), null, false)
            emit(TraceEvent(if (e is ARQSResponseTooLargeError) "http_response_too_large" else "http_transport_error",
                method, tracePath(path), (e as? ARQSResponseTooLargeError)?.statusCode)); throw e
        }
        lastRequest = RequestObservation(url.toString(), url.toString(), result.code in 300..399)
        emit(TraceEvent(if (result.code in 200..299) "http_response" else "http_response_error", method, tracePath(path), result.code))
        val parsed = try { if (result.text.isEmpty()) JsonNull else ARQSJson.parseToJsonElement(result.text) }
            catch (e: SerializationException) {
                if (result.code !in 200..299) null else throw ARQSProtocolError("Invalid JSON response")
            }
        if (result.code !in 200..299) throw ARQSHTTPError(result.code, (parsed as? JsonObject)?.get("detail") ?: parsed ?: JsonPrimitive(result.text), parsed, result.text).also {
            it.redirectUrl = result.location?.let { location -> safeDestination(url.toString(), location) }
        }
        return parsed ?: JsonNull
    }
    private data class WireResponse(val code: Int, val text: String, val location: String?)
    private suspend fun execute(request: Request, seconds: Double, responseLimit: Long = maxResponseBytes,
                                readBody: Boolean = true): WireResponse = suspendCancellableCoroutine { continuation ->
        require(seconds.isFinite() && seconds > 0) { "Request timeout must be positive and finite" }
        validateLimit(responseLimit)
        if (closed.get()) { continuation.resumeWithException(IllegalStateException("Client is closed")); return@suspendCancellableCoroutine }
        val budget = ResponseBudget(responseLimit, maxWireResponseBytes, readBody)
        // Derived clients share dispatcher/pool; both deadlines cover long-poll reads.
        val call = http.newBuilder().readTimeout(millis(seconds), TimeUnit.MILLISECONDS)
            .callTimeout(millis(seconds), TimeUnit.MILLISECONDS).build()
            .newCall(request.newBuilder().tag(ResponseBudget::class.java, budget).build())
        continuation.invokeOnCancellation { call.cancel() }
        fun failure(e: Exception) {
            val mapped = when (e) {
                is CancellationException -> e
                is BudgetIOException -> e.error
                is ARQSError -> e
                is ProtocolException -> ARQSProtocolError("Invalid HTTP response framing")
                is IOException -> ARQSConnectionError("ARQS response read failed", e)
                else -> ARQSProtocolError("Invalid HTTP response")
            }
            if (continuation.isActive) continuation.resumeWithException(mapped)
        }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) = failure(e)
            override fun onResponse(call: Call, response: Response) {
                try {
                    val value = response.use {
                        val text = if (readBody) readBounded(it, budget.decoded, call) else ""
                        WireResponse(it.code, text, it.header("Location").takeIf { _ -> it.code in 300..399 })
                    }
                    if (continuation.isActive) continuation.resume(value)
                } catch (e: Exception) {
                    // Includes reader/decoder/limit/cleanup runtime failures. Never strand
                    // a continuation or convert coroutine cancellation into a network error.
                    failure(e)
                }
            }
        })
    }

    private fun readBounded(response: Response, limit: Long, call: Call): String {
        val body = response.body ?: return ""
        val declared = declaredLength(response)
        if (declared != null && declared > limit) {
            call.cancel()
            throw ARQSResponseTooLargeError(limit, declared, null, response.code)
        }
        val result = Buffer()
        try {
            while (true) {
                if (call.isCanceled()) throw IOException("Call cancelled")
                val n = body.source().read(result, minOf(8192L, limit - result.size + 1))
                if (result.size > limit) {
                    val observed = result.size
                    result.clear()
                    call.cancel()
                    throw ARQSResponseTooLargeError(limit, declared, observed, response.code)
                }
                if (n == -1L) break
            }
            if (declared != null && result.size != declared) throw ProtocolException("Truncated HTTP response")
            return try {
                Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(result.readByteArray())).toString()
            } catch (e: java.nio.charset.CharacterCodingException) {
                throw ARQSProtocolError("Invalid UTF-8 HTTP response")
            }
        } finally { result.clear() }
    }
    private fun ensureSecureTransport() {
        val url = baseUrl.toHttpUrl()
        if (url.isHttps || transportPolicy == TransportPolicy.ALLOW_HTTP) return
        if (transportPolicy == TransportPolicy.PREFER_HTTPS && allowLocalHttpAuth && isLocal(url.host)) return
        throw ARQSInsecureTransportError("Credential-bearing HTTP blocked; use HTTPS or explicitly allow HTTP")
    }
    private fun emit(event: TraceEvent) {
        try { traceHook?.invoke(event) } catch (e: CancellationException) { throw e } catch (_: Exception) { /* diagnostics cannot fail an operation */ }
    }
    private inline fun <reified T> decode(value: JsonElement): T = try { ARQSJson.decodeFromJsonElement<T>(value) }
        catch (e: Exception) { throw ARQSProtocolError("Invalid ARQS response model") }
    override fun close() {
        if (closed.compareAndSet(false, true)) {
            http.dispatcher.cancelAll(); http.connectionPool.evictAll(); http.dispatcher.executorService.shutdown()
        }
    }
    companion object {
        const val DEFAULT_MAX_RESPONSE_BYTES: Long = 67_108_864L
        private fun validateLimit(value: Long) {
            require(value in 1..(Int.MAX_VALUE.toLong() - 8)) { "Response byte limit must be positive and <= Int.MAX_VALUE - 8" }
        }
        private fun declaredLength(response: Response): Long? {
            if (response.header("Transfer-Encoding") != null) return null
            val values = response.headers.values("Content-Length")
            if (values.isEmpty()) return null
            val value = values.singleOrNull()?.trim()
            if (value.isNullOrEmpty() || value.any { it !in '0'..'9' }) throw ProtocolException("Invalid Content-Length")
            return value.toLongOrNull() ?: throw ProtocolException("Invalid Content-Length")
        }
        fun fromIdentityFile(baseUrl: String, identityPath: File, timeout: Double = 30.0,
            apiKeyHeader: String = "X-ARQS-API-Key", userAgent: String = "arqs-kotlin/0.1.1",
            transportPolicy: TransportPolicy = TransportPolicy.PREFER_HTTPS, allowLocalHttpAuth: Boolean = true,
            traceHook: ARQSTraceHook? = null): ARQSClient {
            val loaded = NodeIdentity.load(identityPath)
            return ARQSClient(baseUrl, timeout = timeout,
                apiKeyHeader = apiKeyHeader, userAgent = userAgent, transportPolicy = transportPolicy,
                allowLocalHttpAuth = allowLocalHttpAuth, traceHook = traceHook).apply { adoptIdentity(loaded) }
        }
        private fun safeDestination(base: String, location: String): String? =
            base.toHttpUrl().resolve(location)?.newBuilder()?.username("")?.password("")
                ?.query(null)?.fragment(null)?.build()?.toString()
        private fun swapScheme(value: String, scheme: String): String {
            val source = value.toHttpUrl()
            val port = if (source.port == HttpUrl.defaultPort(source.scheme)) HttpUrl.defaultPort(scheme) else source.port
            return source.newBuilder().scheme(scheme).port(port).build().toString().trimEnd('/')
        }
        private fun normalize(value: String): String {
            val url = value.trim().toHttpUrl()
            require(url.username.isEmpty() && url.password.isEmpty()) { "URL credentials are not allowed" }
            return url.newBuilder().query(null).fragment(null).build().toString().trimEnd('/')
        }
        private fun millis(seconds: Double): Long {
            require(seconds.isFinite() && seconds > 0 && seconds <= Long.MAX_VALUE / 1000.0)
            return maxOf(1, (seconds * 1000).toLong())
        }
        private fun isLocal(host: String): Boolean {
            if (host == "localhost" || host == "::1") return true
            // Never resolve arbitrary names to decide whether credentials may use cleartext.
            if (!host.matches(Regex("[0-9.]+")) && !host.contains(':')) return false
            return try { InetAddress.getByName(host).let { it.isLoopbackAddress || it.isSiteLocalAddress || it.isLinkLocalAddress } }
                catch (_: Exception) { false }
        }
        private fun tracePath(path: String): String = when {
            path.startsWith("/endpoints/") -> "/endpoints/{id}"
            path.startsWith("/links/") && path != "/links/request" && path != "/links/redeem" -> "/links/{id}"
            else -> path
        }
        private fun obj(block: JsonObjectBuilder.() -> Unit): JsonObject = buildJsonObject(block)
    }
}
