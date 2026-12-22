# Phase 0 validation record

**Snapshot date:** 2026-12-22  
**Product scope under evaluation:** MCP Cache Boundary Lab experiments, kept separate from the current MCP Release Check identity on main.  
**Status:** Evidence-backed problem signals exist; Phase 0 is not complete.

## 1. Independent ecosystem use cases

The following public reports describe stale MCP tool-catalog behavior in three different client products. They are useful evidence that tool-list freshness and invalidation are real operational concerns. They are not proof that all three products share one root cause, and they are not evidence of a false-public data disclosure.

| Product / team | Public evidence | Reported behavior | Evidence status |
|---|---|---|---|
| Mistral Vibe | [mistralai/mistral-vibe#1240](https://github.com/mistralai/mistral-vibe/issues/1240) | A Vibe 3.2.7 report dated 2026-12-20 says a live server added hundreds of tools and emitted tools/list_changed, while the client continued to expose only the initial router tools. Earlier comments describe a separate remote HTTP connector retaining its first tool snapshot until reconnect. | Open report with multiple reporters and reproduction details; no maintainer confirmation recorded in this project. |
| OpenAI Codex | [openai/codex#33266](https://github.com/openai/codex/issues/33266) | A deferred MCP tool catalog did not refetch tools/list after tools/list_changed, leaving newly available tools absent from tool_search. A separate comment reports a related behavior after dynamically attaching a Terraform server through Docker Sandbox and Streamable HTTP. | Open report with detailed protocol sequence and cross-transport observations. A community contributor also published a local fix and regression tests in a fork; this is not evidence that the fix is merged upstream. |
| Anthropic Claude Desktop / claude.ai | [anthropics/claude-ai-mcp#1182](https://github.com/anthropics/claude-ai-mcp/issues/1182) | Remote custom connectors were reported to keep a stale model-facing tool catalog despite an active subscriptions/listen stream receiving tools/list_changed. Follow-up comments from other reporters include repeated stream measurements, stale schemas, and a stateful server case involving multiple MCP sessions in one conversation. | Open report with several independent reporters and server-side logs; no maintainer confirmation recorded in this project. |

### Historical evidence not counted as a current open case

[ByteDance DeerFlow #5060](https://github.com/bytedance/deer-flow/issues/5060) described MCP cache re-initialization failing after an event-loop transition. GitHub now marks that issue closed as completed (2026-09-04). It may be retained as a historical regression fixture, but it is not counted as an unresolved current use case without a fresh reproduction on the current release.

## 2. Outreach record

| Team | Channel used | State as of 2026-12-22 | What is still needed |
|---|---|---|---|
| Mistral Vibe | Email to support@mistral.ai, linking issue #1240 | Sent. Mistral's AI support assistant said it would forward the note for review. No human maintainer response is recorded. | A maintainer response confirming intended stdio and remote-HTTP behavior, or a pointer to the owned regression test. |
| OpenAI Codex | Public comment on issue #33266 | Published from the project GitHub identity. No maintainer response recorded yet. | Maintainer guidance on notification-driven refresh, deferred index publication, and stateless HTTP boundaries. |
| Anthropic MCP connectors | Email to support@anthropic.com, linking issue #1182 | Sent. Anthropic's AI support assistant explicitly said it could not route feedback to engineering. It supplied public Claude Code documentation, but did not confirm semantics for claude.ai remote custom connectors. No human engineering response is recorded. | A maintainer response for claude.ai/Desktop remote connectors, especially model-facing inventory refresh and session boundaries. |

The support contact channels were used only to request routing to the relevant engineering maintainers. No customer information, credentials, or live-system access was requested. Automated support responses do not count as maintainer validation. Anthropic's response documents Claude Code behavior only: interactive sessions refetch after list_changed; non-interactive mode and the Agent SDK refresh the tool list; the notification stream is reopened after closure; and deferred tool search retains the conversation's initial tool inventory. The same response explicitly does not establish behavior for claude.ai remote custom connectors or ttlMs.

## 3. False-public hypothesis and PoC status

SEP-2549 defines the meaning of public and private cache scopes:

- A public result may be stored and served by a shared cache to any user; this is safe only when the response is interchangeable across authorization contexts.
- A private result must not be shared across different authorization contexts by a shared cache.
- cacheScope is a server-provided cacheability classification, not an authorization check or a substitute for gateway access control.

Reference: [SEP-2549: TTL for list results](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/seps/2549-TTL-for-list-results.md).

A local-only PoC is included in this branch:

- Domain-separated HMAC fingerprints are used for server identity, request, comparison window, verified principal, response, and page-chain identity.
- The oracle compares only like-for-like requests made under distinct verified principals.
- It reports public response variance without writing raw identities, request parameters, or response bodies into the report.
- A deterministic simulator demonstrates why a wrongly public-labelled tenant-specific result can cross a shared-cache key, while a private partition prevents that cross-tenant hit.
- Pagination-chain identity is bound to the server, method, parameters, principal, and comparison window to avoid merging unrelated chains.

**PoC validation:** 15 focused oracle tests passed locally. A new integration probe now adapts actual Python SDK cacheable results and drives the SDK's real ClientResponseCache with two principal partitions. The probe pins the published Python SDK release to 2.4.0, whose response-cache source exposes CacheConfig, ResponseCacheStore, and ClientResponseCache. Its latest CI execution must pass on the final PR head before this adapter is accepted.

**Evidence boundary:** all false-public tenants and response contents in the PoC are synthetic. No real MCP server has yet been shown to emit a user-specific response with cacheScope=public, and no production gateway has been shown to serve one principal's cached response to another. The PoC demonstrates the test mechanism and the cache-key failure mode, not a vulnerability in a named product.

## 4. Adapter / implementation status

- PR #7 contains a source-pinned experiment against the TypeScript SDK response-cache coordinator and an in-memory store. It is coordinator-level evidence, not a full Streamable HTTP or application-authorization reproduction.
- PR #21 exercises a pinned Python MCP client through a narrow Conformance tools_call scenario. Its 2/2 checks do not prove a cache adapter or the full Conformance surface.
- PR #22 adds the false-public oracle, a synthetic shared-cache simulator, and an adapter from real Python SDK Pydantic results into redacted observations.
- PR #22's new integration tests exercise the official Python SDK ClientResponseCache and InMemoryResponseCacheStore, including explicit public sharing, default partition isolation, private isolation, TTL zero, and notification invalidation of an in-flight write. This is a real SDK coordinator test, but not a production Redis/gateway adapter.
- No production-like adapter has yet connected trusted authorization-context identity, a persistent/shared deployment store, the cache oracle, and a real gateway end to end.

## 5. Competitive scope check

This project should complement, not recreate, established MCP testing tools.

| Project | Publicly documented strength | Boundary of the proposed Cache Boundary Lab check |
|---|---|---|
| [MCP Conformance](https://github.com/modelcontextprotocol/conformance) | Official client/server protocol conformance, protocol-revision selection, auth suites, captured protocol interactions, and scenarios including dynamic tools and list-changed behavior. | The reviewed public suite documentation does not describe a dedicated multi-principal oracle that compares one cacheable response across verified authorization contexts and then checks shared-cache partition behavior. |
| [MCPJam Inspector](https://github.com/MCPJam/inspector) | Broad inspection, JSON-RPC traces, OAuth debugging, pagination and list_changed coverage, cross-client evaluations, and CI/CD integration. | Its documented feature set overlaps strongly with protocol testing and observability. The narrow public/private cross-principal cache-variance oracle is not listed as a built-in feature in the documentation reviewed. Custom extensions may still be possible. |
| [RugSnare](https://github.com/Paraphern/rugsnare) | Pins MCP tool names, descriptions, and input schemas, detects contract drift, and gates changes in CI. | Focuses on tool-contract integrity and release drift, not runtime response caching, authorization-context partitioning, or public/private response variance. |

### Proposed differentiation

The defensible product boundary is not another generic MCP conformance suite or tool-description differ. It is an evidence-producing lab for:

1. whether a result labelled public is actually invariant across verified authorization contexts;
2. whether a shared cache can return an entry written under one principal to another principal;
3. whether private partitions, context transitions, notification invalidation, cursor chains, and TTL behavior preserve the declared boundary.

These checks should consume traces or SDK/gateway adapters from the existing ecosystem tools wherever possible.

## 6. Phase 0 exit gates

| Required gate | Current state | Acceptance evidence still needed |
|---|---|---|
| Contact three teams operating MCP clients, SDKs, or gateways | Outreach initiated to three teams: Mistral, OpenAI, Anthropic. | At least one substantive maintainer response or independent technical review from each target; sent mail alone is not enough. |
| Document at least two independent use cases | Three public issue threads from different products, with multiple reporters in some threads. | Confirm two cases directly with the reporters or maintainers and record exact versions, transports, and reproduction evidence. |
| Reproduce stale-cache write and false-public behavior | Stale-write coordinator experiment exists in PR #7. False-public oracle and shared-cache simulator exist in PR #22. | Extend to a real SDK store/gateway fixture; retain controls and source-pinned artifacts. False-public remains synthetic until then. |
| Try an adapter on a real application or controlled fork | PR #22 now exercises the pinned official Python SDK cache coordinator and its ResponseCacheStore contract in integration tests. | Validate that test on the current CI head, then add a persistent-store or gateway-backed adapter and obtain external maintainer review. |
| Compare Conformance, MCPJam, and RugSnare | Initial feature-boundary comparison recorded above. | Pin exact versions and run a controlled comparison with raw outputs; document which checks are native, custom, or unsupported. |

**Decision:** Phase 0 remains open. The evidence supports continued engineering validation, but it does not yet justify a public 1.0 claim, a production-security claim, or a claim that false-public leakage has been observed in a real deployment.
