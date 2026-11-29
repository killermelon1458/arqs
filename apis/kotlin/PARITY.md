# Python-to-Kotlin parity matrix

Reference: the current repository `apis/arqs_api.py`, server schemas/handlers,
API docs and transport tests. HTTP behavior is authoritative; this is not a
promise to copy Python defects. All public operations are implemented.

## Operations and parameters

`ARQSClient` construction maps `__init__` to the Kotlin constructor. Network
methods suspend. UUID parameters use `UUID` (convert strings with
`UUID.fromString`); explicit file paths use `File`. Python dictionary responses
map to `JsonObject`. All listed parameter names follow their camelCase equivalent.

| Python operation | Kotlin | Python parameters and defaults | Notes |
|---|---|---|---|
| `__init__` | `constructor` | `base_url`<br>`api_key=None`<br>`timeout=30.0`<br>`api_key_header=DEFAULT_API_KEY_HEADER`<br>`user_agent='arqs_api.py/1.1.0'`<br>`transport_policy='prefer_https'`<br>`allow_local_http_auth=True`<br>`trace_hook=None` | See configuration table. |
| `from_identity_file` | `fromIdentityFile` | `base_url`<br>`identity_path`<br>`timeout=30.0`<br>`api_key_header=DEFAULT_API_KEY_HEADER`<br>`user_agent='arqs_api.py/1.1.0'`<br>`transport_policy='prefer_https'`<br>`allow_local_http_auth=True` | Also accepts traceHook; loads identity before allocating transport. |
| `set_api_key` | `setApiKey` | `api_key` | Equivalent transport operation / local state behavior. |
| `adopt_identity` | `adoptIdentity` | `identity` | Equivalent transport operation / local state behavior. |
| `set_trace_hook` | `setTraceHook` | `trace_hook` | Metadata-only typed TraceEvent callback. |
| `save_identity` | `saveIdentity` | `path` | Explicit blocking plaintext helper; secure storage can use identity JSON instead. |
| `register` | `register` | `node_name=None`<br>`adopt_identity=True` | Returns NodeIdentity; obeys policy because response contains credentials. |
| `rotate_key` | `rotateKey` | `update_client_key=True` | Returns RotatedKey; serialized lifecycle update. |
| `delete_identity` | `deleteIdentity` | `clear_client_identity=True` | Returns IdentityDeleteResult; destructive server operation. |
| `list_endpoints` | `listEndpoints` |  | Equivalent transport operation / local state behavior. |
| `create_endpoint` | `createEndpoint` | `endpoint_name=None`<br>`kind=None`<br>`meta=None` | Equivalent transport operation / local state behavior. |
| `delete_endpoint` | `deleteEndpoint` | `endpoint_id` | Equivalent transport operation / local state behavior. |
| `request_link_code` | `requestLinkCode` | `source_endpoint_id`<br>`requested_mode='bidirectional'` | Equivalent transport operation / local state behavior. |
| `redeem_link_code` | `redeemLinkCode` | `code`<br>`destination_endpoint_id` | Equivalent transport operation / local state behavior. |
| `list_links` | `listLinks` |  | Equivalent transport operation / local state behavior. |
| `revoke_link` | `revokeLink` | `link_id` | Equivalent transport operation / local state behavior. |
| `send_packet` | `sendPacket` | `from_endpoint_id`<br>`to_endpoint_id`<br>`body=None`<br>`data=None`<br>`headers=None`<br>`meta=None`<br>`ttl_seconds=None`<br>`packet_id=None`<br>`version=1` | Returns PacketSendResult; absent objects become empty JsonObject, packetId defaults UUID.randomUUID(). |
| `poll_inbox` | `pollInbox` | `wait=0`<br>`limit=100`<br>`request_timeout=None` | Returns List<Delivery>; timeout max(client timeout, wait + 5). |
| `ack_delivery` | `ackDelivery` | `delivery_id`<br>`status='handled'` | Equivalent transport operation / local state behavior. |
| `ack_packet` | `ackPacket` | `packet_id`<br>`status='handled'` | Equivalent transport operation / local state behavior. |
| `health` | `health` |  | Adds authenticated=false for restricted observability. |
| `stats` | `stats` |  | Adds authenticated=false; counters are Long. |
| `probe_transport` | `probeTransport` | `base_url=None`<br>`timeout=None` | No credentials, no redirect following, no HTTPS downgrade. |

## Configuration and observable state

