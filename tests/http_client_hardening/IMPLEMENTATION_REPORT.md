# ARQS HTTP client hardening implementation

Implemented in the working tree at baseline `6b10e4355fa5eedca667f8e36e1fd07839a1a5f3`. The Python single-file API and its three standalone copies identify as 1.1.0, replacing the old 1.0 user-agent marker. Kotlin transport is `us.voidpoint.arqs:arqs-kotlin:0.1.1`. Kotlin conventions remains `us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0`. The server and packet protocol were preserved. The changes are prepared for review and remain uncommitted.

| Finding | Resolution |
| --- | --- |
| Unbounded Kotlin and Python success/error reads | Both enforce a configurable 64 MiB default. Python reads up to 8192 bytes at a time. Kotlin uses segmented reads and separately caps encoded input before transparent gzip. Both use remaining allowance plus one byte for detection and reject reliable oversize declarations before accumulating a body. |
| Python redirect credential forwarding | Private no-redirect urllib opener. Both credential formats are protected including same-origin, changed-origin and HTTPS-to-HTTP responses. Both expose optional refused redirect metadata. Python reports only a sanitized origin and omits malformed locations. |
| Kotlin callback exception | Ordinary read, framing, decode and cleanup exceptions map to coroutine completion. Cancellation propagates to the call. Network callbacks perform response closure before completion. |
| Python registration policy | HTTP registration obeys the credential transport policy, including the existing explicit local HTTP allowances. Public health and discovery stay credential-free. |
| Python tracing and exceptions | Metadata by default. Optional packet/inbox diagnostics sanitize recognized secret fields and the active key. Registration, rotation, link-code and error payloads stay out of traces. HTTP exception messages contain only status. |
| Python HTTP-error read timeout and stream closure | Success and error bodies use the same bounded, context-managed read path and timeout mapping. Discovery also closes HTTP-error streams. |
| Kotlin malformed UTF-8 | Strict decoding produces a protocol error rather than replacement text. |
| Python unverified HTTPS recommendation | Only recommend a responding normalized HTTPS candidate. Neither client automatically follows discovery redirects. |

## Public interfaces and compatibility

- Python `ARQSClient(..., max_response_bytes=DEFAULT_MAX_RESPONSE_BYTES, trace_payloads=False)`, validated `client.max_response_bytes`, and `poll_inbox(..., max_response_bytes=None)`. The identity file factory accepts the equivalent keyword settings. Limits are positive integers up to `sys.maxsize-1`. Python has standard-library-only runtime dependencies and does not transparently decompress HTTP gzip.
- Kotlin `client.maxResponseBytes: Long`, `client.maxWireResponseBytes: Long`, and `suspend fun pollInbox(wait: Int = 0, limit: Int = 100, requestTimeout: Double? = null, maxResponseBytes: Long): List<Delivery>`. Client limits are volatile and snapshotted for requests. Values run from 1 to `Int.MAX_VALUE-8`. The original overload remains callable. The wire budget independently caps compressed input and does not change with the per-poll override.
- `ARQSResponseTooLargeError : ARQSError` in both clients carries the limit, declared length or observed lower bound when available, and HTTP status. Kotlin also reports wire or decoded phase. The exception has no response-body field. No partial body is parsed, ACKed, deleted or retried.
- Python malformed successful JSON still raises `JSONDecodeError` without attaching the untrusted document or its parse position. Both use `ARQSProtocolError` for invalid UTF-8 and invalid declared framing. HTTP errors below the cap retain explicit response fields. Their default string does not include server detail. Python event keys for raw bodies remain available but default to null. The GUI's metadata tracing continues to work and its packet-body display requires explicit payload opt-in. No application code changed.
- Configure the actual endpoint URL for deployments that previously relied on redirects. Kotlin keeps existing JVM descriptors and generated default bridges for the constructor, factory, and polling. A 0.1.0-compiled consumer exercised these entry points with the patched JAR. Kotlin models, dependency versions, Java 8 bytecode and minSdk 26 target are unchanged.

Polling remains non-consuming. Reduce the inbox batch or raise a trusted budget if a single packet is too large. TTL still applies. Failed writes may already have committed. A caller-chosen send retry must preserve packet ID and payload. Registration and rotation require application-controlled recovery. Python keeps socket idle timeouts and Kotlin retains HTTP call deadlines, underlying cancellation, and concurrent send/poll behavior.

## Validation

Baseline failure logs and hashes are retained under ignored `evidence/before/` and described in [BASELINE_FAILURES.json](BASELINE_FAILURES.json).

