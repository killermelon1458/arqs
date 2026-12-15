# ARQS Private Server Access — Feature and Implementation Specification

**Document status:** **Draft 3 (final specification).** Implementation-ready, but not implemented and not release-qualified. No development is authorised at this time. This document is intended to be picked up again when Pumping Tracker approaches its Play Store release.
**Supersedes:** Drafts 1 and 2 of this file (same path). Draft 3 integrates three inputs: the independent pre-implementation audit (`docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN_AUDIT.md`), the project owner's post-audit decisions, and the independent verification of Draft 2 (`docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN_V2_VERIFICATION.md`). The document is self-contained. Implementers do not need the earlier drafts, the audit reports, or the revision instructions.
**Target:** ARQS server v0.2.0 and the corresponding canonical Python and Kotlin client-library releases. Exact version numbers follow repository release policy.
**Baseline:** repository `main` at commit `4128f68688acd1dc5852352e4cb69fdfcedbb8a1` ("Harden ARQS HTTP clients and release Kotlin transport 0.1.1"). Server source is unchanged since tag `v0.1.9` (`373aa15`).
**Prepared:** 2026-12-09
**Repository:** https://github.com/killermelon1458/arqs

### Revision record

| Draft | Date | Summary |
| --- | --- | --- |
| 1 | 2026-12-09 | Initial plan. Invitation enrollment on `POST /register`, confirmation response header, several open design items. |
| 2 | 2026-12-09 | Dedicated `POST /enroll` endpoint. Fail-closed persistent access-mode latch. Trusted-proxy and `X-Forwarded-For` fix in scope. HMAC invitation storage with a self-initialising secret file. Sends to unadmitted destinations blocked. Local administrative node deletion. `Authorization` permitted as an additional header. Secret-bearing client transport rules. Concrete topology, migration, transaction-ordering and revocation guarantees. All audit findings dispositioned (Appendix A). |
| 3 | 2026-12-09 | This revision. Applies the Draft 2 verification report. The six mandatory corrections are:<br>• N-05: Uvicorn proxy-header rewriting disabled, with rewrite detection (§11.0).<br>• N-02: legacy local-HTTP exemption preserved for public clients (§15.3).<br>• N-03: enrollment outcome classification; a 5xx no longer implies "unconsumed" (§15.6).<br>• N-01: consistent limiter counting and the fixed-window bound (§7.5).<br>• N-04: one read snapshot per long-poll iteration (§9.8).<br>• N-06: every `/enroll` variant takes the enrollment branch (§9.1).<br>Also incorporated: N-07 (AnyIO KDF limiter) and N-08 (pragma order), and informational notes I-1 to I-4. Disposition in Appendix D. No owner decision changed. |

Working tree at revision time (unrelated to this feature; not modified by the revision): modified `adapters/arqs_discord_appkit_bot.py` and `tests/test_discord_adapter_reactions.py`; untracked `adapters/{discord_over_2001,over_limit,under_limit}.txt`, `clients/arqs_notify_plan.md`, `clients/notifiers/arqs_notify_lite/*` (7 files), `docs/`, and `tests/test_arqs_notify_lite.py`.

---

## 0. How to read this document

### 0.1 Normative language

**MUST** and **MUST NOT** are acceptance requirements. **SHOULD** is the required default unless the implementation report documents a justified deviation. **MAY** is optional.

The following names are decided and are part of the specification: endpoint and header names, configuration keys and defaults, table and column names, the environment variable, CLI command names, the invitation format, and the client API names in §15. Implementers may change internal function and module names, log message wording, and the internal structure of tests. Any change to a decided name or default MUST be recorded in the implementation report together with its reason. It MUST NOT weaken a security property.

### 0.2 Protected paths

Under the repository's `AGENTS.md`, `arqs-server/` and `apis/arqs_api.py` are protected. They are reference-only unless the user explicitly authorises edits in the current task. Stages B and C (§19) modify `arqs-server/`, and Stage D modifies `apis/arqs_api.py`. An implementation agent MUST obtain that explicit authorisation before starting those stages. Without it, the agent stops and reports the requirement. The `AGENTS.md` test-side-effect rules also apply. In particular, the existing admin CLI pytest fixture writes beneath `arqs-server/data/`, which is not authorised merely because it is a test.

### 0.3 Organisation

§1–§3 cover purpose, boundaries and verified baseline facts. §4–§14 are the normative server specification. §15 is the client specification. §16–§17 cover deployment and compatibility. §18–§20 cover tests, stages and acceptance. Appendix A maps every audit finding to the place where it is resolved. Appendix B gives rationale. Appendix C lists changes from Draft 1. Appendix D dispositions the Draft 2 verification findings.

---

## 1. Purpose

Add optional, administrator-controlled node admission to an ARQS server without changing the public messaging contract. A private server admits new nodes only through single-use invitations generated by the local administrator. An admitted node then uses its ordinary ARQS identity and API key for the same transport operations a public node has, subject to existing authorisation and resource policies.

The feature must suit a small self-hosted installation. It must not require identity providers, browser login, a certificate authority, a permanent shared server password, or a particular reverse proxy. Independently, client libraries gain generic additional HTTP request headers, so a deployment can also sit behind an external authentication layer such as Cloudflare Access or an HTTP Basic-auth reverse proxy.

Motivating deployment: a public ARQS relay offered as an optional transport in Pumping Tracker, alongside a separate private relay used by the operator's household. Unauthorised parties must not be able to register nodes on, or use, the private relay merely because they know its URL. The private relay should disclose as little about itself to unauthenticated callers as practicable. This feature addresses membership and access. It does not address guaranteed availability or end-to-end confidentiality.

**Architectural invariant:** private ARQS is ordinary ARQS with controlled node membership.

## 2. Agreed architecture and boundaries

These are settled product requirements. They are not reopened by this specification.

1. Public mode is the default for new deployments. Existing public-server and public-client behaviour remains backward compatible.
2. Private mode adds controlled **node admission**. It is not a separate messaging protocol. Node identities, API keys, endpoint authorisation, packet formats, routing, delivery semantics and link behaviour remain the foundation.
3. Only the local administrator generates server invitations and approves nodes. Ordinary nodes cannot invite, approve or admit other nodes, whatever their admission state. There is no remote administrative API.
4. Server invitations are eight characters long, single-use and expiring. Existing six-character endpoint link codes are unchanged. The two mechanisms are never interchangeable.
5. Successful enrollment returns the ordinary ARQS node identity and API key in the existing response format. No additional permanent server-access credential, durable device identity, membership credential or account exists.
6. Admitted nodes keep ordinary ARQS functionality, subject to existing server restrictions.
7. In private mode, unauthorised application requests receive a generic HTTP 404.
8. Public-to-private migration uses individual approval by default. Deliberate one-time bulk approval is the alternative.
9. QR codes are entirely outside the ARQS server and the transport protocol.
10. The Python and Kotlin libraries support generic additional HTTP authentication headers independently of native private mode. Cloudflare and other external providers remain optional deployment infrastructure, never ARQS dependencies.
11. The server is independent of TLS termination. Private-client credentials and custom authentication headers require verified HTTPS by default, with an explicit per-server HTTP override. Existing public-client transport policies remain backward compatible.
12. Broader public-server scalability work is out of scope unless it is directly necessary for this feature's security or correctness.

### 2.1 Security layers

These layers are independent:

- **Server admission** decides whether a node may use this ARQS instance at all.
- **Node authentication** proves possession of the node's API key.
- **Endpoint ownership and directed routes** decide which endpoints may communicate.
- **Application-layer trust and encryption** belong to applications.

Admission never creates a link or authorises communication with another endpoint. External HTTP authentication never grants ARQS admission or administrative privilege. A request that passes an upstream proxy must still satisfy native admission and authentication when private mode is enabled.

### 2.2 Non-goals

This feature does not add:

- user accounts, OAuth/OIDC, identity-provider integration or interactive login;
- native Cloudflare integration or client certificates;
- custom cryptographic authentication;
- a remote administrative portal or remote enrollment API;
- delegated or reusable invitations, or long-lived shared server secrets;
- federation or cross-server routing;
- QR handling or application pairing;
- application identity recovery or cryptographic peer trust;
- multi-worker server support;
- distributed revocation notification;
- recovery of lost enrollment responses.

The feature does not change:

- packet JSON fields, packet header conventions, routing identifiers, ACK or delivery semantics, or packet encryption;
- the node API-key format or KDF;
- Pumping Tracker itself. Its UI and onboarding are its own follow-up work.

## 3. Verified baseline and constraints

Each fact below was verified against the baseline commit. Line numbers refer to that commit. The implementation MUST recheck them, because line numbers drift.

**Server (FastAPI 0.115.12, Starlette 0.46.2, SQLAlchemy 2.0.40, Uvicorn 0.34.0, Python 3.12, SQLite):**

- `app/config.py:104-129`. `load_config()` reads `ARQS_CONFIG` (default `/app/config.toml`). A missing file silently yields built-in defaults (`:107`). Unknown top-level sections are ignored. `_overlay_dataclass` (`:87-90`) silently ignores unknown keys and performs no type checking. Only observability modes are validated (`:96-101`).
- `app/db.py`. Configuration is loaded once at import (`:13`). Every connection sets `foreign_keys=ON`, WAL (configurable), `busy_timeout` and `synchronous=NORMAL` (`:23-31`). `busy_timeout` is set *after* `journal_mode=WAL`, so switching a fresh file to WAL runs with no timeout. Two processes starting at the same moment on a new database file have been seen to fail with `database is locked` at that pragma (verification N-08). `init_db()` (`:55-58`) runs `create_all` plus one index. `create_all` does not add columns to existing tables.
- **pysqlite transaction behaviour.** Re-verified for this revision with SQLAlchemy 2.0.40, SQLite 3.45.1 and Python 3.12.3. The driver issues an implicit `BEGIN` only before DML. DDL (`ALTER TABLE`, `CREATE TABLE`) executed inside SQLAlchemy `engine.begin()` **without** an explicit `BEGIN` autocommits and survives a rollback. With an explicit `BEGIN IMMEDIATE`, the same DDL rolls back atomically. A SELECT does not begin a transaction. Consequence: a schema migration MUST issue an explicit `BEGIN IMMEDIATE` to be atomic (§5.2). The audit's claim that the migration "runs in one transaction" holds only with that explicit `BEGIN`.
- `app/admin_services.py:295-451`. `ensure_admin_tables` is the existing additive schema-evolution convention: `CREATE TABLE IF NOT EXISTS`, `PRAGMA table_info` checks, then `ALTER TABLE … ADD COLUMN … NOT NULL DEFAULT`. There is no schema version table. The server startup hook (`main.py:214-219`) and the CLI callback (`admin_cli.py:99-103`) both call `init_db()` and then `ensure_admin_tables()`. `main.py:75` also calls `init_db()` at import.
- `app/auth.py:76-107`. `get_client_ip` trusts forwarded headers only when the direct peer matches `network.trusted_proxies`. Invalid entries are skipped silently (`:94-95`). For `X-Forwarded-For` it returns the **left-most** entry (`:105`), which is client-controlled behind any appending proxy (audit V3). Other configured headers are returned raw, without parsing (`:106`).
- `app/auth.py:110-125`. Node keys come from `X-ARQS-API-Key` if present. Otherwise they come from `Authorization` when it begins with `Bearer ` (any token). With duplicate `X-ARQS-API-Key` fields, the first wins (audit V4). Any `Authorization` value is ignored when `X-ARQS-API-Key` is present.
- `app/auth.py:128-148`. Authentication does an indexed `key_id` lookup, then PBKDF2-HMAC-SHA256 with 390,000 iterations (about 125 ms CPU, audit V2), then checks for `disabled`, `revoked` and `blacklist.node_ids`. Node status is read per request and never cached.
- `app/main.py:198-211`. Observability authentication reads the configured `server.api_key_header`. Every other route uses the hard-coded aliases. All shipped configurations set the default `X-ARQS-API-Key`.
- `app/main.py:243-304`. A single `@app.middleware("http")` applies the IP policy (public denial: 403 JSON `{"detail":"client IP denied"}`), sets `Cache-Control: no-store`, and logs each request including the raw query string (`:129`).
- `app/main.py:307-335`. `POST /register` creates a node (`status="active"`) and a default endpoint in one commit. It ignores undeclared headers.
- `app/main.py:338-345`. Rotation keeps `key_id` and replaces `api_key_hash`.
- `app/main.py:347-460`. Self-deletion counts the dependent rows and deletes the node. Cleanup relies on `ON DELETE CASCADE` foreign keys (`models.py`).
- `app/main.py:552-633`. Link-code redemption claims atomically with a conditional UPDATE (`:580-590`), then checks only the source *endpoint's* status (`:592-595`, 409 "source endpoint unavailable").
- `app/main.py:675-806`. `send_packet` checks the destination endpoint and node (`:683-692`; 403 "destination node not active" when `status != "active"`) **before** packet-id idempotency (`:699-718`).
- `app/main.py:808-834`. `poll_inbox` authenticates once, then loops. Each fetch uses a fresh session (`_fetch_inbox_deliveries`, `:158-195`). Waits use the process-local `InboxNotifier`, which raises "cannot span multiple event loops" (`inbox_notifier.py`).
- `app/admin_services.py:898-925`. `enable` sets `active` from any status, **including `revoked`**. Revocation is therefore not terminal, and it does not change the key. No admin command deletes a node or resets its key.
- `admin_cli.py:85-96`. CLI exit codes: 3 = validation error, 4 = not found, 5 = conflict, 1 = other.
- `Dockerfile`. A single `uvicorn app.main:app` process with no `--workers`. `config.example.toml` is baked in as `/app/config.toml`. `docker-compose.yml` mounts `./config.toml`. The local, untracked `docker-compose.deploy.yml` overlays `./config.deploy.toml` onto the same path. Every shipped configuration has `trusted_proxies = []`.
- **Uvicorn 0.34.0 proxy-header middleware** (verification V2). `proxy_headers` is on by default, and `forwarded_allow_ips` defaults to `FORWARDED_ALLOW_IPS` or else `127.0.0.1`. For a trusted (by default, loopback) peer, Uvicorn replaces the ASGI `scope["client"]` with `(host, 0)`, where `host` comes from `X-Forwarded-For` and is not validated. It also rewrites `scheme` from `X-Forwarded-Proto`. ARQS then cannot see the real peer. Under the shipped `CMD` this affects loopback peers: sidecar proxies sharing the container's network namespace, bare-metal local proxies, or deployments that set `FORWARDED_ALLOW_IPS`. Traffic arriving through a published port comes from the bridge gateway and is not rewritten. These details are specific to Uvicorn 0.34.0 and MUST be rechecked if the pinned version changes.
- `runtime_access_cache.py`. IP rules and runtime settings are cached and refreshed through a marker file polled every 0.5 s. Node status and admission are not cached there.

**Clients:**

