# ARQS HTTP client hardening: independent verification

Investigation date: 2026-11-29. Repository examined: `6b10e4355fa5eedca667f8e36e1fd07839a1a5f3`, identical to the handoff's reference commit. The handoff was read in full as external evidence, then checked against code and local experiments. Its SHA-256 was `53bacc5afc427bb9248c881ea04b94fe4d264705711b8f89f14b4488c64c5f53`.

This work changes no implementation. Reproductions and this report are confined to `tests/http_client_hardening/`. No public deployment, real credentials, existing identities, or Pumping Tracker were used. No fixes, version changes, commits, pushes, tags, or publication were performed.

## Verdicts

| Reported finding | Verdict | Independently observed behavior |
| --- | --- | --- |
| Kotlin unbounded HTTP response allocation | **Confirmed** | Complete successful and unsuccessful bodies are buffered before parsing, including unknown-length, chunked, and transparently decompressed bodies. No public response-byte limit. |
| Python unbounded HTTP response allocation | **Confirmed** | Unbounded `read()` on both success and HTTP error paths, followed by decoding/parsing and optional tracing; no supported client-local preallocation limit. Python does not automatically decompress HTTP gzip in this implementation. |
| Python redirects and credential forwarding | **Confirmed, with method/status qualifications** | Both credential formats follow GET redirects and POST 301/302/303 across origins and from HTTPS to HTTP. POST 307/308 and tested DELETE redirects are refused by this Python runtime. Discovery does not forward credentials or follow redirects. Kotlin refuses redirects. |

The report's central recommendations—bounded response processing and refusing implicit authenticated redirects—are warranted. A packet-sized response limit is insufficient, and timeout changes, publication gates, or application-specific payload assumptions should not be bundled into these fixes without separate consideration.

## Relevant source

Line references describe the examined commit; files are unchanged.

- `apis/kotlin/src/main/kotlin/us/voidpoint/arqs/ARQSClient.kt`: constructor 24–32; private OkHttp client, redirect refusal and retry/timeout settings 53–68; long-poll timeout 137–141; discovery 179–185; transport policy including registration 195; parsing 213–218; callback/body buffering 221–240, especially `body.string()` at 234 and IOException-only handling at 236–237.
- `apis/kotlin/src/main/kotlin/us/voidpoint/arqs/Errors.kt`: HTTP error body retention and safe default message, 4–13. Trace events contain diagnostic metadata rather than raw response bodies.
- `apis/arqs_api.py`: error retention/message 44–68; no-redirect discovery handler 227–229; client configuration 238–262; registration 305–317; rotation 319–330; discovery recommendation 521–523; credential attachment 568–577; request tracing 580–590; ordinary `urlopen` 593; complete success read 596; response tracing/parsing 606–610; error read 614, parsing 619, tracing 635–636, error construction 638; connection/timeout mapping 639–658; credential-free discovery 668–710; initial authenticated URL policy 730–739.
- `arqs-server/app/services.py`: serialized packet payload budget 33–40. `arqs-server/app/config.py`: default packet payload cap 34 and inbox batch cap 40. `arqs-server/app/main.py`: submission validation 689–693; node-scoped, non-consuming inbox 808–835; explicit ACK/removal 837–870. These files were read only.

## Methodology and results

Tests use loopback HTTP servers, trusted temporary HTTPS certificates, synthetic credentials, MockWebServer, and modest generated bodies. Python instrumentation records `HTTPResponse.read` arguments and returned lengths without changing redirect or read behavior. Kotlin tests observe parsed sizes, retained errors, cancellation, dispatcher exceptions, and server requests. The proposed-limit regression adapters are provisional hooks for later fixes, not an implemented API. Their 16 KiB test threshold is a sentinel, not the proposed production default.

### Allocation and error retention

Both libraries accepted success JSON of 262,187 bytes containing a 262,144-character status and retained error JSON of 262,157 bytes. Tests cover Content-Length, chunked framing, and connection-close/unknown length. Python reads had `amt=None`; observed traced allocation peaks were roughly 532–539 KiB for success and 797–799 KiB for errors. These figures are descriptive measurements, not portable memory guarantees.

