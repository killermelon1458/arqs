# ARQS Private Server Access: Independent Verification of Draft 2

**Verified document:** `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN.md`, Draft 2 (1,363 lines, SHA-256 `79e75ea87b940a49f711924994fc559bb87060681953272267434cecf04d04a5`)
**Reference:** `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN_AUDIT.md` (528 lines, SHA-256 `0a39002c3c6e493cc810dbc8ca55290aca282b0967bd6606c559665676eb2187`)
**Date:** 2026-12-09
**Scope:** This is a targeted verification of Draft 2, not a new full audit. Nothing was implemented, and no plan, audit, source, configuration or maintained test file was modified. The only new file is this report.

---

## 1. Executive assessment

**Verdict: Ready after narrowly scoped specification corrections.**

Draft 2 correctly resolves the original audit's High finding (F-01, fail-open configuration). It also resolves F-02, F-03, F-05, F-06, F-09 and F-10, and it respects every settled owner decision. The revision agent's correction to the audit about SQLite DDL transactions is right, and its proposed regression test discriminates as claimed. I reproduced both (V5).

Six narrow corrections are needed before implementation starts. None changes the architecture or reopens an owner decision.

1. **N-05 (Medium): Uvicorn rewrites the client address before ARQS sees it.** Uvicorn's proxy-header middleware is on by default and trusts `127.0.0.1`. For loopback peers, such as same-namespace sidecars like `cloudflared` or bare-metal local proxies, it rewrites the ASGI client address before ARQS runs. ARQS cannot recover the real peer. The §11 trust chain then runs on an already-rewritten value, which may not even be an IP address. Uvicorn must be started with `--no-proxy-headers`. This also shows that the original audit's V3 evidence was confounded. I re-verified F-04 with Uvicorn rewriting disabled, and the left-most-entry defect is real (V2).
2. **N-02 (Medium): §15.3 contradicts its own public-compatibility promise.** Read literally, it removes the existing local-HTTP exemption from legacy public `/register`, because registration carries no node key. That would break default-policy registration to `http://127.0.0.1` and LAN servers, which works today (V4).
3. **N-03 (Medium): §15.6 says HTTP 503 from `/enroll` means the invitation was not consumed.** The client cannot tell an ARQS-generated 503 from a proxy-generated 503 sent after the database commit. The claim therefore gives a false assurance.
4. **N-01 (Low): §7.5 and §8.3 disagree on how the enrollment limiter counts attempts.**
5. **N-04 (Low): §9.8 treats a separate authorization query followed by a delivery query as equal to a single-statement check.** Under pysqlite they read different snapshots, so a delivery committed after a withdrawal can be returned (V3).
6. **N-06 (Low): `POST /enroll?x` skips the enrollment gate path.** An admitted node can reach the `/enroll` route through the ordinary authentication path, bypassing the invitation budget and the "no node key on enrollment" rule.

Two further Low findings (N-07, N-08) and several informational notes can be fixed during implementation.

**Original findings:** of the 14, 9 are fully resolved, 3 are partially resolved (each completed by one of the corrections above), and 2 are resolved through owner decisions or documentation. None is unresolved.

**New findings:** Critical 0, High 0, Medium 3, Low 5, Informational 4.

---

## 2. Baseline and limitations

| Item | Value |
| --- | --- |
| Branch / commit | `main` @ `4128f68688acd1dc5852352e4cb69fdfcedbb8a1` |
| Working tree | Same as the original audit baseline. Modified: `adapters/arqs_discord_appkit_bot.py`, `tests/test_discord_adapter_reactions.py`. Untracked: `adapters/*.txt` (3), `clients/arqs_notify_plan.md`, `clients/notifiers/arqs_notify_lite/*` (7), `docs/`, `tests/test_arqs_notify_lite.py`. Unchanged at the end, apart from this report. |
| Draft 2 hash | As above, and unchanged at the end. |
| Runtime used | The existing `arqs-server/venv` (Python 3.12.3, FastAPI 0.115.12, Starlette 0.46.2, SQLAlchemy 2.0.40, Uvicorn 0.34.0), run read-only with `PYTHONDONTWRITEBYTECODE=1`. Every server, database and script lived in a session scratch directory. |

**Limitations.** No Kotlin build was run this time; none was needed to verify the specification. No Docker, real reverse proxy or Cloudflare test was run. The admin-CLI pytest suite was not run, because it writes beneath `arqs-server/data/`. Two findings, N-05 and N-08, are about the exact behaviour of Uvicorn 0.34.0 and of `db.py`'s connection pragmas. Uvicorn findings must be rechecked if its pinned version changes.

### 2.1 Errata in the original audit

These are recorded so that later readers do not rely on stale statements in the original audit.

