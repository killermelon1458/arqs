# Implementation and validation report

Implemented under `apis/kotlin/`; repository rules updated in `/AGENTS.md`.
All public Python transport operations, models, options and error categories are
mapped in [PARITY.md](PARITY.md). No Kotlin AppKit, application conventions,
automatic ACK/deduplication, persistent retries or other excluded functionality
was added. No in-scope transport operation is intentionally left unimplemented.

## Environment and build

Machine-local checkout and Android SDK paths below are represented by portable
placeholders; replace them with your own locations.

Validation ran on Linux with OpenJDK 21.0.13.1, Gradle 8.14.3, Kotlin 2.2.10,
Python 3.12 in `/tmp/arqs-kotlin-python`, and Android SDK 36.1. Core bytecode target
is Java 8; Android support baseline is API 26. The core builds without an Android
SDK. Gradle wrapper distribution checksum and dependency verification checksums
are recorded; dependency resolution is pinned with `gradle.lockfile`.

From the repository root, the principal validation command is:

```sh
ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python \
GRADLE_USER_HOME=/tmp/arqs-gradle-home \
apis/kotlin/gradlew -p apis/kotlin \
  test integrationTest build publishLibraryPublicationToLocalBuildRepository --no-daemon
```

The local Maven repository task writes only `apis/kotlin/build/repository`.
No remote publication, release, push or commit was performed. The generated
artifact is `build/libs/arqs-kotlin-0.1.0.jar`, with sources, Markdown documentation,
POM and Gradle module metadata available locally.

## Automated coverage

Final core results: **12 mock HTTP tests passed; 2 isolated interoperability tests
passed; 0 failures/skips**. The opt-in live scenario also passed (1 test per run).
The Android smoke scenario passed on each connected emulator. `javap` confirmed
class-file major version 52 (Java 8) for the compiled core artifact.

- Deterministic MockWebServer suite: all public operations, both authentication
  formats, identity persistence/adoption/rotation/deletion, lifecycle race handling,
  all link modes and ACK statuses, JSON/null/omission behavior, Unicode and nested
  values, large counters, HTTP error families and malformed responses.
- Network behavior: per-poll timeout extension and explicit timeout override,
  coroutine cancellation, concurrent send/poll, disconnects and connection reuse,
  client closure, policy rejection, redirects refused, untrusted TLS rejected,
  HTTPS probes never falling back, and no automatic 503 Retry-After: 0 submission.
- Credential safeguards: metadata-only traces, redacted identity/key string
  representations, generic HTTP exception messages, invalid header validation,
  and malformed credential-response parser causes kept out of stack traces.
- Disposable actual server: Python sends/Kotlin receives and ACKs; Kotlin
  sends/Python receives and ACKs; both identity JSON directions; ownership and
  directed routing errors; all link modes; node-scoped inbox; duplicates/conflicts;
  redelivery before ACK and removal after both ACK forms; authenticated health and
  stats; key rotation invalidating the old key; real long-poll wakeup/cancellation.
- Python/Kotlin wire equivalence: 26 operations compared by method, path/query,
  authentication and Accept headers, and JSON semantics. User-Agent, whitespace,
  key ordering and library-level HTTP framing intentionally differ.

The disposable server uses temporary config/database/log/marker paths, a unique
local port, and no Python bytecode writes. Its keep-alive is extended for the
multi-step scenario so idle connection expiration does not obscure protocol
assertions. Server source and protected directories are not modified.

## Authorized live deployment

HTTPS connectivity and unauthenticated `/health` were verified before integration
work against the user-authorized deployment. Explicit opt-in tests used:

```sh
ARQS_LIVE_URL=https://arqs.voidpoint.us \
ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python \
GRADLE_USER_HOME=/tmp/arqs-gradle-home \
apis/kotlin/gradlew -p apis/kotlin liveTest --no-daemon
```

The live interoperability scenario passed twice during development. Each run
created four uniquely named test identities (including the Python peer), used only
their associated endpoints/links/packets, and successfully deleted all four in a
finally block. No test-created live resources remain from those runs. No existing
user resources, administration, load, rate exhaustion or downtime tests were used.
The library has no default deployment URL. Live tests remain separate from default
`test` and `build` tasks.

## Consumers and Android runtime

The ordinary JVM consumer built and printed `Health: ok` using a read-only health
request:

```sh
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew \
  -p apis/kotlin/examples/jvm run --args=https://arqs.voidpoint.us --no-daemon
```

The Android consumer builds through a composite Gradle build with the same core:

```sh
ANDROID_HOME=/absolute/path/to/android-sdk GRADLE_USER_HOME=/tmp/arqs-gradle-home \
apis/kotlin/gradlew -p apis/kotlin/examples/android \
  assembleDebug connectedDebugAndroidTest lintDebug --no-daemon
```

