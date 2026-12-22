# SQLite Context Epoch Authority and Delivery Queue

**Status: experimental, same-host multi-process backend.** This module makes epoch state durable across processes sharing one local SQLite file. It is not a distributed consensus protocol, a multi-host database, or an end-to-end exactly-once delivery system.

## What is made durable

The backend stores:

- One current context binding and monotonic epoch per opaque fence key.
- Operation leases, including their captured epoch and binding, with pending/settled status.
- Delivery intents containing an invocation ID, lease identity, epoch, status, and an opaque payload reference.

It does not store bearer tokens, raw authorization claims, tool results, prompts, or message bodies. The payload reference must point to a host-controlled protected result store.

## Storage and concurrency model

The implementation uses SQLite WAL mode, FULL synchronous durability, foreign keys, a busy timeout, and BEGIN IMMEDIATE for state changes. A transaction serializes begin-operation, context transition, request-dispatch permits, result commit, queue insertion, claim, and dispatch authorization across processes that open the same local database file.

Use one opaque fence key per security context or client conversation. Prefer an HMAC-derived identifier, not a raw tenant name, account ID, session cookie, or URL. All workers for the same fence must use the same database file, fence key, and host-held fingerprint key.

The initial binding is used only when a fence key is first created. Reopening the database does not reset or overwrite its current binding. Authentication, server-identity, protocol, or catalog changes must be delivered to the shared authority through transition().

### Supported deployment boundary

- Supported by this experimental backend: multiple processes on one host sharing a local filesystem database with reliable SQLite locking.
- Not supported: NFS/SMB/network-mounted databases, multiple hosts, multi-region deployments, or environments where SQLite locking semantics are not reliable.
- Multi-host deployment requires a database or coordination service with documented transactional/linearizable compare-and-set semantics. WAL alone does not provide distributed consensus.

## Use it with the MCP Python adapter

The SQLite class subclasses the in-memory fence interface, so it can be passed directly to the pinned Python client adapter:

    from mcp import Client
    from mcp_release_check.context_fence import ContextBinding
    from mcp_release_check.sqlite_fence import SQLiteContextEpochFence
    from mcp_release_check.client_adapter import ContextFencedMCPClient

    fence = SQLiteContextEpochFence(
        "/var/lib/my-agent/mcp-context.sqlite3",
        trusted_binding,
        fence_key=opaque_hmac_of_conversation,
    )
    raw_client = Client("https://mcp.example.test/mcp", mode="2026-07-28")
    async with ContextFencedMCPClient(raw_client, fence) as client:
        tools = await client.list_tools()
        result = await client.call_tool("read_record", {"id": "r-17"})

Another worker can open the same file with the same fence key and call transition() after a trusted authentication or catalog event. Any lease from an older epoch is then rejected by the adapter before delivery.

## Durable delivery intents

The queue is deliberately separate from result storage. The host stores a result in its protected store, then enqueues only the opaque reference while the operation lease is current:

    verdict, delivery_id = fence.enqueue_delivery(
        lease,
        invocation_id=invocation_id,
        payload_ref=opaque_result_reference,
    )
    if not verdict.allowed:
        discard_or_reconcile_the_result()
    else:
        fence.finish_operation(lease)

The repository provides `ContextBoundDeliveryDispatcher` as an explicit host-side consumer for this queue. The host still owns the protected result store and the actual invocation transport:

    from mcp_release_check.delivery import ContextBoundDeliveryDispatcher

    async def resolve_payload(payload_ref: str):
        return await protected_result_store.resolve(payload_ref)

    async def send_to_invocation(invocation_id: str, epoch: int, payload) -> None:
        # This must await the real write. Do not detach a background task.
        await invocation_mailbox.send(
            invocation_id=invocation_id,
            epoch=epoch,
            payload=payload,
        )

    dispatcher = ContextBoundDeliveryDispatcher(
        fence,
        resolve_payload=resolve_payload,
        send=send_to_invocation,
    )
    outcome = await dispatcher.deliver_next(worker_id="worker-2")

The dispatcher returns one of `empty`, `busy`, `discarded`, `sent`, or `unknown`. A `busy` result means another active delivery gate is holding this fence. The host must schedule another attempt after the active send settles; it must not change identity to bypass the gate. The host send callback must route to the mailbox named by `invocation_id` and preserve the `epoch` for the recipient gate.