Kotlin automatically expanded a 331-byte HTTP gzip body into the 262,187-byte success JSON; a 306-byte compressed error expanded into 262,157 bytes. Thus Content-Length checking alone would not fix the problem. Python normally requests identity encoding and does not transparently expand HTTP gzip: an unsolicited compressed response was read as compressed bytes and failed UTF-8 decoding. It still has the confirmed unbounded-read problem for ordinary bodies.

Python HTTP errors retain response text, parsed JSON, detail/message, and exception context. Malformed JSON also retained the 65,537-character source in `JSONDecodeError.doc`. Kotlin retains error text and parsed JSON. Tracing or exception retention can prolong allocation after a request finishes. Four concurrent Kotlin responses retained 524,288 status characters in total; no aggregate response budget exists. This modest experiment demonstrates concurrent retention, not resource exhaustion.

Neither public API offers a supported client-specific response-size guard before buffering. Python applications could install a process-wide custom urllib opener or override private internals, but this is not a practical isolated ARQS configuration interface; tracing occurs too late. Kotlin owns its HTTP client and exposes no response interceptor injection.

### Redirect matrix and security policies

Python exercised 180 combinations: two authentication formats, GET/POST/DELETE, 301/302/303/307/308, and six boundaries: same origin, changed port, changed hostname, HTTP→HTTPS, HTTPS→HTTPS on another port, HTTPS→HTTP. Temporary TLS trust retained certificate and hostname verification. No TLS validation was disabled.

There were 96 followed combinations and 84 refused combinations. GET followed all five codes; POST followed 301/302/303 after becoming GET and dropping its body; POST 307/308 and all tested DELETE redirects were refused. Both `X-ARQS-API-Key` and `Authorization: Bearer` reached redirect targets in every followed case, including cross-origin targets and HTTPS→HTTP under `require_https` with `allow_local_http_auth=False`. The policy checks the initial authenticated URL, not redirect destinations. This permits credential theft by a malicious/misconfigured endpoint or redirect target. Exact urllib redirect behavior is runtime-dependent; these observations use Python 3.12.3.

Kotlin refused the tested 30 HTTP redirect combinations and ten authenticated HTTPS→HTTP cases; targets received no requests. Python's separate discovery opener also refused redirects and sent no credentials, as intended. Discovery is not the credential leak path.

### Timeouts, cancellation, malformed responses, and retries

Kotlin caller cancellation cancels the underlying call; sending remains possible while polling is active. A 100 ms call timeout stopped a dribbling response at approximately 101 ms. Python's 80 ms timeout allowed a roughly 101 ms dribble response because its timeout is an idle socket/read timeout, not a total deadline. These timeouts do not bound total bytes received within their respective time windows. Long-poll timeout allowance is preserved by existing code.

Malformed/truncated responses were tested along with recovery on a subsequent request. No automatic retry occurred for the tested 503 responses. Source review confirms Kotlin disables connection-failure retries; this is not a proof about every possible lower-level network retry. Normal successful streams are context-managed in both implementations. The Python error-read and Kotlin callback exceptions below are important exceptions to otherwise useful cleanup/completion behavior.

## Additional verified, narrowly related findings

