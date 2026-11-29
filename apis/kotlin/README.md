# ARQS Kotlin transport API

An experimental Kotlin/JVM peer of `../arqs_api.py`, for Android, desktop and command-line
applications. The ARQS HTTP protocol is authoritative. This library handles
transport only: no AppKit, conventions enforcement, automatic ACK, deduplication,
outbox, persistent retries, background services or application interpretation.

## Optional conventions module

The separate [conventions module](conventions/README.md),
`us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0`, provides the Python conventions
helpers for offline header construction, inspection, decoding and rendering.
Transport has no dependency on it. It may be used alone or alongside transport;
custom packet types and entirely independent conventions remain supported.

To build both local Maven layouts without a publication task, use
`./gradlew prepareLocalMavenRepository`. Generated files remain under ignored
`build/repository`; see the conventions guide for independent consumer examples.

## Build and install

Build with JDK 17 or newer (validated with JDK 21); runtime target is Java 8+.
The core has no Android SDK or framework dependency. All direct dependencies are
pinned: Kotlin 2.2.10, coroutines 1.10.2, serialization 1.9.0, OkHttp 4.12.0.
Gradle 8.14.3 is supplied through its checksum-pinned wrapper. Dependency checksums
are in `gradle/verification-metadata.xml`. Version choices intentionally favor
established JVM/Android compatibility over newest releases.

From this directory:

```sh
./gradlew build
./gradlew publishLibraryPublicationToLocalBuildRepository
# Optional installation into your own ~/.m2; does not publish remotely:
./gradlew publishToMavenLocal
```

Artifacts: `build/libs/arqs-kotlin-0.1.1.jar`, sources and Javadoc companion JARs.
The documentation companion JAR contains this guide and [PARITY.md](PARITY.md)
as Markdown; source KDoc is in the sources JAR. It is not generated HTML Javadoc. The library is not a fat JAR:
use Gradle/Maven metadata to obtain transitive dependencies.

Consumer `build.gradle.kts` (replace the absolute repository path):

```kotlin
repositories {
    maven { url = uri("/path/to/arqs/apis/kotlin/build/repository") }
    mavenCentral()
}
dependencies { implementation("us.voidpoint.arqs:arqs-kotlin:0.1.1") }
```

Alternatively use `includeBuild("/path/to/arqs/apis/kotlin")` in consumer settings,
as the included examples do. Maven coordinates work through `mavenLocal()` after
local installation too. Nothing in these commands uploads to a remote registry.

## Identity and linking

All network operations suspend. Call from a coroutine; Android callers may use
Main because HTTP work uses OkHttp's asynchronous executor. Explicit file helpers
are blocking and should run on `Dispatchers.IO`.

```kotlin
import us.voidpoint.arqs.*

val client = ARQSClient("https://your-arqs-server",
    transportPolicy = TransportPolicy.REQUIRE_HTTPS)
val identity = client.register("my-kotlin-app") // adopts credentials by default
val endpoint = client.createEndpoint(endpointName = "notifications", kind = "script")
val code = client.requestLinkCode(endpoint.endpointId, LinkMode.BIDIRECTIONAL)
// On another registered client's own endpoint:
// other.redeemLinkCode(code.code, other.identity!!.defaultEndpointId)
val endpoints = client.listEndpoints()
val links = client.listLinks()
// client.revokeLink(links.first().linkId)
// client.deleteEndpoint(endpoint.endpointId) // only when server rules allow
```

`register(adoptIdentity = false)` returns an identity without changing client state.
`adoptIdentity(identity)` loads an in-memory identity; `setApiKey(key)` accepts a
credential without its node IDs, and clears an inconsistent loaded identity.
`rotateKey()` updates the in-memory key and matching identity. Store the returned
key securely: rotation invalidates the old credential. `rotateKey(false)` leaves
local state alone. `deleteIdentity()` is destructive on the server and clears
local state by default; `deleteIdentity(false)` retains local state explicitly.

Identity JSON uses Python's `node_id`, `api_key`, `default_endpoint_id` string
fields. For secure application-managed storage:

```kotlin
val encoded = identity.toJson() // sensitive: hand to your secure storage
val restored = NodeIdentity.fromJson(encoded)
client.adoptIdentity(restored)
```

