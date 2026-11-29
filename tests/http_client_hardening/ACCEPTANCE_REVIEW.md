# ARQS HTTP hardening acceptance review

**Recommendation: approve publication after owner review.** The three original blockers are resolved within the tested scope. The corrections are Python-only. This report does not grant publication authorization.

I reread the global and root AGENTS.md, the ignored work state, the original external handoff, both investigation and implementation reports, and the full implementation authorization in the conversation. No nested AGENTS.md applies. All substantive original acceptance requirements were recoverable. I reread the acceptance and implementation reports at the start of the correction pass. The reports supplied leads and expected outcomes. I checked them against code, fixtures, Git and file hashes, test output, and the compiled artifacts.

## Acceptance matrix

| Original criterion | Status | Evidence and limits |
| --- | --- | --- |
| Read references, inspect status, preserve scope and unrelated work, honor protected path exception | Verified | Baseline HEAD and preservation manifest checked. Only the canonical Python API exception and directly authorized paths are changed. |
| Both clients default to 67,108,864 bytes, validate positive finite client limits and expose an inbox override | Verified | Python property and keyword options, Kotlin validated properties and additive poll overload. Fresh boundary and override tests pass. |
| Enforce actual bytes before complete string or JSON allocation, both success and error, without allocating the full budget up front | Verified | Bounded loops precede decoding. Known-length, EOF and valid chunked paths pass at, below and above limit with multibyte UTF-8. Guarded-stream regressions verify that invalid chunk sizes never reach payload reads. |
| Declared length is only an optimization, absent and unreliable lengths handled, no truncated-prefix parsing | Verified | Actual bytes are counted. Invalid declared sizes, chunk sizes, separators and truncation fail. Extensions and bounded trailers work. |
| Transparent decompression bounded | Verified for supported Kotlin gzip | Separate encoded-input and decoded-output caps, including gzip header input before decoded bytes emerge. Fresh Kotlin gzip tests pass. Python does not transparently decompress HTTP responses. |
| Typed oversize distinct from HTTP, connection, malformed JSON and cancellation, safe lengths/status, no response contents | Verified for detected oversize | Both error types carry safe fields and discard the accumulator. A declared oversize may omit the observed count. Malformed framing raises a separate protocol error. |
| Close bodies and remain usable after rejection, timeout and malformed responses | Verified | Context-managed Python paths and Kotlin response use/cancel cover tested failures. The Python redirect regression checks stream closure and subsequent discovery. |
| Refuse redirects, prevent forwarding and downgrade for both auth headers, preserve TLS checks and explicit origin selection | Verified | Fresh 180-case Python loopback matrix and Kotlin retained HTTP/verified-TLS cases. Both clients refuse forwarding. |
| Report redirects through documented errors and safe destination information | Verified | Redirects return status errors. Python reports only sanitized origins and omits malformed destinations. Discovery remains credential-free. |
| Registration follows policy without an input key, permitted local/explicit HTTP and credential-free discovery preserved | Verified | Shared credential policy path, fresh registration regression, probe tests and source check of HTTPS recommendation. |
| Trace status/timing/operation safely, metadata by default, no response bodies for oversize or credential-bearing operations | Verified | Python metadata and timings retained with fixed header names and values. Kotlin metadata-only ABI preserved. |
| Diagnostic opt-in preserves key, bearer and link-code protections | Verified within documented scope | Control-plane and error bodies are suppressed. Opt-in packet diagnostics redact recognized secret fields and both credential forms. Arbitrary application secrets still require application judgment. |
| Kotlin callback outcomes, underlying cancellation, race handling, parallel send/poll and deadlines | Verified for tested ordinary failures | Negative declared length completion, cancellation during read, completion races, concurrent send/poll and timeout regressions passed. JVM fatal errors remain outside the exception handling contract. |
| No implicit retry, ACK or deletion, retain packet ID, node scope, long poll, auth and protocol semantics | Verified for relevant paths | Source, fresh interoperability, existing queue evidence and 503 retry checks. Send/register/rotate may already have committed when a response fails. |
| Python standard library and source compatibility, Kotlin source/ABI compatibility and Android/JVM targets | Mostly verified | Additive settings, old compiled consumer works. Untyped Kotlin method references to the new overload set may need a type. Strict UTF-8, new error types and redirect refusal are intentional behavior changes. |
| Preserve original nine failures, then pass all nine, expand regression coverage and rerun cross-language tests | Verified | Three archived files match baseline SHA-256 manifest. Fresh six Python plus three Kotlin assertions and expanded suites passed. The new targeted suite covers the gaps found in review. |
| Representative maximum-sized inbox against isolated server | Verified with prior logs and result JSON | 200 exact-cap packets, 52,523,216 response bytes, each client accepted, explicit ACK left 199. The fresh run reproduced the same result. |
| Kotlin transport 0.1.1, conventions 0.1.0, no server bump, Python version and all distributed copies | Verified | Three copies match canonical Python 1.1.0 byte-for-byte. No Python package build metadata found. Versions and POM checked. Existing untracked notifier directory must not be staged wholesale. |
| Reproducible artifact, complete dependency metadata, independent consumers | Verified | Local Maven JAR, sources, Javadoc, module metadata and POM hashes checked. Fresh forced build. Prior POM-only transport, conventions and combined executions verified. |
| Android consumption, API 26 if feasible and release shrinking | Verified with limitations | Prior API 36 debug tests, Android lint and R8 evidence verified. API 26 build minimum exists. API 26 runtime and shrunk release runtime remain unperformed. |
| Document limits, recovery, compatibility, artifacts, test commands and residual resource risks | Verified with distribution caveat | Docs cover changes and limitations. No repository license was found, so external artifact distribution rights are an owner decision. This is separate from technical acceptance. |
| Local-only testing, no production or Pumping Tracker changes, no publication actions | Verified locally | No staged changes or hardening commit. HEAD equals the existing local origin/main ref. No tag on HEAD. Current actions were local only. This is not an external audit of remote history or deployments. |

