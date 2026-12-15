# Independent Audit: ARQS Private Server Access Feature Plan

**Audited document:** `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN.md` (491 lines, SHA-256 `31b56e4f19919d9d53bd0e455a7c5ee9f1f4ebdda19e352a21690fa3ee0ea5ed`)
**Audit date:** 2026-12-09
**Audit type:** Pre-implementation design and repository-compatibility audit. No implementation was performed. The repository, the plan, and all tests were left unmodified.

---

## 1. Executive assessment

**Verdict: Ready after minor corrections.** Implementation should not start until the mandatory corrections in §8.1 have been made to the plan. All of them are changes to the plan's text. None requires a different architecture.

The core architecture is sound and fits ARQS well:

- a static `public|private` mode;
- one pre-routing admission gate;
- a per-node admission flag;
- a dedicated table of short-lived, single-use invitations claimed atomically together with node creation;
- additional HTTP headers on the client side, independent of native private mode.

The plan does not create a second messaging protocol, a second permanent credential, or new server responsibilities at the application layer. Its threat model is mostly accurate. Its baseline claims about the repository were verified: blob hashes, no server source changes since `v0.1.9`, the PBKDF2 parameters, the link-code claim pattern, and the client hardening features.

The most consequential findings:

1. **F-01 (High). Private mode can fail open to public mode.** The plan keeps the existing config loader's behaviour: an absent `[access]` section means public. It also keeps silent ignoring of unknown sections and keys, and silent defaults when the config file is missing. A misspelled section, a wrong `ARQS_CONFIG` path, or editing `config.toml` while the deploy overlay mounts `config.deploy.toml` would bring a private server up as an open-registration public server with no warning. This was verified experimentally. The plan's "never fall back silently to public" rule covers only *invalid* values, not *absent* ones.
2. **F-02 (Medium). Invitation enrollment on the existing `POST /register` path** forces a weaker workaround: a response confirmation header, plus documented orphan nodes when a new client enrolls against an old server. A distinct enrollment path, which old and public servers simply 404, removes the orphan case, the confirmation header, and the special public-mode rejection rule.
3. **F-03 (Medium). The plan defers decisions that the repository already settles.** These are worker topology, migration mechanism, transaction ordering, credential-extraction policy, and revocation linearization. Its acceptance criteria then refer to "documented guarantees" that it never defines. An independent implementer would have to make several architectural decisions on their own. This audit supplies concrete resolutions.
4. **F-04 (Medium). The effective client IP can be spoofed behind common proxies.** The existing `get_client_ip` takes the left-most `X-Forwarded-For` entry. Cloudflare and nginx both *append* to that header, so a client can choose its own effective IP (verified). This undermines the plan's per-IP invitation limits and private-mode IP denial. The plan describes this code as respecting trusted proxies without noting the flaw.
5. **F-05 / F-06 (Medium). Client credential rules are underspecified in ways that would break or weaken real deployments.** Reserving `Authorization` entirely, and rejecting "conflicting" credential headers, would break common Basic-auth reverse proxies. In the Python client, the HTTPS gate applies only to authenticated calls and `/register`. `health()` and `stats()` cannot authenticate. `base_url` is a mutable attribute, so credentials are not bound to a server.

The plan also over-engineers several areas: a versioned migration framework, a cross-worker shared rate limiter, a ceremonial lifecycle for the HMAC secret, bounded tombstones, a mandatory server stop for bulk approval, and a confirmation header. §7 identifies a materially simpler and equally safe version of each.

**Findings by severity:** Critical 0 · High 1 · Medium 5 · Low 4 · Informational 4.

---

## 2. Audit baseline

| Item | Value |
| --- | --- |
| Branch | `main` |
| Commit | `4128f68688acd1dc5852352e4cb69fdfcedbb8a1` ("Harden ARQS HTTP clients and release Kotlin transport 0.1.1") |
| Working tree at start | Modified: `adapters/arqs_discord_appkit_bot.py`, `tests/test_discord_adapter_reactions.py`. Untracked: `adapters/{discord_over_2001,over_limit,under_limit}.txt`, `clients/arqs_notify_plan.md`, `clients/notifiers/arqs_notify_lite/*` (7 files), `docs/`, `tests/test_arqs_notify_lite.py`. Unchanged at the end of the audit. The only file added is this report. |
| Plan hash | SHA-256 above; unchanged at the end of the audit |
| Server baseline claim | Verified. `git diff 373aa15 HEAD -- arqs-server/app` is empty, and `373aa15..HEAD` has 10 commits. |
| Client blob claims | Verified. `apis/arqs_api.py` = `ff000c0e…`; `ARQSClient.kt` = `69dc887c…` |
| Server runtime | Python 3.12.3, FastAPI 0.115.12, Starlette 0.46.2, SQLAlchemy 2.0.40, Uvicorn 0.34.0 (the existing `arqs-server/venv`, used read-only, with `PYTHONDONTWRITEBYTECODE=1`) |
| Host | Linux 6.17, 16 cores, JDK 21.0.13 |

**Components inspected:** all of `arqs-server/app/*.py`; `config*.toml`; Dockerfile and Compose files; `ARQS-SERVER.md` (relevant sections); `apis/arqs_api.py`; `apis/kotlin/src/main/kotlin/us/voidpoint/arqs/ARQSClient.kt`; AppKit `app.py` and `outbox.py`; the GUI transport-selection code; the notifier tools (`arqs_notify.py`, `arqs_notify_private.py`); and the `tests/http_client_hardening` README.

**Validation performed** (all in temporary scratch directories; nothing written into the repository or the protected server directory):