Instrumentation passed on connected Android 16 / API 36 emulators with SDK 36.1
images. It exercises Python-compatible identity JSON, an actual local socket HTTP
exchange initiated from the Android Main dispatcher, UTC timestamp parsing, and
cancellation of a live HTTP poll. It creates no external identities. Android lint
reports zero errors and five warnings about newer dependency/plugin versions;
versions remain intentionally pinned. The example's debug manifest permits its
loopback HTTP fixture; release configuration remains HTTPS-only.

This is actual Android emulator runtime validation, not merely compilation.
API 26 compatibility is supported by Java API selection, minSdk configuration,
consumer compilation/D8 and lint; an API 26 runtime and physical Android hardware
were not available for validation. Java 8 bytecode is produced, but desktop runtime
execution was on Java 21, not a separate Java 8 VM.

## Differences, limitations and reference issues

- Redirect refusal, credential-safe tracing/exception formatting, policy checks on
  registration, and optional observability authentication intentionally improve
  on the Python reference. No protected code was changed. See PARITY.md for every
  deliberate departure, including enums, UUIDs, Long counters and probe ports.
- Python's ordinary urllib requests follow redirects, which is unsuitable for
  forwarding custom API-key headers. Python trace callbacks receive raw payloads,
  including registration/rotation credentials. Its health/stats methods do not
  expose the authentication option needed by restricted server observability.
- No permanent exactly-once guarantee exists. ACK removes server queue/deduplication
  records; applications must manage their own durable acceptance and retry policy.
- With implicit retries disabled, a broken or expired pooled connection can produce
  an explicit connection error. Applications decide how to recover and must keep
  logical packet IDs/payloads stable when retrying uncertain sends.
- The integration Python environment uses the repository server requirements;
  their transitive Python dependencies are not locked by this Kotlin project.
- The Markdown documentation companion is not generated HTML KDoc/Javadoc.
- Existing unrelated working-tree changes were preserved. `AGENTS.md` is ignored
  by the repository's existing `.gitignore`, so its update exists locally but will
  not automatically appear in an ordinary Git add/diff. That policy was preserved.

## Final pre-commit review

The final review checked the original scope, current Python implementation and
server schemas/route handlers. A mechanical inventory confirmed equivalents for
all **22 public ARQSClient methods**, the constructor/configuration surface and
all **13 public Python models** (including all model fields). NodeIdentity helpers,
aliases, errors and intentional differences are documented in PARITY.md. No public
Python transport functionality is missing; no conventions or AppKit work began.

Artifact consumption was verified independently of the source composite build:

1. A separate JVM project under `/tmp/arqs-kotlin-pom-consumer` depended only on
   `implementation("us.voidpoint.arqs:arqs-kotlin:0.1.0")` from the existing local
   Maven-layout repository. Gradle module metadata was deliberately disabled with
   `metadataSources { mavenPom(); artifact(); ignoreGradleMetadataRedirection() }`.
   The POM alone resolved all required transitive dependencies. Compilation and a
   real loopback HTTP/JSON/coroutine/identity round trip passed.
2. The Android example was configured with `-ParqsRepository=.../build/repository`,
   disabling `includeBuild`. Standard module metadata resolved OkHttp 4.12.0,
   Okio 3.6.0, coroutines 1.10.2, serialization 1.9.0 and Kotlin stdlib 2.2.10.
   Consumer assembly/D8 and lint passed using the compiled artifact. The Android
   Main dispatcher remains an explicit application dependency.

Commands (from repository root; no artifact publication was run for this review):

```sh
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew \
  -p /tmp/arqs-kotlin-pom-consumer run dependencies \
  --configuration runtimeClasspath --no-daemon

ANDROID_HOME=/absolute/path/to/android-sdk GRADLE_USER_HOME=/tmp/arqs-gradle-home \
apis/kotlin/gradlew -p apis/kotlin/examples/android \
  -ParqsRepository=/absolute/path/to/arqs/apis/kotlin/build/repository \
  assembleDebug lintDebug dependencies --configuration debugRuntimeClasspath --no-daemon
```

Final review corrections were limited to explicit credential/local-state ignore
rules, explicit wrapper line-ending attributes, the Android example's optional
Maven-repository setting, consumer
documentation, and making the Python peer's process deadline precede blocking pipe
reads. The peer fixture emits only small bounded replies/tracebacks. Its timeout
now actually bounds a stalled process. These do not add transport functionality.

Git exclusions cover generated build/Maven repositories, Gradle/Kotlin caches,
SDK local.properties, environment files, named local identities/credentials,
signing keystores, databases/logs and local test-state directories. Tests keep real
identities/config/database/marker files in temporary directories. Candidate source
files contain synthetic fixture credentials only; no real identity file or local
state is included. The reproducible Gradle wrapper JAR is the sole intentional
binary source-control artifact. AGENTS.md remains ignored.

No new live test identities were created during this review. Protected files and
unrelated existing changes were checked for preservation before the local commit.
The documented Java 8/API 26 runtime-validation limits and five Android dependency
update warnings remain; no new protocol or dependency-consumption blocker was found.
