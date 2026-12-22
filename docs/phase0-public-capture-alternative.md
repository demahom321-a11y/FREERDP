# Phase 0: consent-first public MCP capture and accepted fallback

**Decision date:** 2026-12-22  
**Phase 0 status:** OPEN / NOT GO.

## Decision

Do not contact, enumerate, subscribe to, or otherwise probe a third-party hosted MCP endpoint unless its operator has given explicit written permission for the exact read-only capture scope. A server being reachable from the public internet is not permission to test it.

For Phase 0, the project adopts the following two-path acceptance rule:

- **Path A — preferred:** a live public MCP server capture with written operator permission and an independent reproduction.
- **Path B — accepted alternative:** independent replay of two pinned, public upstream MCP reproductions in separate isolated deployments, with synthetic data and a sanitized read-only protocol trace. This is an alternative for technical reproducibility, not a substitute for evidence of production prevalence.

Path B may satisfy the Phase 0 reproducibility gate after its independent-run criteria below are met. It does not support a claim that a public hosted service, named vendor deployment, or cross-user production cache is vulnerable.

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

Use public upstream reproductions and local loopback deployments rather than probing an unowned host:

1. Pin the Mistral Vibe reproduction from [issue #1240](https://github.com/mistralai/mistral-vibe/issues/1240) and the DeerFlow cross-loop cache regression from [issue #5060 / PR #5062](https://github.com/bytedance/deer-flow/pull/5062). Record exact repository commits and retain attribution.
2. Run the reproductions in two isolated environments with loopback-only MCP transports. Use synthetic tool names, descriptions and schemas. Do not mount production credentials, real customer data, or network-facing listeners.
3. Restrict the protocol trace to read-only discovery and notification behavior: `server/discover` where applicable, `tools/list` with every page, and the authorized synthetic `notifications/tools/list_changed` / `subscriptions/listen` path. Do not execute `tools/call`.
4. Each operator emits a JSONL request/notification/response trace, environment metadata, pinned source references, and a SHA-256 manifest. Strip tokens, machine paths, usernames, and unrelated logs.
5. A reviewer who did not author the fixture independently runs the same test from a clean checkout in a separate environment. The reviewer compares the method sequence and expected assertions, not just the ZIP hash.

### Acceptance criteria for Path B

Path B satisfies the technical reproducibility portion only after all of the following are true:

- Two clean, isolated runs exist, with the second performed by an independent operator who did not author the fixture.
- Both runs reproduce the same protocol-level state transition and the expected cache-lifecycle assertion.
- Each artifact contains pinned source SHAs, environment information, a sanitized transcript and a verified SHA-256 manifest.
- The independent operator records what was reproduced and what was not. No one describes the run as a test of a vendor-hosted production service.

The project has adopted Path B as an acceptable fallback for the Phase 0 technical-reproducibility gate. The fallback is **documented but not yet satisfied**: the independent second-operator run has not been received.

## Why this alternative is justified

A public endpoint can still be a production service with real users, credentials, rate limits, and operational dependencies. Even catalog or subscription requests can create load or expose metadata. The current task does not include written operator authorization for any third-party hosted endpoint, so performing a live capture would exceed the available scope.

The alternative preserves the part the Phase 0 gate is intended to establish: another engineer can reproduce the observed MCP discovery/cache lifecycle using publicly inspectable upstream code, pinned versions, synthetic inputs, and a trace that can be independently checked. It deliberately gives up the stronger claim that the behaviour was observed on a vendor-hosted public service.

MCP's 2026-07-28 architecture describes change notifications as opt-in through `subscriptions/listen`, and notes that notification delivery is best-effort. The reproducer must therefore record whether the client actually subscribed to `toolsListChanged`; absence of a notification without an acknowledged subscription is not evidence of a client refresh defect.

Reference: [MCP 2026-07-28 architecture and notification flow](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture).

## Execution status

- [x] Consent-first boundary and live-capture allowlist documented.
- [x] Path B adopted as a fallback for technical reproducibility.
- [x] Independent-use-case evidence documented in [phase0-independent-use-cases.md](phase0-independent-use-cases.md).
- [ ] Obtain the independent second-operator replay and sanitized evidence artifact.
- [ ] If a public operator later grants written authorization, prefer Path A and retain the consent record.

Until Path B's independent replay is completed or Path A is executed under written authorization, gate 7 remains **OPEN**.