| # | Experiment / test | Result |
| --- | --- | --- |
| V1 | Disposable server with a temporary config and DB on 127.0.0.1:18931; baseline error surface | Unknown route returns 404 JSON. Malformed `POST /register` returns 422 with parser detail. `GET /register` returns 405 with `allow: POST`. `POST /register/` returns 307 with a `location` header. `OPTIONS` returns 405 plus `allow`. `/docs` and `/openapi.json` return 200. Missing or invalid key returns 401 with distinct `detail` text. Responses carry `server: uvicorn`. |
| V2 | Authentication timing (V1 server) | Valid key ≈ 126–131 ms. Known `key_id` with a wrong secret ≈ 123–127 ms. Random `key_id` ≈ 1.5–2 ms. One PBKDF2 (390k iterations) costs about 125 ms of CPU per authenticated request. |
| V3 | `X-Forwarded-For: 6.6.6.6, 127.0.0.1` sent through a trusted proxy (127.0.0.1) | Logged `effective_client_ip=6.6.6.6`: the left-most, client-controlled value. |
| V4 | Duplicate `X-ARQS-API-Key` headers; `X-ARQS-API-Key` together with `Authorization: Basic` | The first duplicate wins (bad then good gives 401; good then bad gives 200). A Basic `Authorization` header is ignored when the ARQS header is present (200). |
| V5 | Config loader: `[acess] mode="private"`, `stats_mod="off"`, a missing config file, and `long_poll_max_seconds="30"` | All load silently. The typo leaves `stats_mode=public`. A missing file falls back to built-in defaults. The string value is accepted untyped. |
| V6 | Invitation-claim race: 16 OS processes on one SQLite WAL DB using the server's pragmas. Conditional `UPDATE … WHERE verifier AND state='active' AND expires_at > now` as the first DML, then INSERT node and endpoint, then commit. Both "update-first" and "select-then-update" orderings; 3 runs each. | Every run: exactly 1 winner, 15 clean losers (`rowcount=0`), 0 lock errors, 1 node and 1 endpoint. |
| V7 | Pre-routing gate prototype (scratch FastAPI app with `@app.middleware("http")` and the KDF offloaded via `run_in_threadpool`) | Unauthenticated `GET /nope`, `/docs`, `/openapi.json`, `GET /register`, `POST /register/`, `OPTIONS`, `HEAD`, and malformed `POST` all returned the same 404 (no `allow`, no `location`). Authenticated requests reached routes, a principal passed via `request.state` was visible to dependencies, and there was exactly one KDF per request. |
| V8 | Throughput of unauthenticated 404s (V1 server, 8 keep-alive connections, 5 s) | 3,691 req/s (single worker; client on the same host). |
| V9 | `python3 -m pytest -p no:cacheprovider -q tests/http_client_hardening/test_acceptance_corrections.py tests/http_client_hardening/test_hardened_python.py tests/test_arqs_conventions.py tests/test_appkit.py` | **41 passed** in 2.33 s |
| V10 | `apis/kotlin`: `./gradlew test --no-daemon -q` (deterministic mock HTTP tests) | **Exit 0.** The `--offline` attempt failed because the Kotlin Gradle plugin was missing from the local cache. The passing run downloaded build dependencies only. |
| V11 | `ipaddress.ip_address('100.64.0.1').is_private` | `False`. Tailscale CGNAT addresses are not covered by the Python local-HTTP exemption. |

**Not run, and why:**

- The localhost API suite: it needs a dedicated server and is out of scope.
- The admin CLI pytest suite: it writes beneath `arqs-server/data/`, which this task did not authorize.
- The Docker downtime suite: it is destructive.
- Kotlin `integrationTest` and `liveTest`, and the Android checks: not needed to evaluate the plan.
- Any real Cloudflare deployment.

Every finding marked "source-derived" comes from reading code, not from executing it.

---

## 3. Findings

### F-01: Private mode can fail open to public through absent, misspelled or misrouted configuration

- **Severity:** High
- **Plan sections:** §2 (bullet 1), §4.1, §5.4, §12.1, §14 ("fail-closed")
- **Repository:** `arqs-server/app/config.py:256-259` (`_overlay_dataclass` silently ignores unknown keys), `:273-298` (`load_config`: unknown sections ignored; a missing file means defaults, `:276`); `docker-compose.yml` mounts `./config.toml`, while `docker-compose.deploy.yml` mounts `./config.deploy.toml` over the same path; the `Dockerfile` bakes `config.example.toml` into `/app/config.toml`.
- **Problem.** The plan requires "absent section retains public behavior" and "never fall back silently to public mode", but it applies the second rule only to *invalid* values. With the current loader, each of the following silently produces a public server:
  - `[acess]` or `[Access]` instead of `[access]`;
  - `mod = "private"` instead of `mode`;
  - `ARQS_CONFIG` pointing at a nonexistent file;
  - editing `config.toml` while the deployment runs the deploy overlay that mounts `config.deploy.toml`;
  - a rebuilt image whose baked example config is used because a mount failed.
- **Evidence.** V5, verified: typos and a missing file load with no diagnostic.
- **Consequences.** The server accepts open registration and serves `/health` (and any `/stats`) anonymously. The feature's central guarantee ("unauthorized parties must not be able to register nodes … simply because they know its URL") is lost without notice. Existing nodes' inboxes stay protected by their API keys, so this is not a data-disclosure failure, which is why it is High rather than Critical.
- **Recommended correction.** Add a persistent **access-mode latch** in the database. This also resolves several §5.4 ambiguities:
  1. A one-row table (for example `server_access_state(id=1, mode, changed_at)`) records the last *effective* mode a server started with.
  2. If the latch says `private`, startup **MUST refuse** unless the config contains an explicit `[access] mode = ...` value. If that value is `public`, the server performs the private-to-public transition: it purges invitations, updates the latch, and logs a prominent warning. An absent section is never accepted as a transition away from private.
  3. Unknown keys inside `[access]` **MUST** be rejected, which upgrades the plan's "consider rejecting". Unknown *top-level* sections **SHOULD** be logged as warnings. Rejecting them would break legacy configs.
  4. The server **MUST** log the effective access mode at startup. The local `health` CLI command **MUST** report it.
  5. The CLI reads the latch and **MUST** refuse to create invitations when the latch is not `private`. This resolves the CLI/server config-mismatch problem in §4.1 and §5.4 without a "distributed configuration protocol".

  Databases that have never run in private mode keep today's behaviour, so backward compatibility is unaffected. Downgrading to old server code still cannot be prevented and must stay documented.
- **Validation / acceptance test.** Start in private mode, then restart with each of the following: no `[access]`, `[acess]`, `mod=`, a missing config file, and the wrong compose overlay. Each must refuse to start with a local diagnostic. An explicit `mode="public"` must start, purge invitations, and log the transition.
- **Confidence:** High. The loader behaviour was experimentally verified. The latch design is a recommendation.

### F-02: Enrolling on `POST /register` creates an unfixable legacy-orphan case; a distinct enrollment path removes it

- **Severity:** Medium
- **Plan sections:** §4.2 (paragraph 2), §6.4, §8.3 (paragraph 2), §11 (last row), §15
- **Repository:** `arqs-server/app/main.py:307-335` (old and new `register` ignore unknown headers); `apis/arqs_api.py:433-445`; `ARQSClient.kt:130-135`
- **Problem.** The plan keeps invitation enrollment on `POST /register` and selects it with the `X-ARQS-Server-Invitation` header. An old server, or a mistyped public URL, ignores that header and creates a public node, returning its API key. The plan compensates in three ways:
  1. a response confirmation header (`X-ARQS-Registration-Mode`);
  2. a rule that clients must discard identities returned without that header, leaving an orphan node behind;
  3. a special rule that new *public* servers reject the header.

  The plan itself says the marker "is a practical safeguard, not a prevention of every legacy-side orphan".
