# Changelog

## 0.1.0a1 - 2026-12-22 (unreleased alpha candidate)

- Added the Phase 0 shared-fixture private-scope control: invariant resource metadata with principal-specific private reads, plus cross-principal Redis isolation evidence.
- Added a synthetic public-variance and private-isolation comparison harness for MCP Conformance 0.2.0, MCPJam CLI 7.4.0, RugSnare 1.8.0, and the custom Cache Boundary Lab oracle.
- Hardened the experimental Redis response-cache adapter so a result without an explicit `cacheScope=public` cannot be placed in the shared public arm; added tampered-metadata and legacy-private compatibility tests.
- Restricted the synthetic comparison MCP server to IPv4/IPv6 loopback addresses and added a negative bind-address test.
- Hardened the experimental Context Epoch Fence against re-entrant context transitions during a commit callback, including nested-commit regression coverage.
- Added independently sourced MCP cache-lifecycle use-case analysis for Mistral Vibe and DeerFlow, and documented the consent-first external-capture alternative.

- Added offline import of complete multi-page tools/list wire captures with request/response correlation, cursor-chain validation, duplicate-tool detection, bounded bundle loading, and per-page SHA-256 evidence.
- Added an experimental Context Transition Assurance evidence verifier and a source-pinned TypeScript SDK reconnect/cache-generation probe with an eight-case matrix and two controls.
- Added an experimental in-memory Context Epoch Fence reference model with monotonic binding epochs, ABA-resistant operation leases, atomic local cache/delivery commits, and adversarial unit tests.

Initial public prototype of MCP Release Check.

- Introduced versioned baseline and candidate snapshot loading.
- Added capture-context comparability checks for protocol, client, transport, authorization labels, server build, and capture layer.
- Added example-based input-schema regression checks using JSON Schema Draft 2020-12.
- Added consumer-required tool removal evidence and partial-catalog safeguards.
- Added three-valued verdicts: BREAKING, NO_BREAK_FOUND, and INDETERMINATE.
- Added deterministic text, JSON, and SARIF 2.1 reports.
- Added a reusable composite GitHub Action and a smoke workflow.
- Added bounded offline parsing, duplicate-key rejection, and external schema-reference rejection.
- Added safe import of saved MCP Inspector CLI initialize/tools-list captures, provenance hashes, and pagination completeness handling.
- Added source-level server capability delta reporting and consumer/context regression cases.
- Added strict local JSON Schema reference resolution, rejection of non-standard JSON numbers, and explicit findings for non-attributable tool removals and missing consumer dependencies.
- Added a source-level competitive landscape and explicit product-boundary decision.
- Added a community Code of Conduct, maintainer CODEOWNERS entry, and CITATION.cff metadata.
- Added a passing controlled runtime comparison against mcpward 1.3.0 and CI preservation of hashed fixture evidence artifacts.
- Added protocol-version-aware validation and evidence retention for modern tools/list resultType, cacheScope, and ttlMs metadata.
- Added deterministic next-evidence requests so INDETERMINATE reports identify the smallest useful follow-up capture without performing network or runtime actions.
- Added wheel/sdist builds and metadata validation to CI; the validator is pinned to Twine 7 for Core Metadata 2.5 compatibility.
- Separated original capture time from local import time in Inspector provenance and preserved server-provided instructions as an independently analyzed surface.
- Expanded the CI matrix to Python 3.14 and 3.15, pinned GitHub Actions to immutable commit SHAs, added sdist/wheel and Twine checks, and made INDETERMINATE the default release-gate policy.

This is an experimental alpha. Snapshot format and finding semantics may change before 1.0. The release has not been published to PyPI and no Git tag has been created.

- The Inspector integration fixture now exercises modern server/discover negotiation and records the actual client identity/capabilities advertised by the Inspector CLI.
