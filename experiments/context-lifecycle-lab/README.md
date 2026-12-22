# MCP Tasks and Events Context Lifecycle Assurance

**Status: experimental, source-pinned compatibility and security research.**

This lane tests whether task handles and event subscriptions remain bound to the authorization context that created them across the lifecycle operations exposed by the official MCP TypeScript SDK.

It is deliberately not a replacement for MCP Conformance, an OAuth implementation, a general-purpose MCP scanner, or a production authorization gateway.

## Pinned implementation under test

- SDK: `modelcontextprotocol/typescript-sdk`
- Exact source commit: `fae78de4b96fac9a5999e8dbbaf089750e60461f`
- SDK release line: `@modelcontextprotocol/server 2.6.0`
- Protocol revision: `2026-07-28`
- Test runner: Vitest inside the checked-out upstream workspace.

The workflow checks out the official source at the exact commit, copies the probes into the upstream server test workspace, installs its frozen dependency graph, and runs them against the real SDK implementations. The probes do not substitute a local reimplementation of the Tasks or Events handlers.

## What is tested

### Tasks

The Tasks probe tests the boundary between the SDK's default principal policy and a host's stronger authorization-context policy:

1. It demonstrates that the SDK default principal is the OAuth client ID plus token subject when present. Changes to issuer, audience, tenant, scopes, or policy epoch alone do not change that default principal. This is documented SDK behavior, not a reported SDK vulnerability.
2. It supplies a host `principal` callback that binds client, issuer, subject, audience, tenant, sorted effective scopes, and a monotonic policy epoch through a keyed HMAC.
3. It tests denial of `tasks/get`, `tasks/update`, and `tasks/cancel` from a different context, with the same non-enumerating `Task not found` response.
4. It mutates each binding dimension independently (issuer, subject, audience, tenant, effective scopes, policy epoch, and OAuth client) and expects the same non-enumerating denial.
5. It tests an A → B → A transition where the policy epoch advances. An old task remains inaccessible after the context returns to the same user, tenant, and scopes.
6. It shows that a denied `tasks/cancel` from the new epoch does not abort the old worker signal by itself; a server-side host revocation path using its retained owner binding can abort it.
7. It tests the host callback rejecting an unauthenticated task-creation request; the SDK returns that tool-handler failure as an `isError` tool result, and no task handle is issued. The SDK itself deliberately permits an unbound task when the principal callback returns `undefined`, so production hosts must enforce their own fail-closed policy.

### Durable Tasks experiment

The SQLite Tasks probe is a test-only implementation of the official SDK `TaskStore` interface. It exercises the real SDK types and response-validation contract, but it does not replace the SDK's own `TasksExtension` handlers or provide a production worker runtime.

1. It commits task creation before the create operation resolves, then closes the creating process's database handle.
2. An independent owner worker process reopens the same SQLite file, reads the committed task, and persists an elicitation/input request.
3. A second independent process with a foreign principal cannot read, update, or cancel the task; those operations have the same hidden/not-found semantics as the official interface.
4. The owner coordinator answers the pending input from a fresh SQLite connection. The owner worker observes the committed response, consumes it once, and records task completion. A third fresh connection reads the completed result.
5. Two independent worker processes race to answer the same input key. SQLite write transactions serialize the updates and the first committed response remains the stored answer.
6. It verifies persisted TTL expiry and rejects invalid TTL/poll interval values.
7. It stores only an HMAC of the principal, not the principal string itself. The test HMAC key is synthetic and supplied by the test process.

The adapter uses SQLite WAL mode, `synchronous=FULL`, a busy timeout, and `BEGIN IMMEDIATE` around state transitions. Its worker extension adds an atomic lease claim, lease renewal, a monotonically increasing fencing token, and lease-guarded progress/input/completion/failure operations. The tests now cover an actual `SIGKILL` after lease acquisition, expiry and recovery by a second process, rejection of the old worker's completion, early-claim denial, expired-heartbeat denial, cancellation invalidation, and upgrading a database created with the prior schema.