- `apis/arqs_api.py` (Python, standard library only).
  - The transport gate runs only when `require_auth or path == "/register"` (`:689`).
  - `health()` and `stats()` cannot send credentials (`:592-609`).
  - `base_url` is a mutable public attribute (`:364`), and `_normalize_base_url` does not reject userinfo (`:864-872`).
  - `prefer_https` exempts loopback, link-local and every address for which `ipaddress.is_private` is true when `allow_local_http_auth` is set (`:826-835`, `:891-902`). That set includes RFC 1918 and also documentation and benchmark ranges such as `203.0.113.0/24` and `198.51.100.0/24`, which makes it broader than Kotlin's site-local check. This pre-existing parity difference is left unchanged (§15.3). Tailscale `100.64.0.0/10` is not exempt (audit V11).
  - Under the default policy, legacy public `register()`, `rotate_key()` and `health()` work over `http://127.0.0.1` and over LAN addresses. Registration to a non-local `http:` host is refused before any connection is made (verification V4).
  - `ARQSHTTPError` keeps raw `detail`, `response_json` and `response_text` (`:50-66`).
  - Redirects are never followed, and trace headers are allowlisted.
- `apis/kotlin/.../ARQSClient.kt`.
  - `baseUrl` is immutable, and URL userinfo is rejected (`:395-399`).
  - Redirects and connection retries are disabled (`:71`), and a 503 `Retry-After` is rewritten.
  - `health` and `stats` accept `authenticated` (`:206-207`).
  - The transport gate covers `auth`, `/register` and `/identity/rotate-key` (`:251`, `:349-354`).
  - `isLocal` covers loopback, site-local and link-local addresses (`:404-410`).
  - `ARQSHTTPError` keeps raw `responseText`.
  - `ARQSConnectionError` is a final class.
- `apis/appkit/app.py:403` calls `register()` automatically when no identity is stored. `apis/appkit/outbox.py` treats HTTP 404 as a permanent failure and stores the error detail.

## 4. Access configuration and fail-closed mode state

### 4.1 Configuration section

A new optional TOML section. All keys are optional except `mode`, which is required whenever the section is present.

```toml
[access]
mode = "private"                        # "public" | "private"; required if [access] is present
invitation_ttl_seconds = 600            # default lifetime of a new invitation
invitation_max_ttl_seconds = 3600       # largest lifetime the CLI will accept
max_active_invitations = 8              # unexpired, unredeemed, unrevoked invitations
invitation_attempt_window_seconds = 60  # limiter window
invitation_attempts_global = 60         # enrollment attempts per window, whole server
invitation_attempts_per_ip = 10         # enrollment attempts per window, per effective client IP
invitation_secret_path = ""             # "" = <directory of storage.db_path>/arqs_invitation_hmac.key
```

| Key | Type | Default | Valid range |
| --- | --- | --- | --- |
| `mode` | string | (absent ⇒ section absent) | exactly `"public"` or `"private"`, case-sensitive |
| `invitation_ttl_seconds` | integer | 600 | 60 ≤ value ≤ `invitation_max_ttl_seconds` |
| `invitation_max_ttl_seconds` | integer | 3600 | 60 ≤ value ≤ 86400 |
| `max_active_invitations` | integer | 8 | 1 ≤ value ≤ 32 |
| `invitation_attempt_window_seconds` | integer | 60 | 10 ≤ value ≤ 3600 |
| `invitation_attempts_global` | integer | 60 | 1 ≤ value, and value ÷ window ≤ 2 per second |
| `invitation_attempts_per_ip` | integer | 10 | 1 ≤ value ≤ `invitation_attempts_global` |
| `invitation_secret_path` | string | `""` | empty, or an absolute path |

The defaults and ceilings derive from the guessing analysis in §7.5.

### 4.2 Validation rules

- Validation of `[access]` is strict. Unknown keys, wrong types (booleans are not integers), out-of-range values, a section without `mode`, and a non-table `access` value are startup errors. They are never silently corrected.
- The other keys are validated in both modes, so a public configuration can pre-stage private settings. Only `mode` determines behaviour.
- Unknown **top-level** sections and unknown keys in other existing sections produce a startup **warning** naming them (for example `[acess]`). They do not produce an error, so legacy configurations keep loading.
- In **private mode only**, these existing settings are also validated strictly, and any failure is a startup error:
  - every `network.trusted_proxies` entry must parse as an IP address or network;
  - `0.0.0.0/0` and `::/0` are rejected;
  - `server.api_key_header` must equal `X-ARQS-API-Key` case-insensitively (§9.2).

  In public mode, invalid trusted-proxy entries keep today's skip behaviour, with a warning.
- A missing configuration file, at `ARQS_CONFIG` or at the default `/app/config.toml`, is still only a warning in public mode, which keeps existing behaviour. It is a startup error whenever the effective mode would be private, or whenever `ARQS_EXPECTED_ACCESS_MODE` is set (§4.6).

### 4.3 Persistent access-mode latch

A one-row table records the access mode the database is committed to:

```sql
CREATE TABLE IF NOT EXISTS server_access_state (
    state_id   INTEGER PRIMARY KEY CHECK (state_id = 1),
    mode       TEXT NOT NULL CHECK (mode IN ('public', 'private')),
    changed_at DATETIME NOT NULL
);
```

During migration (§5.2), a database with no row receives `('public', now)`. This covers both a fresh database and a pre-v0.2.0 database. A pre-v0.2.0 database has never enforced private admission, so `public` is factually correct for it.

The latch changes only in the transitions defined in §4.5. The latch, not the configuration, is what prevents a private database from silently starting public.

### 4.4 Startup decision

Server startup and every CLI invocation run the same `prepare_access_state` routine before any ORM query touches `nodes`. The server applies the table below. The CLI never transitions the mode. Instead of refusing as the server does, the CLI applies the consistency rules of §14.2.

| Config `[access]` | Latch | Server startup result |
| --- | --- | --- |
| absent | `public` | Public mode. This is existing behaviour. |
| `mode = "public"` | `public` | Public mode. |
| `mode = "private"` | `private` | Private mode. |
| `mode = "private"` | `public` | **public → private transition** (§4.5.1), then private mode. |
| absent | `private` | **Refuse to start.** |
| `mode = "public"` | `private` | **Refuse to start.** The return to public requires `access make-public` (§4.5.2). |
| invalid (§4.2) | any | **Refuse to start.** |
| any | any, with `ARQS_EXPECTED_ACCESS_MODE` set and unequal to the resulting mode | **Refuse to start.** |

"Refuse to start" means:

- the process logs a diagnostic and exits non-zero before accepting any connection;
- validation runs during application import or startup, before Uvicorn binds the listener, so no request is served;
- no transition is performed and nothing is written, except the idempotent additive schema migration of §5.2, which is harmless in either mode.

The diagnostic names:

- the configuration path and whether the file existed;
- the recognised sections, and the unknown ones;
- the declared mode (`absent`, `public` or `private`);
- the latch mode and `changed_at`;
- the expected-mode variable, if set;
- the remedy.

It never prints secrets.

### 4.5 Mode transitions

#### 4.5.1 Public → private (server startup)

Triggered when server startup finds `mode = "private"` and a `public` latch. In one `BEGIN IMMEDIATE` transaction, the server:

1. re-reads the latch (to guard against a concurrent change);
2. sets `mode = 'private', changed_at = now`;
3. commits.

It then logs a prominent `access_mode_transition from=public to=private` event with the counts of active admitted and active unadmitted nodes.

No node's admission changes, and no invitations exist (§4.5.2 guarantees that). If the transaction fails, startup fails and the latch is unchanged. This direction is fail-safe, because it only restricts access, so it needs no separate command.

#### 4.5.2 Private → public (explicit administrative command)

Removing or altering the configuration can never cause this transition. It requires the local command `access make-public`, which enforces these preconditions:

- the CLI's loaded configuration declares `mode = "public"` **explicitly** (an absent section is refused);
- `ARQS_EXPECTED_ACCESS_MODE`, if set, equals `public`;
- the latch is `private`;
- the operator confirms. Interactively, the operator types `make-public`. Non-interactively, the operator passes `--yes`.

The command prints a warning that public mode enables open registration and anonymous observability as configured.

The command then runs one `BEGIN IMMEDIATE` transaction that:

1. re-reads the latch;
2. deletes **all** rows of `server_invitations`;
3. sets the latch to `('public', now)`;
4. commits.

Admission flags are retained (§6.4). On any failure, the command rolls back and exits non-zero; the latch and invitations are unchanged.

Required ordering is:

1. stop the server;
2. edit the configuration to `mode = "public"`;
3. run `access make-public`;
4. start the server.

If the command is run while a private server is still running, security is not lost:

- the running process keeps enforcing private mode until it restarts, because mode is fixed per process;
- no invitation remains to redeem;
- no new invitation can be created, because the latch is no longer private.

If the server is then restarted with a private configuration, §4.5.1 re-latches it private, which is fail-safe.

#### 4.5.3 Supported transition sequences

- public → private → public → private is supported.
- Every private → public step uses §4.5.2. Every public → private step happens at server startup.
- No invitation survives a public interval.
- Bulk approval (§6.3) is a separate, one-time command and is never a mode or a setting.

### 4.6 Deployment safeguards and diagnostics

- **Expected-mode guard.** The optional environment variable `ARQS_EXPECTED_ACCESS_MODE` takes the value `public` or `private`. When it is set, server startup and the CLI refuse to run unless the effective mode equals it, and a missing configuration file is an error. Private Docker deployments SHOULD set it in the Compose `environment:` block. Because the variable lives outside the mounted configuration file, a failed or wrong config mount, or a wrong database path on a fresh volume, still fails closed.
- **Startup diagnostics.** Each startup logs the configuration path, whether it existed, the effective access mode, the latch mode, any transition, the invitation-secret path (never its content) and whether it was created, and the expected-mode guard. The local `health` CLI command includes the effective mode. `access status` (§14) reports all of these.
- **Post-deployment check.** Private-mode documentation MUST tell operators to verify from outside after every deployment change that `GET /health` without credentials returns the plain-text generic 404, not JSON.

### 4.7 Acknowledged limitation

A completely new database combined with a missing or misrouted configuration is indistinguishable from an ordinary new public installation. Public-by-default is a requirement, so ARQS cannot fail closed in that case by itself. The risk is reduced by:

- the expected-mode guard (§4.6);
- the startup log and `access status`;
- the post-deployment check;
- keeping private and public deployments in separate directories and volumes;
- not reusing a public Compose project for a private deployment.

The documentation MUST state this limitation plainly.

### 4.8 Supported process topology

- Exactly one server process with one event loop serves a given database. This is the shipped Dockerfile `CMD`.
- Uvicorn MUST run with its own proxy-header processing disabled, as `--no-proxy-headers` on the command line or `proxy_headers=False` when launched programmatically (§11.0). The shipped Dockerfile `CMD` is changed accordingly in Stage B.
- Multiple workers or processes against one database are unsupported in both modes, because the long-poll notifier is process-local. Documentation MUST say that `--workers` must not be used. In private mode, extra workers fail the lock below and exit. Uvicorn's supervisor may keep restarting them, which produces log noise while one worker serves. This is accepted and is not engineered around.
- In private mode, the server MUST hold an exclusive advisory lock (`fcntl.flock`) on `<storage.db_path>.server.lock` for its lifetime. It MUST refuse to start if the lock is held. This prevents two private server processes, including `--workers N`, from multiplying in-memory rate limits.
- The CLI does not take this lock.
- Locks on network filesystems are not supported and must be documented as such. `fcntl` restricts private mode to POSIX hosts, which matches the Linux/Docker deployment target.
- The lock cannot detect older server code. Stopping old processes before starting new ones remains a documented deployment requirement.

## 5. Schema evolution

### 5.1 Changes

```sql
-- nodes: admission flag (additive)
ALTER TABLE nodes ADD COLUMN private_admitted INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS server_access_state (...);          -- §4.3

CREATE TABLE IF NOT EXISTS server_invitations (
    invitation_id     TEXT(36) PRIMARY KEY,        -- UUIDv4, administrative identifier
    verifier          TEXT(64) NOT NULL UNIQUE,    -- hex HMAC-SHA-256 (§7.2)
    secret_id         TEXT(16) NOT NULL,           -- non-secret id of the HMAC secret used
    label             TEXT(64) NULL,               -- optional operator label, printable ASCII
    created_at        DATETIME NOT NULL,
    expires_at        DATETIME NOT NULL,
    state             TEXT(16) NOT NULL CHECK (state IN ('active','used','revoked')),
    state_changed_at  DATETIME NULL,
    redeemed_node_id  TEXT(36) NULL REFERENCES nodes(node_id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS ix_server_invitations_state_expires ON server_invitations (state, expires_at);
```

- The ORM `Node` model gains `private_admitted: Mapped[bool]` with `default=False`.
- `Node.status` (`active`, `disabled`, `revoked`) stays independent of admission. Admission never grants administrative capability.
- Timestamps follow the existing convention: naive UTC `DATETIME`. They are displayed as ISO 8601 with an explicit UTC marker.

### 5.2 Migration mechanism

- The migration extends the existing additive convention. It runs inside `init_db()`, immediately after `create_all`, so it precedes any ORM `select(Node)` in the server import path, the server startup hook and the CLI callback. Otherwise an old database raises "no such column".
- It runs on one connection with an explicit `BEGIN IMMEDIATE` (§3), and performs these steps in a single transaction:
  1. `PRAGMA table_info(nodes)`, and add `private_admitted` only if it is absent;
  2. create `server_access_state` and insert the `public` row only if no row exists;
  3. create `server_invitations` and its index if absent;
  4. commit.
- The migration is idempotent. Repeated startups and CLI invocations are no-ops.
- Concurrent runs, for example the server and the CLI, serialise on `BEGIN IMMEDIATE` and the configured `busy_timeout`. The second run then observes the completed schema. **Connection pragma order (N-08).** The connection hook MUST set `busy_timeout` **before** `journal_mode=WAL` and every other pragma. Otherwise concurrent first starts on a fresh database file can fail before the timeout applies.
- **Interaction with `create_all`.** If `server_access_state` and `server_invitations` are declared as ORM models, `create_all` creates them outside the migration transaction. This is harmless, because creation is idempotent and the latch row is inserted inside the transaction. The atomicity test therefore asserts on the `nodes.private_admitted` column and on the latch row. Alternatively, the implementation keeps the new tables out of `create_all`.
- A failure rolls back the whole migration. The process exits non-zero with a local diagnostic and serves no traffic.
- No schema-version table or migration framework is introduced.
- A regression test MUST fail if the explicit `BEGIN` is removed. Fault injection is required at two points. A fault after the `ALTER` must leave no `private_admitted` column. A fault after the latch `INSERT` must leave neither the new column nor a latch row.
- Existing nodes migrate as **not admitted**. IDs, key hashes, statuses, endpoints, links, routes, link codes, packets, deliveries, send events, runtime settings and IP rules are preserved unchanged. No key is rotated and no queue is cleared.

### 5.3 Upgrade, backup, rollback and downgrade

- **Supported upgrade procedure:**
  1. Stop the old server and any concurrent admin jobs.
  2. Take a SQLite-consistent backup (`sqlite3 db ".backup file"` or the Python backup API, not a raw copy of a live WAL database).
  3. Install the new code.
  4. Start the server. Startup performs the migration.
