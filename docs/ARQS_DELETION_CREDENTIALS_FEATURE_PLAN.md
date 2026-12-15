# ARQS Revocable Deletion Credentials — Deferred Feature Proposal

**Status:** Proposed and **deferred**. Approved design, formalised for future implementation. Nothing here is implemented. No implementation, release or deployment is authorised by this document.
**Prepared:** 2026-12-15, from the owner-approved design in Agent Exchange job `projects/arqs/deletion-credentials-and-publication-review-2026-12-15`.
**Baseline:** server and canonical client source as published at `4128f68688acd1dc5852352e4cb69fdfcedbb8a1` (server Python unchanged since `v0.1.9`), plus the private-access Draft 3 documentation committed immediately before this document.
**Relationship to other documents:** This document is independent of `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN.md` (Draft 3), and neither depends on the other. Both use one shared local administrative deletion service (§5). Whichever feature lands first builds that service, and the other reuses it. The combined implementation follows §8.1.
**Supersession:** An earlier design used stateless HMAC deletion tokens derived from a server-wide key. That design was discussed outside this repository and was never committed here; a search of the local ARQS and related repositories on 2026-12-15 found no copy. **This document replaces it and is the only authoritative deletion-credential design.** A server-wide deletion master key MUST NOT be introduced.

Normative language: MUST / MUST NOT are acceptance requirements. SHOULD is the default unless the implementation report justifies a deviation. MAY is optional. Names marked *(proposed)* may be refined during implementation, provided the behaviour is preserved and the change is recorded.

---

## 1. Purpose and scope

Pumping Tracker uses ARQS as an optional transport. It has no conventional accounts and no link to real-world identity. A user who loses the node's ordinary credentials (for example, by losing the device or the app's data) has no way to ask for that node's server-side state to be deleted. This feature lets an authenticated node export, ahead of time, a narrowly scoped **deletion credential**. That credential can later prove *possession of deletion authority* for exactly that node. It proves nothing about any person.

Pumping Tracker's current authenticated self-deletion work proceeds independently and does not wait for this feature. The feature works in both public and private server modes.

### 1.1 Three independent deletion paths

| Path | Who | Authority | Changes in this feature |
| --- | --- | --- | --- |
| A. Authenticated self-deletion `DELETE /identity` | The node, using its API key | Existing node authentication | Preserves request, API-key authority, response fields and in-flight policy. Corrects cascade counts (§5). No deletion token is required. |
| B. Local administrative deletion | The local server administrator | Existing local administrative authority (database access) | Shares the deletion service. No API key and no token are needed. It is never conditioned on user proof. |
| C. Operator-mediated recovery deletion | Someone who lost node access, through the administrator | Possession of the node UUID plus its current deletion token, verified by the local CLI | **New.** There is no public, unauthenticated deletion endpoint. |

All three paths MUST use the same underlying deletion service (§5). Destructive confirmation, target inspection and transaction boundaries are preserved, and no node other than the target is ever deleted.

Database deletion does not guarantee physical erasure. Data may remain in SQLite free pages or WAL files until checkpointed and vacuumed, in logs, in backups, on other clients that already received packets, and in external infrastructure. The documentation MUST say so.

### 1.2 Non-goals

This feature does not add:

- accounts, identity proof, or a membership or recovery identity;
- a server-wide deletion key;
- endpoint-metadata storage for credentials;
- a remote administrative service;
- an unauthenticated public deletion endpoint;
- any use of the token for authentication, admission, retrieval, sending, routing or key rotation;
- application identity recovery, E2EE key handling, or QR handling;
- changes to packets, routing, ACKs, registration responses, identity files, or existing response schemas.

## 2. Baseline facts used (verified 2026-12-15)

- `nodes` has `node_id`, `key_id`, `api_key_hash` (PBKDF2), `node_name`, `created_at` and `status` (`arqs-server/app/models.py`).
- `POST /identity/rotate-key` keeps `key_id` and replaces `api_key_hash` through an ORM update (`arqs-server/app/main.py:338-345`).
- `DELETE /identity` counts dependants and deletes the node. It relies on `ON DELETE CASCADE` with `foreign_keys=ON` (`main.py:347-460`).
- Authentication accepts `X-ARQS-API-Key`, or `Authorization: Bearer`, carrying a value shaped `arqs_<uuid>_<secret>` (`auth.py`).
- Migrations follow the additive `PRAGMA table_info` / `ALTER TABLE … ADD COLUMN` convention.
- Under pysqlite, DDL autocommits unless an explicit `BEGIN` is issued. Atomic schema changes therefore need `BEGIN IMMEDIATE` (verified during the private-access review).
- There is no local admin node-deletion command today. The private-access plan Draft 3 §14.3 specifies one, using the same shared cascade.

