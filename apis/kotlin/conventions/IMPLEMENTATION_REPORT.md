# Kotlin conventions v0.1.0 implementation report

Status: v0.1.0 implementation approved for publication of source to the ARQS
repository. Both libraries remain experimental and independently versioned.
Compiled artifacts remain local build outputs; no Maven Central publication,
repository-wide tag or GitHub Release accompanies this implementation. No Kotlin
AppKit or other additional feature development was started.

## Result and architecture

The separately consumable JVM module is under `apis/kotlin/conventions/`, with
Gradle project path `:arqs-conventions-kotlin`, package
`us.voidpoint.arqs.conventions`, and Maven coordinate
`us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0`.

The existing transport coordinate/version remains
`us.voidpoint.arqs:arqs-kotlin:0.1.0`. Neither production module depends on the other.
Conventions has only Kotlin stdlib and kotlinx.serialization JSON/core at runtime;
its integration tests alone depend on transport. It operates without a connection,
server, Android framework, HTTP client, coroutine runtime or persistent state.

Applications may use raw transport, these optional conventions, their own standard-
envelope types, independent conventions or combinations. Semantic types are open
strings. Payload-format interoperability does not imply shared application semantics.

## Python parity and direct interoperability

All **42 explicit Python exports** have equivalents or documented justified input /
safety differences: **23 constants/collections, 18 functions and 1 model**.
[PARITY.md](PARITY.md) lists every exported name, signature/default notes, field
mappings, normalization/precedence rules and differences. Reaction helpers are
included because they are already public Python functionality.

The cross-language suite invokes the authoritative `apis/arqs_conventions.py`
directly, with bytecode writes disabled. It does not use a copied implementation.
The **90 shared input fixtures** cover Python-generated headers interpreted in
Kotlin, Kotlin-generated headers interpreted in Python, UTF-8, strict Base64,
binary data, GZIP and concatenated/optional-header members, malformed payloads,
charsets, receipts, correlation/causation, UUID forms, custom types, arbitrary nested
JSON, extension headers, metadata and stable reaction keys. Constants and the full
public inventory are checked against Python's actual `__all__`.

Headers/metadata and structured rendering are compared as JSON values. Decoded
bytes and text are compared directly. Native exception prose is compared by common
diagnostic prefix; Kotlin adds stable error codes. Explicit differences have
fixtures or focused safety tests, rather than being silently accepted mismatches.
Fixture generation is optional; tests consume the checked-in input resource and
query expected behavior from Python at runtime.

## Validation results

| Check | Result |
|---|---|
| Conventions unit tests | 10 passed |
| Mock HTTP transport/conventions integration | 1 passed |
| Python interoperability/export tests | 3 passed, exercising 90 shared cases |
| Existing Kotlin transport mock suite | 12 passed |
| Existing Kotlin isolated-server protocol suite | 2 passed |
| Existing Python conventions suite | 11 passed |
| JVM Maven/POM consumption | transport alone, conventions alone, both passed |
| JVM composite source consumption | transport alone, conventions alone, both passed |
| Android compiled-artifact build and lint | all three modes passed; no lint errors |
| Android emulator instrumentation | all three modes passed on Android 16 / API 36 |

No failing or skipped test remains in the selected suites. Live-server tests were
not needed or run. The mock integration constructs standard headers with custom
semantics, submits them through ARQSClient, polls a delivery and decodes it. It
asserts no implicit ACK/receipt/presence networking and also sends independent
headers through the unchanged transport API.

The ordinary JVM and Android consumer modes deliberately assert absence of the
other library from the runtime classpath when used alone. The standalone JVM
conventions consumer additionally asserts absence of OkHttp. POM-only tests disable
Gradle module metadata so required dependencies cannot be supplied by composite
source substitution. Android tests use the generated Maven layout, with source
substitution disabled, and exercise real loopback HTTP on Main when transport is
present. Conventions-only runtime checks include UTF-8/GZIP, strict UTF-16 handling,
limits, receipt construction and reaction hashing. No real identities are involved.

## Build and test commands

From `apis/kotlin/`, using JDK 17+ (validation used JDK 21.0.13.1):

```sh
./gradlew test
ARQS_PYTHON=python3 ./gradlew :arqs-conventions-kotlin:pythonInteropTest
ARQS_PYTHON=/path/to/isolated-server-venv/bin/python ./gradlew integrationTest
./gradlew build prepareLocalMavenRepository
```

