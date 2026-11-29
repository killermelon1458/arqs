# Local HTTP client hardening investigation

Read [the independent verification report](INDEPENDENT_VERIFICATION_REPORT.md). These are reproductions against unchanged implementations, **not fixes**. All requests target disposable loopback endpoints. Keys are synthetic. No production server or Android device is involved.

Run from the repository root. Python observations require Python 3.12 and `openssl`; Kotlin requires a working JDK and the existing Gradle wrapper. Gradle may need dependency-download network access. Isolated server tests additionally need the server's pinned Python requirements. Certificates, databases, identities, and server processes are temporary; evidence and build output are ignored by Git.

```bash
mkdir -p tests/http_client_hardening/evidence
PYTHONDONTWRITEBYTECODE=1 python3 tests/http_client_hardening/python_repro.py
```

Expected: 14 tests, six expected failures, exit zero. Machine-readable results: `evidence/python_observations.json`. To expose desired-behavior failures as ordinary regression failures:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/http_client_hardening/python_repro.py --strict
```

Expected on the examined baseline: six failures, exit one; `evidence/python_strict_observations.json`. Both runs generate certificates in a temporary directory and preserve normal urllib redirect behavior. TLS verification remains enabled using only the temporary CA. Read instrumentation is observational; synthetic bodies remain modest.

```bash
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew \
  -p tests/http_client_hardening/kotlin test --no-daemon
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew \
  -p tests/http_client_hardening/kotlin desiredSecurityTest --no-daemon
```

Expected: eight observation tests pass; three desired-security tests fail. JSON evidence: `evidence/kotlin_observations.json`; HTML/XML: `kotlin/build/reports/tests/` and `kotlin/build/test-results/`. The standalone test build consumes the existing transport via composite-build substitution without modifying that library. Desired cap tests feature-detect a provisional future configuration hook; adapt that hook to the approved eventual API. The 16 KiB sentinel is intentionally small and is not a proposed default.

To reproduce the actual-server serialization budget and ACK/redelivery checks:

```bash
python3 -m venv /tmp/arqs-kotlin-python
/tmp/arqs-kotlin-python/bin/python -m pip install -r arqs-server/requirements.txt
PYTHONDONTWRITEBYTECODE=1 /tmp/arqs-kotlin-python/bin/python \
  tests/http_client_hardening/server_budget_repro.py
```

An existing equivalent temporary environment can be reused. Evidence: `evidence/server_budget.json`. The script uses a new temporary working directory, configuration, database, logs, and loopback port, creates two unique test identities, and destroys its server and temporary state in cleanup. It does not write into the protected server directory. Four exact-cap packets measure envelope overhead; the 200-delivery result is an extrapolation, not a large allocation/load test.

Existing regression commands used:

```bash
ARQS_PYTHON=/tmp/arqs-kotlin-python/bin/python \
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew -p apis/kotlin \
  test integrationTest :arqs-conventions-kotlin:pythonInteropTest --no-daemon
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew -p apis/kotlin \
  :test --rerun-tasks --no-daemon
```

No `liveTest` task is run. Existing unrelated working-tree changes and all implementation sources must remain untouched. Logs may include synthetic keys and local ephemeral ports; they are ignored, not distribution artifacts. Preserve the tests for the implementation phase, when desired regressions should become passing assertions.

## Validating the hardened clients

The observation-only Python tests above assert the old defects and describe the
original revision. Use the hardened suite and the original six desired
assertions to validate the current implementation. Original failure output and
its hashes are preserved in ignored `evidence/before/` and
[BASELINE_FAILURES.json](BASELINE_FAILURES.json).

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/http_client_hardening/python_repro.py --strict --desired-only
PYTHONDONTWRITEBYTECODE=1 python3 tests/http_client_hardening/test_hardened_python.py
GRADLE_USER_HOME=/tmp/arqs-gradle-home apis/kotlin/gradlew \
  -p tests/http_client_hardening/kotlin test desiredSecurityTest --no-daemon
/tmp/arqs-kotlin-python/bin/python -m pip install pytest==8.3.5
PYTHONDONTWRITEBYTECODE=1 /tmp/arqs-kotlin-python/bin/python -m pytest \
  tests/test_arqs_conventions.py tests/test_appkit.py \
  tests/http_client_hardening/test_hardened_python.py -q
PYTHONDONTWRITEBYTECODE=1 /tmp/arqs-kotlin-python/bin/python \
  tests/http_client_hardening/server_budget_repro.py --maximum --python-suite
```

All nine original desired assertions are expected to pass. The maximum-inbox
option tests one normal full-sized inbox against a disposable server. It sends
200 packets at the configured per-packet cap and polls them with each client.
Omit the options for the small four-packet measurement. The Python localhost
suite runs with default skip gates. The Docker downtime suite is separate.

See [the implementation report](IMPLEMENTATION_REPORT.md) for artifact
verification, Android and JVM consumption, and the API 26 runtime limitation.

For the acceptance-review corrections, run the targeted instrumented framing,
credential and redirect cases alongside the existing regressions:

```bash
PYTHONDONTWRITEBYTECODE=1 /tmp/arqs-kotlin-python/bin/python -m pytest \
  tests/http_client_hardening/test_acceptance_corrections.py \
  tests/http_client_hardening/test_hardened_python.py \
  tests/test_arqs_conventions.py tests/test_appkit.py -q
```

The framing fixtures use a small in-memory stream that rejects any read outside
the allowed size. The redirect and trace fixtures use disposable loopback servers
and synthetic credentials. See [the acceptance matrix](ACCEPTANCE_REVIEW.md)
for the baseline comparison and current results.
