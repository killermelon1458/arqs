from __future__ import annotations

"""
Minimal ARQS Notify Lite lifecycle example.

Run once to create a temporary sender identity and print a link code.
Redeem that code on the receiver side, then run this script again to send
"Hello ARQS!".
"""

from pathlib import Path

from arqs_api import ARQSClient, NodeIdentity
from arqs_notify import (
    AliasNotFoundError,
    SetupPending,
    create_config_template,
    ensure_target,
    load_config,
    remove_alias,
)


BASE_URL = "https://arqs.voidpoint.us"
NODE_NAME = "hello-arqs-lifecycle"
ALIAS = "receiver"
MESSAGE = "Hello ARQS!"

# Set this to False while testing if you want to run this script repeatedly
# and send multiple "Hello ARQS!" messages over the same ARQS identity/link.
DELETE_IDENTITY_AT_END = True

STATE_DIR = Path.home() / ".arqs"
CONFIG_PATH = STATE_DIR / "hello_arqs_lifecycle_config.json"
IDENTITY_PATH = STATE_DIR / "hello_arqs_lifecycle_identity.json"


def main() -> int:
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    # This example is meant to be copy-paste safe. If the previous run was
    # interrupted after deleting the identity but before deleting the config,
    # start from a clean config so setup can recreate both files consistently.
    had_identity = IDENTITY_PATH.exists()
    if not had_identity and CONFIG_PATH.exists():
        CONFIG_PATH.unlink()

    # The config tells ARQS Notify Lite where the ARQS server is and where to
    # store this sender identity. Creating it does not register a node yet.
    if not CONFIG_PATH.exists():
        create_config_template(
            str(CONFIG_PATH),
            base_url=BASE_URL,
            node_name=NODE_NAME,
            identity_path=str(IDENTITY_PATH),
        )

    if not had_identity:
        print("No ARQS notifier identity found.")

    try:
        # ensure_target() is the setup-or-load call:
        # - first run: register a sender, request a send-only link code, then
        #   raise SetupPending so you can redeem that code on the receiver.
        # - later run after redeem: sync the redeemed link and return a target.
        # - normal runs: load the existing ready target without setup writes.
        target = ensure_target(
            ALIAS,
            config_path=str(CONFIG_PATH),
            base_url=BASE_URL,
            node_name=NODE_NAME,
        )
    except SetupPending as pending:
        if not had_identity:
            print("A temporary sender node was registered.")
        else:
            print("The receiver has not redeemed the link code yet.")
        print("Redeem this ARQS link code on the receiver:")
        print(pending.link_code)
        print(f"Expires at: {pending.expires_at.isoformat()}")
        return 0

    # mode="once" means this send path does not write local notifier state.
    summary = target.send(MESSAGE, mode="once")
    if not summary.ok:
        print(summary.short_message)
        return 1

    print(MESSAGE)
    print()
    print("Lifecycle note:")
    print("In normal use, you usually keep the ARQS identity and link so your")
    print("script can send future notifications without asking for a new link code.")
    print("When you are truly done with a throwaway sender, best practice is to")
    print("delete the ARQS link and sender identity so the server has no stale")
    print("credentials or routes left behind.")

    if DELETE_IDENTITY_AT_END:
        cleanup()
        print("Deleted the ARQS link, sender node, identity file, and config file.")
    else:
        print()
        print("DELETE_IDENTITY_AT_END is False, so the ARQS identity and link were kept.")
        print(f"Run this script again to send another {MESSAGE!r} notification.")
    return 0


def cleanup() -> None:
    config = load_config(str(CONFIG_PATH))
    identity = NodeIdentity.load(IDENTITY_PATH)

    # High-level notifier cleanup: revoke the server-side link and remove the
    # local alias from config. If the alias is already gone, continue cleanup.
    try:
        remove_alias(ALIAS, config_path=str(CONFIG_PATH))
    except AliasNotFoundError:
        pass

    # Low-level ARQS cleanup: delete this temporary sender node itself. Notify
    # Lite has high-level helpers for aliases and sending, but direct ARQSClient
    # access is the right tool for deleting a node without replacing it.
    client = ARQSClient(
        config.base_url,
        api_key=identity.api_key,
        transport_policy=config.transport_policy,  # type: ignore[arg-type]
        allow_local_http_auth=config.allow_local_http_auth,
        user_agent="arqs_notify_lite/hello_lifecycle",
    )
    client.adopt_identity(identity)
    client.delete_identity(clear_client_identity=True)

    # Local cleanup: remove this example's files. This does not touch any other
    # ARQS state you may have under ~/.arqs.
    IDENTITY_PATH.unlink(missing_ok=True)
    CONFIG_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