This remains a same-host experiment, not a production scheduler. It does not provide multi-host transactions, a worker supervisor, automatic retry policy, external side-effect exactly-once semantics, encryption-at-rest, or production key management. Every external side-effect sink would need its own idempotency or fencing enforcement; a database lease alone cannot retract an already-issued remote request. Wall-clock lease deadlines also require a reviewed clock policy. Free-form task context is stored as task data and must not contain credentials or secrets.

### Worker lease and fencing extension

The additional worker-coordination layer uses four persisted fields:

- \`worker_owner\`: opaque worker instance ID holding the current lease.
- \`lease_until\`: absolute lease deadline in milliseconds.
- \`fencing_token\`: monotonically increasing generation, incremented on every successful claim and on terminal/cancel invalidation.
- \`attempt_count\`: successful claims, including recovery claims.

The worker lifecycle is:

1. \`claimLease(taskId, workerId, access, leaseMs)\` acquires an unclaimed or expired task within a write transaction. An unexpired lease is not stolen.
2. \`renewLease(lease, access, leaseMs)\` succeeds only for the current owner/token and only before the persisted deadline. An expired worker cannot revive its own lease.
3. Worker-side writes use \`updateStatusWithLease\`, \`requestInputWithLease\`, \`takeInputResponsesWithLease\`, \`completeWithLease\`, and \`failWithLease\`. Each checks the persisted owner, token, principal binding, and expiry inside the same transaction as the write.
4. Client cancellation and non-worker terminal operations clear the owner/deadline and advance the fencing generation, so a previously issued lease cannot continue writing.
5. If a worker process dies, a later worker may claim after expiry. Its fencing token is larger. The former worker's stale progress/completion is rejected even if it wakes up after the replacement has claimed the task.

The source-pinned probes exercise a worker process killed with \`SIGKILL\` after its lease commit, followed by a second process reclaiming and completing the task. They also test a deterministic clock transition around renewal and expiry, cancellation invalidation, and migration from the previous table schema.

**Fencing boundary:** the token protects writes that go through this TaskStore. It does not magically stop a stale worker from making an HTTP request, sending an email, or committing to another database. A production integration must pass the fencing generation or an idempotency key to each side-effect boundary and make that boundary reject stale generations. Leases also do not provide exactly-once execution.

### Events

The Events probe exercises the SDK's real webhook subscription store and delivery path:

1. It creates webhook subscriptions under two distinct authorization contexts and verifies the SDK derives distinct subscription IDs.
2. It uses the host event `match` callback to route a tenant-scoped event only to its intended principal.
3. It verifies the delivered webhook's HMAC signature using the subscription secret.
4. It demonstrates that a later policy epoch cannot use the client protocol to unsubscribe an earlier epoch's subscription, which can remain live until the host revokes or gates it.
5. It verifies that the event `match` callback can consult a live authorization registry and block delivery to an old-epoch subscription after policy changes.
6. It verifies the delivered webhook's HMAC signature using the subscription secret.
7. It verifies that webhook subscription creation without a principal is rejected before any webhook send is attempted.

The test sender is an in-memory recorder. It echoes the SDK's endpoint-verification challenge and records event deliveries; it does not make outbound network requests.

## Context binding contract

The example principal projection includes:

- OAuth client identifier;
- issuer;
- subject;
- audience;
- tenant;
- canonicalized effective scopes;
- monotonic authorization-policy epoch.

The tests use a fixed, synthetic HMAC key only to make the fixtures deterministic. A production host must derive the context from authenticated middleware and a trusted policy/identity source, and use a server-held secret or the project's reviewed context-fingerprint facility. It must not trust raw claims supplied by an MCP caller, expose the HMAC key, or treat a self-asserted epoch as authoritative.

A principal digest is an authorization binding, not a substitute for rechecking current permissions. A real host may need to revoke or terminate existing Tasks and Events when authorization changes, depending on its policy and workflow semantics.

## Run locally

From the repository root, after checking out the exact SDK source commit into `vendor/typescript-sdk` and installing its frozen workspace dependencies:

    mkdir -p vendor/typescript-sdk/packages/server/test/ext/tasks
    mkdir -p vendor/typescript-sdk/packages/server/test/ext/events

    cp experiments/context-lifecycle-lab/tasks-context-lifecycle.external.test.ts \\
      vendor/typescript-sdk/packages/server/test/ext/tasks/contextLifecycleAssurance.external.test.ts

    cp experiments/context-lifecycle-lab/sqlite-task-store.external.ts \\
      vendor/typescript-sdk/packages/server/test/ext/tasks/sqlite-task-store.external.ts
    cp experiments/context-lifecycle-lab/sqlite-task-store.worker.external.ts \\
      vendor/typescript-sdk/packages/server/test/ext/tasks/sqlite-task-store.worker.external.ts
    cp experiments/context-lifecycle-lab/tasks-sqlite-worker-assurance.external.test.ts \\
      vendor/typescript-sdk/packages/server/test/ext/tasks/sqliteTaskStoreWorkerAssurance.external.test.ts

    cp experiments/context-lifecycle-lab/events-context-lifecycle.external.test.ts \\
      vendor/typescript-sdk/packages/server/test/ext/events/contextLifecycleAssurance.external.test.ts

    cd vendor/typescript-sdk
    pnpm --filter @modelcontextprotocol/server test -- \\
      test/ext/tasks/contextLifecycleAssurance.external.test.ts \\
      test/ext/tasks/sqliteTaskStoreWorkerAssurance.external.test.ts \\
      test/ext/events/contextLifecycleAssurance.external.test.ts

The CI workflow performs these steps and emits a source-hashed JSON evidence manifest only after the test command succeeds.

## Evidence meaning

A passing run establishes that the listed lifecycle expectations held against the pinned SDK implementation and the synthetic host-context fixtures. It does not establish a vulnerability in the SDK, nor prove that an arbitrary application derives identity correctly.

The evidence manifest records the exact upstream commit, relevant source-file SHA-256 values, probe-file SHA-256 values, test command, runtime version, and limitations. SHA-256 values establish file integrity relative to the manifest; they do not prove source authenticity or the truth of the test assumptions.

## Explicit limitations

- Authentication contexts are synthetic `AuthInfo` objects. No real OAuth authorization server, JWT verifier, OIDC provider, or production host middleware is exercised.
- The example's `principal` callbacks are test fixtures. The production host is responsible for trustworthy claim validation, tenant derivation, effective-permission derivation, and monotonic policy epochs.
- The original Tasks principal-isolation probes use the SDK's `InMemoryTaskStore`. The additional SQLite probe is an experimental, test-only `TaskStore` implementation. Its lease and fencing model is only validated for independent local processes on one host. It has no worker supervisor, durable job scheduler, external side-effect fencing, crash-safe exactly-once executor, encryption-at-rest policy, production key rotation, or multi-host consistency.
- Events use the SDK's in-memory webhook store and a recording sender. No public webhook receiver, DNS resolution, TLS, SSRF boundary, retry queue, or multi-replica database is exercised.
- Event routing depends on the application's `match` callback. The SDK cannot infer application-specific tenant ownership from arbitrary event payloads.
- This lane does not prove cross-tenant exposure, production exploitability, prevalence, or exactly-once delivery.
- Tasks and Events are extension APIs whose stability is distinct from the stable core protocol. Re-pin and review the source before claiming support for a later SDK release.

## Next validation gates

1. Run the same principal contract against a local, real OIDC/OAuth provider and production-style host middleware, with test users and tenants.
2. Replace the test-only SQLite Tasks adapter with a production-reviewed store contract: database-server time, atomic lease acquisition, durable worker leases, fencing tokens enforced at each side-effect sink, process supervision, recovery policy, server-managed principal-key rotation and a defined secret/context retention policy; add multi-host validation against a database with documented transaction guarantees.
3. Extend the worker probes to cover process termination at every state transition, cancel-versus-complete races, retryable task execution, stale worker fencing, partial elicitation updates, expiry cleanup, webhook retries, secret rotation, stale event replay, and recipient-side rejection of an in-flight delivery.
4. Add an independent maintainer review and compare relevant cases with official MCP conformance coverage.
5. Only then consider broader claims about real deployment behavior.
