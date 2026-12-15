# ARQS Revocable Deletion Credentials — Deferred Feature Proposal

**Status:** Proposed and **deferred**. Approved design, formalised for future implementation. Nothing here is implemented. No implementation, release or deployment is authorised by this document.
**Prepared:** 2026-12-15, from the owner-approved design in Agent Exchange job `projects/arqs/deletion-credentials-and-publication-review-2026-12-15`.
**Baseline:** server and canonical client source as published at `4128f68688acd1dc5852352e4cb69fdfcedbb8a1` (server unchanged since `v0.1.9`), plus the private-access Draft 3 documentation committed immediately before this document.
**Relationship to other documents:** This document is independent of `docs/ARQS_PRIVATE_SERVER_ACCESS_FEATURE_PLAN.md` (Draft 3), and neither depends on the other. Both use one shared local administrative deletion service (§5). Whichever feature lands first builds that service, and the other reuses it. The private-access plan is not modified by this proposal.
**Supersession:** An earlier design used stateless HMAC deletion tokens derived from a server-wide key. That design was discussed outside this repository and was never committed here; a search of the local ARQS and related repositories on 2026-12-15 found no copy. **This document replaces it and is the only authoritative deletion-credential design.** A server-wide deletion master key MUST NOT be introduced.

Normative language: MUST / MUST NOT are acceptance requirements. SHOULD is the default unless the implementation report justifies a deviation. MAY is optional. Names marked *(proposed)* may be refined during implementation, provided the behaviour is preserved and the change is recorded.

---

## 1. Purpose and scope

Pumping Tracker uses ARQS as an optional transport. It has no conventional accounts and no link to real-world identity. A user who loses the node's ordinary credentials (for example, by losing the device or the app's data) has no way to ask for that node's server-side state to be deleted. This feature lets an authenticated node export, ahead of time, a narrowly scoped **deletion credential**. That credential can later prove *possession of deletion authority* for exactly that node. It proves nothing about any person.

Pumping Tracker's current authenticated self-deletion work proceeds independently and does not wait for this feature. The feature works in both public and private server modes.

### 1.1 Three independent deletion paths

| Path | Who | Authority | Changes in this feature |
| --- | --- | --- | --- |
| A. Authenticated self-deletion `DELETE /identity` | The node, using its API key | Existing node authentication | **None.** Request, response, authorisation and semantics stay as they are. No deletion token is needed or accepted. |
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
- changes to packets, routing, ACKs, registration responses, identity files, or existing response bodies.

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
- **Migration:** runs in `init_db()` alongside any other additive migration. It uses an explicit `BEGIN IMMEDIATE`, is guarded by `PRAGMA table_info`, is idempotent, and preserves all data. The connection hook sets `busy_timeout` before other pragmas, as the private-access plan requires.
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
  - Unkeyed SHA-256 is appropriate because the token has full 256-bit entropy. A database-only leak cannot feasibly recover a token.
  - A verifier is not a token, and submitting one never verifies.
- **Comparison.** Verification computes the verifier of the submitted token and compares it with the stored value using `hmac.compare_digest`. The plaintext token is never stored, logged or returned again.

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

- **Authentication:** the existing node authentication (`require_node`). The target node is **always** the authenticated node. The request accepts no target UUID, query or body field naming another node. The body is empty.
- **Status:** the node must be `active`, enforced with the existing `ensure_node_active`. In private mode the access gate also requires admission. Admission itself never depends on deletion credentials.
- **Steps:**
  1. Generate the token. Compute the verifier.
  2. Run one conditional write: `UPDATE nodes SET deletion_token_verifier = :v WHERE node_id = :id AND api_key_hash = :hash_seen_at_authentication`.
  3. If `rowcount == 1`, commit and return the token.
  4. If `rowcount == 0`, the key was rotated or the node was deleted concurrently. Roll back and return the existing authentication failure (401, `invalid api key`). No token is returned.
- **Response:** HTTP 200 *(proposed)*, `{"node_id": "<uuid>", "deletion_token": "arqsdel1_…"}`. This is the only time the plaintext is returned.
- **Replacement:** issuance always replaces any previous verifier. Every earlier export becomes invalid.

### 4.2 Revocation — `DELETE /identity/deletion-token` *(proposed path)*