## 3. Credential design

### 3.1 Storage

- **Schema (additive):** `ALTER TABLE nodes ADD COLUMN deletion_token_verifier TEXT NULL` *(proposed name)*.
  - The value is NULL or exactly 64 lowercase hex characters.
  - Existing and newly registered nodes start with NULL, which means no token.
  - There is at most one current token per node.
- **Bootstrap and migration.** Server and CLI MUST share one `init_db()` path. Set `busy_timeout` before WAL and every other pragma, and enable foreign keys. On one connection, acquire an explicit `BEGIN IMMEDIATE` before ORM table creation or schema inspection. Include fresh `create_all`, guarded additive changes, required indexes and installed schema bootstrap (including the Draft 3 latch) in that transaction. Add the verifier column only when absent according to `PRAGMA table_info`. Commit once. Concurrent initializers wait within the configured timeout and then inspect the committed schema. On failure, roll back and exit before feature-dependent ORM reads, command execution or serving. Retry is idempotent and preserves existing data and feature state.
- **Nothing else is added:** no other table, index, identity, server key, or endpoint metadata. The column is never returned by any existing API response.

### 3.2 Token format *(proposed: `arqsdel1`)*

- **Raw token:** exactly 32 bytes (256 bits) from the OS CSPRNG (`secrets.token_bytes(32)`).
- **Text form:**

  ```
  arqsdel1_<43 characters: unpadded base64url (RFC 4648 §5) of the 32 raw bytes>
  ```

  The total length is 52 characters. The prefix identifies both purpose and version. The value never starts with `arqs_`, so it can never parse as a node API key. The existing key parser requires that `arqs_` prefix and a UUID.
- **Strict decoding.** Each of the following is a rejection, never a correction:
  1. **Character set and length.** The input must be ASCII and exactly 52 characters long, with no surrounding whitespace. A UI layer MAY trim before calling the parser.
  2. **Prefix.** The prefix must be exactly `arqsdel1_`, case-sensitive.
  3. **Suffix.** The suffix must match `[A-Za-z0-9_-]{43}`, with no padding.
  4. **Decoding.** The suffix must decode to exactly 32 bytes.
  5. **Canonical form.** Re-encoding the decoded bytes must reproduce the suffix exactly. This rejects non-canonical final characters whose unused low bits are non-zero.
- **Verifier.** `verifier = lowercase_hex(SHA-256("arqs-deletion-token-v1" || 0x00 || raw_32_bytes))`.
  - The domain-separation prefix makes the verifier purpose-specific.
  - Unkeyed SHA-256 is appropriate because the token has full 256-bit entropy. Recovering an independently generated token from a read-only database copy is infeasible under the entropy and hashing assumptions. Database write access or host compromise defeats this authority model.
  - A verifier is not a token, and submitting one never verifies.
- **Comparison.** Verification computes the verifier of the submitted token and validates the stored verifier as 64 lowercase hex characters, then compares the fixed-length values using `hmac.compare_digest`. The plaintext token is never stored, logged or returned again.

### 3.3 Test vectors (non-production sample bytes)

| ID | Raw bytes | Token | Verifier |
| --- | --- | --- | --- |
| V1 | `00 01 02 … 1f` | `arqsdel1_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8` | `5aee315f3ff9542b9785302ae723f6dc2ef132af7c9ac05411167b398e708d18` |
| V2 | 32 × `ff` | `arqsdel1___________________________________________8` | `a74e33011252f1598f085d15442bb7b92acbd6b4e31858e66407cd259e2131d1` |
| V3 | 32 × `00` | `arqsdel1_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA` | `eb319b9fc6266f68c3ae39045339b4bb885a76ccc141f722964abacb7c90c149` |
| V4 | SHA-256(`arqs deletion test vector 4`) | `arqsdel1_aL2ibwA1mHZdzhuJgVKF_aeiEOTR3ju8q7jcu3wd5Ek` | `26a8ecc04a7817a122e60045a46b125625ab4be03f067f6ae8421c30da464bc7` |

