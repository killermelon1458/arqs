# Optional ARQS Kotlin conventions — experimental v0.1.0

An offline Kotlin/JVM equivalent of the public Python `apis/arqs_conventions.py`
helpers. Use it on Android or ordinary JVM software to construct headers, inspect
packet types/relationships, decode supported bodies and render text. It does no
networking, persistence, automatic receipts, ACKs, retries or application execution.

Conventions are entirely optional. `arqs-kotlin` transport neither depends on nor
interprets this library. You can use raw transport, standard conventions, your own
types within the standard envelope, unrelated conventions, or combinations. Packet
types remain open strings. Payload-format interoperability does not mean every
application understands another application's custom semantics.

## Install and build

Coordinates are independently versioned:

```kotlin
dependencies {
    implementation("us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0")
    // Only if your application also needs ARQS networking:
    implementation("us.voidpoint.arqs:arqs-kotlin:0.1.0")
}
```

From `apis/kotlin/`, build without any Android SDK or active ARQS connection:

```sh
./gradlew build
./gradlew prepareLocalMavenRepository
```

The second command builds/syncs a local Maven layout through build/copy tasks.
It invokes no publication task and performs no upload. In consumer settings:

```kotlin
dependencyResolutionManagement {
    repositories {
        mavenCentral()
        maven {
            url = uri("/absolute/path/to/arqs/apis/kotlin/build/repository")
            content { includeGroup("us.voidpoint.arqs") }
        }
        // Android consumers also need google() for their own Android dependencies.
    }
}
```

Keep the JAR together with its POM/module metadata, or copy the whole Maven layout.
A lone JAR does not carry transitive dependencies. Only Kotlin stdlib 2.2.10 and
kotlinx.serialization JSON/core 1.9.0 are required by conventions; no transport,
OkHttp, coroutines or Android framework dependency is pulled into its runtime.

For source-checkout consumption instead, add
`includeBuild("/absolute/path/to/arqs/apis/kotlin")` to consumer settings and use
the same coordinate. The transport version remains 0.1.0. Conventions has its own
version in `conventions/build.gradle.kts`.

Build with JDK 17+ (validated on JDK 21), Kotlin 2.2.10, checksum-pinned Gradle
8.14.3. Runtime targets are Java 8+ and Android API 26+, matching transport.
Java Base64 and standard charset/inflater APIs are available at that Android
baseline without core-library desugaring. Use a compatible Kotlin compiler. No
Kotlin Multiplatform target is added. See the report for actual runtime coverage.

## Standard and application-specific headers

```kotlin
import us.voidpoint.arqs.conventions.*
import kotlinx.serialization.json.*
import java.util.UUID

val eventId = UUID.randomUUID()
val headers = buildV1Headers(
    arqsType = "myapp.sensor.sample.v1", // No type registration or enum required.
    contentType = "application/json",
    receiptRequest = listOf("received", "processed"),
    correlationId = eventId.toString(),
    extraHeaders = buildJsonObject {
        put("x-site", "homelab")
        put("x-context", buildJsonObject { put("room", "lab"); put("calibrated", true) })
    },
)
val data = buildJsonObject { put("temperature", 21.5); put("units", "C") }
val meta = buildClientMeta(client = "sensor-agent", extraMeta = buildJsonObject { put("tags", buildJsonArray { add("lab"); add(JsonNull) }) })
```

Wire keys retain their exact Python names. Headers and metadata use `JsonObject`;
values may be nested objects/arrays, strings, numbers, booleans or nulls. The six
core header defaults are `v1`, the supplied open type/content type, `utf-8`,
`identity`, and `none`. Core values override `extraHeaders`. Explicit nonempty
optional arguments override corresponding extras; absent/empty optionals leave
existing extra values intact, matching Python (including invalid optional extras).
`extraMeta` intentionally has final precedence over client/adapter.

UUID strings normalize to lowercase canonical form, including uppercase, compact,
braced and urn:uuid: input. Pass `UUID.toString()` from transport models; receipt
and reaction helpers also accept UUID objects. Bad builder UUIDs throw
`IllegalArgumentException`; getter UUIDs return null if invalid.

