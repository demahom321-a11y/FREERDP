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
- Runtime: Node.js `24.22.1`; the test-only SQLite adapter uses [`node:sqlite`](https://nodejs.org/download/release/v24.22.1/docs/api/sqlite.html), which Node 24.22.1 marks as a Release Candidate.

The workflow checks out the official source at the exact commit, copies the probes into the upstream server test workspace, installs its frozen dependency graph, and runs them against the real SDK implementations. The probes do not substitute a local reimplementation of the Tasks or Events handlers.

## What is tested

### Tasks

The Tasks probe tests the boundary between the SDK's default principal policy and a host's stronger authorization-context policy:

1. It demonstrates that the SDK default principal is the OAuth client ID plus token subject when present. Changes to issuer, audience, tenant, scopes, or policy epoch alone do not change that default principal. This is documented SDK behavior, not a reported SDK vulnerability.
2. It supplies a host `principal` callback that binds client, issuer, subject, audience, tenant, sorted effective scopes, and a monotonic policy epoch through a keyed HMAC.
3. It tests denial of `tasks/get`, `tasks/update`, and `tasks/cancel` from a different context, with the same non-enumerating `Task not found` response.
4. It attempts to inject an accepted `tasks/update` answer from a foreign context while the task is waiting for input; the task remains `input_required` until its owner answers.
5. It mutates each binding dimension independently (issuer, subject, audience, tenant, effective scopes, policy epoch, and OAuth client) and expects the same non-enumerating denial.
6. It tests an A → B → A transition where the policy epoch advances. An old task remains inaccessible after the context returns to the same user, tenant, and scopes.
7. It shows that a denied `tasks/cancel` from the new epoch does not abort the old worker signal by itself; a server-side host revocation path using its retained owner binding can abort it.
8. It tests the host callback rejecting an unauthenticated task-creation request; the SDK returns that tool-handler failure as an `isError` tool result, and no task handle is issued. The SDK itself deliberately permits an unbound task when the principal callback returns `undefined`, so production hosts must enforce their own fail-closed policy.

### Events

The Events probe exercises the SDK's real poll lease, webhook subscription store and delivery path:

1. It creates poll leases under two distinct authorization contexts, publishes an event for A, and verifies that A receives it while B receives nothing.
2. It creates webhook subscriptions under two distinct authorization contexts and verifies the SDK derives distinct subscription IDs.
3. It uses the host event `match` callback to route a tenant-scoped event only to its intended principal.
4. It verifies the delivered webhook's HMAC signature using the subscription secret.
5. It demonstrates that a later policy epoch cannot use the client protocol to unsubscribe an earlier epoch's subscription, which can remain live until the host revokes or gates it.
6. It verifies that the event `match` callback can consult a live authorization registry and block delivery to an old-epoch subscription after policy changes.
7. It verifies that webhook subscription creation without a principal is rejected before any webhook send is attempted.
8. It persists a webhook subscription in a file-backed SQLite store, reads the committed row from a separate OS process, closes the original store, and delivers through a replacement `EventsExtension` using a newly opened connection.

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

    cp experiments/context-lifecycle-lab/events-context-lifecycle.external.test.ts \\
      vendor/typescript-sdk/packages/server/test/ext/events/contextLifecycleAssurance.external.test.ts

    cp experiments/context-lifecycle-lab/events-sqlite-store.external.test.ts \\
      vendor/typescript-sdk/packages/server/test/ext/events/contextSqliteStoreAssurance.external.test.ts

    cd vendor/typescript-sdk
    pnpm --filter @modelcontextprotocol/server test -- \\
      test/ext/tasks/contextLifecycleAssurance.external.test.ts \\
      test/ext/events/contextLifecycleAssurance.external.test.ts \\
      test/ext/events/contextSqliteStoreAssurance.external.test.ts

The CI workflow performs these steps and emits a source-hashed JSON evidence manifest only after the test command succeeds.

## Evidence meaning

A passing run establishes that the listed lifecycle expectations held against the pinned SDK implementation and the synthetic host-context fixtures. It does not establish a vulnerability in the SDK, nor prove that an arbitrary application derives identity correctly.

The evidence manifest records the exact upstream commit, relevant source-file SHA-256 values, probe-file SHA-256 values, test command, runtime version, and limitations. SHA-256 values establish file integrity relative to the manifest; they do not prove source authenticity or the truth of the test assumptions.

## Explicit limitations

- Authentication contexts are synthetic `AuthInfo` objects. No real OAuth authorization server, JWT verifier, OIDC provider, or production host middleware is exercised.
- The example's `principal` callbacks are test fixtures. The production host is responsible for trustworthy claim validation, tenant derivation, effective-permission derivation, and monotonic policy epochs.
- Tasks use the SDK's `InMemoryTaskStore`. No durable task database, worker queue, crash recovery, or multi-host execution is tested.
- The principal-isolation probes use the SDK's in-memory webhook store. A separate test-only SQLite adapter covers a committed file-backed subscription, a read from a separate OS process, and delivery by a replacement extension instance. It does not test concurrent SDK workers in separate processes, a production TaskStore, distributed transactions, or multi-host consistency. The fixture stores the SDK webhook secret as ordinary JSON in a private temporary directory; it does not implement encryption at rest, key rotation storage policy, or production backup controls.
- The webhook sender is a recording test double. No public webhook receiver, DNS resolution, TLS, SSRF boundary, or external retry queue is exercised.
- Event routing depends on the application's `match` callback. The SDK cannot infer application-specific tenant ownership from arbitrary event payloads.
- This lane does not prove cross-tenant exposure, production exploitability, prevalence, or exactly-once delivery.
- Tasks and Events are extension APIs whose stability is distinct from the stable core protocol. Re-pin and review the source before claiming support for a later SDK release.

## Next validation gates

1. Run the same principal contract against a local, real OIDC/OAuth provider and production-style host middleware, with test users and tenants.
2. Add a durable TaskStore and a production-hardened WebhookSubscriptionStore lane with concurrent SDK workers in independent processes; the SQLite probe here is only a same-host persistence/reopen baseline.
3. Test real task completion, cancellation races, elicitation/input updates, expiry, webhook retries, secret rotation, termination, stale event replay, and recipient-side rejection of an in-flight delivery.
4. Add an independent maintainer review and compare relevant cases with official MCP conformance coverage.
5. Only then consider broader claims about real deployment behavior.