The V2 token is `arqsdel1_`, then 42 `_` characters, then `8`.

These vectors were computed on 2026-12-15 with the Python standard library (`base64.urlsafe_b64encode` without padding, and `hashlib.sha256`). The implementation MUST reproduce them in Python and Kotlin tests.

**Rejection vectors** (each MUST fail parsing):

- **Non-canonical encoding.** `arqsdel1_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh9`. This is V1 with a final `9`. A lenient decoder maps it to the same bytes, which is exactly why strict parsing must reject it.
- **Wrong prefix.** The V1 suffix with the prefix `ARQSDEL1_`, `arqsdel2_` or `arqs_`.
- **Wrong length.** 42 or 44 suffix characters, or a padded suffix ending in `=`.
- **Bad characters.** A `+` or `/` character, or embedded or trailing whitespace.
- **Not ASCII.** Non-ASCII look-alike characters.
- **Not a token.** A 64-character verifier submitted as a token.
- **API key.** A syntactically valid node API key.

## 4. Operations

### 4.1 Issuance — `POST /identity/deletion-token` *(proposed path)*

- Existing node authentication establishes the target and the API-key hash verified by this request. The request has an empty body and accepts no target selector. Generate the token and replace its verifier under §4.3.
- After commit, return HTTP 200 *(proposed)* with `{"node_id": "<uuid>", "deletion_token": "arqsdel1_…"}` and `Cache-Control: no-store`. This is the only response that contains the plaintext. Failure before commit rolls back and returns no token.
- Success records a replacement at its write boundary. All earlier exports become invalid there. A later issuance, clear, rotation or deletion can invalidate the new token before the client receives it.

### 4.2 Revocation — `DELETE /identity/deletion-token` *(proposed path)*

- Use §4.3 and inspect the current slot in the protected transaction. Clear a non-NULL slot and, after commit, return HTTP 200 with `{"node_id": "<uuid>", "cleared": true|false}`. `true` means this call removed a verifier. An authorised empty slot returns `false`. A NULL-to-NULL matched-row count cannot distinguish these outcomes.
- Revocation leaves the key unchanged. It is idempotent in stable state. A replay can clear a newly issued verifier and give a different result.

### 4.3 Rotation and write-time eligibility

- Issuance, revocation and `POST /identity/rotate-key` MUST write only when the current node exists, its hash equals the hash verified by this request, its status is active, current blacklist policy allows it and, in private mode, it is admitted. The normal request gate, including IP policy, still applies. Public mode ignores admission. Blacklist membership follows the effective server configuration.
- Require a conditional mutation in one explicitly owned, serialised write transaction. In SQLite, a fresh, guarded read under `BEGIN IMMEDIATE` followed by the write and commit is sufficient. An equivalent conditional update must enforce the same predicates, distinguish an authorised empty revocation from an unauthorised miss and classify any miss in the same protected transaction. ORM snapshots and gate checks alone cannot authorise these writes.
- A stale hash or missing row gives the existing public 401 (`invalid api key`). Public status and blacklist denials retain their existing 403 behaviour. Private denials use the generic 404 (`Not Found`, plain text, `Cache-Control: no-store`, without reason or discovery headers). Roll back rejected mutations and return no new credential.
- Rotation keeps `key_id` and the existing request and response. The same conditional write explicitly sets the new `api_key_hash` and `deletion_token_verifier = NULL`, including when a stale ORM snapshot already showed NULL. Of two rotations authorised with the same old hash, at most one commits. If issuance commits first, rotation clears its verifier, even if the issuance response arrives later. If rotation commits first, old-key issuance and revocation fail. See §7 for downgrade and re-upgrade.

### 4.4 Local verification, recovery and unrestricted deletion