- **Line numbers.** The original audit's line references for `config.py`, `db.py` and `inbox_notifier.py` were cumulative offsets from a multi-file `cat -n`, not file-relative. Draft 2 §3 uses the correct values (`config.py:87-90, 104-129`; `db.py:13, 23-31, 55-58`), which were spot-checked here.
- **V3 was confounded.** Uvicorn's proxy-header middleware rewrote the client before ARQS ran. The F-04 conclusion still holds, as re-verified in V2 below. See N-05.
- **DDL transactions.** "Runs in one transaction" (F-03 item 2) was wrong without an explicit `BEGIN`. Draft 2's correction is right (V5).
- **Local exemption.** "Python exempts RFC 1918" understates it. `ipaddress.is_private` also covers documentation and benchmark ranges such as `203.0.113.0/24` and `198.51.100.0/24` (V4). This parity difference with Kotlin is pre-existing; see Informational I-3.

---

## 3. Disposition of the original audit findings

| ID | Severity | Draft 2 claim | Verified disposition | Basis |
| --- | --- | --- | --- | --- |
| F-01 Fail-open configuration | High | Resolved | **Fully resolved.** | §4.2–§4.7, §18.1 and §20 are consistent. The decision table in §4.4 is complete for absent, public, private and invalid configuration against a public or private latch, plus the guard variable. The private→public transition requires an explicit configuration value *and* a confirmed command, and purges invitations atomically. The fresh-database case is correctly documented as an inherent limitation (§4.7), with an out-of-band safeguard (`ARQS_EXPECTED_ACCESS_MODE`). Tests cover every misconfiguration listed in the audit. |
| F-02 Enrollment on `/register` | Medium | Resolved (owner decision) | **Fully resolved.** | `/enroll` is routed only in private mode; old and public servers return the ordinary 404 and create no state. The confirmation header is gone, and `/register` is denied in private mode. §17 and §18.2 test it. N-06 tightens one path-matching edge. |
| F-03 Deferred decisions / circular criteria | Medium | Resolved | **Partially resolved; completed by N-04 and N-07.** | Topology, migration, transaction order, extractor, linearization and the unadmitted-destination rule are all decided, and §20 is concrete. The migration correction (`BEGIN IMMEDIATE`) is right, and its regression test is discriminating (§4.2 below). The long-poll "single statement equivalent" statement is incorrect (N-04), and the KDF-bound mechanism is underspecified (N-07). |
| F-04 Spoofable effective IP | Medium | Resolved | **Partially resolved; completed by N-05.** | The §11 algorithm is correct and well specified: right-to-left walk, strict parsing, single-address header rules, private-mode configuration validation, release notes. Under the shipped Uvicorn defaults, however, ARQS does not reliably see the direct peer. |
| F-05 `Authorization` / conflict rule | Medium | Resolved | **Fully resolved.** | The §9.2 precedence keeps the public-mode behaviour (V1), allows Basic and other upstream schemes, and denies ambiguous ARQS credentials and duplicate `X-ARQS-API-Key` fields in private mode. §15.5 mirrors it on the client side. The §18.3 credential matrix covers it. |
| F-06 Client gates and scope | Medium | Resolved | **Partially resolved; completed by N-02 and N-03.** | The secret-bearing definition, `allow_http` override, origin binding, authenticated Python `health`/`stats`, redaction and credentialless probes are all specified. The §15.3 wording breaks legacy public registration over local HTTP (N-02), and the §15.6 503 rule overstates certainty (N-03). |
| F-07 Global budget is the control | Low | Adopted | **Partially resolved; completed by N-01.** | The invariant, defaults and ceilings were adopted, and the probability table was recomputed. I re-checked every row; all are arithmetically correct as long-run figures. §7.5 and §8.3 contradict each other on how attempts are counted. |
| F-08 Secret lifecycle | Low | Adopted (owner decision) | **Superseded by an owner decision; acceptable as specified.** | HMAC uses a separate persistent secret. Initialisation is no-clobber (`O_EXCL` + `link`), an invalid present file fails startup, the server never regenerates at runtime, and `secret_id` drives invalidation and cleanup. Server, CLI and rotation interactions are consistent (§7.2, §7.4). |
| F-09 Admin delete; `enable` reverses `revoke` | Low | Resolved | **Fully resolved.** | `nodes delete` uses a cascade shared with self-deletion and requires confirmation. `redeemed_node_id` is set to NULL on delete. `enable` semantics and the compromised-device procedure are documented. |
| F-10 Consumers | Low | Adopted | **Fully resolved.** | Mandatory scope is limited to the canonical libraries. §15.9 states consumer rules and requires an inventory. Untracked notifier work is explicitly protected. |
| F-11 Gate constraints | Info | Adopted | **Fully resolved**, apart from the N-07 mechanism detail. | §9.4–§9.6. |
| F-12 Long-poll revocation | Info | Adopted (public deferred) | **Partially resolved (N-04).** Deferring public mode is appropriate. | §9.8. |
| F-13 Fingerprinting | Info | Documented | **Fully resolved.** | §16.2. |
| F-14 Bulk approval, cap, tombstones, restore | Info | Adopted | **Fully resolved.** | The displayed-set update (§6.3), the exact cap under `BEGIN IMMEDIATE` (§7.3), no tombstones, and the restore note (§5.3) are all present. |

