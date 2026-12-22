# Phase 0: consent-first public MCP capture and accepted fallback

**Decision date:** 2026-12-22  
**Phase 0 status:** OPEN / NOT GO.

## Decision

Do not contact, enumerate, subscribe to, or otherwise probe a third-party hosted MCP endpoint unless its operator has given explicit written permission for the exact read-only capture scope. A server being reachable from the public internet is not permission to test it.

For Phase 0, the project adopts the following two-path acceptance rule:

- **Path A — preferred:** a live public MCP server capture with written operator permission and an independent reproduction.
- **Path B — accepted alternative:** use independently published reproductions from two public upstream MCP projects, source-audit both implementations, and independently replay the underlying concurrency mechanism in a local synthetic test. This is an alternative for technical reproducibility, not a substitute for evidence of production prevalence.

Path B is adopted as the project's accepted alternative to contacting an unowned public endpoint. The evidence already assembled satisfies this technical-reproducibility alternative: Mistral Vibe's upstream live reproduction/current-release confirmation and source audit, plus DeerFlow's maintainer-verified merged regression tests, current-source audit, and our local root-mechanism reproduction. It does not support a claim that a public hosted service, named vendor deployment, or cross-user production cache is vulnerable.

## Path A: live public server with written permission

Before sending any MCP request, retain written authorization that identifies:

1. The server operator and endpoint.
2. The exact test window and source environment.
3. Allowed methods and transports.
4. Whether a long-lived `subscriptions/listen` stream is permitted.
5. The response-data handling and retention rules.

The default read-only capture allowlist is:

- `server/discover` (where supported by the negotiated protocol).
- `tools/list`, including all pages and cursors.
- `subscriptions/listen` only when the operator explicitly authorizes it and the client requests only `toolsListChanged`.
- `resources/list` and `resources/read` only for operator-designated public, non-sensitive resources.

Do not call tools, mutate configuration, attempt authentication bypass, create additional principals, compare user-specific responses, or test a shared cache across users. Redact bearer tokens, cookies, account identifiers, private resource content, and transport credentials before saving evidence.

The capture record must include the authorization reference, UTC timestamps, protocol revision, client/server versions, transport, pagination completeness, method sequence, sanitized response/schema hashes, capture-tool version, and a SHA-256 manifest. An independent reviewer must reproduce the capture or verify the sanitized transcript.

## Path B: accepted alternative when live-server permission is unavailable

Use public upstream reproductions and independent local verification rather than probing an unowned host:

1. Pin the Mistral Vibe reproduction from [issue #1240](https://github.com/mistralai/mistral-vibe/issues/1240) and the DeerFlow cross-loop cache regression from [issue #5060 / PR #5062](https://github.com/bytedance/deer-flow/pull/5062). Record exact repository commits and retain attribution.
2. Independently audit each upstream source path and distinguish the root causes: Vibe's stale client descriptor/discovery cache versus DeerFlow's cross-loop cache-initialization lock.
3. Re-run the underlying DeerFlow concurrency mechanism locally with synthetic state and no network access. The retained test file `experiments/independent_use_cases/test_deerflow_lifecycle_repros.py` reproduces the legacy different-event-loop failure and verifies loop-local coordination and off-loop waiting controls (3/3 tests passed on CPython 3.13.5).
4. Retain the upstream versions, commit SHAs, file/blob references, local test output, and this analysis in [phase0-independent-use-cases.md](phase0-independent-use-cases.md).

### Acceptance criteria for Path B

The accepted alternative is satisfied for the Phase 0 *technical reproducibility* gate when all are true:

- Two independent upstream codebases and their public reproduction/fix histories are pinned and source-audited.
- At least one case has independent upstream maintainer/fix validation and a merged regression test that distinguishes the broken and fixed behaviour.
- The second case has a public, reproducible protocol report and a current-source audit; any limitation in black-box validation is stated.
- The root mechanism is independently replayed locally with synthetic data, deterministic assertions and retained test output.
- The final report explicitly limits the conclusion to cache/discovery lifecycle correctness and does not infer a production data leak or ecosystem-wide prevalence.

**These criteria are met by the evidence recorded on 2026-12-22.** DeerFlow #5062 provides the merged maintainer-verified regression history; the Mistral Vibe #1240 report includes a stdio reproduction and a 2026-12-20 current-release re-confirmation, with the current public source audited; our local cross-loop and event-loop controls passed 3/3 tests.

## Why this alternative is justified

A public endpoint can still be a production service with real users, credentials, rate limits, and operational dependencies. Even catalog or subscription requests can create load or expose metadata. The current task does not include written operator authorization for any third-party hosted endpoint, so performing a live capture would exceed the available scope.

The alternative preserves the part the Phase 0 gate is intended to establish: another engineer can reproduce the observed MCP discovery/cache lifecycle using publicly inspectable upstream code, pinned versions, synthetic inputs, and a trace that can be independently checked. It deliberately gives up the stronger claim that the behaviour was observed on a vendor-hosted public service.

MCP's 2026-07-28 architecture describes change notifications as opt-in through `subscriptions/listen`, and notes that notification delivery is best-effort. The reproducer must therefore record whether the client actually subscribed to `toolsListChanged`; absence of a notification without an acknowledged subscription is not evidence of a client refresh defect.

Reference: [MCP 2026-07-28 architecture and notification flow](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture).

## Execution status

- [x] Consent-first boundary and live-capture allowlist documented.
- [x] Path B adopted as the accepted alternative for the Phase 0 technical-reproducibility gate.
- [x] Two independent upstream product cases, source audits and distinct root causes documented in [phase0-independent-use-cases.md](phase0-independent-use-cases.md).
- [x] Local DeerFlow root-mechanism replay retained; 3/3 tests passed.
- [ ] If a public operator later grants written authorization, Path A may be run as additional external deployment evidence, but it is not required by the accepted alternative.

The Path B acceptance criteria above are met by the pinned Mistral Vibe and DeerFlow evidence, their source audits, and the retained local synthetic reproducer. Stage 7's technical-reproducibility gate is therefore **COMPLETE via Path B**. Path A remains optional additional evidence and may be used only after written operator authorization. Phase 0 itself remains **OPEN / NOT GO** because the separate two-team human engineering review and final release-security gates are still outstanding.
