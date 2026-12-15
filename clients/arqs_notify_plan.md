# ARQS Notify Lite Implementation Plan

## Purpose

`arqs_notify.py` is a lightweight send-only notification helper for ARQS.

It is designed for scripts and small systems that need to send ARQS notifications with minimal overhead, including read-only Raspberry Pi deployments where normal day-to-day operation must not write to disk.

The tool is both:

1. an importable Python library, and
2. a small CLI wrapper around the same library functions.

Library functionality is first-class. The CLI exists for setup, testing, and manual maintenance.

---

## Package Layout

Create a small bundle:

```text
arqs_notify_lite/
  arqs_notify.py
  arqs_api.py
  arqs_conventions.py
  notify_config.example.json
```

### File Roles

#### `arqs_notify.py`

The new lightweight notifier library and CLI wrapper.

Responsibilities:

* load notifier config
* create template config
* register ARQS sender identity
* request send-only link codes
* sync pending aliases after the remote side redeems link codes
* manage local target aliases
* send `notification.v1` packets
* support multiple aliases for the same notification content
* support no-write send modes
* support optional queue-pool mode
* expose simple object-style API
* expose lower-level primitive functions
* expose CLI actions that call the same library functions

#### `arqs_api.py`

Existing low-level ARQS HTTP API client.

Used for:

* registration
* identity load/save
* link-code request
* link listing/revocation
* packet sending
* ARQS HTTP/connection/transport errors

Do not modify `arqs_api.py` for notifier-specific behavior.

#### `arqs_conventions.py`

Existing ARQS packet convention helper.

Used for:

* `notification.v1` header construction
* client metadata construction
* constants when available

Do not duplicate convention logic inside `arqs_notify.py` unless there is no alternative.

---

## Design Goals

The notifier must support:

* import-first usage
* simple `phone.send("message")` usage
* setup through importable functions
* setup through CLI for convenience
* one sender node identity
* one sender endpoint: the default endpoint returned during registration
* multiple local target aliases
* same notification content sent to multiple aliases
* send-only ARQS links using `requested_mode="a_to_b"`
* no inbox polling
* no receipt handling
* no command handling
* no AppKit dependency
* no implicit writes during normal send unless queue-pool mode is selected
* optional queue-pool writes for systems with a writable mount
* clear removal behavior that revokes server-side links by default

---

## Non-Goals

Do not implement these in v1:

* receiver/inbox handling
* read receipts
* command packets
* command responses
* Discord integration
* GUI behavior
* AppKit runtime dependency
* endpoint-per-alias creation
* bidirectional link defaulting
* automatic background daemon
* encryption
* file/blob transfer
* persistent logs during no-write modes

---

## Core ARQS Model Used by This Tool

The tool uses these ARQS primitives:

```text
node identity
endpoint
link code
link
packet
```

The notifier uses exactly one local endpoint:

```text
identity.default_endpoint_id
```

The notifier stores local aliases for remote ARQS endpoint/link pairs.

A target alias is not an ARQS object. It is a local display name for:

```text
remote_endpoint_id
link_id
link mode
send capability
```

---

## Terminology

Use these terms consistently.

### Sender

The local ARQS node identity used by this notifier.

### Default endpoint

The single local endpoint used for all outgoing notifications.

This is the `default_endpoint_id` returned by ARQS registration.

### Alias

A local user-friendly name for a configured send target.

Examples:

```text
phone
discord
admin-laptop
```

Aliases are local titles only. Renaming an alias does not change the ARQS link or remote endpoint.

### Target

A ready local alias that can be used for sending.

A target contains:

```text
alias
remote_endpoint_id
link_id
mode
can_send
```

### Pending link

A locally remembered link code waiting for the remote side to redeem it.

### Link

The real ARQS server-side relationship between two endpoints.

---

## Write Policy

This is a hard requirement.

### Explicit Write Actions

These functions/actions may write:

```text
create_config_template()
register_sender()
replace_identity()
init_target()
request_link()
sync_alias()
sync_pending_aliases()
rename_alias()
remove_alias()
remove_alias_local_only()
flush_queue_pool()
send_notification(..., mode="queue-pool")
```