| Check | Result |
| --- | --- |
| Original desired assertions | Before: 6 Python and 3 Kotlin failures. After: all 9 passed. |
| Python deterministic hardening, conventions and AppKit | 31 passed, including 14 hardening tests and 180 redirect combinations with verified local TLS. |
| Python existing localhost protocol suite | 46 passed, 10 skipped under default suite gates. |
| Kotlin core unit tests | 18 passed, including 6 new tests for limits, gzip input and expansion, callback completion, cancellation and recovery. |
| Retained Kotlin observation tests | 8 passed, including authenticated redirect refusal and concurrent send/poll. |
| Kotlin isolated-server integration | 2 passed, including Python/Kotlin interop. |
| Kotlin conventions | 11 unit tests and 3 Python interoperability tests passed. |
| Full default maximum inbox | Both clients received all 200 maximum-sized packets in a measured 52,523,216-byte response. Kotlin rejected a smaller per-poll budget, then successfully polled a smaller batch. No automatic ACK occurred. An explicit ACK reduced the queue to 199. |
| Android local Maven consumer | Debug assembly, lint, R8 release build and 2 debug instrumentation tests passed on API 36. |
| JVM local Maven POM consumer | Transport-only, conventions-only, and combined configurations compiled and ran. |
| Kotlin binary consumer | Compiled against the preserved 0.1.0 JAR and ran against 0.1.1. |

Tests used temporary resources and loopback-only servers. No live deployment was contacted. The Docker downtime and protected-state-writing admin suites were outside the selected validation scope. API 26 was the Android build minimum and covered by lint. Runtime testing required an available emulator and was performed on API 36. The shrunk release APK was built and was not installed for a runtime test.

Run the fixture and Python commands from [README.md](README.md). The main build and isolated integration command from the root is:

```bash
GRADLE_USER_HOME=/tmp/arqs-gradle-home ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python \
  apis/kotlin/gradlew -p apis/kotlin test integrationTest \
  :arqs-conventions-kotlin:pythonInteropTest prepareLocalMavenRepository --no-daemon
```

## Build and consume

The JAR is under `apis/kotlin/build/libs/`. The complete Maven layout is under
`apis/kotlin/build/repository/`. Build it locally without publishing:

```bash
apis/kotlin/gradlew -p apis/kotlin prepareLocalMavenRepository
```

In the consumer's `settings.gradle.kts`, add the resulting repository path to the dependency repositories:

```kotlin
dependencyResolutionManagement {
    repositories {
        maven {
            url = uri("/absolute/path/to/arqs/apis/kotlin/build/repository")
            content { includeGroup("us.voidpoint.arqs") }
        }
        google()
        mavenCentral()
    }
}
```

In the application module:

```kotlin
dependencies {
    implementation("us.voidpoint.arqs:arqs-kotlin:0.1.1")
    // Optional. Transport does not depend on conventions.
    implementation("us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0")
}
```

The POM and Gradle module metadata resolve Kotlin stdlib, coroutines, serialization,
and OkHttp/Okio transitively. Android requires normal Internet permission and
application cleartext policy for intentional HTTP. See the [Kotlin guide](../../apis/kotlin/README.md).

```bash
repo="$PWD/apis/kotlin/build/repository"
for mode in transport both conventions; do
    apis/kotlin/gradlew -p apis/kotlin/examples/conventions-jvm \
      "-ParqsRepository=$repo" -ParqsPomOnly "-ParqsModules=$mode" run
done
ANDROID_HOME=/path/to/sdk ANDROID_SERIAL=emulator-5554 \
  apis/kotlin/gradlew -p apis/kotlin/examples/android "-ParqsRepository=$repo" \
  assembleDebug assembleRelease lintDebug connectedDebugAndroidTest
apis/kotlin/gradlew -p tests/http_client_hardening/binary-consumer \
  -PbaselineJar=/path/to/arqs-kotlin-0.1.0.jar \
  "-PpatchedJar=$PWD/apis/kotlin/build/libs/arqs-kotlin-0.1.1.jar" runPatched
```

SHA-256 checksums for the 0.1.1 Maven directory:

