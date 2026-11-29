# Python-to-Kotlin conventions parity

Reference: `apis/arqs_conventions.py` (read-only). Every name in its explicit
`__all__` export list has a Kotlin equivalent. The packet header draft describes
additional reserved ideas; those do not expand this implementation's scope.

## Complete public inventory

| Python export | Kotlin equivalent | Behavior |
|---|---|---|
| `ARQS_ENVELOPE_V1` | `ARQS_ENVELOPE_V1` | Exact wire identifier / ordered required-header list. |
| `CORE_V1_HEADERS` | `CORE_V1_HEADERS` | Exact wire identifier / ordered required-header list. |
| `DecodedPacketView` | `DecodedPacketView` | Immutable properties; bodyBytes is a read-only-by-contract ByteArray, errors is List<String>; added typed issues. |
| `HEADER_ARQS_ENVELOPE` | `HEADER_ARQS_ENVELOPE` | Exact wire identifier / ordered required-header list. |
| `HEADER_ARQS_TYPE` | `HEADER_ARQS_TYPE` | Exact wire identifier / ordered required-header list. |
| `HEADER_CAUSATION_ID` | `HEADER_CAUSATION_ID` | Exact wire identifier / ordered required-header list. |
| `HEADER_CONTENT_ENCODING` | `HEADER_CONTENT_ENCODING` | Exact wire identifier / ordered required-header list. |
| `HEADER_CONTENT_TRANSFER_ENCODING` | `HEADER_CONTENT_TRANSFER_ENCODING` | Exact wire identifier / ordered required-header list. |
| `HEADER_CONTENT_TYPE` | `HEADER_CONTENT_TYPE` | Exact wire identifier / ordered required-header list. |
| `HEADER_CORRELATION_ID` | `HEADER_CORRELATION_ID` | Exact wire identifier / ordered required-header list. |
| `HEADER_ENCRYPTION` | `HEADER_ENCRYPTION` | Exact wire identifier / ordered required-header list. |
| `HEADER_RECEIPT_REQUEST` | `HEADER_RECEIPT_REQUEST` | Exact wire identifier / ordered required-header list. |
| `TYPE_COMMAND_RESPONSE_V1` | `TYPE_COMMAND_RESPONSE_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_COMMAND_V1` | `TYPE_COMMAND_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_MESSAGE_V1` | `TYPE_MESSAGE_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_NOTIFICATION_V1` | `TYPE_NOTIFICATION_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_PRESENCE_PING_V1` | `TYPE_PRESENCE_PING_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_PRESENCE_PONG_V1` | `TYPE_PRESENCE_PONG_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_RECEIPT_PROCESSED_V1` | `TYPE_RECEIPT_PROCESSED_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_RECEIPT_READ_V1` | `TYPE_RECEIPT_READ_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_RECEIPT_RECEIVED_V1` | `TYPE_RECEIPT_RECEIVED_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_REACTION_V1` | `TYPE_REACTION_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_SCRIPT_FAILURE_TRACEBACK_V1` | `TYPE_SCRIPT_FAILURE_TRACEBACK_V1` | Exact wire identifier / ordered required-header list. |
| `TYPE_SCRIPT_FAILURE_V1` | `TYPE_SCRIPT_FAILURE_V1` | Exact wire identifier / ordered required-header list. |
| `build_client_meta` | `buildClientMeta` | Same implemented operation; see differences and signature notes below. |
| `build_reaction_key` | `buildReactionKey` | Same implemented operation; see differences and signature notes below. |
| `build_receipt_headers` | `buildReceiptHeaders` | Same implemented operation; see differences and signature notes below. |
| `build_v1_headers` | `buildV1Headers` | Same implemented operation; see differences and signature notes below. |
| `decode_packet_view` | `decodePacketView` | Same implemented operation; see differences and signature notes below. |
| `get_causation_id` | `getCausationId` | Same implemented operation; see differences and signature notes below. |
| `get_correlation_id` | `getCorrelationId` | Same implemented operation; see differences and signature notes below. |
| `get_packet_type` | `getPacketType` | Same implemented operation; see differences and signature notes below. |
| `get_reaction_emoji_identity` | `getReactionEmojiIdentity` | Same implemented operation; see differences and signature notes below. |
| `get_reaction_key` | `getReactionKey` | Same implemented operation; see differences and signature notes below. |
| `get_receipt_request` | `getReceiptRequest` | Same implemented operation; see differences and signature notes below. |
| `is_convention_v1` | `isConventionV1` | Same implemented operation; see differences and signature notes below. |
| `is_presence_ping_type` | `isPresencePingType` | Same implemented operation; see differences and signature notes below. |
| `is_presence_pong_type` | `isPresencePongType` | Same implemented operation; see differences and signature notes below. |
| `is_receipt_type` | `isReceiptType` | Same implemented operation; see differences and signature notes below. |
| `render_packet_text` | `renderPacketText` | Same implemented operation; see differences and signature notes below. |
| `render_reaction_text` | `renderReactionText` | Same implemented operation; see differences and signature notes below. |
| `should_ignore_receipt_request` | `shouldIgnoreReceiptRequest` | Same implemented operation; see differences and signature notes below. |

## Types, defaults and precedence