`getPacketType`, `getCorrelationId`, `getCausationId`, `getReceiptRequest`, and
`isConventionV1` inspect without modifying headers. Receipt extraction trims and
omits null/empty items, preserves duplicates and unknown names, and ignores a
non-array header. It is normalization, not a receipt capability allowlist.

## Decode and render

```kotlin
val decoded = decodePacketView(body = "Hello 🌍", headers = buildV1Headers(
    TYPE_MESSAGE_V1, contentType = "text/plain; charset=utf-8",
))
check(decoded.errors.isEmpty())
println(decoded.bodyText)
// decoded.bodyBytes holds actual decoded bytes independently of text.
val text = renderPacketText(body = null, data = data, headers = headers)
```

`DecodedPacketView` exposes `isConventionV1`, `arqsType`, `contentType`, `bodyText`,
`bodyBytes`, Python-style `errors: List<String>` and additional typed `issues`.
`DecodingIssue.code` is a stable `DecodeErrorCode`; message text does not include
raw payload snippets or platform exception traces. No logs are emitted by this
library. Treat returned ByteArray values as read-only. Byte equality is content
based. Encoding/header mistakes return a view with errors instead of crashing.
Local builder/limit configuration errors use `IllegalArgumentException`.

Supported pipeline: transfer UTF-8 or strict standard Base64 → identity or GZIP
content coding → optional strict charset decoding for textual MIME-like types.
Textual detection follows Python: `text/*`, `application/json...`, or a `+json`
substring. Default charset is UTF-8. Quoted/case-insensitive charset parameters and
common Python aliases such as `latin_1`, `utf_8`, and `utf-8-sig` are supported.
Other charset availability depends on the JVM/Android runtime; unknown ones report
UNSUPPORTED_CHARSET. Malformed or unmappable characters are errors, never silently
replaced. Generic UTF-16/UTF-32 requires a BOM. Binary content retains bytes without text.

For GZIP text, application code can encode using the standard library:

```kotlin
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.zip.GZIPOutputStream

val compressed = ByteArrayOutputStream().also { output ->
    GZIPOutputStream(output).use { it.write("Compressed 雪".toByteArray(Charsets.UTF_8)) }
}.toByteArray()
val encoded = Base64.getEncoder().encodeToString(compressed)
val compressedHeaders = buildV1Headers("myapp.log.v1", "text/plain",
    contentTransferEncoding = "base64", contentEncoding = "gzip")
check(decodePacketView(encoded, compressedHeaders).bodyText == "Compressed 雪")
```

Absent/null/empty envelope means legacy text; an explicit unsupported envelope
fails closed. Unsupported encryption identifiers fail even for legacy packets.
Missing required v1 headers, malformed encodings or unsupported codings produce
errors. JSON body text remains text; the library does not parse or infer your
application schema. The separate `data` argument is rendered as pretty JSON only
as a fallback. Valid nonempty body text has precedence; implemented reaction.v1
fallback comes next, then JSON data, then `[empty message]`. Any decoding error
instead produces an error label before those fallbacks. This deliberately avoids
rendering rejected payloads as apparently valid messages.

## Receipts, presence and reactions

```kotlin
val receivedHeaders = headers
val receiptHeaders = buildReceiptHeaders(
    receiptArqsType = TYPE_RECEIPT_RECEIVED_V1,
    originalHeaders = receivedHeaders,
    originalPacketId = eventId,
)
check(shouldIgnoreReceiptRequest(receiptHeaders))
check(getCorrelationId(receiptHeaders) == getCorrelationId(receivedHeaders))
check(getCausationId(receiptHeaders) == eventId.toString())
val ping = isPresencePingType(TYPE_PRESENCE_PING_V1)
val pong = isPresencePongType(TYPE_PRESENCE_PONG_V1)
val reactionKey = buildReactionKey(eventId, "android", "local-user", emoji = "🔥")
```

Receipts preserve valid correlation, set causation, and do not request receipts.
`isReceiptType` matches the case-sensitive `receipt.` prefix; callers should ignore
requests on receipt packets. Presence helpers only classify; there is no automatic
response. Reaction helpers (`getReactionEmojiIdentity`, `buildReactionKey`,
`getReactionKey`, `renderReactionText`) match already implemented Python behavior,
including platform-ID/glyph/name identity priority and stable SHA-256 keys.

