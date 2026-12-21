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

A worker claims an item and obtains a transactionally checked dispatch decision:

    intent = fence.claim_delivery(worker_id="worker-2")
    if intent is not None:
        verdict = fence.begin_delivery(intent)
        if verdict.allowed:
            result = protected_result_store.resolve(intent.payload_ref)
            await invocation_dispatcher.send(
                invocation_id=intent.invocation_id,
                epoch=intent.epoch,
                result=result,
            )
            fence.finish_delivery(intent, outcome="sent")
        else:
            discard_payload_reference(intent.payload_ref)

Use outcome="unknown" when the worker cannot determine whether the send reached its recipient. The queue never automatically replays an unknown or dispatching item. A worker crash after the dispatch decision may therefore require reconciliation and cleanup rather than an automatic retry.

### The exact delivery guarantee

enqueue_delivery atomically checks the operation lease and inserts an intent. claim_delivery discards intents whose fence or epoch is already stale. begin_delivery re-checks the current epoch and atomically changes a valid claim to dispatching. The commit of begin_delivery is the delivery-dispatch authorization linearization point: any later context transition is ordered after that authorization. Likewise, the adapter's request-dispatch permit is serialized against context transitions before it calls the transport.

This does not make an external socket write atomic with a database transaction. A context transition can occur after begin_delivery commits but before the worker writes bytes. For strict session-bound delivery, the final recipient or per-conversation dispatcher must also enforce the epoch carried by the intent, and context transitions plus outgoing writes must be serialized through that same dispatcher. The database queue alone cannot retract bytes already handed to a transport.

## Crash and retry policy

- A claim that expires before dispatch authorization can be reclaimed by another worker.
- A stale claim cannot be dispatched after its claim token has been replaced.
- Once an item enters dispatching, it is not automatically reclaimed or replayed.
- An operator-controlled maintenance job may call `reconcile_stuck_dispatches(older_than_seconds=...)` to classify old dispatching rows as `unknown`. This is not proof of non-delivery and does not authorize replay.
- A worker that cannot prove whether a send occurred must mark the delivery unknown and reconcile.
- The queue does not promise exactly-once delivery. It favors suppressing duplicate dispatch over automatically replaying an ambiguous send.

## Operational limits

- SQLite calls are synchronous and short, but they can block the caller while another process holds a write transaction. Keep commit callbacks local and very fast; never perform network I/O inside commit_if_current.
- Lease and delivery history is durable and currently has no automatic retention/pruning job. Operators must plan a reviewed retention policy before using this for long-lived, high-volume workloads.
- The client adapter's middleware API is provisional and remains pinned to MCP Python SDK 2.4.0.
- This integration does not authenticate OAuth, derive trusted identity claims, revoke a remote token, roll back a server-side effect, or prove that a stale operation did not execute remotely.

## Evidence scope

The test suite exercises concurrent processes contending for operation IDs, concurrent epoch transitions, transaction ordering between commit and transition, stale delivery discard, claim expiry, and a real local Streamable HTTP client using two independent SQLite fence instances against the same database file.

These are reproducible same-host tests. They do not establish multi-host correctness, public-server prevalence, production authorization isolation, or a confirmed cross-tenant vulnerability.