- **Evidence.** Source-derived. FastAPI ignores undeclared headers, and the v0.1.9 `register` has no header parameters.
- **Consequences.** Each misdirected enrollment creates real server state that the operator must clean up. As F-09 shows, the local CLI cannot delete nodes. The design also adds two new protocol elements and an extra public-mode rule.
- **Recommended correction (needs a project-owner decision).** Serve invitation enrollment only from a **distinct path that exists only in private mode**, for example `POST /register/invited` or `POST /enroll`, with the same JSON body and response schema and the invitation in the same request header. Then:
  - old servers, and new servers in public mode, return their ordinary 404, so no state is created;
  - in private mode, `POST /register` is always the generic 404;
  - the confirmation header, the client marker check, and the public-mode header-rejection rule are all deleted.

  The product requirements do not mandate the path. The requirement "Successful private enrollment produces an ordinary ARQS node identity" is still met.

  Proposed replacement wording for §6.4: *"Private enrollment uses `POST <enroll-path>` with the `RegisterRequest` body and returns the `RegisterResponse` body with HTTP 200. The path is routed only when `access.mode = private`. `POST /register` is never an invitation path. Clients performing invitation enrollment MUST NOT call `/register`."*
- **Validation.** Send the new client's enrollment request to (a) a v0.1.9 server, (b) a new public server, and (c) a new private server with an invalid invitation. In all three, the `nodes` row count is unchanged and the response is 404.
- **Confidence:** High.

### F-03: The plan defers decisions the repository already settles, and its acceptance criteria are circular

- **Severity:** Medium
- **Plan sections:** §1.1, §5.2, §6.5, §7.1, §7.3, §7.4, §13 Stage A, §14, §15
- **Repository:** `Dockerfile` CMD (a single uvicorn process with no `--workers`); `inbox_notifier.py:274-283` ("InboxNotifier cannot span multiple event loops"; process-local wakeups); `admin_services.py:295-451` (an idempotent, additive DDL convention using `PRAGMA table_info` and `ALTER TABLE … ADD COLUMN`, with no schema version table); `db.py:353-356`; `main.py:198-211` (observability authenticates via `cfg.server.api_key_header`) compared with `auth.py:110-111` (hard-coded aliases); V6; V7.
- **Problem.** Stage A leaves at least eight architectural items open: config, header and CLI names; the storage and migration mechanism; supported worker topology; limiter design; long-poll and revocation linearization; routing on unadmitted destinations; confirmation-header behaviour; and the API-key-header policy. Many sections hedge with "consider", "prefer", "if necessary", "equivalent", or "if a different design is chosen", inside text that is otherwise normative. Acceptance criteria (§14, bullet 8) rely on "documented revocation guarantees" that the plan never states. Two implementers could produce incompatible results and both claim compliance.
- **Resolutions that the evidence supports** (proposed as normative text):
  1. **Topology.** Private mode supports exactly one server process with one event loop, which is what ships today. The rate limiter is an in-memory structure with bounded buckets, and resetting on restart is acceptable (see F-07). Multi-worker deployment is unsupported in both modes already, because long-poll wakeups are process-local. Delete the shared-limiter requirement.
  2. **Migration.** Extend the existing idempotent, additive pattern and run it in `init_db()`, which both server startup and the CLI callback already call before any ORM use:
     - `ALTER TABLE nodes ADD COLUMN private_admitted INTEGER NOT NULL DEFAULT 0`, guarded by `PRAGMA table_info`;
     - `CREATE TABLE IF NOT EXISTS server_invitations …` plus its indexes;
     - the F-01 latch table.

     All of this runs in one transaction, which SQLite supports for these statements. No version framework is needed. The ORM `Node` model gains the column, so the migration must complete before any `select(Node)`; otherwise an old DB raises "no such column".
  3. **Transaction ordering** (verified by V6 under the current pysqlite implicit-BEGIN behaviour):
     1. Generate and hash the new API key (about 125 ms, V2) *before* the first DML.
     2. Issue the conditional claim `UPDATE` as the first DML statement, requiring `rowcount == 1`.
     3. INSERT the node with `private_admitted=1`, then the default endpoint.
     4. COMMIT.

     The write lock is held for milliseconds. `BEGIN IMMEDIATE` is not needed. The read-to-write upgrade race described in §6.5 does not arise when no SELECT follows a BEGIN. Add a regression test so that changing the driver's isolation mode is caught.
  4. **Credential extraction.** The gate uses exactly `auth._extract_api_key` precedence (see F-05). `server.api_key_header` is ignored for node authentication, as it effectively is today for every route except observability. Private-mode observability uses the same extractor. All shipped configs set the default value, so nothing changes in public mode.
  5. **Revocation linearization (the guarantee itself).** A route's dependency re-reads `status` and `private_admitted` for the authenticated `node_id` in the route's own DB session at the start of the route. Any request whose check runs after a withdrawal commits is denied. A request already past that check may complete. Requests that do not consult the DB again after their check are not blocked mid-flight.
  6. **Long poll.** See F-12. The check is folded into each fetch, so the worst-case denial delay is one wake-or-timeout cycle, and no delivery is returned after a fetch that observes withdrawal.
  7. **Unadmitted destinations.** Adopt the §5.5 recommendation by extending the existing check (`main.py:688-690`, `dest_node.status != "active"`) to include `private_admitted` in private mode, reusing the existing 403 "destination node not active" message so nothing new is disclosed. For link redemption, an unadmitted code-owner maps to the existing 409 "source endpoint unavailable".
  8. **Confirmation header.** Removed under F-02.

  The plan is also hard to execute at 491 dense lines. Split it into a short normative specification (MUST / MUST NOT, plus the exact config, path, header, and CLI names), and move rationale and examples to an appendix.
- **Validation.** Stage A sign-off is a checklist: each item above has a single decision recorded in the plan, not in a later implementation report.
- **Confidence:** High for items 1–4, which were verified or are directly visible in the source. Items 5–7 are design recommendations.

### F-04: The effective client IP is spoofable behind proxies that append `X-Forwarded-For`