1. **Kotlin unchecked callback exception can strand a suspended operation.** A network response with `Content-Length: -2` caused OkHttp/Okio to throw `IllegalArgumentException: byteCount < 0: -2` during `body.string()`. The callback only handles IOException, so the exception escaped its dispatcher and the continuation never completed. The client's 200 ms HTTP timeout did not finish the operation; a separate 700 ms coroutine timeout was needed. Stack frames included `RealBufferedSource.read`, `Http1ExchangeCodec$FixedLengthSource.read`, `ResponseBody.string`, and `ARQSClient.kt:234`. This was a real malformed network response, not injected transport code. Android process behavior was not tested. Ensure ordinary callback exceptions resume exactly once with a typed failure, validate malformed lengths, and preserve coroutine cancellation. Do not indiscriminately swallow fatal JVM errors. A new size-limit exception must also be caught safely.
2. **Python registration bypasses `require_https`.** Registration is unauthenticated on input and therefore bypasses the authenticated-URL check, although its response contains a secret key. An HTTP registration request succeeded under that policy in the local test. Apply transport policy to sensitive credential-returning operations as well as requests carrying credentials. Kotlin already explicitly protects registration.
3. **Python HTTP-error read timeout escapes normal mapping and leaves its stream open.** A 503 response with a declared body length and stalled body raised raw `TimeoutError`; its HTTPError context still had an open response stream. The equivalent success response raised `ARQSConnectionError` and closed through its context manager. The reproduction explicitly closes the leaked stream afterward. Fully read normal error streams reach EOF and close; this is not a claim that all errors leak connections. Use shared bounded reading plus `finally`/context-managed closure and consistent exception mapping. Discovery's HTTPError branch also lacks explicit closure, but a separate real connection leak there was not established.
4. **Python tracing exposes returned credentials and packet content.** Request authentication headers are redacted, but opt-in trace hooks receive raw registration and rotation response bodies containing newly issued keys, plus arbitrary request/response content. Server error detail also enters the default exception string and can contain a secret. Kotlin's metadata-only tracing and safe HTTP error message resisted equivalent tests. Redact credential-bearing responses regardless of trace settings, make body tracing separately explicit, and avoid placing arbitrary server detail into default error messages. Explicit error/body access remains sensitive.
5. **Kotlin accepts malformed JSON UTF-8 through replacement characters.** A literal invalid byte inside an otherwise valid JSON string became U+FFFD rather than a protocol error. Python rejected it. Prefer strict JSON UTF-8 decoding with a typed protocol failure; distinguish this from application-level packet interpretation.
6. **Python discovery can recommend an unverified HTTPS address.** If HTTP redirects to HTTPS but the independently probed normalized HTTPS candidate is unreachable, `probe_transport` can still recommend that candidate. The local test confirmed `http_redirects_to_https` with an unreachable HTTPS probe and a recommendation. Kotlin checks HTTPS reachability first. Recommend only a validated candidate or return an explicit unverified hint. Discovery itself remained credential-free.

Deep JSON CPU costs, decompressor internal buffering, aggregate memory under high concurrency, and Android fatal exception consequences are related design risks, not resource-exhaustion findings demonstrated here. Parsing happens after body collection; an HTTP byte limit is not a complete CPU, heap, or parser-depth budget.

## Distribution and duplicated implementations

- Canonical `apis/arqs_api.py`, SHA-256 `56808374fe963a5d4ed930882e3a1fbe1b2a3054ded0f4073bcf6db8cf02b189`.
- Existing untracked `clients/notifiers/arqs_notify_lite/arqs_api.py` is byte-identical to the canonical API and shares its findings. It was not modified.
- `tests/arqs_full_pytest_suite_localhost/arqs_api.py` and `tests/arqs_downtime_pytest_suite/arqs_api.py` are identical older copies, SHA-256 `2c9e573b91dbe557e08cfa59468a9bf07825a7d49ebe82102f96a2f8bc739338`. They use ordinary urlopen at 462 and unbounded success/error reads at 463/468, attaching credentials at 449–458. Local tests loaded all three duplicate copies and demonstrated full 65,536-character responses and 302 credential forwarding with both formats. Older copies do not have the canonical trace/policy interfaces; do not attribute those interface-specific defects to them.
- `apis/API.md` documents single-file distribution. AppKit and client/adapter imports can resolve a script-local or PYTHONPATH API copy; the notifier prefers its vendored module. `apis/appkit/appkit_v1.zip` does not contain an API copy. Fix validation must guard against imports accidentally exercising stale duplicates.
- No Python wheel/package metadata was found in this checkout. External installed packages, PyPI distributions, and third-party vendored copies were not surveyed.

## Recommended upstream design (not implemented)

### Response limits and defaults

