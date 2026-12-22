# Roadmap

MCP Release Check is an early Alpha. This roadmap is an engineering plan, not a claim that the listed milestones have been completed.

## 0.1.x Alpha: establish a safe evidence core

- [x] Versioned local snapshot format.
- [x] Deterministic three-valued comparison.
- [x] Context comparability checks.
- [x] Consumer-required tool and example-input evidence.
- [x] JSON, text, and SARIF reports.
- [x] Local import of saved MCP Inspector CLI captures.
- [x] Source artifact hashes and pagination completeness handling.
- [x] Unit regression coverage for context mismatches and evidence gaps.
- [x] Deterministic next-evidence requests for known context blockers and evidence gaps, serialized in text, JSON, and SARIF reports.
- [x] Composite GitHub Action with a tested smoke workflow.
- [x] End-to-end capture/import/verdict test using the official MCP Inspector CLI and a deterministic local stdio fixture.
- [ ] Execute on a real public MCP server using a reviewed read-only context.
- [ ] Validate the capture procedure with an independent maintainer.
- [x] Run a pinned mcpward 1.3.0 comparison on the deterministic local fixture; result and limits are documented in benchmark-protocol.md.
- [ ] Reproduce the comparison on a public third-party MCP server with an independently reviewed capture.

## Experimental research lane: context transitions

- [x] Define a bounded context-transition evidence bundle and offline verifier.
- [x] Add an eight-case TypeScript SDK reconnect/cache-generation probe with fresh-write and explicit-invalidation controls.
- [ ] Reproduce the behavior through an end-to-end Streamable HTTP client connection.
- [x] Add the optional Python SDK adapter with a fail-closed allowlist for 2.4.0/2.4.1; keep the installable PyPI extra on 2.4.0 until 2.4.1 is published, and validate the exact 2.4.1 source tag in CI. Disable SDK cache while middleware is the enforcement point.
- [x] Bind host-supplied HMAC context fingerprints into each in-flight operation lease; keep token parsing and policy derivation outside the adapter.
- [ ] Compare results with official SDK regression coverage and upstream maintainer feedback before claiming a general security issue.

This lane is experimental and does not change the existing snapshot comparator's release verdict. Coordinator-level cache observations are not automatically classified as cross-principal disclosure.
- [x] Add an in-memory Context Epoch Fence reference model for authorization, server, protocol, and tool-catalog transitions; test ABA, stale cache/delivery release, and atomic local commit.
- [x] Add a durable same-host multi-process SQLite fence authority and opaque-reference delivery-intent queue.
- [x] Add an experimental `ContextBoundDeliveryDispatcher` that consumes the durable queue, renews a per-fence gate during awaited sends, blocks concurrent context transitions, and classifies ambiguous sends as `unknown`.
- [x] Add an experimental Starlette ASGI recipient mailbox that validates invocation ID and epoch at publication and consumption against the same SQLite authority; tests use synthetic trusted-context middleware, not a production identity provider.
- [ ] Validate invocation-context derivation and epoch transitions with a real authorization provider and production host middleware.
- [ ] Add a multi-host fence authority backed by a service with documented linearizable transactions.
- [x] Add a pinned Python SDK client adapter and local Streamable HTTP integration tests for pre-dispatch and in-flight response fencing.
- [ ] Validate the provisional SDK middleware integration against independent SDK releases and a real authorization provider.
- [x] Treat stale mutating outcomes as unknown and block a second ambiguous send; require caller reconciliation, never blind retry.
- [x] Add a deterministic Context Equivalence Oracle that distinguishes credential rotation from changes to tenant, audience, effective permissions, roles, and policy revision; validate it against verified OIDC claims.
- [x] Add a bounded Boundary Trace model linking authorization context, catalog/schema, request metadata, cache/gateway decision, server authorization, and recipient outcome without retaining raw credentials or claims.
- [x] Run context-transition scenarios against real Python, TypeScript, and Rust SDK clients, with the same server fixture and context transition script.
- [x] Add an experimental SQLite TaskStore adapter against the pinned official TypeScript SDK interface, with independent worker-process restart, principal-isolation, input-update race, and TTL probes; this establishes same-host persistence only, not a production worker scheduler or multi-host guarantees.
- [x] Add a test-only worker lease/fencing extension with atomic claims, non-resurrectable heartbeat renewal, stale-worker write rejection, cancellation invalidation, SIGKILL recovery, and legacy SQLite schema migration; external side-effect fencing and multi-host consistency remain open.

The pinned TypeScript SDK coordinator probe runs as a CI job alongside the Python matrix and Inspector end-to-end checks. The Python adapter lane separately validates the 2.4.1 upstream source tag; PyPI distribution pinning remains gated on publication of that version.

## 0.2: make the evidence reproducible

- [ ] Define a signed or externally archived capture bundle format; never store credentials.
- [x] Support multi-page tools/list catalogs only when every page is present and provenance is retained, through an offline JSON-RPC page-chain importer with per-page SHA-256 evidence.
- [ ] Add a provenance verifier for source artifact hashes and capture metadata.
- [ ] Add an optional schema-language inclusion oracle after measuring supported dialect behavior and determinism.
- [ ] Add rule-level false-positive and false-negative fixtures drawn from reviewed real repositories.
- [ ] Add a fixture-server end-to-end harness covering legacy and modern protocol eras.

## 0.3: improve ecosystem integration

- [ ] Add tested import adapters for additional established MCP capture tools only when their provenance can be preserved.
- [ ] Produce a maintained machine-readable protocol-version registry with clear update policy.
- [ ] Document consumer-profile generation and evidence quality.
- [ ] Obtain independent maintainer feedback and external pull requests.

## 1.0: release gate

A 1.0 release requires all of the following:

1. Stable snapshot and report schemas with documented compatibility guarantees.
2. Successful CI and distribution-build checks on the supported Python matrix.
3. At least one public-server capture reproducible by another maintainer.
4. A controlled, published competitor comparison with pinned versions and raw outputs.
5. A reviewed security model and no unresolved high-severity issues.
6. Evidence that an external maintainer or team used the tool to make a real release decision.

A green unit-test suite alone is not sufficient evidence for 1.0.