- `nodes verify-deletion-token NODE_ID` *(proposed)* reports a current match or the generic mismatch. It changes no identity, token or data, consumes and reserves nothing, creates no durable authorisation and discloses no unrelated records. A match confirms possession of deletion authority at the check. It establishes no real-world identity.
- `nodes delete-with-token NODE_ID` *(proposed)* requires a valid token before inspecting the target. Show its UUID, name, status, installed admission state, endpoint and link counts and queued counts using the admin node-detail function. Close the inspection session before waiting for confirmation, with no write lock held during the wait. After confirmation, start a fresh session with one `BEGIN IMMEDIATE` transaction (or equivalent serialised write boundary). Re-read the node and validate its current verifier there, invoke the shared service (§5), then commit before reporting success. If revocation, replacement, rotation or deletion commits first, return the generic mismatch. If recovery deletion commits first, it was authorised at its write boundary. Failure or cancellation before commit leaves no destructive changes. An interruption after commit cannot undo deletion. Never fall back to unrestricted deletion.
- `nodes delete NODE_ID` *(proposed)* uses unrestricted local administrator authority for malicious or orphaned nodes and other legitimate administrative purposes. It requires no token or API key. Use the same inspection and confirmation safeguards, without any token check. Close inspection before the wait, and recheck target existence in a fresh write transaction before invoking the service. Exit 4 if the node is missing.
- **Operator procedure.** For a request based on a recovery token, optionally run `verify-deletion-token` to support communication with the requester. If approving the request, fulfil it with `delete-with-token` and destructive confirmation. A standalone match is only a point-in-time result and MUST NOT be used to fulfil the request with `nodes delete`. Administrators retain discretion and ultimate database authority. The procedure and distinct commands prevent accidental misuse.
- **Secure input.** Use a genuinely non-echoing prompt with a usable TTY or explicit `--token-stdin`. Fail closed if hidden input is unavailable. Stdin reads one bounded ASCII record to EOF, with a single optional LF or CRLF terminator removed before strict parsing. Reject empty input, excess bytes, multiline records and malformed input at EOF. Tokens must never be passed in argv, environment variables or command-line file arguments. Document streaming from a trusted source without putting secrets into shell commands, history or pipeline process arguments.
- **Failure and confirmation.** Both token commands return exactly `no matching node and deletion token` and exit 4 for malformed UUID/token input, missing node, absent or malformed verifier, or mismatch. Use constant-time comparison for validated fixed-length values without claiming constant whole-command timing. Operational failures have a distinct nonzero status and sanitised diagnostics. Never expose token, verifier, sensitive exception data or SQL parameters. For deletion, require the full target UUID interactively or explicit `--yes` noninteractively. Missing, rejected or cancelled confirmation leaves data intact.
- Allowlist log fields such as target UUID, outcome and committed counts. Never print or log a token or verifier.

### 4.5 Administrative visibility and invalidation

- `nodes show` and `nodes list` gain `deletion_token: present|absent`. Never expose verifiers.
- `nodes clear-deletion-token NODE_ID` *(proposed)* clears that verifier and is idempotent in stable state.
- `nodes clear-deletion-token --all` *(proposed)* requires typed bulk confirmation or noninteractive `--yes`. In one owned transaction, clear all verifiers present at its write boundary. Preserve keys, status, admission and other data. Issuance after that commit can fill a slot again. Quiesce writers when §7 requires an empty deployment. Roll back on failure and make no writes on cancellation before confirmation.
- Withdrawal, disable and node revocation leave existing deletion authority intact while ordinary access follows the existing policy. Path C can still delete such nodes with a valid current token.
- **Compromised-node procedure.** Withdraw admission or disable/revoke the node, then explicitly clear its verifier before re-enabling it or handing off recovery. A previously stolen key could already have been used to issue a token or delete the node. A still-authorised key rotation prevents subsequent use of the old key and clears the verifier. Use path B when the node should be removed.

### 4.6 Token is never a general credential

- A deletion token alone grants no HTTP authority in either `X-ARQS-API-Key` or `Authorization: Bearer`, including at the private gate. Preserve existing header precedence when a separate valid node key supplies authority.
- No HTTP endpoint accepts a deletion token as authorisation. Recovery deletion exists only in the local CLI.

## 5. Shared deletion service