- **Authentication** is the same as for issuance. The node clears its own verifier and receives no new token.
- **Write:** `UPDATE nodes SET deletion_token_verifier = NULL WHERE node_id = :id AND api_key_hash = :hash_seen_at_authentication`.
- **Response:** HTTP 200, `{"node_id": "<uuid>", "cleared": true|false}`. The `cleared` field reports whether a token existed.
- **Idempotent:** repeating the call returns `cleared: false`. API-key rotation is not required in order to revoke.

### 4.3 API-key rotation (existing endpoint, one behavioural addition)

- `POST /identity/rotate-key` MUST set the new `api_key_hash` **and** `deletion_token_verifier = NULL` in the same transaction.
- The request and the response body stay unchanged. Rotation therefore invalidates every deletion export.
- **Concurrency with issuance.** Because issuance is conditional on the hash it authenticated against, an issuance authenticated with the old key can never write a verifier after the rotation commits, so no token is resurrected. The two orderings are:
  - Issuance commits first: the rotation then clears its verifier.
  - Rotation commits first: issuance matches zero rows and fails.
- **Downgrade.** Older server code rotates keys without clearing the verifier. A deployment that downgrades and later re-upgrades MUST run the admin "clear all" command (§4.5) before serving.

### 4.4 Recovery deletion — local CLI *(proposed: `nodes delete-with-token NODE_ID`)*

- **Token input.** The token is read from a hidden interactive prompt (`getpass`) or, with `--token-stdin`, from standard input. It is **never** read from argv, environment variables or files named on the command line. It never appears in shell history, logs or output.
- **Verification sequence:**
  1. Parse the token strictly (§3.2). Any parse failure yields one generic message, `no matching node and deletion token`.
  2. Load the node by UUID.
  3. Compare verifiers in constant time.
  4. If the node is missing, has no verifier, or the verifiers differ, report the same generic message with exit code 4. This avoids giving the submitter an oracle distinguishing "no such node" from "wrong token".
- **Inspection and confirmation.** On a match, the CLI shows the target summary: node ID, name, status, admission (when present), endpoint, link and queued counts, reusing the admin node-detail function. Interactively, the operator confirms by typing the full node ID. Non-interactively, `--yes` is required. `--verify-only` stops after verification and changes nothing.
- **Linearised deletion.** The operator may take time to confirm, so the CLI holds no lock while waiting. After confirmation it runs one `BEGIN IMMEDIATE` transaction:
  1. Re-read `deletion_token_verifier` for the node and compare it again in constant time.
  2. If it still matches, call the shared deletion service (§5).
  3. Commit.
  4. If the node is gone, or the verifier was rotated, revoked or replaced in the meantime, roll back and report the generic failure. **A token verified earlier but invalidated before the transaction never authorises deletion.**
- **Repeats:** a repeated recovery deletion finds no node and reports the generic failure. Nothing else changes.
- **Logging:** the CLI logs only the node ID, the outcome and the dependent-row counts, never the token or the verifier.
- **What it proves:** verification shows possession of deletion authority. It does not show who the person is. The administrator keeps discretion. Local administrative deletion (path B) remains available with no token at all.

### 4.5 Administrative visibility and invalidation

- **Display.** `nodes show` and `nodes list` gain `deletion_token: present|absent`. They never show the verifier.
- **Per-node clear** *(proposed: `nodes clear-deletion-token NODE_ID`)*. Clears one verifier. It is idempotent.
- **Clear all** *(proposed: `nodes clear-deletion-token --all`)*. Clears every verifier, after the operator types a confirmation, or with `--yes`. This is used after a downgrade (§4.3) or a suspected database leak.
- **Status independence.** Admission withdrawal, `disable` and `revoke` do not clear the verifier. They also never let a token grant ordinary access, because the token is not an authentication credential. An already-issued token can therefore still establish *deletion* authority through path C until it is explicitly cleared, the key is rotated, or the node is deleted.
- **Compromised-node workflow** (MUST be documented):
  1. Withdraw admission (private mode) or disable or revoke the node.
  2. **Clear its deletion token**, because an attacker holding the API key could have issued one.
  3. Delete the node through path B when its data is no longer needed.