Optional plaintext file helpers: `identity.save(File(...))`,
`NodeIdentity.load(File(...))`, `client.saveIdentity(File(...))`, and
`ARQSClient.fromIdentityFile(baseUrl, File(...))`. They do not encrypt data, set
special file permissions, or automatically persist rotated keys. Restrict file
access yourself. Android apps should use app-private storage and platform-backed
key protection as appropriate. No file persistence is mandatory.

## Sending, polling and ACK

```kotlin
import kotlinx.serialization.json.*
import java.util.UUID

val packetId = UUID.randomUUID() // retain this and the same payload for any retry
val result = client.sendPacket(
    fromEndpointId = identity.defaultEndpointId,
    toEndpointId = remoteEndpointId, // UUID obtained from explicit linking
    packetId = packetId,
    body = "Hello 🌍",
    data = buildJsonObject { put("temperature", 21.5); put("ready", true) },
    headers = buildJsonObject { put("custom", "any application type") },
    ttlSeconds = 3600,
)
val deliveries = client.pollInbox(wait = 20, limit = 100)
for (delivery in deliveries) {
    // Durably accept/handle delivery.packet as your application requires.
    client.ackDelivery(delivery.deliveryId)
    // Alternative: client.ackPacket(delivery.packet.packetId)
}
```

`headers`, `data`, and `meta` accept `JsonObject`, containing arbitrary nested JSON
values including arrays and nulls; no application types or convention headers are
required. UUIDs are `java.util.UUID`. Timestamps are UTC `java.time.Instant`;
server timestamps without an offset are treated as UTC. Counts and byte totals use
signed 64-bit `Long`; values outside that range fail decoding instead of wrapping.

Polling is **node-scoped**, including all owned endpoints, and does not consume
anything. ACK is an explicit transport operation allowing queue removal, not an
application success or human-read receipt. Deliveries may recur before ACK or
expiry. A reused packet ID with identical retained content may return `duplicate`;
changed content conflicts. Server duplicate suppression is not permanent (e.g.
the same ID may be accepted again after final ACK). The library never ACKs,
retries or suppresses duplicates automatically. A lost response leaves submission
outcome uncertain; applications must retain the logical packet ID and payload.

All six ACK statuses are supported via `AckStatus`. They do not turn ACK into an
application-level receipt. TTL is omitted when null. A packet must contain a
non-empty body or non-empty data object. Version defaults to 1; server validation
remains authoritative for other version values and limits.

## Cancellation, concurrency and resources

```kotlin
import kotlinx.coroutines.*

coroutineScope {
    val poll = launch { client.pollInbox(wait = 30) }
    // Other sends can proceed while this long poll is active.
    delay(100)
    poll.cancelAndJoin() // cancels the underlying OkHttp Call too
}
client.close() // also cancels active calls and releases owned pool/executor
```

Default polling timeout is `max(timeout, wait + 5)` seconds; override with
`requestTimeout`. Connect timeout stays at the client timeout. Calls reuse an
owned connection pool and dispatcher. Each client has 64 per-host dispatcher
slots: ordinary sends can progress beside polls; saturating all slots can still
queue work. The library creates no persistent worker. Close long-lived clients
when finished; do not close a client after each request if you need connection
reuse. Network failures are not implicitly retried, including 503 Retry-After: 0.

Clients support concurrent network operations. Credentials and identity are read
as atomic immutable snapshots; register/rotate/delete serialize with one another.
If `setApiKey` or `adoptIdentity` changes state while a lifecycle request is in
flight, that response will not overwrite the newer identity. Ordinary in-flight
requests still use their original key and can fail during rotation/deletion.
Applications should coordinate lifecycle changes with their own active work and
secure storage. Last-request observation means last completed request; concurrent
callers should use trace events for per-operation diagnostics. Trace hooks may run
on caller threads; make hooks thread-safe and keep them fast.

## Errors and diagnostics