- Each caller establishes its authority and gives the service its active, serialised write transaction and freshly loaded target. With foreign keys enabled, the service counts the closure and deletes the target within that transaction. The service never opens another session or commits. The caller owns rollback and commit and reports success only after commit. All three paths report identical committed counts for equivalent state. Path A retains the existing response fields and types.
- **Self-deletion boundary.** `DELETE /identity` requires the existing API-key authority and no token. A request that passed route authentication may finish after key rotation, disable, revocation or admission withdrawal, provided the target still exists. Its fresh write-transaction read checks existence without a second authority decision. A request whose authentication starts after the access change follows ordinary denial rules. This retains Draft 3 §9.8 for self-deletion.
- **Count each removed row once.** Count endpoints owned by the target, links and routes reached via either endpoint, link codes via their source endpoint, packets via the sender node or either endpoint, and send events via the node. Count the union of deliveries reached via the destination node, destination endpoint **or affected packets**. This includes outbound deliveries queued for peers and applies even to a node with no endpoints. The existing integer `deliveries_deleted` reports all rows actually removed.
- Removing the node removes its verifier and any installed admission state. Peer registrations and unrelated queues survive. A surviving route can lose its `created_by_link_id` through `ON DELETE SET NULL`. Under Draft 3, redeemed invitations stay consumed and their `redeemed_node_id` becomes NULL. These surviving rows are excluded from deletion counts.
- The first feature creates the service. The next reuses or refactors it in place to meet the same transaction and count contract.

## 6. Client libraries and applications

### 6.1 Canonical libraries (additive; version and staging decided later)

- **Python:** `ARQSClient.issue_deletion_token() -> DeletionToken(node_id, token)` and `ARQSClient.revoke_deletion_token() -> bool` *(proposed)*.
- **Kotlin:** `suspend fun issueDeletionToken(): DeletionToken` and `suspend fun revokeDeletionToken(): Boolean` *(proposed)*.
- **Shared parser.** Both libraries expose the strict parser and verifier function from §3.2 as pure functions, so applications can validate exports. The test vectors in §3.3 MUST pass in both languages.
- **Profile binding.** For both methods bind the client to the validated, normalised base URL (scheme, host, effective port and base path) of its server profile. Reject userinfo, query, fragment and non-HTTP(S) schemes for these calls. In Python, reject changes from the bound URL before any I/O, even for a legacy public client. Snapshot the bound URL, key, expected node UUID when known, additional headers and transport flags as one profile for validation, dispatch and any export. Changing servers requires a new profile with its own credentials and settings. If a profile changes while an operation is pending, never attach its result to the new profile.
- **Transport.** Issuance is secret-bearing. Require verified HTTPS unless that profile explicitly uses `transport_policy = "allow_http"`. The legacy loopback/LAN exemption never applies to issuance. Revocation follows existing authenticated transport policy. Draft 3 private or additional-header profiles retain their stricter rules for both methods, including explicit profile-specific overrides. Always verify HTTPS certificates and hostnames.
- **One attempt.** Neither method may be automatically replayed by the transport, SDK, application or managed intermediary. Never follow a same-origin or cross-origin redirect, retry a 503 with `Retry-After: 0`, downgrade transport, or fall back to a different operation, profile or authentication mode.
- **Outcomes for both methods.**
  - **Known pre-send failure:** report normal local or transport errors when it is known no request bytes were sent, for example profile validation, DNS failure or a failed TLS handshake.
  - **Success:** require a complete, bounded and valid 2xx body with a valid UUID, matching the expected node when known. Require a canonical token for issuance or a boolean `cleared` for revocation. Success describes the committed operation and does not establish that the token is still current on receipt.
  - **Denial or unavailable:** surface a sanitised status for 4xx. A genuine ARQS rejection does not commit the request, but an intermediary may replace a committed response. Bare 404 and 405 establish neither support nor the mutation outcome. Private denial, old server, wrong path and intermediary policy can produce similar responses. Make no automatic fallback or identity change.
  - **Unknown after dispatch:** classify redirects, 5xx, loss, timeout and invalid 2xx (including oversized, truncated, malformed, mismatched-node or missing-field bodies) as potentially committed. Cancellation after dispatch also leaves the outcome unknown. Kotlin propagates `CancellationException` without wrapping it. Notify the caller when a previous export may have been invalidated. Any reissue or revoke is a deliberate new mutation.