### 4.6 Token is never a general credential

- The token MUST be rejected wherever a node API key is accepted, on both `X-ARQS-API-Key` and `Authorization: Bearer`, including in private-mode gate extraction.
- It grants no admission, retrieval, sending, routing, link, rotation or deletion capability over HTTP.
- No HTTP endpoint accepts a deletion token. Path C exists only in the local CLI.

## 5. Shared deletion service

- Extract the body of `DELETE /identity` (`main.py:347-460`) into one service function, for example `delete_node_cascade(db, node_id) -> counts`. It counts endpoints, links, routes, link codes, packets, deliveries and send events, deletes the node, and relies on the existing FK cascades with `foreign_keys=ON`.
- Path A calls this service with the authenticated node and keeps its existing response body.
- Path B (`nodes delete`, specified identically in private-access Draft 3 §14.3) and path C both call it.
- The deletion removes the node row, and with it any `deletion_token_verifier` and (in the private-access feature) any admission state. If the private-access feature is present, `server_invitations.redeemed_node_id` becomes NULL through `ON DELETE SET NULL`.
- No path duplicates cascade logic. Whichever feature lands first creates the service, and the other reuses it.

## 6. Client libraries and applications

### 6.1 Canonical libraries (additive; version and staging decided later)

- **Python:** `ARQSClient.issue_deletion_token() -> DeletionToken(node_id, token)` and `ARQSClient.revoke_deletion_token() -> bool` *(proposed)*.
- **Kotlin:** `suspend fun issueDeletionToken(): DeletionToken` and `suspend fun revokeDeletionToken(): Boolean` *(proposed)*.
- **Shared parser.** Both libraries expose the strict parser and verifier function from §3.2 as pure functions, so applications can validate exports. The test vectors in §3.3 MUST pass in both languages.
- **Transport.** Issuance returns a new credential class.
  - It requires verified HTTPS unless the client's explicit per-server override (`transport_policy = "allow_http"`) is set.
  - The legacy `prefer_https` local-address exemption does **not** apply to issuance. This is a new endpoint, so no existing behaviour is lost.
  - Revocation carries only the node key, so it follows the existing rules for authenticated requests.
  - If the private-access client rules are implemented, issuance is secret-bearing under them.
- **Retries and outcomes.**
  - Issuance is never retried automatically.
  - A 5xx, connection loss, timeout, or a truncated or malformed 2xx response is reported as an unknown outcome. A replacement may already have committed, which would invalidate the previous export.
  - Recovery is an explicit re-issue, which is always safe and yields the one current token. The client then replaces the stored export.
- **Redaction.** Tokens are added to the existing redaction set for traces, exceptions and error bodies. They are never persisted in identity files. `NodeIdentity` and its JSON format are unchanged.
- **Compatibility.** Old clients never call the new endpoints and are unaffected. New clients receive an ordinary 404 or 405 from old servers and MUST report "deletion credentials not supported by this server", without falling back to anything.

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

- `server` is the normalised base URL. ARQS has no server-issued deployment identifier, so an optional human label may be added.
- The export MUST NOT contain the API key, E2EE keys, packet data or any personal data.
- The application MUST explain these points to the user:
  - the export is a **bearer deletion authority**, so anyone holding it can request deletion of that node;
  - it should be stored separately from the device, for example printed or kept in a password manager;
  - API-key rotation, issuing a replacement, or revocation invalidates earlier exports;
  - a lost export cannot be retrieved from the server, only replaced by an authenticated client;
  - restoring a server backup can revive older token state (§7);
  - recovery requires contacting the server operator and gives no instant self-service.
- The application MUST keep the token out of logs, crash reports and analytics.

## 7. Operations, backup and retention

- **Restore revives old state.** Restoring a server backup restores the `deletion_token_verifier` values as of the backup. Tokens revoked or replaced after the backup become valid again, and nodes deleted after the backup reappear. The restore procedure MUST say: "re-apply node deletions and deletion-token clears made since the backup; consider `clear-deletion-token --all` and asking users to re-issue".
- **Retention.** A verifier is kept only while the node exists. It carries no personal data and no timestamp.
- **Persistence.** Verifiers survive server and container restarts, because they are ordinary database columns. No separate secret file exists, so nothing outside the database needs to be backed up.
- **Independence.** Each node, registration and deployment has its own tokens. A token from one server, or for one node, never verifies for another.