### No-Write Actions

These functions/actions must not write:

```text
load_target()
load_notifier()
NotifyTarget.send(..., mode="once")
NotifyTarget.send(..., mode="retry-window")
NotifyClient.send(..., mode="once")
NotifyClient.send(..., mode="retry-window")
send_notification(..., mode="once")
send_notification(..., mode="retry-window")
```

### Send Mode Write Contract

```text
mode="once"
  no writes

mode="retry-window"
  no writes

mode="queue-pool"
  may write only inside the configured queue-pool directory
```

### No Implicit Provisioning During Normal Send

Normal send operations must not:

* create config
* register identity
* create endpoints
* request link codes
* sync links
* rename aliases
* update config timestamps
* write logs
* create queue files unless `mode="queue-pool"`

---

## Config File

Default config path:

```text
notify_config.json
```

Example config:

```json
{
  "base_url": "https://arqs.example.com",
  "node_name": "pi-notifier",
  "identity_path": "./identity.json",
  "transport_policy": "prefer_https",
  "allow_local_http_auth": true,
  "default_from_endpoint_id": "sender-default-endpoint-uuid",
  "queue_pool_dir": "/mnt/usb/arqs_notify_pool",
  "targets": {
    "phone": {
      "alias": "phone",
      "remote_endpoint_id": "remote-endpoint-uuid",
      "link_id": "link-uuid",
      "mode": "a_to_b",
      "can_send": true,
      "created_at": "2026-04-26T22:00:00Z",
      "updated_at": "2026-04-26T22:00:00Z"
    }
  },
  "pending_links": {
    "discord": {
      "alias": "discord",
      "code": "ABC123",
      "source_endpoint_id": "sender-default-endpoint-uuid",
      "requested_mode": "a_to_b",
      "created_at": "2026-04-26T22:00:00Z",
      "expires_at": "2026-04-26T22:15:00Z"
    }
  }
}
```

### Required Fields for Ready Sending

For day-to-day sending, config must include:

```text
base_url
identity_path
default_from_endpoint_id
targets.<alias>.remote_endpoint_id
targets.<alias>.can_send = true
```

The identity file must also exist.

---

## Identity File

The identity file is managed using `arqs_api.py`'s `NodeIdentity` format.

It contains:

```text
node_id
api_key
default_endpoint_id
```

`default_endpoint_id` is the only local endpoint used by this notifier.

---

## Link Mode

The notifier creates send-only links.

When requesting a link code, always use:

```text
requested_mode = "a_to_b"
```

Reason:

```text
The notifier's default endpoint is endpoint A.
The remote endpoint that redeems the code is endpoint B.
a_to_b allows this notifier to send to the receiver.
The receiver cannot send back over this link.
```

---

## Simple Library API

The simple API is the preferred user-facing interface.

### Load Ready Target

```python
from arqs_notify import load_target

phone = load_target("phone", config_path="notify_config.json")
phone.send("Computer restarted successfully")
```

`load_target()` must never write.

It fails if:

* config is missing
* identity is missing
* alias is missing
* alias is pending but not ready
* alias cannot send

### Load Notifier

```python
from arqs_notify import load_notifier

notify = load_notifier(config_path="notify_config.json")
notify.send_all("Backup completed successfully", title="Backup complete", level="success")
```

`load_notifier()` must never write.

### Ensure Target

```python
from arqs_notify import ensure_target, SetupPending

try:
    phone = ensure_target(
        "phone",
        config_path="notify_config.json",
        base_url="https://arqs.example.com",
        node_name="pi-notifier",
    )
except SetupPending as pending:
    print("Redeem this ARQS link code on the receiver:")
    print(pending.link_code)
    raise SystemExit(1)

phone.send("Computer restarted successfully")
```

`ensure_target()` may write only when setup is incomplete.

If the alias is already ready, it should return a `NotifyTarget` with no writes.