- **Application ordering.** Serialize token mutations from one profile, including ordinary key rotation, with local export updates. Apply results only to the initiating profile and prevent a late operation from overwriting newer local intent. Other clients and operators can still supersede the result at any time. After an uncertain result, an explicit reissue can create a fresh export if its response succeeds, subject to the same rule about later writes.
- **Containment.** Successful issuance is `no-store`. Exclude these response bodies from caches and body capture at the server, trusted TLS terminators, reverse proxies and tracing layers. On both new error paths suppress arbitrary response bodies and raw response headers, including redirect targets. Limit diagnostics to allowlisted metadata and sanitise exception chains. Never expose plaintext, verifiers, node keys or header values in traces, errors, object representations or automatic persistence. Protect malformed and partial bodies without relying on recognition of a valid token. The returned token is accessible explicitly to the caller. Existing public methods and identity JSON retain their contracts.

### 6.2 Application export *(proposed format; application-defined)*

```json
{
  "format": "arqs-deletion-export",
  "version": 1,
  "server": "https://relay.example.net",
  "deployment_label": "optional human label",
  "node_id": "00000000-0000-4000-8000-000000000000",
  "deletion_token": "arqsdel1_…"
}
```

- `server` is the operation's bound, normalised base URL. It and the optional human label guide the operator. Neither authenticates a deployment.
- The export MUST NOT contain the API key, E2EE keys, packet data or any personal data.
- The application MUST explain these points to the user:
  - the export is a **bearer deletion authority**, so anyone holding it can request deletion of that node;
  - it should be stored separately from the device, for example printed or kept in a password manager;
  - API-key rotation, issuing a replacement, revocation or deleting the node invalidates earlier exports;
  - a lost export cannot be retrieved from the server, only replaced by an authenticated client;
  - restoring a server backup can revive older token state (§7);
  - recovery requires contacting the server operator and gives no instant self-service.
- Export creation is explicit and independent of identity persistence. Use protected handling and storage. Keep tokens out of logs, crash reports and analytics.

## 7. Persistence, copied database state and downgrade

- Verifiers survive restarts on persistent database storage. They exist only while the node row exists, with no separate secret file or timestamp. Independently issued secrets on independent nodes or deployments are isolated by entropy and selecting the intended UUID. A fresh registration with the same display name has a different UUID and no authority over the former node.
- Any database copy carries its credential and access state. A same-deployment migration preserves it. An independent clone can inherit the original UUID and deletion authority. An older restored database can resurrect keys, verifiers, deleted nodes and prior status, admission, invitation or latch state. A URL or human label does not bind the verifier to a deployment.
- **Operational cautions and future design requirements.** ARQS has no planned backup, restore or clone subsystem. For manual copy operations, quiesce affected writers and use a SQLite-consistent copy. Isolate a clone before independent use and clear inherited verifiers. Keep a restored deployment isolated until post-copy deletions, rotations, disables, withdrawals and token invalidations have been reconciled. If token history is unknown, clear affected verifiers in bulk and arrange explicit re-issuance. If key or access history is unknown, keep the affected registrations or deployment unavailable until access is reconciled. Apply equivalent safeguards in any future approved backup/restore/clone design. Automation, release qualification of such tooling, restore-history tracking and additional deployment binding are deferred. A small synthetic copied-state example MAY illustrate the limitation.
- **Downgrade and re-upgrade.** Old server code can rotate keys without clearing verifiers. Keep a private deployment isolated throughout any downgrade because old code can bypass admission. Before serving on re-upgrade, quiesce old writers and admin jobs, migrate with the new code, and complete confirmed bulk clear with new tooling while still isolated. Reconcile access state before resuming service and re-issue tokens explicitly. The additive column requires no destructive schema rollback.
- A suspected leak can warrant discretionary clears for possible plaintext or key exposure. Brute-force resistance against a verified read-only hash copy does not depend on clearing slots. Deletion and clears affect live state and cannot recall old copies.

## 8. Compatibility and Draft 3 integration

| Client and server | Behaviour |
| --- | --- |
| Old client and new server | Existing calls retain their contracts. Rotation also clears any current deletion verifier. |
| New client and old server | New calls can receive 404 or 405. Report the status without inferring support or falling back (§6.1). Existing calls continue unchanged. |
| New client and new server | Both modes support the feature. Private mode applies its normal gate plus the write-time checks in §4.3. |
| Existing database | Additive NULL verifier column. Existing responses contain no verifier. |

