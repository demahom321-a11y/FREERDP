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

**In-memory SDK PoC validation:** The published Python MCP SDK `mcp==2.4.0` integration job passed 7/7 tests on the current PR head. It drives the SDK's real `ClientResponseCache` and `InMemoryResponseCacheStore` across two verified synthetic principal partitions. The tests demonstrate: public sharing occurs only when `share_public=True`; the default `share_public=False` keeps principals partitioned; `private` remains partitioned even when public sharing is enabled; `ttlMs=0` is not stored; and a `tools/list_changed` invalidation blocks an in-flight stale write within the same coordinator.

**Redis-backed adapter validation:** PR #22 includes `RedisResponseCacheStore`, implementing the official SDK's `get/set/delete/clear` contract. The adapter uses canonical key encoding plus SHA-256 key names, serializes/restores the concrete result model by MCP method, and applies the coordinator's expiry time as a Redis server-side TTL. On head `7ed71dc39bf59b5a7a68572db1cbc89398391635`, the dedicated CI job passed Ruff, 7/7 in-memory SDK tests, and **8/8 Redis integration tests** against Redis 7.4.2 using redis-py 5.2.1. Two independent Redis clients and two SDK cache coordinators share one disposable Redis service. The tests demonstrate a cross-principal `public` cache hit using synthetic tenant responses, private/default isolation, in-coordinator stale-write rejection, namespace-scoped clear, TTL, malformed-entry miss behavior, and cross-client stale-write resurrection after only one coordinator receives invalidation.

**Evidence boundary:** all false-public tenants and response contents in the PoC are synthetic. The test demonstrates that the official SDK coordinator, when configured to share public entries, can return one synthetic tenant's cache entry to a second tenant through an actual Redis service. It also reproduces stale-write resurrection across independent coordinators. No real MCP server has yet been shown to emit principal-dependent content with `cacheScope=public`, and no production gateway has been shown to serve one real principal's cached response to another. This is a validated mechanism and a documented SDK/store coordination limit, not a vulnerability finding against a named product.

## 4. Adapter / implementation status