If setup is incomplete, it should perform the minimum explicit setup work and raise `SetupPending` with link-code information.

---

## Setup-Or-Send Flow

The setup-or-send pattern allows a single script to be run repeatedly without editing code between setup and normal operation.

### First Run

If config or identity is missing:

1. create config if needed
2. register sender identity if needed
3. request send-only link code for the alias
4. save pending link
5. raise `SetupPending`
6. user redeems code elsewhere

### Second Run After Remote Redeem

If pending alias exists:

1. list active ARQS links
2. match pending alias to active link
3. save ready target alias
4. return `NotifyTarget`
5. send notification

### Later Runs

If alias is ready:

1. load config
2. load identity
3. return `NotifyTarget`
4. send notification
5. perform no writes when mode is `once` or `retry-window`

---

## Public Library Functions

Implement these functions in `arqs_notify.py`.

### Config Functions

```python
def create_config_template(
    config_path: str = "notify_config.json",
    *,
    base_url: str | None = None,
    node_name: str = "arqs-notifier",
    identity_path: str = "./identity.json",
    queue_pool_dir: str | None = None,
    force: bool = False,
) -> None:
    ...
```

Creates a template config file.

Writes config.

Fails if config exists and `force=False`.

```python
def load_config(config_path: str = "notify_config.json") -> NotifyConfig:
    ...
```

Reads config.

Does not write.

```python
def save_config(config: NotifyConfig, config_path: str = "notify_config.json") -> None:
    ...
```

Writes config.

Used only by explicit setup/maintenance functions.

---

### Identity Functions

```python
def register_sender(
    config_path: str = "notify_config.json",
    *,
    base_url: str | None = None,
    node_name: str | None = None,
) -> SenderRegistrationResult:
    ...
```

Registers a new sender only if no identity already exists.

Writes identity file and config `default_from_endpoint_id`.

If identity exists, fail and tell caller to use `replace_identity()`.

```python
def replace_identity(
    config_path: str = "notify_config.json",
    *,
    clear_targets: bool = True,
) -> SenderRegistrationResult:
    ...
```

Destructive.

Behavior:

1. load existing identity if present
2. attempt server-side identity deletion if possible
3. remove/overwrite local identity
4. register new sender identity
5. write new identity
6. update `default_from_endpoint_id`
7. clear targets and pending links by default

---

### Setup Functions

```python
def init_target(
    alias: str,
    *,
    config_path: str = "notify_config.json",
    base_url: str | None = None,
    node_name: str = "arqs-notifier",
    force_new_link: bool = False,
) -> TargetSetupResult:
    ...
```

Explicitly initializes a target alias.

Behavior:

* creates config if missing
* registers sender if identity missing
* requests send-only link code for alias
* stores pending link metadata
* returns `TargetSetupResult`

If alias is already ready and `force_new_link=False`, return a result indicating it is already ready.

If `force_new_link=True`, request a new pending link for that alias.

```python
def ensure_target(
    alias: str,
    *,
    config_path: str = "notify_config.json",
    base_url: str | None = None,
    node_name: str = "arqs-notifier",
    allow_setup: bool = True,
) -> NotifyTarget:
    ...
```

Setup-or-load function.

Behavior:

* if alias is ready, return `NotifyTarget`
* if pending alias exists, try to sync it
* if sync succeeds, return `NotifyTarget`
* if not redeemed yet, raise `SetupPending`
* if alias/config/identity is missing and `allow_setup=True`, initialize and raise `SetupPending`
* if setup is needed but `allow_setup=False`, raise `NotConfiguredError`

```python
def sync_alias(
    alias: str,
    *,
    config_path: str = "notify_config.json",
) -> NotifyTarget:
    ...
```

Synchronizes one pending alias after remote redemption.

Writes config if a pending link becomes a ready target.

```python
def sync_pending_aliases(
    *,
    config_path: str = "notify_config.json",
) -> list[NotifyTarget]:
    ...
```

Attempts to sync all pending aliases.

Writes config for aliases that become ready.

---

### Alias Management Functions