### 8.1 Combined implementation obligations

- Draft 3 §5.2. Run fresh ORM creation, guarded migrations and latch/schema bootstrap under the same serialised startup transaction (§3.1). Preserve the latch, invitations, admission and existing verifiers across either feature order.
- Draft 3 §§9.1–9.3 and 9.8. Use the existing private gate and generic denial contract. Make issue, revoke and key rotation explicit exceptions to the general in-flight rule, rechecking eligibility at the write boundary (§4.3). Preserve that general rule for self-deletion (§5). No route gains broader authority.
- Draft 3 §14.3. Put commit ownership in each caller and correct the counts to the full FK closure (§5). The prohibition on exposing administrative deletion over HTTP applies to paths B and C. Existing authenticated path A continues. Keep invitation consumption and SET NULL behaviour.
- Draft 3 §§15.3–15.9. Add issuance to credential-returning operations and exclude it from the public local HTTP exemption. Extend profile binding to both deletion-token methods, retain stricter private and custom-header rules, and use §6.1 for their outcomes and response containment. Draft 3 enrollment retains its own protocol.
- Either feature can ship first. The combined implementation preserves both feature states and existing wire contracts. A release exposing path C already needs the shared service, administrative clear commands and the recovery procedure.

## 9. Acceptance criteria and tests

Run these at implementation time with disposable databases, servers and HTTP fixtures.

1. **Schema and bootstrap (DC-07).** Race server and administrative startup against a blank file, a v0.1.9 fixture and fixtures with either feature already installed. Prove one serialised startup boundary and timeout-before-other-pragma order. Test repeated runs, NULL defaults and preservation of unrelated data and existing feature state. Inject a fault after fresh ORM creation and verify rollback to a blank schema. On old schema, inject faults after ALTER and, with Draft 3, after latch insertion. Verify no partial schema or rows from the failing transaction, preservation of pre-existing state, failed startup before serving or command execution, and successful repeat startup. Include a regression that fails without explicit BEGIN.
2. **Issuance and parsing (DC-01, DC-04).** Verify the node selector is bound to authentication. Another UUID cannot redirect issuance. Confirm OS CSPRNG use, fresh tokens with a duplicate sanity check, verifier-only storage, no-store and valid response schema. Reproduce all §3.3 vectors and rejection cases in the server and applicable Python and Kotlin code.
3. **Conditional mutations (DC-01).** Force disable, revoke, withdrawal (private only), deletion and applicable blacklist denial before each mutation's write boundary. Assert public/private denial shapes and no mutation or secret response. Exercise both issue/rotation commit orders, including issuance after rotation read a NULL slot and before rotation acquires its write lock. Require a cleared slot for issue-first and denial for rotation-first. Race two rotations sharing an old hash and test stale revoke after rotation. Check replacement invalidation, key preservation on revoke, truthful repeated and concurrent `cleared` results, and rollback on faults before commit.
4. **Recovery and operator commands (DC-02, DC-06).** Verify standalone checks make no writes or reservation and reveal no unrelated records. Test recovery with correct credentials, both commit orders against clear/revoke, replace, rotation and deletion, and repeated deletion. Check that inspection closes before waiting and that failed or cancelled confirmation performs no deletion. Test identical output and exit 4 for malformed UUID/token, missing row or verifier, malformed verifier and mismatch. Exercise bounded stdin at EOF, empty input, allowed line endings, excess/multiple records, hidden-prompt failure without a TTY, full UUID confirmation and noninteractive `--yes`. Test operational failures for distinct status and redaction, including SQL parameters, and verify that argv and environment cannot carry the token into either command.
5. **Authority and counts (DC-02, DC-06).** Run all paths on equivalent fixtures and compare counts to exact pre/post FK closure, including inbound, outbound, self-addressed where supported, acknowledged and unrelated traffic, multiple endpoints and a node with none. Check peer registrations, unrelated queues, surviving route SET NULL and Draft 3 used invitation SET NULL. Force concurrent dependency changes, a second delete and a fault after deletion before commit. Test unrestricted admin deletion without credentials and authenticated self-deletion with unchanged response fields/types. Force self-deletion to pass authentication before, and start authentication after, disable, node revocation, rotation or private withdrawal to verify its in-flight boundary. Token-only requests in either auth header grant no HTTP access in either mode. A separate valid key remains authoritative where header precedence permits.
6. **Administrative clears and persistence (DC-05, DC-06).** Verify restart persistence, per-node and repeated clears, bulk confirmation/cancel, rollback with no partial clears and both issuance/bulk-clear commit orders. Verify presence output, unrelated state preservation and retained recovery authority on withdrawal, disable and revocation until invalidated. In disposable fixtures, verify independent databases and same-name fresh registration, same-deployment state preservation, and old-code rotation followed by isolated re-upgrade and clear before serving. A synthetic copied-state example is optional. Backup/restore/clone tooling and its validation are outside this feature.
7. **Outcomes and serialisation (DC-03).** Test both methods with known pre-send failures, genuine denials and indistinguishable old-server, private or proxy 404/405, post-commit response substitution (including 4xx and 503 with `Retry-After: 0`), timeout/loss, cancellation and invalid, oversized, truncated, mismatched-node or missing-field 2xx. Assert one attempt after dispatch, no replay/fallback, sanitised diagnostics and Kotlin cancellation propagation. Deliver the first of two committed issuance responses last, and deliver an issuance response after a clear or rotation. Verify application-profile serialisation and local export ordering without treating delayed success as current authority.
8. **Transport and secret containment (DC-04).** Test verified HTTPS and certificate failure, pre-I/O denial of default HTTP issuance on loopback/LAN, explicit profile override, ordinary revocation policy and stricter private/custom-header profiles. Change Python's URL (including just its base path) and exercise concurrent profile changes and both same- and cross-origin redirects. Verify no credential transfer or result adopted by a different profile. Assert issuance no-store and trusted proxy/trace exclusions. Use valid and malformed, truncated and reflected secrets to test success and error diagnostics, representations, headers and exception chains. Check explicit protected exports, warning text, and no identity/log/crash/analytics leakage.
9. **Feature order and legacy interoperability (DC-07, DC-01–04).** Upgrade deletion-only to combined and Draft 3-only to combined. Exercise combined public and private modes, one shared service, preserved token and admission state, correct defaults, unchanged latch/invitation behaviour and preserved legacy request and response shapes. Run applicable regression, hardening and interoperability checks in disposable environments.