Catch `CancellationException` separately and rethrow it. It is never converted to
a connection failure. `ARQSHTTPError` includes `statusCode`, parsed `detail`,
`responseJson`, and `responseText`; non-JSON HTTP failures retain raw response text.
`ARQSConnectionError` covers I/O and timeout failures. `ARQSInsecureTransportError`
reports policy rejection. `ARQSProtocolError` reports malformed HTTP framing,
UTF-8, or successful JSON/model responses; their parser causes are omitted to keep payloads out of stack traces.
Local argument errors use `IllegalArgumentException`.

```kotlin
try {
    client.pollInbox(wait = 20)
} catch (cancelled: CancellationException) {
    throw cancelled
} catch (http: ARQSHTTPError) {
    // Inspect http.statusCode; explicitly inspect detail only where safe.
} catch (connection: ARQSConnectionError) {
    // Decide retry behavior in the application.
}
client.setTraceHook { event -> println("${event.method} ${event.path}: ${event.statusCode}") }
```

Tracing is opt-in and metadata-only: no headers, bodies, queries, server error
text or full URLs. Path identifiers are replaced with templates. Registration
and rotation response secrets are never traced. Identity/key `toString()` values
are redacted. Raw identity JSON and explicitly accessed error responses remain
sensitive; do not log them. Hooks cannot fail an operation except that cancellation
is propagated. `lastRequest` contains URLs but base URLs reject embedded userinfo
and discard query/fragment; treat deployment URLs as potentially private.

## Transport security and observability

- `ALLOW_HTTP`: explicitly permits cleartext credentials.
- `PREFER_HTTPS` (default): authenticated HTTP and registration allowed only on
  literal private/link-local/loopback addresses or localhost when
  `allowLocalHttpAuth` is true; public cleartext is blocked.
- `REQUIRE_HTTPS`: credential-bearing operations require HTTPS, including
  registration. Public, unauthenticated health/stats and credential-free probes
  may still use HTTP, matching the authenticated-transport intent of Python.

Policies never silently change the URL. `probeTransport()` probes health without
credentials, reports HTTP/HTTPS attempts and a recommendation; callers must
explicitly select the URL. An HTTPS starting URL never falls back to HTTP.
Reachable means an HTTP response arrived, including 401/403/404; it does not mean
the health endpoint is public or that the server is a usable ARQS deployment.
Redirects are observed but never followed, including same-origin redirects, so
credentials cannot leak across origins. Normal redirect responses are HTTP errors.
TLS certificate and hostname verification remain enabled.

`health()` / `stats()` are unauthenticated by default. Use `health(true)` /
`stats(true)` for server `node_api_key` observability mode; `off` may return 404.
`apiKeyHeader = "Authorization"` formats `Bearer <token>`; default is
`X-ARQS-API-Key`. A preexisting Bearer prefix is normalized for Authorization.

HTTPS is transport encryption, not end-to-end encryption. The server can read
payloads. No end-to-end encryption is included.

## Android compatibility and examples