```python
def rename_alias(
    old_alias: str,
    new_alias: str,
    *,
    config_path: str = "notify_config.json",
) -> None:
    ...
```

Renames local alias only.

Does not change ARQS server state.

```python
def remove_alias(
    alias: str,
    *,
    config_path: str = "notify_config.json",
) -> None:
    ...
```

Normal removal.

Behavior:

1. load config
2. find target alias
3. if target has `link_id`, call `revoke_link(link_id)`
4. if server revoke succeeds, remove local alias
5. save config

If server revoke fails, keep local alias and raise an error.

This function should not silently leave stale server links.

```python
def remove_alias_local_only(
    alias: str,
    *,
    config_path: str = "notify_config.json",
) -> None:
    ...
```

Recovery-only function.

Removes local alias without revoking the ARQS server link.

Use only when server-side cleanup is impossible or already done.

```python
def add_alias(
    alias: str,
    *,
    config_path: str = "notify_config.json",
    remote_endpoint_id: str,
    link_id: str | None = None,
    mode: str = "a_to_b",
) -> NotifyTarget:
    ...
```

Manual escape hatch for advanced users.

Creates a local target alias for an already-known remote endpoint/link pair.

Does not create or modify ARQS server state.

---

### Send Functions

```python
def load_target(
    alias: str,
    *,
    config_path: str = "notify_config.json",
) -> NotifyTarget:
    ...
```

Loads a ready target alias.

No writes.

```python
def load_notifier(
    *,
    config_path: str = "notify_config.json",
) -> NotifyClient:
    ...
```

Loads a notifier client for multiple aliases.

No writes.

```python
def send_notification(
    config_path: str = "notify_config.json",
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
) -> SendSummary:
    ...
```

Sends notification to one or more aliases.

No writes in `once` or `retry-window` mode.

May write to queue-pool only in `queue-pool` mode.

---

### Queue Functions

```python
def flush_queue_pool(
    *,
    config_path: str = "notify_config.json",
) -> FlushSummary:
    ...
```

Flushes queued notification packets.

May write only inside queue-pool directory.

---

## Public Classes

### `NotifyTarget`

Represents one ready local alias.

```python
class NotifyTarget:
    alias: str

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
    ) -> SendSummary:
        ...
```

Default usage:

```python
phone.send("Computer restarted successfully")
```

`NotifyTarget.__repr__()` should hide UUIDs by default.

Example:

```text
NotifyTarget(alias='phone', ready=True)
```

---

### `NotifyClient`

Represents a loaded notifier config with multiple targets.

```python
class NotifyClient:
    def target(self, alias: str) -> NotifyTarget:
        ...

    def send(
        self,
        to: str | list[str],
        message: str | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        level: str = "info",
        mode: str = "once",
        **kwargs,
    ) -> SendSummary:
        ...

    def send_all(
        self,
        message: str | None = None,
        *,
        title: str | None = None,
        body: str | None = None,
        level: str = "info",
        mode: str = "once",
        **kwargs,
    ) -> SendSummary:
        ...
```

---

### `TargetSetupResult`

Returned by `init_target()`.

```python
@dataclass
class TargetSetupResult:
    alias: str
    ready: bool
    link_code: str | None
    expires_at: datetime | None
    requested_mode: str
    config_path: str

    def sync(self) -> NotifyTarget:
        ...

    def wait_for_redeem(self, timeout_seconds: int = 900, poll_every: int = 5) -> NotifyTarget:
        ...
```

---

### `SetupPending`

Exception raised by `ensure_target()` when setup has started or is pending but the target is not ready yet.

```python
class SetupPending(Exception):
    alias: str
    link_code: str
    expires_at: datetime
    requested_mode: str
    config_path: str

    def sync(self) -> NotifyTarget:
        ...
```

---

### `RecipientSendResult`

Per-target send result.

```python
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
```

Status examples:

```text
accepted
duplicate
queued
retryable_failed
permanent_failed
skipped
```

---

### `SendSummary`

Overall result for a send call.