---

## 4. Specific verifications

### 4.1 Settled owner decisions

All 25 settled decisions listed in the verification brief are intact in Draft 2. They are reflected in §2, §4, §6–§11, §15 and §16, and none of my corrections changes any of them. Specifically:

- Public mode is the default (§2.1, §4.4 row 1).
- Admission is a property of the existing node identity (§6.1).
- No secondary credential exists (§2.5).
- Invitations are 8 characters, single-use and expiring (§7).
- Link codes are unchanged (§7.1).
- Invitations are admin-only (§7.3).
- `POST /enroll` with no fallback (§8.1, §8.4).
- The fail-closed latch, with explicit `make-public` (§4.3–§4.5).
- Individual approval by default, with confirmed bulk approval (§6.3).
- HMAC with a separate secret (§7.2).
- The trusted-proxy fix is included (§11). N-05 makes it effective; it does not change it.
- Sends to unadmitted destinations are rejected (§10).
- Withdrawal preserves state (§6.5).
- Local deletion (§14.3).
- Rotation preserves admission, and deletion removes it (§6.2).
- The generic 404 (§9.3).
- Generic headers, including Basic authentication (§15.5).
- HTTPS by default with a per-server override (§15.3).
- TLS-independent server (§2.11).
- QR and application identity are out of scope (§6.6).
- Scalability is separate (§16.4).

### 4.2 DDL transaction correction and migration regression test (verified, V5)

- **Without an explicit `BEGIN`,** `ALTER TABLE` and `CREATE TABLE` autocommit under pysqlite. A fault injected after the `ALTER` leaves `private_admitted` in place. A fault after the latch `INSERT` leaves `server_access_state` created but empty, because only the DML rolled back. That partial state is exactly what the requirement must prevent.
- **With `BEGIN IMMEDIATE`,** both fault points leave the schema untouched.
- **Eight concurrent processes** migrating the same old DB with `BEGIN IMMEDIATE` all succeeded, and the final schema was correct. A re-run was a no-op.
- **The §5.2 / §18.1 test is discriminating.** A fault after the `ALTER` fails when `BEGIN` is removed and passes when it is present. The requirement is appropriate.
- **Two refinements for implementation:**
  - If the new tables are declared as ORM models, `create_all` (which runs before the migration) creates them *outside* the migration transaction. That is harmless, because creation is idempotent and the rows are inserted inside the transaction. The atomicity test should still check only the `ALTER` and the latch row, or the new tables should be kept out of `create_all`.
  - See N-08 for a concurrent-start hazard on a fresh database that comes before the migration runs.

### 4.3 Concern 3.1: enrollment limiter consistency (N-01)

The rules do contradict each other.

- §7.5 says "Malformed, missing-header, wrong-code, **rate-limited** and valid attempts all count" against the global budget.
- §8.3 step 1 and §18.5 say "a per-IP rejection does not consume a global token".

The intended invariant is: *no guess is verified without consuming a global token, and per-IP throttling only protects that budget*. That invariant holds under §8.3's ordering, because a per-IP-rejected request never reaches verification. §7.5's sentence is therefore the one to correct. See N-01 for replacement text.

**Probability table.** Every row was recomputed and is correct as a long-run figure:

| Row | Recomputed |
| --- | --- |
| 600 / 36⁸ | 2.13 × 10⁻¹⁰ |
| 600 × 8 | 1.70 × 10⁻⁹ |
| 3,600 × 8 | 1.02 × 10⁻⁸ |
| 7,200 | 2.55 × 10⁻⁹ |
| 3.15 × 10⁷ × 8 | 8.9 × 10⁻⁵ |
| 6.31 × 10⁷ × 32 | 7.2 × 10⁻⁴ |
| 2.2 × 10⁶ | 7.9 × 10⁻⁷ |

**Fixed-window boundary.** For an invitation of lifetime T, window W and budget B, the exact bound is G ≤ (⌈T/W⌉ + 1)·B, not T·B/W.

- With the defaults, one 10-minute invitation can face 660 guesses, not 600 (P ≈ 2.3 × 10⁻¹⁰).
- At the configuration ceiling (W = 3,600, B = 7,200), a 60-second invitation can face 14,400 guesses (P ≈ 5.1 × 10⁻⁹).

Both are negligible, and the ceilings (W ≤ 3,600, B/W ≤ 2/s, ≤ 32 active, TTL ≤ 86,400) keep every configuration below 10⁻³ per year. Only the table's annotation needs changing. The §18.5 test expectations already match the §8.3 rule.

### 4.4 Concern 3.2: public-client HTTP compatibility (N-02)

**Verified current behaviour (V4).** A legacy Python client with the default `prefer_https` and `allow_local_http_auth=True` can do all of the following over `http://127.0.0.1`:

- `register()`;
- `rotate_key()`;
- `health()`.

A non-local `http://1.1.1.1` registration is refused before any connection is made. Kotlin applies the same exemption to `/register` and `/identity/rotate-key` (`ARQSClient.kt:251, 349-354`).

