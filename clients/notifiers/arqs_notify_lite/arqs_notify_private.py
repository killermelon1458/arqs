from __future__ import annotations

import argparse
import ipaddress
import json
import os
import socket
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from arqs_api import ARQSClient, ARQSError
from arqs_notify import (
    ARQSNotifyError,
    SetupPending,
    create_config_template,
    ensure_target,
    flush_queue_pool,
    load_config,
    save_config,
    send_notification,
)


DEFAULT_TIMEOUT = 5.0
DEFAULT_PORT = 8080
URLS_ENV_VAR = "ARQS_NOTIFY_PRIVATE_URLS"
# Fallback when neither --url, the environment variable nor a saved resolution
# names a server. Deployment-specific addresses belong in ARQS_NOTIFY_PRIVATE_URLS
# (comma- or space-separated, tried in order), not in this file.
DEFAULT_URLS = ("http://127.0.0.1:8080",)
# Public address used only to select the outbound interface (UDP connect, no packet sent).
ROUTE_PROBE_HOST = "8.8.8.8"

STATE_DIR = Path.home() / ".arqs" / "private_notify"
CONFIG_PATH = STATE_DIR / "notify_config.json"
IDENTITY_PATH = STATE_DIR / "identity.json"
RESOLVED_URL_PATH = STATE_DIR / "resolved_url.json"
QUEUE_POOL_DIR = STATE_DIR / "queue_pool"

NODE_NAME = f"private-notify-{socket.gethostname()}"
ALIAS = "default"


class PrivateNotifyError(Exception):
    pass


def send_one(message: str, *, timeout: float = DEFAULT_TIMEOUT, url: str | None = None) -> bool:
    if not setup(timeout=timeout, url=url):
        return False
    body = _format_message(message, base_url=_read_saved_url())
    summary = send_notification(
        str(CONFIG_PATH),
        to=ALIAS,
        message=body,
        mode="once",
        source="",
        host="",
        timeout=timeout,
    )
    if not summary.ok:
        print(summary.short_message)
    return summary.ok


def send_queue(message: str, *, timeout: float = DEFAULT_TIMEOUT, url: str | None = None) -> bool:
    if not setup(timeout=timeout, url=url):
        return False
    body = _format_message(message, base_url=_read_saved_url())
    summary = send_notification(
        str(CONFIG_PATH),
        to=ALIAS,
        message=body,
        mode="queue-pool",
        source="",
        host="",
        timeout=timeout,
    )
    if not summary.ok:
        print(summary.short_message)
    return summary.ok


def setup(*, timeout: float = DEFAULT_TIMEOUT, url: str | None = None) -> bool:
    timeout = _normalize_timeout(timeout)
    base_url = _resolve_base_url(url=url, timeout=timeout)
    _ensure_config(base_url=base_url, timeout=timeout)

    try:
        ensure_target(
            ALIAS,
            config_path=str(CONFIG_PATH),
            base_url=base_url,
            node_name=NODE_NAME,
            timeout=timeout,
        )
    except SetupPending as pending:
        _print_setup_pending(pending)
        return False
    return True


def flush_queue(*, timeout: float = DEFAULT_TIMEOUT, url: str | None = None) -> bool:
    timeout = _normalize_timeout(timeout)
    base_url = _resolve_base_url(url=url, timeout=timeout)
    _ensure_config(base_url=base_url, timeout=timeout)
    summary = flush_queue_pool(config_path=str(CONFIG_PATH), timeout=timeout)
    if not summary.ok:
        print(
            f"{len(summary.sent)} sent, "
            f"{len(summary.kept_retryable)} kept retryable, "
            f"{len(summary.failed_permanent)} permanent failed"
        )
    return summary.ok


def print_status() -> None:
    print("ARQS private notify")
    print(f"State dir: {STATE_DIR}")
    print(f"Config: {'present' if CONFIG_PATH.exists() else 'missing'}")
    print(f"Identity: {'present' if IDENTITY_PATH.exists() else 'missing'}")
    print(f"Queue pool: {QUEUE_POOL_DIR}")
    saved_url = _read_saved_url()
    print(f"Resolved URL: {saved_url or 'missing'}")
    if CONFIG_PATH.exists():
        config = load_config(str(CONFIG_PATH))
        target = config.targets.get(ALIAS)
        pending = config.pending_links.get(ALIAS)
        if target is not None and target.can_send:
            print("Link: ready")
        elif pending is not None:
            print(f"Link: pending ({pending.code})")
        else:
            print("Link: missing")


def _ensure_config(*, base_url: str, timeout: float) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        create_config_template(
            str(CONFIG_PATH),
            base_url=base_url,
            node_name=NODE_NAME,
            identity_path=str(IDENTITY_PATH),
            queue_pool_dir=str(QUEUE_POOL_DIR),
            timeout_seconds=timeout,
        )
        return

    config = load_config(str(CONFIG_PATH))
    changed = False
    if config.base_url != base_url:
        config.base_url = base_url
        changed = True
    if config.node_name != NODE_NAME:
        config.node_name = NODE_NAME
        changed = True
    if config.identity_path != str(IDENTITY_PATH):
        config.identity_path = str(IDENTITY_PATH)
        changed = True
    if config.queue_pool_dir != str(QUEUE_POOL_DIR):
        config.queue_pool_dir = str(QUEUE_POOL_DIR)
        changed = True
    if config.timeout_seconds != timeout:
        config.timeout_seconds = timeout
        changed = True
    if changed:
        save_config(config, str(CONFIG_PATH))