Header/data/meta mappings use JsonObject with unrestricted nested JsonElement
values. Packet types are open strings. IDs accepted by builders are String values;
pass UUID.toString() from transport, or use UUID overloads for receipt/reaction
builders. Standard, uppercase, compact, braced and urn:uuid: forms normalize to
lowercase canonical UUIDs. Invalid builder IDs throw IllegalArgumentException;
invalid getter IDs return null. Java's permissive short UUID forms are rejected.

`buildV1Headers(arqsType, contentType, contentTransferEncoding="utf-8",
contentEncoding="identity", encryption="none", receiptRequest=null,
correlationId=null, causationId=null, extraHeaders=null)` preserves the Python
merge order: extras first, six core values override, explicitly normalized optional
arguments override extras only when present/nonempty. Absent/empty optional
arguments leave any corresponding extra header intact, even an invalid one.
`receiptRequest` is List<*>?; strings, booleans, numbers, null and JsonElement inputs
normalize like Python's loose list. Getter receipt requests require a JsonArray;
unsupported shapes return an empty list. Duplicates and unknown receipt names are
preserved; this is normalization rather than an allowlist.

`buildClientMeta(client, adapter=null, extraMeta=null)` lets extraMeta override even
client/adapter. Empty adapter is omitted. `buildReceiptHeaders` preserves an existing
valid correlation ID, sets causation to the original packet ID, uses application/json
and requests no further receipts. Classification alone never sends anything.
Presence classification recognizes only presence.ping.v1 / presence.pong.v1, not
the draft's additional ping.v1 spelling. Receipt prefixes are case-sensitive.

`DecodedPacketView` maps is_convention_v1→isConventionV1, arqs_type→arqsType,
content_type→contentType, body_text→bodyText, body_bytes→bodyBytes, errors→errors.
`issues` adds stable DecodeErrorCode plus message values. Bytes and text remain
separate. JSON body text is not parsed as application data or a known schema.

Reaction helpers are included because they are already public and implemented,
although the authorization's example list did not enumerate them. Their emoji
identity precedence, SHA-256 canonical JSON reaction keys and text fallbacks match
Python. They provide no reaction transmission or execution framework.

## Intentional differences and reference discrepancies

- Explicit unknown envelope versions fail with UNSUPPORTED_ENVELOPE rather than
  falling back to legacy plaintext as Python currently does. Missing/null/empty
  envelope still means legacy. Encryption other than none fails even in legacy
  packets; Python's legacy branch currently bypasses the encryption check.
- Rendering returns a decoding-error label before any structured-data or reaction
  fallback. Python currently renders nonempty data before reporting decode errors.
  This prevents rejected/encrypted/malformed packets appearing to be valid data.
- DecodeLimits defaults to 8 MiB transfer input and 8 MiB final output, including
  legacy and binary bodies. Streaming GZIP inflation bounds cumulative output,
  including concatenated members. Python gzip.decompress has no output limit.
- Strict Base64 accepts only standard alphabet, complete quartets and final padding.
  It rejects whitespace, URL-safe characters and extra padding. Python validate=True
  nevertheless accepts redundant padding after an already aligned complete block
  (e.g. YWJj====); Kotlin intentionally rejects it. Both accept noncanonical pad bits.
- GZIP checks header framing, CRC32 and uncompressed length, concatenated members
  and zero padding, and rejects truncated streams/trailing junk. Kotlin additionally
  verifies optional header CRC and rejects reserved flags; Python does not validate
  all those optional header fields. Empty compressed input yields empty bytes as in
  Python. New compression formats and encryption suites are not implemented.
- Charset failures are structured errors, including unknown charset names; Python
  only catches UnicodeDecodeError and lets LookupError escape. Malformed/unmappable
  text is never replaced. Common Python aliases (utf_8, latin_1, utf-8-sig) are
  supported, including BOM handling; other charset availability follows the JVM /
  Android runtime. This is not an implementation of every Python codec (e.g. its
  non-text transformation codecs). Generic UTF-16/UTF-32 intentionally requires a BOM (or an explicit endian
  charset). Python bytes.decode accepts BOM-less generic input using native byte
  order, which can interpret the same wire bytes differently across machines.
  Kotlin rejects that ambiguous form with INVALID_TEXT; cross-language tests
  explicitly cover both ambiguous generic forms and portable explicit endian forms.
- Unknown transfer encodings are errors even when body is null; Python returns
  empty bytes before checking that particular encoding when body is None.
- Error strings retain comparable diagnostic prefixes, but omit platform-specific
  exception text and raw payload snippets. Tests compare error category/prefix,
  not JVM-vs-Python exception prose. No decoder logging or networking is performed.
- JSON values are preserved without string-map conversion. Loose string coercion
  of non-string known-header values supports Python-style booleans/containers;
  exotic numeric lexical forms and Python repr escaping need not be identical.
  Valid textual standard header fields and ordinary receipt string lists match.
- Pretty JSON rendering uses Kotlin serialization's two-space indentation. Tests
  compare structured JSON semantically where spacing differs. It does not establish
  that an application understands a custom packet's schema.

The header document is a draft with reserved encryption, blob, additional presence
and compression ideas. Neither the Python implementation nor this module implements
those mechanisms. The decoder is a format helper, not decompression trust, E2EE,
command execution, automatic receipts, transport ACK or application validation.
