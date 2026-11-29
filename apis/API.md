

# ARQS Python API Client

`arqs_api.py` is a thin synchronous Python client for the ARQS HTTP API.

It is intentionally small, standard-library only, and aligned to the server behavior that exists now. It is a transport client, not a full application framework.

For the higher-level application helper layer, see [appkit/README.md](./appkit/README.md).

## Design goals

* mirror the concrete server API closely
* avoid third-party runtime dependencies
* keep auth node-centric
* expose endpoint-to-endpoint transport directly
* preserve idempotent packet submission behavior through caller-provided `packet_id`
* support simple local identity persistence

## What this client covers

The client currently supports:

* node registration
* identity file save/load
* API key rotation
* identity deletion
* endpoint listing, creation, and deletion
* link-code request and redeem
* active-link listing and revoke
* packet send
* inbox polling
* ACK by `delivery_id` or `packet_id`
* health and stats calls

## Installation

No package install is required if you are using the single-file client directly.

It uses only the Python standard library.

## Quick start

```python
from arqs_api import ARQSClient

client = ARQSClient("http://127.0.0.1:8080")
identity = client.register(node_name="example-node")
identity.save("identity.json")

# Later:
client = ARQSClient.from_identity_file("http://127.0.0.1:8080", "identity.json")
```

## Authentication model

ARQS uses one API key per node.

By default, the client sends it in:

```text
X-ARQS-API-Key: <node-api-key>
```

The current server also accepts:

```text
Authorization: Bearer <node-api-key>
```

You can choose between those two server-supported auth modes by constructing the client with the default `api_key_header="X-ARQS-API-Key"` or with `api_key_header="Authorization"`. Arbitrary custom header names are not supported by the current server auth path.

## Core types

The client exposes small dataclasses for the main transport objects:

* `NodeIdentity`
* `RotatedKey`
* `IdentityDeleteResult`
* `Endpoint`
* `LinkCode`
* `Link`
* `PacketSendResult`
* `DeliveryPacket`
* `Delivery`
* `HealthStatus`
* `ServerStats`

`HealthStatus` now contains only `status` and `time`.

`ServerStats` contains aggregate counters plus `time`.

## Error model

The client raises:

* `ARQSError` for general client-side usage issues
* `ARQSHTTPError` for non-2xx server responses
* `ARQSConnectionError` for DNS/TCP/timeout/transport failures

`ARQSHTTPError` includes:

* `status_code`
* `detail`
* parsed response JSON when available
* raw response text when available

## Identity management

### Register

```python
identity = client.register(node_name="worker-1")
```

Returns a `NodeIdentity` and, by default, adopts it into the client instance.

### Save identity

```python
identity.save("identity.json")
# or
client.save_identity("identity.json")
```

### Load identity

```python
client = ARQSClient.from_identity_file(base_url, "identity.json")
```

### Rotate key

```python
rotated = client.rotate_key()
```

### Delete identity

```python
result = client.delete_identity()
```

This is destructive and clears the adopted identity from the client by default.

## Endpoint management

### List endpoints

```python
endpoints = client.list_endpoints()
```

### Create endpoint

```python
endpoint = client.create_endpoint(
    endpoint_name="notifications",
    kind="message",
    meta={"scope": "ops"},
)
```

### Delete endpoint

```python
client.delete_endpoint(endpoint.endpoint_id)
```

The server may reject deletion if the endpoint is default, still linked, or still has queued deliveries.

## Link flow

### Request link code

```python
link_code = client.request_link_code(
    source_endpoint_id=identity.default_endpoint_id,
    requested_mode="bidirectional",
)
```

### Redeem link code

```python
link = client.redeem_link_code(code=link_code.code, destination_endpoint_id=some_endpoint_id)
```

### List active links

```python
links = client.list_links()
```

### Revoke link

```python
client.revoke_link(link.link_id)
```

## Sending packets

### Minimal send

```python
result = client.send_packet(
    from_endpoint_id=source_endpoint_id,
    to_endpoint_id=dest_endpoint_id,
    body="hello",
)
```

### Structured payload send

