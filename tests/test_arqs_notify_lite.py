from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid


REPO_ROOT = Path(__file__).resolve().parents[1]
NOTIFIER_ROOT = REPO_ROOT / "clients" / "notifiers" / "arqs_notify_lite"
sys.path.insert(0, str(NOTIFIER_ROOT))

import arqs_notify  # noqa: E402
import arqs_notify_private  # noqa: E402
from arqs_api import ARQSConnectionError, Link, LinkCode, NodeIdentity, PacketSendResult  # noqa: E402


class _CaptureClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send_packet(self, **kwargs):
        self.calls.append(kwargs)
        return PacketSendResult(
            result="accepted",
            packet_id=uuid.UUID(str(kwargs["packet_id"])),
            delivery_id=uuid.uuid4(),
            expires_at=None,
        )


class _FailingClient:
    def send_packet(self, **kwargs):
        raise ARQSConnectionError("temporary failure")


class _LinkClient:
    def __init__(self, links: list[Link]) -> None:
        self.links = links

    def list_links(self) -> list[Link]:
        return self.links


class ArqsNotifyLiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._client_factory = arqs_notify._client_from_config

    def tearDown(self) -> None:
        arqs_notify._client_from_config = self._client_factory

    def test_send_once_does_not_rewrite_config_or_identity_and_builds_notification_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._write_ready_config(tmpdir, aliases=("phone",))
            config_before = paths["config"].read_bytes()
            identity_before = paths["identity"].read_bytes()
            config_mtime = paths["config"].stat().st_mtime_ns
            identity_mtime = paths["identity"].stat().st_mtime_ns
            client = _CaptureClient()
            arqs_notify._client_from_config = lambda config, identity, **kwargs: client

            summary = arqs_notify.load_target("phone", config_path=str(paths["config"])).send(
                "Computer restarted successfully",
                mode="once",
            )

            self.assertTrue(summary.ok)
            self.assertEqual(config_before, paths["config"].read_bytes())
            self.assertEqual(identity_before, paths["identity"].read_bytes())
            self.assertEqual(config_mtime, paths["config"].stat().st_mtime_ns)
            self.assertEqual(identity_mtime, paths["identity"].stat().st_mtime_ns)
            self.assertEqual(1, len(client.calls))
            call = client.calls[0]
            self.assertEqual("notification.v1", call["headers"]["arqs_type"])
            self.assertEqual("application/json", call["headers"]["content_type"])
            self.assertEqual("phone", call["meta"]["target_alias"])
            self.assertEqual("Computer restarted successfully", call["data"]["title"])
            self.assertEqual("Computer restarted successfully", call["data"]["body"])

    def test_multi_alias_send_uses_shared_notification_and_batch_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._write_ready_config(tmpdir, aliases=("phone", "discord"))
            client = _CaptureClient()
            arqs_notify._client_from_config = lambda config, identity, **kwargs: client

            summary = arqs_notify.send_notification(
                str(paths["config"]),
                to=["phone", "discord"],
                title="Backup complete",
                body="Daily backup completed successfully",
                level="success",
            )

            self.assertTrue(summary.ok)
            self.assertEqual(2, len(client.calls))
            notification_ids = {call["data"]["notification_id"] for call in client.calls}
            batch_ids = {call["data"]["batch_id"] for call in client.calls}
            packet_ids = {call["packet_id"] for call in client.calls}
            self.assertEqual(1, len(notification_ids))
            self.assertEqual(1, len(batch_ids))
            self.assertEqual(2, len(packet_ids))
            self.assertEqual({"phone", "discord"}, {call["meta"]["target_alias"] for call in client.calls})

    def test_sync_alias_turns_redeemed_pending_link_into_ready_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._write_pending_config(tmpdir, alias="phone")
            source = uuid.UUID(paths["source_endpoint_id"])
            remote = uuid.uuid4()
            link = Link(
                link_id=uuid.uuid4(),
                endpoint_a_id=source,
                endpoint_b_id=remote,
                mode="a_to_b",
                created_at=datetime.now(timezone.utc),
                status="active",
            )
            arqs_notify._client_from_config = lambda config, identity, **kwargs: _LinkClient([link])

            target = arqs_notify.sync_alias("phone", config_path=str(paths["config"]))
            config = arqs_notify.load_config(str(paths["config"]))

            self.assertEqual("phone", target.alias)
            self.assertNotIn("phone", config.pending_links)
            self.assertEqual(str(remote), config.targets["phone"].remote_endpoint_id)
            self.assertTrue(config.targets["phone"].can_send)

    def test_queue_pool_queues_retryable_failures_and_flush_moves_sent_items(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = self._write_ready_config(tmpdir, aliases=("phone",), queue_pool_dir="queue")
            arqs_notify._client_from_config = lambda config, identity, **kwargs: _FailingClient()

            summary = arqs_notify.send_notification(
                str(paths["config"]),
                to="phone",
                message="queued message",
                mode="queue-pool",
            )

            self.assertTrue(summary.ok)
            self.assertEqual(1, len(summary.queued))
            queued_dir = Path(tmpdir) / "queue" / "queued"
            sent_dir = Path(tmpdir) / "queue" / "sent"
            self.assertEqual(1, len(list(queued_dir.glob("*.json"))))

            arqs_notify._client_from_config = lambda config, identity, **kwargs: _CaptureClient()
            flush = arqs_notify.flush_queue_pool(config_path=str(paths["config"]))

            self.assertTrue(flush.ok)
            self.assertEqual(1, len(flush.sent))
            self.assertEqual([], list(queued_dir.glob("*.json")))
            self.assertEqual(1, len(list(sent_dir.glob("*.json"))))

    def test_private_wrapper_formats_plain_message_body(self) -> None:
        body = arqs_notify_private._format_message("text inside the send call")

        self.assertTrue(body.startswith("text inside the send call\nhost: "))
        self.assertIn("\nipv4: ", body)
        self.assertNotIn("source:", body)
        self.assertNotIn("notification_id", body)

    def test_private_wrapper_server_candidates_come_from_environment(self) -> None:
        env = arqs_notify_private.URLS_ENV_VAR
        original = os.environ.pop(env, None)
        try:
            self.assertEqual(arqs_notify_private.DEFAULT_URLS, arqs_notify_private._candidate_urls())
            self.assertEqual(("http://127.0.0.1:8080",), arqs_notify_private.DEFAULT_URLS)
            os.environ[env] = " http://arqs-a.example:8080, http://arqs-b.example:9000 "
            self.assertEqual(
                ("http://arqs-a.example:8080", "http://arqs-b.example:9000"),
                arqs_notify_private._candidate_urls(),
            )
            os.environ[env] = " , "
            self.assertEqual(arqs_notify_private.DEFAULT_URLS, arqs_notify_private._candidate_urls())
        finally:
            os.environ.pop(env, None)
            if original is not None:
                os.environ[env] = original

    def test_private_wrapper_resolution_tries_configured_candidates_in_order(self) -> None:
        env = arqs_notify_private.URLS_ENV_VAR
        original_env = os.environ.pop(env, None)
        originals = (
            arqs_notify_private._read_saved_url,
            arqs_notify_private._save_resolved_url,
            arqs_notify_private._server_responds,
        )
        tried: list[str] = []
        saved: list[str] = []
        try:
            arqs_notify_private._read_saved_url = lambda: None
            arqs_notify_private._save_resolved_url = saved.append
            arqs_notify_private._server_responds = (
                lambda url, timeout: tried.append(url) or url.endswith(":9000")
            )
            os.environ[env] = "arqs-a.example,http://arqs-b.example:9000"
            resolved = arqs_notify_private._resolve_base_url(url=None, timeout=1.0)
            self.assertEqual("http://arqs-b.example:9000", resolved)
            self.assertEqual(["http://arqs-a.example:8080", "http://arqs-b.example:9000"], tried)
            self.assertEqual([resolved], saved)

            arqs_notify_private._server_responds = lambda url, timeout: False
            with self.assertRaises(arqs_notify_private.PrivateNotifyError) as ctx:
                arqs_notify_private._resolve_base_url(url=None, timeout=1.0)
            self.assertIn(env, str(ctx.exception))
        finally:
            (
                arqs_notify_private._read_saved_url,
                arqs_notify_private._save_resolved_url,
                arqs_notify_private._server_responds,
            ) = originals
            os.environ.pop(env, None)
            if original_env is not None:
                os.environ[env] = original_env

    def test_private_wrapper_probes_route_toward_configured_server_first(self) -> None:
        connected: list[tuple[str, int]] = []

        class _FakeSocket:
            def __init__(self, *args) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc) -> None:
                return None

            def connect(self, address) -> None:
                connected.append(address)

            def getsockname(self):
                return ("192.0.2.25", 40000)

        original = arqs_notify_private.socket.socket
        arqs_notify_private.socket.socket = _FakeSocket
        try:
            address = arqs_notify_private._best_ipv4_address("http://arqs-server.example:9000")
        finally:
            arqs_notify_private.socket.socket = original
        self.assertEqual("192.0.2.25", address)
        self.assertEqual(
            [("arqs-server.example", 9000), (arqs_notify_private.ROUTE_PROBE_HOST, 80)],
            connected,
        )

    def test_private_wrapper_contains_no_private_network_literals(self) -> None:
        import ipaddress
        import re

        source = (NOTIFIER_ROOT / "arqs_notify_private.py").read_text(encoding="utf-8")
        for literal in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", source):
            address = ipaddress.ip_address(literal)
            self.assertTrue(
                address.is_loopback or address.is_unspecified or address.is_global,
                "deployment-specific private address literal in arqs_notify_private.py",
            )

    def _write_ready_config(
        self,
        tmpdir: str,
        *,
        aliases: tuple[str, ...],
        queue_pool_dir: str | None = None,
    ) -> dict[str, Path | str]:
        root = Path(tmpdir)
        config_path = root / "notify_config.json"
        identity_path = root / "identity.json"
        identity = NodeIdentity(
            node_id=uuid.uuid4(),
            api_key="test-key",
            default_endpoint_id=uuid.uuid4(),
        )
        identity.save(identity_path)
        targets = {}
        for alias in aliases:
            targets[alias] = {
                "alias": alias,
                "remote_endpoint_id": str(uuid.uuid4()),
                "link_id": str(uuid.uuid4()),
                "mode": "a_to_b",
                "can_send": True,
                "created_at": "2026-04-26T22:00:00Z",
                "updated_at": "2026-04-26T22:00:00Z",
            }
        config_path.write_text(
            json.dumps(
                {
                    "base_url": "http://127.0.0.1:8000",
                    "node_name": "test-notifier",
                    "identity_path": "./identity.json",
                    "transport_policy": "prefer_https",
                    "allow_local_http_auth": True,
                    "default_from_endpoint_id": str(identity.default_endpoint_id),
                    "queue_pool_dir": queue_pool_dir,
                    "targets": targets,
                    "pending_links": {},
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return {
            "config": config_path,
            "identity": identity_path,
            "default_endpoint_id": str(identity.default_endpoint_id),
        }

    def _write_pending_config(self, tmpdir: str, *, alias: str) -> dict[str, Path | str]:
        root = Path(tmpdir)
        config_path = root / "notify_config.json"
        identity_path = root / "identity.json"
        identity = NodeIdentity(
            node_id=uuid.uuid4(),
            api_key="test-key",
            default_endpoint_id=uuid.uuid4(),
        )
        identity.save(identity_path)
        link_code = LinkCode(
            link_code_id=uuid.uuid4(),
            code="ABC123",
            source_endpoint_id=identity.default_endpoint_id,
            requested_mode="a_to_b",
            created_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
            status="active",
        )
        config = arqs_notify.NotifyConfig(
            config_path=str(config_path),
            base_url="http://127.0.0.1:8000",
            node_name="test-notifier",
            identity_path="./identity.json",
            default_from_endpoint_id=str(identity.default_endpoint_id),
            pending_links={alias: arqs_notify.PendingLinkRecord.from_link_code(alias, link_code)},
        )
        arqs_notify.save_config(config, str(config_path))
        return {
            "config": config_path,
            "identity": identity_path,
            "source_endpoint_id": str(identity.default_endpoint_id),
        }


if __name__ == "__main__":
    unittest.main()