**The problem.** §15.3 item 1 makes `/register` secret-bearing. Item 3 limits the local exemption to "node-key requests on public clients". Public `/register` carries no node key, so read literally the exemption no longer covers it, and item 6 ("unchanged") is contradicted. Health and statistics without authentication are not secret-bearing on public clients, so they stay unchanged. Authenticated public requests keep the exemption.

The fix is wording only, and it does not weaken private or custom-header clients. See N-02.

### 4.5 Concern 3.3: enrollment outcome ambiguity (N-03)

ARQS's own 503 (KDF permit timeout, §9.5) is generated before any DML, so *that* response really does mean "not consumed". The client cannot authenticate who produced a 503, however:

- A reverse proxy or CDN returns 502, 503 or 504 (or Cloudflare 520–524) when its upstream timeout expires. ARQS may still commit afterwards. §9.5 lets an enrollment wait up to 10 seconds for a KDF permit, plus about 125 ms of hashing, so a short proxy timeout makes this realistic.
- The same uncertainty applies after the request is sent when any of these happen:
  - the connection drops or resets;
  - the response is truncated (`ARQSProtocolError`);
  - a 2xx body is malformed (Python raises `json.JSONDecodeError`, or `KeyError` from `register`-style field access);
  - an oversized 2xx body is rejected (`ARQSResponseTooLargeError`);
  - the caller times out;
  - the call is cancelled. Kotlin coroutine cancellation must propagate as `CancellationException`, so it cannot be wrapped.
- A successful response followed by local storage failure is already covered by §8.4.

The single-use claim gives a safe, honest recovery: an **explicit** retry with the same invitation can never create a second node. If the retry succeeds, the first attempt did not commit. If it returns 404, the first attempt may have committed (orphan procedure) or the invitation became unusable. Automatic retry and recovery protocols stay excluded. See N-03.

### 4.6 Concern 3.4: long-poll authorization concurrency (N-04)

**Verified (V3).** In a default SQLAlchemy session on pysqlite, each SELECT is its own read snapshot, because no `BEGIN` is issued for reads. In the test, an authorization read saw `admitted=1`. A concurrent withdrawal and a new delivery were then committed. The following delivery read in the same session returned the post-withdrawal delivery. With an explicit deferred `BEGIN`, or with a single statement, the reads are consistent.

Per change, under the corrected rule:

| Change | Detected by | Notes |
| --- | --- | --- |
| Withdrawal, disable, revoke | `status` / `private_admitted` predicates | |
| Deletion | Node row absent | Cascaded deliveries are gone too |
| Key rotation | `api_key_hash` equality | `key_id` unchanged, verified in source |
| Blacklist | Rechecked in Python against static config | Changes only on restart, so a running poll can never become blacklisted |

Operations authorized before the change (an in-flight iteration whose snapshot predates the commit) may complete, consistent with §9.8 item 2. Operations beginning afterwards are denied. The accepted termination delay (≤ one wake or timeout) remains.

### 4.7 Concern 3.5: effective client address and Uvicorn (N-05)

The path was traced through Uvicorn 0.34.0:

- `proxy_headers=True` by default (`uvicorn/config.py:205`, `main.py:490`).
- `forwarded_allow_ips` defaults to the `FORWARDED_ALLOW_IPS` environment variable, else `"127.0.0.1"` (`config.py:333-334`).
- `ProxyHeadersMiddleware` wraps the app (`config.py:470-471`). For a trusted peer, it replaces `scope["client"]` with `(host, 0)`, where `host` is taken from the **last** `X-Forwarded-For` field (it uses `dict(scope["headers"])`). It picks the right-most untrusted entry, or the left-most if all are trusted, or the left-most if `*`. The host string is not validated (`middleware/proxy_headers.py:45-58, 125-142`). It also rewrites `scheme` from `X-Forwarded-Proto`.

**Verified (V2).** From a loopback peer with Uvicorn defaults:

| `X-Forwarded-For` | ARQS saw `direct_peer_ip` | Port |
| --- | --- | --- |
| `6.6.6.6, 9.9.9.9` | `9.9.9.9` | 0 |
| `6.6.6.6` | `6.6.6.6` | 0 |
| `not-an-ip` | `not-an-ip` (also the effective IP) | 0 |

With `--no-proxy-headers`, ARQS saw the real peer `127.0.0.1` and, through its own left-most logic, `effective=6.6.6.6` for the chain `6.6.6.6, 9.9.9.9`. That confirms F-04 in isolation.

The shipped Docker image is affected only when the proxy shares the container's network namespace (a sidecar such as `cloudflared`, or `network_mode: service:`) or sets `FORWARDED_ALLOW_IPS`. Published-port traffic arrives from the bridge gateway and is not rewritten. Non-Docker deployments behind a local proxy are always affected. See N-05.

---

## 5. New findings

Each finding is labelled N-xx so it cannot be confused with the original F-xx findings.

### N-05: Uvicorn's default proxy-header middleware rewrites the client address before ARQS's trust evaluation

