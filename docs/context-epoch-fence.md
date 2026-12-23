# Context Epoch Fence

**Status: experimental reference model.** This module is not part of MCP, does not authenticate credentials, and is not a production authorization gateway. It gives an MCP host a small, testable rule for deciding whether an in-flight result may still be committed to a cache or delivered to the invocation that requested it.

## The gap it models

A cache partition answers a storage question: which callers may reuse a completed entry? It does not automatically answer a temporal question: does a result fetched before an authorization, server, protocol, or tool-catalog transition still belong to the context that is current when the result arrives?

For example:

1. A request begins while the host is using authorization context A.
2. The user switches account or effective permissions change to B.
3. The old request finishes after the transition.
4. A host that only changed its cache partition may still pass the old result to the newly active invocation, or a stale write may contaminate a derived view.

The A → B → A sequence is especially important. Comparing only the current binding to the original binding would accept the old request after the system returns to A. A monotonic epoch prevents that ABA revival.

This is an integration-layer problem. The fence does not replace the MCP authorization specification, server-side authorization, cache partitioning, OAuth token validation, or application policy.

## Existing work and the boundary of this prototype

Do not treat the primitives below as a claim of invention:

- Microsoft's MCP caching tutorial defines an AuthorizationContext from issuer, subject, tenant, audience, effective scopes, credential identity, and policy revision, then derives a cache partition. It also tests scope reduction, credential rotation, policy changes, and tenant changes: [tutorial README](https://github.com/microsoft/mcp-for-beginners/blob/40306c75de1246bba17e5876abf37453b1b94637/04-PracticalImplementation/caching/README.md).
- The TypeScript SDK has an AuthEpoch tracker that notices access-token string changes for a narrower cache-protection path: [authEpoch.ts at the pinned SDK commit](https://github.com/modelcontextprotocol/typescript-sdk/blob/be37b5cdb5842d3ba256162956489f1fdc06ab3a/packages/client/src/client/authEpoch.ts).
- Jelly's proposed MCP Events architecture describes fencing in-flight responses by connection/subscription generation after pause, edit, or removal: [MCP Events plan](https://github.com/dctanner/jelly/blob/main/plans/mcp-events.md). That document is marked proposed, not implemented.

The candidate contribution here is a small reusable reference state machine that binds an operation lease to four dimensions together: authorization-context fingerprint, server-identity fingerprint, negotiated protocol revision, and tool-catalog fingerprint. Its local commit primitive serializes the final cache-write or result-delivery enqueue with context transitions. This is a candidate engineering contribution, not a worldwide novelty claim.

## Context binding

~~~python
ContextBinding(
    authorization_context_fingerprint="...64 lowercase hex characters...",
    server_identity_fingerprint="...64 lowercase hex characters...",
    protocol_revision="2026-07-28",
    tool_catalog_fingerprint="...64 lowercase hex characters...",
)
~~~

The host supplies fingerprints; this module does not parse credentials or server metadata. Recommended construction:

- Build the authorization context from trusted middleware, not request arguments or model output. Include issuer, subject, tenant, audience, effective scopes/roles, credential identity, policy revision, and any revocation or authorization generation that changes effective access.
- Use a host-secret HMAC-SHA-256 over a canonical, domain-separated representation for all binding dimensions. Bare hashes of predictable identity claims can be vulnerable to dictionary guessing. Never use an access token itself as a fingerprint, and never persist raw tokens or raw claims in this evidence path.
- Derive the server identity fingerprint from a trusted connection/endpoint identity. A server-declared name/version alone is self-asserted and is not an authenticated identity.
- Derive the catalog fingerprint from a canonical digest of the tool definitions actually bound to the client. A changed tool schema or tool set must create a new binding.
- Keep the negotiated protocol revision as an explicit string, not an inferred default.

Fingerprints must be stable across workers that share one fence authority, but must not be copied between unrelated deployments. Rotate the HMAC key only through an explicit migration that advances the context epoch.

## Operation lifecycle

~~~text
trusted middleware
      |
      v
ContextBinding -----------------------+
      |                               |
      v                               | context change
begin_operation(operation_id)         |
      |                               v
      v                         transition(new_binding)
OperationLease { epoch, binding }     |
      |                               |
      v                               |
MCP request in flight                 |
      |                               |
      +--------------- result --------+
                      |
           +----------+----------+
           |                     |
           v                     v
    cache_write             result_delivery
           |                     |
           +---- commit_if_current
                      |
           +----------+----------+
           |                     |
         ALLOW               DROP_STALE
           |                     |
     local commit           discard result
~~~

1. Call begin_operation immediately before creating a request that may outlive the current context. Use an operation ID unique among currently pending operations.
2. Bind the returned lease to that exact invocation and transport/client generation. Do not let a later request borrow it.
3. On every relevant context change, call transition(new_binding). A real change advances the monotonic epoch. Repeating the same binding is a no-op.
4. When a result arrives, call commit_if_current at the actual local cache-write boundary and again at the actual result-delivery boundary. Its callback must be a fast, synchronous, local action such as a cache mutation or enqueue to the already-bound invocation mailbox.
5. Call finish_operation once the operation is delivered or discarded.

authorize_release(..., boundary="request_dispatch") is only a preflight inspection. It does not make a later network send atomic with a transition. A transport adapter that needs a strict dispatch guarantee must serialize the context transition and request dispatch in the same authority/queue; this reference model does not claim to solve that distributed boundary.

## Invariants

| ID | Invariant | Meaning |
|---|---|---|
| F1 | Lease binds to one operation | A response cannot be attached to a different invocation ID. |
| F2 | Binding changes advance epoch | Authorization, server, protocol, or tool-catalog change invalidates all older leases. |
| F3 | ABA never revives a lease | A → B → A still has a newer epoch than the original A. |
| F4 | Unknown or retired lease fails closed | A finished, foreign, or forged lease cannot commit. |
| F5 | Final local commit is linearized | commit_if_current holds the same lock used by transition while it checks and invokes the synchronous callback. |
| F6 | No raw credentials are stored | Only caller-supplied fingerprints enter the binding. |
| F7 | No implicit retry or rollback | The fence discards a stale result; it does not undo a remote operation or guess whether one ran. |

## Stale result handling is not the same as safe retry

This distinction is essential:

- For a stale read/cache result, discard the result and refetch under the new context if policy permits.
- For a stale mutating tool result, the remote effect may already have happened. Mark the operation outcome_unknown, do not automatically retry, and reconcile using the operation's stable idempotency key or a trustworthy read-back. If neither exists, hold for an operator.
- The fence cannot prevent a server from performing a remote effect under authority already granted to it. It controls whether this host accepts the resulting data into a new local context.

## Reference implementation limits

- The base `ContextEpochFence` implementation is in-memory and process-local. `threading.RLock` gives a linearization point only within that process. The optional `SQLiteContextEpochFence` provides a separate same-host, multi-process authority with durable leases and delivery intents; it is documented separately.
- The in-memory base class does not provide a durable epoch or cross-process compare-and-swap. The experimental SQLite subclass provides same-host multi-process serialization only; it is not a multi-host or multi-region authority. See [SQLite Context Epoch Authority](sqlite-context-fence.md).
- It does not verify tokens, derive fingerprints, authorize tools, cancel the remote request, roll back remote effects, or prove that a stale value was visible to another principal.
- commit_if_current accepts only synchronous, fast local callbacks. Never put network I/O, arbitrary user callbacks, or an await inside that critical section.
- A context transition may happen after a result is safely enqueued. The optional `ContextBoundDeliveryDispatcher` holds and renews a per-fence gate while its awaited send callback is active, and a transition fails fast while that gate is valid. The callback must not detach the transport write. The final recipient/mailbox must still validate invocation ID and epoch before rendering or exposing the result; a framework-specific recipient gate is not included.
- Restart invalidates leases from the old in-memory fence instance. Durable restart recovery is not implemented.

## Tests

~~~bash
pytest tests/test_context_fence.py
~~~

The tests cover all four binding dimensions, same-binding no-op, A → B → A, unknown/finished/cross-fence leases, duplicate pending IDs, raw-token rejection, invalid release boundaries, stale callback suppression, and the commit/transition race.

This module remains a reference model for adapter design. The optional Python SDK adapter and SQLite delivery dispatcher are separately scoped experimental integrations; neither changes the existing MCP snapshot-comparison verdict. Their provisional SDK, same-host deployment, and recipient-side limitations are documented in the adapter and SQLite guides.