```python
@dataclass
class SendSummary:
    ok: bool
    accepted: list[RecipientSendResult]
    queued: list[RecipientSendResult]
    failed_retryable: list[RecipientSendResult]
    failed_permanent: list[RecipientSendResult]

    @property
    def partial_failure(self) -> bool:
        ...

    @property
    def short_message(self) -> str:
        ...
```

---

### `FlushSummary`

Result for queue flush.

```python
@dataclass
class FlushSummary:
    ok: bool
    sent: list[RecipientSendResult]
    kept_retryable: list[RecipientSendResult]
    failed_permanent: list[RecipientSendResult]
```

---

## Exceptions

Define clear custom exceptions.

```python
class ARQSNotifyError(Exception): ...
class ConfigError(ARQSNotifyError): ...
class NotConfiguredError(ARQSNotifyError): ...
class AliasNotFoundError(ARQSNotifyError): ...
class AliasNotReadyError(ARQSNotifyError): ...
class SetupPending(ARQSNotifyError): ...
class RemoveAliasError(ARQSNotifyError): ...
```

Use exceptions for config/setup/programmer problems.

Per-target send failures should usually be returned in `SendSummary`, not raised, unless the entire call cannot be attempted.

---

## Notification Packet Shape

Use `notification.v1`.

### Headers

Use `build_v1_headers()` from `arqs_conventions.py`.

Expected headers:

```json
{
  "arqs_envelope": "v1",
  "arqs_type": "notification.v1",
  "content_type": "application/json",
  "content_transfer_encoding": "utf-8",
  "content_encoding": "identity",
  "encryption": "none"
}
```

### Body

Use short human-readable text.

If caller provides only `message`:

```text
body = message
```

If caller provides `title` and `body`:

```text
body = "<title>: <body>"
```

### Data

```json
{
  "notification_id": "uuid",
  "batch_id": "uuid",
  "title": "Backup failed",
  "body": "Daily backup failed",
  "level": "error",
  "created_at": "2026-04-26T22:00:00Z",
  "source": "backup-monitor",
  "host": "obtuse",
  "tags": ["backup", "storage"],
  "priority": "normal"
}
```

### Meta

```json
{
  "client": "arqs_notify",
  "target_alias": "phone"
}
```

---

## Message/Title Rules

The simple method should support:

```python
phone.send("Computer restarted successfully")
```

Internally:

```text
title = first line of message trimmed to a reasonable length
body = full message
level = info
```

Also support explicit form:

```python
phone.send(
    title="Backup failed",
    body="Daily backup failed on obtuse",
    level="error",
)
```

Validation:

* caller must provide either `message` or `body`
* if `title` is missing, derive it
* `level` must be one of the supported levels

Supported levels:

```text
debug
info
success
warning
error
critical
```

---

## Multi-Alias Send Rule

For one logical notification sent to multiple aliases:

```text
notification_id: same for all target aliases
batch_id: same for all target aliases in this send call
packet_id: unique per target alias
```

Reason:

* `notification_id` identifies the logical event
* `batch_id` identifies this fanout send call
* `packet_id` identifies one ARQS packet to one destination

---

## Send Modes

### `once`

```python
phone.send("hello", mode="once")
```

Behavior:

* no writes
* try each target once
* return `SendSummary`
* no retry
* no queue

### `retry-window`

```python
phone.send(
    "hello",
    mode="retry-window",
    retry_every=30,
    give_up_after=300,
)
```

Behavior:

* no writes
* generate stable packet ID per target for this process run
* try immediately
* retry only retryable failures
* do not retry targets that already succeeded
* stop when all targets succeed or give-up deadline expires
* return `SendSummary`

### `queue-pool`

```python
phone.send("hello", mode="queue-pool")
```

Behavior:

* may write only to queue-pool directory
* flush existing queued items first
* try current notification
* if a target fails with retryable error, write one queued item for that target
* do not queue permanent failures
* return `SendSummary`

Queue-pool mode uses write-after-failure in v1.

---

## Queue-Pool Design

Queue pool path comes from config or send argument.

Structure:

```text
queue_pool_dir/
  queued/
  sent/
  failed/
```

Use one JSON file per queued target packet.

Example filename:

```text
queued/20260426T220000Z_phone_<packet_id>.json
```

Example queued file:

```json
{
  "queue_id": "uuid",
  "batch_id": "uuid",
  "notification_id": "uuid",
  "target_alias": "phone",
  "packet_id": "uuid",
  "from_endpoint_id": "uuid",
  "to_endpoint_id": "uuid",
  "ttl_seconds": 3600,
  "headers": {
    "arqs_envelope": "v1",
    "arqs_type": "notification.v1",
    "content_type": "application/json",
    "content_transfer_encoding": "utf-8",
    "content_encoding": "identity",
    "encryption": "none"
  },
  "body": "Backup failed: Daily backup failed",
  "data": {
    "notification_id": "uuid",
    "batch_id": "uuid",
    "title": "Backup failed",
    "body": "Daily backup failed",
    "level": "error",
    "created_at": "2026-04-26T22:00:00Z"
  },
  "meta": {
    "client": "arqs_notify",
    "target_alias": "phone"
  },
  "attempts": 0,
  "last_attempt_at": null,
  "last_error": null
}
```

### Atomic Queue Writes

When writing queue files:

1. create queue directory if missing
2. write to `*.tmp`
3. flush file
4. fsync file
5. rename to `*.json`

This reduces corruption risk during power loss.

---

## Failure Classification

### Retryable Failures

Retry or queue these:

```text
ARQSConnectionError
TimeoutError
DNS failure
TCP failure
HTTP 429
HTTP 500
HTTP 502
HTTP 503
HTTP 504
```

### Permanent Failures

Do not retry or queue these:

```text
missing config
missing identity
missing alias
alias not ready
alias can_send=false
invalid UUID
ARQSInsecureTransportError
HTTP 400
HTTP 401
HTTP 403
HTTP 404
malformed packet
```

### Mode Behavior

```text
once:
  report failure in SendSummary

retry-window:
  retry retryable failures only

queue-pool:
  queue retryable failures only
  permanent failures go to failed_permanent

flush:
  keep retryable failures in queued/
  move permanent failures to failed/
```

---

## Alias Removal Behavior

Normal alias removal must clean up server-side links.

### `remove_alias()`

Behavior:

1. load config
2. find target alias
3. if target has `link_id`, call ARQS `revoke_link(link_id)`
4. if revoke succeeds, remove local alias
5. save config
6. return success

If server revoke fails:

* keep local alias
* raise `RemoveAliasError`
* do not silently create stale server links

### `remove_alias_local_only()`

Recovery-only.

Behavior:

* remove local alias without server revoke
* save config

Use only when:

* server link is already gone
* identity was deleted
* server is permanently unavailable
* config needs manual recovery

CLI help must clearly mark this as local-only recovery behavior.

---

## CLI Design

The CLI is secondary. It must call the same public functions as library users.

Only one action flag should be allowed per run.

### Actions

```text
--config-template
--register
--replace-identity
--link ALIAS
--sync ALIAS
--sync-all
--rename OLD_ALIAS NEW_ALIAS
--remove ALIAS
--remove-local-only ALIAS
--add-alias ALIAS
--show
--send
--flush
```

### Common Options

```text
--config PATH
--force
--base-url URL
--node-name NAME
--queue-pool-dir PATH
--verbose
```

### Send Options

```text
--to ALIAS
--to all
--message TEXT
--title TEXT
--body TEXT
--level debug|info|success|warning|error|critical
--mode once|retry-window|queue-pool
--retry-every SECONDS
--give-up-after SECONDS
--ttl-seconds SECONDS
--tag TAG
--source SOURCE
--host HOST
--priority PRIORITY
```

### Link Options

```text
--print-only
```

### Add Alias Options

```text
--remote-endpoint-id UUID
--link-id UUID
--mode a_to_b|bidirectional|b_to_a
```

---

## CLI Examples

### Create Template Config

