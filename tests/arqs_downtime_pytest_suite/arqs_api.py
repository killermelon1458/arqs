from __future__ import annotations

"""
ARQS scripting API client.

This file is intended to track the ARQS server implementation that
currently exists in this repository. It is a low-level transport client,
not a frozen spec snapshot.

Design choices in this client:
- node-centric auth with one API key per node
- endpoint-to-endpoint routing only
- explicit link-code based linking only
- inbox polling at node scope, as exposed by the current server
- transport ACK only; ACK deletes the packet/delivery on the server
- standard-library only; no third-party client dependency required
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request
import http.client
import ipaddress
import re
import sys
import time
import json
import uuid


LinkMode = Literal["bidirectional", "a_to_b", "b_to_a"]
AckStatus = Literal["received", "handled", "rejected", "failed", "invalid", "unsupported"]
TransportPolicy = Literal["allow_http", "prefer_https", "require_https"]

DEFAULT_API_KEY_HEADER = "X-ARQS-API-Key"
AUTHORIZATION_HEADER = "Authorization"
__version__ = "1.1.0"
DEFAULT_MAX_RESPONSE_BYTES = 64 * 1024 * 1024


class ARQSError(Exception):
    """Base ARQS client error."""


class ARQSHTTPError(ARQSError):
    """Raised when the ARQS server returns a non-2xx response."""

    def __init__(
        self,
        status_code: int,
        detail: Any,
        *,
        response_json: Any | None = None,
        response_text: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.detail = detail
        self.response_json = response_json
        self.response_text = response_text
        self.redirect_url: str | None = None
        super().__init__(f"ARQS HTTP {status_code}")

    @staticmethod
    def _detail_string(detail: Any) -> str:
        if isinstance(detail, str):
            return detail
        try:
            return json.dumps(detail, ensure_ascii=False)
        except Exception:
            return repr(detail)


class ARQSResponseTooLargeError(ARQSError):
    """HTTP body exceeded the byte budget. Contains no response content."""

    def __init__(self, limit: int, *, declared_length: int | None = None,
                 observed_length: int | None = None, status_code: int | None = None) -> None:
        self.limit = limit
        self.declared_length = declared_length
        self.observed_length = observed_length
        self.status_code = status_code
        super().__init__(f"ARQS response exceeds {limit} bytes (HTTP {status_code})")


class ARQSProtocolError(ARQSError):
    """Invalid HTTP framing or response text encoding (JSON errors remain JSONDecodeError)."""


class ARQSConnectionError(ARQSError):
    """Raised for local transport issues such as DNS, TCP, or timeout failures."""


class ARQSInsecureTransportError(ARQSError):
    """Raised when an authenticated request would send credentials over insecure HTTP."""


@dataclass(frozen=True)
class NodeIdentity:
    node_id: uuid.UUID
    api_key: str
    default_endpoint_id: uuid.UUID

    def to_dict(self) -> dict[str, str]:
        return {
            "node_id": str(self.node_id),
            "api_key": self.api_key,
            "default_endpoint_id": str(self.default_endpoint_id),
        }

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> "NodeIdentity":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            node_id=_parse_uuid(raw["node_id"]),
            api_key=str(raw["api_key"]),
            default_endpoint_id=_parse_uuid(raw["default_endpoint_id"]),
        )


@dataclass(frozen=True)
class RotatedKey:
    node_id: uuid.UUID
    api_key: str

@dataclass(frozen=True)
class IdentityDeleteResult:
    deleted: bool
    node_id: uuid.UUID
    endpoints_deleted: int
    links_deleted: int
    routes_deleted: int
    link_codes_deleted: int
    packets_deleted: int
    deliveries_deleted: int
    send_events_deleted: int


@dataclass(frozen=True)
class Endpoint:
    endpoint_id: uuid.UUID
    node_id: uuid.UUID
    endpoint_name: str | None
    kind: str | None
    meta: dict[str, Any] | None
    created_at: datetime
    status: str


@dataclass(frozen=True)
class LinkCode:
    link_code_id: uuid.UUID
    code: str
    source_endpoint_id: uuid.UUID
    requested_mode: LinkMode
    created_at: datetime
    expires_at: datetime
    status: str


@dataclass(frozen=True)
class Link:
    link_id: uuid.UUID
    endpoint_a_id: uuid.UUID
    endpoint_b_id: uuid.UUID
    mode: str
    created_at: datetime
    status: str


@dataclass(frozen=True)
class PacketSendResult:
    result: Literal["accepted", "duplicate"]
    packet_id: uuid.UUID
    delivery_id: uuid.UUID | None
    expires_at: datetime | None


@dataclass(frozen=True)
class DeliveryPacket:
    packet_id: uuid.UUID
    version: int
    from_endpoint_id: uuid.UUID
    to_endpoint_id: uuid.UUID
    headers: dict[str, Any]
    body: str | None
    data: dict[str, Any]
    meta: dict[str, Any]
    created_at: datetime
    expires_at: datetime | None


@dataclass(frozen=True)
class Delivery:
    delivery_id: uuid.UUID
    destination_endpoint_id: uuid.UUID
    queued_at: datetime
    state: str
    last_attempt_at: datetime | None
    packet: DeliveryPacket


@dataclass(frozen=True)
class HealthStatus:
    status: str
    time: datetime


@dataclass(frozen=True)
class ServerStats:
    nodes_total: int
    endpoints_total: int
    active_links_total: int
    queued_packets_total: int
    queued_bytes_total: int
    link_codes_active_total: int
    time: datetime


@dataclass(frozen=True)
class TransportProbeAttempt:
    requested_url: str
    final_url: str | None
    reachable: bool
    redirected: bool
    status_code: int | None
    error: str | None


@dataclass(frozen=True)
class TransportProbeResult:
    original_base_url: str
    normalized_http_base_url: str | None
    normalized_https_base_url: str | None
    http_attempt: TransportProbeAttempt | None
    https_attempt: TransportProbeAttempt | None
    recommended_base_url: str | None
    classification: str


class _BoundedHTTPResponse(http.client.HTTPResponse):
    """Replace only the stdlib chunk-body decoder, before it reads chunk data."""

    _chunk_remaining = 0
    _needs_chunk_terminator = False

    def _read_chunked(self, amt: int | None = None) -> bytes:
        # HTTPResponse.read delegates here on supported CPython versions.
        # No caller is allowed to request all chunk data at once.
        if amt is None or not 0 <= amt <= 8192:
            raise ARQSProtocolError("Invalid chunk read budget")
        result = bytearray()
        while len(result) < amt:
            if self._chunk_remaining == 0:
                if self._needs_chunk_terminator and self.fp.read(2) != b"\r\n":
                    raise ARQSProtocolError("Invalid HTTP chunk terminator")
                line = self._chunk_line()
                size, separator, extension = line.partition(b";")
                digits = size.rstrip(b" \t") if separator else size
                if not re.fullmatch(rb"[0-9a-fA-F]+", digits):
                    raise ARQSProtocolError("Invalid HTTP chunk size")
                significant = digits.lstrip(b"0")
                if len(significant) > 16:
                    raise ARQSProtocolError("Invalid HTTP chunk size")
                if separator and (not extension.strip() or re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", extension)):
                    raise ARQSProtocolError("Invalid HTTP chunk extension")
                self._chunk_remaining = int(significant or b"0", 16)
                if self._chunk_remaining == 0:
                    self._read_chunk_trailers()
                    self.close()
                    break
                self._needs_chunk_terminator = True
            count = min(amt - len(result), self._chunk_remaining)
            chunk = self.fp.read(count)
            if len(chunk) != count:
                raise ARQSProtocolError("Truncated HTTP chunk")
            result.extend(chunk)
            self._chunk_remaining -= count
        return bytes(result)

    def _chunk_line(self) -> bytes:
        line = self.fp.readline(65537)
        if len(line) > 65536 or not line.endswith(b"\r\n"):
            raise ARQSProtocolError("Invalid HTTP chunk line")
        return line[:-2]

    def _read_chunk_trailers(self) -> None:
        remaining = 65536
        for _ in range(101):
            line = self._chunk_line()
            remaining -= len(line) + 2
            if remaining < 0:
                break
            if not line:
                return
            name, colon, value = line.partition(b":")
            if not colon or not re.fullmatch(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name):
                raise ARQSProtocolError("Invalid HTTP chunk trailer")
            if re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", value):
                raise ARQSProtocolError("Invalid HTTP chunk trailer")
        raise ARQSProtocolError("HTTP chunk trailers exceed framing limits")


class _HTTPConnection(http.client.HTTPConnection):
    response_class = _BoundedHTTPResponse


class _HTTPSConnection(http.client.HTTPSConnection):
    response_class = _BoundedHTTPResponse


class _HTTPHandler(urllib_request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib_request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=self._context)


class _NoRedirectHandler(urllib_request.HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, headers):
        # Keep the response for the normal HTTP status error handler. The
        # inherited handler parses Location even when redirect_request is disabled.
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _build_opener():
    return urllib_request.build_opener(_HTTPHandler(), _HTTPSHandler(), _NoRedirectHandler())


ARQSTraceHook = Callable[[dict[str, Any]], None]


class ARQSClient:
    """Thin synchronous client for the ARQS server HTTP API."""

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        api_key_header: str = DEFAULT_API_KEY_HEADER,
        user_agent: str = "arqs_api.py/1.1.0",
        transport_policy: TransportPolicy = "prefer_https",
        allow_local_http_auth: bool = True,
        trace_hook: ARQSTraceHook | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        trace_payloads: bool = False,
    ) -> None:
        self.base_url = _normalize_base_url(base_url)
        self.api_key = api_key
        self.timeout = float(timeout)
        self.api_key_header = _normalize_api_key_header(api_key_header)
        self.user_agent = user_agent
        self.transport_policy = _normalize_transport_policy(transport_policy)
        self.allow_local_http_auth = bool(allow_local_http_auth)
        self.trace_hook = trace_hook
        self.max_response_bytes = max_response_bytes
        self.trace_payloads = bool(trace_payloads)
        self.identity: NodeIdentity | None = None
        self.last_request_requested_url: str | None = None
        self.last_request_final_url: str | None = None
        self.last_request_redirected = False

    @classmethod
    def from_identity_file(
        cls,
        base_url: str,
        identity_path: str | Path,
        *,
        timeout: float = 30.0,
        api_key_header: str = DEFAULT_API_KEY_HEADER,
        user_agent: str = "arqs_api.py/1.1.0",
        transport_policy: TransportPolicy = "prefer_https",
        allow_local_http_auth: bool = True,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        trace_hook: ARQSTraceHook | None = None,
        trace_payloads: bool = False,
    ) -> "ARQSClient":
        identity = NodeIdentity.load(identity_path)
        client = cls(
            base_url,
            api_key=identity.api_key,
            timeout=timeout,
            api_key_header=api_key_header,
            user_agent=user_agent,
            transport_policy=transport_policy,
            allow_local_http_auth=allow_local_http_auth,
            max_response_bytes=max_response_bytes, trace_hook=trace_hook, trace_payloads=trace_payloads,
        )
        client.identity = identity
        return client

    @property
    def max_response_bytes(self) -> int:
        return self._max_response_bytes

    @max_response_bytes.setter
    def max_response_bytes(self, value: int) -> None:
        self._max_response_bytes = _validate_response_limit(value)

    def set_api_key(self, api_key: str | None) -> None:
        self.api_key = api_key
        if self.identity is not None and api_key != self.identity.api_key:
            self.identity = None

    def adopt_identity(self, identity: NodeIdentity) -> None:
        self.identity = identity
        self.api_key = identity.api_key

    def set_trace_hook(self, trace_hook: ARQSTraceHook | None) -> None:
        self.trace_hook = trace_hook

    def save_identity(self, path: str | Path) -> Path:
        if self.identity is None:
            raise ARQSError("no identity is currently loaded on this client")
        return self.identity.save(path)

    def register(self, node_name: str | None = None, *, adopt_identity: bool = True) -> NodeIdentity:
        payload: dict[str, Any] = {}
        if node_name is not None:
            payload["node_name"] = node_name
        data = self._request_json("POST", "/register", json_body=payload)
        identity = NodeIdentity(
            node_id=_parse_uuid(data["node_id"]),
            api_key=str(data["api_key"]),
            default_endpoint_id=_parse_uuid(data["default_endpoint_id"]),
        )
        if adopt_identity:
            self.adopt_identity(identity)
        return identity

    def rotate_key(self, *, update_client_key: bool = True) -> RotatedKey:
        data = self._request_json("POST", "/identity/rotate-key", require_auth=True)
        rotated = RotatedKey(node_id=_parse_uuid(data["node_id"]), api_key=str(data["api_key"]))
        if update_client_key:
            self.api_key = rotated.api_key
            if self.identity is not None and self.identity.node_id == rotated.node_id:
                self.identity = NodeIdentity(
                    node_id=self.identity.node_id,
                    api_key=rotated.api_key,
                    default_endpoint_id=self.identity.default_endpoint_id,
                )
        return rotated

    def delete_identity(self, *, clear_client_identity: bool = True) -> IdentityDeleteResult:
        data = self._request_json("DELETE", "/identity", require_auth=True)
        result = IdentityDeleteResult(
            deleted=bool(data["deleted"]),
            node_id=_parse_uuid(data["node_id"]),
            endpoints_deleted=int(data["endpoints_deleted"]),
            links_deleted=int(data["links_deleted"]),
            routes_deleted=int(data["routes_deleted"]),
            link_codes_deleted=int(data["link_codes_deleted"]),
            packets_deleted=int(data["packets_deleted"]),
            deliveries_deleted=int(data["deliveries_deleted"]),
            send_events_deleted=int(data["send_events_deleted"]),
        )
        if clear_client_identity:
            self.api_key = None
            self.identity = None
        return result

    def list_endpoints(self) -> list[Endpoint]:
        data = self._request_json("GET", "/endpoints", require_auth=True)
        return [_parse_endpoint(item) for item in data]

    def create_endpoint(
        self,
        *,
        endpoint_name: str | None = None,
        kind: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> Endpoint:
        payload = {
            "endpoint_name": endpoint_name,
            "kind": kind,
            "meta": meta,
        }
        data = self._request_json("POST", "/endpoints", json_body=payload, require_auth=True)
        return _parse_endpoint(data)

    def delete_endpoint(self, endpoint_id: str | uuid.UUID) -> dict[str, Any]:
        return self._request_json("DELETE", f"/endpoints/{_stringify_id(endpoint_id)}", require_auth=True)

    def request_link_code(
        self,
        source_endpoint_id: str | uuid.UUID,
        *,
        requested_mode: LinkMode = "bidirectional",
    ) -> LinkCode:
        payload = {
            "source_endpoint_id": _stringify_id(source_endpoint_id),
            "requested_mode": requested_mode,
        }
        data = self._request_json("POST", "/links/request", json_body=payload, require_auth=True)
        return _parse_link_code(data)

    def redeem_link_code(self, code: str, destination_endpoint_id: str | uuid.UUID) -> Link:
        payload = {
            "code": code.strip().upper(),
            "destination_endpoint_id": _stringify_id(destination_endpoint_id),
        }
        data = self._request_json("POST", "/links/redeem", json_body=payload, require_auth=True)
        return _parse_link(data)

    def list_links(self) -> list[Link]:
        data = self._request_json("GET", "/links", require_auth=True)
        return [_parse_link(item) for item in data]

    def revoke_link(self, link_id: str | uuid.UUID) -> dict[str, Any]:
        return self._request_json("DELETE", f"/links/{_stringify_id(link_id)}", require_auth=True)

    def send_packet(
        self,
        *,
        from_endpoint_id: str | uuid.UUID,
        to_endpoint_id: str | uuid.UUID,
        body: str | None = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
        ttl_seconds: int | None = None,
        packet_id: str | uuid.UUID | None = None,
        version: int = 1,
    ) -> PacketSendResult:
        data_payload = data or {}
        if not body and not data_payload:
            raise ValueError("at least one of body or non-empty data must be present")
        payload: dict[str, Any] = {
            "version": version,
            "packet_id": _stringify_id(packet_id or uuid.uuid4()),
            "from_endpoint_id": _stringify_id(from_endpoint_id),
            "to_endpoint_id": _stringify_id(to_endpoint_id),
            "headers": headers or {},
            "body": body,
            "data": data_payload,
            "meta": meta or {},
        }
        if ttl_seconds is not None:
            payload["ttl_seconds"] = int(ttl_seconds)
        result = self._request_json("POST", "/packets", json_body=payload, require_auth=True)
        return PacketSendResult(
            result=result["result"],
            packet_id=_parse_uuid(result["packet_id"]),
            delivery_id=_parse_uuid_or_none(result.get("delivery_id")),
            expires_at=_parse_datetime_or_none(result.get("expires_at")),
        )

    def poll_inbox(
        self,
        *,
        wait: int = 0,
        limit: int = 100,
        request_timeout: float | None = None,
        max_response_bytes: int | None = None,
    ) -> list[Delivery]:
        timeout = request_timeout if request_timeout is not None else max(self.timeout, float(wait) + 5.0)
        params = {"wait": int(wait), "limit": int(limit)}
        result = self._request_json("GET", "/inbox", params=params, require_auth=True, timeout=timeout,
                                    max_response_bytes=max_response_bytes)
        return [_parse_delivery(item) for item in result.get("deliveries", [])]

    def ack_delivery(self, delivery_id: str | uuid.UUID, *, status: AckStatus = "handled") -> dict[str, Any]:
        payload = {
            "delivery_id": _stringify_id(delivery_id),
            "status": status,
        }
        return self._request_json("POST", "/packet_ack", json_body=payload, require_auth=True)

    def ack_packet(self, packet_id: str | uuid.UUID, *, status: AckStatus = "handled") -> dict[str, Any]:
        payload = {
            "packet_id": _stringify_id(packet_id),
            "status": status,
        }
        return self._request_json("POST", "/packet_ack", json_body=payload, require_auth=True)

    def health(self) -> HealthStatus:
        result = self._request_json("GET", "/health")
        return HealthStatus(
            status=str(result["status"]),
            time=_parse_datetime(result["time"]),
        )

    def stats(self) -> ServerStats:
        result = self._request_json("GET", "/stats")
        return ServerStats(
            nodes_total=int(result["nodes_total"]),
            endpoints_total=int(result["endpoints_total"]),
            active_links_total=int(result["active_links_total"]),
            queued_packets_total=int(result["queued_packets_total"]),
            queued_bytes_total=int(result["queued_bytes_total"]),
            link_codes_active_total=int(result["link_codes_active_total"]),
            time=_parse_datetime(result["time"]),
        )

    def probe_transport(self, base_url: str | None = None, *, timeout: float | None = None) -> TransportProbeResult:
        original_base_url = _normalize_base_url(base_url or self.base_url)
        parts = urllib_parse.urlsplit(original_base_url)
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"}:
            raise ValueError("ARQS base URL must use http:// or https:// for transport probing")

        normalized_http_base_url = None
        normalized_https_base_url = None
        if scheme == "http":
            normalized_http_base_url = original_base_url
            try:
                normalized_https_base_url = _swap_scheme(original_base_url, "https")
            except ValueError:
                normalized_https_base_url = None
        else:
            normalized_https_base_url = original_base_url
            try:
                normalized_http_base_url = _swap_scheme(original_base_url, "http")
            except ValueError:
                normalized_http_base_url = None

        effective_timeout = self.timeout if timeout is None else float(timeout)
        http_attempt: TransportProbeAttempt | None = None
        https_attempt: TransportProbeAttempt | None = None
        recommended_base_url: str | None = None
        classification = "unreachable"

        if scheme == "https":
            https_attempt = self._probe_health(normalized_https_base_url, timeout=effective_timeout)
            if https_attempt.reachable:
                classification = "https_only"
                recommended_base_url = normalized_https_base_url
            else:
                classification = "https_failed"
        else:
            http_attempt = self._probe_health(normalized_http_base_url, timeout=effective_timeout)
            if normalized_https_base_url is not None:
                https_attempt = self._probe_health(normalized_https_base_url, timeout=effective_timeout)

            if http_attempt.redirected and http_attempt.final_url and _is_https_url(http_attempt.final_url):
                classification = "http_redirects_to_https"
                recommended_base_url = normalized_https_base_url if https_attempt is not None and https_attempt.reachable else None
            elif http_attempt.reachable and https_attempt is not None and https_attempt.reachable:
                classification = "both_http_and_https"
                recommended_base_url = normalized_https_base_url
            elif https_attempt is not None and https_attempt.reachable:
                classification = "https_only"
                recommended_base_url = normalized_https_base_url
            elif http_attempt.reachable:
                classification = "http_only"
                recommended_base_url = normalized_http_base_url
            else:
                classification = "unreachable"

        return TransportProbeResult(
            original_base_url=original_base_url,
            normalized_http_base_url=normalized_http_base_url,
            normalized_https_base_url=normalized_https_base_url,
            http_attempt=http_attempt,
            https_attempt=https_attempt,
            recommended_base_url=recommended_base_url,
            classification=classification,
        )

    def _request_json(
        self, method: str, path: str, *, json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None, require_auth: bool = False,
        timeout: float | None = None, max_response_bytes: int | None = None,
    ) -> Any:
        limit = self.max_response_bytes if max_response_bytes is None else _validate_response_limit(max_response_bytes)
        effective_timeout = self.timeout if timeout is None else float(timeout)
        url = self._build_url(path, params=params)
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        body_bytes = None
        if json_body is not None:
            headers["Content-Type"] = "application/json"
            body_bytes = json.dumps(json_body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if require_auth or path == "/register":
            self._ensure_authenticated_transport_allowed()
        api_key = self.api_key
        token = _bearer_token(api_key) if api_key else None
        if require_auth:
            if not api_key:
                raise ARQSError("this request requires an API key, but no API key is set")
            headers[self.api_key_header] = f"Bearer {token}" if self.api_key_header == AUTHORIZATION_HEADER else api_key
        secrets = tuple(sorted({value for value in (api_key, token) if value}, key=len, reverse=True))

        # Keep event keys stable, but never emit arbitrary headers, error detail or
        # credentials returned by control-plane operations. Payload opt-in is limited
        # to packet send/inbox; even these JSON trees have secret fields redacted.
        payload_diagnostics = self.trace_hook is not None and self.trace_payloads and path in {"/packets", "/inbox"}
        started = time.monotonic()
        operation = path
        if method.upper() == "DELETE" and path.startswith(("/endpoints/", "/links/")):
            operation = path.split("/", 2)[1]
            operation = f"/{operation}/{{id}}"
        common = dict(method=method.upper(), path=operation, url=_safe_origin(url))
        self._emit_trace("http_request", **common, params=params or {},
                         headers=_redact_trace_headers(headers),
                         body=_trace_json(json_body, secrets) if payload_diagnostics else None,
                         timeout_seconds=effective_timeout, require_auth=require_auth)
        req = urllib_request.Request(url=url, data=body_bytes, headers=headers, method=method.upper())
        try:
            # A private opener prevents process-global redirect settings from weakening
            # this client's credential boundary. TLS verification remains urllib's default.
            try:
                response = _build_opener().open(req, timeout=effective_timeout)
            except urllib_error.HTTPError as error:
                response = error
            with response:
                status = response.getcode()
                self._record_last_request(url, url)
                wire = _read_bounded(response, limit, status)
                try:
                    raw = wire.decode("utf-8")
                except UnicodeDecodeError:
                    raise ARQSProtocolError("Invalid UTF-8 HTTP response") from None
                parsed = None
                malformed_json = False
                if raw:
                    try:
                        parsed = json.loads(raw)
                    except json.JSONDecodeError:
                        malformed_json = True
                if malformed_json and 200 <= status < 300:
                    # Raise outside the parser's except block so the original
                    # exception and its raw document are not chained.
                    del raw, wire
                    raise json.JSONDecodeError("Invalid ARQS JSON response", "", 0)
                self._emit_trace("http_response" if 200 <= status < 300 else "http_response_error",
                                 **common, final_url=_safe_origin(url), redirected=False, status_code=status,
                                 elapsed_seconds=time.monotonic()-started,
                                 headers=_redact_trace_headers(dict(response.headers.items())),
                                 raw_body=_trace_json(parsed, secrets) if payload_diagnostics and 200 <= status < 300 else None,
                                 detail=None)
                if not 200 <= status < 300:
                    detail = parsed.get("detail", parsed) if isinstance(parsed, dict) else parsed if parsed is not None else raw
                    error = ARQSHTTPError(status, detail, response_json=parsed, response_text=raw)
                    # Retain only an origin hint, never a redirect path or request target.
                    if 300 <= status < 400:
                        error.redirect_url = _redirect_destination(url, response.headers.get("Location"), secrets)
                    raise error
                return parsed
        except ARQSResponseTooLargeError as error:
            self._emit_trace("http_response_too_large", **common, status_code=error.status_code,
                             limit=error.limit, declared_length=error.declared_length,
                             observed_length=error.observed_length, elapsed_seconds=time.monotonic()-started)
            raise
        except (urllib_error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
            self._record_last_request(url, None)
            self._emit_trace("http_transport_error", **common, error=type(error).__name__,
                             elapsed_seconds=time.monotonic()-started)
            raise ARQSConnectionError("ARQS connection or response read failed") from None

    def _build_url(self, path: str, *, params: dict[str, Any] | None = None) -> str:
        url = f"{self.base_url}{path if path.startswith('/') else '/' + path}"
        if params:
            encoded = urllib_parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
            if encoded:
                url = f"{url}?{encoded}"
        return url

    def _probe_health(self, base_url: str | None, *, timeout: float) -> TransportProbeAttempt | None:
        if not base_url:
            return None

        requested_url = f"{base_url}/health"
        req = urllib_request.Request(
            url=requested_url,
            headers={"Accept": "application/json", "User-Agent": self.user_agent},
            method="GET",
        )
        opener = _build_opener()
        try:
            with opener.open(req, timeout=timeout) as response:
                final_url = _normalize_observed_url(response.geturl()) or requested_url
                return TransportProbeAttempt(
                    requested_url=requested_url,
                    final_url=final_url,
                    reachable=True,
                    redirected=final_url != requested_url,
                    status_code=response.getcode(),
                    error=None,
                )
        except urllib_error.HTTPError as exc:
            with exc:
                if exc.code in {301, 302, 303, 307, 308}:
                    normalized_final_url = _redirect_destination(requested_url, exc.headers.get("Location"))
                    return TransportProbeAttempt(
                        requested_url=requested_url,
                        final_url=normalized_final_url,
                        reachable=True,
                        redirected=normalized_final_url is not None and normalized_final_url != requested_url,
                        status_code=exc.code,
                        error=None,
                    )
                return TransportProbeAttempt(
                    requested_url=requested_url,
                    final_url=requested_url,
                    reachable=True,
                    redirected=False,
                    status_code=exc.code,
                    error=None,
                )
        except (urllib_error.URLError, OSError, http.client.HTTPException):
            return TransportProbeAttempt(
                requested_url=requested_url,
                final_url=None,
                reachable=False,
                redirected=False,
                status_code=None,
                error="Connection failed",
            )

    def _ensure_authenticated_transport_allowed(self) -> None:
        if not _is_http_url(self.base_url):
            return
        if self.transport_policy == "allow_http":
            return
        if self.transport_policy == "prefer_https" and self.allow_local_http_auth and _host_is_loopback_or_local(self.base_url):
            return
        raise ARQSInsecureTransportError(
            "Credential-bearing ARQS request blocked because base URL uses HTTP. Use HTTPS or explicitly allow HTTP transport."
        )

    def _record_last_request(self, requested_url: str, final_url: str | None) -> None:
        self.last_request_requested_url = requested_url
        self.last_request_final_url = final_url
        self.last_request_redirected = bool(final_url and final_url != requested_url)

    def _emit_trace(self, event: str, **payload: Any) -> None:
        if self.trace_hook is None:
            return
        try:
            self.trace_hook(
                {
                    "event": event,
                    "logged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "base_url": _safe_origin(self.base_url),
                    **payload,
                }
            )
        except Exception:
            return


def _stringify_id(value: str | uuid.UUID) -> str:
    if isinstance(value, uuid.UUID):
        return str(value)
    return str(value)


def _normalize_base_url(base_url: str) -> str:
    raw = str(base_url or "").strip()
    if not raw:
        return ""
    parts = urllib_parse.urlsplit(raw)
    if not parts.scheme:
        return raw.rstrip("/")
    normalized_path = parts.path.rstrip("/")
    return urllib_parse.urlunsplit((parts.scheme.lower(), parts.netloc, normalized_path, "", ""))


def _swap_scheme(base_url: str, scheme: str) -> str:
    normalized = _normalize_base_url(base_url)
    parts = urllib_parse.urlsplit(normalized)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        raise ValueError("ARQS base URL must include an http or https scheme and host")
    return urllib_parse.urlunsplit((scheme.lower(), parts.netloc, parts.path, "", ""))


def _is_https_url(base_url: str) -> bool:
    return urllib_parse.urlsplit(_normalize_base_url(base_url)).scheme.lower() == "https"


def _is_http_url(base_url: str) -> bool:
    return urllib_parse.urlsplit(_normalize_base_url(base_url)).scheme.lower() == "http"


def _host_is_loopback_or_local(base_url: str) -> bool:
    host = urllib_parse.urlsplit(_normalize_base_url(base_url)).hostname
    if not host:
        return False
    lowered = host.lower()
    if lowered in {"localhost", "::1"}:
        return True
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def _normalize_observed_url(value: str | None) -> str | None:
    if not value:
        return None
    parts = urllib_parse.urlsplit(str(value))
    path = parts.path.rstrip("/")
    return urllib_parse.urlunsplit((parts.scheme.lower(), parts.netloc, path, parts.query, parts.fragment))


def _normalize_transport_policy(value: TransportPolicy | str) -> TransportPolicy:
    policy = str(value or "").strip().lower()
    if policy in {"allow_http", "prefer_https", "require_https"}:
        return policy
    raise ValueError("transport_policy must be 'allow_http', 'prefer_https', or 'require_https'")


def _normalize_api_key_header(value: str) -> str:
    header = str(value or "").strip()
    lowered = header.lower()
    if lowered == DEFAULT_API_KEY_HEADER.lower():
        return DEFAULT_API_KEY_HEADER
    if lowered == AUTHORIZATION_HEADER.lower():
        return AUTHORIZATION_HEADER
    raise ValueError("api_key_header must be 'X-ARQS-API-Key' or 'Authorization'")


def _validate_response_limit(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= sys.maxsize - 1:
        raise ValueError("max_response_bytes must be a positive integer <= sys.maxsize - 1")
    return value


def _read_bounded(response: Any, limit: int, status: int) -> bytes:
    declared = None
    lengths = response.headers.get_all("Content-Length", [])
    encodings = response.headers.get_all("Transfer-Encoding", [])
    if encodings and (lengths or len(encodings) != 1 or encodings[0].lower() != "chunked"):
        raise ARQSProtocolError("Invalid or unsupported HTTP transfer framing")
    if status in (204, 304) or 100 <= status < 200:
        return b""
    if lengths:
        if len(lengths) != 1 or not lengths[0].strip().isascii() or not lengths[0].strip().isdigit():
            raise ARQSProtocolError("Invalid HTTP Content-Length")
        try:
            declared = int(lengths[0])
        except ValueError:
            raise ARQSProtocolError("Invalid HTTP Content-Length") from None
        if declared > limit:
            raise ARQSResponseTooLargeError(limit, declared_length=declared, status_code=status)
    result = bytearray()
    while True:
        chunk = response.read(min(8192, limit - len(result) + 1))
        if not chunk:
            break
        if len(result) + len(chunk) > limit:
            # Drop accumulated content before constructing a safe exception.
            observed = len(result) + len(chunk)
            result.clear()
            chunk = b""
            raise ARQSResponseTooLargeError(limit, declared_length=declared,
                                           observed_length=observed, status_code=status)
        result.extend(chunk)
    if declared is not None and len(result) != declared:
        raise ARQSProtocolError("Truncated HTTP response")
    return bytes(result)


def _safe_origin(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urllib_parse.urlsplit(value)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            return None
        host = parts.hostname
        if ":" in host:
            host = f"[{host}]"
        port = f":{parts.port}" if parts.port is not None else ""
        return urllib_parse.urlunsplit((parts.scheme.lower(), host + port, "", "", ""))
    except ValueError:
        return None


def _redirect_destination(base: str, location: str | None, secrets: tuple[str, ...] = ()) -> str | None:
    if not location or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in location):
        return None
    try:
        parts = urllib_parse.urlsplit(location)
        if parts.scheme and (parts.scheme not in {"http", "https"} or not parts.netloc):
            return None
        if location.startswith("//") and not parts.netloc:
            return None
        destination = _safe_origin(urllib_parse.urljoin(base, location))
    except ValueError:
        return None
    if destination and not any(secret.lower() in destination.lower() for secret in secrets):
        return destination
    return None


def _redact_trace_headers(headers: dict[str, Any]) -> dict[str, str]:
    # Both names and values are allowlisted. An arbitrary header name can
    # contain a credential just as easily as its value.
    types = {
        "accept": {"application/json"},
        "content-type": {"application/json", "application/json; charset=utf-8"},
        "content-encoding": {"identity", "gzip"},
        "transfer-encoding": {"chunked"},
    }
    metadata = {}
    for key, value in headers.items():
        name, normalized = key.lower(), str(value).lower()
        if name in types and normalized in types[name]:
            metadata[name] = normalized
    return metadata


def _bearer_token(api_key: str) -> str:
    token = api_key.strip()
    return token[7:].strip() if token.lower().startswith("bearer ") else token


def _trace_json(value: Any, secrets: tuple[str, ...]) -> str | None:
    secret_fields = {"apikey", "authorization", "xarqsapikey", "code", "linkcode", "token", "password", "secret", "accesstoken", "refreshtoken"}

    def scrub(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, "<redacted>")
        return text

    def redact(item: Any) -> Any:
        if isinstance(item, dict):
            return {scrub(k): "<redacted>" if k.lower().replace("_", "").replace("-", "") in secret_fields
                    else redact(v) for k, v in item.items()}
        if isinstance(item, list):
            return [redact(v) for v in item]
        return scrub(item) if isinstance(item, str) else item

    try:
        return json.dumps(redact(value), ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        # Optional diagnostics must not break a transport operation.
        return None


def _parse_uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value))


def _parse_uuid_or_none(value: Any) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    return _parse_uuid(value)


def _parse_datetime(value: Any) -> datetime:
    dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_datetime_or_none(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    return _parse_datetime(value)


def _parse_endpoint(data: dict[str, Any]) -> Endpoint:
    return Endpoint(
        endpoint_id=_parse_uuid(data["endpoint_id"]),
        node_id=_parse_uuid(data["node_id"]),
        endpoint_name=data.get("endpoint_name"),
        kind=data.get("kind"),
        meta=data.get("meta"),
        created_at=_parse_datetime(data["created_at"]),
        status=str(data["status"]),
    )


def _parse_link_code(data: dict[str, Any]) -> LinkCode:
    return LinkCode(
        link_code_id=_parse_uuid(data["link_code_id"]),
        code=str(data["code"]),
        source_endpoint_id=_parse_uuid(data["source_endpoint_id"]),
        requested_mode=data["requested_mode"],
        created_at=_parse_datetime(data["created_at"]),
        expires_at=_parse_datetime(data["expires_at"]),
        status=str(data["status"]),
    )


def _parse_link(data: dict[str, Any]) -> Link:
    return Link(
        link_id=_parse_uuid(data["link_id"]),
        endpoint_a_id=_parse_uuid(data["endpoint_a_id"]),
        endpoint_b_id=_parse_uuid(data["endpoint_b_id"]),
        mode=str(data["mode"]),
        created_at=_parse_datetime(data["created_at"]),
        status=str(data["status"]),
    )


def _parse_delivery(data: dict[str, Any]) -> Delivery:
    packet_data = data["packet"]
    packet = DeliveryPacket(
        packet_id=_parse_uuid(packet_data["packet_id"]),
        version=int(packet_data["version"]),
        from_endpoint_id=_parse_uuid(packet_data["from_endpoint_id"]),
        to_endpoint_id=_parse_uuid(packet_data["to_endpoint_id"]),
        headers=dict(packet_data.get("headers") or {}),
        body=packet_data.get("body"),
        data=dict(packet_data.get("data") or {}),
        meta=dict(packet_data.get("meta") or {}),
        created_at=_parse_datetime(packet_data["created_at"]),
        expires_at=_parse_datetime_or_none(packet_data.get("expires_at")),
    )
    return Delivery(
        delivery_id=_parse_uuid(data["delivery_id"]),
        destination_endpoint_id=_parse_uuid(data["destination_endpoint_id"]),
        queued_at=_parse_datetime(data["queued_at"]),
        state=str(data["state"]),
        last_attempt_at=_parse_datetime_or_none(data.get("last_attempt_at")),
        packet=packet,
    )


__all__ = [
    "ARQSError",
    "ARQSResponseTooLargeError",
    "ARQSProtocolError",
    "DEFAULT_MAX_RESPONSE_BYTES",
    "__version__",
    "ARQSHTTPError",
    "ARQSConnectionError",
    "ARQSInsecureTransportError",
    "NodeIdentity",
    "RotatedKey",
    "IdentityDeleteResult",
    "Endpoint",
    "LinkCode",
    "Link",
    "PacketSendResult",
    "DeliveryPacket",
    "Delivery",
    "HealthStatus",
    "ServerStats",
    "TransportProbeAttempt",
    "TransportProbeResult",
    "ARQSClient",
    "LinkMode",
    "AckStatus",
    "TransportPolicy",
]