| Python | Kotlin | Default / behavior |
|---|---|---|
| base_url | baseUrl | Required, normalized HTTP(S), path prefix supported; query/fragment discarded. Credentials in URLs rejected. Immutable. |
| api_key | apiKey / setApiKey | null; atomic snapshot, setter clears inconsistent identity. |
| timeout | timeout | 30.0 seconds; positive finite value; immutable. |
| api_key_header | apiKeyHeader | X-ARQS-API-Key; Authorization also accepted, case-insensitive configuration. |
| user_agent | userAgent | arqs-kotlin/0.1.1 (intentional language-specific value). |
| transport_policy | transportPolicy | PREFER_HTTPS; enum values ALLOW_HTTP / PREFER_HTTPS / REQUIRE_HTTPS. |
| allow_local_http_auth | allowLocalHttpAuth | true; private/link-local/loopback literals or localhost. |
| trace_hook | setTraceHook / constructor traceHook | null; typed metadata-only callback. |
| identity | identity / adoptIdentity | null initially; read-only snapshot property with explicit mutator. |
| last_request_requested_url | lastRequestRequestedUrl | null initially. |
| last_request_final_url | lastRequestFinalUrl | null on connection failure; requested URL on HTTP response since redirects are not followed. |
| last_request_redirected | lastRequestRedirected | false initially; true on redirect response (even though it was not followed). |
| Last-request fields | lastRequest | Additional atomic RequestObservation groups the fields coherently. |

Constructor policy values are enums rather than strings. All configuration except
credentials/hook is immutable. Instantiate another client to change URL/policy.

## Models: every public reference field

Kotlin fields are camelCase; JSON fields remain snake_case. Dataclasses become
immutable Kotlin data classes. Model serializers use UUID strings and UTC Instant.
Optional fields accept null and are defaulted when missing; unknown response keys
are ignored. Python arbitrary-precision counters become checked Long values.

| Python model | Python fields → Kotlin fields |
|---|---|
| `NodeIdentity` | `node_id` → `nodeId`, `api_key` → `apiKey`, `default_endpoint_id` → `defaultEndpointId` |
| `RotatedKey` | `node_id` → `nodeId`, `api_key` → `apiKey` |
| `IdentityDeleteResult` | `deleted` → `deleted`, `node_id` → `nodeId`, `endpoints_deleted` → `endpointsDeleted`, `links_deleted` → `linksDeleted`, `routes_deleted` → `routesDeleted`, `link_codes_deleted` → `linkCodesDeleted`, `packets_deleted` → `packetsDeleted`, `deliveries_deleted` → `deliveriesDeleted`, `send_events_deleted` → `sendEventsDeleted` |
| `Endpoint` | `endpoint_id` → `endpointId`, `node_id` → `nodeId`, `endpoint_name` → `endpointName`, `kind` → `kind`, `meta` → `meta`, `created_at` → `createdAt`, `status` → `status` |
| `LinkCode` | `link_code_id` → `linkCodeId`, `code` → `code`, `source_endpoint_id` → `sourceEndpointId`, `requested_mode` → `requestedMode`, `created_at` → `createdAt`, `expires_at` → `expiresAt`, `status` → `status` |
| `Link` | `link_id` → `linkId`, `endpoint_a_id` → `endpointAId`, `endpoint_b_id` → `endpointBId`, `mode` → `mode`, `created_at` → `createdAt`, `status` → `status` |
| `PacketSendResult` | `result` → `result`, `packet_id` → `packetId`, `delivery_id` → `deliveryId`, `expires_at` → `expiresAt` |
| `DeliveryPacket` | `packet_id` → `packetId`, `version` → `version`, `from_endpoint_id` → `fromEndpointId`, `to_endpoint_id` → `toEndpointId`, `headers` → `headers`, `body` → `body`, `data` → `data`, `meta` → `meta`, `created_at` → `createdAt`, `expires_at` → `expiresAt` |
| `Delivery` | `delivery_id` → `deliveryId`, `destination_endpoint_id` → `destinationEndpointId`, `queued_at` → `queuedAt`, `state` → `state`, `last_attempt_at` → `lastAttemptAt`, `packet` → `packet` |
| `HealthStatus` | `status` → `status`, `time` → `time` |
| `ServerStats` | `nodes_total` → `nodesTotal`, `endpoints_total` → `endpointsTotal`, `active_links_total` → `activeLinksTotal`, `queued_packets_total` → `queuedPacketsTotal`, `queued_bytes_total` → `queuedBytesTotal`, `link_codes_active_total` → `linkCodesActiveTotal`, `time` → `time` |
| `TransportProbeAttempt` | `requested_url` → `requestedUrl`, `final_url` → `finalUrl`, `reachable` → `reachable`, `redirected` → `redirected`, `status_code` → `statusCode`, `error` → `error` |
| `TransportProbeResult` | `original_base_url` → `originalBaseUrl`, `normalized_http_base_url` → `normalizedHttpBaseUrl`, `normalized_https_base_url` → `normalizedHttpsBaseUrl`, `http_attempt` → `httpAttempt`, `https_attempt` → `httpsAttempt`, `recommended_base_url` → `recommendedBaseUrl`, `classification` → `classification` |

NodeIdentity helpers: `to_dict` → `toDict`, `save` → `save(File)`, `load` →
`load(File)`. Additional `toJson` / `fromJson` support application secure storage.
RotatedKey and NodeIdentity redact credentials in `toString`; JSON intentionally
contains the credential for Python interoperability.

## Aliases, enums and errors