- **Rollback to the pre-upgrade code:** stop the new server and restore the verified backup. The additive schema is harmless to v0.1.9, but rollback from a private deployment reopens open registration, because old code cannot enforce admission. Rollback MUST NOT happen while the server is publicly reachable. Restoring any backup discards later writes, including admission withdrawals, revocations, node deletions and latch transitions made after the backup. The restore procedure MUST say "re-apply withdrawals, revocations and deletions made since the backup".
- **Downgrade** of a private server to older code is not preventable by the latch, and MUST be documented as reopening access.

## 6. Node admission model and lifecycle

### 6.1 Effective access

- In **private mode**, a request is authorised to reach any application route other than `/enroll` only if all of the following hold:
  - the API key verifies;
  - `status == 'active'`;
  - the node is not in `blacklist.node_ids`;
  - the effective client IP is allowed;
  - `private_admitted == 1`.
- In **public mode**, `private_admitted` is ignored for every purpose. All existing checks apply unchanged.
- Admission belongs to the existing ARQS node identity. There is no other identity, membership credential or account, and nothing survives deletion of the node.

### 6.2 Lifecycle

| Event | Identity, endpoints, links, routes, queued packets | Admission | Invitation | Notes |
| --- | --- | --- | --- | --- |
| Private enrollment (`/enroll`) | New node and default endpoint | Set to 1 in the same transaction | Consumed permanently | §8 |
| Public registration (`/register`, public mode) | New node | 0 | — | Unchanged public behaviour |
| API key rotation | Preserved; `key_id` unchanged | Preserved | — | No invitation or approval needed. Outstanding long polls observe the new hash and end (§9.8). |
| Client self-deletion (`DELETE /identity`) | Deleted (existing cascades) | Removed with the row | Stays consumed | Rejoining needs a new invitation. A withdrawn node cannot self-delete (the gate denies it). |
| Admin withdrawal (`nodes withdraw`) | Preserved | Set to 0 | — | Non-destructive (§6.5) |
| Admin restoration (`nodes approve`) | Preserved | Set to 1 | Not needed | Does not override `disabled`, `revoked`, blacklist or IP denial |
| Admin deletion (`nodes delete`) | Deleted (shared cascade, §14.3) | Removed | — | Rejoining needs a new invitation |
| Lost client credentials | Server node persists | Unchanged | — | Re-enroll as a new node with a new invitation. The administrator deletes the abandoned node. There is no recovery protocol. |
| disable / enable / revoke | Unchanged | Unchanged | — | Independent of admission. `enable` reverses `revoke` (§3). Unchanged in this release, but documented. |

Operational guidance for a **compromised device** (MUST be documented):

1. Withdraw admission and revoke the node immediately.
2. Revoke any upstream token independently.
3. Delete the node once its retained data is no longer needed.
4. Never re-enable it. Enroll a fresh identity instead.

Restoring admission or running `enable` on a node with a stolen key restores the thief's access.

### 6.3 Public → private migration of existing nodes

- **Default.** After the transition, previously public nodes (admission 0) are blocked until the administrator approves each one individually (`nodes approve NODE_ID`). Nodes approved during an earlier private period keep their approval. Admission is never inferred from name, activity, IP address, endpoint count or prior public access.
- **Bulk alternative.** `nodes approve-existing` is a deliberate one-time command:
  1. It computes the eligible set: `status = 'active'`, `private_admitted = 0`, and not in `blacklist.node_ids`.
  2. It displays the count and the rows (ID, name, `created_at`).
  3. It requires confirmation. Interactively, the operator types the displayed count. Non-interactively, the operator passes `--yes --expect-count N`, and N must equal the computed count, otherwise the command exits with code 5.
  4. In one `BEGIN IMMEDIATE` transaction it executes `UPDATE nodes SET private_admitted = 1 WHERE node_id IN (<displayed set>) AND private_admitted = 0 AND status = 'active'`, and reports the number of rows changed.
- Bulk approval stores no policy and never affects later nodes. It may run with the server running and in either mode, for example to pre-approve before switching to private. Disabled and revoked nodes are never bulk-approved. They may be approved individually, but approval never bypasses their status.

### 6.4 Admission across mode changes

- Admission flags persist through public intervals.
- Nodes registered during a public interval have admission 0. When private mode is re-enabled, they need approval. Previously approved nodes regain access.
- The administrator may withdraw any approval for a fresh review.
- Switching to public mode warns that registration becomes open and observability follows its configured exposure.

### 6.5 Withdrawal semantics

Withdrawal sets `private_admitted = 0`. Nothing else changes:

- the node row, key hash, endpoints, links, routes, link codes and queued packets are retained;
- no link changes status;
- no stored packet is mutated;
- nothing is ACKed.

After withdrawal, in private mode:

- every request authenticated as that node receives the generic 404 (§9.8);
- new packets addressed to its endpoints are rejected (§10);
- its outstanding link codes cannot be redeemed (§10);
- its existing queued packets remain subject to normal expiry and cleanup, and continue to count against queue limits.

Restoration returns ordinary operation with the same identity and links, subject to every other restriction.

### 6.6 Application-level identity

ARQS admission and transport identity are independent of application durable identities and end-to-end encryption keys. Applications that want identity continuity across ARQS re-enrollment implement it themselves. ARQS adds no recovery, peer trust, QR pairing or synchronisation. Occasional administrative re-enrollment is an intentional trade-off.

## 7. Server invitations

### 7.1 Format and parsing

- **Generation.** Eight symbols drawn uniformly with `secrets.choice` over `A–Z0–9`, the same 36-symbol alphabet as link codes. Never `random`, timestamps, counters or truncated UUIDs.
  - Space size: 36⁸ = 2,821,109,907,456, about 41.36 bits.
  - For comparison, link codes have 36⁶ = 2,176,782,336 values.
- **Representations.** Canonical form: `R8TW4N6Q`. Display form: `R8TW-4N6Q`. Both examples are illustrative.
- **Shared parser.** The server, Python and Kotlin all use this parser:
  1. Reject inputs longer than 32 characters.
  2. Reject non-ASCII input. This check happens **before** uppercasing.
  3. Strip leading and trailing ASCII whitespace.
  4. Accept exactly 8 alphanumerics, or 4 + `-` + 4.
  5. Uppercase the result.
  6. Reject everything else: other lengths, other separators, embedded whitespace, Unicode confusables, and six-character link codes.
- Endpoint link-code normalisation is unchanged. Generation, storage and redemption paths are separate from link codes.

### 7.2 HMAC storage and secret lifecycle

- **Verifier.** `verifier = hex(HMAC-SHA-256(secret, "arqs-server-invitation-v1:" + canonical_code))`.
- **Secret ID.** `secret_id = hex(HMAC-SHA-256(secret, "arqs-invitation-secret-id-v1"))[:16]`. The secret ID is not secret.
- **No plaintext.** Plaintext codes are never stored. Unkeyed hashes are not used: a database-only leak would otherwise let anyone enumerate 36⁸ codes in minutes.
- **Lookup.** Lookup is an indexed equality on `verifier`. Invitations are never scanned, and no KDF runs per guess.
- **Secret file.** The secret is 32 bytes from `secrets.token_bytes`, stored as 64 lowercase hex characters plus an optional newline. It lives in a file **separate from the SQLite database**, at `invitation_secret_path` (default: next to the database file).
- **Initialisation.** The secret is initialised only in private mode, by server startup or by any CLI command that needs it:
  - If the file is absent, write it to a temporary file in the same directory with `O_CREAT|O_EXCL` and mode `0600`. Then `fsync` it, `os.link` it to the final path (no clobber) and `fsync` the directory.
  - If the link fails because another process won the race, use the winner's file.
  - This makes concurrent initialisation safe.
- **Validation.** The path must resolve to a regular file. A symlink is allowed, so mounted secrets work. Size must be ≤ 1 KiB and the content well-formed. A present but invalid or unreadable file is a **startup error**. It is never overwritten, because it may be an operator-provided mount. Group or other permissions produce a warning, not an error, because container secret mounts are often `0444`. If the file is absent and cannot be created (read-only mount), private startup fails with a diagnostic.
- **Runtime.** The server validates the secret at startup. It MUST use the file's current content for every enrollment attempt that passes the limiter. It may cache by `(st_ino, st_mtime_ns, st_size)`. The server never regenerates a secret at runtime. A missing or invalid file at enrollment time produces the generic 404 and a local error log.
- **Loss or rotation.** Loss or deliberate rotation (deleting the file and letting the next private startup or CLI invitation command create a new one) makes every outstanding invitation unusable, because verifiers no longer match. Those rows show as `invalidated` in listings, and cleanup deletes rows whose `secret_id` differs from the current one. Node identities, API keys and link codes are unaffected. There is no recovery or escrow command. A new invitation is issued instead.
- **Exposure.** The secret and plaintext codes never appear in logs, exceptions, diagnostics, listings, API responses or `access status`. `access status` shows only the path, presence and `secret_id`.
- **Backups.** The secret need not be backed up, since losing it only invalidates invitations that expire within at most `invitation_max_ttl_seconds`. With the default location, a volume backup contains both the database and the secret. Operators wanting separation configure a different path. A host compromise exposing both files is outside this defence.

### 7.3 Creation

- `invitations create [--ttl-seconds N] [--label TEXT] [--json]` runs only locally. There is no HTTP generation, listing or revocation.
- Creation requires:
  - the latch is `private`;
  - the CLI configuration says `private`;
  - the expected-mode guard (if set) passes;
  - `60 ≤ N ≤ invitation_max_ttl_seconds`.
- Creation runs in one `BEGIN IMMEDIATE` transaction:
  1. Count rows with `state = 'active' AND expires_at > now AND secret_id = current`. If the count is ≥ `max_active_invitations`, exit with conflict code 5.
  2. Insert the new row.
  3. On a `verifier` unique-constraint collision, retry with a fresh code, at most 10 attempts.

  Because the cap check and the insert share the transaction, the cap holds exactly under concurrent CLI invocations.
- An invitation is not bound to a node name, endpoint or IP address. `--label` is for identification only: at most 64 printable ASCII characters, never a secret.
- **Output.** Exactly once on stdout, the command prints the display and canonical code, the `invitation_id`, and `expires_at` in UTC. `--json` gives the same fields in machine-readable form. A stderr warning says that anyone holding the code can enroll one node until expiry, so it must be distributed through a trusted channel. Generating an invitation needs no confirmation prompt.

### 7.4 Listing, revocation, expiry and cleanup

- **Listing.** `invitations list [--all] [--json]` shows `invitation_id`, label, `created_at`, `expires_at`, `redeemed_node_id` and the effective state: `active`, `expired`, `used`, `revoked` or `invalidated` (secret changed). It never shows the code or the verifier. By default it lists usable and recently unusable rows. `--all` shows every retained row.
- **Revocation.** `invitations revoke INVITATION_ID` takes the ID, never the code:

  ```sql
  UPDATE server_invitations SET state = 'revoked', state_changed_at = :now
  WHERE invitation_id = :id AND state = 'active' AND expires_at > :now
  ```

  The command reports `revoked`, `already unusable` (with the effective state) or not found (exit 4). Revocation and redemption serialise through their conditional UPDATEs. Revocation cannot undo a completed enrollment; the resulting node is withdrawn or deleted separately.
- **Expiry.** Expiry is evaluated at every claim (`expires_at > now`, so `now == expires_at` is invalid), whatever the maintenance schedule. Expiry therefore works with maintenance disabled.
- **Cleanup.** The existing periodic and manual cleanup deletes rows that are `used`, `revoked`, expired, or have a stale `secret_id`. Deletion happens at the next cleanup cycle, and no tombstones are kept. A future code equal to a pruned one is an independent new credential. Cleanup reports only non-secret aggregate counts, as additive fields. Existing cleanup and stats fields keep their meanings.

### 7.5 Guessing analysis and the security invariant

With HMAC lookup, each guess is cheap, so the bound comes from the attempt budget, the lifetimes and the active count. The success probability is approximately P ≈ G·A / 36⁸, where G is the number of guesses made while invitations are valid and A is the number of active invitations. The figures below are long-run figures and were independently re-checked. With fixed windows of length W and budget B, the exact bound for an invitation of lifetime T is G ≤ (⌈T/W⌉ + 1)·B. For example, one default 10-minute invitation can face 660 guesses rather than 600 (P ≈ 2.3 × 10⁻¹⁰). At the configuration ceiling (W = 3,600, B = 7,200), a 60-second invitation can face 14,400 guesses (P ≈ 5.1 × 10⁻⁹). Within the §4.1 ceilings, every configuration stays below 10⁻³ per year.

| Scenario | G | A | P |
| --- | --- | --- | --- |
| Defaults (60/min global): one 10-minute invitation | 600 | 1 | 2.1 × 10⁻¹⁰ |
| Defaults: 8 concurrent 10-minute invitations | 600 | 8 | 1.7 × 10⁻⁹ |
| Defaults: 8 concurrent 60-minute invitations | 3,600 | 8 | 1.0 × 10⁻⁸ |
| Household: 12 × 10-minute invitations per year | 7,200 | 1 | 2.6 × 10⁻⁹ per year |
| Pathological: 8 invitations always active for a year, at 60/min | 3.15 × 10⁷ | 8 | 8.9 × 10⁻⁵ per year |
| Configuration ceilings: 32 always active for a year, at 120/min | 6.31 × 10⁷ | 32 | 7.2 × 10⁻⁴ per year |
| Limiter ineffective: 3,700 req/s (audit V8) against one 10-minute invitation | 2.2 × 10⁶ | 1 | 7.9 × 10⁻⁷ |

**Normative invariant.** Every request in private mode that takes the enrollment branch (§9.1 step 3) is handled as follows:

1. It is first counted against its source's per-IP window. If the per-IP budget is exhausted, the request is denied and the global budget is not touched.
2. Otherwise the request must take one global token. If none remains, it is denied.
3. Only a request holding a global token proceeds to header parsing, secret read, verification or lookup.

Consequently, every invitation guess that reaches verification has consumed a global token, whatever its outcome: malformed, missing header, wrong, expired or valid. Both counters are checked and incremented synchronously on the event loop, so each check-and-increment is atomic.

The global budget is the security control. Per-IP limits are a fairness control that protects the global budget from a single source. They are best effort and MUST NOT be relied on as a security boundary.

A distributed attacker can exhaust the global budget and temporarily deny legitimate enrollment. This is accepted for a small private deployment. Admitted nodes are not affected, because ordinary authentication has no invitation budget.

## 8. Private enrollment protocol

### 8.1 Endpoint

```http
POST /enroll HTTP/1.1
Host: private.example.net
Content-Type: application/json
X-ARQS-Server-Invitation: R8TW-4N6Q

{"node_name":"phone"}
```

- **Request.** The body uses the existing `RegisterRequest` schema (`node_name`, optional, at most 255 characters). The invitation travels only in the HTTP header `X-ARQS-Server-Invitation`. That header is a transport header. It is distinct from packet `headers` and from application envelopes.
- **Success.** HTTP 200 with the existing `RegisterResponse` body: `node_id`, `api_key`, `default_endpoint_id`. There is no confirmation header, and the invitation is never echoed.
- **Name choice.** `/enroll` is a distinct verb from "register". It avoids the `/register/` trailing-slash redirect neighbourhood. Because it is a different path, older servers and public servers answer it with an ordinary "unknown route" 404 and create no state.
- **Mode availability.** The route is registered only in private mode, which is fixed per process. On a public server the route does not exist, and FastAPI returns its ordinary 404 (`{"detail":"Not Found"}`), the same as for any unknown path. On a v0.1.9 server the result is the same. Neither creates a node.
- **Credentials accepted.** Invitations are accepted only in that header, never in query strings, paths, bodies, `Authorization` or `X-ARQS-API-Key`. A request to `/enroll` that carries `X-ARQS-API-Key` or an `Authorization: Bearer arqs_…` value is denied with the generic 404, without any KDF. A node key never acts as an invitation and never selects the created identity. Other `Authorization` values, such as upstream Basic credentials, are ignored.
- **Scope.** An invitation is valid only for `POST /enroll`. It is never valid for `/register`, `/health`, `/stats`, inboxes or any other operation.