## 10. Implementation-level choices left open

These choices are deferred to implementation and must be recorded in its report:

- final endpoint paths, response status codes and field names;
- CLI command spellings;
- the client method names and the `DeletionToken` type shape;
- whether issuance is HTTP 200 or 201;
- the SDK error type names for the outcome contract in §6.1;
- the release version and staging;
- whether path B or C ships first, coordinated with the private-access feature's `nodes delete`;
- whether `nodes list` gains a token filter.

The format, verifier construction, test vectors, transaction rules and the security properties above are fixed.

## Revision record

**2026-12-15 remediation.** Based on ARQS commit `40b8619eacc70026fff095db9e90dc046c748336` and the [Codex pre-implementation audit](ARQS_DELETION_CREDENTIALS_FEATURE_PLAN_AUDIT.md). Both server features remain deferred. The one-verifier architecture and test vectors are retained.

| Finding | Disposition |
| --- | --- |
| DC-01 | Conditional, eligible credential writes and truthful revocation (§§4.1–4.3, 8.1, 9). |
| DC-02 | Caller-owned cascade transaction, corrected counts and explicit self-deletion boundary (§§4.4, 5, 8.1, 9). |
| DC-03 | Outcome uncertainty, no replay or fallback and profile-local sequencing (§§6.1, 8, 9). |
| DC-04 | Bound dispatch, transport policy, no-store, containment and explicit exports (§§4.1, 6, 8.1, 9). |
| DC-05 | Copied-state limitations and operating guidance plus persistence, clears and downgrade checks (§§4.5, 7, 9). Automation, restore history, extra binding and backup/restore/clone release qualification are deferred. |
| DC-06 | Separate local operations, secure input, confirmation, error handling and bulk clear (§§4.4–4.6, 9). |
| DC-07 | Serialised bootstrap, rollback and both feature orders (§§3.1, 8.1, 9). |
