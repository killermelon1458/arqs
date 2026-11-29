"""Focused checks for response framing and diagnostic trust boundaries."""

import http.client
import io
import json
from unittest.mock import patch

import pytest
import python_repro as fixtures

api = fixtures.api


class GuardedStream(io.BytesIO):
    """Record reads at the stream boundary and forbid an unlimited read."""

    def __init__(self, wire):
        super().__init__(wire)
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        assert 0 <= size <= 8192
        return super().read(size)


def response_for(wire):
    response_class = getattr(api, "_BoundedHTTPResponse", http.client.HTTPResponse)
    stream = GuardedStream(wire)

    class Socket:
        def makefile(self, *args):
            return stream

    return response_class(Socket()), stream


@pytest.mark.parametrize("status", [200, 503])
def test_invalid_chunk_size_never_reaches_stream_read(status):
    # This in-memory fixture cannot perform an unbounded stream read.
    prefix = f"HTTP/1.1 {status} Test\r\nTransfer-Encoding: chunked\r\n\r\n".encode()
    for line in (b"-1", b"+1", b"0x1", b"1_0"):
        response, stream = response_for(prefix + line + b"\r\nx\r\n0\r\n\r\n")
        with response, pytest.raises(api.ARQSProtocolError):
            response.begin()
            api._read_bounded(response, 16, status)
        assert not stream.read_sizes
        assert stream.closed


@pytest.mark.parametrize("wire", [b"1\r\nx!!0\r\n\r\n", b"1\r\nx\r\n0\r\n", b"2\r\nx"])
def test_incomplete_or_invalid_chunk_framing_rejected(wire):
    response, stream = response_for(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + wire)
    with response, pytest.raises(api.ARQSProtocolError):
        response.begin()
        api._read_bounded(response, 16, 200)
    assert stream.closed


def test_valid_chunk_extensions_and_trailers_and_budget_boundary():
    header = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
    payload = b"abcdef"
    wire = b'3;name="a;b"\r\nabc\r\n3\r\ndef\r\n0\r\nX-Info: ok\r\n\r\n'
    for limit in (5, 6):
        response, stream = response_for(header + wire)
        with response:
            response.begin()
            if limit == 6:
                assert api._read_bounded(response, limit, 200) == payload
            else:
                with pytest.raises(api.ARQSResponseTooLargeError) as caught:
                    api._read_bounded(response, limit, 200)
                assert caught.value.observed_length == 6
        assert stream.closed


def test_normalized_bearer_and_unknown_response_headers_are_not_traced():
    token = "Synthetic-Credential-Fixture"
    events = []
    body = fixtures.encoded({"deliveries": [], "note": token, token: "test"})
    with fixtures.server(dict(body=body, headers={token: "fixture", "X-Untrusted": token})) as (url, _):
        client = api.ARQSClient(url, api_key=f"  Bearer {token}  ", api_key_header="Authorization",
                                trace_hook=events.append, trace_payloads=True)
        assert client.poll_inbox() == []
    assert token not in str(events)
    assert "X-Untrusted" not in str(events)
    assert events[-1]["status_code"] == 200
    assert json.loads(events[-1]["raw_body"])["note"] == "<redacted>"


def test_malformed_json_has_no_raw_diagnostic():
    events = []
    credential = "synthetic-returned-key"
    with fixtures.server(dict(body=b'{"api_key":"' + credential.encode())) as (url, _):
        client = api.ARQSClient(url, trace_hook=events.append, trace_payloads=True)
        with pytest.raises(json.JSONDecodeError) as caught:
            client.register()
    assert credential not in caught.value.doc
    assert credential not in str(events)


def test_malformed_redirect_is_typed_closed_and_not_followed():
    for location in ("https://[invalid", "https://example.invalid:bad", "https://", "https://exa mple.invalid"):
        with fixtures.server(dict(status=302, headers={"Location": location})) as (url, seen):
            client = api.ARQSClient(url, api_key=fixtures.KEY)
            responses = []
            original = api._read_bounded

            def track(response, *args):
                responses.append(response)
                return original(response, *args)

            with patch.object(api, "_read_bounded", track), pytest.raises(api.ARQSHTTPError) as caught:
                client.list_endpoints()
            assert caught.value.status_code == 302
            assert caught.value.redirect_url is None
            assert responses[0].closed
            probe = client._probe_health(url, timeout=1)
            assert probe.reachable and probe.status_code == 302 and probe.final_url is None
            assert len(seen) == 2
            assert not seen[-1]["api_key_present"]


def test_redirect_destination_path_is_omitted():
    location = "https://user:synthetic-password@example.invalid/private-token?q=secret#fragment"
    with fixtures.server(dict(status=302, headers={"Location": location})) as (url, _):
        with pytest.raises(api.ARQSHTTPError) as caught:
            api.ARQSClient(url).health()
    assert caught.value.redirect_url == "https://example.invalid"