### 8.2 `POST /register` in private mode

In private mode, `POST /register` is not routed. The gate denies it with the generic 404 for every caller, **including admitted nodes**. An admitted node therefore cannot create additional nodes. Public-mode `/register` keeps its exact existing contract.

### 8.3 Processing and transaction ordering

1. **Gate, before routing** (§9.1):
   - IP policy;
   - per-IP limiter, then global limiter (a per-IP rejection does not consume a global token; §7.5 invariant);
   - exactly one `X-ARQS-Server-Invitation` field;
   - shared parser;
   - secret read;
   - verifier computation;
   - a preliminary indexed lookup in a short-lived session: `state = 'active' AND expires_at > now AND secret_id = current`.

   Any failure produces the generic 404. On success, the gate stores `(invitation_id, verifier, secret_id)` in a server-internal request state that cannot be set by headers, and dispatches the request.
2. **Route.** The `/enroll` handler MUST return the generic 404 unless the gate-set enrollment state is present. It MUST ignore any node principal (N-06). Request bodies over 4 KiB are rejected before parsing. A caller holding a valid invitation receives ordinary validation errors (422 or 413), and **the invitation is not consumed**.
3. **Before any DML.** The route generates the API key and computes its PBKDF2 hash. This takes about 125 ms and runs under the KDF limiter (§9.5). No database lock is held during this step. `/enroll` is an `async def` handler. It performs the KDF through the limiter, then runs steps 4–6 as one synchronous function through `run_in_threadpool`.
4. **Single transaction.** The route session has executed no DML yet, so pysqlite begins the transaction at the first DML:
   1. **Claim:**

      ```sql
      UPDATE server_invitations SET state = 'used', state_changed_at = :now
      WHERE invitation_id = :id AND verifier = :v AND secret_id = :sid
        AND state = 'active' AND expires_at > :now
      ```

      This statement is the first DML. If `rowcount` is not 1, roll back and return the generic 404.
   2. `INSERT` the node with `status = 'active', private_admitted = 1`.
   3. `INSERT` the default endpoint, exactly as `/register` creates it.
   4. `UPDATE server_invitations SET redeemed_node_id = :node_id WHERE invitation_id = :id`.
   5. `COMMIT`.

   The write lock is held for milliseconds. `BEGIN IMMEDIATE` is not needed here, because no SELECT precedes the claim within the transaction. The audit verified this with 16 processes over 3 runs, each time with exactly one winner and no lock errors. A regression test MUST detect a change in driver isolation mode.
5. **Shared node creation.** Node and endpoint creation is factored into a function shared with `/register`. It takes `private_admitted` as a parameter, and `/register` passes 0.
6. **Failure handling.**
   - Any failure before COMMIT rolls back everything, including the claim. A still-valid invitation remains usable.
   - If the invitation expired, was revoked, was purged by `make-public`, or was claimed by a concurrent request between the gate check and the claim, the result is the generic 404 and no node or endpoint exists.
   - A successful COMMIT consumes the invitation permanently, even if the response is never delivered.
   - No error contains the invitation, the verifier or the new key.
   - The admission flag and both identity rows commit together. A partial or unadmitted enrolled node is never visible.

### 8.4 No fallback; lost responses

- Private enrollment never falls back to `/register`, in the server or in the clients.
- **Lost response.** If the connection fails after COMMIT, or an intermediary replaces the response (for example with a 503 after an upstream timeout), the invitation is consumed and the key is lost. Client libraries MUST NOT retry enrollment automatically. They report an unknown outcome (§15.6). The user or application may make one *explicit* retry with the same invitation, which can never create a second node. If that retry returns 404, the operator:
  1. finds the orphan, using `invitations list` (`redeemed_node_id`) or `nodes list --admission admitted`;
  2. deletes it with `nodes delete`;
  3. issues a new invitation.
- The same procedure applies when the client receives the response but fails to store it.
- No credential-recovery or replay protocol exists. This is deliberate.

## 9. HTTP access gate (private mode)

### 9.1 Placement and order

The existing HTTP middleware becomes the single access gate. In public mode it behaves exactly as today, except for the effective-IP correction and the rewrite warning (§11). In private mode it processes every request in this order, before routing, body parsing, framework validation, redirects or documentation serving:

1. **Rewrite detection (N-05).** If the ASGI client address does not parse as an IP address, or the client port is `0`, return the generic 404 and log `proxy_rewrite_detected` (rate-limited). A port of `0` is Uvicorn's marker for a rewritten client, and either condition indicates the misconfiguration described in §11.0.
2. Compute the effective client IP (§11), then apply the IP policy. A denied IP receives the **generic 404**. In public mode the existing 403 JSON response is kept.
3. **Enrollment branch (N-06).** If the decoded path (`scope["path"]`, the same value the router matches) is `/enroll` or `/enroll/`, the request takes the enrollment branch and never runs node authentication. This applies to every method and query variant:
   - `POST /enroll` with an empty query string runs the enrollment checks (§8.3 step 1).
   - Every other method, a trailing slash, or any query string receives the generic 404, with no node authentication and no change to any invitation.

   Percent-encoded forms that decode to these paths (for example `/%65nroll`) are covered, because matching uses the decoded path. As a second line of defence, the `/enroll` handler refuses to run without gate-set enrollment state (§8.3 step 2).
4. Otherwise, if the path is `/register`, return the generic 404.
5. Otherwise, run node authentication (§9.2, §9.5). On success, attach the request-scoped principal (§9.6) and dispatch. On any failure, return the generic 404.

New routes inherit protection with no per-route action. No unauthenticated request body is read.

### 9.2 Credential extraction and precedence (server)

Header names match case-insensitively, as in HTTP generally.

- **Public mode.** Exactly the existing behaviour:
  - `X-ARQS-API-Key` wins if present (first field);
  - otherwise `Authorization: Bearer <token>`;
  - `server.api_key_header` keeps its current observability-only effect.

  Rejecting duplicate fields in public mode is intentionally **not** changed in this release, for compatibility. No shipped client sends duplicates.
- **Private mode.** These rules apply in order:
  1. More than one `X-ARQS-API-Key` field, or a value containing `,`, produces the generic 404.
  2. If exactly one `X-ARQS-API-Key` field is present, it is the credential. An `Authorization` header is then ignored, which allows upstream Basic or other schemes to be forwarded unchanged, **unless** its value is `Bearer arqs_…`. Two ARQS credentials are ambiguous and produce the generic 404.
  3. If `X-ARQS-API-Key` is absent: exactly one `Authorization` field with scheme `Bearer` (case-insensitive) and a token beginning with `arqs_` is the credential. More than one `Authorization` field produces the generic 404. Any other `Authorization` value means no credential.
  4. The credential's shape is validated before any database work: `arqs_<uuid>_<token>`, at most 256 characters, no whitespace or control characters.
  5. `server.api_key_header` must be the default value, as enforced at startup (§4.2). There is a single extractor, shared by the gate and the dependencies.

### 9.3 Generic denial response

Every private-mode denial is the same:

- status `404`;
- body `Not Found` (fixed plain text);
- `Content-Type: text/plain; charset=utf-8`;
- `Cache-Control: no-store`.

The response never includes `WWW-Authenticate`, `Allow`, `Location`, an ARQS-specific header, a JSON `detail`, a reason, remaining-attempt information, or a schema reference. HEAD responses omit the body, as HTTP requires.

The denial covers:

- missing, malformed, unknown or invalid credentials;
- duplicate or ambiguous credentials;
- unadmitted, disabled, revoked or blacklisted nodes;
- denied IPs;
- invitation problems: missing, malformed, wrong, expired, used, revoked, invalidated or rate-limited;
- credentials used on the wrong path;
- `/register`;
- unknown paths.

For unauthorised callers, real and unknown routes are indistinguishable at the application level. Admitted callers keep useful route errors (401, 403, 404, 409, 422, 429) exactly as today. A valid invitation holder may see enrollment validation errors after the preliminary check.

### 9.4 Framework surface

- In private mode the application is constructed with `docs_url=None`, `redoc_url=None` and `openapi_url=None`. This applies to admitted callers too.
- The gate intercepts trailing-slash redirects (307), method-not-allowed (405 with `Allow`), `OPTIONS`, `HEAD`, parser 422s for unauthenticated requests, and any future mounted application, because it runs first.
- **Any exception raised inside the gate** produces the generic 404 and a local error log, never Starlette's default 500.
- No delays, connection drops or constant-time padding are added.

### 9.5 KDF offloading and concurrency bound

- **Mechanism (N-07).** One process-wide `anyio.CapacityLimiter(min(8, max(1, os.cpu_count())))` limits KDF work. The value is recorded in the implementation report. Every PBKDF2 operation runs from async code as `anyio.to_thread.run_sync(fn, limiter=kdf_limiter)`, never on the event loop and never by acquiring a lock inside a worker thread. This covers gate verification and `/enroll` key hashing. Waiting for a permit happens on the event loop, under `anyio.fail_after(10)`. Waiting requests therefore never occupy the shared AnyIO thread pool (40 threads by default).
- A gate request that cannot obtain a permit within 10 seconds receives the generic 404 and a `kdf_saturated` log entry.
- An `/enroll` request that has passed the invitation pre-check and then times out waiting for a permit receives `503 Service Unavailable` (plain text, `no-store`). On the server side this happens before any DML, so the server has not consumed the invitation. This is a statement about server behaviour only. A client cannot tell an ARQS 503 from an intermediary's 503, so clients MUST treat a 5xx from `/enroll` as an unknown outcome (§15.6).
- Requests with an unknown `key_id` never reach the KDF.
- Each private request performs **at most one** API-key PBKDF2 verification.
- Public mode keeps its existing dependency-based KDF unchanged.

### 9.6 Request-scoped principal and route revalidation

- On success, the gate sets an internal principal: `node_id`, `key_id`, and the `api_key_hash` string verified at that moment. The hash is never logged, serialised or exposed, and its `repr` excludes it.
- No header, query value or body field can set or influence the principal.
- In private mode, `require_node` and `require_node_context` do not re-run the KDF. Instead they **re-load the node by `node_id` in the route's own session** and re-check:
  - `status == 'active'`;
  - not blacklisted;
  - `private_admitted == 1`;
  - `api_key_hash` equal to the principal's.

  Any failure produces the generic 404. ORM objects are never shared across sessions. No database connection is held across a long-poll wait.
- In public mode these dependencies behave exactly as today.

### 9.7 Observability in private mode