- **Severity:** Medium
- **Affected sections:** §11 (whole), §4.8, §16.3, §18.5, §18.7, §20 (effective-IP criterion). Repository: `Dockerfile` CMD; Uvicorn defaults above.
- **Evidence:** V2. Experimentally verified, high confidence.
- **Consequences:**
  - For loopback peers (sidecar proxies, or bare-metal proxies on the same host), ARQS's "direct peer" is a value Uvicorn derived from headers, so §11's trust decision runs on the wrong input.
  - An operator who configures `trusted_proxies = ["127.0.0.1"]` with `CF-Connecting-IP` never sees `127.0.0.1`. Uvicorn has already substituted the Cloudflare edge address from `X-Forwarded-For`. ARQS then ignores `CF-Connecting-IP`, and every user shares a few edge IPs in the per-IP limiter and IP rules.
  - Arbitrary non-IP strings become the effective IP when the trusted peer forwards client-supplied `X-Forwarded-For`.
  - Tests run from loopback under Uvicorn defaults will be confounded, exactly as the original V3 was.
- **Correction (normative, for §11 and §4.8):**
  > The ARQS server MUST run with Uvicorn's proxy-header processing disabled (`--no-proxy-headers`; `proxy_headers=False` when launched programmatically). ARQS alone interprets forwarded headers. The shipped Dockerfile `CMD` adds `--no-proxy-headers`. Documentation for non-Docker launchers states the same requirement. In private mode, a request whose ASGI client address does not parse as an IP address, or whose client port is `0` (Uvicorn's marker for a rewritten client), indicates this misconfiguration. The gate MUST deny it with the generic 404 and log `proxy_rewrite_detected` (rate-limited). §18.5 and §18.7 tests MUST run with the flag, and include one test with the flag omitted to prove the detection.
- **Compatibility:**
  - Docker deployments receiving published-port traffic see no change.
  - Deployments relying on Uvicorn's implicit rewrite (local or sidecar proxy, ARQS `trusted_proxies = []`) will see `127.0.0.1` as every client until they add `trusted_proxies = ["127.0.0.1"]` and the correct forwarded header. This belongs in the same release note as the §11 change, together with an upgrade check: "if your proxy connects from loopback, configure ARQS trust".
  - Uvicorn will no longer apply `X-Forwarded-Proto`. The only ARQS-visible effect is the scheme in framework-generated absolute URLs (the public-mode trailing-slash 307 `Location`). Clients never follow these.
- **Acceptance test:** With the shipped CMD and a loopback "proxy" sending `X-Forwarded-For: 6.6.6.6, 9.9.9.9`, the log shows `direct_peer_ip=127.0.0.1` with a non-zero port. With `trusted_proxies=["127.0.0.1"]`, the effective IP is `9.9.9.9`. Without the flag, in private mode, the request receives the generic 404 and `proxy_rewrite_detected` is logged.

### N-02: The §15.3 local-exemption wording breaks legacy public registration over local HTTP

- **Severity:** Medium
- **Affected sections:** §15.3 items 1, 3 and 6; §17 rows 2–3; §18.6 transport bullets; §20 ("no local-address weakening for the new credential classes").
- **Evidence:** V4 (current behaviour, verified) plus a textual reading of §15.3. High confidence.
- **Consequences:** An implementation that follows the text exactly makes `register()` on a default-policy public client fail with `ARQSInsecureTransportError` for `http://127.0.0.1` and LAN servers. That breaks local development, the localhost test suites and LAN tools. It violates §2.11 and §15.1.
- **Replacement text for §15.3 item 3:**
  > **Local exemption (unchanged legacy rule).** For a *public* client with *no additional headers*, the transport check is exactly today's: it applies to authenticated requests, `/register` and (Kotlin) `/identity/rotate-key`, and the existing `prefer_https` + `allow_local_http_auth` local-address exemption applies to all of them, including `health`/`stats` with `authenticated=True`. The exemption never applies to a private client, to `/enroll`, or to any request from a client with additional headers configured. For those, only `transport_policy = "allow_http"` permits HTTP.
- **Also in §15.3 item 1:** replace "Every request from a private client" with "Every application request from a private client (transport probes excluded, §15.7)". Without that change, a private client could not probe an `http:` URL, which conflicts with §15.7.
- **Acceptance tests:**
  - A legacy-default Python and Kotlin client against `http://127.0.0.1` can register, rotate and authenticate (unchanged).
  - The same client with one additional header is refused before connecting.
  - A private client on `127.0.0.1` without `allow_http` is refused.
  - `probe_transport` from a private client on `http:` runs credentialless.

### N-03: HTTP 503 from `/enroll` does not prove the invitation was unused

