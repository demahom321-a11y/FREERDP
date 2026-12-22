# Phase 0: independently validated MCP cache lifecycle use cases

**Evidence snapshot:** 2026-12-22  
**Phase 0 status:** OPEN / NOT GO.

## Executive result

Two independently maintained MCP products exhibit separate cache-lifecycle failure modes:

1. **Mistral Vibe:** stale client-side tool discovery after a tool-list change, with an additional persistent descriptor-cache path.
2. **ByteDance DeerFlow:** MCP cache re-initialization could fail across event loops because a module-level `asyncio.Lock` survived loop boundaries. A separate follow-on issue showed synchronous cache waiting could block the Gateway event loop.

The root causes are different. Vibe is a discovery invalidation/stale-snapshot problem. DeerFlow #5060 was an initialization-coordination race; DeerFlow #5172 was a blocking sync/async boundary problem.

These are not evidence of a cross-user private-data leak. They validate a cache lifecycle gap, not the lab's separate `cacheScope`/Redis response-replay finding.

## Case A: Mistral Vibe stale tool discovery

**Upstream report:** [mistralai/mistral-vibe#1240](https://github.com/mistralai/mistral-vibe/issues/1240)  
**Status at snapshot:** open; updated 2026-12-20.

The issue includes a standard-library stdio MCP server that declares `listChanged`, returns an initial `tools/list`, adds a tool, and sends `notifications/tools/list_changed` over the same live connection. The reporter records that Vibe does not issue another `tools/list`, leaving the new tool absent. The use case is an ERP router whose initial tool surface expands after a connection operation.

The reporter later described a persistent descriptor cache with a 86,400-second default TTL and a key derived from configured server/provider identity rather than the live tool list. On 2026-12-20 the reporter stated the behaviour still reproduced on Vibe 3.2.7: the server announced a changed list, but the client registry continued showing only the initial router tools, including after the refresh action described in the report.

These are upstream reporter observations, not a Mistral maintainer confirmation.

### Current source audit

Audited public Vibe default branch commit `d2fb53228473fdce43f012b7ceb4a2249a4aa32d`:

- [MCP transport](https://github.com/mistralai/mistral-vibe/blob/d2fb53228473fdce43f012b7ceb4a2249a4aa32d/harness/runtimes/python/python/mistralai_vibe_local_harness/vibe/_mcp_transport.py), blob `46f47dbb2cd04190143836bc0a98eddb6d0d9ff8`: HTTP and stdio transport paths construct `ClientSession` with streams, timeouts, sampling callback and client metadata. The inspected construction does not install a tool-list-change callback. Discovery calls `session.list_tools()` directly.
- [MCP descriptor registry](https://github.com/mistralai/mistral-vibe/blob/d2fb53228473fdce43f012b7ceb4a2249a4aa32d/vibe/core/tools/mcp/registry.py), blob `c56debaf60d6f8cb8bfe459a729625013e6331bc`: legacy descriptor TTL defaults to 86,400 seconds; memory and persistent cache hits can be returned before discovery. The cache key uses server fingerprint, authorization descriptor revision and optional resolved stdio program, not live tool-list content/version.
- [Descriptor cache key](https://github.com/mistralai/mistral-vibe/blob/d2fb53228473fdce43f012b7ceb4a2249a4aa32d/vibe/core/tools/mcp/descriptor_cache.py), blob `b2567f221f9ec4c8930694f63c2c312234461c7e`: serialized key material contains server identity and descriptor revision, not the live tool catalogue.

The audit supports the reported failure path: the code has a persistent descriptor cache and manual invalidation, but the inspected MCP transport does not connect an incoming tool-list notification to invalidation/re-discovery. This is a source-level validation; the Vibe executable itself was not run here.

### Protocol qualification

In MCP revision 2026-07-28, change notifications are opt-in: clients request `toolsListChanged: true` through `subscriptions/listen`; the server notification is for acknowledged subscribers. The architecture guide says clients typically request an updated `tools/list` after the notification, and recommends polling as a freshness fallback because notifications are best-effort. The original issue's 2024-11-05 reproduction uses the earlier notification flow, so the two protocol modes must not be conflated.

References: [2026-07-28 tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools), [2026-07-28 architecture and client response](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture).

**Validation classification:** upstream reproducible report + current-source audit. Not an independently executed Vibe 3.2.7 black-box run and not a maintainer-confirmed defect.

## Case B: DeerFlow cross-loop MCP cache re-initialization

**Upstream report:** [bytedance/deer-flow#5060](https://github.com/bytedance/deer-flow/issues/5060)  
**Fix:** [PR #5062](https://github.com/bytedance/deer-flow/pull/5062), merged 2026-09-04.

The report describes a Gateway cache accessor starting `asyncio.run(initialize_mcp_tools())` through a thread pool. Each call creates a new event loop, while a module-level `asyncio.Lock` can remain bound to a prior loop after contention. A later contended initialization can raise `RuntimeError: ... is bound to a different event loop`; the exception path can then return an empty tool list. Resetting the cache without replacing the coordination lock allows the problem to recur after a configuration change.

A DeerFlow contributor publicly stated that the mechanism was verified and supplied a regression test that was red on main and green on the fix branch. PR #5062 was merged and closed the issue. The merged solution uses a synchronous `threading.RLock`/condition for process-level cache state and a loop-local `asyncio.Lock` for async initialization. Its `TestCrossLoopReinitialization` class covers successive `asyncio.run()` loops, contended initialization and re-initialization via the Gateway accessor.

### Independent local reproduction executed here

Added `experiments/independent_use_cases/test_deerflow_lifecycle_repros.py`. It isolates the Python synchronization mechanism without importing DeerFlow or contacting a remote service:

- A module-level `asyncio.Lock` is bound through contention in one event loop.
- Contended initialization in a second `asyncio.run()` loop raises the expected different-loop `RuntimeError`.
- A loop-local lock control succeeds across successive event loops.
- A heartbeat control demonstrates that synchronous waiting on the event-loop thread blocks progress, while `asyncio.to_thread()` allows heartbeats to continue.

Executed with CPython 3.13.5:

```text
3 passed in 0.17s
```

This independently reproduces the underlying concurrency mechanisms, not a live DeerFlow installation.

### Related but distinct DeerFlow follow-on

[Issue #5172](https://github.com/bytedance/deer-flow/issues/5172) described a second root cause: `get_cached_mcp_tools()` synchronously waited for initialization on the Gateway event-loop thread, preventing unrelated async work from progressing. [PR #5217](https://github.com/bytedance/deer-flow/pull/5217), merged 2026-09-12, moved synchronous agent construction off-loop via `asyncio.to_thread()` and added a heartbeat regression test. This is an event-loop blocking bug, not the cross-loop lock bug in #5060.

Current DeerFlow main at `7b16f9620dd745bf9b0fe41a0860d021af2a0749` retains `TestCrossLoopReinitialization` and uses thread-based cache coordination.

**Validation classification:** historical production issue, human engineering verification, merged regression tests, current-source audit, and independent local reproduction of the root mechanisms. The issue is fixed upstream; it is not evidence of a current DeerFlow vulnerability.

## Corroborating report not counted as a primary validation

[Anthropic Claude MCP issue #1182](https://github.com/anthropics/claude-ai-mcp/issues/1182) reports stale tool registries in an open conversation despite a live `subscriptions/listen` stream receiving `notifications/tools/list_changed`. A settings refresh can trigger `tools/list` while the already-open conversation still keeps an old tool surface. The reporter includes a 2026-11-05 server-log measurement. The client is not open source and no maintainer confirmation was found, so this is corroborating evidence, not one of the source-audited primary validations.

## Gap not covered by the pinned native tools

| Tool | What the pinned run verifies | What it does not verify in these cases |
|---|---|---|
| MCP Conformance 0.2.0 | Server-side cache hints, TTL/scope validity and wire schema | Client subscription, notification handling, descriptor-cache invalidation or Gateway re-initialization |
| MCPJam CLI 7.4.0 | Selected cache-hint checks and page-scope consistency | Whether an already-running client re-fetches `tools/list`, updates the model-visible registry or avoids stale disk-cache hits |
| RugSnare 1.8.0 | Differences between tool-catalogue snapshots | Notification delivery, session/cache invalidation, cross-loop initialization or event-loop starvation |

**Confirmed coverage gap:** lifecycle correctness between discovery and the client's/runtime's next usable tool surface. A snapshot diff can report that two catalogues differ, but does not prove that the client invalidates or refreshes the snapshot at the right moment. Server cache-hint checks do not test Gateway synchronization or event-loop responsiveness.

This category is separate from the lab's shared-Redis `cacheScope=public/private` replay test. The next coverage increment should test: (1) a change signal causing a new `tools/list`; (2) removal as well as addition/descriptor modification; (3) cache expiry/revalidation across a new session; and (4) cache re-initialization under concurrent loops without blocking the active event loop.

## Limitations and gate status

- At least two independent product use cases have been source-audited: Mistral Vibe and DeerFlow.
- The DeerFlow cross-loop mechanism has an independently executed local reproducer and merged upstream regression coverage.
- The Vibe case has a current-release upstream reproduction and an independent source audit, but no black-box run of Vibe 3.2.7 was performed here because this environment could not reach PyPI to install it.
- DeerFlow #5062 provides one human engineering validation for that product use case. Mistral maintainer confirmation remains outstanding, so the separate two-team human-review requirement is not met.
- None of this demonstrates cross-user private-data disclosure.

**Phase 0 remains OPEN / NOT GO.**