- `/health` and `/stats` require an admitted, authenticated node, as every route does.
- After admission, the existing `[observability]` settings apply:
  - `public` means any admitted node may call the endpoint;
  - `node_api_key` is already satisfied, so no second KDF runs;
  - `off` remains off (the route's existing 404 JSON is returned to the admitted caller).
- Response schemas are unchanged. No membership counts are added.
- There is no unauthenticated health exception. Container health checks use the local `health` CLI command, or an admitted monitoring node over HTTPS.

### 9.8 Authorization revalidation guarantees

These guarantees replace Draft 1's unspecified "documented revocation guarantees":

1. **Per-request boundary.** Admission, status, blacklist and key-hash checks read current database state on every request. Nothing positive is cached: the mode is the only cached access state, and it is fixed per process. A request whose gate or dependency check begins after a withdrawal, disable, revoke or rotation has committed is denied.
2. **In-flight requests.** A request that has already passed its route-dependency check may complete its operation, including a write committed after the withdrawal. Its linearisation point is the check. The window is bounded by the route's own execution time. Withdrawal does not cancel operations already executing, and it cannot recall bytes already sent.
3. **Long poll.** Each fetch iteration opens a fresh short-lived session. It MUST evaluate authorisation and read deliveries in **one read snapshot**. Two forms are compliant:
   - **One statement:** `FROM nodes LEFT JOIN deliveries … WHERE nodes.node_id = :id AND <status, admission (private mode), api_key_hash = principal hash>`. Zero rows means unauthorised. A row with NULL delivery columns means authorised with no deliveries.
   - **Two statements inside an explicit read transaction** (`BEGIN` … `COMMIT`) on one connection.

   Two autocommit statements are **not** compliant: under pysqlite each one reads its own snapshot, so a delivery committed after a withdrawal could be returned (verification V3). The linearisation point of each iteration is its snapshot. Blacklist membership is checked against the process's static configuration, which changes only on restart.
   - If authorisation no longer holds, the poll ends immediately with the generic 404, and no delivery is returned.
   - Withdrawal and deletion happen in the CLI, a separate process, and the notifier is process-local. Iterations occur on each wake or at the deadline. The worst-case delay before a withdrawn poll ends is therefore ≤ the effective long-poll wait (≤ the runtime `long_poll_max_seconds`, default 30 s). No data is disclosed in that interval.
   - Comparing the hash detects key rotation without a KDF, because rotation keeps `key_id` (§3).
   - In public mode the long poll is unchanged. Applying the same recheck in public mode is deferred (Appendix A, F-12).
4. **IP rules** keep the existing cache lag of about 0.5 s (runtime marker).
5. Withdrawal never deletes or ACKs data.

## 10. Packets and links involving unadmitted nodes (private mode only)

- **Packet submission.** `send_packet` extends the existing destination check (`dest_node is None or dest_node.status != 'active'`) with `or not dest_node.private_admitted` in private mode. The failure reuses the existing response: 403 `{"detail":"destination node not active"}`. No new error code is added and nothing further is disclosed.
- **Idempotency.** The existing ordering is preserved: destination checks run before packet-id duplicate detection. A retry of an already-accepted packet whose destination has since been withdrawn therefore receives 403 instead of `duplicate`. This matches today's behaviour for a destination that has since been disabled. The originally queued packet remains queued. Senders and AppKit must treat a 403 on retry as "not newly accepted", not as proof that the original was dropped. The current AppKit outbox classifies this 403 as permanent. That is acceptable only because AppKit remains public-only in this release (§15.9); it must be revisited before AppKit gains private support (I-4).
- **Concurrent submission.** A send whose destination check passed before a withdrawal committed may still enqueue its packet (§9.8 item 2). Such packets are retained like any other queued packet.
- **Queue limits.** Queued packets for unadmitted nodes count against the existing per-endpoint, per-node and global limits until they expire or are cleaned up. Limits and expiry are unchanged.
- **Link redemption.** When a code's source endpoint belongs to a node that is missing or unadmitted, redemption rolls back, leaving the code active, and returns the existing 409 `{"detail":"source endpoint unavailable"}`. The redeemer is necessarily admitted, because of the gate. Existing links are untouched. An admitted node may still list and revoke links involving unadmitted nodes, as today.
- **Public mode.** None of these checks run in public mode, whose behaviour is unchanged.

## 11. Effective client address and trusted proxies

This section fixes the existing spoofing defect in this release. The corrected logic applies in **both** modes, and IP blocking, the invitation limiter and request logs all use it.

0. **ARQS alone interprets forwarded headers (N-05).**
   - The server MUST run with Uvicorn's proxy-header processing disabled: `--no-proxy-headers`, or `proxy_headers=False` when launched programmatically. The "direct peer" below is then the real TCP peer.
   - The shipped Dockerfile `CMD` adds `--no-proxy-headers`. Documentation for non-Docker launchers states the same requirement, and states that `FORWARDED_ALLOW_IPS` has no effect on ARQS's trust decisions.
   - Private mode detects the misconfiguration per request and denies (§9.1 step 1). In public mode, the same condition produces a rate-limited warning log only, and the request is processed as today.
   - **Compatibility.** Docker deployments receiving published-port traffic see no change. A deployment that relied on Uvicorn's implicit rewrite (a local or sidecar proxy with ARQS `trusted_proxies = []`) will see `127.0.0.1` as every client until it adds `trusted_proxies = ["127.0.0.1"]` and the correct forwarded header. Uvicorn will no longer apply `X-Forwarded-Proto`. The only ARQS-visible effect is the scheme in framework-generated absolute URLs, such as the public-mode trailing-slash 307 `Location`, which clients never follow. All of this goes in the same release note as the rest of §11, with the upgrade check "if your proxy connects from loopback, configure ARQS trust".
1. **Trust decision.** If the direct peer is not in `trusted_proxies`, the effective IP is the direct peer, and every forwarded header is ignored.
2. **Header selection.** The first configured name in `trusted_forwarded_headers` that is present on the request is authoritative. Later names are not consulted, even when the chosen header is malformed. A client cannot choose among headers this way.
3. **`X-Forwarded-For` (chain semantics).** Concatenate every field in order, split on commas, and trim each entry.
   - Walk the entries **from right to left**, starting from the direct peer as the current trusted hop.
   - For each entry, parse it as an address. If the parsed address is a trusted proxy, continue left. Otherwise it is the effective IP; stop.
   - If every entry is trusted, the effective IP is the left-most entry.
   - If an entry encountered during the walk is malformed, the effective IP is the nearest trusted hop already verified, and an aggregated warning is logged.
   - Entries to the left of the first untrusted address are never parsed.
   - At most 32 entries and 4 KiB of header text are examined. Beyond that, the header is treated as malformed.
4. **Single-address headers** (for example `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`). The header must contain exactly one field holding exactly one address. Otherwise it is malformed, and the effective IP is the direct peer. These headers are appropriate only when the trusted proxy always overwrites them. RFC 7239 `Forwarded` is not supported. If configured, it always parses as malformed.
5. **Address parsing.**
   - Accepted forms: bare IPv4; bare IPv6; `[IPv6]` with an optional `:port`; IPv4 with `:port`.
   - Ports are discarded.
   - IPv4-mapped IPv6 normalises to IPv4.
   - Zone identifiers, `unknown`, obfuscated identifiers and anything else are malformed.
   - Matching against rules uses the normalised form.
6. **Configuration checks.**
   - Private mode rejects invalid proxy entries and catch-all networks (§4.2).
   - A warning is logged when `trusted_proxies` is non-empty and more than one forwarded header is configured.
   - The documentation MUST warn that listing a header the proxy does not set lets clients spoof it. For example, the default list includes `x-real-ip` while nginx sets only `X-Forwarded-For`.
   - The documentation MUST warn that trusting a Docker bridge network can make every container peer a trusted proxy.
7. **Compatibility and migration.**
   - Shipped configurations use `trusted_proxies = []` and are unaffected.
   - Deployments behind a proxy that overwrites `X-Forwarded-For` with one address see no change.
   - Deployments behind an *appending* proxy change from a spoofable value to the real client address. This is the intended fix and MUST appear in the release notes.
   - Multi-hop deployments, where only the last proxy is trusted, now see the next hop's address (for example a CDN edge). They must add every intermediate proxy range to `trusted_proxies`, or use a provider single-address header that their trusted proxy guarantees.
   - Operators SHOULD re-check IP rules after upgrading.
8. **No provider dependency.** ARQS gains no Cloudflare-specific code. `CF-Connecting-IP` is simply a header name an operator may configure.

## 12. Abuse controls and bounded work

- **Enrollment limiter.** The limiter is in memory, per process. This is valid because of the single-process topology (§4.8).
  - The global counter and per-IP counters use fixed windows of `invitation_attempt_window_seconds`.
  - Bursts at a window boundary are at most twice the budget. The §7.5 analysis uses long-run rates.
  - The per-IP table is capped at 10,000 entries and purged at each window roll. When it is full, new IPs are counted only against the global budget.
  - Counters reset on restart. This is accepted and documented.
  - Rate-limited requests get the generic 404, with no `Retry-After` and no count of remaining attempts.
- **Documented trade-off.** Shared or NAT addresses can hit the per-IP limit. The documented recovery is to wait for the window to pass. The control is not to be disabled.
- **Ordinary authentication.** It has no invitation budget, so enrollment exhaustion never locks out admitted nodes.
- **Cheap rejection before expensive work.** Credential shape and length checks, the exact-one-field rules and the indexed `key_id` lookup all run before the KDF. Oversized or malformed values never reach the KDF. Unauthenticated bodies are never parsed.
- **Body limits.** Request body limits in general remain infrastructure configuration at the reverse proxy. The ASGI gate does not prevent bandwidth or buffering costs, and the documentation says so. `/enroll` applies its own 4 KiB body cap (§8.3).
- **Database writes.** Rejected enrollment attempts perform no database writes. The limiter does not use the database.
- Broader public-relay abuse hardening is out of scope (§16.4).

## 13. Logging and diagnostics

- **Never logged:** raw invitations, API keys, bearer tokens, verifiers, the HMAC secret, additional-header values, registration or enrollment bodies, or exception payloads that could contain any of these.
- **Denied requests in private mode:**
  - the path is truncated to 256 characters and control characters are escaped;
  - the query string is replaced by its length;
  - the denial reason is logged locally from a fixed vocabulary, for example `no_credential`, `bad_credential`, `unadmitted`, `ip_denied`, `invitation_invalid`, `invitation_rate_limited`, `register_disabled`, `kdf_saturated`, `gate_error`;
  - logging is rate-limited to at most one line per reason per second, plus a periodic aggregate count line.
- **Successful enrollment** logs `invitation_id`, the new `node_id` and the effective IP.
- **Public-mode** logging is unchanged.
- Node IDs are non-secret administrative identifiers. A caller-supplied ID is never treated as proof of identity.
- The implementation report MUST include a review of Uvicorn, container and CI or test logs for leakage, not only application logs.

## 14. Local administrative CLI

All commands follow the existing Typer structure, local database access, `--json` support and exit codes (3 validation, 4 not found, 5 conflict, 1 other). None is reachable over HTTP. The entry point is `python -m app.cli`, run inside the container as `docker compose exec arqs-server python -m app.cli …`.

### 14.1 Commands

| Command | Behaviour |
| --- | --- |
| `access status [--json]` | Read-only. Reports: config path and existence; declared mode; latch mode and `changed_at`; expected-mode guard; the mode the server would run in or the reason it would refuse; secret path, presence and `secret_id`; active invitation count; admitted and unadmitted node counts by status. It runs even when the configuration is invalid, and reports the error. |
| `access make-public [--yes] [--json]` | §4.5.2 |
| `invitations create [--ttl-seconds N] [--label TEXT] [--json]` | §7.3 |
| `invitations list [--all] [--json]` | §7.4 |
| `invitations revoke INVITATION_ID [--json]` | §7.4 |
| `nodes approve NODE_ID [--json]` | Sets admission to 1. Idempotent, and reports prior and new state. Warns when the node's status is not `active` or the node is blacklisted, because approval does not override those. |
| `nodes withdraw NODE_ID [--json]` | Sets admission to 0. Idempotent. Non-destructive (§6.5). |
| `nodes approve-existing [--yes --expect-count N] [--json]` | One-time bulk approval (§6.3) |
| `nodes delete NODE_ID [--yes] [--json]` | Local administrative deletion (§14.3) |
| `nodes list [--status S] [--admission admitted\|unadmitted] [--limit N] [--json]` | Gains a `private_admitted` field and filter. Existing fields keep their meanings. |
| `nodes show NODE_ID [--json]` | Gains `private_admitted`. Existing fields keep their meanings. |
| `health [--json]` | Gains `access_mode`. |
| `cleanup run [--json]` | Gains invitation cleanup counts. |

### 14.2 CLI consistency rules

- If the CLI's configuration is invalid, or the expected-mode guard fails, every command except `access status` refuses to run (exit 3).
- If the configuration is valid but disagrees with the latch, every command prints a stderr warning. `invitations create` refuses with exit 5.
- The CLI never performs a public → private transition. Creating the first invitation on a new private installation therefore requires starting the server once in private mode.
- Admission commands work in either mode.
- Approval and withdrawal identify nodes only by UUID, never by name or IP address.
- No admission command prints an API key.
- The documentation explains how an operator matches a device's local identity file (`node_id`) to the CLI listing.

### 14.3 Administrative node deletion

- **Shared cascade.** Extract the self-deletion body of `DELETE /identity` (`main.py:347-460`: counts, `db.delete(node)`, commit, relying on FK `ON DELETE CASCADE` with `foreign_keys=ON`) into one shared service function. Both `DELETE /identity` and `nodes delete` call it. The response and output include the same counts. The invitation's `redeemed_node_id` becomes NULL through `ON DELETE SET NULL`. Admission disappears with the row.
- **Safeguards.** The command first prints the node's ID, name, status, admission, endpoint count, active link count and queued inbound packet and byte counts (reusing `get_node_detail`). It then requires confirmation: interactively, the operator types the full node ID. Non-interactively, `--yes` is required. Exit 4 means not found.
- **Recommended order.** Withdraw admission (or disable the node) first, then delete. A node deleted while it has requests in flight may make those requests fail. For example, a concurrent send may receive the existing 409 collision response from the IntegrityError path, and a long poll will end with the generic 404.
- Deletion is never exposed over HTTP. It remains distinct from non-destructive withdrawal.

## 15. Client libraries

The mandatory deliverables are the canonical libraries `apis/arqs_api.py` (Python, standard library only) and `apis/kotlin` (no new dependencies). Python and Kotlin rules are equivalent unless stated otherwise.

### 15.1 Compatibility

When the new options are omitted, constructors, `from_identity_file`, `register`, `health`, `stats`, identity files and transport policies behave and serialise exactly as today. New parameters are added as keyword-only arguments in Python and as trailing defaulted parameters in Kotlin.

The Kotlin release MUST either preserve the previous JVM constructor signature (an explicit secondary constructor or `@JvmOverloads`) or document the binary break according to release policy. Making `ARQSConnectionError` `open` is source- and binary-compatible.

Existing hardening MUST be preserved:

- response-size limits;
- timeouts and cancellation;
- redirect refusal;
- no connection retries;
- the Kotlin 503 rewrite;
- the credential lifecycle lock and revision mechanism;
- trace allowlisting.

### 15.2 API surface

**Python:**

```python
ARQSClient(base_url, *, ..., private_server: bool = False,
           additional_http_headers: Mapping[str, str] | None = None)
ARQSClient.from_identity_file(base_url, identity_path, *, ..., private_server=False,
                              additional_http_headers=None)
client.enroll(invitation: str, node_name: str | None = None, *, adopt_identity: bool = True) -> NodeIdentity
client.health(*, authenticated: bool = False) -> HealthStatus
client.stats(*, authenticated: bool = False) -> ServerStats
client.set_additional_http_headers(headers: Mapping[str, str] | None) -> None
client.additional_http_header_names -> tuple[str, ...]          # names only, never values
class ARQSEnrollmentOutcomeUnknownError(ARQSConnectionError)
```

**Kotlin:**

```kotlin
ARQSClient(baseUrl, ..., privateServer: Boolean = false,
           additionalHttpHeaders: Map<String, String> = emptyMap())
suspend fun enroll(invitation: String, nodeName: String? = null, adoptIdentity: Boolean = true): NodeIdentity
suspend fun health(authenticated: Boolean = false)    // existing
suspend fun stats(authenticated: Boolean = false)     // existing
fun setAdditionalHttpHeaders(headers: Map<String, String>)
val additionalHttpHeaderNames: List<String>
class ARQSEnrollmentOutcomeUnknownError : ARQSConnectionError   // ARQSConnectionError becomes open
```

Semantics:

- `enroll` requires `private_server=True` / `privateServer = true`. Otherwise it raises locally before any I/O.
- `register` on a private client raises locally. It never attempts open registration.
- A private client never infers or changes its mode from server responses.
- The mode is fixed when the client is constructed and is set explicitly before enrollment, so private security does not depend on the consumed invitation.
- An already-approved public identity can be loaded into a private client without registering again. Node ID and endpoint IDs are preserved.

### 15.3 Transport security (secret-bearing requests)

1. **Definition.** A request is *secret-bearing* if it does any of the following:
   - carries a node key;
   - carries an invitation;
   - carries **any** configured additional header;
   - targets an operation that returns credentials (`/register`, `/enroll`, `/identity/rotate-key`).

   Every application request from a private client is treated as secret-bearing. Transport probes are excluded; they are always credentialless (§15.7).
2. **Default.** A secret-bearing request to an `http:` base URL is refused before any connection is opened (`ARQSInsecureTransportError`) unless the client's `transport_policy` is `allow_http`, or the legacy exemption in item 3 applies. `allow_http` is the explicit per-server override, because a client is bound to one server (§15.4).
3. **Local exemption (unchanged legacy rule, N-02).** For a *public* client with *no additional headers*, the transport check is exactly today's. It applies to authenticated requests and to `/register`, and in Kotlin also to `/identity/rotate-key`. The existing `prefer_https` + `allow_local_http_auth` local-address exemption applies to all of these, including `health`/`stats` with `authenticated=True`. Legacy default-policy registration, rotation and authenticated calls to `http://127.0.0.1` and LAN servers therefore keep working. Each library keeps its existing local-address definition; the Python/Kotlin difference noted in §3 is pre-existing and unchanged.

   The exemption never applies to a private client, to `/enroll`, or to any request from a client with additional headers configured. For those, only `transport_policy = "allow_http"` permits HTTP. Private, loopback and link-local addresses never weaken their rules. Tailscale CGNAT addresses were never exempt.
4. **TLS.** HTTPS uses the platform's standard certificate and hostname verification. The libraries never disable verification and never downgrade from HTTPS to HTTP automatically.
5. **Redirects and retries.** 301, 302, 303, 307 and 308 responses are never followed and never re-sent, even to the same origin. There are no hidden retries.
6. **Unchanged cases.** Public clients without additional headers keep their exact existing transport behaviour.

### 15.4 Credential scoping and origin binding

- When `private_server` is set or additional headers are configured, the client records its normalised base URL (scheme, lowercase host, effective port, path) at construction, or at the first `set_additional_http_headers` call.
- In Python, every request compares the current `base_url` with the recorded value. On mismatch it raises `ARQSError` before any I/O. This means reassigning `client.base_url` never transfers credentials.
- Kotlin's `baseUrl` is already immutable.
- For these clients, Python rejects URL userinfo, queries, fragments and non-HTTP(S) schemes at construction. Kotlin already rejects userinfo.
- Legacy public Python clients with only a node key keep today's mutable `base_url` behaviour, for compatibility. The documentation MUST recommend constructing a new client for a new server.
- Changing servers always means constructing a new client and supplying credentials for that server explicitly. Credentials, the private flag and the HTTP override never move between servers automatically.

### 15.5 Additional HTTP headers

- **Attachment.** The configured mapping is attached to every actual ARQS application request for that client: `register`, `enroll`, `health`, `stats`, `poll`, ACK, rotation, deletion and all the others. It is never attached to transport probes, and never copied into packet `headers`, data or metadata. The server does not interpret these headers.
- **Validation** is identical in both libraries and happens at configuration time:
  - Names must be RFC 9110 tokens, 1–128 characters.
  - Values must be 1–4096 bytes of visible ASCII (0x21–0x7E) plus internal space or tab, with no leading or trailing whitespace. CR, LF, NUL, other controls and obs-text are rejected.
  - At most 16 headers, with at most 8 KiB in total.
  - Names that differ only in case are duplicates and are rejected.
- **Reserved names** (case-insensitive) are rejected:
  - `X-ARQS-API-Key`, `X-ARQS-Server-Invitation`, and every name starting with `X-ARQS-`;
  - `Host`, `Content-Length`, `Transfer-Encoding`, `Connection`, `Keep-Alive`, `Upgrade`, `TE`, `Trailer`, `Expect`, `Proxy-Connection`, `Proxy-Authorization`;
  - `Content-Type`, `Content-Encoding`, `Accept`, `Accept-Encoding`, `User-Agent`;
  - `Forwarded`, every name starting with `X-Forwarded-`, `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`.
- **`Authorization` rule.** `Authorization` is **permitted** when the client's `api_key_header` is `X-ARQS-API-Key` (the default). This supports Basic-auth and token reverse proxies. It is **rejected** when `api_key_header` is `Authorization`. A configured `Authorization` value of the form `Bearer arqs_…` is always rejected, because it is ambiguous with native authentication (§9.2). Additional headers can never override enrollment credentials, node credentials or framing.
- **Snapshots.** The mapping is defensively copied. `set_additional_http_headers` validates the new mapping and swaps it atomically. Each request reads exactly one immutable snapshot, so concurrent rotation cannot produce a mixed client-ID/secret pair. Values never appear in `repr`/`toString`, equality diagnostics, traces or default serialisation.
- **Example configuration** (illustrative):

  ```text
  server URL = https://private.example.net
  private server = true
  additional HTTP headers:
    CF-Access-Client-Id     = [operator-provisioned ID]
    CF-Access-Client-Secret = [operator-provisioned secret]
  # or, for a Basic-auth reverse proxy (node auth stays in X-ARQS-API-Key):
    Authorization           = Basic [operator-provisioned credential]
  ```

  The same mapping works for a public server behind an upstream gate, with `private server = false`.

### 15.6 Enrollment behaviour

- The invitation is parsed locally with the shared parser (§7.1) before anything is sent. A malformed invitation is a local `ValueError` / `IllegalArgumentException`.
- The client sends `POST /enroll` with the canonical invitation header, plus any additional headers, and **no** node key, even if the client already holds one.
- The invitation is never stored in client state, identity files, traces, exceptions or ordinary headers, and it is discarded after the call. Languages with immutable strings cannot guarantee erasure from memory. The libraries avoid unnecessary copies and make no erasure claim.
- **Outcome classification (N-03).** Every `enroll` call ends in exactly one of these outcomes:
  - **Success.** A 2xx response with a complete, valid `RegisterResponse` body. The client adopts the identity under the existing lifecycle semantics (the Kotlin lifecycle mutex and revision check).
  - **Not enrolled.** Any 4xx, raised as `ARQSHTTPError`. If ARQS produced the response, this request did not consume the invitation. The library makes no claim about a 4xx generated by an intermediary.
  - **Unknown outcome: `ARQSEnrollmentOutcomeUnknownError`.** Everything else after request bytes may have been sent:
    - any 5xx, including 503, because its origin cannot be authenticated (a proxy may answer 502, 503, 504 or 520–524 after ARQS has committed);
    - connection loss or reset;
    - a timeout;
    - a truncated 2xx body;
    - a malformed or schema-invalid 2xx body;
    - an oversized 2xx body.

    The error carries the HTTP status when one exists. Its message says three things. The invitation may have been consumed. An *explicit* retry with the same invitation is safe, because at most one node can ever be created from it. If that retry succeeds, the earlier attempt created no node; if it returns 404, the administrator should look for an orphan with `invitations list` (`redeemed_node_id`) or `nodes list --admission admitted`.
  - **Ordinary errors.** Failures positively known to occur before anything was sent: local validation, DNS, connection refused, and TLS handshake or certificate failure.
  - **Kotlin cancellation.** Coroutine cancellation after dispatch propagates as `CancellationException` and is not wrapped. Its outcome is unknown, and this is documented.

  There is never an automatic retry, by the libraries or by any higher-level wrapper.
- **HTTP 404** from `/enroll` is an `ARQSHTTPError` (404). Its documentation lists the possible causes: an invalid, expired, used or rate-limited invitation; a denied IP; an upstream refusal; an incorrect URL; or a server that is too old or in public mode. The client claims no specific reason. There is never a fallback to `/register`.
- A 404 from a previously working private client may mean withdrawal, credential failure, a URL change, server misconfiguration or an upstream refusal. Libraries never wipe identities, create replacement nodes or switch to public behaviour because of it.

### 15.7 Health and statistics

- Python gains `authenticated: bool = False`, matching Kotlin.
- On a private client, `health` and `stats` always send the node key, and fail locally if no key is set.
- On public clients, the default stays unauthenticated. `authenticated=True` supports `node_api_key` observability, subject to §15.3.
- **Probes.** `probe_transport` / `probeTransport` stay credentialless: no node key, no invitation and no additional headers. A verified HTTPS response, including a generic 404 or an upstream denial page, establishes only transport reachability. It never establishes ARQS availability, authentication or enrollment success. Probes recommend only an explicitly tested HTTPS origin, never an arbitrary redirect target. The existing probe contract is unchanged.

### 15.8 Redaction

- Before constructing `ARQSHTTPError` or `ARQSProtocolError`, each library replaces every occurrence of the following with `[REDACTED]`:
  - the node key and its bearer token;
  - the invitation (raw input, canonical and display forms);
  - every configured additional-header value;
  - a newly returned key.

  The fields scrubbed are `detail`, `response_json`/`responseJson`, `response_text`/`responseText` and `redirect_url`/`redirectUrl`.
- This applies to all clients, including legacy public ones. It is a strict improvement.
- Scrubbing is best effort for transformed reflections, such as percent- or HTML-encoded copies. The documentation tells consumers not to persist raw error bodies.
- Trace hooks keep allowlisted metadata. Header values are never traced.

### 15.9 Responsibilities

- **Library.** Validation, per-request transport enforcement, origin binding, immutable header snapshots, no retries or redirects, redaction, credentialless probes, and explicit private-mode and enrollment APIs. The libraries do **not** persist profiles, add platform-specific secure storage, or add dependencies.
- **Application.** Persist the server profile as a unit: URL, private flag, transport override, additional headers and node identity. Store secrets in protected storage (Android Keystore-backed storage, protected local configuration or secret provisioning). Re-ask for an HTTP override before applying it to a private or custom-header profile; never carry over a remembered public-mode `allow_http` decision. Always reconstruct a reloaded private identity with `private_server` / `privateServer` set. A private identity loaded into a client constructed without it silently gets public transport rules (I-2); the library cannot detect this, because identity files carry no profile. Never auto-register on a private profile. Present a 404 from a working private profile as a configuration or access problem, not as a permanent packet failure. Store only sanitised errors. Keep upstream credentials out of examples, Git, command histories, screenshots and reports.
- **Repository consumers.** AppKit (auto-registers, and classifies 404 as a permanent failure), the Discord adapters, the GUI (remembered per-server `allow_http`), the notifier scripts and the vendored copies stay public-only in this release unless they are explicitly upgraded under the rules above. The implementation report MUST list which consumers are upgraded and which are public-only. Untracked `clients/notifiers/arqs_notify_lite/*` belongs to another task and MUST NOT be modified.

## 16. Deployment guidance and threat model

### 16.1 What the feature protects

- A client that knows the URL but holds no valid invitation or admitted key:
  - cannot register;
  - cannot enroll;
  - cannot read inboxes, health or stats;
  - cannot perform endpoint operations;
  - cannot discover routes through application responses.
- A holder of a valid unredeemed invitation can enroll exactly one node until expiry.
- A holder of a stolen admitted key can act as that node until the key is rotated, or the node is withdrawn, disabled, revoked or deleted.
- Admission is not application trust. An admitted malicious node is constrained by endpoint authorisation and existing limits.

The feature makes no claim of anonymity, undetectability, DoS immunity, end-to-end encryption, or resistance to a compromised host, administrator or credential store. HTTP without TLS (outside a separately protected network) exposes invitations and keys. A TLS-terminating proxy sees credentials and metadata.

### 16.2 Residual fingerprinting

These remain outside the concealment guarantee and are documented as such:

- TLS, DNS and certificate details;
- proxy behaviour;
- framework-level responses to malformed HTTP (h11/httptools 400s);
- the `server: uvicorn` header;
- response timing. In particular, a known `key_id` with a wrong secret costs about 125 ms, compared with about 2 ms for an unknown `key_id`. Key IDs are random UUIDs that appear only inside issued keys.

Operators MAY add `--no-server-header` to the Uvicorn command for private deployments. The default Dockerfile is not changed. Constant-time padding is not added.

### 16.3 Reverse proxies and external authentication

- External authentication is optional and independent. Two examples follow; neither is a dependency.
  - **Cloudflare Access service tokens.** Configure them as additional headers. Verify current provider documentation at deployment time:
    - https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/
    - https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/origin-configuration/
  - **HTTP Basic-auth proxies** (nginx `auth_basic`, Caddy `basic_auth`, Traefik `basicAuth`). Configure `Authorization: Basic …` as an additional header while node authentication uses `X-ARQS-API-Key`. Forwarding that header to ARQS is harmless (§9.2).
- Lock origin access so Internet callers cannot bypass the proxy, and do not publish the private container port.
- Configure `trusted_proxies` and the forwarded header exactly as §11 requires.
- Disable proxy caching of API responses.
- Set upstream timeouts above the long-poll maximum.
- Use local CLI health checks rather than an anonymous `/health` exception.
- Recommend separate per-client upstream credentials where available. An upstream denial never deletes the ARQS identity. Upstream credential rotation needs no ARQS re-enrollment or relinking.
- Generic header support is validated with a local test reverse proxy. A real Cloudflare smoke test is optional, and the report must say whether it was actually run.

### 16.4 Public/private resource isolation

Private admission does not protect against a public instance exhausting shared disk, CPU, memory, network or power. For the Pumping Tracker default relay, run the public and private relays as separate processes with separate databases, configuration directories and volumes, and with bounded resources. Separate hosts reduce shared failure modes further.

Public-relay readiness is separate work and is not qualified by this feature's tests. It covers registration caps, request rates, endpoint and link limits, concurrent long polls, storage quotas, log quotas, stale identities, client backoff, monitoring and load testing. Lazy public registration, when the transport is enabled, is recommended for the application.

### 16.5 Operator workflows

- **New private instance:**
  1. Use a separate directory and volume.
  2. Set `[access] mode = "private"` and `ARQS_EXPECTED_ACCESS_MODE=private`.
  3. Put HTTPS ingress in front.
  4. Start the server and check `access status`.
  5. Perform the external post-deployment check (§4.6).
  6. Run `invitations create` and give the URL and code to the device.
  7. The device enrolls, stores its profile and identity, and confirms authenticated health.
  8. Repeat with a fresh invitation for each additional node.

  Endpoint links use the existing six-character link codes.
- **Existing public instance:**
  1. Back up and stop the server.
  2. Upgrade to the new code.
  3. Set private mode and the guard.
  4. Start the server. It migrates, then transitions.
  5. Approve nodes individually, or run `approve-existing` once.
  6. Reconfigure clients with private profiles and authenticated health.
- **Return to public:** stop the server, set `mode = "public"` explicitly, update the guard, run `access make-public`, then start the server.
- **Lost or compromised device:** see §6.2.
- **Lost invitation:** revoke it by ID and create a new one. If it was redeemed, inspect `redeemed_node_id`, then withdraw or delete that node.
- **Lost enrollment response:** see §8.4.
- **Upstream credential rotation:** update the client's additional headers.

## 17. Compatibility matrix

| Client | Server | Required behaviour |
| --- | --- | --- |
| Legacy | v0.1.9 public | Baseline unchanged. |
| Legacy | new public | Registration, authentication, observability, messaging, polling, ACK, rotation and deletion unchanged. Public IP denial keeps its 403 JSON response. The effective IP changes only for deployments with an appending trusted proxy (§11). |
| New, no new options | v0.1.9 or new public | Identical requests and behaviour. |
| New, private client, `enroll` | v0.1.9 or new public | Ordinary 404 from an unknown route. **No node is created.** No fallback. |
| New, additional headers | public behind a gate | Standard public behaviour once the gate passes. HTTPS is required unless the override is set. Basic-auth gates are supported. |
| New, private client | new private | Enrollment, node-key operations, authenticated health and stats as configured. |
| New, private client + headers | new private behind a gate | Both layers are independent; failure of either denies. |
| Legacy, unregistered | new private | `/register` returns the generic 404. AppKit initialisation fails safely. |
| Legacy, previously approved node | new private | Authenticated routes work. Legacy Python `health()` and `stats()` fail (no key is sent). Kotlin works with `authenticated = true`. |
| Any | new private, misconfigured | Startup refuses (§4.4) instead of serving publicly, except in the fresh-database limitation (§4.7). |

**Invariants.** `RegisterRequest`, `RegisterResponse`, registration status codes, existing API-key header conventions, packet versions and fields, link-code format, and ACK and delivery semantics are unchanged. No new field is added to any existing public payload, and there is no capability endpoint. The only HTTP additions are `POST /enroll` and the `X-ARQS-Server-Invitation` request header, both private-mode only. Private-mode unauthorised responses deliberately differ from the legacy public errors.

## 18. Test and validation plan

**General rules:**

- Use real temporary SQLite databases and real HTTP requests against disposable server processes. Because configuration loads at import, each configuration variant needs its own process, started with `ARQS_CONFIG` pointing at a temporary directory.
- Use real Python and Kotlin consumers.
- Use deterministic clocks for expiry boundaries where practical.
- Use synthetic credentials only.
- Never write beneath `arqs-server/data/` (§0.2). New server tests go in a new directory, for example `tests/private_access/`.
- Record a pre-change public regression baseline. All existing passing tests must keep passing, including the HTTP-hardening and interoperability suites.
- Distinguish compile checks from runtime tests, and record exact commands.

### 18.1 Configuration, latch and migration

- An absent `[access]` section with an old configuration and an old database starts public, and the latch is created as `public`.
- Each of the following, on a private-latched database, refuses to start with a diagnostic and serves nothing:
  - no `[access]` section;
  - `[acess]`;
  - `[access]` without `mode`;
  - `mod = "private"`;
  - `mode = "Private"`;
  - a wrong value type;
  - an unknown key;
  - an out-of-range value;
  - a missing configuration file;
  - the baked example configuration;
  - the wrong Compose overlay;
  - `mode = "public"` without `make-public`;
  - a mismatched `ARQS_EXPECTED_ACCESS_MODE`.
- Public → private at startup sets the latch and logs the transition. `make-public` enforces each precondition, deletes invitations, keeps admission flags and is atomic under injected failure. The full cycle public → private → public → private behaves as specified.
- The CLI consistency rules of §14.2 hold, and `access status` works with an invalid configuration.
- Migrate a populated v0.1.9 database containing active, disabled and revoked nodes, keys, endpoints, links, routes, link codes, queues, send events, runtime settings and IP rules. Afterwards, data and FK integrity hold, IDs are stable, keys still work, and public behaviour is unchanged.
- Repeated startups and CLI runs are idempotent. Concurrent server and CLI migrations serialise. This includes simultaneous first starts on a **fresh** database file, which must succeed with no `database is locked` failure once `busy_timeout` is set first (N-08).
- **DDL atomicity regression:** a fault injected mid-migration leaves the schema untouched. The test must fail if the explicit `BEGIN IMMEDIATE` is removed.
- The private server lock refuses a second private server process.
- Backup and restore are tested on a disposable database, and the restore note is verified.

### 18.2 Invitations and enrollment

- Generated codes match the alphabet and length.
- Shared-parser vectors are identical in the server, Python and Kotlin: accepted forms, lowercase, the hyphen, whitespace, six-character codes, confusables, other separators, over-length input and non-ASCII.
- HMAC storage: no plaintext in the database. Secret creation is concurrent-safe and no-clobber. An invalid present file fails startup. A missing file can be regenerated, and outstanding invitations then become `invalidated` and are cleaned up. A read-only absent file fails private startup. The secret never appears in output.
- TTL default, minimum and maximum, the `now == expires_at` boundary, and the active cap under parallel CLI creation (exact), plus collision retry.
- Successful enrollment returns the legacy response body, exactly one node and one default endpoint, admission 1 and the redeemed link. The new node works for endpoints, link codes, send, poll, ACK, rotation and deletion.
- Missing, malformed, wrong, expired, used, revoked, invalidated and rate-limited invitations all receive an identical generic 404, with no state created.
- An invitation used on any other path fails. **Path variants (N-06):** send an admitted node key plus a valid invitation to `POST /enroll?x=1`, `POST /enroll/`, `PUT /enroll` and `POST /%65nroll`. Each receives the generic 404, no node is created and the invitation is unchanged. Invoking the handler directly without gate state also yields the generic 404. A node key alone cannot enroll. A node key sent together with an invitation produces the generic 404. A link code cannot enroll, and an invitation cannot redeem a link.
- A valid invitation with an invalid or oversized body leaves the invitation unconsumed, and a corrected retry succeeds. Faults injected after the claim, after the node insert, after the endpoint insert and before commit all roll back atomically.
- Concurrent redemption across processes yields exactly one winner. Also test expiry between pre-check and claim, revocation racing the claim, `make-public` racing the claim, and a driver-isolation-mode regression guard.
- Commit followed by a dropped connection: the client reports an unknown outcome and does not retry. The invitation is not reusable. The orphan is found through `redeemed_node_id` and removed with `nodes delete`.
- **Proxy after commit (N-03):** a fixture proxy forwards the request, waits for ARQS to commit, then returns 503. The client raises `ARQSEnrollmentOutcomeUnknownError` with `status=503`. An explicit retry returns 404, and the orphan is visible through `redeemed_node_id`. A server-side KDF-timeout 503 leaves the invitation unconsumed in the database.
- `/enroll` on a v0.1.9 server, a new public server, and a new private server with an invalid invitation: the 404 response is as specified and the `nodes` row count is unchanged in all three cases.

### 18.3 Gate, credentials and revalidation

- Enumerate every route and framework route: root, unknown paths, docs, OpenAPI, ReDoc, slash variants, HEAD, OPTIONS, wrong methods and malformed JSON. Unauthenticated responses are byte-identical apart from HEAD mechanics. There is no `Allow`, `Location` or JSON body.
- A dummy route added in a fixture is denied by default.
- Credential matrix:
  - duplicate `X-ARQS-API-Key` fields;
  - a comma-combined value;
  - `X-ARQS-API-Key` plus `Authorization: Basic` (allowed);
  - `X-ARQS-API-Key` plus `Bearer arqs_…` (denied);
  - `Bearer` alone;
  - two `Authorization` fields;
  - malformed and oversized values;
  - header-name case variants;
  - a non-default `server.api_key_header` (startup error in private mode).
- Public mode: the credential behaviour is byte-for-byte unchanged.
- Status combinations: withdraw, approve, disable, enable, revoke, blacklist and rotate, in combination. There must be no bypass. Approval never overrides status.
- The full admitted workflow runs with both node-key header forms. Admitted callers get useful errors. Endpoint ownership and route checks still apply.
- Exactly one KDF per private request, measured.
- KDF saturation behaviour matches §9.5. Under saturation, the AnyIO default limiter's borrowed-token count never exceeds the KDF limiter size plus in-flight database work, so waiting requests occupy no pool threads (N-07).
- An exception injected in the gate produces the generic 404.
- Observability matrix: `public`, `node_api_key` and `off`, in each mode. The local CLI health check works with zero admitted nodes.
- Revalidation races:
  - withdrawal during a mutation;
  - rotation between gate and dependency (denied);
  - withdrawal, deletion and rotation during a long poll. The poll ends with the generic 404 within one wake or timeout, and no delivery is returned. Record the measured bound.
  - **Snapshot injection (N-04):** a hook between the authorisation read and the delivery read commits a withdrawal and a new delivery. The poll returns either the generic 404 or the pre-withdrawal set, never the new delivery. The test must fail for an implementation that uses two autocommit statements.

### 18.4 Packets, links and admission state

- Sends to an unadmitted destination return the existing 403. The duplicate-retry ordering behaves as specified. The concurrent-send window is documented.
- Queue limits count retained packets. Redeeming an unadmitted node's link code returns 409, and the code stays active.
- Existing links and queued packets survive withdrawal and restoration, and are delivered after restoration.
- Public mode is unaffected.
- Admin deletion: the cascade counts match self-deletion, `redeemed_node_id` becomes NULL, and confirmation and `--yes` behave as specified.

### 18.5 Effective IP and abuse controls

- Every §18.5 and §18.7 address test runs with `--no-proxy-headers`. **Uvicorn rewrite (N-05):**
  - With the shipped `CMD` and a loopback "proxy" sending `X-Forwarded-For: 6.6.6.6, 9.9.9.9`, the log shows `direct_peer_ip=127.0.0.1` with a non-zero port.
  - With `trusted_proxies=["127.0.0.1"]`, the effective IP is `9.9.9.9`.
  - Without the flag, a private-mode request receives the generic 404 and `proxy_rewrite_detected` is logged. In public mode the same condition logs a warning only.
- `X-Forwarded-For` with appending, overwriting and multi-hop proxies.
- A spoofed left-most entry is ignored.
- Malformed entries in the untrusted and in the trusted part of the chain.
- IPv4, IPv6, bracketed forms, ports and mapped forms.
- Over-length chains.
- Single-address headers with zero, one or two fields.
- An untrusted direct peer sending headers.
- Catch-all and invalid proxy entries, in each mode.
- IP rules and the limiter use the corrected address.
- Global and per-IP budgets: windows, the §7.5 counting order (every request reaching verification holds a global token; per-IP rejections do not consume global tokens), the fixed-window boundary bound, the bounded table, reset on restart. Exhaustion never affects admitted nodes. Throttled responses are identical to other denials.
- Floods of malformed headers and bodies cause no KDF, no JSON parsing, no database writes, no unbounded memory and no unbounded logs. The event loop stays responsive under bounded load.
- Performance: measure public-mode latency and throughput before and after the change, private authenticated overhead, the cost of an invitation failure, CPU, RSS, database writes and the maximum poll denial delay. Record hardware, concurrency and settings. Agree thresholds from the measured baseline. Claim no hardware-independent guarantees.

### 18.6 Python and Kotlin

- Existing unit, hardening, interoperability and binary-consumer tests pass. With new options omitted, request shapes are identical.
- Cross-language private-server end-to-end:
  - Python and Kotlin each enroll with separate invitations;
  - they link, exchange packets and ACK in both directions;
  - they rotate keys and the old key is rejected;
  - health and stats policy holds;
  - withdrawal and restoration work.

  Repeat against v0.1.9 for new clients, and against the new public server for old clients.
- Additional headers appear on every application request, never on probes, and never in packet metadata.
- A generic reverse-proxy fixture, in public and in private mode, covers correct and wrong token pairs and Basic auth. Concurrent header rotation never produces a mixed pair.
- Header validation: reserved names, case duplicates, injection attempts, size limits, the `Authorization` rule and `Bearer arqs_…` rejection.
- Transport, tested with a byte-recording HTTP loopback listener:
  - with headers and `prefer_https`, no request (including `health`) reaches the listener;
  - the same holds for private clients on loopback, RFC 1918 and `100.64/10` addresses;
  - with `allow_http`, requests are permitted;
  - legacy public behaviour is unchanged. A legacy-default Python and Kotlin client against `http://127.0.0.1` and a LAN address can register, rotate, and call authenticated health (N-02);
  - the same public client with one additional header is refused before connecting;
  - `probe_transport` / `probeTransport` from a private client on an `http:` URL runs, credentialless;
  - an untrusted certificate is rejected;
  - a wrong hostname is rejected;
  - there is no downgrade.
- Redirects: every status code, same and cross origin, HTTPS→HTTP, ports and userinfo. Nothing is followed or replayed.
- Reassigning Python `base_url` on a bound client raises before connecting.
- Health and stats: Python `authenticated`, and private clients always authenticated.
- Enrollment: requires a private client. `register` on a private client raises. The §15.6 outcome classification holds. A 4xx means not enrolled. Any 5xx (including 503), connection loss, timeout, and truncated, malformed, schema-invalid or oversized 2xx bodies all raise the unknown-outcome error, carrying the status where one exists. Failures known to precede sending are ordinary errors. Kotlin cancellation propagates unwrapped. There is never a retry.
- Redaction: a server reflecting the key, the invitation (every form) and header values in error bodies and redirect locations yields errors, traces and logs without the secrets. A newly returned key appears only in the intended identity.

### 18.7 Deployment qualification

- A fresh private Docker instance with a persistent volume and the expected-mode guard. Test restart, the CLI through `docker compose exec`, secret-file permissions, and the external post-deployment check.
- Misconfigured mount and overlay scenarios refuse to start.
- The shipped image runs with `--no-proxy-headers`. A sidecar proxy in the same network namespace, with `trusted_proxies = ["127.0.0.1"]`, yields the correct effective client IP.
- A reverse proxy terminating HTTPS in front of plain-HTTP ARQS: clients still require verified HTTPS, the origin does not require TLS, LAN HTTP works only with the explicit override, and `Cache-Control`, timeouts and origin bypass are checked.
- A simulated external header gate. An optional real Cloudflare Access test uses non-production credentials, and the report states whether it was executed.
- Operator walkthroughs for every workflow in §16.5.

## 19. Implementation stages

Each stage ends with its tests passing and a short entry in the implementation report. The protected-path authorisation of §0.2 is a precondition for Stages B–D.

**Stage A — baseline and authorisation (short).**

- Record the starting commit and working tree.
- Confirm explicit authorisation for `arqs-server/` and `apis/arqs_api.py`.
- Recheck the §3 facts and line anchors, including the pinned Uvicorn version and its proxy-header behaviour (§11.0). Confirm the Draft 3 corrections against the verification report (Appendix D).
- Run and record the public regression baseline, with exact commands and known failures.
- Inventory consumers and vendored copies.

The design decisions are already fixed by this document. Any deviation needs a recorded justification.

**Stage B — server foundations, without changing public behaviour.**

- Strict `[access]` parsing, warnings and the expected-mode guard.
- Migration in `init_db` with `BEGIN IMMEDIATE`. In the connection hook, `busy_timeout` is set before every other pragma (N-08).
- The latch and the §4.4 decision table, including §4.5.1 and `access make-public`.
- The private server lock.
- The invitation secret lifecycle.
- The `server_invitations` service: create, list, revoke, cleanup.
- Admission service and CLI: approve, withdraw, approve-existing, list and show fields, status.
- Shared node-deletion service and `nodes delete`.
- The §11 effective-IP fix with its tests. This includes the Dockerfile `CMD` change to `--no-proxy-headers` and the public-mode rewrite warning (N-05). All address tests run with the flag.

Exit criteria: migration, latch and CLI tests pass, and public-mode regression shows no change apart from the documented §11 fix.

**Stage C — private HTTP admission and enrollment.**

- The gate with its precedence rules, generic denial, rewrite detection (N-05) and the full `/enroll` path-variant branch plus the handler gate-state check (N-06).
- Docs disabled in private mode.
- KDF offloading through the AnyIO `CapacityLimiter`, with `/enroll` as an `async def` handler (N-07).
- The principal and dependency revalidation.
- Observability.
- `/enroll` with the shared node-creation function and the transaction ordering.
- The limiter.
- `/register` disabled in private mode.
- Long-poll revalidation in one read snapshot per iteration (N-04).
- Packet and link admission checks.
- Private logging.

Exit criteria: §18.2–§18.5 pass. Stop if any unauthenticated private request reaches a route, or if enrollment can create more than one node.

**Stage D — client libraries.**

- Python and Kotlin: `private_server`, `enroll`, authenticated health and stats, additional headers with validation and snapshots, secret-bearing transport rules, origin binding, the shared invitation parser, the §15.6 outcome classification (N-03), the unchanged legacy local exemption (N-02), redaction.
- Documentation: `apis/API.md`, the Kotlin README, `PARITY.md` and `VALIDATION.md`.
- Build artifacts.
- Consumer inventory documentation. Consumers are upgraded only when explicitly in scope.

Exit criteria: §18.6 passes, plus all existing hardening tests.

**Stage E — integrated validation and release preparation.**

- The compatibility matrix (§17).
- Upgrade walkthroughs.
- Proxy, Docker and deployment qualification.
- Performance measurements.
- Log-leak review.
- Documentation updates: `ARQS-SERVER.md`, `app/ADMIN_CLI.md`, `config.example.toml` (a commented `[access]` example, keeping the section absent by default), private Docker guidance, release notes including the §11 IP-behaviour change and the `--no-proxy-headers` / loopback-proxy upgrade check, and a statement that `--workers` must not be used (I-1).
- An independent security review of the feature.
- An explicit release-readiness determination. Tagging, publishing and deployment require the owner's normal authorisation. A passing suite is not an external audit.

**Required artifacts:**

- server source, migration and example configuration;
- canonical Python and Kotlin source, build metadata and tests;
- new tests covering §18;
- updated documentation;
- an implementation report.

The implementation report records:

- starting and final commits;
- any deviations from decided names;
- changed files;
- the KDF bound;
- migration results;
- exact test commands and results, including tests not run and why;
- performance data;
- consumer coverage;
- known limitations and deferred items.

## 20. Release acceptance criteria

The release is acceptable only with evidence for every item:

- [ ] Existing public servers and clients work with no new configuration, fields or protocol elements. The only public-mode behaviour change is the documented trusted-proxy `X-Forwarded-For` fix.
- [ ] Six-character link codes and packet, delivery and ACK semantics are unchanged.
- [ ] A database latched private never starts public because of a missing, misspelled, misrouted, ambiguous or explicitly public configuration. Only `access make-public` returns it to public, purging invitations. Invalid `[access]` configuration always refuses startup. The fresh-database limitation is documented, along with its safeguards.
- [ ] Only the local administrator issues eight-character, expiring, single-use invitations, and approves, withdraws or deletes nodes. Nothing is delegated or remote.
- [ ] Private enrollment works only through `POST /enroll` in private mode. Every `/enroll` path variant takes the enrollment branch, and the global budget is consumed before any verification. Clients report every 5xx or ambiguous response as an unknown outcome. Older and public servers create no state. `/register` is denied in private mode, for admitted nodes too. There is never a fallback.
- [ ] Enrollment creates exactly one admitted node and one default endpoint atomically under concurrency, expiry, revocation, purge and fault injection. Invitations are never reusable, and no partial identity is ever visible.
- [ ] Invitations are stored only as HMAC-SHA-256 verifiers under a separate persistent secret. Secret loss or rotation invalidates only outstanding invitations.
- [ ] Subsequent operation uses only the ordinary node API key, plus independently configured external headers.
- [ ] Migration preserves all existing state. Explicit approval is the default, and bulk approval is a confirmed one-time operation over a displayed set.
- [ ] The §9.8 guarantees hold. Every check that begins after a withdrawal is denied. Each long-poll iteration authorises and reads in one snapshot, never returns a delivery committed after an observed withdrawal, and ends within one wake or timeout without disclosure. Rotation is detected without a KDF.
- [ ] Withdrawal preserves state. New packets to, and link redemptions involving, unadmitted nodes are refused with the existing error responses. Restoration resumes operation without bypassing other restrictions.
- [ ] Unauthorised private-mode responses are the uniform generic 404 across real and unknown routes, docs, health, malformed bodies and throttling.
- [ ] Each private request performs at most one PBKDF2, offloaded and bounded. The global invitation budget precedes any lookup. Exhausting it never affects admitted nodes.
- [ ] The effective client IP cannot be chosen by a client behind an appending trusted proxy. The server runs with Uvicorn proxy-header processing disabled, and private mode denies requests whose client address shows a rewrite.
- [ ] Python and Kotlin enforce the secret-bearing HTTPS rules. The only HTTP override is the explicit per-client `allow_http`. Apart from the unchanged legacy exemption for public clients without additional headers, there is no local-address weakening. Legacy local-HTTP registration still works. There is no downgrade, no redirect forwarding, no retry and no cross-server credential reuse. Credentialless probes never imply readiness.
- [ ] Additional headers work with native public and private modes and with Basic-auth proxies. They cannot override reserved fields, and they never leak into packets, traces or errors.
- [ ] Invitations, keys, header values and the HMAC secret are absent from server, CLI, client and test logs and errors.
- [ ] Docker and TLS-terminating proxy deployments and local CLI health are supported. There is no dependency on Cloudflare, any external account or QR codes.
- [ ] All required tests in §18 are complete and documented, with tests not run and their limitations identified.

## 21. Known limitations and deferred items

- A fresh database with misrouted configuration cannot be distinguished from a new public install (§4.7).
- Old server code cannot enforce admission, and downgrading reopens access.
- Restoring a backup reverts later administrative decisions.
- Eight-character codes rely on a short lifetime, a low active count and the global budget.
- A lost enrollment response cannot be recovered. The node is deleted and a new invitation is issued.
- The rate limiter resets on restart. Per-IP fairness is best effort.
- The long-poll denial delay is bounded by the long-poll maximum, and an already-authorised request may complete.
- A client cannot tell whether a 5xx after enrollment came before or after the commit. Such outcomes are reported as unknown, and recovery is an explicit retry or the orphan procedure.
- Correct client addresses depend on Uvicorn proxy-header processing being disabled. The detection rule relies on Uvicorn 0.34.0 behaviour and must be rechecked when the Uvicorn pin changes.
- The Python and Kotlin local-HTTP exemptions for legacy public clients differ, as before this feature.
- `enable` reverses `revoke`. This is unchanged in this release and documented. Making revocation terminal is a possible future change.
- Public mode still lets the first duplicate `X-ARQS-API-Key` win (compatibility). Public long polls are not rechecked.
- Native access control cannot filter traffic before it reaches ARQS. Residual fingerprinting remains (§16.2).
- Upstream credentials can be compromised independently of ARQS keys.
- Multi-worker deployment is unsupported.
- Public-relay scalability must be assessed separately before the default relay is distributed widely.

---

## Appendix A. Audit finding disposition

| Finding | Severity | Disposition | Where |
| --- | --- | --- | --- |
| F-01 Private mode can fail open | High | **Resolved.** DB latch; strict `[access]`; refusal table; explicit `make-public`; expected-mode guard; unknown-section warnings; diagnostics; fresh-DB limitation documented. Goes beyond the audit: an explicit `mode = "public"` alone is *not* a transition (owner decision). | §4, §5.1, §14 |
| F-02 Enrollment on `/register` | Medium | **Resolved per owner decision.** Dedicated `POST /enroll` (private only). Confirmation header and public-mode header rule removed. `/register` denied in private mode. | §8 |
| F-03 Deferred decisions / circular criteria | Medium | **Resolved.** Single-process topology (with private lock). Additive migration in `init_db`. Transaction order. Single credential extractor. Revocation linearisation. Long-poll bound. Unadmitted-destination handling. Concrete acceptance criteria. **Correction to the audit:** the migration is atomic only with an explicit `BEGIN IMMEDIATE`, because pysqlite autocommits DDL (re-verified). Partly adopted: the plan is split into normative sections plus appendices, not into two files. Draft 3 completes it with the one-snapshot long poll (N-04), the AnyIO KDF limiter (N-07) and pragma order (N-08). | §3, §4.8, §5.2, §8.3, §9.2, §9.5, §9.8, §10, §20 |
| F-04 Spoofable effective IP | Medium | **Resolved in this release** (owner decision). Right-to-left XFF; strict parsing; single-address header rules; config validation; migration notes. Draft 3 completes it: Uvicorn proxy-header processing is disabled and private mode detects rewrites (N-05). | §3, §4.8, §9.1, §11 |
| F-05 `Authorization` reservation / conflict rule | Medium | **Resolved.** Server precedence rules. `Authorization` allowed as an extra header with `X-ARQS-API-Key` node auth. Duplicates and ARQS-bearer ambiguity denied in private mode. Public behaviour unchanged. | §9.2, §15.5 |
| F-06 Client gates and scope | Medium | **Resolved.** Secret-bearing definition. `allow_http` as the per-server override. Local exemption excluded for the new credential classes but kept unchanged for legacy public clients (N-02). Unknown-outcome classification for enrollment (N-03). Origin binding. Python authenticated health and stats. Error scrubbing. Credentialless probes. No retries. Library vs application responsibilities. | §15.3–§15.9 |
| F-07 Security bound is the global budget | Low | **Adopted.** Normative invariant; per-IP limits are fairness only. Default `max_active_invitations` is 8. Recomputed table for a 60/min default and ceilings. Draft 3 makes the counting order consistent and adds the fixed-window bound (N-01). | §4.1, §7.5, §12 |
| F-08 Heavy secret lifecycle | Low | **Adopted per owner decision**, with refinements: HMAC; self-initialising no-clobber file separate from the DB; invalid present file fails (never overwritten); no recovery command; `secret_id` for cleanup and listing. | §7.2 |
| F-09 No admin delete; `enable` reverses `revoke` | Low | **Resolved.** `nodes delete` with shared cascade and confirmation. `enable` semantics documented, unchanged. Compromised-device procedure. | §6.2, §14.3, §21 |
| F-10 Consumer mishandling | Low | **Adopted.** Mandatory scope limited to the canonical libraries. Consumer rules and inventory required. Notifier files from another task untouched. | §15.9 |
| F-11 Gate constraints | Info | **Adopted.** KDF offload and bound (AnyIO `CapacityLimiter`, N-07). Gate exceptions produce the generic 404. Route re-load by `node_id`. | §9.4–§9.6 |
| F-12 Long-poll revocation | Info | **Adopted** in private mode (one read snapshot per iteration, N-04; hash comparison; bound). Public-mode application **deferred** (optional, would change public behaviour). | §9.8 |
| F-13 Residual fingerprinting | Info | **Documented.** `--no-server-header` is optional for operators; the Dockerfile is unchanged; no timing padding. | §16.2 |
| F-14 Bulk approval, cap, tombstones, restore | Info | **Adopted.** Displayed-set bulk approval without stopping the server. Exact cap via `BEGIN IMMEDIATE`. No tombstones. Restore note. | §5.3, §6.3, §7.3, §7.4 |
| §8.3 optional: warn on unknown top-level sections | — | **Adopted.** | §4.2 |
| §8.2 split into spec + appendix | — | **Partly adopted** (single file; normative body plus appendices). | — |

## Appendix B. Rationale notes

- **Why a latch rather than stricter configuration loading alone.** The public-default requirement forbids treating an absent section as an error for databases that have never run private. Only state stored with the database can tell "never private" from "private but misconfigured".
- **Why public → private is automatic but private → public is not.** The first direction only removes access, so an accidental trigger fails safe. The second opens registration, so it requires two independent deliberate acts: an explicit configuration value and a confirmed command.
- **Why `/enroll` is not routed in public mode.** It makes old servers, new public servers and typo'd URLs behave identically, with an ordinary 404 and no state. That removes the orphan case and the confirmation header.
- **Why sends to unadmitted destinations reuse 403 "destination node not active".** Senders already handle it for disabled destinations. It discloses nothing new and needs no protocol change.
- **Why `allow_http` is the override rather than a new flag.** It already means "credentials may travel over HTTP on this client". Python origin binding makes it per-server. The local-address shortcut, which is the implicit and dangerous part, is what gets excluded.
- **Why no database-backed or shared limiter.** The supported topology is one process, which is enforced in private mode. A database limiter would add write amplification under attack for no gain.

## Appendix C. Principal changes from Draft 1

- Enrollment moved from `POST /register` + `X-ARQS-Server-Invitation` + `X-ARQS-Registration-Mode` to `POST /enroll` + `X-ARQS-Server-Invitation`. The confirmation header and the public-mode header-rejection rule are deleted.
- New fail-closed latch, strict `[access]` validation, expected-mode guard and explicit `make-public` command. Invitation purge is tied to that command.
- The trusted-proxy and XFF fix moved from "baseline respects trusted proxies" to an in-scope correction.
- The secret lifecycle was simplified: self-initialising, no backup requirement, no recovery command.
- Bulk approval no longer requires stopping the server. The cap is exact. Tombstones were dropped. `max_active_invitations` default changed from 32 to 8. The global attempt default changed from 120 to 60 per minute, with explicit ceilings.
- `Authorization` is now permitted as an additional header. Server credential precedence is defined.
- Client transport rules are rewritten around secret-bearing requests, origin binding, authenticated health and stats in Python, and redaction of error bodies.
- Single-process topology, migration mechanism (with explicit `BEGIN IMMEDIATE`), transaction order, revocation linearisation and long-poll bound are now fixed decisions, not Stage A open items.
- Local `nodes delete` added. `enable`/`revoke` semantics documented.
- Protected-path authorisation requirement added (§0.2).

## Appendix D. Disposition of the Draft 2 verification findings

Source: `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN_V2_VERIFICATION.md`. No owner decision was changed.

| Finding | Severity | Disposition | Where |
| --- | --- | --- | --- |
| N-05 Uvicorn rewrites the client address | Medium | **Applied.** `--no-proxy-headers` is mandatory (Dockerfile `CMD` in Stage B). Private mode detects rewrites (non-IP address or port 0) and denies with `proxy_rewrite_detected`; public mode logs a warning. Release-note upgrade check. Tests run with the flag, plus a detection test. | §3, §4.8, §9.1, §11.0, §18.5, §18.7, §19, §20 |
| N-02 §15.3 breaks legacy local-HTTP registration | Medium | **Applied.** The legacy exemption is unchanged for public clients without additional headers. It never applies to private clients, `/enroll` or header-bearing clients. Probes are excluded from "every request". | §15.3, §18.6, §20 |
| N-03 503 does not prove the invitation is unused | Medium | **Applied.** Outcome classification: 2xx success, 4xx not enrolled, any 5xx or ambiguous response unknown. Explicit retry is safe. The §9.5 503 is reworded as server behaviour only. Proxy-after-commit test added. | §8.4, §9.5, §15.6, §18.2, §18.6 |
| N-01 Limiter counting contradiction | Low | **Applied.** Per-IP check, then global token, then verification. Atomic on the event loop. Table annotated as long-run, with the fixed-window bound. | §7.5, §8.3, §18.5 |
| N-04 Two-query long-poll check | Low | **Applied.** One read snapshot per iteration (a single statement or an explicit read transaction). Injected-commit test. | §9.8, §18.3, §20 |
| N-06 `/enroll?x` bypass | Low | **Applied.** Every decoded `/enroll` or `/enroll/` variant takes the enrollment branch. The handler requires gate state and ignores principals. Path-variant tests. | §8.3, §9.1, §18.2 |
| N-07 KDF bound in mixed contexts | Low | **Applied** as a Stage C requirement: AnyIO `CapacityLimiter`, `to_thread.run_sync(..., limiter=)`, `fail_after(10)`, async `/enroll`. Saturation test. | §8.3, §9.5, §18.3, §19 |
| N-08 Fresh-database concurrent start | Low | **Applied** as a Stage B requirement: `busy_timeout` is set first. A fresh-database concurrent-start test. | §3, §5.2, §18.1, §19 |
| I-1 `--workers` with the advisory lock | Info | **Documented.** `--workers` must not be used; restart noise is accepted. Private mode is POSIX-only. | §4.8, §19 |
| I-2 Profile persistence | Info | **Documented** as an application obligation. | §15.9 |
| I-3 Python/Kotlin local-exemption parity | Info | **Documented** in §3; left unchanged for compatibility. | §3, §15.3, §21 |
| I-4 AppKit 403 on duplicate retry | Info | **Documented.** Must be revisited before AppKit gains private support. | §10 |
| §4.2 refinement: `create_all` and the atomicity test | — | **Applied.** The test asserts on the column and the latch row, or the new tables are kept out of `create_all`. Two fault points. | §5.2 |
| §2.1 audit errata | — | **Noted.** §3 uses file-relative line numbers. F-04 still holds once Uvicorn rewriting is removed. | §3 |

**Readiness.** Every mandatory correction from the verification report has been applied. Stage A confirms these against the report and against the then-current repository, including the pinned Uvicorn version and the §3 line anchors. No further audit cycle is required before implementation.
