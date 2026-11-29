package us.voidpoint.arqs

import kotlinx.serialization.json.JsonElement

open class ARQSError(message: String, cause: Throwable? = null) : Exception(message, cause)
/** Detail and raw response are available explicitly; the exception message avoids server secrets. */
class ARQSHTTPError(
    val statusCode: Int, val detail: JsonElement?, val responseJson: JsonElement?, val responseText: String
) : ARQSError("ARQS HTTP $statusCode") {
    /** Refused redirect destination, stripped of userinfo/query/fragment; never followed. */
    var redirectUrl: String? = null
        internal set
}
class ARQSConnectionError(message: String, cause: Throwable? = null) : ARQSError(message, cause)
class ARQSInsecureTransportError(message: String) : ARQSError(message)
class ARQSProtocolError(message: String, cause: Throwable? = null) : ARQSError(message, cause)

/** Never contains request/response bodies, headers, URLs, queries, or exception text. */
data class TraceEvent(val event: String, val method: String, val path: String, val statusCode: Int? = null)
typealias ARQSTraceHook = (TraceEvent) -> Unit

data class RequestObservation(val requestedUrl: String, val finalUrl: String?, val redirected: Boolean)

/** No response contents retained. observedLength is a lower bound, not necessarily the full body size. */
class ARQSResponseTooLargeError(
    val limit: Long, val declaredLength: Long? = null, val observedLength: Long? = null,
    val statusCode: Int? = null, val phase: String = "decoded",
) : ARQSError("ARQS response exceeds $limit bytes (HTTP $statusCode, $phase)")