The existing isolated-server environment needs the protected server's requirements
installed externally, e.g. in `/tmp/arqs-kotlin-python`. Python validation used
Python 3.12. Default tests and the build need no Python, Android SDK or ARQS server.
`integrationTest` starts a disposable server with temporary state outside protected
paths. The Python conventions tests themselves use only the standard library.

From the repository root, the existing Python regression command was:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_arqs_conventions.py
```

JVM consumers, from `apis/kotlin/` (repeat for transport, conventions and both):

```sh
./gradlew -p examples/conventions-jvm -ParqsModules=conventions run
./gradlew -p examples/conventions-jvm -ParqsModules=conventions \
  -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  -ParqsPomOnly=true run dependencies --configuration runtimeClasspath
```

Android consumers use AGP 8.13.2, Kotlin 2.2.10, compile SDK 36.1, min SDK 26.
With an installed SDK and a connected emulator, from `apis/kotlin/`:

```sh
ANDROID_HOME=/path/to/sdk ./gradlew -p examples/conventions-android \
  -ParqsModules=conventions \
  -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  assembleDebug connectedDebugAndroidTest lintDebug
```

Repeat with `-ParqsModules=transport` and `both`. Validation selected emulator-5558
with `ANDROID_SERIAL` and `-Pandroid.injected.device.serial`; these are optional
local device selectors, not required configuration. `--refresh-dependencies` was
used when rechecking rebuilt local v0.1.0 artifacts. Consumer examples include no
Activity/service/UI; their cleartext permission is solely for loopback fixtures.

## Artifacts and dependency metadata

Built, reusable outputs (relative to `apis/kotlin/`):

- `conventions/build/libs/arqs-conventions-kotlin-0.1.0.jar`
- `conventions/build/libs/arqs-conventions-kotlin-0.1.0-sources.jar`
- `build/repository/us/voidpoint/arqs/arqs-conventions-kotlin/0.1.0/`
  containing the JAR, sources, Maven POM and Gradle module metadata
- `build/libs/arqs-kotlin-0.1.0.jar` and its existing metadata in the same local repository

`prepareLocalMavenRepository` uses ordinary build/generation/sync tasks, not a
publication task. Sync removes stale generated checksum sidecars from an older
local layout. No upload occurs. Keep metadata with the JAR; neither library is a
fat JAR. Both standard POM resolution and Gradle metadata resolution were verified.
[README.md](README.md) gives exact dependency and source-checkout instructions.

The transport binary remains byte-for-byte identical to the approved v0.1.0 JAR:
SHA-256 `b8b130b7d3fc780118f16da6ffb6f78df21f860dd39afdf0dd0373788bbb84fd`.
Its production source/public interface and version were not changed. Shared Gradle
configuration adds the independent module and local-layout build tasks only;
locks/checksum metadata were refreshed for reproducibility.

## Intentional differences and discovered reference inconsistencies

- Explicit unknown envelopes and unsupported encryption in legacy packets fail
  closed. Python currently returns legacy plaintext for those paths.
- Decode errors precede structured/reaction rendering. Python currently renders
  nonempty data ahead of errors, potentially obscuring a failed interpretation.
- Input/output limits default to 8 MiB each, including streaming/cumulative GZIP
  output checks. Python's GZIP decompression is unbounded.
- Strict Base64 additionally rejects redundant padding after aligned complete
  blocks, which Python validate=True can still accept. Both reject malformed
  alphabet/whitespace and accept noncanonical pad bits as tested.
- GZIP framing/CRC/size/trailing data are checked. Optional header CRC and reserved
  flags are also checked; the Python implementation accepts some invalid values.
- Unknown charsets return a structured error instead of Python's uncaught
  LookupError. Text decoding never uses replacement characters.
- Generic UTF-16/32 without a BOM is rejected unless the charset names endianness
  explicitly. Python bytes.decode uses native byte order for that ambiguous form;
  the same packet can therefore have machine-dependent interpretation in Python.
- Unknown transfer encoding with null body is rejected rather than bypassing the
  check as Python does. Error text omits native exception/payload details.
- Kotlin uses typed strings/JsonObject/List and ByteArray rather than Python's
  dynamic mappings/tuples/bytes. UUID object inputs use toString() or the documented
  receipt/reaction overloads. Exotic non-string known-header coercions can differ
  in numeric lexical/repr details; extension JSON values are preserved unchanged.

The draft convention document also mentions unfinished ciphers, blob/file transfer,
additional ping spelling, zstd/br and other future schemas. These were not inferred
as implemented features. Existing receipt/presence helpers only construct/classify;
no automatic response or transmission, application execution or ACK was added.
Protected Python files and their behavior were not modified to resolve discrepancies.

## Compatibility and remaining limits

Both modules emit Java 8 class files (major version 52). Execution was validated
on Java 21 and Android 16 / API 36 emulators. API 26 compatibility is supported by
minSdk configuration, API selection, consumer assembly/D8 and lint; an API 26 device,
a physical Android device and a separate Java 8 VM were not exercised. Android
consumer checks used debug builds; release shrinking/R8 was not exercised. Charset
availability outside tested common aliases follows the runtime, not Python's full
codec registry. There is no E2EE, trust validation or schema understanding.

Decoding/rendering is synchronous CPU work. Android callers should move large work
off Main as appropriate. Payload limits bound input/output buffers, not the caller's
already-built JSON graph, JSON rendering size or total process memory. Returned
ByteArray values are read-only by contract. Input/output limits are configurable
and deliberately finite. Reserved features remain unsupported.

Android lint warnings are limited to pinned dependency/plugin update suggestions
and the instrumentation-only application's missing icon; none are API compatibility
errors. No functional or dependency-consumption blocker remains.

## Files created and modified

Created under `apis/kotlin/conventions/`:

- `build.gradle.kts`, `gradle.lockfile`, `README.md`, `PARITY.md`, `IMPLEMENTATION_REPORT.md`
- `src/main/kotlin/us/voidpoint/arqs/conventions/Constants.kt`, `Headers.kt`,
  `Reactions.kt`, `Decoding.kt`, `Gzip.kt`
- `src/test/kotlin/us/voidpoint/arqs/conventions/ConventionsTest.kt`,
  `PythonInteropTest.kt`, `TransportIntegrationTest.kt`
- `src/test/resources/fixtures.json`
- `integration/generate_fixtures.py`, `integration/python_conventions_peer.py`

Created consumers:

- `apis/kotlin/examples/conventions-jvm/`: Gradle settings/build and three mode-specific `Main.kt` examples
- `apis/kotlin/examples/conventions-android/`: Gradle settings/build/properties,
  instrumentation-only manifest and three mode-specific smoke test classes

Modified:

- root `README.md`: optional conventions library overview and scope
- `apis/kotlin/README.md`: optional module and local-layout build guidance
- `apis/kotlin/settings.gradle.kts`, `build.gradle.kts`: module inclusion and local artifact sync tasks
- `apis/kotlin/gradle.lockfile`, `gradle/verification-metadata.xml`: locked dependency/tooling resolution metadata

Build outputs, Maven layouts, caches and test state remain Git-ignored. Hash-based
preservation checks cover protected Python/server files, existing Kotlin transport
sources, unrelated pre-existing changes and ignored AGENTS.md. The final publication
review checks these invariants and scopes the source commit to this implementation,
its tests, documentation and necessary shared build configuration only.

## Final interoperability review

Standard Python-produced v1 UTF-8, Base64 and GZIP packets, binary payloads,
standard receipt/presence headers, reaction keys, custom semantic type strings and
nested JSON extension headers interoperate in both directions as verified by the
shared fixtures. Python UTF-16/UTF-32 encoding with BOMs and explicitly named endian
charsets are also covered. Header wire values, UUID normalization and application
JSON values remain unchanged. The security differences reject unsupported, malformed
or ambiguous representations rather than changing these supported wire formats.

This is not a claim that every Python codec or arbitrarily large payload is
supported: the documented runtime charset availability, configurable byte limits,
BOM-less generic UTF-16/32 rejection and stricter invalid padding/GZIP checks still
apply. For portable packets, use the default UTF-8 or an explicitly supported
charset; choose suitable limits for controlled larger payloads. Conventions impose
no type registry and no transport dependency. Independent Maven coordinates and
versions remain 0.1.0; the transport source, API and compiled JAR are unchanged.