- **Severity:** Medium (the defect exists today; this feature makes it security-relevant)
- **Plan sections:** §3 (auth.py bullet), §7.1 (paragraph 3), §7.4, §10.2, §12.4
- **Repository:** `arqs-server/app/auth.py:76-107`. Line 105 returns `raw.split(",", 1)[0]`, the left-most entry. Default `trusted_forwarded_headers = ["x-forwarded-for", "x-real-ip"]` (`config.py:222`).
- **Problem.** nginx (`$proxy_add_x_forwarded_for`) and Cloudflare both append the observed client address to any client-supplied `X-Forwarded-For` header. ARQS trusts the left-most value, which is attacker-controlled. The plan says `get_client_ip` "respects the configured trusted proxies" and then builds per-IP invitation budgets and private-mode IP denial on top of it.
- **Evidence.** V3, verified: `effective_client_ip=6.6.6.6` for `X-Forwarded-For: 6.6.6.6, 127.0.0.1` sent through a trusted proxy.
- **Consequences.** Per-IP invitation limits can be bypassed from a single host. IP deny rules can be evaded behind such proxies. A deny rule could also be framed onto an innocent address. Because of the global budget (F-07) this does not break invitation security, but it voids the per-IP control and IP-policy guarantees.
- **Recommended correction (needs a project-owner decision on scope).**
  - (a) *Preferred, small, separate prerequisite fix:* parse `X-Forwarded-For` right to left, skipping trusted-proxy addresses, and return the first untrusted hop. This changes the effective IP only for deployments that currently rely on the spoofable value. It is a security fix and should be released with its own note.
  - (b) *Minimum:* the plan and `ARQS-SERVER.md` must state the left-most behaviour and require the operator either to configure a proxy that *overwrites* the header (nginx `proxy_set_header X-Forwarded-For $remote_addr`), or to use a single-value header such as `trusted_forwarded_headers = ["cf-connecting-ip"]` for Cloudflare.
  - Either way, document that trusting a Docker bridge gateway as a "proxy" can make every client trusted.
- **Validation.** Using a trusted proxy that appends, send a spoofed left-most value. The effective IP must equal the real hop, and the per-IP budget must not reset.
- **Confidence:** High (verified).

### F-05: The credential-conflict and `Authorization` reservation policy would break common authenticated reverse proxies

- **Severity:** Medium
- **Plan sections:** §7.1 (paragraph 3: "reject ambiguous duplicate or conflicting credential fields"), §8.4 (paragraph 2: "reserve `Authorization` entirely")
- **Repository:** `auth.py:120-125` (precedence: `X-ARQS-API-Key`, else `Authorization: Bearer`); `arqs_api.py:40-41, 920-927` and `ARQSClient.kt:34, 41-45` (the client sends the node key in `X-ARQS-API-Key` by default); V4.
- **Problem.** The requirements call for generic support of "authenticated reverse proxies", not just Cloudflare. nginx `auth_basic`, Caddy `basic_auth`, Traefik `basicAuth`, and many token proxies authenticate with `Authorization`, and many forward it unchanged. The plan's client rule forbids configuring `Authorization` as an additional header. Its server rule could reject `X-ARQS-API-Key` plus a forwarded `Authorization: Basic …` as a "conflict". Both rules would make these proxies unusable. Meanwhile, the case that really is ambiguous (duplicate `X-ARQS-API-Key` headers, where the first silently wins per V4) is not singled out.
- **Recommended correction (replacement wording).**
  - **Server, private mode:** *"The node credential is taken from `X-ARQS-API-Key` if present; otherwise from `Authorization` only if it is `Bearer arqs_…`. Any other `Authorization` value is ignored, as in public mode. More than one `X-ARQS-API-Key` field, or a comma-combined value, is denied with the generic 404."*
  - **Clients:** *"`Authorization` MAY be configured as an additional header when the client's `api_key_header` is `X-ARQS-API-Key` (the default), and MUST be rejected when `api_key_header` is `Authorization`."*

  Keep the other reserved names (`X-ARQS-API-Key`, the invitation header, `Host`, framing headers, `Content-Type`, `Accept`, `User-Agent`, and `X-Forwarded-*`/`Forwarded`), matched case-insensitively.
- **Validation.** Test a reverse proxy that requires Basic auth and forwards `Authorization`. Private enrollment and all node operations must succeed. Duplicate `X-ARQS-API-Key` headers must be denied.
- **Confidence:** High (current precedence verified in V4; proxy behaviour is well established).

### F-06: The client transport and credential-scope rules do not map onto the actual client gates

- **Severity:** Medium
- **Plan sections:** §8.1, §8.2, §8.4, §8.5, §12.5
- **Repository (Python):**
  - `apis/arqs_api.py:689`: the HTTPS check runs only when `require_auth or path == "/register"`.
  - `:592-609`: `health()` and `stats()` never send credentials and cannot be asked to.
  - `:364`: `base_url` is a plain, mutable public attribute, and the API key is not bound to it.
  - `:826-835, 891-902`: `prefer_https` exempts loopback, RFC 1918 and link-local addresses.
  - `:50-66`: `ARQSHTTPError.detail` and `.response_text` keep raw response bodies.
  - `:1004-1018`: trace headers are allowlisted, which is good.

  **Repository (Kotlin):**
  - `ARQSClient.kt:40`: `baseUrl` is immutable, which is good.
  - `:206-207`: `health` and `stats` take `authenticated`.
  - `:251` and `:349-354`: transport gate.
  - `:71` and `:104`: no redirects or connection retries, and a 503 `Retry-After` rewrite, all good.
  - `:274`: raw text is kept in `ARQSHTTPError`.
- **Problem.** The plan states sound goals. But an implementer extending the existing gate condition would send additional headers over cleartext on `health`, `stats` and transport-adjacent calls, because Python only checks authenticated calls and `/register`. A Python caller reassigning `client.base_url` would send configured upstream secrets to the new origin. The "explicit per-server HTTP override" is left to "prefer reusing `transport_policy` where … distinguishable". The Python and Kotlin `health`/`stats` APIs already differ.
- **Recommended correction (normative client rules):**
  1. A request is *secret-bearing* if it carries a node key, an invitation, or **any** configured additional header. Every secret-bearing request, and every request from a private-profile client, requires HTTPS unless `transport_policy == "allow_http"`. The local-address exemption of `prefer_https` (`allow_local_http_auth`) **does not** apply to these new credential classes. `allow_http` on a client bound to one origin *is* the explicit per-server override. (Tailscale `100.64/10` is not covered by the exemption anyway, per V11.)
  2. **Python origin binding:** when additional headers or a private profile are configured, record the normalized origin and base path at construction. `_request_json` **MUST** raise before sending if `self.base_url` no longer matches. Old callers that set neither option are unaffected.
  3. Add `authenticated: bool = False` to the Python `health()` and `stats()` methods, matching Kotlin. A private-profile client sends the node key on both, and fails locally if no key is set.
  4. Before constructing `ARQSHTTPError` and `ARQSProtocolError`, replace occurrences of the configured header values, the invitation, and the node key in `detail`, `response_text`, `response_json`, and `redirect_url`. Consumers persist these fields (see F-10).
  5. Probes stay credentialless. This is already true in both libraries (`arqs_api.py:774-824`, `ARQSClient.kt:234-241`). Keep a regression test for it.
  6. Registration with an invitation is never retried automatically. Preserve the Kotlin `retryOnConnectionFailure(false)` and 503 rewrite, and Python's lack of retries.