- **Severity:** Medium
- **Affected sections:** §9.5 (503 bullet), §15.6 (transport-failure and 503 bullets), §18.6 (enrollment bullet), §8.4.
- **Evidence:** Source and protocol analysis (§4.5). Not experimentally reproduced: no proxy was run. High confidence.
- **Consequences:** After a proxy-generated 503 that followed a commit, a client or application tells the user the invitation is still valid. The retry then returns 404 and an orphan node exists, which undermines operator trust in the error model.
- **Replacement text for §15.6** (the 503 and transport bullets):
  > **Outcome classification for `enroll`:**
  > - **Success.** A 2xx response with a complete, valid `RegisterResponse` body.
  > - **Not enrolled.** Any 4xx. If the response came from ARQS, this request did not consume the invitation. The library makes no claim about a 4xx from an intermediary.
  > - **`ARQSEnrollmentOutcomeUnknownError`.** Everything else after request bytes may have been sent: any 5xx (including 503, whose origin cannot be authenticated); connection loss; timeout; truncated, malformed, schema-invalid or oversized 2xx bodies. The error carries the HTTP status when there was one. Its message states that the invitation may have been consumed, and that an *explicit* retry with the same invitation is safe because at most one node can ever be created. A success means no orphan exists from the earlier attempt. A 404 means the administrator should check `invitations list` / `nodes list --admission admitted` for an orphan.
  > - Failures positively known to occur before sending (DNS, connection refused, TLS handshake or certificate failure, local validation) are ordinary errors.
  > - **Kotlin:** coroutine cancellation after dispatch propagates as `CancellationException`, and its outcome is unknown; this is documented.
  >
  > There is never an automatic retry.
- **Server side:** keep the §9.5 503 (it is useful in local logs). In §9.5, delete "Its invitation is unconsumed" as a *client-visible* guarantee, or reword it as a statement about server behaviour only.
- **Acceptance tests:** Use a fixture proxy that forwards, waits for ARQS's commit, then returns 503. The client raises the outcome-unknown error with `status=503`. An explicit retry returns 404, and the orphan is visible through `redeemed_node_id`. Truncated and malformed 2xx responses also raise the outcome-unknown error.

### N-01: The enrollment limiter's counting rule is contradictory

- **Severity:** Low
- **Affected sections:** §7.5 (normative invariant), §8.3 step 1, §12, §18.5
- **Evidence:** Textual. High confidence.
- **Replacement text for the §7.5 invariant:**
  > Every `POST /enroll` request in private mode is first counted against its source's per-IP window. If the per-IP budget is exhausted, the request is denied and does not touch the global budget. Otherwise it must take one global token; if none remains, it is denied. Only a request holding a global token proceeds to header parsing, secret read, verification or lookup. Consequently, every invitation guess that reaches verification has consumed a global token, whatever its outcome (malformed, wrong, expired, valid). Both counters are updated synchronously on the event loop, so check-and-increment is atomic. With fixed windows, guesses against an invitation of lifetime T are bounded by (⌈T/W⌉ + 1)·B.
- In §7.5's table, mark the figures as long-run figures and add the boundary bound. §8.3 and §18.5 need no change.

### N-04: A two-query long-poll check can return deliveries committed after withdrawal

- **Severity:** Low
- **Affected sections:** §9.8 item 3, §20 (§9.8 criterion), §18.3 (revalidation races)
- **Evidence:** V3, experimentally verified.
- **Consequences:** The window is microseconds wide and can only expose packets that were enqueued by sends already in flight. Still, the specification as written lets an implementation choose a form that breaks its own "no delivery after withdrawal is observed" property.
- **Replacement text for §9.8 item 3:**
  > Each fetch iteration MUST evaluate authorization and read deliveries in **one read snapshot**: either one statement (`FROM nodes LEFT JOIN deliveries … WHERE nodes.node_id = :id AND <status, admission, hash predicates>`, where zero rows means unauthorised and a row with NULL delivery columns means authorised and empty), or both statements inside an explicit read transaction (`BEGIN` … `COMMIT`) on one connection. Two autocommit statements are not compliant. The linearization point of each iteration is that snapshot. Blacklist membership is checked against the process's static configuration.
- **Acceptance test:** Inject a hook between the authorization read and the delivery read that commits a withdrawal and a new delivery. The poll returns the generic 404 or the pre-withdrawal set, and never the new delivery.

### N-06: `/enroll` with a query string bypasses the enrollment checks

- **Severity:** Low
- **Affected sections:** §9.1 steps 3–5, §8.1 (credentials accepted), §8.3 step 1, §7.5 invariant
- **Evidence:** Textual. §9.1 step 3 matches only `POST /enroll` with no query string, and everything else falls through to node authentication (step 5). FastAPI routes `POST /enroll?x=1` to the `/enroll` handler.
- **Consequences:** An admitted node holding an invitation could submit enrollments through ordinary authentication. That bypasses the global budget (KDF-bounded instead, roughly 8 concurrent at about 125 ms each, around 64 per second) and the rule that a node key never accompanies enrollment. Guessing success stays negligible (about 1.4 × 10⁻⁸ per 10-minute invitation), but two normative invariants are broken.
- **Correction:**
  > (a) In private mode, every request whose decoded path (`scope["path"]`, the same value the router matches) is `/enroll` takes the enrollment branch: `POST` without a query string runs §8.3, and every other method or query variant receives the generic 404 with no node authentication.
  > (b) The `/enroll` handler MUST return the generic 404 unless the gate-set enrollment state is present, and MUST ignore any principal.