```bash
python arqs_notify.py --config-template --config notify_config.json
```

### Register Sender

```bash
python arqs_notify.py --register --config notify_config.json
```

### Request Link Code

```bash
python arqs_notify.py --link phone --config notify_config.json
```

### Sync After Remote Redeem

```bash
python arqs_notify.py --sync phone --config notify_config.json
```

### Send Test Notification

```bash
python arqs_notify.py --send \
  --config notify_config.json \
  --to phone \
  --message "Test notification"
```

### Send to All Aliases

```bash
python arqs_notify.py --send \
  --config notify_config.json \
  --to all \
  --title "Backup complete" \
  --body "Daily backup completed successfully" \
  --level success
```

### Remove Alias and Revoke Server Link

```bash
python arqs_notify.py --remove phone --config notify_config.json
```

### Recovery-Only Local Removal

```bash
python arqs_notify.py --remove-local-only phone --config notify_config.json
```

### Flush Queue Pool

```bash
python arqs_notify.py --flush --config notify_config.json
```

---

## CLI Show Output

Default `--show` should hide UUIDs.

Example:

```text
ARQS Notify Lite
Config: notify_config.json
Identity: loaded
Default endpoint: configured

Targets:
- phone: ready, send-only
- discord: ready, send-only

Pending links:
- laptop: expires in 11 minutes

Queue pool: /mnt/usb/arqs_notify_pool
```

Verbose mode may show UUIDs:

```bash
python arqs_notify.py --show --verbose --config notify_config.json
```

---

## Exit Codes

Use deterministic exit codes.

```text
0 = success
1 = partial send failure
2 = total send failure
3 = config/setup error
4 = permanent ARQS error
5 = insecure transport blocked
6 = setup pending
```

For `SetupPending` from CLI, print link code and exit `6`.

---

## Recommended Import Examples

### Strict No-Write Operational Script

```python
from arqs_notify import load_target

phone = load_target(
    "phone",
    config_path="/opt/arqs_notify/notify_config.json",
)

summary = phone.send(
    "Computer restarted successfully",
    mode="once",
)

if not summary.ok:
    print(summary.short_message)
    raise SystemExit(1)
```

### Setup-Or-Send Script

```python
from arqs_notify import ensure_target, SetupPending

try:
    phone = ensure_target(
        "phone",
        config_path="/opt/arqs_notify/notify_config.json",
        base_url="https://arqs.example.com",
        node_name="pi-notifier",
    )
except SetupPending as pending:
    print("ARQS notify setup is not complete.")
    print("Redeem this link code on the receiver:")
    print(pending.link_code)
    print(f"Expires at: {pending.expires_at}")
    raise SystemExit(6)

summary = phone.send(
    "Computer restarted successfully",
    level="info",
    mode="once",
)

if not summary.ok:
    print(summary.short_message)
    raise SystemExit(1)
```

### Multiple Alias Script

```python
from arqs_notify import load_notifier

notify = load_notifier(config_path="/opt/arqs_notify/notify_config.json")

summary = notify.send(
    to=["phone", "discord"],
    message="Backup completed successfully",
    title="Backup complete",
    level="success",
    mode="once",
)

if not summary.ok:
    print(summary.short_message)
    raise SystemExit(1)
```

### Queue-Pool Script

```python
from arqs_notify import load_target

phone = load_target("phone", config_path="/opt/arqs_notify/notify_config.json")

summary = phone.send(
    "Backup failed",
    title="Backup failed",
    level="error",
    mode="queue-pool",
)

if not summary.ok:
    print(summary.short_message)
```

---

## Implementation Order

### Phase 1: Skeleton and Imports

* create `arqs_notify.py`
* import `arqs_api.py`
* import `arqs_conventions.py`
* define dataclasses
* define exceptions
* implement `main()` CLI wrapper placeholder

### Phase 2: Config Handling

* implement `NotifyConfig`
* implement `load_config()`
* implement `save_config()`
* implement `create_config_template()`
* validate aliases and target records

### Phase 3: Identity Setup