- **Validation.**
  - Python and Kotlin tests against an HTTP loopback listener that records bytes: with headers configured and `prefer_https`, no request (including `health`) reaches the listener.
  - Reassigning `client.base_url` raises before connecting.
  - A server that reflects header values in a 4xx body produces errors free of the secret.
- **Confidence:** High (source-derived; V11 verified).

### F-07: The invitation-guessing analysis is correct, but the security bound comes from the global budget, TTL and active cap, not per-IP limits

- **Severity:** Low
- **Plan sections:** §4.1, §6.1, §7.4
- **Problem.** The plan's arithmetic is correct: 36⁸ = 2,821,109,907,456 (≈ 41.36 bits), and 1,200 guesses give about 4.3 × 10⁻¹⁰. However, per-IP limits add nothing against distributed guessing, and per-IP identity is spoofable behind proxies (F-04). The design should therefore be stated in terms of the parameters that actually bound risk. With HMAC lookup, a guess is an indexed query, so unthrottled guessing is limited only by request throughput (V8: about 3,700 req/s on this host).

  P(success) ≈ G·A / 36⁸, where G is the number of guesses while invitations are valid and A is the number of active invitations:

  | Scenario | G | A | P(success) |
  | --- | --- | --- | --- |
  | Plan default: 120/min global, one 10-min invitation | 1.2 × 10³ | 1 | 4.3 × 10⁻¹⁰ |
  | Plan maxima: 32 invitations × 60 min, global limit enforced | 7.2 × 10³ | 32 | 8.2 × 10⁻⁸ |
  | Pathological: 32 × 60-min invitations kept active **all year**, global limit enforced | 6.3 × 10⁷ | 32 | 7.2 × 10⁻⁴ |
  | Global limit ineffective: one 10-min invitation at 3,700 req/s | 2.2 × 10⁶ | 1 | 7.9 × 10⁻⁷ |
  | Global limit ineffective, household use (12 × 10-min invitations/year) | 2.7 × 10⁷ | 1 | 9.4 × 10⁻⁶ per year |
  | Global limit ineffective, 32 × 60-min invitations active all year | 1.2 × 10¹¹ | 32 | ≈ 0.73 (expected ≈ 1.3 hits) |

  Conclusion: eight characters are adequate for realistic use even without throttling. The global budget is what keeps pathological configurations safe. A per-IP limit is useful only for fairness, so that one source cannot exhaust the global budget, and must not be relied on for security.
- **Recommended correction.**
  - State the invariant as normative: "the global invitation-attempt budget is enforced in-process before verifier lookup, and is the security control".
  - Keep per-IP limits as a fairness control, documented as best effort.
  - Optionally lower the `max_active_invitations` default to 8.
  - Rate-limited, malformed, and wrong-code attempts all count against the global budget.
  - Accepting that enrollment can be denied under attack is correct, as the plan already says.
- **Confidence:** High (arithmetic and V8 measurement).

### F-08: The lifecycle specified for the invitation verifier secret is heavier than the threat warrants

- **Severity:** Low
- **Plan sections:** §6.2 (paragraph 2), §12.2 (last bullet)
- **Problem.** The plan's analysis is right that unkeyed SHA-256 over 36⁸ codes offers no protection if the DB leaks: a single GPU enumerates the space in minutes. But the plan then requires a mounted secret with backup, fail-closed behaviour when missing, and an explicit recovery operation. The protected window is at most the maximum TTL (≤ 1 h). A DB-only leak already exposes every queued packet payload, which is stored in plaintext.
- **Recommended correction (needs a project-owner decision).** Keep HMAC-SHA256, but simplify the lifecycle. On first use, generate a 32-byte key file (mode 0600) at a configurable path, defaulting next to the DB. If the file is missing or unreadable, generate a new one and mark all outstanding invitations unusable. This is safe because invitations are ephemeral; log it locally. No backup requirement and no recovery command.

  Document that keeping the key next to the DB means volume backups contain both. Operators who want the separation configure a different path.

  The alternative (plain SHA-256 plus documented risk) is acceptable but saves almost nothing.
- **Confidence:** Medium-high.

### F-09: The local admin cannot delete nodes, and `enable` reverses `revoke`, yet the plan's procedures depend on both

- **Severity:** Low
- **Plan sections:** §5.1, §5.5, §6.6, §9.1 ("Lost/compromised device"), §10.1
- **Repository:** `admin_services.py:898-925` (`set_node_status`: `enable` sets `active` from any status, including `revoked`); `admin_cli.py` (no node-delete or key-reset command); `main.py:347-460` (only self-deletion via HTTP).
- **Problem.**
  - The lost-response procedure ("revoke/clean up the orphan") and the abandoned-node procedure ("use existing supported cleanup operations") have no deletion operation available. A blocked node cannot delete itself, by design.
  - "Revoke" is not terminal and does not change the node's key. An operator who later runs `enable` on a node revoked for a stolen key restores the thief's access. In private mode, the same applies if admission was left set.
- **Recommended correction.**
  - State the actual semantics in the plan and in `ADMIN_CLI.md`.
  - Either add a local `nodes delete NODE_ID` command, reusing the cascade logic of `delete_identity`, as an in-scope, local-only addition, or explicitly accept that orphan and withdrawn nodes persist and are harmless.
  - For compromised devices, recommend: withdraw admission *and* revoke; never re-enable; enroll a new identity.
- **Confidence:** High (source-derived).

### F-10: Repository consumers will mishandle private servers unless their adoption is scoped carefully

- **Severity:** Low (no mandatory compatibility break; these are adoption risks)
- **Plan sections:** §8.6, §9.1
- **Repository:**
  - `apis/appkit/app.py:401-404`: AppKit automatically calls `register()` whenever no identity is stored.
  - `apis/appkit/outbox.py:357-372`: every 404 is classified as permanent, and `exc.detail` (raw body for non-JSON responses) is stored in `last_error` and logged.
  - `clients/notifiers/arqs_notify_lite/arqs_notify_private.py`: an untracked file from other in-progress work. It walks hard-coded LAN HTTP URLs and registers automatically.
  - `clients/arqs_messages_gui.py:815-905`: remembered `allow_http` choices per server.
- **Consequences.**
  - Public behaviour is unaffected. Against a private server, AppKit initialization fails (safely) when no identity exists.
  - A withdrawn or upstream-blocked node's outbox entries fail permanently.
  - If an upstream proxy reflects request headers into an error page, the secret is persisted in outbox SQLite and in logs (see F-06 item 4).
  - A GUI `allow_http` choice remembered under public semantics would carry over to private credentials if F-06 item 1 makes `allow_http` the override.
- **Recommended correction.** Leave mandatory scope at the canonical libraries, which matches the plan. Any consumer that adopts private mode must:
  - never register automatically in a private profile (an invitation is required);
  - treat 404 from a previously working private profile as a configuration error, not "permanent packet failure", or at least not silently drop data;
  - store only sanitized errors;
  - ask again for an HTTP override for private profiles.

  Leave `arqs_notify_private.py` alone; it belongs to another task and is unrelated to server admission.
