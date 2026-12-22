# Task execution leases and fencing

**Status: experimental, same-host SQLite research.** This note describes the worker-coordination extension layered on the pinned MCP TypeScript SDK TaskStore interface. It is not part of the stable MCP protocol and is not a production task scheduler.

## Persisted coordination fields

| Field | Meaning |
|---|---|
| \`worker_owner\` | Opaque ID for the worker instance holding the current claim. |
| \`lease_until\` | Absolute lease deadline in milliseconds. |
| \`fencing_token\` | Monotonic generation for the current ownership claim. |
| \`attempt_count\` | Count of successful claims, including recovery after expiry. |

The migration is additive. On startup, the adapter inspects \`PRAGMA table_info(mcp_tasks)\` and adds any missing lease columns, so a file created by the previous TaskStore schema can be opened and upgraded.

## State transitions

### Claim

\`claimLease(taskId, workerId, access, leaseMs)\` runs under \`BEGIN IMMEDIATE\`:

1. Resolve the task using its stored HMAC principal binding and TTL.
2. Reject a missing, expired, or terminal task.
3. Reject an existing lease whose deadline is still in the future.
4. Increment \`fencing_token\` and \`attempt_count\`.
5. Commit the new owner and deadline before returning the lease object.

The claim is serialized with other writers by SQLite's same-host write lock. It is not a multi-host lease authority.

### Renewal

\`renewLease(lease, access, leaseMs)\` requires the same stored worker ID and fencing token and checks that the current persisted deadline is still in the future. It cannot revive a lease after expiry. A new owner may claim once the deadline has elapsed.

### Fenced writes

Worker-side operations carry the lease object and validate all of the following inside the same transaction as the state change:

- task ID;
- principal authorization binding;
- worker owner ID;
- fencing token;
- unexpired persisted lease;
- non-terminal task state where applicable.

The adapter exposes lease-guarded progress, input request/response, completion, and failure methods. A stale or expired lease returns a non-success result and does not change task state.

Client cancellation and direct terminal state changes clear the owner/deadline and increment the fencing generation. This prevents a worker holding a prior lease from completing after cancellation or an external terminal transition.

## Crash and recovery

The test starts a separate worker process, lets it commit a lease, then kills the process with \`SIGKILL\` before completion. After the lease expires, a second process claims the same task and receives a larger fencing token and attempt number. The test then presents the original lease from a stale actor and verifies that both progress and completion are rejected. The replacement worker completes the task, and a fresh connection reads the final result.

This is crash recovery at the TaskStore boundary. It does not attempt to replay or roll back arbitrary external effects from the crashed worker.

## Critical fencing limitation

A database lease cannot stop a worker from sending an already-started HTTP request or writing to a different database. A production host must propagate the fencing generation or an idempotency key to each side-effect sink and ensure that the sink rejects an older generation. Without that sink-side enforcement, lease expiry alone does not provide exactly-once behavior.

## Runtime and deployment limits

- SQLite WAL and \`synchronous=FULL\` are used for the test fixture.
- The lease clock is injected in deterministic unit coverage and uses the local process wall clock in the separate-worker test. Clock jumps and clock skew have not been qualified.
- The SQLite file is shared only by local processes on one host. Network filesystems and multi-host use are out of scope.
- No worker supervisor, heartbeat loop, queue scheduler, retry/backoff controller, or dead-letter policy is provided.
- The HMAC key is synthetic test material. Production key rotation and retained-context policy are not implemented.
- Task context remains application data. Callers must not place credentials or secrets in it.
- The prototype does not establish a vulnerability in the official SDK, production exploitability, prevalence, or exactly-once execution.

## Required next gates

1. Use database-server time and a database with documented multi-host transactional semantics.
2. Add a worker supervisor, bounded retries, and recovery policy for partially completed operations.
3. Make every external side-effect boundary enforce the fencing generation or idempotency key.
4. Test process termination at every transition, lease renewal under contention, cancellation/completion races, and recovery after partial input.
5. Review the principal/key lifecycle, secret retention, and schema migration with an independent maintainer.