## Corrected findings

| Finding and root cause | Correction and source | Targeted evidence and compatibility |
| --- | --- | --- |
| Python stdlib chunk decoding accepted signed or noncanonical integers before the ARQS byte check. On CPython 3.12.3 a negative size could reach the buffered stream as an unlimited read request. | [Bounded HTTP response](../../apis/arqs_api.py#L250) replaces only chunk-body decoding. It validates the hexadecimal size before reading data, checks delimiters, bounds framing lines and trailers, and caps each payload read by the current remaining allowance. [Response reader](../../apis/arqs_api.py#L936) rejects conflicting or unsupported transfer framing. urllib still owns connections and TLS. | Instrumented in-memory stream refuses reads outside 0–8192. Invalid sizes on success and HTTP error fail before any payload read. Invalid delimiters/truncation fail. A valid chunked control with an extension and trailer passes exactly at the cap and fails one byte below. The adapter uses narrow CPython response hooks, verified on 3.12.3. Other Python runtimes were unavailable. |
| Python traced arbitrary response header names and matched the configured key without matching its normalized bearer form. Malformed successful JSON also retained a raw document. | [Allowlisted metadata and packet scrubbing](../../apis/arqs_api.py#L1004) use fixed header names and values. A request credential snapshot supplies both configured and normalized tokens. Control-plane and HTTP error payloads remain excluded. Malformed JSON keeps its exception class but omits its document and original parse position. | Regressions cover prefixed bearer values, untrusted header names, malformed registration JSON, and existing registration/rotation/link-code practices. Trace URLs are origin-only and dynamic endpoint/link IDs are templated. Opt-in packet traces remain sensitive when arbitrary application secrets are embedded in otherwise ordinary data. |
| urllib parsed malformed Location before the redirect refusal hook, and destination resolution could also raise outside the sanitizer. | [Redirect status handler](../../apis/arqs_api.py#L331) prevents Location parsing in urllib's redirect machinery. [Guarded destination resolver](../../apis/arqs_api.py#L987) returns an origin-only hint or no hint, excluding paths, userinfo, queries and fragments. | Regression checks malformed locations, typed HTTP status, stream closure, no redirect follow, and credential-free discovery. The existing 180-case loopback matrix passed. Redirect hints must not be treated as validated target URLs. |

The pre-correction targeted suite produced nine failures and passed the valid chunked control. The corrected suite passed all ten cases. No memory stress or public endpoint testing was used. The remaining Java and Android runtime limitations are unchanged.

## Test and artifact evidence

Correction-run evidence under ignored `evidence/`:

- `corrections_before.log`: 9 targeted failures and 1 valid control pass. `corrections_python.log`: 41 passed, including all 10 targeted cases.
- `corrections_desired_python.log` and `corrections_desired_kotlin.log`: all nine original assertions and eight retained Kotlin mock observations passed.
- `corrections_kotlin.log`: two isolated-server Kotlin/Python tests and three convention interop tests freshly executed. `corrections_kotlin_unit.log`: 18 transport and 11 conventions tests freshly executed with task-level rerun.
- `corrections_maximum.log`: both clients accepted 200 deliveries in 52,523,216 bytes. An explicit ACK left 199. The localhost Python suite passed 46 and skipped 10.

Evidence from the previous acceptance review, also under ignored `evidence/`:

- `acceptance_python_desired.log`: 6 original assertions passed.
- `acceptance_python.log`: 31 hardening, conventions and AppKit tests passed.
- `acceptance_kotlin_desired.log` and standalone JUnit XML: 8 retained observations and 3 original assertions passed.
- `acceptance_kotlin.log` and module JUnit XML: 18 Kotlin core, 2 isolated interoperability, 11 convention unit/integration and 3 Python convention interoperability tests passed. All Gradle tasks executed, including rebuilding the local Kotlin artifact.
- `acceptance_maximum.log`: both clients accepted exactly 200 maximum-sized deliveries in 52,523,216 bytes. A single explicit ACK left 199. The included localhost suite passed 46 and skipped 10. The command used `server_budget_repro.py --maximum --python-suite`.
- Commands follow [README.md](README.md). The Kotlin runs used `--offline --no-daemon`. The main run added `--rerun-tasks` and invoked `test integrationTest :arqs-conventions-kotlin:pythonInteropTest localMavenRepository`.

Prior evidence inspected during this review:

- `server_maximum_run.log` and `server_maximum.json` support the maximum inbox result and 46 passed with 10 skipped in the localhost suite. The disposable runner uses temporary state and loopback only.
- `reproducibility.log` shows identical hashes before and after a forced build. The fresh build again produced SHA-256 `ecdc8244542e8f57d36e408fe38718f7632a8173b0e08041614dc8fb1a5928a0`. The five Maven files match the implementation report's hashes and were preserved through the Python correction pass. `javap` confirms Java 8 bytecode for the Kotlin client. Execution on an actual Java 8 runtime was not performed.
- `binary_final.log` and `binary_signatures.json` support compatibility for the tested constructor, factory, polling methods and default bridges. `jvm_final_*.log` records three successful POM-only configurations with the same artifact. Metadata lists Kotlin 2.2.10, coroutines 1.10.2, serialization 1.9.0 and OkHttp 4.12.0. Conventions is absent from the transport dependency graph.
- `android_final.log`, device JUnit XML and release APK substantiate two debug API 36 tests, lint and release R8. No runtime result is claimed for API 26 or the shrunk APK. Test execution used JDK 21 and Python 3.12. Additional CPython versions, Java 8, Docker downtime, protected admin tests and live integration were unperformed for this review. No material previously reported result lacked an available supporting record.

## Repository state

The index is empty at `6b10e4355fa5eedca667f8e36e1fd07839a1a5f3`; no hardening commit, tag, or publication occurred during review or correction. The 3,833-entry pre-hardening hash manifest shows no unexpected changes. Server, protocol, conventions, AppKit, handoff, and preexisting unrelated files match the baseline except for the authorized notifier API copy. `git diff --check` passed. Inspection of the prospective hardening file list and credential-pattern scan found synthetic fixtures and no private test state or real credentials. Evidence, caches, build outputs and work state are excluded. `git check-ignore` resolved the work state to `tests/http_client_hardening/.gitignore`. It remains readable at `tests/http_client_hardening/evidence/WORK_STATE.md`.