- **Confidence:** High (source-derived).

### F-11: Implementing the gate is feasible; three constraints must be explicit

- **Severity:** Informational
- **Plan sections:** §4.3, §7.1, §7.2
- **Evidence.** V7 verified the pattern: an `@app.middleware("http")` gate masks every framework-generated response (405 + `Allow`, 307 + `Location`, 422 parser detail, `/docs`, `/openapi.json`, `OPTIONS`, `HEAD`). A principal passed via `request.state` reaches dependencies. One KDF runs per request.
- **Constraints to state in the plan.**
  1. The existing middleware is `async` (`main.py:243`). PBKDF2 (about 125 ms, V2) **MUST** be offloaded with `run_in_threadpool`, which is the same thread pool the sync routes use. Bound concurrent KDF work (for example, a semaphore around the KDF) so that a flood of known-key-ID requests cannot starve routes.
  2. Any exception inside the gate **MUST** become the generic denial (or a fixed 503), not Starlette's default 500.
  3. Route dependencies **MUST** re-load the `Node` in the route's own session by `node_id` (needed for `rotate-key` and `delete` mutations and for the F-03 item 5 check). They must never trust a header or reuse an ORM object across sessions.
- **Confidence:** High (verified prototype).

### F-12: Long-poll revocation can be implemented with no extra queries

- **Severity:** Informational
- **Plan sections:** §7.3 (paragraph 2)
- **Repository:** `main.py:808-834` (authenticates once via `require_node_context`, then loops); `main.py:158-170` (`_fetch_inbox_deliveries` opens a fresh session for each fetch).
- **Observation.** The plan's requirement ("recheck … before fetching/returning deliveries") can be met by adding `JOIN nodes ON nodes.node_id = deliveries.destination_node_id WHERE nodes.status = 'active' AND (public OR nodes.private_admitted = 1) AND nodes.api_key_hash = :hash_at_auth` to the existing fetch query. No extra round-trips are needed.
  - Rotation does not change `key_id`: `main.py:341` calls `generate_api_key(node.key_id)`. Comparing the stored hash string captured at authentication therefore detects rotation without a KDF.
  - The worst-case delay before a withdrawn poll returns is one wake or timeout. `long_poll_max_seconds` defaults to 30 but has no upper bound in the admin CLI (`admin_services.py:262-270`), so document the bound as "≤ the configured long-poll maximum".
  - Applying the hash check in public mode as well would be a harmless hardening, but it is optional.
- **Confidence:** High (source-derived).

### F-13: Some residual fingerprinting cannot be avoided and should be documented

- **Severity:** Informational
- **Plan sections:** §7.2 (paragraph 3), §10.1
- **Evidence.**
  - V1: every response carries `server: uvicorn`, and h11/httptools return their own 400 for malformed HTTP.
  - V2: a request with a *known* `key_id` and a wrong secret takes about 125 ms, compared with about 2 ms for an unknown one. That is a key-ID existence oracle, but key IDs are random UUIDv4 values that appear only inside issued keys, so this does not enable discovery.
  - Invitation checks (HMAC plus indexed lookup) are fast whether or not the code matches.
- **Recommendation.** Optionally add `--no-server-header` to the documented Docker CMD for private deployments. State that timing and framework-level responses are outside the concealment guarantee, which the plan already partly does. Do not add constant-time padding.

### F-14: Bulk approval, the active-invitation cap and tombstones can be simplified

- **Severity:** Informational
- **Plan sections:** §5.3 (paragraph 2), §6.3, §6.7
- **Observations and recommendations.**
  - *Bulk approval* does not need the server stopped. The CLI should list the eligible set (`status='active'`, not admitted, not in `blacklist.node_ids`), ask for confirmation of that count, and then `UPDATE … WHERE node_id IN (<displayed set>)`. This removes the time-of-check/time-of-use gap. (In private mode new nodes arrive already admitted anyway.)
  - *Cap enforcement* under concurrent CLI calls: pysqlite does not start a transaction before a SELECT, so a count followed by an insert can overshoot. Use a single `INSERT … SELECT … WHERE (SELECT count(*) …) < :cap` statement. The cap is a soft limit, so an occasional overshoot by one would also be acceptable.
  - *Tombstones:* a newly generated code that happens to equal a pruned one is an independent new credential, not a "resurrection". Delete unusable rows at the next cleanup and drop the tombstone discussion.
  - *Restoring a backup* reverts admission withdrawals made after the backup was taken. Add a line to the restore procedure: "re-apply withdrawals and revocations made since the backup".

---

## 4. Threat model (summary)

| Threat | Plan coverage | Audit assessment |
| --- | --- | --- |
| Unauthenticated internet client | Gate before routing; generic 404 | Sound (V7). Fails open on configuration errors (**F-01**). |
| Guessing an invitation, including distributed guessing | Short TTL, cap, per-IP and global limits | Adequate; the security bound is the global budget (**F-07**). Per-IP limits are spoofable (**F-04**). |
| Invitation intercepted or disclosed | Trusted channel; HTTPS by default; single use | Sound. A disclosed unused code lets one node enroll until expiry, which is inherent. |
| Concurrent redemption, or replay | Atomic conditional claim in the node-creation transaction | Sound (V6). |
| Compromised admitted node | Bounded by endpoint authorization and existing limits | Sound. Admission is not trust. Remediation: withdraw admission, revoke, never re-enable (**F-09**). |
| Stolen node API key | Withdraw, revoke, or rotate | Rotation is self-service only; the admin cannot reset keys (**F-09**). |
| Revoked or disabled node | Existing per-request DB status check, plus admission | Sound. There is no stale cache: node status is read per request (`auth.py:133-145`). The IP-rule cache has a ~0.5 s marker lag (`runtime_access_cache.py:21`). |
| Previously registered public nodes | Default unadmitted; explicit or bulk approval | Sound. |
| Malicious authenticated client | Existing authorization; useful errors only for admitted callers | Sound. |
| Untrusted proxies and spoofed forwarding headers | Narrow trusted-proxy configuration | **F-04**: the existing parser trusts the left-most hop. |
| Credential leakage (logs, exceptions, redirects) | Extensive §7.5 and §8.5 rules; no redirects | Mostly sound. Raw error bodies remain a path to secrets (**F-06** item 4, **F-10**). The server request log records the query string (`main.py:129`); clients never put secrets there. |
| CPU, DB or connection exhaustion | Cheap pre-checks; no double KDF; bounded work | Sound in intent. KDF offloading and a concurrency bound must be explicit (**F-11**). A flood of unauthenticated 404s costs about 0.27 ms each (V8) plus one log line; the plan's aggregated logging addresses this. |