| Python | Kotlin | Behavior |
|---|---|---|
| LinkMode | LinkMode | BIDIRECTIONAL, A_TO_B, B_TO_A serialize to exact wire values. |
| AckStatus | AckStatus | RECEIVED, HANDLED, REJECTED, FAILED, INVALID, UNSUPPORTED. |
| TransportPolicy | TransportPolicy | ALLOW_HTTP, PREFER_HTTPS, REQUIRE_HTTPS. |
| ARQSTraceHook | ARQSTraceHook | `(TraceEvent) -> Unit`; additional typed metadata event. |
| ARQSError | ARQSError | Base transport/client error, including missing API key/identity. |
| ARQSHTTPError | ARQSHTTPError | status_code→statusCode, detail, response_json→responseJson, response_text→responseText. Exception message is status-only to avoid leaking server payloads. |
| ARQSConnectionError | ARQSConnectionError | I/O and network timeout failures. |
| ARQSInsecureTransportError | ARQSInsecureTransportError | Credential-bearing cleartext blocked by policy. |
| ValueError | IllegalArgumentException | Local argument validation. |
| JSON / response parsing exceptions | ARQSProtocolError | Additional consistent error category for malformed successful responses. |
| No direct equivalent | CancellationException | Propagated coroutine cancellation, never wrapped as connection failure. |

## Intentional differences and security corrections

- Coroutine suspending calls replace synchronous blocking network calls. HTTP
  cancellation cancels the underlying request; explicit file helpers remain blocking.
- Both hardened clients refuse ordinary redirects and enforce registration transport
  policy. Probes observe Location only and recommend verified HTTPS candidates.
- Python optionally enables sanitized packet payload traces; Kotlin remains strictly
  metadata-only. Neither traces returned control-plane credentials or error bodies.
- Public health/stats can optionally authenticate; Python's methods do not expose
  that option, although server observability can require a node key.
- Typed UUIDs/enums, immutable configuration, atomic credential snapshots and
  serialized lifecycle mutations replace Python's mutable public attributes.
- Long is bounded to 64 bits; overflow produces a decoding error. JSON payload
  numbers retain their JSON lexical representation via JsonElement.
- Private-address checks avoid DNS lookup of ordinary names; supported local
  ranges are Java's private/link-local/loopback ranges. Python ipaddress may
  classify additional reserved ranges as private. Use ALLOW_HTTP explicitly for
  any such controlled deployment; do not depend on changing reserved-IP tables.
- Probe scheme switching uses default ports for the new scheme when the normalized
  URL has a default port, and otherwise preserves the explicit non-default port.
  Normalization drops explicit default ports, unlike Python string normalization.
- Probe recommendations never use arbitrary redirect origins; an HTTP→HTTPS
  redirect is recommended only if the corresponding HTTPS probe is reachable.
- Trace hooks swallowing ordinary exceptions matches Python; coroutine cancellation
  from hooks is propagated. Raw HTTP diagnostics remain explicitly accessible.
- No implicit retry on network failure or 503 Retry-After: 0. OkHttp's latter
  automatic follow-up is disabled by replacing its internal Retry-After header;
  public error body/status remain unchanged.
- Default omitted register node_name, explicit null endpoint fields, explicit null
  packet body, empty header/data/meta objects, and omitted null TTL match Python.
  JSON key ordering, whitespace, User-Agent and charset parameters are not byte
  identical; the semantic wire-request comparison checks the protocol contract.

No protected Python or server files were changed to implement these differences.

## Hardening parity (Python 1.1.0 / Kotlin transport 0.1.1)

| Python | Kotlin | Contract |
| --- | --- | --- |
| `DEFAULT_MAX_RESPONSE_BYTES` | `ARQSClient.DEFAULT_MAX_RESPONSE_BYTES` | 67,108,864 bytes |
| `max_response_bytes` constructor/factory/property | `maxResponseBytes` mutable property | Validated finite per-client parser-byte cap |
| `poll_inbox(max_response_bytes=...)` | additive `pollInbox(..., maxResponseBytes=...)` | Per-poll override; defaults unchanged |
| `ARQSResponseTooLargeError` | `ARQSResponseTooLargeError` | limit, declared/observed lower-bound lengths, HTTP status; no body |
| `ARQSProtocolError` | `ARQSProtocolError` | Framing and UTF-8 failures; Python JSONDecodeError remains distinct |
| `ARQSHTTPError.redirect_url` | `ARQSHTTPError.redirectUrl` | Refused destination without userinfo/query/fragment |
| No transparent HTTP decompression | `maxWireResponseBytes` property | Kotlin additionally bounds compressed input before transparent gzip |
| `trace_payloads=False` | No payload trace opt-in | Python packet-only sanitized opt-in; Kotlin metadata-only |

Kotlin validates limits through `Int.MAX_VALUE-8`; Python through `sys.maxsize-1`.
Neither accepts unlimited mode. Kotlin retains original constructor, factory and
polling JVM descriptors/default bridges; additions do not require recompiling
existing consumers. Both keep explicit ACK and no implicit retry or deletion.