```python
result = client.send_packet(
    from_endpoint_id=source_endpoint_id,
    to_endpoint_id=dest_endpoint_id,
    data={"event": "deploy_finished", "ok": True},
    headers={"content_type": "application/json"},
    meta={"source": "buildbot"},
)
```

### Notes

* At least one of `body` or non-empty `data` is required.
* The client generates a random `packet_id` if you do not provide one.
* You may provide your own `packet_id` for retries and idempotency.
* A duplicate resend of the exact same packet returns `result="duplicate"`.

## Polling inbox

```python
deliveries = client.poll_inbox(wait=20, limit=100)
```

This polls the node inbox, not an individual endpoint inbox.

Returned deliveries include the destination endpoint in the delivery object and both source and destination endpoint ids in the packet.

## ACK

### ACK by delivery id

```python
client.ack_delivery(delivery_id, status="handled")
```

### ACK by packet id

```python
client.ack_packet(packet_id, status="handled")
```

The server deletes the delivery and packet on ACK.

## Health and stats

```python
health = client.health()
stats = client.stats()
```

`health()` expects the minimal public `/health` payload: `status` and `time`.

`stats()` expects aggregate totals plus `time`.

Depending on server `[observability]` config, `stats()` may raise `ARQSHTTPError` with `401`, `403`, or `404` instead of returning data.

## Example end-to-end script

```python
from arqs_api import ARQSClient

base_url = "http://127.0.0.1:8080"

alice = ARQSClient(base_url)
alice_identity = alice.register("alice")

bob = ARQSClient(base_url)
bob_identity = bob.register("bob")

code = alice.request_link_code(alice_identity.default_endpoint_id)
link = bob.redeem_link_code(code.code, bob_identity.default_endpoint_id)

send_result = alice.send_packet(
    from_endpoint_id=alice_identity.default_endpoint_id,
    to_endpoint_id=bob_identity.default_endpoint_id,
    body="hello from alice",
)

for delivery in bob.poll_inbox(wait=0, limit=10):
    print(delivery.packet.body)
    bob.ack_delivery(delivery.delivery_id, status="handled")
```

## Limitations

This client is intentionally thin.

It does **not** provide:

* async I/O
* websocket transport
* local conversation storage
* contact management abstractions
* automatic retries
* duplicate suppression beyond server-side packet-id semantics
* encryption, signing, or payload schema enforcement

## Intended use

This file is a good fit for:

* scripts
* service integrations
* test harnesses
* proof-of-concept clients
* reference behavior for ports to other languages

If you are building a larger application, treat this client as a low-level transport layer and add your own identity storage, retry logic, schema validation, and UI rules above it.

## Development status

This client should currently be treated as **experimental**.

It is aligned to the current ARQS server implementation, but the surrounding system is still under active validation and local testing. Until that testing is complete, this client should be treated as a development and integration tool rather than a stable long-term interface guarantee.

## Security status

This client does not change the security posture of the server.

Important realities right now:

* the current server stores packets in plain text
* end-to-end encryption is not implemented here
* security testing has so far been limited
* no third-party penetration testing or outside security audit has been completed

So while the client supports authenticated API access, it should not be represented as part of a hardened or audited secure messaging stack.

## HTTP hardening (Python client 1.1.0)

This single-file, standard-library client now exposes `__version__ = "1.1.0"`.
The former `arqs_api.py/1.0` user-agent was its only version marker; there is no
Python package release configuration in this repository. Copy the current file,
including its synchronized standalone test/notifier copies. The server version
and Kotlin conventions version are independent.

Every ordinary response, successful or unsuccessful, has a finite **64 MiB
(67,108,864 bytes)** default budget. Configure a client and optionally override a
poll without changing that default:

```python
from arqs_api import ARQSClient, ARQSResponseTooLargeError
client = ARQSClient("https://relay.example", max_response_bytes=4 * 1024 * 1024)
# Adopt/load an identity using the normal identity helpers first.
try:
    deliveries = client.poll_inbox(limit=10, max_response_bytes=2 * 1024 * 1024)
except ARQSResponseTooLargeError as error:
    print(error.limit, error.declared_length, error.observed_length, error.status_code)
    # Choose a smaller batch or an appropriate trusted cap; no automatic ACK/retry.
```

