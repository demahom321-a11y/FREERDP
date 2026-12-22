# Phase 0 validation record

**Snapshot date:** 2026-12-22  
**Product scope under evaluation:** MCP Cache Boundary Lab experiments, kept separate from the current MCP Release Check identity on main.  
**Status:** Three independent client-side use cases are documented; the official Python SDK has passed in-memory and Redis-backed cache integration tests. A further test now characterizes cross-client stale-write resurrection over a shared Redis store and is awaiting CI. Phase 0 remains open because there is no maintainer validation from the target teams, no real server response mislabelled public, and no production gateway review.

## 1. Independent ecosystem use cases

The following public reports describe stale MCP tool-catalog behavior in three different client products. They are useful evidence that tool-list freshness and invalidation are real operational concerns. They are not proof that all three products share one root cause, and they are not evidence of a false-public data disclosure.

| Product / team | Public evidence | Reported behavior | Evidence status |
|---|---|---|---|
| Mistral Vibe | [mistralai/mistral-vibe#1240](https://github.com/mistralai/mistral-vibe/issues/1240) | A Vibe 3.2.7 report dated 2026-12-20 says a live server exposed 740 instance tools and emitted tools/list_changed, while the client continued to expose only the 5 router tools. The reporter says the notification arrived but was ignored. Separate reports also describe remote HTTP connector catalogs remaining stale until disconnect/reconnect. | Open report with multiple reporters and reproduction details; no maintainer confirmation recorded in this project. |
| OpenAI Codex | [openai/codex#33266](https://github.com/openai/codex/issues/33266) | A confirmed Codex CLI 0.149.1 report describes tools/list not being refetched after tools/list_changed, leaving the model-facing inventory stale. A separate reproduction reports the same deferred-catalog behavior after dynamically attaching Terraform through Docker Sandbox and Streamable HTTP. A community contributor published a source-level fix and regression fixture in a fork. | Open report with detailed protocol sequence and cross-transport observations. A community contributor also published a local fix and regression tests in a fork; this is not evidence that the fix is merged upstream. |
| Anthropic Claude Desktop / claude.ai | [anthropics/claude-ai-mcp#1182](https://github.com/anthropics/claude-ai-mcp/issues/1182) | Remote custom connectors were reported to keep a stale model-facing tool catalog despite active subscriptions/listen streams receiving tools/list_changed. One six-day measurement reports 191 streams receiving the notification with no notification-triggered tools/list refetch; another reporter measured mixed old/new schemas in an open conversation and a different tool catalog in a new conversation. A separate stateful-server report observed more than one MCP session within one chat. | Open report with several independent reporters and server-side logs; no maintainer confirmation recorded in this project. |

### Historical evidence not counted as a current open case

[ByteDance DeerFlow #5060](https://github.com/bytedance/deer-flow/issues/5060) described MCP cache re-initialization failing after an event-loop transition. GitHub now marks that issue closed as completed (2026-09-04). It may be retained as a historical regression fixture, but it is not counted as an unresolved current use case without a fresh reproduction on the current release.

## 2. Outreach record

| Team | Channel used | State as of 2026-12-22 | What is still needed |
|---|---|---|---|
| Mistral Vibe | Email to support@mistral.ai, linking issue #1240 | Sent. Mistral's AI support assistant said it would forward the note for review. No human maintainer response is recorded. | A maintainer response confirming intended stdio and remote-HTTP behavior, or a pointer to the owned regression test. |
| OpenAI Codex | Public comment on issue #33266 | Published from the project GitHub identity. No maintainer response recorded yet. | Maintainer guidance on notification-driven refresh, deferred index publication, and stateless HTTP boundaries. |
| Anthropic MCP connectors | Email to support@anthropic.com, linking issue #1182 | Sent. Anthropic's AI support assistant explicitly said it could not route feedback to engineering. It supplied public Claude Code documentation, but did not confirm semantics for claude.ai remote custom connectors. No human engineering response is recorded. | A maintainer response for claude.ai/Desktop remote connectors, especially model-facing inventory refresh and session boundaries. |

### Recommended external teams, ranked by technical fit

This ranking is based on the public reproduction quality and relevance to the proposed test boundaries, not on any assumption that a company has agreed to collaborate.

1. **Mistral Vibe** — highest immediate validation value. The current-release report (Vibe 3.2.7, 2026-12-20) distinguishes an arriving-but-ignored notification from the subsequent catalog refresh. The thread contains a contributor's source-level analysis of both stdio and remote connector paths, plus a willingness to retest a fix. Ask for a maintainer-owned fixture and confirmation of the connector-catalog refresh contract.
2. **OpenAI Codex** — strongest cross-transport comparison. Public reports cover ordinary stdio and a Docker Sandbox / Streamable HTTP path, and a contributor described a concrete invalidation/refetch/publication regression fixture. Ask for a maintainer-owned test that defines safe publication boundaries for additions, removals, and schema changes.
3. **Anthropic Claude connectors** — strongest operational measurements. The issue contains multi-day stream measurements, stale schemas, and a report involving multiple MCP sessions in one conversation. The support assistant could not route feedback to engineering, so the next useful contact is a maintainer or issue reporter on the public thread, not another support-bot request. Ask for the documented contract for remote custom connectors specifically; Claude Code behavior must not be generalized to claude.ai/Desktop.

The official MCP Python SDK maintainers are a separate technical reference for the cache mechanics, rather than one of the three product-side demand-validation targets. The pinned SDK 2.4.0 experiment now provides a concrete artifact to show them: public entries cross principal partitions only when `share_public=True`; the default remains partitioned, and private entries remain partitioned.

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

**In-memory SDK PoC validation:** The published Python MCP SDK `mcp==2.4.0` integration job passed 7/7 tests on head `f09fd532ad18347412d8a99be411a01239aaa942`. It drives the SDK's real `ClientResponseCache` and `InMemoryResponseCacheStore` across two verified synthetic principal partitions. The tests demonstrate: public sharing occurs only when `share_public=True`; the default `share_public=False` keeps principals partitioned; `private` remains partitioned even when public sharing is enabled; `ttlMs=0` is not stored; and a `tools/list_changed` invalidation blocks an in-flight stale write.

**Redis-backed adapter status:** PR #22 now includes `RedisResponseCacheStore`, implementing the official SDK's `get/set/delete/clear` contract. The adapter uses canonical key encoding plus SHA-256 key names, serializes/restores the concrete result model by MCP method, and applies the coordinator's expiry time as a Redis server-side TTL. The first dedicated run on commit `2f40672108056aadd3449111ff397c026d2e0f03` passed Ruff, 7/7 in-memory SDK tests, and 7/7 Redis integration tests against Redis 7.4.2 using redis-py 5.2.1. The Redis tests demonstrated a cross-principal public cache hit using two independent Redis clients, plus private/default isolation, stale-write rejection within one coordinator, namespace-scoped clear, TTL, and malformed-entry miss behavior. An eighth Redis test has since been added to characterize cross-client stale-write resurrection; that new test is awaiting CI on the latest head.

**Evidence boundary:** all false-public tenants and response contents in the PoC are synthetic. The test does demonstrate that the official SDK coordinator, when configured to share public entries, can return one synthetic tenant's cache entry to a second tenant through a real Redis service. No real MCP server has yet been shown to emit a user-specific response with cacheScope=public, and no production gateway has been shown to serve one real principal's cached response to another. The PoC demonstrates the mechanism, not a vulnerability in a named product.

## 4. Adapter / implementation status

- PR #7 contains a source-pinned experiment against the TypeScript SDK response-cache coordinator and an in-memory store. It is coordinator-level evidence, not a full Streamable HTTP or application-authorization reproduction.
- PR #21 exercises a pinned Python MCP client through a narrow Conformance tools_call scenario. Its 2/2 checks do not prove a cache adapter or the full Conformance surface.
- PR #22 adds the false-public oracle, a synthetic shared-cache simulator, and an adapter from real Python SDK Pydantic results into redacted observations.
- PR #22's first integration tests exercise the official Python SDK `ClientResponseCache` and `InMemoryResponseCacheStore`; the dedicated job passed 7/7 on head `f09fd532ad18347412d8a99be411a01239aaa942`.
- A Redis-backed `ResponseCacheStore` implementation and integration suite have since been added to PR #22. On commit `2f40672108056aadd3449111ff397c026d2e0f03`, the dedicated Redis job passed Ruff and 7/7 Redis tests while exercising two SDK coordinators and two Redis client connections against the same real Redis service.
- An additional test now records a cross-client stale-write limitation: client B's notification deletes the shared Redis key but cannot advance client A's local generation, so A's in-flight stale write can repopulate the key. This eighth Redis test has not yet been rerun in CI on the latest head.
- Full CI on PR #22 head `f09fd532ad18347412d8a99be411a01239aaa942`, workflow run [#51067525390, attempt 9](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51067525390), completed successfully: Python 3.11–3.15, MCP Inspector end-to-end, Python SDK cache adapter, and TypeScript SDK context-transition assurance.
- Reproducible artifacts: [MCP Inspector evidence, artifact 17551741916](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51067525390/artifacts/17551741916); [Context-transition evidence, artifact 17552021322](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51067525390/artifacts/17552021322).
- The Redis adapter connects the official SDK coordinator, a persistent/shared Redis store, synthetic trusted-principal partitions, and the public-variance oracle. It is an integration fixture, not a deployed gateway.
- The cross-client characterization shows that the official SDK's generation map is coordinator-local. The ResponseCacheStore contract exposes get/set/delete/clear but no generation token or compare-and-set operation, so a plain Redis adapter cannot guarantee cross-process stale-write fencing without an additional coordination protocol.
- No production-like adapter has yet connected a real MCP server, authenticated identity middleware, a shared production cache, the cache oracle, and a real gateway end to end.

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
| Contact three teams operating MCP clients, SDKs, or gateways | Outreach initiated to Mistral, OpenAI, and Anthropic. Mistral and Anthropic support returned AI-generated replies; a public technical question was posted to Codex maintainers. | Human maintainer/engineer feedback is still missing. Automated support acknowledgements do not count as validation. |
| Document at least two independent use cases | Documented three product-specific cases with corroborating reporter comments, versions, transports, and in some cases server-side measurements. | Obtain a maintainer-owned reproduction or independently reviewed fixture for at least two cases; do not infer a common root cause from similar symptoms. |
| Reproduce stale-cache write and false-public behavior | Stale-write coordinator experiment exists in PR #7. PR #22's oracle plus actual Python SDK coordinator tests exercise public/private cache partition behavior and notification invalidation. | False-public remains synthetic: no real server has been shown returning principal-specific content with `cacheScope=public`, and no shared production cache has been shown serving that entry to another principal. |
| Try an adapter on a real application or controlled fork | Official Python SDK 2.4.0 in-memory integration passed 7/7; the Redis-backed adapter passed 7/7 in its first dedicated CI run against a real Redis service. An eighth test now characterizes cross-client stale-write resurrection. | Get the new eighth test green; then validate against a real MCP gateway or controlled application fork with verified identity middleware and external review. |
| Compare Conformance, MCPJam, and RugSnare | Initial feature-boundary comparison recorded above. | Pin exact versions/commits and produce controlled raw outputs for the exact false-public and cache-partition scenarios; document native versus custom coverage. |

**Decision:** Phase 0 remains open. The demand signal and SDK/Redis adapter evidence are materially stronger, including a real Redis-backed cross-principal cache hit with synthetic data. The newly added cross-client stale-write characterization is still awaiting CI. The evidence does not justify a public 1.0 claim, a production-security claim, or a claim that a real deployment has leaked private MCP data.
