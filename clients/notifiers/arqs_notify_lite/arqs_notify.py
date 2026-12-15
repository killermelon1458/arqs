from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Literal

try:
    from .arqs_api import (
        ARQSClient,
        ARQSConnectionError,
        ARQSError,
        ARQSHTTPError,
        ARQSInsecureTransportError,
        Link,
        LinkCode,
        NodeIdentity,
        PacketSendResult,
    )
    from .arqs_conventions import TYPE_NOTIFICATION_V1, build_client_meta, build_v1_headers
except ImportError:
    from arqs_api import (  # type: ignore[no-redef]
        ARQSClient,
        ARQSConnectionError,
        ARQSError,
        ARQSHTTPError,
        ARQSInsecureTransportError,
        Link,
        LinkCode,
        NodeIdentity,
        PacketSendResult,
    )
    from arqs_conventions import TYPE_NOTIFICATION_V1, build_client_meta, build_v1_headers  # type: ignore[no-redef]


DEFAULT_CONFIG_PATH = "notify_config.json"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_NODE_NAME = "arqs-notifier"
DEFAULT_IDENTITY_PATH = "./identity.json"
DEFAULT_TRANSPORT_POLICY = "prefer_https"
DEFAULT_TIMEOUT_SECONDS = 30.0
REQUESTED_LINK_MODE = "a_to_b"
SUPPORTED_LEVELS = {"debug", "info", "success", "warning", "error", "critical"}
SUPPORTED_SEND_MODES = {"once", "retry-window", "queue-pool"}
SUPPORTED_LINK_MODES = {"a_to_b", "b_to_a", "bidirectional"}
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


class ARQSNotifyError(Exception):
    """Base exception for notifier setup and usage errors."""


class ConfigError(ARQSNotifyError):
    """Raised when notifier configuration is invalid."""


class NotConfiguredError(ConfigError):
    """Raised when a required config, identity, or queue path is missing."""


class AliasNotFoundError(ARQSNotifyError):
    """Raised when an alias does not exist in local config."""


class AliasNotReadyError(ARQSNotifyError):
    """Raised when an alias exists but cannot send notifications yet."""


class RemoveAliasError(ARQSNotifyError):
    """Raised when normal alias removal cannot revoke its server link."""