`max_response_bytes` is also a validated, mutable client property and a keyword
option to `from_identity_file`. Limits must be integers (not booleans) in
`1..sys.maxsize-1`; `None` on a poll means inherit, never unlimited. Actual response
bytes are read in chunks of at most 8192 bytes and at most the remaining budget
plus one detection byte. Declared lengths permit early rejection but do not
replace actual byte counting. UTF-8 characters can occupy multiple bytes. Python
requests identity encoding and does not transparently decompress HTTP gzip.
Malformed HTTP framing or UTF-8 raises `ARQSProtocolError`. The client validates
chunk sizes and delimiters before reading chunk data, and bounds chunk framing
lines and trailers separately. Standard chunked responses, extensions, and
trailers remain supported. Conflicting Content-Length and Transfer-Encoding or
unsupported transfer codings are rejected. Malformed successful JSON still raises
`json.JSONDecodeError`, now without the original document or its parse position.
All response paths close streams.
Read timeouts, including HTTP-error body timeouts, map to `ARQSConnectionError`.
The existing timeout remains a socket idle timeout, not an overall deadline.

`ARQSResponseTooLargeError` inherits `ARQSError` and retains no response content.
`observed_length` is a lower bound or `None` after early rejection; HTTP status
and declared length may be unknown. No response prefix is parsed. Rejection does
not ACK, delete, or retry. Polling is non-consuming: reduce `limit` and poll again,
or adjust a trusted cap if a single packet is too large. TTL still applies. A
failed send, registration, or rotation may already have committed at the server;
do not blindly repeat it. For a caller-chosen send retry preserve packet ID and
identical payload. A failed rotation can require recovery of identity credentials.

Ordinary requests now refuse **all redirects**, including same-origin redirects.
They raise `ARQSHTTPError` with the redirect status and an optional `redirect_url`
containing only scheme, host, and port. A missing or malformed destination leaves
this field unset. No credential is forwarded, no POST is
converted to GET, and HTTPS never silently downgrades. Deployments relying on
proxy/slash/login redirects must configure the actual final base URL explicitly.
Credential-free transport probing still observes redirects but recommends HTTPS
only after the normalized HTTPS candidate responds. Registration now obeys the
transport policy because its response returns credentials: `require_https`
blocks HTTP registration even on localhost; `prefer_https` permits the existing
explicitly enabled literal local/private-address exception; `allow_http` remains
an explicit cleartext choice. TLS and hostname verification are unchanged.

Tracing remains opt-in via `trace_hook` / `set_trace_hook`. Event names and
`body`/`raw_body`/`detail` keys remain, but payload fields default to `None` and
error details are omitted. Header names and values come from a fixed allowlist.
Trace URLs contain only the configured origin, and dynamic resource IDs in
operation paths are replaced with placeholders. Status, operation, elapsed time,
and safe transport error categories remain available. `trace_payloads=True`
explicitly enables sanitized JSON for packet submission and successful inbox
responses only. Credential/control-plane bodies (registration, rotation, link
codes, and all error bodies) remain excluded even with opt-in. Nested recognized
secret fields, the configured key and the normalized bearer token are redacted. Arbitrary application secrets
inside free text cannot be inferred: payload diagnostics remain sensitive.
The GUI's existing trace consumer still receives metadata; its raw incoming-body
terminal display now requires explicit client payload opt-in. GUI behavior was
not modified. `ARQSHTTPError.__str__` is status-only; explicitly accessed detail,
response JSON and response text remain sensitive and bounded by the byte cap.

A transport byte budget is **not** a process-memory guarantee. Parsed objects,
strings, copies, retained exceptions, and concurrent calls consume additional
memory. Mobile clients should use smaller budgets and inbox batches. The server's
packet cap excludes delivery/envelope overhead; a packet-sized HTTP cap is too
small even for one maximum-sized packet. The 64 MiB default accommodates the
current default 200-packet batch (approximately 50 MiB at the default packet cap),
not every configurable deployment. No aggregate memory, parser-depth, persistent
retry, deduplication, automatic ACK or application-level recovery is provided.