These helpers never transmit packets. A transport ACK is server queue removal,
not an application receipt, proof of processing, or a human-read indication.

## Alongside transport

With both dependencies, convention construction/interpretation remains explicit:

```kotlin
import us.voidpoint.arqs.ARQSClient

// In an application coroutine, using already linked owned/remote UUID endpoints:
// client: ARQSClient, localEndpointId: UUID, remoteEndpointId: UUID
val result = client.sendPacket(localEndpointId, remoteEndpointId,
    body = "Sensor sample available", data = data, headers = headers, meta = meta)
for (delivery in client.pollInbox(wait = 20)) {
    val packet = delivery.packet
    val view = decodePacketView(packet.body, packet.headers)
    val rendered = renderPacketText(packet.body, packet.data, packet.headers)
    // Your application checks view.issues, validates custom semantics, stores or
    // handles the packet, and explicitly decides whether/when to ACK.
}
```

Transport still accepts independent conventions and unknown custom types/headers.
No outbox, automatic polling, commands, receipts, presence response, or networking
behavior is added by importing this module. Rendering a custom type never implies
that an application knows how to act on its structured fields.

## Security and limits

`DecodeLimits()` defaults to 8 MiB transfer-decoded input and 8 MiB final output.
Limits apply also to legacy/binary payloads; GZIP checks cumulative output while
inflating concatenated members, and CRC32/size/framing before accepting the result.
Lower limits where appropriate, or raise them explicitly for controlled inputs:

```kotlin
val limited = decodePacketView(encoded, compressedHeaders,
    limits = DecodeLimits(maxTransferBytes = 256 * 1024, maxDecodedBytes = 1024 * 1024))
```

The limits bound payload buffers, not the caller's existing JSON object graph,
rendered structured-data size or total application memory. Callers should also
limit packet/input sizes and decide where to do CPU work. Decoding is synchronous;
run large decompression/rendering work on an appropriate background dispatcher in
Android. No async/coroutine dependency is required by this library itself.

There is no encryption/decryption. HTTPS transport is not E2EE. Unknown encryption,
compression and envelope versions are rejected rather than guessed. Reserved draft
blob/file-transfer types, new ciphers, zstd/br and additional schemas are not
implemented. Standard-envelope headers do not confer trust or authorize execution.
See [PARITY.md](PARITY.md) for every intentional safety difference and reference
inconsistency (unknown envelope fallback, unknown charset exception, unbounded
Python decompression, permissive redundant Base64 padding, and render precedence).

## Tests and consumer examples

From `apis/kotlin/`:

```sh
./gradlew test
# Python is needed only for the explicitly selected cross-language task:
ARQS_PYTHON=python3 ./gradlew :arqs-conventions-kotlin:pythonInteropTest
# Existing transport protocol regressions use the isolated Python server environment:
ARQS_PYTHON=/path/to/server-venv/bin/python ./gradlew integrationTest
./gradlew build prepareLocalMavenRepository
```

The default tests require no Python, Android SDK, server or live deployment.
`conventions/integration/generate_fixtures.py` reproducibly regenerates 90 shared
input cases. Expected behavior is obtained directly from the authoritative Python
module at test time; the parity suite does not use a separately coded Python clone.
The mocked transport integration constructs headers, submits and receives a packet,
and decodes it without automatic ACK or receipts. No live-server test is needed.

The `examples/conventions-jvm` and `examples/conventions-android` projects support
`-ParqsModules=transport`, `conventions` or `both`; `-ParqsRepository` selects compiled
Maven artifacts instead of source substitution. All modes check independent usage.

```sh
./gradlew -p examples/conventions-jvm -ParqsModules=conventions run
./gradlew -p examples/conventions-jvm -ParqsModules=conventions \
  -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  -ParqsPomOnly=true run dependencies --configuration runtimeClasspath

ANDROID_HOME=/path/to/sdk ./gradlew -p examples/conventions-android \
  -ParqsModules=conventions -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  assembleDebug connectedDebugAndroidTest lintDebug
```

The Android example is an instrumentation-only consumer with no Activity/service/UI.
Its loopback socket test fixture permits cleartext; this is not a production HTTP
policy recommendation. Actual device tests, dependency matrices, artifact paths,
commands and compatibility limitations are recorded in [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md).