@dataclass
class TargetRecord:
    alias: str
    remote_endpoint_id: str
    link_id: str | None
    mode: str
    can_send: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_dict(cls, alias: str, raw: dict[str, Any]) -> "TargetRecord":
        record_alias = _normalize_alias(raw.get("alias", alias))
        mode = _normalize_link_mode(raw.get("mode", REQUESTED_LINK_MODE))
        remote_endpoint_id = _normalize_uuid_string(raw.get("remote_endpoint_id"), "remote_endpoint_id")
        link_id = raw.get("link_id")
        return cls(
            alias=record_alias,
            remote_endpoint_id=remote_endpoint_id,
            link_id=None if link_id in (None, "") else _normalize_uuid_string(link_id, "link_id"),
            mode=mode,
            can_send=bool(raw.get("can_send", _mode_allows_default_endpoint_send(mode))),
            created_at=_parse_datetime(raw.get("created_at")),
            updated_at=_parse_datetime(raw.get("updated_at")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "remote_endpoint_id": self.remote_endpoint_id,
            "link_id": self.link_id,
            "mode": self.mode,
            "can_send": self.can_send,
            "created_at": _to_iso(self.created_at),
            "updated_at": _to_iso(self.updated_at),
        }


@dataclass
class PendingLinkRecord:
    alias: str
    code: str
    source_endpoint_id: str
    requested_mode: str
    created_at: datetime
    expires_at: datetime

    @classmethod
    def from_dict(cls, alias: str, raw: dict[str, Any]) -> "PendingLinkRecord":
        return cls(
            alias=_normalize_alias(raw.get("alias", alias)),
            code=str(raw.get("code") or "").strip().upper(),
            source_endpoint_id=_normalize_uuid_string(raw.get("source_endpoint_id"), "source_endpoint_id"),
            requested_mode=_normalize_link_mode(raw.get("requested_mode", REQUESTED_LINK_MODE)),
            created_at=_parse_datetime(raw.get("created_at")),
            expires_at=_parse_datetime(raw.get("expires_at")),
        )

    @classmethod
    def from_link_code(cls, alias: str, link_code: LinkCode) -> "PendingLinkRecord":
        return cls(
            alias=_normalize_alias(alias),
            code=link_code.code,
            source_endpoint_id=str(link_code.source_endpoint_id),
            requested_mode=str(link_code.requested_mode),
            created_at=link_code.created_at,
            expires_at=link_code.expires_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias": self.alias,
            "code": self.code,
            "source_endpoint_id": self.source_endpoint_id,
            "requested_mode": self.requested_mode,
            "created_at": _to_iso(self.created_at),
            "expires_at": _to_iso(self.expires_at),
        }


@dataclass
class NotifyConfig:
    config_path: str
    base_url: str = DEFAULT_BASE_URL
    node_name: str = DEFAULT_NODE_NAME
    identity_path: str = DEFAULT_IDENTITY_PATH
    transport_policy: str = DEFAULT_TRANSPORT_POLICY
    allow_local_http_auth: bool = True
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    default_from_endpoint_id: str | None = None
    queue_pool_dir: str | None = None
    targets: dict[str, TargetRecord] = field(default_factory=dict)
    pending_links: dict[str, PendingLinkRecord] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], config_path: str) -> "NotifyConfig":
        if not isinstance(raw, dict):
            raise ConfigError("notifier config must be a JSON object")

        targets_raw = raw.get("targets", {})
        pending_raw = raw.get("pending_links", {})
        if not isinstance(targets_raw, dict):
            raise ConfigError("config field 'targets' must be an object")
        if not isinstance(pending_raw, dict):
            raise ConfigError("config field 'pending_links' must be an object")

        targets: dict[str, TargetRecord] = {}
        for alias, target_raw in targets_raw.items():
            if not isinstance(target_raw, dict):
                raise ConfigError(f"target alias {alias!r} must be an object")
            normalized_alias = _normalize_alias(alias)
            record = TargetRecord.from_dict(normalized_alias, target_raw)
            targets[record.alias] = record

        pending_links: dict[str, PendingLinkRecord] = {}
        for alias, pending_link_raw in pending_raw.items():
            if not isinstance(pending_link_raw, dict):
                raise ConfigError(f"pending alias {alias!r} must be an object")
            normalized_alias = _normalize_alias(alias)
            record = PendingLinkRecord.from_dict(normalized_alias, pending_link_raw)
            pending_links[record.alias] = record

        known_keys = {
            "config_version",
            "base_url",
            "node_name",
            "identity_path",
            "transport_policy",
            "allow_local_http_auth",
            "timeout_seconds",
            "default_from_endpoint_id",
            "queue_pool_dir",
            "targets",
            "pending_links",
        }
        default_from_endpoint_id = raw.get("default_from_endpoint_id")
        return cls(
            config_path=str(config_path),
            base_url=str(raw.get("base_url") or DEFAULT_BASE_URL),
            node_name=str(raw.get("node_name") or DEFAULT_NODE_NAME),
            identity_path=str(raw.get("identity_path") or DEFAULT_IDENTITY_PATH),
            transport_policy=str(raw.get("transport_policy") or DEFAULT_TRANSPORT_POLICY),
            allow_local_http_auth=bool(raw.get("allow_local_http_auth", True)),
            timeout_seconds=_normalize_timeout(raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
            default_from_endpoint_id=None
            if default_from_endpoint_id in (None, "")
            else _normalize_uuid_string(default_from_endpoint_id, "default_from_endpoint_id"),
            queue_pool_dir=None if raw.get("queue_pool_dir") in (None, "") else str(raw.get("queue_pool_dir")),
            targets=targets,
            pending_links=pending_links,
            extra={key: value for key, value in raw.items() if key not in known_keys},
        )

    def to_dict(self) -> dict[str, Any]:
        raw = dict(self.extra)
        raw.update(
            {
                "config_version": 1,
                "base_url": self.base_url,
                "node_name": self.node_name,
                "identity_path": self.identity_path,
                "transport_policy": self.transport_policy,
                "allow_local_http_auth": self.allow_local_http_auth,
                "timeout_seconds": self.timeout_seconds,
                "default_from_endpoint_id": self.default_from_endpoint_id,
                "queue_pool_dir": self.queue_pool_dir,
                "targets": {alias: target.to_dict() for alias, target in sorted(self.targets.items())},
                "pending_links": {
                    alias: pending_link.to_dict() for alias, pending_link in sorted(self.pending_links.items())
                },
            }
        )
        return raw


@dataclass
class SenderRegistrationResult:
    node_id: str
    default_endpoint_id: str
    identity_path: str
    config_path: str
    replaced: bool = False
    delete_result: Any | None = None


@dataclass
class TargetSetupResult:
    alias: str
    ready: bool
    link_code: str | None
    expires_at: datetime | None
    requested_mode: str
    config_path: str

    def sync(self) -> "NotifyTarget":
        return sync_alias(self.alias, config_path=self.config_path)

    def wait_for_redeem(self, timeout_seconds: int = 900, poll_every: int = 5) -> "NotifyTarget":
        if self.ready:
            return load_target(self.alias, config_path=self.config_path)
        deadline = time.monotonic() + max(0, int(timeout_seconds))
        poll_delay = max(1, int(poll_every))
        last_error: Exception | None = None
        while True:
            try:
                return sync_alias(self.alias, config_path=self.config_path)
            except AliasNotReadyError as exc:
                last_error = exc
            if time.monotonic() >= deadline:
                break
            time.sleep(min(poll_delay, max(0.0, deadline - time.monotonic())))
        raise AliasNotReadyError(f"alias {self.alias!r} was not redeemed before timeout") from last_error


class SetupPending(ARQSNotifyError):
    alias: str
    link_code: str
    expires_at: datetime
    requested_mode: str
    config_path: str

    def __init__(
        self,
        alias: str,
        link_code: str,
        expires_at: datetime,
        requested_mode: str,
        config_path: str,
    ) -> None:
        self.alias = alias
        self.link_code = link_code
        self.expires_at = expires_at
        self.requested_mode = requested_mode
        self.config_path = str(config_path)
        super().__init__(
            f"alias {alias!r} is waiting for link code {link_code} to be redeemed "
            f"before {_to_iso(expires_at)}"
        )

    def sync(self) -> "NotifyTarget":
        return sync_alias(self.alias, config_path=self.config_path)


@dataclass
class RecipientSendResult:
    alias: str
    ok: bool
    status: str
    packet_id: str | None = None
    delivery_id: str | None = None
    queued: bool = False
    retryable: bool = False
    error: str | None = None


@dataclass
class SendSummary:
    ok: bool
    accepted: list[RecipientSendResult]
    queued: list[RecipientSendResult]
    failed_retryable: list[RecipientSendResult]
    failed_permanent: list[RecipientSendResult]

    @property
    def partial_failure(self) -> bool:
        successes = len(self.accepted) + len(self.queued)
        failures = len(self.failed_retryable) + len(self.failed_permanent)
        return successes > 0 and failures > 0

    @property
    def short_message(self) -> str:
        parts = [
            f"{len(self.accepted)} accepted",
            f"{len(self.queued)} queued",
            f"{len(self.failed_retryable)} retryable failed",
            f"{len(self.failed_permanent)} permanent failed",
        ]
        return ", ".join(parts)


@dataclass
class FlushSummary:
    ok: bool
    sent: list[RecipientSendResult]
    kept_retryable: list[RecipientSendResult]
    failed_permanent: list[RecipientSendResult]


class NotifyTarget:
    def __init__(self, alias: str, *, config_path: str) -> None:
        self.alias = alias
        self.config_path = str(config_path)

    def __repr__(self) -> str:
        return f"NotifyTarget(alias={self.alias!r}, ready=True)"

    def send(
        self,
        message: str | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        level: str = "info",
        mode: str = "once",
        retry_every: int = 30,
        give_up_after: int = 300,
        ttl_seconds: int | None = None,
        source: str | None = None,
        host: str | None = None,
        tags: list[str] | None = None,
        priority: str | None = None,
        extra_data: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> SendSummary:
        return send_notification(
            self.config_path,
            to=self.alias,
            message=message,
            title=title,
            body=body,
            level=level,
            mode=mode,
            retry_every=retry_every,
            give_up_after=give_up_after,
            ttl_seconds=ttl_seconds,
            source=source,
            host=host,
            tags=tags,
            priority=priority,
            extra_data=extra_data,
            timeout=timeout,
        )


class NotifyClient:
    def __init__(self, *, config_path: str, config: NotifyConfig | None = None) -> None:
        self.config_path = str(config_path)
        self.config = config if config is not None else load_config(config_path)

    def target(self, alias: str) -> NotifyTarget:
        _require_ready_target(self.config, alias)
        _load_identity(self.config)
        return NotifyTarget(_normalize_alias(alias), config_path=self.config_path)

    def send(
        self,
        to: str | list[str],
        message: str | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        level: str = "info",
        mode: str = "once",
        **kwargs: Any,
    ) -> SendSummary:
        return send_notification(
            self.config_path,
            to=to,
            message=message,
            title=title,
            body=body,
            level=level,
            mode=mode,
            **kwargs,
        )

    def send_all(
        self,
        message: str | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        level: str = "info",
        mode: str = "once",
        **kwargs: Any,
    ) -> SendSummary:
        return self.send(
            "all",
            message=message,
            title=title,
            body=body,
            level=level,
            mode=mode,
            **kwargs,
        )


def create_config_template(
    config_path: str = DEFAULT_CONFIG_PATH,
    *,
    base_url: str | None = None,
    node_name: str = DEFAULT_NODE_NAME,
    identity_path: str = DEFAULT_IDENTITY_PATH,
    queue_pool_dir: str | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    force: bool = False,
) -> None:
    path = Path(config_path)
    if path.exists() and not force:
        raise ConfigError(f"config already exists: {path}")
    config = _new_config(
        config_path=str(path),
        base_url=base_url or DEFAULT_BASE_URL,
        node_name=node_name,
        identity_path=identity_path,
        queue_pool_dir=queue_pool_dir,
        timeout_seconds=timeout_seconds,
    )
    save_config(config, str(path))


def load_config(config_path: str = DEFAULT_CONFIG_PATH) -> NotifyConfig:
    path = Path(config_path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise NotConfiguredError(f"config file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file is not valid JSON: {path}: {exc}") from exc
    return NotifyConfig.from_dict(raw, str(path))


def save_config(config: NotifyConfig, config_path: str = DEFAULT_CONFIG_PATH) -> None:
    path = Path(config_path)
    config.config_path = str(path)
    _atomic_write_json(path, config.to_dict())


def register_sender(
    config_path: str = DEFAULT_CONFIG_PATH,
    *,
    base_url: str | None = None,
    node_name: str | None = None,
    timeout: float | None = None,
) -> SenderRegistrationResult:
    config = _load_or_new_config(
        config_path,
        base_url=base_url,
        node_name=node_name or DEFAULT_NODE_NAME,
        timeout_seconds=timeout or DEFAULT_TIMEOUT_SECONDS,
    )
    if base_url is not None:
        config.base_url = base_url
    if node_name is not None:
        config.node_name = node_name

    identity_path = _identity_file(config)
    if identity_path.exists():
        raise ConfigError(f"identity already exists at {identity_path}; use replace_identity() to replace it")

    client = _new_client(config, timeout=timeout)
    identity = client.register(config.node_name)
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    identity.save(identity_path)
    config.default_from_endpoint_id = str(identity.default_endpoint_id)
    save_config(config, config_path)
    return SenderRegistrationResult(
        node_id=str(identity.node_id),
        default_endpoint_id=str(identity.default_endpoint_id),
        identity_path=str(identity_path),
        config_path=str(config_path),
    )


def replace_identity(
    config_path: str = DEFAULT_CONFIG_PATH,
    *,
    clear_targets: bool = True,
    timeout: float | None = None,
) -> SenderRegistrationResult:
    config = load_config(config_path)
    identity_path = _identity_file(config)
    delete_result: Any | None = None

    if identity_path.exists():
        try:
            old_identity = NodeIdentity.load(identity_path)
            old_client = _client_from_config(config, old_identity, timeout=timeout)
            delete_result = old_client.delete_identity(clear_client_identity=True)
        except ARQSHTTPError as exc:
            if exc.status_code not in {401, 404}:
                raise
        except (ARQSError, OSError, json.JSONDecodeError, KeyError, ValueError):
            pass
        identity_path.unlink(missing_ok=True)

    if clear_targets:
        config.targets.clear()
        config.pending_links.clear()

    client = _new_client(config, timeout=timeout)
    identity = client.register(config.node_name)
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    identity.save(identity_path)
    config.default_from_endpoint_id = str(identity.default_endpoint_id)
    save_config(config, config_path)
    return SenderRegistrationResult(
        node_id=str(identity.node_id),
        default_endpoint_id=str(identity.default_endpoint_id),
        identity_path=str(identity_path),
        config_path=str(config_path),
        replaced=True,
        delete_result=delete_result,
    )


def init_target(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    base_url: str | None = None,
    node_name: str = DEFAULT_NODE_NAME,
    force_new_link: bool = False,
    timeout: float | None = None,
) -> TargetSetupResult:
    normalized_alias = _normalize_alias(alias)
    config = _load_or_new_config(
        config_path,
        base_url=base_url,
        node_name=node_name,
        timeout_seconds=timeout or DEFAULT_TIMEOUT_SECONDS,
    )
    if base_url is not None:
        config.base_url = base_url
    if node_name:
        config.node_name = node_name

    identity_path = _identity_file(config)
    if not identity_path.exists():
        register_sender(config_path, base_url=config.base_url, node_name=config.node_name, timeout=timeout)
        config = load_config(config_path)

    if not force_new_link and normalized_alias in config.targets:
        target = _require_ready_target(config, normalized_alias)
        return TargetSetupResult(
            alias=target.alias,
            ready=True,
            link_code=None,
            expires_at=None,
            requested_mode=target.mode,
            config_path=str(config_path),
        )

    identity = _load_identity(config)
    source_endpoint_id = _default_from_endpoint_id(config, identity)
    client = _client_from_config(config, identity, timeout=timeout)
    link_code = client.request_link_code(source_endpoint_id, requested_mode=REQUESTED_LINK_MODE)
    config.pending_links[normalized_alias] = PendingLinkRecord.from_link_code(normalized_alias, link_code)
    save_config(config, config_path)
    return TargetSetupResult(
        alias=normalized_alias,
        ready=False,
        link_code=link_code.code,
        expires_at=link_code.expires_at,
        requested_mode=REQUESTED_LINK_MODE,
        config_path=str(config_path),
    )


def ensure_target(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    base_url: str | None = None,
    node_name: str = DEFAULT_NODE_NAME,
    allow_setup: bool = True,
    timeout: float | None = None,
) -> NotifyTarget:
    normalized_alias = _normalize_alias(alias)
    try:
        return load_target(normalized_alias, config_path=config_path)
    except (AliasNotFoundError, AliasNotReadyError, NotConfiguredError):
        pass

    try:
        config = load_config(config_path)
    except NotConfiguredError:
        if not allow_setup:
            raise
        setup = init_target(
            normalized_alias,
            config_path=config_path,
            base_url=base_url,
            node_name=node_name,
            timeout=timeout,
        )
        raise _setup_pending_from_result(setup)

    pending = config.pending_links.get(normalized_alias)
    if pending is not None:
        try:
            return sync_alias(normalized_alias, config_path=config_path)
        except AliasNotReadyError:
            raise _setup_pending_from_record(pending, config_path)

    if not allow_setup:
        raise NotConfiguredError(f"alias {normalized_alias!r} is not configured")

    setup = init_target(
        normalized_alias,
            config_path=config_path,
            base_url=base_url,
            node_name=node_name,
            timeout=timeout,
        )
    if setup.ready:
        return load_target(normalized_alias, config_path=config_path)
    raise _setup_pending_from_result(setup)


def sync_alias(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    timeout: float | None = None,
) -> NotifyTarget:
    normalized_alias = _normalize_alias(alias)
    config = load_config(config_path)
    if normalized_alias in config.targets and normalized_alias not in config.pending_links:
        return load_target(normalized_alias, config_path=config_path)

    pending = config.pending_links.get(normalized_alias)
    if pending is None:
        if normalized_alias in config.targets:
            return load_target(normalized_alias, config_path=config_path)
        raise AliasNotFoundError(f"alias {normalized_alias!r} is not pending or ready")

    identity = _load_identity(config)
    client = _client_from_config(config, identity, timeout=timeout)
    links = client.list_links()
    target = _target_from_pending_link(pending, links)
    if target is None:
        raise AliasNotReadyError(f"alias {normalized_alias!r} is waiting for link code {pending.code} to be redeemed")

    config.targets[normalized_alias] = target
    config.pending_links.pop(normalized_alias, None)
    save_config(config, config_path)
    return NotifyTarget(normalized_alias, config_path=config_path)


def sync_pending_aliases(
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    timeout: float | None = None,
) -> list[NotifyTarget]:
    config = load_config(config_path)
    if not config.pending_links:
        return []

    identity = _load_identity(config)
    client = _client_from_config(config, identity, timeout=timeout)
    links = client.list_links()
    synced: list[NotifyTarget] = []
    changed = False
    for alias, pending in list(config.pending_links.items()):
        target = _target_from_pending_link(pending, links)
        if target is None:
            continue
        config.targets[alias] = target
        config.pending_links.pop(alias, None)
        synced.append(NotifyTarget(alias, config_path=config_path))
        changed = True
    if changed:
        save_config(config, config_path)
    return synced


def rename_alias(
    old_alias: str,
    new_alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
) -> None:
    old = _normalize_alias(old_alias)
    new = _normalize_alias(new_alias)
    if old == new:
        return
    config = load_config(config_path)
    if new in config.targets or new in config.pending_links:
        raise ConfigError(f"alias {new!r} already exists")
    found = False
    if old in config.targets:
        target = config.targets.pop(old)
        target.alias = new
        target.updated_at = _utc_now()
        config.targets[new] = target
        found = True
    if old in config.pending_links:
        pending = config.pending_links.pop(old)
        pending.alias = new
        config.pending_links[new] = pending
        found = True
    if not found:
        raise AliasNotFoundError(f"alias {old!r} does not exist")
    save_config(config, config_path)


def remove_alias(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    timeout: float | None = None,
) -> None:
    normalized_alias = _normalize_alias(alias)
    config = load_config(config_path)
    target = config.targets.get(normalized_alias)
    pending = config.pending_links.get(normalized_alias)
    if target is None and pending is None:
        raise AliasNotFoundError(f"alias {normalized_alias!r} does not exist")

    if target is not None and target.link_id:
        identity = _load_identity(config)
        client = _client_from_config(config, identity, timeout=timeout)
        try:
            client.revoke_link(target.link_id)
        except Exception as exc:
            raise RemoveAliasError(
                f"failed to revoke server link for alias {normalized_alias!r}; local alias was kept: {exc}"
            ) from exc

    config.targets.pop(normalized_alias, None)
    config.pending_links.pop(normalized_alias, None)
    save_config(config, config_path)


def remove_alias_local_only(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
) -> None:
    normalized_alias = _normalize_alias(alias)
    config = load_config(config_path)
    removed = False
    if normalized_alias in config.targets:
        config.targets.pop(normalized_alias, None)
        removed = True
    if normalized_alias in config.pending_links:
        config.pending_links.pop(normalized_alias, None)
        removed = True
    if not removed:
        raise AliasNotFoundError(f"alias {normalized_alias!r} does not exist")
    save_config(config, config_path)


def add_alias(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    remote_endpoint_id: str,
    link_id: str | None = None,
    mode: str = REQUESTED_LINK_MODE,
) -> NotifyTarget:
    normalized_alias = _normalize_alias(alias)
    normalized_mode = _normalize_link_mode(mode)
    if not _mode_allows_default_endpoint_send(normalized_mode):
        raise ConfigError("mode 'b_to_a' does not allow this notifier's default endpoint to send")
    config = load_config(config_path)
    if normalized_alias in config.targets or normalized_alias in config.pending_links:
        raise ConfigError(f"alias {normalized_alias!r} already exists")
    now = _utc_now()
    config.targets[normalized_alias] = TargetRecord(
        alias=normalized_alias,
        remote_endpoint_id=_normalize_uuid_string(remote_endpoint_id, "remote_endpoint_id"),
        link_id=None if link_id in (None, "") else _normalize_uuid_string(link_id, "link_id"),
        mode=normalized_mode,
        can_send=_mode_allows_default_endpoint_send(normalized_mode),
        created_at=now,
        updated_at=now,
    )
    save_config(config, config_path)
    return load_target(normalized_alias, config_path=config_path)


def load_target(
    alias: str,
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
) -> NotifyTarget:
    normalized_alias = _normalize_alias(alias)
    config = load_config(config_path)
    _load_identity(config)
    _require_ready_target(config, normalized_alias)
    return NotifyTarget(normalized_alias, config_path=config_path)


def load_notifier(
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
) -> NotifyClient:
    config = load_config(config_path)
    _load_identity(config)
    return NotifyClient(config_path=config_path, config=config)


def send_notification(
    config_path: str = DEFAULT_CONFIG_PATH,
    *,
    to: str | list[str] = "all",
    message: str | None = None,
    title: str | None = None,
    body: str | None = None,
    level: str = "info",
    mode: str = "once",
    retry_every: int = 30,
    give_up_after: int = 300,
    ttl_seconds: int | None = None,
    source: str | None = None,
    host: str | None = None,
    tags: list[str] | None = None,
    priority: str | None = None,
    extra_data: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> SendSummary:
    normalized_mode = _normalize_send_mode(mode)
    config = load_config(config_path)
    identity = _load_identity(config)
    targets = _resolve_targets(config, to)
    notification = _normalize_notification(
        message=message,
        title=title,
        body=body,
        level=level,
        source=config.node_name if source is None else source,
        host=host,
        tags=tags,
        priority=priority,
        extra_data=extra_data,
    )
    packets = _build_packets(config, identity, targets, notification, ttl_seconds=ttl_seconds)
    client = _client_from_config(config, identity, timeout=timeout)

    if normalized_mode == "once":
        return _send_once(client, packets)
    if normalized_mode == "retry-window":
        return _send_retry_window(
            client,
            packets,
            retry_every=retry_every,
            give_up_after=give_up_after,
        )

    flush_queue_pool(config_path=config_path, timeout=timeout)
    accepted: list[RecipientSendResult] = []
    queued: list[RecipientSendResult] = []
    failed_permanent: list[RecipientSendResult] = []
    for packet in packets:
        result = _send_packet(client, packet)
        if result.ok:
            accepted.append(result)
        elif result.retryable:
            queued_result = _queue_packet(config, packet, last_error=result.error)
            queued.append(queued_result)
        else:
            failed_permanent.append(result)
    return SendSummary(
        ok=not failed_permanent,
        accepted=accepted,
        queued=queued,
        failed_retryable=[],
        failed_permanent=failed_permanent,
    )


def flush_queue_pool(
    *,
    config_path: str = DEFAULT_CONFIG_PATH,
    timeout: float | None = None,
) -> FlushSummary:
    config = load_config(config_path)
    identity = _load_identity(config)
    root = _queue_root(config)
    queued_dir, sent_dir, failed_dir = _ensure_queue_dirs(root)
    client = _client_from_config(config, identity, timeout=timeout)

    sent: list[RecipientSendResult] = []
    kept_retryable: list[RecipientSendResult] = []
    failed_permanent: list[RecipientSendResult] = []
    for queue_file in sorted(queued_dir.glob("*.json")):
        try:
            item = json.loads(queue_file.read_text(encoding="utf-8"))
            packet = _packet_from_queue_item(item)
            result = _send_packet(client, packet)
        except Exception as exc:
            result = RecipientSendResult(
                alias=_queue_alias_from_path(queue_file),
                ok=False,
                status="permanent_failed",
                retryable=False,
                error=str(exc),
            )

        if result.ok:
            sent.append(result)
            _move_queue_file(queue_file, sent_dir)
            continue

        try:
            item = json.loads(queue_file.read_text(encoding="utf-8"))
        except Exception:
            item = {}
        item["attempts"] = int(item.get("attempts") or 0) + 1
        item["last_attempt_at"] = _to_iso(_utc_now())
        item["last_error"] = result.error
        _atomic_write_json(queue_file, item)
        if result.retryable:
            kept_retryable.append(result)
        else:
            failed_permanent.append(result)
            _move_queue_file(queue_file, failed_dir)

    return FlushSummary(
        ok=not kept_retryable and not failed_permanent,
        sent=sent,
        kept_retryable=kept_retryable,
        failed_permanent=failed_permanent,
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return _run_cli(args, parser)
    except SetupPending as exc:
        print("ARQS notify setup is pending.", file=sys.stderr)
        print(f"Alias: {exc.alias}", file=sys.stderr)
        print(f"Link code: {exc.link_code}", file=sys.stderr)
        print(f"Expires at: {_to_iso(exc.expires_at)}", file=sys.stderr)
        return 6
    except ARQSInsecureTransportError as exc:
        print(str(exc), file=sys.stderr)
        return 5
    except ARQSHTTPError as exc:
        print(str(exc), file=sys.stderr)
        return 4
    except ARQSNotifyError as exc:
        print(str(exc), file=sys.stderr)
        return 3


def _run_cli(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    actions = [
        args.config_template,
        args.register,
        args.replace_identity,
        args.link is not None,
        args.sync is not None,
        args.sync_all,
        args.rename is not None,
        args.remove is not None,
        args.remove_local_only is not None,
        args.add_alias is not None,
        args.show,
        args.send,
        args.flush,
    ]
    if sum(bool(action) for action in actions) != 1:
        parser.error("choose exactly one action")

    config_path = args.config
    if args.config_template:
        create_config_template(
            config_path,
            base_url=args.base_url,
            node_name=args.node_name,
            queue_pool_dir=args.queue_pool_dir,
            timeout_seconds=args.timeout or DEFAULT_TIMEOUT_SECONDS,
            force=args.force,
        )
        print(f"created config template: {config_path}")
        return 0
    if args.register:
        result = register_sender(config_path, base_url=args.base_url, node_name=args.node_name, timeout=args.timeout)
        print(f"registered sender default endpoint: {_display_id(result.default_endpoint_id, args.verbose)}")
        return 0
    if args.replace_identity:
        result = replace_identity(config_path, timeout=args.timeout)
        print(f"replaced sender default endpoint: {_display_id(result.default_endpoint_id, args.verbose)}")
        return 0
    if args.link is not None:
        result = init_target(
            args.link,
            config_path=config_path,
            base_url=args.base_url,
            node_name=args.node_name,
            force_new_link=args.force,
            timeout=args.timeout,
        )
        if result.ready:
            print(f"alias {result.alias!r} is already ready")
            return 0
        if args.print_only:
            print(result.link_code)
        else:
            print(f"Redeem this ARQS link code on the receiver: {result.link_code}")
            print(f"Expires at: {_to_iso(result.expires_at)}")
        return 6
    if args.sync is not None:
        target = sync_alias(args.sync, config_path=config_path, timeout=args.timeout)
        print(f"synced alias: {target.alias}")
        return 0
    if args.sync_all:
        targets = sync_pending_aliases(config_path=config_path, timeout=args.timeout)
        print(f"synced {len(targets)} alias(es)")
        return 0
    if args.rename is not None:
        rename_alias(args.rename[0], args.rename[1], config_path=config_path)
        print(f"renamed alias {args.rename[0]!r} to {args.rename[1]!r}")
        return 0
    if args.remove is not None:
        remove_alias(args.remove, config_path=config_path, timeout=args.timeout)
        print(f"removed alias and revoked server link if present: {args.remove}")
        return 0
    if args.remove_local_only is not None:
        remove_alias_local_only(args.remove_local_only, config_path=config_path)
        print(f"removed local alias only: {args.remove_local_only}")
        return 0
    if args.add_alias is not None:
        if not args.remote_endpoint_id:
            raise ConfigError("--remote-endpoint-id is required with --add-alias")
        target = add_alias(
            args.add_alias,
            config_path=config_path,
            remote_endpoint_id=args.remote_endpoint_id,
            link_id=args.link_id,
            mode=args.link_mode,
        )
        print(f"added alias: {target.alias}")
        return 0
    if args.show:
        print(_render_show(config_path=config_path, verbose=args.verbose))
        return 0
    if args.send:
        destinations: str | list[str]
        if not args.to:
            destinations = "all"
        elif len(args.to) == 1:
            destinations = args.to[0]
        else:
            destinations = args.to
        summary = send_notification(
            config_path,
            to=destinations,
            message=args.message,
            title=args.title,
            body=args.body,
            level=args.level,
            mode=args.send_mode,
            retry_every=args.retry_every,
            give_up_after=args.give_up_after,
            ttl_seconds=args.ttl_seconds,
            source=args.source,
            host=args.host,
            tags=args.tag,
            priority=args.priority,
            timeout=args.timeout,
        )
        print(summary.short_message)
        if summary.ok:
            return 0
        return 1 if summary.partial_failure else 2
    if args.flush:
        summary = flush_queue_pool(config_path=config_path, timeout=args.timeout)
        print(
            f"{len(summary.sent)} sent, "
            f"{len(summary.kept_retryable)} kept retryable, "
            f"{len(summary.failed_permanent)} permanent failed"
        )
        return 0 if summary.ok else 1
    parser.error("no action selected")
    return 3


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ARQS Notify Lite library and CLI")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="path to notify_config.json")
    parser.add_argument("--force", action="store_true", help="overwrite templates or request a new link")
    parser.add_argument("--base-url", help="ARQS server base URL")
    parser.add_argument("--node-name", default=DEFAULT_NODE_NAME, help="sender node name for setup")
    parser.add_argument("--queue-pool-dir", help="queue pool directory for config template")
    parser.add_argument("--timeout", type=float, help="ARQS HTTP timeout in seconds")
    parser.add_argument("--verbose", action="store_true", help="show UUIDs and extra details")

    parser.add_argument("--config-template", action="store_true", help="create a config template")
    parser.add_argument("--register", action="store_true", help="register sender identity")
    parser.add_argument("--replace-identity", action="store_true", help="replace sender identity and clear aliases")
    parser.add_argument("--link", metavar="ALIAS", help="request a send-only link code for alias")
    parser.add_argument("--sync", metavar="ALIAS", help="sync one pending alias after remote redeem")
    parser.add_argument("--sync-all", action="store_true", help="sync all pending aliases")
    parser.add_argument("--rename", nargs=2, metavar=("OLD_ALIAS", "NEW_ALIAS"), help="rename a local alias")
    parser.add_argument("--remove", metavar="ALIAS", help="remove alias and revoke server-side link")
    parser.add_argument(
        "--remove-local-only",
        metavar="ALIAS",
        help="recovery only: remove alias locally without revoking server link",
    )
    parser.add_argument("--add-alias", metavar="ALIAS", help="add local alias for known remote endpoint")
    parser.add_argument("--show", action="store_true", help="show notifier status")
    parser.add_argument("--send", action="store_true", help="send a notification")
    parser.add_argument("--flush", action="store_true", help="flush queue-pool items")

    parser.add_argument("--print-only", action="store_true", help="print only link code for --link")
    parser.add_argument("--remote-endpoint-id", help="remote endpoint UUID for --add-alias")
    parser.add_argument("--link-id", help="server link UUID for --add-alias")
    parser.add_argument("--link-mode", default=REQUESTED_LINK_MODE, choices=sorted(SUPPORTED_LINK_MODES))

    parser.add_argument("--to", action="append", help="target alias for --send; repeat for multiple aliases")
    parser.add_argument("--message", help="notification message")
    parser.add_argument("--title", help="notification title")
    parser.add_argument("--body", help="notification body")
    parser.add_argument("--level", default="info", choices=sorted(SUPPORTED_LEVELS))
    parser.add_argument("--mode", dest="send_mode", default="once", choices=sorted(SUPPORTED_SEND_MODES))
    parser.add_argument("--retry-every", type=int, default=30)
    parser.add_argument("--give-up-after", type=int, default=300)
    parser.add_argument("--ttl-seconds", type=int)
    parser.add_argument("--tag", action="append", help="notification tag; repeat for multiple tags")
    parser.add_argument("--source", help="notification source")
    parser.add_argument("--host", help="notification host")
    parser.add_argument("--priority", help="notification priority")
    return parser


def _new_config(
    *,
    config_path: str,
    base_url: str = DEFAULT_BASE_URL,
    node_name: str = DEFAULT_NODE_NAME,
    identity_path: str = DEFAULT_IDENTITY_PATH,
    queue_pool_dir: str | None = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> NotifyConfig:
    return NotifyConfig(
        config_path=str(config_path),
        base_url=base_url,
        node_name=node_name,
        identity_path=identity_path,
        queue_pool_dir=queue_pool_dir,
        timeout_seconds=_normalize_timeout(timeout_seconds),
    )


def _load_or_new_config(
    config_path: str,
    *,
    base_url: str | None = None,
    node_name: str = DEFAULT_NODE_NAME,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> NotifyConfig:
    try:
        return load_config(config_path)
    except NotConfiguredError:
        return _new_config(
            config_path=config_path,
            base_url=base_url or DEFAULT_BASE_URL,
            node_name=node_name,
            timeout_seconds=timeout_seconds,
        )


def _identity_file(config: NotifyConfig) -> Path:
    return _resolve_relative_to_config(config, config.identity_path)


def _resolve_relative_to_config(config: NotifyConfig, value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return Path(config.config_path).expanduser().resolve().parent / path


def _load_identity(config: NotifyConfig) -> NodeIdentity:
    path = _identity_file(config)
    if not path.exists():
        raise NotConfiguredError(f"identity file not found: {path}")
    try:
        return NodeIdentity.load(path)
    except Exception as exc:
        raise ConfigError(f"failed to load identity file {path}: {exc}") from exc


def _effective_timeout(config: NotifyConfig, timeout: float | None = None) -> float:
    return _normalize_timeout(config.timeout_seconds if timeout is None else timeout)


def _new_client(config: NotifyConfig, *, timeout: float | None = None) -> ARQSClient:
    return ARQSClient(
        config.base_url,
        timeout=_effective_timeout(config, timeout),
        transport_policy=config.transport_policy,  # type: ignore[arg-type]
        allow_local_http_auth=config.allow_local_http_auth,
        user_agent="arqs_notify_lite/1.0",
    )


def _client_from_config(config: NotifyConfig, identity: NodeIdentity, *, timeout: float | None = None) -> ARQSClient:
    client = ARQSClient(
        config.base_url,
        api_key=identity.api_key,
        timeout=_effective_timeout(config, timeout),
        transport_policy=config.transport_policy,  # type: ignore[arg-type]
        allow_local_http_auth=config.allow_local_http_auth,
        user_agent="arqs_notify_lite/1.0",
    )
    client.adopt_identity(identity)
    return client


def _default_from_endpoint_id(config: NotifyConfig, identity: NodeIdentity) -> str:
    endpoint_id = config.default_from_endpoint_id or str(identity.default_endpoint_id)
    return _normalize_uuid_string(endpoint_id, "default_from_endpoint_id")


def _normalize_alias(alias: Any) -> str:
    value = str(alias or "").strip()
    if not value:
        raise ConfigError("alias is required")
    if value.lower() == "all":
        raise ConfigError("'all' is reserved and cannot be used as an alias")
    if any(char.isspace() for char in value):
        raise ConfigError("alias must not contain whitespace")
    return value


def _normalize_uuid_string(value: Any, field_name: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except Exception as exc:
        raise ConfigError(f"{field_name} must be a UUID") from exc


def _normalize_timeout(value: Any) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError("timeout must be a positive number of seconds") from exc
    if timeout <= 0:
        raise ConfigError("timeout must be a positive number of seconds")
    return timeout


def _normalize_link_mode(mode: Any) -> str:
    value = str(mode or "").strip()
    if value not in SUPPORTED_LINK_MODES:
        raise ConfigError(f"link mode must be one of: {', '.join(sorted(SUPPORTED_LINK_MODES))}")
    return value


def _normalize_send_mode(mode: Any) -> str:
    value = str(mode or "").strip()
    if value not in SUPPORTED_SEND_MODES:
        raise ConfigError(f"send mode must be one of: {', '.join(sorted(SUPPORTED_SEND_MODES))}")
    return value


def _mode_allows_default_endpoint_send(mode: str) -> bool:
    return mode in {"a_to_b", "bidirectional"}


def _require_ready_target(config: NotifyConfig, alias: str) -> TargetRecord:
    normalized_alias = _normalize_alias(alias)
    target = config.targets.get(normalized_alias)
    if target is None:
        if normalized_alias in config.pending_links:
            raise AliasNotReadyError(f"alias {normalized_alias!r} is pending link redemption")
        raise AliasNotFoundError(f"alias {normalized_alias!r} does not exist")
    if not target.can_send:
        raise AliasNotReadyError(f"alias {normalized_alias!r} cannot send with mode {target.mode!r}")
    _normalize_uuid_string(target.remote_endpoint_id, "remote_endpoint_id")
    return target


def _target_from_pending_link(pending: PendingLinkRecord, links: Iterable[Link]) -> TargetRecord | None:
    source = str(uuid.UUID(pending.source_endpoint_id))
    for link in links:
        if str(link.status).lower() not in {"active", "ready"}:
            continue
        endpoint_a = str(link.endpoint_a_id)
        endpoint_b = str(link.endpoint_b_id)
        mode = str(link.mode)
        if endpoint_a == source:
            remote = endpoint_b
            can_send = mode in {"a_to_b", "bidirectional"}
        elif endpoint_b == source:
            remote = endpoint_a
            can_send = mode in {"b_to_a", "bidirectional"}
        else:
            continue
        if not can_send:
            continue
        now = _utc_now()
        return TargetRecord(
            alias=pending.alias,
            remote_endpoint_id=remote,
            link_id=str(link.link_id),
            mode=mode,
            can_send=True,
            created_at=now,
            updated_at=now,
        )
    return None


def _setup_pending_from_result(setup: TargetSetupResult) -> SetupPending:
    if setup.link_code is None or setup.expires_at is None:
        raise AliasNotReadyError(f"alias {setup.alias!r} is not ready")
    return SetupPending(
        setup.alias,
        setup.link_code,
        setup.expires_at,
        setup.requested_mode,
        setup.config_path,
    )


def _setup_pending_from_record(record: PendingLinkRecord, config_path: str) -> SetupPending:
    return SetupPending(record.alias, record.code, record.expires_at, record.requested_mode, config_path)


def _resolve_targets(config: NotifyConfig, to: str | list[str]) -> list[TargetRecord]:
    aliases: list[str]
    if isinstance(to, str):
        if to == "all":
            aliases = sorted(config.targets)
        else:
            aliases = [_normalize_alias(to)]
    else:
        raw_aliases = [str(alias).strip() for alias in to]
        if "all" in raw_aliases:
            aliases = sorted(config.targets)
        else:
            aliases = [_normalize_alias(alias) for alias in raw_aliases]

    deduped: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        if alias in seen:
            continue
        seen.add(alias)
        deduped.append(alias)
    if not deduped:
        raise AliasNotFoundError("no target aliases are configured")
    return [_require_ready_target(config, alias) for alias in deduped]


@dataclass
class _Notification:
    title: str
    body: str
    packet_body: str
    level: str
    created_at: datetime
    notification_id: str
    batch_id: str
    source: str
    host: str
    tags: list[str]
    priority: str | None
    extra_data: dict[str, Any]


def _normalize_notification(
    *,
    message: str | None,
    title: str | None,
    body: str | None,
    level: str,
    source: str | None,
    host: str | None,
    tags: list[str] | None,
    priority: str | None,
    extra_data: dict[str, Any] | None,
) -> _Notification:
    normalized_level = str(level or "").strip().lower()
    if normalized_level not in SUPPORTED_LEVELS:
        raise ConfigError(f"level must be one of: {', '.join(sorted(SUPPORTED_LEVELS))}")

    message_text = None if message is None else str(message)
    body_text = None if body is None else str(body)
    if body_text in (None, ""):
        body_text = message_text
    if body_text in (None, ""):
        raise ConfigError("message or body is required")

    explicit_title = None if title in (None, "") else str(title).strip()
    normalized_title = explicit_title or _derive_title(body_text)
    if explicit_title:
        packet_body = body_text if normalized_title == body_text else f"{normalized_title}: {body_text}"
    else:
        packet_body = message_text if message_text not in (None, "") else body_text

    source_text = "arqs_notify" if source is None else str(source)
    host_text = socket.gethostname() if host is None else str(host)
    return _Notification(
        title=normalized_title,
        body=body_text,
        packet_body=packet_body,
        level=normalized_level,
        created_at=_utc_now(),
        notification_id=str(uuid.uuid4()),
        batch_id=str(uuid.uuid4()),
        source=source_text,
        host=host_text,
        tags=[str(tag) for tag in (tags or [])],
        priority=None if priority in (None, "") else str(priority),
        extra_data=dict(extra_data or {}),
    )


def _derive_title(body: str) -> str:
    first_line = next((line.strip() for line in str(body).splitlines() if line.strip()), "")
    if not first_line:
        return "ARQS notification"
    if len(first_line) <= 80:
        return first_line
    return first_line[:77].rstrip() + "..."


def _build_packets(
    config: NotifyConfig,
    identity: NodeIdentity,
    targets: list[TargetRecord],
    notification: _Notification,
    *,
    ttl_seconds: int | None,
) -> list[dict[str, Any]]:
    from_endpoint_id = _default_from_endpoint_id(config, identity)
    headers = build_v1_headers(TYPE_NOTIFICATION_V1, content_type="application/json")
    packets: list[dict[str, Any]] = []
    for target in targets:
        packet_id = str(uuid.uuid4())
        data = dict(notification.extra_data)
        data.update(
            {
                "notification_id": notification.notification_id,
                "batch_id": notification.batch_id,
                "title": notification.title,
                "body": notification.body,
                "level": notification.level,
                "created_at": _to_iso(notification.created_at),
                "source": notification.source,
                "host": notification.host,
                "tags": list(notification.tags),
                "priority": notification.priority,
            }
        )
        meta = build_client_meta(client="arqs_notify", extra_meta={"target_alias": target.alias})
        packets.append(
            {
                "target_alias": target.alias,
                "packet_id": packet_id,
                "from_endpoint_id": from_endpoint_id,
                "to_endpoint_id": target.remote_endpoint_id,
                "ttl_seconds": ttl_seconds,
                "headers": dict(headers),
                "body": notification.packet_body,
                "data": data,
                "meta": meta,
                "queue_id": str(uuid.uuid4()),
            }
        )
    return packets


def _send_once(client: ARQSClient, packets: list[dict[str, Any]]) -> SendSummary:
    accepted: list[RecipientSendResult] = []
    failed_retryable: list[RecipientSendResult] = []
    failed_permanent: list[RecipientSendResult] = []
    for packet in packets:
        result = _send_packet(client, packet)
        if result.ok:
            accepted.append(result)
        elif result.retryable:
            failed_retryable.append(result)
        else:
            failed_permanent.append(result)
    return SendSummary(
        ok=not failed_retryable and not failed_permanent,
        accepted=accepted,
        queued=[],
        failed_retryable=failed_retryable,
        failed_permanent=failed_permanent,
    )


def _send_retry_window(
    client: ARQSClient,
    packets: list[dict[str, Any]],
    *,
    retry_every: int,
    give_up_after: int,
) -> SendSummary:
    retry_delay = max(1, int(retry_every))
    deadline = time.monotonic() + max(0, int(give_up_after))
    remaining = {packet["target_alias"]: packet for packet in packets}
    accepted: list[RecipientSendResult] = []
    failed_permanent: list[RecipientSendResult] = []
    last_retryable: dict[str, RecipientSendResult] = {}

    while remaining:
        for alias, packet in list(remaining.items()):
            result = _send_packet(client, packet)
            if result.ok:
                accepted.append(result)
                last_retryable.pop(alias, None)
                remaining.pop(alias, None)
            elif result.retryable:
                last_retryable[alias] = result
            else:
                failed_permanent.append(result)
                last_retryable.pop(alias, None)
                remaining.pop(alias, None)

        if not remaining or time.monotonic() >= deadline:
            break
        time.sleep(min(retry_delay, max(0.0, deadline - time.monotonic())))

    failed_retryable = [last_retryable[alias] for alias in remaining if alias in last_retryable]
    return SendSummary(
        ok=not failed_retryable and not failed_permanent,
        accepted=accepted,
        queued=[],
        failed_retryable=failed_retryable,
        failed_permanent=failed_permanent,
    )


def _send_packet(client: ARQSClient, packet: dict[str, Any]) -> RecipientSendResult:
    alias = str(packet["target_alias"])
    packet_id = str(packet["packet_id"])
    try:
        result: PacketSendResult = client.send_packet(
            from_endpoint_id=packet["from_endpoint_id"],
            to_endpoint_id=packet["to_endpoint_id"],
            headers=packet["headers"],
            body=packet["body"],
            data=packet["data"],
            meta=packet["meta"],
            ttl_seconds=packet.get("ttl_seconds"),
            packet_id=packet_id,
        )
        return RecipientSendResult(
            alias=alias,
            ok=True,
            status=str(result.result),
            packet_id=str(result.packet_id),
            delivery_id=None if result.delivery_id is None else str(result.delivery_id),
        )
    except Exception as exc:
        retryable = _is_retryable_exception(exc)
        return RecipientSendResult(
            alias=alias,
            ok=False,
            status="retryable_failed" if retryable else "permanent_failed",
            packet_id=packet_id,
            retryable=retryable,
            error=str(exc),
        )


def _is_retryable_exception(exc: BaseException) -> bool:
    if isinstance(exc, ARQSConnectionError):
        return True
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, ARQSHTTPError):
        return exc.status_code in RETRYABLE_HTTP_STATUSES
    return False


def _queue_root(config: NotifyConfig) -> Path:
    if not config.queue_pool_dir:
        raise NotConfiguredError("queue_pool_dir is required for queue-pool mode")
    return _resolve_relative_to_config(config, config.queue_pool_dir)


def _ensure_queue_dirs(root: Path) -> tuple[Path, Path, Path]:
    queued_dir = root / "queued"
    sent_dir = root / "sent"
    failed_dir = root / "failed"
    queued_dir.mkdir(parents=True, exist_ok=True)
    sent_dir.mkdir(parents=True, exist_ok=True)
    failed_dir.mkdir(parents=True, exist_ok=True)
    return queued_dir, sent_dir, failed_dir


def _queue_packet(config: NotifyConfig, packet: dict[str, Any], *, last_error: str | None) -> RecipientSendResult:
    root = _queue_root(config)
    queued_dir, _, _ = _ensure_queue_dirs(root)
    item = _queue_item_from_packet(packet, last_error=last_error)
    filename = _queue_filename(item)
    _atomic_write_json(queued_dir / filename, item)
    return RecipientSendResult(
        alias=str(packet["target_alias"]),
        ok=True,
        status="queued",
        packet_id=str(packet["packet_id"]),
        queued=True,
        retryable=True,
        error=last_error,
    )


def _queue_item_from_packet(packet: dict[str, Any], *, last_error: str | None) -> dict[str, Any]:
    return {
        "queue_id": str(packet.get("queue_id") or uuid.uuid4()),
        "batch_id": packet["data"].get("batch_id"),
        "notification_id": packet["data"].get("notification_id"),
        "target_alias": packet["target_alias"],
        "packet_id": packet["packet_id"],
        "from_endpoint_id": packet["from_endpoint_id"],
        "to_endpoint_id": packet["to_endpoint_id"],
        "ttl_seconds": packet.get("ttl_seconds"),
        "headers": packet["headers"],
        "body": packet["body"],
        "data": packet["data"],
        "meta": packet["meta"],
        "attempts": 0,
        "last_attempt_at": None,
        "last_error": last_error,
        "queued_at": _to_iso(_utc_now()),
    }


def _queue_filename(item: dict[str, Any]) -> str:
    queued_at = _parse_datetime(item.get("queued_at"))
    stamp = queued_at.strftime("%Y%m%dT%H%M%SZ")
    alias = _safe_filename_part(str(item.get("target_alias") or "target"))
    packet_id = _safe_filename_part(str(item.get("packet_id") or uuid.uuid4()))
    return f"{stamp}_{alias}_{packet_id}.json"


def _packet_from_queue_item(item: dict[str, Any]) -> dict[str, Any]:
    alias = str(item["target_alias"])
    return {
        "target_alias": alias,
        "packet_id": _normalize_uuid_string(item["packet_id"], "packet_id"),
        "from_endpoint_id": _normalize_uuid_string(item["from_endpoint_id"], "from_endpoint_id"),
        "to_endpoint_id": _normalize_uuid_string(item["to_endpoint_id"], "to_endpoint_id"),
        "ttl_seconds": item.get("ttl_seconds"),
        "headers": dict(item.get("headers") or {}),
        "body": item.get("body"),
        "data": dict(item.get("data") or {}),
        "meta": dict(item.get("meta") or {}),
    }


def _move_queue_file(path: Path, destination_dir: Path) -> None:
    destination = destination_dir / path.name
    if destination.exists():
        destination = destination_dir / f"{path.stem}_{uuid.uuid4().hex}{path.suffix}"
    shutil.move(str(path), str(destination))


def _queue_alias_from_path(path: Path) -> str:
    parts = path.stem.split("_", 2)
    if len(parts) >= 2:
        return parts[1]
    return "unknown"


def _safe_filename_part(value: str) -> str:
    safe = []
    for char in value:
        if char.isalnum() or char in {"-", "."}:
            safe.append(char)
        else:
            safe.append("_")
    return "".join(safe).strip("._") or "value"


def _atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if value in (None, ""):
        return _utc_now()
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(f"invalid datetime value: {value!r}") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = _parse_datetime(value)
    return normalized.isoformat(timespec="seconds").replace("+00:00", "Z")


def _display_id(value: str | None, verbose: bool) -> str:
    if value is None:
        return "not configured"
    return value if verbose else f"...{value[-8:]}"


def _render_show(*, config_path: str, verbose: bool) -> str:
    config = load_config(config_path)
    identity_loaded = _identity_file(config).exists()
    lines = [
        "ARQS Notify Lite",
        f"Config: {config_path}",
        f"Identity: {'loaded' if identity_loaded else 'missing'}",
        f"Default endpoint: {_display_id(config.default_from_endpoint_id, verbose)}",
        "",
        "Targets:",
    ]
    if config.targets:
        for alias, target in sorted(config.targets.items()):
            mode_label = "send-only" if target.mode == REQUESTED_LINK_MODE else target.mode
            line = f"- {alias}: {'ready' if target.can_send else 'not sendable'}, {mode_label}"
            if verbose:
                line += (
                    f", remote={target.remote_endpoint_id}, "
                    f"link={target.link_id or 'none'}, updated={_to_iso(target.updated_at)}"
                )
            lines.append(line)
    else:
        lines.append("- none")

    lines.extend(["", "Pending links:"])
    if config.pending_links:
        now = _utc_now()
        for alias, pending in sorted(config.pending_links.items()):
            seconds = int((pending.expires_at - now).total_seconds())
            if seconds >= 0:
                expires = f"expires in {seconds // 60} minutes"
            else:
                expires = f"expired {-seconds // 60} minutes ago"
            line = f"- {alias}: {expires}"
            if verbose:
                line += f", code={pending.code}, source={pending.source_endpoint_id}"
            lines.append(line)
    else:
        lines.append("- none")

    lines.extend(["", f"Queue pool: {config.queue_pool_dir or 'not configured'}"])
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ARQSNotifyError",
    "AliasNotFoundError",
    "AliasNotReadyError",
    "ConfigError",
    "FlushSummary",
    "NotConfiguredError",
    "NotifyClient",
    "NotifyConfig",
    "NotifyTarget",
    "RecipientSendResult",
    "RemoveAliasError",
    "SendSummary",
    "SenderRegistrationResult",
    "SetupPending",
    "TargetSetupResult",
    "add_alias",
    "create_config_template",
    "ensure_target",
    "flush_queue_pool",
    "init_target",
    "load_config",
    "load_notifier",
    "load_target",
    "main",
    "register_sender",
    "remove_alias",
    "remove_alias_local_only",
    "rename_alias",
    "replace_identity",
    "save_config",
    "send_notification",
    "sync_alias",
    "sync_pending_aliases",
]
