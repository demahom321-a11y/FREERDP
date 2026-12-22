# Changelog

## 0.1.0 - 2026-12-20 (unreleased alpha)

- Added offline import of complete multi-page tools/list wire captures with request/response correlation, cursor-chain validation, duplicate-tool detection, bounded bundle loading, and per-page SHA-256 evidence.
- Added an experimental Context Transition Assurance evidence verifier and a source-pinned TypeScript SDK reconnect/cache-generation probe with an eight-case matrix and two controls.
- Added an experimental in-memory Context Epoch Fence reference model with monotonic binding epochs, ABA-resistant operation leases, atomic local cache/delivery commits, and adversarial unit tests.
- Added an experimental Context Equivalence Oracle that distinguishes credential rotation from effective authorization changes using configurable, tri-valued comparison and domain-separated HMAC fingerprints; missing facts remain indeterminate.
- Added a bounded, allowlisted Boundary Trace evidence model linking context/catalog fingerprints, safe request metadata, cache/gateway decisions, server authorization, and final-recipient outcomes without persisting credentials, raw claims, parameters, or results.
- Added a source-pinned Tasks/Events lifecycle lane against the official TypeScript SDK 2.6.0, including principal changes, stale task/subscription behavior, worker revocation and live event-policy checks.
- Added a Keycloak-backed OIDC test lane with real RS256 access tokens, discovery/JWKS verification, an A → B → A recipient-fencing scenario, active-dispatch serialization, and stale-policy rejection. The IdP and policy registry are ephemeral test fixtures, not a production identity integration.
- Added the optional `mcp-adapter` extra pinned to the latest PyPI MCP Python SDK 2.4.0, domain-separated HMAC context fingerprints, and a fail-closed `ContextFencedMCPClient` for `tools/call` and `tools/list`.
- Added an experimental SQLite-backed same-host multi-process Epoch authority and an opaque-reference delivery-intent queue with stale-epoch discard, ambiguous-dispatch suppression, and conservative stuck-dispatch reconciliation to `unknown`.
- Added a Streamable HTTP integration lane for stale in-flight response suppression, atomically ordered request-dispatch permits, MRTR callback transitions, cache bypass prevention, and blind mutating-retry suppression.
- Added an async ContextBoundDeliveryDispatcher with a renewable per-fence dispatch gate that blocks context transitions during awaited result sends and classifies lease-loss or ambiguous sends as unknown.
- Added `InvocationEpochMailbox`, a bounded process-local recipient mailbox that validates invocation ID and epoch against the durable SQLite delivery record at publication and consumption, waits for an explicit settled-`sent` notification, and rejects unknown/discarded outcomes, with a Starlette ASGI integration test.
- Added a source-based CI compatibility lane for MCP Python SDK 2.4.1 at its exact upstream commit while retaining the installable PyPI pin at 2.4.0 until the 2.4.1 distribution is published.
- Pinned the TypeScript cache probe to the exact SDK 2.6.0 release-tag commit.
- Expanded the project documentation with an explicit repository-provenance timeline, separate offline and network-capable component boundaries, experimental delivery guarantees, and clearer security and claim-integrity policies.
- Updated contributor guidance, citation metadata, package description, and roadmap status to match the current alpha implementation without implying prior MCP development or production adoption.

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
