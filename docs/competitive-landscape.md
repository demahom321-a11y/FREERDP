# Competitive landscape and product boundary

**Research snapshot: 2026-12-20.** This is a source-level feature audit plus one controlled runtime comparison against mcpward 1.3.0 on a deterministic local fixture. It is not a benchmark of every competitor or a public-server evaluation. Product behavior and upstream repositories can change; re-check the linked sources before publishing comparison claims.

## Closest projects

| Project | Verified capability | Relationship to MCP Release Check |
|---|---|---|
| [mcpward by TsvetanG2](https://github.com/TsvetanG2/mcpward) | Black-box MCP server capture, baseline lockfile, drift classification, schema and description changes, output sampling, security checks, behavioral suites, latency budgets, JUnit/SARIF. Its current package manifest identifies 1.3.0 and Node.js 22+. | The closest direct competitor. Do not rebuild its scanner, schema-diff engine, security rules, or baseline command. Its drift check emits an authorization-context warning when both fingerprints differ, then continues to diff the captured surfaces. MCP Release Check's proposed distinction is a release-attribution gate across protocol, client, transport, authorization and capture context, plus consumer-specific evidence. |
| [Official MCP Inspector](https://github.com/modelcontextprotocol/inspector) | Web, CLI and TUI clients; CLI JSON output for initialize and tools/list; protocol-era selection; schema portability checks with strict mode. | Use it as the trusted capture adapter. It is a developer inspector and capture client, not the consumer-specific release verdict engine described here. |
| [Official MCP Conformance](https://github.com/modelcontextprotocol/conformance) | Scenario-based client/server tests; supports dated protocol revisions including 2025-11-25 and 2026-07-28; captures protocol interactions and validates wire JSON Schema by negotiated revision. | Use it for protocol conformance. It is complementary to snapshot-to-snapshot release impact analysis. |
| [subsumes](https://pypi.org/project/subsumes/) | JSON Schema language inclusion for Python, returning Yes, No with a counterexample, or Unknown. Its current PyPI description marks it beta and requires Python 3.12+. | A promising optional schema-inclusion oracle, not a replacement for capture-context comparability or consumer evidence. Defer integration until compatibility, supported dialects and deterministic behavior are tested. |
| [methodify/mcpward](https://github.com/methodify/mcpward) | Rust auth-first MCP resource-server middleware for OAuth 2.1, authorization and downstream OBO. | Similar name, different product category. It is not the drift-testing competitor. |

## Direct source observations

### mcpward

The src/checks/drift.ts implementation:
1. loads the baseline;
2. captures the current surface;
3. compares authorization fingerprints;
4. adds a warning on fingerprint mismatch;
5. continues to call diffSurfaces(baseline, current).

Its surface capture records protocol version, server capabilities, tools, server identity/version, target identity, auth fingerprint and environment metadata. The current ServerSurface does not model an equivalent client SDK capability/version tuple to the one this project records.

This means mcpward already addresses baseline drift and auth-scope awareness, but its current auth mismatch behavior is advisory, not a hard comparability gate. MCP Release Check must not claim uniqueness for detecting auth mismatch; the distinction is what the system does with that mismatch.

Sources:
- [mcpward drift check](https://github.com/TsvetanG2/mcpward/blob/main/src/checks/drift.ts)
- [mcpward surface capture](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/capture.ts)
- [mcpward surface types](https://github.com/TsvetanG2/mcpward/blob/main/src/surface/types.ts)
- [mcpward schema/drift rules](https://github.com/TsvetanG2/mcpward/blob/main/docs/rules.md)

### MCP Inspector and Conformance

Inspector is now more than a browser debugger: its CLI supports protocol-era legacy/auto/modern, initialize, tools/list, JSON output, and a strict schema portability gate. It should be reused rather than duplicated.

The official conformance framework covers clients and servers, version-scoped suites, protocol message capture, and wire-schema checks. It is not a consumer release baseline comparator. The product should integrate with, not compete with, these upstream test suites.

Sources:
- [Inspector CLI](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md)
- [Inspector protocol configuration](https://github.com/modelcontextprotocol/inspector/blob/main/docs/mcp-server-configuration.md)
- [Conformance framework](https://github.com/modelcontextprotocol/conformance)
- [Conformance SDK integration](https://github.com/modelcontextprotocol/conformance/blob/main/SDK_INTEGRATION.md)

## Product decision

**Conditional GO for a narrowly defined evidence gate; NO-GO for a second generic MCP drift scanner.**

MCP Release Check should do four things well:
1. import a saved Inspector capture without executing servers itself;
2. preserve the source artifact digests and capture context;
3. gate release attribution when the context is not comparable;
4. evaluate declared consumer dependencies and concrete input examples with reproducible evidence.

It should not add general MCP security scanning, arbitrary live tool execution, a competing protocol conformance suite, or its own schema engine.

## Required empirical proof

Before describing the project as superior or uniquely useful, maintainers must:
- run the same paired snapshots through MCP Release Check and mcpward;
- demonstrate at least one context mismatch where mcpward warns and continues diffing while MCP Release Check returns INDETERMINATE;
- demonstrate a matched-context consumer input regression with a concrete rejected instance;
- test pagination truncation and unknown protocol revisions;
- record actual false positives/false negatives and versions/commits used.

The source-level audit above is not a substitute for these executable comparisons.


## Controlled runtime comparison result

On 2026-12-20, the GitHub Actions Inspector E2E job ran MCP Release Check and mcpward 1.3.0 against the same deterministic local stdio fixture (run [50634675154](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/50634675154)).

With matching protocol/client/transport/auth context, MCP Release Check reported the known input regression as BREAKING. With a different authorization fingerprint, it returned INDETERMINATE and retained the observed schema regression as a warning. mcpward 1.3.0 emitted its auth-context warning and continued the surface diff, reporting the schema change as a failure. The harness asserts the respective rule IDs and statuses.

This establishes the hypothesized verdict-policy distinction for one controlled case only. The fixture is not a public server, and the run does not measure performance, broad accuracy, false-positive rates, or overall product superiority. Re-run the harness and inspect the uploaded evidence artifact before using this result in external product claims.

## Context-transition assurance: a narrow evidence gap

The official TypeScript SDK implements client response caching, including server-identity and principal partitions. This project does not reimplement that cache. The TypeScript SDK also has an open coordinator-level report, [issue #3075](https://github.com/modelcontextprotocol/typescript-sdk/issues/3075), describing pre-reset generation tokens being accepted after resetForReconnect(). The issue author reports an eight-case matrix and explicitly limits the evidence to the cache-coordinator boundary rather than a full transport reconnect.

MCP Release Check's experimental lab pins the official TypeScript SDK source at commit be37b5cdb5842d3ba256162956489f1fdc06ab3a (client package 2.6.0), re-runs the matrix, adds explicit positive/negative controls, hashes the source and harness, and validates the emitted evidence offline. This is an independent reproducibility and evidence-packaging exercise, not a claim of novelty over the upstream issue and not a vulnerability-prevalence study.

The residual gap under investigation is broader than that one cache race: whether clients, caches, tool catalogs, and server authorization remain coherent across effective authorization-context changes and connection transitions. The official conformance suite remains the authority for normative protocol tests; the lab targets stateful client behavior and transition schedules that a single request/response conformance vector does not necessarily cover.


## Context Epoch Fence: related work and contribution boundary

Context-aware cache partitioning already exists. Microsoft's [MCP caching tutorial](https://github.com/microsoft/mcp-for-beginners/blob/40306c75de1246bba17e5876abf37453b1b94637/04-PracticalImplementation/caching/README.md) defines issuer, subject, tenant, audience, scopes, credential identity, and policy revision, and derives an authorization-context partition. The TypeScript SDK's [authEpoch implementation](https://github.com/modelcontextprotocol/typescript-sdk/blob/be37b5cdb5842d3ba256162956489f1fdc06ab3a/packages/client/src/client/authEpoch.ts) tracks access-token string changes for a narrower cached-result path. A separate [Jelly MCP Events plan](https://github.com/dctanner/jelly/blob/main/plans/mcp-events.md) proposes fencing in-flight events by connection/subscription generation after pause, edit, or removal; it is a proposal, not a verified shipped implementation.

The new ContextEpochFence module does not claim to invent epochs, fencing tokens, cache partitioning, or stale-response invalidation. It packages a testable reference contract around four MCP-relevant axes (authorization context, server identity, protocol revision, tool catalog) and one local linearization point that covers both cache writes and result-delivery enqueue. Its specific candidate value is the combined binding, monotonic ABA handling, and executable fail-closed semantics. That value still needs adapter integration and independent review before any novelty or security claim.

A stale mutation result is an unknown external outcome, not proof that no effect occurred. The model therefore never retries, rolls back, or claims exactly-once execution. It only refuses stale local commits; callers must reconcile a possibly completed effect using a stable provider idempotency key or authoritative read-back.