```
apis/kotlin/build/repository/us/voidpoint/arqs/arqs-kotlin/0.1.1
f0b8bef81ee92971ae45a873d6f1071e237a346dd56f8a0ad3069f7a06983569  arqs-kotlin-0.1.1-javadoc.jar
6fd33e8f376677fb18d57b3eeff93444531733e7b521f909473782c362347995  arqs-kotlin-0.1.1-sources.jar
ecdc8244542e8f57d36e408fe38718f7632a8173b0e08041614dc8fb1a5928a0  arqs-kotlin-0.1.1.jar
5d4419a25fc3c50cef26b13bc505377059a7194aa4a753a08606889fc952754a  arqs-kotlin-0.1.1.module
f95d2b7f137e680338e3b9fd1a0cf1bcb2a15a309d67114cd9816811e04df6f0  arqs-kotlin-0.1.1.pom
```

A forced rebuild reproduced the main JAR checksum. Maven metadata and archives are generated from pinned dependencies and deterministic archive settings.

## Files

- Canonical Python and synchronized copies: `apis/arqs_api.py`, `clients/notifiers/arqs_notify_lite/arqs_api.py`, `tests/arqs_full_pytest_suite_localhost/arqs_api.py`, `tests/arqs_downtime_pytest_suite/arqs_api.py`.
- Kotlin production/build: `apis/kotlin/src/main/kotlin/us/voidpoint/arqs/ARQSClient.kt`, `apis/kotlin/src/main/kotlin/us/voidpoint/arqs/Errors.kt`, `apis/kotlin/build.gradle.kts`.
- Kotlin consumer builds: `apis/kotlin/examples/android/build.gradle.kts`, `apis/kotlin/examples/jvm/build.gradle.kts`, `apis/kotlin/examples/conventions-jvm/build.gradle.kts`, `apis/kotlin/examples/conventions-android/build.gradle.kts`.
- Kotlin tests: `apis/kotlin/src/test/kotlin/us/voidpoint/arqs/HardeningTest.kt`, `apis/kotlin/examples/android/src/androidTest/kotlin/us/voidpoint/arqs/example/TransportSmokeTest.kt`.
- Docs: `README.md`, `apis/API.md`, `apis/kotlin/README.md`, `apis/kotlin/PARITY.md`.
- Hardening fixture changes under `tests/http_client_hardening/`: `README.md`, `BASELINE_FAILURES.json`, `IMPLEMENTATION_REPORT.md`, `python_repro.py`, `test_hardened_python.py`, `server_budget_repro.py`, `kotlin/build.gradle.kts`, `kotlin/src/test/kotlin/us/voidpoint/arqs/audit/HttpHardeningInvestigation.kt`, `kotlin/src/test/kotlin/us/voidpoint/arqs/audit/MaximumInbox.kt`, and the binary fixture's `binary-consumer/build.gradle.kts`, `binary-consumer/settings.gradle.kts`, `binary-consumer/src/main/kotlin/Main.kt`. The previous investigation report and baseline fixture configuration remain with those files.

## Remaining limits

The cap protects per-response byte collection. Concurrent operations, parsed JSON,
temporary copies and retained exceptions can still require more heap. Python idle
timeouts can allow a long dribble response and neither client caps JSON CPU cost.
Applications should select smaller budgets, batches and concurrency on mobile
devices. Python's explicit packet tracing cannot infer arbitrary application
secrets embedded in free text. Treat explicit diagnostics as sensitive. Configure
limits for the server actually used, especially when it raises its packet or inbox
limits. Legacy Python files outside this checkout need a manual refresh.

Hash checks found no changes to the protected server, handoff, conventions source,
or unrelated work apart from the explicitly synchronized notifier API copy.
`AGENTS.md`, local work-state, logs, caches, and artifacts remain Git-ignored.
No Git or external publication actions were taken.


## Acceptance corrections

The [updated acceptance matrix](ACCEPTANCE_REVIEW.md) records root causes, source
references, compatibility changes and each validation run. Python now validates
chunk sizes and separators before its segmented body reads, avoids urllib's
redirect location parsing, and allowlists diagnostic header metadata. Packet
trace opt-in matches both the stored key and normalized bearer token. The fixed
canonical Python 1.1.0 file was copied to the same three standalone paths.

The targeted suite had nine pre-correction failures and one passing control.
All ten pass after correction, along with all nine original security assertions.
The full 200-delivery inbox and isolated Python/Kotlin interoperability tests
were rerun. The Kotlin transport, conventions and published-form local artifacts
were preserved. The main Kotlin JAR retains its recorded checksum, and prior
Android API 36, R8, JVM consumption and binary compatibility results still apply.
The correction adds `test_acceptance_corrections.py` and updates Python API and
acceptance documentation. See the acceptance review for fresh test counts.