- PR #7 contains a source-pinned experiment against the TypeScript SDK response-cache coordinator and an in-memory store. It is coordinator-level evidence, not a full Streamable HTTP or application-authorization reproduction.
- PR #21 exercises a pinned Python MCP client through a narrow Conformance tools_call scenario. Its 2/2 checks do not prove a cache adapter or the full Conformance surface.
- PR #22 adds the false-public oracle, a synthetic shared-cache simulator, and an adapter from real Python SDK Pydantic results into redacted observations.
- PR #22's Python SDK in-memory integration passed 7/7, and its Redis-backed integration passed 8/8 on head `7ed71dc39bf59b5a7a68572db1cbc89398391635`.
- Full CI on that head, workflow run [#51078382225](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51078382225), completed successfully: Python 3.11–3.15, Redis + Python SDK adapters, MCP Inspector end-to-end, and TypeScript SDK context-transition assurance.
- The composite action smoke test also passed on that head: [#51078382167](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51078382167).
- The eighth Redis test deliberately passes by asserting the observed cross-client stale-write resurrection. It records a design limit; it does not assert a safe cross-process fence.
- The Redis adapter connects the official SDK coordinator, a persistent/shared Redis store, synthetic verified-principal partitions, and the public-variance oracle. It is an integration fixture, not a deployed gateway.
- The cross-client characterization shows that the official SDK's generation map is coordinator-local. The ResponseCacheStore contract exposes get/set/delete/clear but no generation token or compare-and-set operation, so a plain Redis adapter cannot guarantee cross-process stale-write fencing without an additional coordination protocol.
- No production-like adapter has yet connected a real MCP server, authenticated identity middleware, a shared production cache, the cache oracle, and a real gateway end to end.

## 5. Competitive scope check

This is a source review of pinned public revisions, not a claim that we have completed a controlled benchmark. The three projects already cover substantial parts of the proposed feature set. We must complement them rather than claim ownership of list-change notifications, cache-hint validation, or tool-integrity enforcement.

| Project and pinned source | What the reviewed source already does | Narrow boundary not demonstrated in the reviewed source |
|---|---|---|
| [MCP Conformance 0.2.0, commit `42652fa`](https://github.com/modelcontextprotocol/conformance/tree/42652fa94e5797dab97380c765564ecb2d4ccbbe) | Official client/server protocol suites, wire-schema validation, OAuth/auth, protocol-version targeting, and a `server-stateless` scenario whose documented checks include dynamic list mutations and notifications to active `subscriptions/listen` streams. The canonical feature list explicitly includes Tools change notifications. See [stateless scenario](https://github.com/modelcontextprotocol/conformance/blob/42652fa94e5797dab97380c765564ecb2d4ccbbe/src/scenarios/server/stateless.ts#L48-L55) and [feature list](https://github.com/modelcontextprotocol/conformance/blob/42652fa94e5797dab97380c765564ecb2d4ccbbe/.claude/skills/mcp-sdk-tier-audit/references/feature-list.md#L1-L18). | The reviewed suite validates protocol/client/server behavior. I did not find an equivalent test that compares cacheable response content across two verified principals, drives those observations through a shared persistent cache, and observes cross-principal hits or cross-client generation races. |
| [MCPJam Inspector, commit `185a706`](https://github.com/MCPJam/inspector/tree/185a7069066feaa93aab1478e3eed845d3a03dc5) | Full JSON-RPC traces, OAuth and CI testing; its CLI buffers `tools/list_changed`; it also has cache-hint feature checks for `ttlMs`, valid `cacheScope`, and a `caching.scope-correctness` rule for private scope when results are user-dependent. See [cache utility rules](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/src/server-features/catalog/core/server-utilities.ts#L210-L253), [formal cache-hint checks](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/verification/Conformance/CacheHintValues.lean), and [notification watch list](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/cli/src/lib/mcp-server.ts#L57-L72). | The reviewed source exposes cache-hint and server-observation rules. I did not find the same end-to-end differential test across independently authenticated principals plus a shared external response store and cross-client stale-write characterization. MCPJam could potentially be extended to run such checks. |
| [RugSnare 1.8.0, commit `7c1c1a0`](https://github.com/Paraphern/rugsnare/tree/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf) | A runtime integrity gateway that pins tool definitions and policies. In enforce mode its proxy reacts to `notifications/tools/list_changed` by invalidating and refreshing the catalog. It also publishes real CLI measurements for catalog refetch order and approval behavior across Claude Code, Copilot CLI, and Codex. See [proxy invalidation and refresh](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/product/src/proxy.js#L386-L421), [v1.8.0 cross-client results](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/repro/approval/results-1.8.0/README.md), and [release version](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/product/package.json#L1-L5). | The reviewed source is centered on tool-definition integrity, approvals, destination binding, and list refresh. A repository search did not surface a `cacheScope` rule or a differential multi-principal response-cache oracle like the one in PR #22. This is a scoped search result, not proof that no extension or private implementation exists. |

### Proposed differentiation

The defensible boundary is not `list_changed`, cache-hint schema checking, generic conformance, or tool-definition drift. The narrower contribution is an **evidence-producing cache-boundary test** that:

1. compares the same cacheable MCP request across independently verified authorization principals and reports whether a `public` response is actually invariant;
2. exercises the resulting entries through one shared persistent store and proves whether a client can receive another principal's synthetic entry;
3. characterizes invalidation generations across separate SDK coordinators, including stale-write resurrection where the store contract provides no distributed generation token.

The pinned projects are strong potential test and evidence sources. A controlled comparison with raw outputs is still required before Phase 0's competitor-comparison gate can be declared complete.

## 6. Phase 0 exit gates

| Required gate | Current state | Acceptance evidence still needed |
|---|---|---|
| Contact three teams operating MCP clients, SDKs, or gateways | Outreach initiated to Mistral, OpenAI, and Anthropic. Mistral and Anthropic support returned AI-generated replies; a public technical question was posted to Codex maintainers. | Human maintainer/engineer feedback is still missing. Automated support acknowledgements do not count as validation. |
| Document at least two independent use cases | Documented three product-specific cases with corroborating reporter comments, versions, transports, and in some cases server-side measurements. | Obtain a maintainer-owned reproduction or independently reviewed fixture for at least two cases; do not infer a common root cause from similar symptoms. |
| Reproduce stale-cache write and false-public behavior | PR #22 now demonstrates a synthetic false-public cross-principal cache hit through the official Python SDK and a real Redis service; it also tests an in-coordinator stale write and characterizes cross-client stale-write resurrection. | Replace synthetic tenant responses with a controlled MCP application/server and independently verified authentication contexts; obtain an external review before making a production security claim. |
| Try an adapter on a real application or controlled fork | Official Python SDK 2.4.0 in-memory integration passes 7/7; Redis-backed integration passes 8/8 against a disposable Redis service with two SDK coordinators and two Redis clients. | Validate the adapter against a controlled MCP server/gateway with real verified identity middleware, and obtain independent maintainer review. |
| Compare Conformance, MCPJam, and RugSnare | Source review is now pinned to Conformance 0.2.0 (`42652fa`), MCPJam commit `185a706`, and RugSnare 1.8.0 (`7c1c1a0`); the overlap and narrow residual boundary are documented above. | Run a controlled cross-tool comparison with the same false-public and shared-cache fixtures, preserve raw outputs, and record which checks are native versus custom. |

**Decision:** Phase 0 remains open. The demand signal, official-SDK adapter, and Redis-backed tests are now materially stronger. The cross-client stale-write test and full CI pass on head `7ed71dc39bf59b5a7a68572db1cbc89398391635`. However, human maintainer validation, a controlled MCP application with real verified identities, and a raw-output competitor comparison are still outstanding. The evidence does not justify a public 1.0 claim or a production-security claim.