Use a finite **64 MiB (67,108,864 bytes) default decoded HTTP response-body limit**, configurable client-wide, with optional per-request/per-operation overrides, particularly inbox polling. This is a general-purpose compatibility recommendation, not a mobile heap guarantee. Reject non-positive/non-integral limits; avoid an implicit unlimited sentinel. An omitted override inherits the client setting. Use overflow-safe byte counters.

The server defaults to a 256 KiB serialized packet *payload-section* cap and 200-delivery batch cap. Its budget excludes routing IDs and delivery wrappers. An isolated actual server accepted four exact-cap packets covering ASCII, Unicode, quoting/backslashes, and control characters. Each resulting delivery occupied 262,615 wire bytes; one-item inbox framing makes 262,632 bytes, already 488 bytes above the packet cap. Measured four-item response: 1,050,480 bytes. Extrapolating those actual rows and JSON separators gives 26,261,616 bytes for 100 and 52,523,216 bytes (about 50.09 MiB) for 200. No 200-packet allocation/load test was performed. A 64 MiB default provides room for current default batches; a 256 KiB or small application-specific cap would reject legitimate default-server traffic.

Server limits are configurable, metadata varies, and future formats can change overhead. No fixed default covers every deployment. Document compatible server limits and let applications reduce `max_items` or raise a trusted response cap. Android consumers may need substantially smaller poll batches/caps. Strings, parsed objects, retained errors, and concurrency multiply heap demand beyond the byte limit. Kotlin permits up to 64 concurrent requests per host; 64×64 MiB is already 4 GiB of raw-body budget in a hypothetical saturated configuration, not a tested allocation. Caller semaphores/concurrency policy can limit aggregate exposure while allowing send and poll concurrently; avoid turning this fix into an outbox or retry framework.

Count actual bytes incrementally with bounded chunks, reading at most remaining allowance plus one byte before rejection. Reject malformed/negative lengths; use Content-Length only as an early check for the representation it describes. Enforce the cap on both successful and unsuccessful responses, including unknown-length and chunked responses. For Kotlin HTTP gzip, count expanded bytes. Also consider a separate finite encoded/wire-body cap, default 64 MiB, because decoded-output counting alone need not bound decompressor internal input buffering. Python currently has no automatic HTTP decompression. Test compressed headers and malformed streams when implementing this design.

Suggested interfaces are Python keyword-only `max_response_bytes` and optional `max_wire_response_bytes`, Kotlin validated response-limit configuration, and optional inbox/per-call overrides. These names are proposals. Snapshot mutable configuration per request. Do not read the entire body merely to check its size; do not parse truncated prefixes. Close/cancel immediately on rejection rather than draining an unbounded stream. Discovery needs status/headers only and should avoid reading arbitrary bodies.

Expose a stable `ARQSResponseTooLargeError` under the existing ARQS error base, carrying limit, observed lower bound, optional declared length/status, operation, and wire/decoded phase. Do not retain the oversized body or credentials in it. Any diagnostic preview should be small, bounded, sanitized, and explicitly opted into; a response budget must not become an equally large log-message budget.

### Redirects, diagnostics, and recovery

Use a no-redirect opener for ordinary Python API requests, not just discovery. Return a typed redirect/HTTP error; preserve the existing error superclass. Avoid including unsanitized Location userinfo/query strings in default logs. Require applications to configure the correct final base URL explicitly. Refusing same-origin redirects also prevents unintended POST→GET transformations. This can break deployments relying on slash canonicalization, proxy migration, or login redirects and must be documented. Never silently downgrade HTTPS or forward credentials to another origin. TLS/hostname validation must remain enabled.

Make tracing metadata-only by default; body diagnostics require separate opt-in and credential fields remain redacted even then. Preserve trace-schema compatibility where feasible or explicitly document changes. Registration and rotation can commit server-side before a response fails or exceeds the cap: callers must receive an outcome-uncertain error, not an automatic retry. Rotation may invalidate the previous key; recovery is application/operator-controlled.

