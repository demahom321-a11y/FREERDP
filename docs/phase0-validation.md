# Phase 0 validation record

**Snapshot date:** 2026-12-22  
**Product scope under evaluation:** MCP Cache Boundary Lab experiments, kept separate from the current MCP Release Check identity on main.  
**Status:** The local Phase 0 engineering proof and controlled synthetic competitor comparison are complete. PR #22 current branch head `13951419282e51c3988544539a1b11f405631e27` passed full PR CI in [run #51125792843](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125792843) with 8/8 jobs; its comparator job is intentionally skipped on the parent PR. PR #24 current branch head `66dc46a6503b6d15a1f7937cb9e5a6523d37c678` passed full PR CI in [run #51125218625](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625) with 9/9 jobs, including the native comparator; [artifact 17575392207](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625/artifacts/17575392207) preserves its outputs. The 17-file ZIP contains `environment.json`, a four-row native/custom coverage matrix, and 16 file hashes that match every uploaded non-manifest file exactly; no hidden files are included. Results: Conformance 8/8 checks successful; MCPJam CLI 7.4.0 passed 3/3 selected native checks for each principal (100/100 each); RugSnare committed tenant A's baseline and reported two NEW and two REMOVED tools for tenant B; the Cache Boundary Lab Oracle reported `PUBLIC_VARIANCE_DETECTED`, confirmed a cross-principal Redis replay with no new server request, and the fixture rejected an invalid bearer with HTTP 401. MCPJam cache-hit provenance was not emitted by the selected CLI checks and remains explicitly unmeasured. All identities and responses are synthetic. Phase 0 remains OPEN / NOT GO because independent human maintainer validation, at least two independently validated use cases, and an authorized independently reproduced public-server or equivalent external fixture are still outstanding.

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

