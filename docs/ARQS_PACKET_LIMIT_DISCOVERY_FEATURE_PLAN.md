# ARQS Packet Limit Discovery — Planned Feature

**Status:** Planned. Nothing here is implemented. This document does not authorise implementation, release or deployment.
**Prepared:** 2026-12-25, from the owner's request.
**Baseline:** `471ddc7`.

MUST, MUST NOT, SHOULD and MAY have their usual normative meanings. Names marked *(proposed)* may change during implementation if the behaviour is kept.

## 1. Purpose

Applications that split data into packets need to know how large a packet the server accepts. ARQS Chat, for example, calculates its largest file from it. This feature adds two things:

1. an optional endpoint that reports the limit;
2. a distinct, machine-readable error when a packet is too large.

Together they let an operator raise or lower the limit without changing or rebuilding applications.

## 2. What exists today

- **The limit can already be changed live.** `python3 -m app.admin_cli limits set --max-packet-bytes N` updates `runtime_settings`. The running server applies it to the next send, without a restart, because each send reads the limit from the database. The inbox batch and long-poll limits are cached and follow in about half a second. After first boot the database value applies, not `config.toml`.
- **No endpoint reports it.**
- **An oversize packet gets HTTP 400** with `{"detail": "packet exceeds max packet bytes"}`. It is distinct only by its text. Clients must match that sentence, which is fragile.
- **Queue and storage limits have the same weakness.** They return HTTP 409, as does reusing a packet ID for a different packet. Only the text separates a temporary condition from a permanent one.
- `/health` and `/stats` are controlled by `[observability]` modes: `public`, `node_api_key` and `off`.

## 3. `GET /limits` *(proposed path)*

A new `[observability] limits_mode` controls it, with the same behaviour as the existing two modes:

| Mode | Who can read it |
| --- | --- |
| `off` | nobody; the same 404 as other disabled endpoints |
| `node_api_key` | any valid node |
| `public` | anyone |

- The code default MUST be `off`, so an upgrade discloses nothing new. The example configuration SHOULD suggest `node_api_key`.
- Changing the mode needs a restart, like the existing modes. The limits stay live.

Response *(proposed)*:

```json
{
  "max_packet_bytes": 262144,
  "packet_accounting": "compact-json-headers-body-data-meta-utf8",
  "max_inbox_batch": 200,
  "long_poll_max_seconds": 30,
  "send_window_seconds": 60,
  "max_sends_per_window": 600
}
```

- Values MUST be the live ones the server enforces.
- `packet_accounting` names how a packet's size is measured, so a later change of method is visible.
- Storage and queue totals MUST NOT be included.
- The response SHOULD carry `Cache-Control: no-store`.
- `/health`, `/stats` and registration responses MUST NOT change.

## 4. Distinct error codes

Add a `code` field to the JSON error body, beside the existing `detail`:

```json
{ "detail": "packet exceeds max packet bytes", "code": "packet_too_large" }
```

- The status stays 400 and the `detail` text stays the same, so existing clients keep working.
- HTTP 413 was considered. It would change behaviour for existing clients, and reverse proxies also return 413 for their own limits, so it would not identify ARQS as the source.
- The error does not state the current limit. A client asks `GET /limits`, which respects the operator's choice about disclosure.

The same field SHOULD separate the 409 responses to `POST /packets` *(proposed codes)*:

| Code | Meaning | Client response |
| --- | --- | --- |
| `packet_too_large` | the packet exceeds the current limit | do not resend unchanged; refresh the limit |
| `queue_full` | an endpoint, node or global queue limit is reached | wait and retry |
| `storage_full` | the server's storage limit is reached | wait and retry |
| `packet_id_conflict` | this packet ID belongs to a different packet | do not retry |

Codes are stable once released. Clients MUST tolerate unknown codes and fall back to the status.

## 5. Client behaviour

### 5.1 Libraries

The Python and Kotlin libraries gain `limits()` and expose the error code. Existing methods, defaults and exceptions keep working. The libraries report; applications decide what to do.

### 5.2 Applications

An application chooses its packet limit in this order:

1. the value reported by `GET /limits`;
2. a value the user set in advanced settings;
3. the application's built-in default, currently 262,144.

It SHOULD read the endpoint at setup, at application start and after `packet_too_large`. It MUST NOT discover the limit by sending trial packets. A reported value is untrusted input, so the application still applies its own memory and storage bounds.

### 5.3 When the operator lowers the limit

1. A send fails with `packet_too_large`.
2. The application reads `GET /limits` again and adopts the new value.
3. If the endpoint is unavailable and the application was using a value above its built-in default, it drops to the default.
4. If that also fails, it stops and says that the server accepts smaller packets than expected, and points to the advanced setting.
5. Content that no longer fits is prepared again at the new size, or refused with a clear reason. It MUST NOT be retried unchanged or lost silently.

A chunked transfer already in progress may have a fixed chunk size and need to start again with smaller chunks. The application must handle this visibly.

Lowering the limit affects new sends only. Larger packets already queued are still delivered.

## 6. Effects of raising the limit

These need documenting for operators when the feature is built:

- An inbox batch can hold 200 packets. At 1 MiB each that is about 200 MiB, while both client libraries cap a response at 64 MiB by default. Clients that receive large packets need a smaller batch or a higher cap.
- Server memory use rises with packet size and batch size.
- A reverse proxy may have its own request size limit.

## 7. Compatibility with other planned features

- **Database.** This feature needs no schema change. Both plans below redesign startup migration, which is why the mode lives in `config.toml`.
- **Private server access, Draft 3.** Its gate protects new routes automatically (§9.1), and this feature adds no exemption. In private mode only an admitted node could reach `/limits`, following §9.7. Draft 3 §17 says that it adds no capability endpoint and no new field to existing public payloads. That describes Draft 3's own scope. This feature is separate and owner-approved, and whichever is implemented second MUST update §9.7 and §17 to match. Private-mode generic 404 responses MUST NOT gain a `code`.
- **Deletion credentials.** No overlap. This feature does not touch node identity, keys, deletion or their responses.

| Client and server | Behaviour |
| --- | --- |
| Old client, new server | Works as before. The new field is ignored. |
| New client, old server | `/limits` returns 404. The client uses its setting or default, and may recognise the old error text. |
| New client, new server | Full behaviour, if the operator enables the endpoint. |

## 8. Acceptance tests

- Each mode with no key, a valid key and an invalid key; `off` by default; an invalid mode fails at startup.
- A live limit change appears in both `/limits` and enforcement without a restart.
- A packet at the limit is accepted, and one byte over returns 400, the existing text and `packet_too_large`.
- Each listed 409 cause returns its code with status and text unchanged.
- Lowering the limit leaves queued larger packets deliverable.
- Existing server and client suites pass unmodified.
- Both libraries handle success, 404, malformed replies, and missing and unknown codes.

## 9. Left for implementation

Final path and code names, library type and method names, whether other endpoints also gain codes, and release versions.