- **Acceptance test:** An admitted node key plus a valid invitation on `POST /enroll?x=1`, `POST /enroll/`, `PUT /enroll` and `POST /%65nroll` all receive the generic 404, with no node created and no change to the invitation.

### N-07: The KDF bound mixes asynchronous and synchronous contexts

- **Severity:** Low
- **Affected sections:** §9.5, §8.3 step 3
- **Problem.** The gate is asynchronous, while `/enroll`, like the existing routes, would naturally be a synchronous `def` running in the AnyIO thread pool. A single "process-wide semaphore" acquired *inside* worker threads makes waiting requests occupy pool threads for up to 10 seconds. That defeats the stated goal of keeping KDF work from exhausting the 40-thread pool.
- **Correction:**
  > Use one `anyio.CapacityLimiter(min(8, max(1, os.cpu_count())))` and run every PBKDF2 operation (gate verification and `/enroll` hashing) as `anyio.to_thread.run_sync(fn, limiter=kdf_limiter)` from async code, under `anyio.fail_after(10)` for the permit wait. Waiting then happens on the event loop, not in pool threads. `/enroll` is an `async def` handler that performs the KDF this way, then runs its database transaction through `run_in_threadpool`.
- **Acceptance test:** Under saturation, the AnyIO default limiter's borrowed-token count never exceeds the KDF bound plus the in-flight database work.

### N-08: Concurrent first start on a fresh database can fail before `busy_timeout` applies

- **Severity:** Low
- **Affected sections:** §5.2 ("Concurrent runs … serialise on `BEGIN IMMEDIATE` and the configured `busy_timeout`"), §18.1
- **Evidence:** Observed once, incidentally. Two server processes started at the same moment on a new database file; the second failed with `database is locked` at `PRAGMA journal_mode=WAL` (`db.py:28`). `db.py:23-31` sets `busy_timeout` *after* `journal_mode`, so switching to WAL on a fresh file runs with no timeout. Not reproduced systematically.
- **Consequences:** The process fails closed with a startup error, and a restart succeeds. The impact is a confusing first start, typically from the server and CLI starting together on a fresh volume.
- **Correction:** In the Stage B connection hook, set `busy_timeout` first. Include a fresh-database case in the §18.1 concurrent-migration test.

### Informational

- **I-1. Advisory lock with `--workers N`.** Extra private workers fail the `flock` and exit. Uvicorn 0.34's supervisor may keep restarting them, producing log noise while one worker serves. Document that `--workers` must not be used; do not engineer around it. `fcntl` also limits private mode to POSIX hosts, which matches the Docker/Linux deployment target.
- **I-2. Persisting the client profile is delegated to applications (§15.9).** A private identity reloaded into a client constructed without `private_server` silently gets public transport rules. This is acceptable and consistent with the library/application split, but the §15.9 text should mention it explicitly as an application obligation.
- **I-3. Python and Kotlin local exemptions differ.** Python's exemption (`is_private`) is broader than Kotlin's (site-local): it includes documentation and benchmark ranges. This is pre-existing. N-02 keeps legacy behaviour unchanged, so it need not be fixed in this release. Correct the §3 description.
- **I-4. A 403 on a duplicate retry to a withdrawn destination (§10).** AppKit's outbox classifies this 403 as permanent, although the original packet remains queued. The specification already documents this. It is noted only because AppKit stays public-only in this release.

---

## 6. Review of the revision agent's judgment calls

| Decision | Assessment |
| --- | --- |
| Public-mode duplicate API-key headers retained | Reasonable. No shipped client sends duplicates, and private mode denies them. |
| `enable` reverses `revoke` | Reasonable limitation. It is documented, and the compromised-device procedure avoids it. |
| Public long polls unchanged | Reasonable. Changing them would alter public behaviour, and nothing in this feature requires it. |
| Server must start before the first invitation | Reasonable. It keeps the CLI from ever transitioning the mode, and the cost is one start. |
| Latch plus `ARQS_EXPECTED_ACCESS_MODE` | Sound, and it closes the fresh-database gap as far as possible. |
| Single-process advisory lock in private mode | Sound; see I-1. |
| Secret initialisation and rotation | Sound. No-clobber creation, a running server never regenerates, and `secret_id` invalidation is consistent across CLI and server. |
| Public→private migration and bulk approval | Sound. The displayed-set update with `--expect-count` removes the time-of-check/time-of-use gap. |
| Reusing existing destination and link-redemption errors | Sound. Nothing new is disclosed. The insertion point after the claim, with rollback, keeps the code active. |
| Mandatory client scope limited to Python and Kotlin | Appropriate. |

**Genuine blockers:** only the corrections in §7. Everything else listed above is a reasonable limitation.

---

## 7. Mandatory specification corrections

Each is a text change to Draft 2. None is architectural.