Primary supported Android target: **API 26+**. Core Java APIs are Java 8 APIs,
notably `java.time`; API 26 provides them without core-library desugaring. Kotlin,
OkHttp and coroutine/serialization versions support this baseline. Lower API
levels are not claimed or tested; they would require desugaring and separate
validation. See [Android Java APIs](https://developer.android.com/studio/write/java8-support)
and the [OkHttp 4.12 source](https://github.com/square/okhttp/tree/parent-4.12.0).
Serialization 1.9.0 uses Kotlin 2.2, as documented in its
[release notes](https://github.com/Kotlin/kotlinx.serialization/releases/tag/v1.9.0).

The Android example uses AGP 8.13.2, JDK 17+, compile SDK 36.1, min SDK 26.
It has no Android dependencies in the core. Add the INTERNET permission and
`kotlinx-coroutines-android` only in your Android consumer when using Main.
Android cleartext policy is separate from ARQS policy: enabling `ALLOW_HTTP`
does not bypass the OS. Prefer HTTPS; if your development host needs HTTP, use
an application network-security configuration scoped to that host. The example's
debug-only manifest permits cleartext for its loopback instrumentation fixture;
its release manifest prohibits it.

From this directory, with an installed SDK and connected emulator/device:

```sh
ANDROID_HOME=/path/to/sdk ./gradlew -p examples/android assembleDebug lintDebug
ANDROID_HOME=/path/to/sdk ./gradlew -p examples/android connectedDebugAndroidTest
./gradlew -p examples/jvm run --args='https://your-arqs-server'
```

The JVM example uses `runBlocking` at the CLI entry point. The Android example
uses a Main coroutine with cancellation on Activity destruction. Neither performs
registration on launch. Cross-language examples live in
`integration/python_peer.py` and `src/test/kotlin/us/voidpoint/arqs/InteropTest.kt`.

## Testing

Default: deterministic MockWebServer tests only (no live deployment, Docker,
server runtime writes, or Android SDK). Test source compilation needs no Python.

```sh
./gradlew test
# From the repository root, create an isolated Python environment:
python3 -m venv /tmp/arqs-kotlin-python
/tmp/arqs-kotlin-python/bin/pip install -r arqs-server/requirements.txt
# Back in apis/kotlin:
ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python ./gradlew integrationTest
```

The integration task launches the repository server in a disposable process with
its config, database, logs and runtime marker in a temporary directory. Python
bytecode writes are disabled; protected paths are read-only. It validates both
message directions, both identity JSON directions, routing and ownership, modes,
ACK/redelivery and Python/Kotlin equivalence for 26 operations. The equivalence
test compares method, path, auth headers and JSON semantics, not byte order or
library-specific User-Agent/Content-Length details.

Live testing is explicitly opt-in; supply an authorized HTTPS deployment:

```sh
ARQS_LIVE_URL=https://your-authorized-server \
ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python ./gradlew liveTest
```

Live tests check health first, create only unique test identities, exercise a
small normal-volume subset, then delete test identities in a finally block.
They do not administer, stop, overload or enumerate existing resources. Cleanup
failures report node/default endpoint IDs without credentials. A lost registration
response can make identity cleanup impossible; inspect the deployment only under
separate authorization if that occurs. Default tests never read ARQS_LIVE_URL.

See [VALIDATION.md](VALIDATION.md) for actual results and remaining limitations.

## Consuming the compiled artifact from another Android project

The generated `build/repository` is a **local Maven-layout repository** containing
POM/module metadata as well as the JAR. Preserve this directory layout when
copying the artifact to another machine. A lone JAR or `flatDir`/`files(...)`
dependency does not carry its transitive dependency metadata.

In the Android project's `settings.gradle.kts`, add the existing local repository
(replace the placeholder with your checkout location):

```kotlin
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
        maven {
            url = uri("/absolute/path/to/arqs/apis/kotlin/build/repository")
            content { includeGroup("us.voidpoint.arqs") }
        }
    }
}
```

In the Android application's `build.gradle.kts`, using Kotlin 2.2.10 or a compatible
newer compiler, set `minSdk = 26` and add:

```kotlin
android {
    defaultConfig { minSdk = 26 }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
}
dependencies {
    implementation("us.voidpoint.arqs:arqs-kotlin:0.1.1")
    // Needed by the application if it uses Dispatchers.Main:
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
}
```

Keep your Kotlin JVM target consistent with the application's Java target (the
example uses 1.8). Add `<uses-permission android:name="android.permission.INTERNET" />`
to the application manifest. HTTPS requires no cleartext exception. API 26+ needs
no core-library desugaring for the library's Java 8 APIs. A serialization compiler
plugin is needed only if the consuming app defines its own `@Serializable` types;
using the ARQS models and `JsonObject` does not require that plugin in the app.

Verify the consumer:

```sh
./gradlew :app:assembleDebug
./gradlew :app:dependencies --configuration debugRuntimeClasspath
```

The graph should contain ARQS, Kotlin stdlib, coroutines core, serialization JSON
and core, OkHttp and Okio; the Android dispatcher is an explicit app dependency.
The library's Maven POM and Gradle module metadata supply the core transitive
dependencies, so they should not be manually copied or declared as loose JARs.

The included Android example can exercise this exact compiled-artifact route,
without `includeBuild` substitution:

```sh
ANDROID_HOME=/path/to/sdk ./gradlew -p examples/android \
  -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  assembleDebug lintDebug dependencies --configuration debugRuntimeClasspath
```

If working directly from a source checkout without a generated Maven repository,
use `includeBuild("/absolute/path/to/arqs/apis/kotlin")` in consumer settings and
the same `implementation` coordinate. Gradle then builds the library and resolves
its dependencies directly; no publication or manually distributed JAR is needed.

## HTTP hardening in transport 0.1.1

Every successful or unsuccessful response has a finite **64 MiB (67,108,864 byte)**
default budget. Set `client.maxResponseBytes` before use, or supply the additive
poll overload without modifying the default:

```kotlin
val client = ARQSClient("https://relay.example").apply {
    maxResponseBytes = 4L * 1024 * 1024
    // Additional encoded-input budget, before transparent HTTP gzip expansion.
    maxWireResponseBytes = 4L * 1024 * 1024
}
// Adopt an identity first, using the existing helpers.
try {
    val deliveries = client.pollInbox(limit = 10, maxResponseBytes = 2L * 1024 * 1024)
    // Application chooses when to ACK; polling and decoding never do so.
} catch (cancelled: CancellationException) {
    throw cancelled
} catch (large: ARQSResponseTooLargeError) {
    println("HTTP ${large.statusCode}: budget ${large.limit}, observed ${large.observedLength}")
    // Application may reduce limit/batch or select an appropriate trusted cap.
}
```

Both properties validate `1..Int.MAX_VALUE-8`; zero/unlimited is rejected. Policies
are snapshotted per call. `maxResponseBytes` counts bytes delivered to JSON after
transparent HTTP gzip; `maxWireResponseBytes` separately bounds encoded body input,
including long compressed headers before any output. A per-poll override changes
only the parser budget; increase the wire budget separately if necessary. No
maximum-sized buffer is preallocated. Reads request at most 8192 bytes and the
remaining budget plus one detection byte; Okio/decompression may additionally
buffer bounded internal segments. Reliable Content-Length permits early rejection;
unknown/chunked and expanded responses are independently counted. Invalid lengths,
truncated framing and invalid UTF-8 fail rather than parsing a truncated prefix.
Discovery inspects headers/status without collecting response bodies.

`ARQSResponseTooLargeError : ARQSError` exposes `limit`, optional `declaredLength`,
optional `observedLength` (a lower bound), optional `statusCode`, and `phase`
(`"wire"` or `"decoded"`). It retains no body or parser cause. Rejection cancels and
closes the response; it never retries, ACKs, deletes or adjusts batching. No
unchecked ordinary reader/decoder/cleanup exception may escape the HTTP callback
and strand the coroutine. Cancellation still cancels the call and remains
cancellation. Existing timeouts and concurrent send/poll semantics are preserved.

Polling is non-consuming. Reduce the batch and poll again, or choose a larger
trusted budget if a single packet is too large. TTL still runs. Send, registration
and rotation may commit before a failed response: recovery is application-owned;
never blindly repeat registration/rotation, and preserve packet ID and payload for
a caller-chosen send retry. No recovery framework is included.

The byte cap is not a heap guarantee. Strings, JSON models, copies, retained errors,
and concurrent calls can multiply memory use. Mobile clients should choose smaller
budgets and batches and bound their own concurrent calls. The server's packet cap
excludes wrapper metadata: a packet-sized HTTP cap rejects even a legitimate
single maximum-sized packet. The default supports the current maximum default
batch (roughly 50 MiB), not every configurable server. CPU/parser depth, total
heap, and persistent retry policy remain outside this byte-limit mechanism.

Redirects remain refused, including same-origin redirects. `ARQSHTTPError.redirectUrl`
provides an optional destination without userinfo/query/fragment; never use it to
forward credentials automatically. Registration obeys `REQUIRE_HTTPS` even without
an input key. Traces remain metadata-only, including limit-failure status; no
payload diagnostic opt-in is added to Kotlin. Explicitly accessed error data is
still sensitive. Strict UTF-8 can reject malformed responses accepted through
replacement characters by 0.1.0.

Original constructor, factory, and polling JVM descriptors and default-call bridges
are retained. New validated properties and an additive polling overload avoid a
binary-breaking constructor change. A consumer compiled against 0.1.0 was executed
unchanged with 0.1.1. Conventions remains independently versioned at 0.1.0 and has
no new transport dependency. See the hardening implementation report under
`../../tests/http_client_hardening/` for exact validation and compatibility limits.