The pinned Python MCP SDK 2.4.0 documentation makes the trust boundary explicit: even public entries remain partitioned by default; enabling `share_public=True` trusts the server's classification for every partition sharing the store, and a per-tenant response wrongly marked public can be served to other tenants. It also documents that on a shared store, one client can write back a co-tenant entry after an eviction it did not observe, and accepts that race window subject to the SDK's TTL cap. See [SDK cache guidance, v2.4.0, lines 94-111](https://github.com/modelcontextprotocol/python-sdk/blob/v2.4.0/docs/client/caching.md#L94-L111).

### Evidence implementation

The branch contains:

- Domain-separated HMAC fingerprints for server identity, request, comparison window, verified principal, response, cursor, and page-chain identity.
- A Public Variance Oracle that compares only like-for-like requests made under distinct verified principals.
- Redacted reports that do not write raw identities, request parameters, or response bodies.
- A deterministic shared-cache simulator for public sharing versus private partitioning.
- An adapter from actual Python SDK Pydantic results into redacted observations.
- `RedisResponseCacheStore`, implementing the official Python SDK 2.4.0 `ResponseCacheStore` contract with hashed key names, result-model restoration, namespaced deletion, and server-side Redis TTL.

### Test results

**Official SDK in-memory integration:** 7/7 tests passed. They cover public sharing only when `share_public=True`, default partition isolation, private isolation even with public sharing enabled, `ttlMs=0`, and notification invalidation preventing an in-flight stale write within the same coordinator.

**Redis integration:** 14/14 test cases passed against Redis 7.4.2 with redis-py 5.2.1. The tests use two independent Redis clients and SDK cache coordinators. They cover shared public hits, private/default isolation, in-coordinator invalidation, namespace-scoped clear, TTL, malformed entries, the documented cross-client stale-write race, and the authenticated HTTP scenario below.

**Authenticated Streamable HTTP end-to-end test:** A local MCP server is created with the official Python SDK `Server.streamable_http_app`, Streamable HTTP transport, Bearer authentication middleware, and a test `TokenVerifier`. The verifier maps two fixture bearer tokens to distinct subjects and rejects an unrecognized token with HTTP 401 before the MCP handler runs. The server handler reads each accepted subject from the authenticated request context and returns a tenant-specific tool list while marking it `cacheScope=public`. Two independent official SDK `Client` instances make requests using separate HTTP clients and separate Redis connections:

1. Client A fetches tenant A's tool list and stores it in the shared public arm.
2. Client B bypasses the cache once and fetches its own different tool list.
3. The Oracle compares the two server responses under their verified test subjects and reports `PUBLIC_VARIANCE_DETECTED`.
4. Client B then performs a normal cache lookup and receives Client A's cached tool list from Redis. The server handler is not called a third time.
5. An invalid bearer token receives HTTP 401 and never reaches the MCP handler.

This is an end-to-end reproduction through a real MCP protocol server and client implementation over local Streamable HTTP and a real Redis service. The test also sends an unrecognized Bearer token and confirms the SDK authentication middleware rejects it with HTTP 401 before the MCP handler runs. The identities, tokens, and tenant data are synthetic; the TokenVerifier is a test verifier, not an external identity provider or production JWT validation.

### Distributed invalidation boundary

The eighth Redis scenario characterizes cross-client stale-write resurrection. Client B receives a notification and deletes the shared Redis key, but it does not advance Client A's local generation counter. A's in-flight response can therefore repopulate the key. This is **not a newly discovered Python SDK vulnerability**: the pinned SDK 2.4.0 documentation explicitly describes and accepts this co-tenant race window, bounded by the TTL cap above. Our test makes the documented behavior reproducible with two clients and a real Redis service. A stronger cross-process fence would require a shared generation/version token or an equivalent coordination protocol beyond the current CRUD-only store interface.

### Evidence boundary

The test proves the mechanism in a controlled application using the official SDK, its Bearer middleware, and a real disposable Redis service. It does not show that an externally operated MCP server emits principal-dependent content with `cacheScope=public`, nor that a named production gateway has leaked a real user's data. It is an evidence-producing regression test, not a vulnerability finding against a named product.

## 4. Adapter / implementation status

- PR #7 contains a source-pinned experiment against the TypeScript SDK response-cache coordinator and an in-memory store. It is coordinator-level evidence, not a full Streamable HTTP or application-authorization reproduction.
- PR #21 exercises a pinned Python MCP client through a narrow Conformance `tools_call` scenario. Its 2/2 checks do not prove a cache adapter or the full Conformance surface.
- PR #22 now exercises the official Python SDK 2.4.0 client against a controlled authenticated Streamable HTTP MCP server and a shared Redis store. The server derives the principal from the SDK Bearer middleware's authenticated request context, not from MCP request parameters.
- The Redis job passed Ruff, 7/7 in-memory SDK tests, and 14/14 Redis integration test cases. The authenticated HTTP end-to-end case is described above.
- Historical full CI on PR #22 head `ed741d695b1dc8a958a3c377fd77014ecc2c2377`, workflow run [#51099784466](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51099784466), completed successfully: Python 3.11-3.15, Redis + Python SDK adapters, MCP Inspector end-to-end, and TypeScript SDK context-transition assurance. The HTTP test includes an explicit invalid-token 401 control. This is a historical run; the current PR #22 head has since passed full PR CI [#51117421015](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51117421015) with 8/8 jobs. The competitor-comparison job is intentionally skipped on the parent PR and runs on stacked PR #24.
- Reproducible CI artifacts: [MCP Inspector evidence, artifact 17556431244](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51080654586/artifacts/17556431244); [Context-transition evidence, artifact 17554119881](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51080654586/artifacts/17554119881).
- The cross-client stale-write scenario matches a limitation explicitly documented and accepted by the pinned Python SDK 2.4.0. It is retained as a boundary characterization, not presented as a new SDK security defect.
- The Redis adapter connects the official SDK coordinator, a persistent/shared Redis store, synthetic verified-principal partitions, and the public-variance oracle. The HTTP test adds the official SDK server, Bearer middleware, and two Client instances. It remains a controlled test application, not a deployed third-party gateway.
- A production integration still needs an external identity provider or verified production auth middleware, a real gateway/application, deployment-grade Redis configuration, and independent maintainer review.

## 5. Competitive scope check

This section separates the pinned public-source review from the completed controlled benchmark. The three projects already cover substantial parts of the proposed feature set. We complement them rather than claim ownership of cache-hint presence/value checks, page-scope consistency, list-change notifications, or tool-integrity enforcement.

| Project and pinned source | What the reviewed source already does | Narrow boundary not demonstrated in the reviewed source |
|---|---|---|
| [MCP Conformance 0.2.0, commit `42652fa`](https://github.com/modelcontextprotocol/conformance/tree/42652fa94e5797dab97380c765564ecb2d4ccbbe) | It has a dedicated `caching` client scenario for SEP-2549. It queries `tools/list`, `prompts/list`, `resources/list`, `resources/templates/list`, and one `resources/read` when available. It checks hint presence, non-negative integer `ttlMs`, and `cacheScope` in `public/private`. The pinned stateless scenario also covers dynamic list mutation/notification behavior. See [caching scenario](https://github.com/modelcontextprotocol/conformance/blob/42652fa94e5797dab97380c765564ecb2d4ccbbe/src/scenarios/server/caching.ts), [cacheable result methods](https://github.com/modelcontextprotocol/conformance/blob/42652fa94e5797dab97380c765564ecb2d4ccbbe/src/mock-server/stateless.ts#L38-L64), and [stateless scenario](https://github.com/modelcontextprotocol/conformance/blob/42652fa94e5797dab97380c765564ecb2d4ccbbe/src/scenarios/server/stateless.ts). | The reviewed caching scenario connects once and validates returned fields/values. It does not compare the same cacheable request across two independently authenticated principals, derive response variance, or exercise a shared persistent response store to observe a cross-principal hit or a cross-client stale-write race. |
| [MCPJam Inspector, commit `185a706`](https://github.com/MCPJam/inspector/tree/185a7069066feaa93aab1478e3eed845d3a03dc5) | It has cache-hint coverage/value checks, including finite non-negative integer `ttlMs`, valid `cacheScope`, and a modern check for scope consistency across paginated pages. Its feature catalog also documents private scope for per-user results. It exposes local cache-hit provenance through `ObservableResponseCache`; the reviewed manager wires a fresh in-memory store per connection. See [modern cache-hint and page checks](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/src/mcp-conformance/checks/modern.ts), [server cache feature catalog](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/src/server-features/catalog/core/server-utilities.ts#L210-L253), [observable cache](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/src/mcp-client-manager/observable-response-cache.ts), and [per-connection store wiring](https://github.com/MCPJam/inspector/blob/185a7069066feaa93aab1478e3eed845d3a03dc5/sdk/src/mcp-client-manager/MCPClientManager.ts#L3414-L3430). | The reviewed public source does not demonstrate a differential run under two verified principals followed by a shared external-store replay. The catalog's per-user-scope guidance is not itself evidence that the tool automatically tests two authenticated identities against the same result. |
| [RugSnare 1.8.0, commit `7c1c1a0`](https://github.com/Paraphern/rugsnare/tree/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf) | A runtime integrity gateway that pins tool definitions and policies. In enforce mode its proxy reacts to `notifications/tools/list_changed` by invalidating and refreshing the catalog. It also publishes real CLI measurements for catalog refetch order and approval behavior across Claude Code, Copilot CLI, and Codex. See [proxy invalidation and refresh](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/product/src/proxy.js#L386-L421), [v1.8.0 cross-client results](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/repro/approval/results-1.8.0/README.md), and [release version](https://github.com/Paraphern/rugsnare/blob/7c1c1a046b5b6bf8cfba7434adcbb06e3859f0bf/product/package.json#L1-L5). | The reviewed source is centered on tool-definition integrity, approvals, destination binding, and list refresh. A repository search did not surface a `cacheScope` or cacheable-response variance check. This is a scoped source-review result, not proof that no extension or private implementation exists. |

**Runtime pin distinction:** the source review above is pinned to commit `185a706...` (the reviewed MCPJam Inspector source baseline). The executable comparison used the installable `@mcpjam/cli@7.4.0` package. `@mcpjam/cli@7.5.0` was not used for the run because its transitive `remend@1.5.3` package tarball failed to download in CI; `7.4.0` installation and execution succeeded. The two versions are not presented as the same source revision.

### Proposed differentiation

The defensible boundary is not cache-hint presence/value validation, pagination scope consistency, `list_changed`, generic conformance, or tool-definition drift. The narrower contribution is an **evidence-producing cache-boundary test** that:

1. compares the same cacheable MCP request across independently verified authorization principals and reports whether a `public` response is actually invariant;
2. exercises the resulting entries through one shared persistent store and proves whether a client can receive another principal's synthetic entry;
3. characterizes invalidation generations across separate SDK coordinators, including the documented stale-write resurrection behavior where the store contract provides no distributed generation token.

The controlled comparison is now complete on the same synthetic fixture, with native entrypoints, pinned runtime versions, raw outputs, environment metadata, a normalized coverage matrix, and a SHA-256 manifest. The run deliberately records unsupported/unmeasured boundaries rather than treating the tools' checks as interchangeable. See [PR #24](https://github.com/demahom321-a11y/mcp-tool-contract/pull/24) and the [retained comparison artifact](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625/artifacts/17575392207). This completes the local competitor-comparison gate only; it does not establish product prevalence or production impact.

## 6. Phase 0 exit gates

| Required gate | Current state | Acceptance evidence still needed |
|---|---|---|
| Contact three teams operating MCP clients, SDKs, or gateways | Outreach initiated to Mistral, OpenAI, and Anthropic. Mistral and Anthropic support returned AI-generated replies; a public technical question was posted to Codex maintainers. | Human maintainer/engineer feedback is still missing. Automated support acknowledgements do not count as validation. |
| Document at least two independent use cases | Documented three product-specific cases with corroborating reporter comments, versions, transports, and in some cases server-side measurements. | Obtain a maintainer-owned reproduction or independently reviewed fixture for at least two cases; do not infer a common root cause from similar symptoms. |
| Reproduce stale-cache write and false-public behavior | PR #22 demonstrates a cross-principal false-public hit end to end through the official SDK's authenticated Streamable HTTP server/client and a real Redis service. The stale-write tests cover in-coordinator invalidation and the SDK-documented cross-client race. | Replace fixture tokens and synthetic tenants with a third-party controlled application or externally reviewed test environment; obtain an external review before making a production security claim. |
| Try an adapter on a real application or controlled fork | Completed controlled application integration: official Python SDK 2.4.0 client and server, Bearer middleware with two verified test subjects, two SDK clients, and shared Redis. The in-memory job passed 7/7 and the Redis job passed 9/9. | Validate against an externally maintained gateway/application and production identity provider, then obtain independent maintainer review. |
| Compare Conformance, MCPJam, and RugSnare | Complete on synthetic fixture. PR #24 full CI passed 9/9 in [#51124191843](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625); the comparison artifact and manifest are retained at [#51124174706](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625/artifacts/17575392207). Conformance: 8/8 checks; MCPJam CLI 7.4.0: 3/3 checks per principal; RugSnare: 2 NEW and 2 REMOVED tool definitions; custom Oracle: public variance + Redis replay + invalid-token 401. | The private-scope isolation case should be explicitly added to the shared comparator fixture; MCPJam cache-hit provenance remains unmeasured. External reproduction remains a separate gate. |

**External gate tracker:** [Issue #23: Phase 0 external maintainer validation and controlled competitor comparison](https://github.com/demahom321-a11y/mcp-tool-contract/issues/23) tracks the remaining human validation, independently reviewed use cases, raw-output competitor comparison, and independently reproducible read-only public-server capture.

**Decision:** Phase 0's local engineering proof and synthetic competitor comparison are complete. PR #22 current branch head `13951419282e51c3988544539a1b11f405631e27` passed 8/8 PR CI jobs [#51125792843](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125792843). PR #24 current branch head `66dc46a6503b6d15a1f7937cb9e5a6523d37c678` passed 9/9 PR CI jobs [#51125218625](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625), with comparison artifact [17575392207](https://github.com/demahom321-a11y/mcp-tool-contract/actions/runs/51125218625/artifacts/17575392207). Phase 0 remains **OPEN / NOT GO**: no human engineering maintainer response has validated the findings, two independent product use cases have not been independently reviewed, no authorized third-party production or public-server capture has been reproduced, and the private-scope fixture branch remains to be added. The controlled comparison is synthetic and does not establish an incident in any named product or production data exposure. No PR is merged and `main` remains unchanged; release work is deferred.


## Evidence update: independent use cases and external reproducibility (2026-12-22)

### Stage 6: independent use-case validation

Two independent product codebases have now been reviewed, with different root causes:

- **Mistral Vibe #1240:** a reproduced stale-tool-discovery case. The reporter says it still occurs on Vibe 3.2.7 (2026-12-20). A source audit of Vibe main at `d2fb53228473fdce43f012b7ceb4a2249a4aa32d` found a 24-hour legacy descriptor-cache default, memory/persistent cache-hit paths keyed by server/authorization identity rather than tool-list content, and no tool-list-change callback in the inspected MCP transport construction. This is a source audit plus upstream reporter reproduction, not a Vibe 3.2.7 black-box run or maintainer confirmation.
- **DeerFlow #5060:** a cross-event-loop MCP cache re-initialization failure. Upstream PR #5062 was merged on 2026-09-04 and added regression tests for successive and contended `asyncio.run()` loops. We independently reproduced the underlying Python lock-binding failure in `experiments/independent_use_cases/test_deerflow_lifecycle_repros.py` and confirmed the loop-local lock control passes. The local suite also reproduced the separate event-loop blocking mechanism from DeerFlow #5172; that distinct issue was fixed in PR #5217 on 2026-09-12.

The distinct root causes and their limits are documented in [phase0-independent-use-cases.md](phase0-independent-use-cases.md). The gap beyond Conformance 0.2.0, MCPJam CLI 7.4.0, and RugSnare 1.8.0 is **cache/discovery lifecycle correctness**: notification-driven re-listing, persistent descriptor-cache invalidation, cross-loop cache re-initialization, and non-blocking Gateway waits. The pinned native tools validate server cache hints or snapshot differences; they do not exercise these client/runtime lifecycle transitions.

A third corroborating report, Anthropic Claude MCP issue #1182, describes stale conversation tool surfaces after a live subscription notification. It is not counted among the two primary validations because the client is closed-source and no maintainer confirmation was found.

### Stage 7: public-server capture alternative adopted

No third-party public MCP endpoint was contacted. There is no written operator authorization in the evidence set, and public reachability alone is not permission to probe a service.

The project has adopted the consent-first fallback documented in [phase0-public-capture-alternative.md](phase0-public-capture-alternative.md):
- Path A is a live public-server capture, allowed only after written permission for the exact read-only methods and test window.
- Path B is the accepted alternative: pinned public reproductions from Mistral Vibe and DeerFlow, source audits, and an independently executed local synthetic replay of the underlying concurrency mechanism.
- Path B validates technical reproducibility only. It does not demonstrate a production incident, an externally hosted cache replay, or ecosystem prevalence.

The accepted Path B criteria are met by the pinned Mistral Vibe and DeerFlow public upstream evidence, source audits, DeerFlow's maintainer-verified merged regression history, and the retained local synthetic reproduction. Stage 7 is therefore **COMPLETE via Path B for technical reproducibility**. No live third-party capture was performed; Path A remains optional and requires written operator authorization.

**Current decision remains OPEN / NOT GO.** Stage 6 is complete within the documented evidence limits, and Stage 7 is complete via the accepted Path B alternative. The two-team human engineering review, an independent security review of PR #7/#22/#24, and final release-security checks remain outstanding. No production exposure or named-product vulnerability is claimed.
