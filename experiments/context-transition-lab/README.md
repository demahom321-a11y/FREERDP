# Context Transition Assurance Lab

**Status: experimental research harness.** This is an additive test lane for MCP Release Check, not a production proxy, cache implementation, OAuth provider, or general security scanner.

## First scenario: reconnect stale-write

The probe targets the response-cache coordinator in the official TypeScript MCP client. The SDK's resetForReconnect() clears the per-key eviction-generation map. captureGeneration() can therefore return 0 before and after the reset, while write() accepts an old 0 token and derives its storage partition from the current server identity.

The upstream report is [typescript-sdk issue #3075](https://github.com/modelcontextprotocol/typescript-sdk/issues/3075). Its author supplied a deterministic eight-case coordinator-level reproduction and explicitly noted that it was not an end-to-end transport reproduction. This lab independently re-runs the behavior against the pinned source commit below; it does not claim to have discovered the issue.

- SDK repository: https://github.com/modelcontextprotocol/typescript-sdk
- Pinned source commit: fae78de4b96fac9a5999e8dbbaf089750e60461f
- Package version at that commit: @modelcontextprotocol/client 2.6.0
- Source under test: packages/client/src/client/responseCache.ts

## Matrix and controls

The probe crosses:

- cacheScope: private and public;
- reconnect identity: same server identity and changed server identity;
- ordering: stale pre-reset write alone, or a fresh post-reset write followed by the stale write.

That gives eight cases. Two controls are required before the run is considered complete:

1. A write captured after reset must be readable.
2. An ordinary explicit cache invalidation must advance the generation and block a stale write captured before that invalidation.

The emitted bundle includes SHA-256 digests for the SDK source and this harness. mcp-release-check verify-context-transition can recompute both when given the checkout root.

## Run

The reproducible CI workflow performs a pinned checkout and runs the harness inside the official SDK's Vitest workspace. It does not connect to a remote MCP server and uses only the SDK in-memory response store.

After downloading the CI artifact:

    mcp-release-check verify-context-transition context-transition-run.json --source-root . --format json --output context-transition-verdict.json

Exit codes:

- 0: no stale value was observed in the complete scenario matrix;
- 1: a stale value was observed after reconnect;
- 2: malformed, incomplete, unverified-required, or otherwise indeterminate evidence.

Omitting --source-root leaves source hashes as declared metadata rather than recomputed provenance.

## What this proves, and what it does not

An OBSERVED_VIOLATION means the pinned internal cache coordinator returned a stale pre-reset value in the tested matrix. It does not by itself prove a cross-principal disclosure, a production exploit, a wire-level failure, or prevalence across MCP clients. The changed-server-identity cases show a stale value becoming readable in the new identity's cache namespace; a full application-level authorization test is still needed before making a security-impact claim.

The next research gate is an end-to-end client/transport reproduction, followed by a comparable Python SDK adapter and authorization-context transition scenarios. Those extensions are not yet implemented.