## 8. Compatibility summary

| Client ↔ server | Behaviour |
| --- | --- |
| Old client ↔ new server | Unchanged. Rotation also clears a verifier the old client never issued, which has no visible effect. |
| New client ↔ old server | The new calls get 404 or 405. The client reports "not supported". Everything else is unchanged. |
| New ↔ new, public or private mode | The feature works. In private mode the gate and admission apply as for any authenticated route. |
| Existing database | The additive NULL column is invisible to old payloads. No data is lost. |

Registration responses, the `DELETE /identity` contract, the rotation response body, packets, routing, ACKs and identity files are all unchanged.

## 9. Acceptance criteria and tests

These are required when the feature is implemented. All tests use temporary databases and disposable servers, and none needs a live deployment.

1. **Migration.** A v0.1.9 database and a fresh database both migrate with the column NULL for every node and all data preserved. Repeated runs are idempotent. A fault injected after the `ALTER` leaves no column, which requires the explicit `BEGIN IMMEDIATE`. Concurrent first starts succeed.
2. **Issuance.**
   - It requires authentication and targets only the caller. Supplying another UUID in any form has no effect.
   - The token matches the format.
   - The database contains only the verifier, and the plaintext is nowhere in the database, logs or traces.
   - The CSPRNG source is used. A statistical sanity check confirms there are no duplicates over many issuances.
   - A disabled or revoked node cannot issue. In private mode, an unadmitted node cannot issue.
3. **Parsing.** All §3.3 vectors and rejection vectors behave as specified, identically in the server, Python and Kotlin.
4. **No general use.** A token in `X-ARQS-API-Key` or `Authorization: Bearer` is rejected on every route, in both modes. No HTTP route accepts a token for deletion.
5. **Replacement and revocation.**
   - Issuing a new token invalidates the old one.
   - Revoking clears the verifier, and repeating the revocation is idempotent.
   - Revocation does not rotate the API key.
6. **Rotation.** Rotation clears the verifier atomically, and the old token fails recovery. In a concurrent issuance-versus-rotation race (forced interleaving), no verifier survives a committed rotation that followed the issuance's authentication. The issuance gets 401 and returns no token.
7. **Recovery deletion.**
   - Correct UUID and token: deletion with the correct cascade counts.
   - Wrong token, old token, malformed token, unknown UUID, or a node without a token: the identical generic failure.
   - Token revoked, replaced or rotated between verification and confirmation: no deletion.
   - Repeated deletion: generic failure.
   - `--verify-only` changes nothing.
   - The token is never read from argv, and never appears in output or logs.
8. **Paths A and B.**
   - Existing self-deletion works without any token, and its response is unchanged.
   - Admin deletion works without a key or token.
   - All three paths produce identical cascades through the shared service.
   - No unrelated node is affected.
9. **Status interplay.** Withdrawal, disable and revoke leave the verifier intact and grant no access. The per-node and `--all` clear commands work.
10. **Persistence and independence.** Tokens survive restarts (container restart with a persistent volume). Tokens from other nodes or deployments never verify.
11. **Lost issuance response.** A fixture proxy returns 503 after the server commits. The client reports an unknown outcome and does not retry. An explicit re-issue succeeds, and the earlier token is invalid.
12. **Leakage and warnings.**
    - A server that reflects the token in error bodies yields scrubbed client errors.
    - CLI output and logs contain no token.
    - Application export documentation includes the §6.2 warnings.
13. **Compatibility.** The §8 matrix holds. The existing regression, hardening and interoperability suites pass unchanged.

## 10. Implementation-level choices left open

These choices are deferred to implementation and must be recorded in its report:

- final endpoint paths, response status codes and field names;
- CLI command spellings;
- the client method names and the `DeletionToken` type shape;
- whether issuance is HTTP 200 or 201;
- the exact "not supported" error type in the clients;
- the release version and staging;
- whether path B or C ships first, coordinated with the private-access feature's `nodes delete`;
- whether `nodes list` gains a token filter.

The format, verifier construction, test vectors, transaction rules and the security properties above are fixed.