An oversized inbox response must never ACK or delete anything. Polling is non-consuming; applications can lower the batch and poll again, or raise a trusted cap if a single valid packet is too large. TTL continues to elapse; recovery does not promise indefinite retention. For ambiguous sends, reuse the same packet ID and identical payload if the caller chooses to retry. Do not add automatic ACK, deduplication, permanent retry, or persistent state. The isolated server test confirmed redelivery before ACK and queue reduction from four to three after ACK.

Preserve Kotlin cancellation, underlying-call cancellation, concurrent send/poll, connection reuse, and long-poll allowance. Close all response paths. Preserve Python's existing idle-timeout contract; a new total-deadline option would be a distinct documented change. Ensure size errors and malformed HTTP exceptions cannot escape callbacks and strand continuations.

### Compatibility and authorization

Python added keyword-only options can preserve call-site source compatibility; finite limits, redirect refusal, strict error mapping, and safer diagnostic messages intentionally change behavior. Error subclasses should retain existing base handlers. Test duplicate import paths as well as the canonical module.

Kotlin default-valued parameters alone do **not** guarantee JVM binary compatibility: changing constructors or methods changes descriptors and generated default-call bridges. Preserve existing callable descriptors/default bridges through an explicit compatibility design, or use validated additional configuration without replacing signatures. Test an already-compiled consumer against the future JAR. Added error subclasses preserve broad catches but introduce new failure outcomes. This investigation changes no public API, library version, or artifact.

A canonical Python fix requires explicit authorization to edit protected **`apis/arqs_api.py`**, specifically its response reads, request opener, policy checks, diagnostics, and error cleanup. No server changes or protocol changes are needed. Kotlin fixes would target `ARQSClient.kt` and its error/configuration types but remain unauthorized in this investigation. Distribution copies need an explicit update policy; do not silently alter unrelated notifier work.

## Reproduction commands and regression results

See [README.md](README.md) for complete setup and exact commands. Evidence is under ignored `evidence/`; JUnit XML/HTML are under ignored `kotlin/build/`.

| Suite | Result |
| --- | --- |
| Python local observations + desired behavior markers | 14 tests: 8 passed, 6 expected failures; exit 0 |
| Python `--strict` | 14 tests: 6 failures, exit 1, expected defect evidence |
| Kotlin observation suite | 8 passed |
| Kotlin `desiredSecurityTest` | 3 failed, expected defect evidence |
| Isolated actual-server budget/delivery reproduction | Passed; temporary process/state cleaned up |
| Existing transport unit suite, forced fresh | 12 passed |
| Existing isolated-server integration suite | 2 passed |
| Existing conventions unit suite | 11 passed/up-to-date in combined regression run |
| Existing conventions Python interoperability | 3 passed (90 shared fixtures) |

The strict failures assert desired success/error response limits, redirect credential refusal, registration HTTPS policy, trace credential protection, and callback completion. They intentionally fail against the unchanged baseline. They must not be represented as successful hardening or production fixes.

Environment: Python 3.12.3; OpenJDK 21.0.13.1; Gradle 8.14.3 via existing wrapper; Kotlin 2.2.10; OkHttp/MockWebServer 4.12.0; OpenSSL 3.0.13. Server reproduction uses the disposable `/tmp/arqs-kotlin-python` environment. No Android runtime/emulator testing, other Python versions, public-server testing, large-memory stress, fuzzing, or full dependency security audit was performed. Mock/local transport findings do not establish every deployed proxy behavior.

## Preservation

Baseline SHA-256 checks cover protected server files, canonical Python API, Kotlin transport source, Python conventions, AGENTS.md, the handoff, and unrelated existing work. They remained unchanged. HEAD remained the examined commit. The transport JAR SHA-256 remained `b8b130b7d3fc780118f16da6ffb6f78df21f860dd39afdf0dd0373788bbb84fd`. AGENTS.md remains Git-ignored. Generated evidence, Gradle caches/builds, bytecode, certificates, private keys, and temporary TLS stores are excluded by the reproduction directory's `.gitignore`; temporary server resources and TLS material are disposed. Existing unrelated working-tree changes were preserved.