def _resolve_base_url(*, url: str | None, timeout: float) -> str:
    if url:
        resolved = _normalize_url(url)
        _save_resolved_url(resolved)
        return resolved

    saved = _read_saved_url()
    if saved:
        return saved

    candidates = _candidate_urls()
    for candidate in candidates:
        normalized = _normalize_url(candidate)
        if _server_responds(normalized, timeout=timeout):
            _save_resolved_url(normalized)
            return normalized

    choices = ", ".join(candidates)
    raise PrivateNotifyError(
        f"could not reach an ARQS server at: {choices}; "
        f"pass --url or set {URLS_ENV_VAR}"
    )


def _candidate_urls() -> tuple[str, ...]:
    raw = os.environ.get(URLS_ENV_VAR, "")
    configured = tuple(item for item in raw.replace(",", " ").split() if item)
    return configured or DEFAULT_URLS


def _server_responds(base_url: str, *, timeout: float) -> bool:
    client = ARQSClient(
        base_url,
        timeout=timeout,
        transport_policy="prefer_https",
        allow_local_http_auth=True,
        user_agent="arqs_notify_private/1.0",
    )
    try:
        client.health()
    except Exception:
        return False
    return True


def _read_saved_url() -> str | None:
    try:
        raw = json.loads(RESOLVED_URL_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    base_url = raw.get("base_url") if isinstance(raw, dict) else None
    if not base_url:
        return None
    return _normalize_url(str(base_url))


def _save_resolved_url(base_url: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    RESOLVED_URL_PATH.write_text(
        json.dumps(
            {
                "base_url": _normalize_url(base_url),
                "resolved_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _normalize_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        raise PrivateNotifyError("url is required")
    if "://" not in raw:
        raw = f"http://{raw}"
    parts = urlsplit(raw)
    if not parts.scheme or not parts.hostname:
        raise PrivateNotifyError(f"invalid ARQS URL: {value!r}")
    netloc = parts.netloc
    if parts.port is None and ":" not in parts.hostname:
        netloc = f"{parts.hostname}:{DEFAULT_PORT}"
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), netloc, path, "", ""))


def _normalize_timeout(value: float) -> float:
    timeout = float(value)
    if timeout <= 0:
        raise PrivateNotifyError("timeout must be positive")
    return timeout


def _format_message(message: str, *, base_url: str | None = None) -> str:
    return "\n".join(
        [
            str(message),
            f"host: {socket.gethostname()}",
            f"ipv4: {_best_ipv4_address(base_url)}",
        ]
    )


def _best_ipv4_address(base_url: str | None = None) -> str:
    candidates: list[str] = []
    probes: list[tuple[str, int]] = []
    if base_url:
        parts = urlsplit(base_url)
        if parts.hostname:
            probes.append((parts.hostname, parts.port or DEFAULT_PORT))
    probes.append((ROUTE_PROBE_HOST, 80))
    for host, port in probes:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((host, port))
                candidates.append(sock.getsockname()[0])
        except OSError:
            pass
    try:
        candidates.append(socket.gethostbyname(socket.gethostname()))
    except OSError:
        pass
    candidates.append("127.0.0.1")

    for candidate in candidates:
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if address.version == 4 and not address.is_loopback and not address.is_unspecified:
            return str(address)
    return "127.0.0.1"


def _print_setup_pending(pending: SetupPending) -> None:
    print("ARQS notify is not linked yet.")
    print("Redeem this link code on the receiver:")
    print(pending.link_code)
    print(f"Expires at: {pending.expires_at.isoformat()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Private one-line ARQS notify wrapper")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--url", help=f"explicit ARQS URL, for example http://arqs-server.lan:8080 (default: saved URL, then ${URLS_ENV_VAR}, then loopback)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("setup", help="resolve server and print link code if setup is pending")
    subparsers.add_parser("status", help="show local wrapper state")
    subparsers.add_parser("flush", help="flush queued notifications")

    send_parser = subparsers.add_parser("send", help="send one notification")
    send_parser.add_argument("message")

    queue_parser = subparsers.add_parser("queue", help="send one notification with queue-pool fallback")
    queue_parser.add_argument("message")

    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return 0 if setup(timeout=args.timeout, url=args.url) else 6
        if args.command == "status":
            print_status()
            return 0
        if args.command == "flush":
            return 0 if flush_queue(timeout=args.timeout, url=args.url) else 1
        if args.command == "send":
            return 0 if send_one(args.message, timeout=args.timeout, url=args.url) else 1
        if args.command == "queue":
            return 0 if send_queue(args.message, timeout=args.timeout, url=args.url) else 1
    except (ARQSNotifyError, ARQSError, PrivateNotifyError) as exc:
        print(exc)
        return 3
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