* implement `register_sender()`
* implement `replace_identity()`
* ensure `default_from_endpoint_id` is stored
* ensure no extra endpoints are created

### Phase 4: Link Setup

* implement `init_target()`
* implement `request_link()` internal helper
* request `requested_mode="a_to_b"`
* store pending link metadata
* implement `sync_alias()`
* implement `sync_pending_aliases()`

### Phase 5: Alias Management

* implement `rename_alias()`
* implement `remove_alias()` with server-side revoke
* implement `remove_alias_local_only()`
* implement `add_alias()` advanced escape hatch

### Phase 6: Simple Object API

* implement `NotifyTarget`
* implement `NotifyClient`
* implement `load_target()`
* implement `load_notifier()`
* implement `ensure_target()`

### Phase 7: Notification Building

* implement title/body normalization
* implement level validation
* implement `notification.v1` packet builder
* implement multi-alias ID rule
* implement metadata construction

### Phase 8: Sending

* implement single packet send
* implement `send_notification()`
* implement `once` mode
* implement `retry-window` mode
* implement error classification
* implement `SendSummary`

### Phase 9: Queue Pool

* implement queue file format
* implement atomic write
* implement `queue-pool` mode
* implement `flush_queue_pool()`
* implement `FlushSummary`

### Phase 10: CLI

* implement argparse action validation
* implement setup commands
* implement send command
* implement show command
* implement remove command
* map CLI exit codes

### Phase 11: Tests and Manual Validation

* test config creation
* test registration
* test link request
* test sync after redeem
* test no-write `load_target().send(mode="once")`
* test no-write `retry-window`
* test queue-pool writes only to queue directory
* test multi-alias send
* test remove alias revokes server link
* test local-only removal is explicit
* test setup-or-send import chunk

---

## Manual Test Checklist

### Setup

* `--config-template` creates config.
* `--register` creates identity.
* `--register` fails if identity already exists.
* `--replace-identity` replaces identity and clears targets by default.
* `--link phone` requests an `a_to_b` link code.
* `--sync phone` turns pending alias into ready target after remote redeem.

### Sending

* `load_target("phone").send("hello")` sends notification.
* `phone.send(..., mode="once")` writes nothing.
* `phone.send(..., mode="retry-window")` writes nothing.
* `phone.send(..., mode="queue-pool")` queues retryable failures.
* `load_notifier().send_all(...)` sends to all ready aliases.
* failed permanent target does not get queued.

### Alias Management

* `rename_alias()` changes only local alias.
* `remove_alias()` revokes server link and removes local alias.
* `remove_alias()` keeps local alias if server revoke fails.
* `remove_alias_local_only()` removes only local config.

### Queue Pool

* queued files are one JSON file per target packet.
* queue writes are atomic.
* `flush_queue_pool()` removes sent items.
* `flush_queue_pool()` keeps retryable failures.
* `flush_queue_pool()` moves permanent failures to failed.

### Read-Only Safety

Verify using file timestamps or read-only mount:

* `load_target().send(mode="once")` does not write.
* `load_target().send(mode="retry-window")` does not write.
* `load_notifier().send_all(mode="once")` does not write.
* `ensure_target()` writes only if setup is incomplete.

---

## Completion Criteria

`arqs_notify.py` v1 is complete when:

1. It can be imported as a library.
2. It can be used as a CLI setup/testing tool.
3. `phone = load_target("phone")` works after setup.
4. `phone.send("message")` sends a `notification.v1` packet.
5. `ensure_target()` supports repeatable setup-or-send scripts.
6. Setup uses one default endpoint only.
7. Link codes are requested as `a_to_b` send-only links.
8. Aliases hide UUIDs in normal usage.
9. Multiple aliases can receive the same logical notification.
10. `once` and `retry-window` modes perform no file writes.
11. `queue-pool` mode writes only to the configured queue pool.
12. Normal alias removal revokes the ARQS server link.
13. Local-only alias removal exists only as an explicit recovery path.
14. The script depends only on `arqs_api.py`, `arqs_conventions.py`, and the Python standard library.