---

## 5. State transitions, concurrency and recovery (summary)

| Scenario | Assessment |
| --- | --- |
| Concurrent redemption, expiry, or revocation during a claim | Handled by putting the predicates in the claim `UPDATE` (V6). CLI revocation is itself a conditional `UPDATE`, so revocation and claim serialize. |
| Registration commits but the response is lost | Accepted in the plan with no recovery protocol; appropriate for a lightweight service. Cleanup depends on **F-09**. |
| Client retries after an ambiguous outcome | Neither library retries (V9/V10 suites cover the no-redirect and no-retry behaviour). The invitation is consumed, so a retry fails cleanly with 404. |
| Admission withdrawn during a request | F-03 item 5 defines the boundary. |
| Admission withdrawn during a long poll | F-12; bounded by one cycle, and nothing is disclosed after withdrawal is observed. |
| Key rotation during concurrent requests | The existing behaviour is unchanged. Requests already past authentication complete; polls detect rotation through a hash comparison (F-12). |
| Restart and cache invalidation | Node status and admission are not cached. The limiter resets on restart, which is acceptable (F-03 item 1, F-07). |
| Public → private → public → private | The F-01 latch makes transitions explicit, purges invitations, and keeps admission flags (as the plan specifies). |
| Bulk approval during registration | F-14: approve the displayed set. |
| Queued packets, links and routes of unadmitted nodes | Retained; they expire under normal TTLs and count against queue caps (`services.py:151-195`). F-03 item 7 blocks new sends. |
| Backup, restore, downgrade | Restore reverts admission decisions (F-14). A downgrade reopens access, which the plan documents; the latch cannot prevent this. |

---

## 6. Compatibility matrix assessment

| Combination | Assessment |
| --- | --- |
| Legacy client ↔ v0.1.9 public | Unchanged. |
| Legacy client ↔ new public | Unchanged, provided the gate is inactive in public mode and public IP denial keeps its 403 JSON response (`main.py:252-270`). The additive DB column is invisible to clients. |
| New client ↔ v0.1.9 public | Unchanged by default. Invitation enrollment creates an orphan under the plan's design, and no state under F-02. |
| New client ↔ new public | Unchanged. |
| New client with headers ↔ public behind a gate | Works once the header rules in F-05 and F-06 are adopted. Basic-auth proxies need F-05. |
| New private profile ↔ new private | Works. Requires the authenticated Python `health`/`stats` from F-06 item 3. |
| Private profile + headers ↔ private behind a gate | Works, with both layers independent. |
| Legacy client ↔ new private (unregistered) | Generic 404. AppKit initialization fails safely (F-10). |
| Legacy, previously approved node ↔ new private | Authenticated routes work. Python `health()`/`stats()` fail (no key sent). Kotlin works with `authenticated=true`. |
| Private → public migrated server | Approvals retained (plan). The transition must be explicit (F-01). |
| Existing configs and DBs | An absent `[access]` section stays public for DBs never latched private. Additive migration is required, and an old DB opened by new ORM code before migration fails (F-03 item 2). |
| Existing identity files | Unchanged (`NodeIdentity` is untouched). |
| Existing admin workflows | Unchanged. `nodes list`/`show` gain additive fields. `enable` semantics need documentation (F-09). |

Nothing in the plan requires a change to packet schemas, delivery or ACK semantics, link-code format or semantics, or the behaviour of public clients. The F-04 option (a) fix changes the effective IP only for deployments that currently rely on a spoofable value; it is the one deliberate public-behaviour change, and it is optional.

---

## 7. Architectural assessment

The architecture is appropriate. It adds the smallest primitive the requirements need: a membership bit, checked at one choke point, plus a short-lived bootstrap credential that is consumed atomically inside the existing registration transaction. It reuses the existing node key, status checks, endpoint authorization, and local admin model. It adds no permanent credential, accounts, provider dependency, or new message semantics. The client-side header mapping correctly keeps external access control outside ARQS.

A materially simpler *and* safer version of the same architecture exists:

| Plan element | Simpler equivalent | Effect |
| --- | --- | --- |
| `POST /register` + invitation header + confirmation header + public-mode header rejection | A private-only enrollment path (F-02) | Removes two protocol elements and the orphan case |
| Mode taken only from static config | Static config plus a DB latch (F-01) | Fail-closed transitions; resolves CLI/server mismatch and invitation purge |
| Versioned, transactional migration framework | Extend the existing additive `PRAGMA table_info` pattern in `init_db` (F-03) | Matches repository convention |
| Shared, cross-worker atomic limiter | In-process limiter; single process declared (F-03, F-07) | Matches the shipped topology and the notifier constraint |
| Fail-closed HMAC secret with backup and recovery | Self-generating key file; regeneration invalidates ephemeral invitations (F-08) | Removes an operational failure mode |
| Server stop for bulk approval; tombstones | Approve the displayed set; no tombstones (F-14) | Less procedure |
| Separate per-request revocation recheck machinery | Re-read status and admission in the route session; a JOIN in the poll fetch (F-03, F-12) | No extra queries |

---

## 8. Recommended plan revisions

### 8.1 Mandatory corrections (before implementation starts)

1. **M1 (F-01).** Add the DB access-mode latch. Refuse startup when the latch is private and the config has no explicit `[access] mode`. Reject unknown `[access]` keys. Log the effective mode and report it in the CLI. The CLI refuses to create invitations unless the latch is private.
2. **M2 (F-03).** Record single decisions in the plan for:
   - single-process topology and an in-memory limiter;
   - the additive migration inside `init_db`;
   - the transaction order (hash the key, claim, insert, commit);
   - credential extraction using `_extract_api_key` precedence;
   - the revocation boundary text (F-03 item 5) and the long-poll bound (F-12);
   - unadmitted-destination handling (F-03 item 7).

   Replace §14 bullet 8 with those concrete guarantees.
3. **M3 (F-05).** Replace the `Authorization` reservation and "conflicting credentials" text with the precedence rule. Deny duplicate `X-ARQS-API-Key` fields.
4. **M4 (F-06).** Add the six normative client rules: the secret-bearing request definition; `allow_http` as the only override, with the local exemption excluded; Python origin binding; authenticated Python `health`/`stats`; error-body scrubbing; credentialless probes and no registration retries.
5. **M5 (F-04).** At minimum, document the left-most `X-Forwarded-For` behaviour with the required proxy configuration. Mark per-IP limits as fairness controls only (F-07). Decide whether to make fix (a).
6. **M6 (F-02).** Record the owner's decision on the enrollment path. If the existing path is kept, keep the confirmation header and require a local node-deletion command (F-09) for orphan cleanup.

### 8.2 Recommended improvements