1. **N-05:** require `--no-proxy-headers` (Dockerfile CMD and documentation), add private-mode rewrite detection, and add the matching tests and release-note entry.
2. **N-02:** replace §15.3 item 3 with the legacy-unchanged wording, and exclude probes in item 1.
3. **N-03:** replace the enrollment outcome classification in §15.6, reword the §9.5 503 note, and add the proxy-after-commit test.
4. **N-01:** replace the §7.5 invariant text and annotate the table with the boundary bound.
5. **N-04:** require a single snapshot per long-poll iteration (§9.8 item 3), and add the injected-commit test.
6. **N-06:** route every `/enroll` path variant to the enrollment branch or the generic 404, and have the handler require the gate state.

## 8. Optional improvements and deferred items

- **N-07** (KDF limiter mechanism) and **N-08** (pragma order) can be settled at the start of Stage C and Stage B respectively. Writing them into the specification now is recommended but not blocking.
- **I-1 to I-4:** documentation-level notes.
- **Correctly deferred:**
  - public-mode long-poll recheck;
  - terminal `revoke`;
  - public duplicate-header rejection;
  - multi-worker support;
  - consumer upgrades;
  - public-relay hardening.

---

## 9. Validation performed

All work ran in a session scratch directory with temporary configurations, databases and loopback ports. Every server was stopped afterwards, and the repository was left unchanged.

| # | What | Result |
| --- | --- | --- |
| V1 | Source re-read: `auth.py:110-125` precedence, `main.py:338-345` rotation keeps `key_id`, `db.py:23-31` pragma order, Draft 2 §3 line anchors (spot checks of `config.py:87, 104, 107`; `db.py:28-29, 55`; `inbox_notifier.py:29`) | Consistent with Draft 2. The original audit anchors were cumulative (§2.1). |
| V2 | Two disposable servers on the same temporary DB, ports 18941 (Uvicorn defaults) and 18942 (`--no-proxy-headers`), with `trusted_proxies=["127.0.0.1"]`. Sent `X-Forwarded-For`: `6.6.6.6, 9.9.9.9`, `6.6.6.6`, `not-an-ip`. Inspected Uvicorn 0.34.0 `config.py`, `main.py`, `middleware/proxy_headers.py`. | Defaults: `direct_peer_ip` was rewritten to `9.9.9.9` / `6.6.6.6` / `not-an-ip`, always with port 0. Without proxy headers: `direct_peer_ip=127.0.0.1` with a real port, and the effective IP was `6.6.6.6`, the left-most entry (confirming F-04). |
| V3 | Snapshot test: SQLAlchemy session on pysqlite in WAL mode. An authorization read, then a concurrent withdrawal and new delivery, then a delivery read. Repeated with explicit `BEGIN`, and with a single `LEFT JOIN` statement. | Implicit: auth saw `admitted=1`, deliveries saw 2 (including the post-withdrawal one), and a re-read saw `admitted=0`. Explicit `BEGIN`: a consistent snapshot. Single statement: correct in both states. |
| V4 | Legacy Python client (`apis/arqs_api.py`, defaults) against the disposable server at `http://127.0.0.1`, plus `ipaddress` checks | `register`, `rotate_key` and `health` all OK over local HTTP. `http://1.1.1.1` registration was refused before connecting. `203.0.113.5` and `198.51.100.1` count as "local" (`is_private=True`). |
| V5 | DDL atomicity: fault injected after the `ALTER` and after the latch `INSERT`, with and without `BEGIN IMMEDIATE`. Then 8 concurrent migrations of one old DB, then a re-run. | Without `BEGIN`: the column persisted, and the latch table existed with no row. With `BEGIN IMMEDIATE`: schema untouched at both fault points. Concurrent runs: 8/8 OK with the correct final schema. Re-run idempotent. |
| V6 | `python3 -m pytest -p no:cacheprovider -q tests/http_client_hardening/test_acceptance_corrections.py tests/http_client_hardening/test_hardened_python.py tests/test_arqs_conventions.py tests/test_appkit.py` | **41 passed** (the baseline is unchanged). |
| — | Incidental: concurrent first start of two servers on a fresh DB | One `database is locked` failure at `PRAGMA journal_mode=WAL` (N-08). |

**Not executed:**

- Kotlin builds and tests: not needed, as no Kotlin behaviour was in question. The original audit's `./gradlew test` passed.
- The localhost API suite.
- The admin-CLI suite: it writes under `arqs-server/data/`, which is not authorized.
- The Docker downtime suite.
- Any Docker, real reverse-proxy or Cloudflare run.
- A proxy-after-commit reproduction for N-03.
- A systematic reproduction of N-08.

## 10. Recommendation

**GO, after the six mandatory corrections in §7 are written into the plan.** They touch §7.5, §9.1, §9.5, §9.8, §11, §15.3 and §15.6, plus the matching §18 tests and the Dockerfile CMD requirement. All are local text changes and none alters an owner decision. No further independent audit cycle is needed for them; the Stage A reviewer can confirm them against this report. Stages B–E may then proceed as Draft 2 specifies.