For specialized integrations, the lower-level `claim_delivery`, `begin_delivery`, `renew_delivery_dispatch`, and `finish_delivery` methods remain available. Such integrations must preserve the same claim-token checks, gate-renewal behavior, unknown-on-ambiguity policy, and final recipient boundary. Do not issue a raw socket write after merely calling `begin_delivery` and then assume the database can retract it.

### The exact delivery guarantee

enqueue_delivery atomically checks the operation lease and inserts an intent. claim_delivery discards intents whose fence or epoch is already stale. The dispatcher resolves the payload before dispatch authorization, then begin_delivery re-checks the current epoch and acquires a per-fence active dispatch gate in the same SQLite transaction. While that gate remains valid, a competing context transition fails fast with `ActiveDeliveryGateError`; it does not commit ahead of the awaited send. The dispatcher renews the gate while the send callback is awaiting I/O. After the callback completes successfully, finish_delivery marks the intent `sent` and releases the gate.

If the gate expires, the sender is cancelled, the heartbeat loses the lease, or the send result is ambiguous, the intent becomes `unknown`. Unknown items are never automatically replayed. The age threshold or lease expiry indicates ambiguity, not proof that no bytes were sent. A late worker cannot settle an expired gate as `sent`.

This is stronger than a one-time preflight decision, but it does not make an external socket write part of the SQLite transaction. The host callback must await the actual write and route using the invocation ID and epoch. The repository now provides `InvocationEpochMailbox` for a process-local final recipient. It binds a mailbox to the invocation ID and epoch from trusted request middleware, validates the exact delivery record and live dispatch gate before publication, waits for the dispatcher owner to report the settled delivery outcome, and accepts only `sent`. It validates the epoch again at the actual consume boundary before returning the result to request code. For `unknown` or `discarded`, the mailbox rejects the payload. The consume check is the recipient-side release linearization point: after receiving the value, host code must not transfer it to a different principal or invocation. For cross-process brokers or external egress, implement the same check at the actual consumer boundary; this in-memory queue is not a distributed mailbox. A host must handle `ActiveDeliveryGateError` and must not activate the next identity until the send has settled or the expired gate has been reconciled.

## Crash and retry policy

- A claim that expires before dispatch authorization can be reclaimed by another worker.
- A stale claim cannot be dispatched after its claim token has been replaced.
- Once an item enters dispatching, it is not automatically reclaimed or replayed.
- An operator-controlled maintenance job may call `reconcile_stuck_dispatches(older_than_seconds=...)` to classify old dispatching rows as `unknown`. This is not proof of non-delivery and does not authorize replay.
- A worker that cannot prove whether a send occurred must mark the delivery unknown and reconcile.
- The queue does not promise exactly-once delivery. It favors suppressing duplicate dispatch over automatically replaying an ambiguous send.

## Operational limits

- SQLite calls are synchronous and short, but they can block the caller while another process holds a write transaction. The async dispatcher performs network I/O outside the SQLite transaction while the renewable dispatch gate remains active.
- Lease and delivery history is durable and currently has no automatic retention/pruning job. Operators must plan a reviewed retention policy before using this for long-lived, high-volume workloads.
- The client adapter's middleware API is provisional. The installable optional extra remains on PyPI SDK 2.4.0; CI also runs the adapter against the exact upstream 2.4.1 source tag before its PyPI publication.
- The delivery dispatcher is a host integration primitive. Its safety depends on a correct protected payload resolver, a truly awaited send callback, reliable local SQLite locking, and recipient-side invocation/epoch validation.
- This integration does not authenticate OAuth, derive trusted identity claims, revoke a remote token, roll back a server-side effect, or prove that a stale operation did not execute remotely. The example recipient mailbox assumes its invocation ID and epoch were installed by trusted host middleware.

## Evidence scope

The test suite exercises concurrent processes contending for operation IDs, concurrent epoch transitions, transaction ordering between commit and transition, stale delivery discard, claim expiry, a local Streamable HTTP client using two independent SQLite fence instances against the same database file, and a Starlette ASGI recipient mailbox using synthetic trusted-context middleware.

These are reproducible same-host tests. They do not establish multi-host correctness, public-server prevalence, production authorization isolation, or a confirmed cross-tenant vulnerability.