- Simplify the verifier-secret lifecycle (F-08).
- Add a local `nodes delete` command, and document that `enable` reverses `revoke` (F-09).
- Simplify bulk approval, enforce the cap with a single statement, drop tombstones, and add the backup-restore note (F-14).
- Make KDF offloading, a KDF concurrency bound, and gate-exception mapping explicit (F-11).
- Split the plan into a short normative specification plus a rationale appendix (F-03).
- Optionally lower the `max_active_invitations` default to 8 (F-07).

### 8.3 Optional enhancements

- `--no-server-header` in the documented Docker CMD for private deployments (F-13).
- Apply the long-poll hash or status recheck in public mode as well (F-12).
- Warn on unknown top-level config sections in all modes (F-01).

### 8.4 Decisions for the project owner

| Decision | Alternatives | Recommendation |
| --- | --- | --- |
| Enrollment path (F-02) | Keep `POST /register` + confirmation header, or a private-only path | Private-only path |
| Fixing XFF parsing (F-04) | Document only, or change parsing to right-to-left | Fix as a separate small prerequisite |
| Invitation storage (F-08) | HMAC with a managed secret / HMAC with a self-generating key / plain SHA-256 | HMAC with a self-generating key |
| Blocking sends to unadmitted destinations (§5.5) | Adopt or omit | Adopt, reusing the existing 403/409 messages |
| Admin node deletion (F-09) | Add a local command, or accept orphans | Add (local-only, small) |

### 8.5 Left to implementation-stage discovery

- Exact config key names, the CLI spelling, and the enrollment path or header names (once M6 is decided).
- Initial numeric limits within the F-07 invariant.
- The KDF concurrency bound.
- Log aggregation format.
- Performance regression thresholds, measured against the pre-change baseline.

---

## 9. Requirements traceability

| # | Established requirement | Status | Notes |
| --- | --- | --- | --- |
| 1 | Public ARQS remains the default | Satisfied | §2, §4.1 |
| 2 | Public server and client behaviour backward compatible | Satisfied | §4.2, §11. The F-01 latch preserves this for DBs never latched private. |
| 3 | Private mode adds admission without replacing auth, authorization or messaging | Satisfied | §2.1 |
| 4 | Invitations: admin-generated, 8 characters, single use, expiring | Satisfied | §6. The claim design was verified (V6). |
| 5 | 6-character link codes unchanged and distinct | Satisfied | §6.1; separate parser and table |
| 6 | Nodes cannot generate invitations or authorize nodes | Satisfied | §6.3, §12.2 |
| 7 | Enrollment yields an ordinary identity and API key | Satisfied | §6.4 |
| 8 | No additional permanent server credential | Satisfied | §2. The HMAC key is server-internal, not a client credential. |
| 9 | Admitted nodes keep ordinary capabilities | Satisfied | §2.1, §5.5 (the routing rule only restricts interaction with unadmitted nodes) |
| 10 | Unauthorized requests get a generic 404 | Satisfied | §7.2. Feasibility verified (V7). Residuals in F-13. |
| 11 | Migration needs explicit per-node admission by default; optional bulk | Satisfied | §5.3 |
| 12 | No destructive recreation of identities during migration | Satisfied | §5.2 |
| 13 | QR codes out of server and protocol scope | Satisfied | §2 |
| 14 | Generic additional headers in client libraries, independent of private mode | Partially satisfied | §8.4. The `Authorization` policy breaks Basic-auth proxies (F-05), and Python origin binding is missing (F-06). |
| 15 | No Cloudflare or external-provider dependency | Satisfied | §2, §10.2 |
| 16 | Server independent of TLS termination | Satisfied | §2, §12.6 |
| 17 | Private enrollment and credential requests need verified HTTPS by default, with an explicit per-server override | Partially satisfied | The override mechanism is undefined, and the existing Python gate would miss non-auth requests (F-06). |
| 18 | Additional headers follow the same secure default | Partially satisfied | Same as 17 (F-06 item 1). |
| 19 | Existing public-client transport policies unchanged | Satisfied | §8.2 bullet 1 |
| 20 | Public scalability out of scope unless needed | Satisfied | §2.2, §10.3 |
| (implied) | Private mode fails closed | **Unsatisfied** | F-01 |

None of the established requirements introduces an unavoidable security, compatibility or architectural problem. The only near-conflict is between "public is the default when configuration is absent" and fail-closed private mode. The F-01 latch reconciles them without changing behaviour for public deployments.

---

## 10. Implementation readiness and recommendation

**Must be resolved before implementation:** M1–M6 (§8.1), including the owner decisions in §8.4 that M5 and M6 depend on.

**Can be settled during implementation:** the items in §8.5, and how the Stage A baseline test run is recorded.

**Should stay out of scope:**
- public-relay scalability and abuse hardening;
- replacing the KDF;
- multi-worker support;
- distributed revocation notification;
- credential recovery for lost registration responses;
- QR and application onboarding UI;
- making consumers (AppKit, GUI, Discord, notifiers) private-capable beyond leaving them publicly functional.

**Recommendation: GO, conditional on the mandatory plan corrections.** Once M1–M6 are written into the plan, Stages B–E can proceed in the plan's order. Stage A then shrinks to recording the baseline test results and the owner decisions, because this audit has already resolved most of the design questions it listed.

---

## Appendix A: Reproduction notes

All experiments used temporary directories outside the repository. The scripts are not preserved in the repository and can be rebuilt from these descriptions.

- **Disposable server (V1–V4, V8).** Write a temporary `config.toml` with `[storage] db_path=<tmp>/arqs.db`, `[network] trusted_proxies=["127.0.0.1"]`, and `[observability] stats_mode="node_api_key"`. Then run `PYTHONDONTWRITEBYTECODE=1 ARQS_CONFIG=<tmp>/config.toml arqs-server/venv/bin/uvicorn --app-dir arqs-server app.main:app --host 127.0.0.1 --port 18931` and probe it with `curl -i`. The server was stopped after use.
- **Claim race (V6).** 16 `multiprocessing` workers, each with its own SQLAlchemy engine (WAL, `busy_timeout=5000`, `foreign_keys=ON`), released together at a barrier. Each executes `UPDATE inv SET state='used' WHERE verifier=:v AND state='active' AND expires_at > :now`, continues only if `rowcount == 1`, then inserts a node and an endpoint, holds the transaction for 20 ms, and commits. The variant performs a SELECT on the same connection first.
- **Gate prototype (V7).** A minimal FastAPI app on Starlette 0.46.2 with `@app.middleware("http")`. The gate returns `PlainTextResponse("Not Found", 404, {"Cache-Control": "no-store"})` unless `run_in_threadpool(pbkdf2_check)` succeeds, then sets `request.state.principal`. Routes depend on the principal through `Depends`.
- **Config (V5).** Call `app.config.load_config()` with `ARQS_CONFIG` pointing at temporary TOML files.
