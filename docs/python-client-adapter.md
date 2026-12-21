# Python MCP Client Context-Fence Adapter

**Status: experimental integration.** This adapter wraps the official Python SDK client at the host boundary. It is not a protocol extension, OAuth provider, server-side authorization mechanism, or distributed security gateway.

## Pin and install

The integration is intentionally pinned to the official SDK release `mcp==2.4.0`:

```bash
python -m pip install "mcp-release-check[mcp-adapter]"
```

The SDK's client middleware API is provisional and may change within a 2.x minor release. The adapter checks the installed version at construction and fails closed on any other version. Upgrade only with a reviewed source diff and a new integration-test run.

## Build a binding from trusted context

The caller must derive effective authorization context, server identity, and tool-catalog identity from trusted host middleware. The library supplies a domain-separated HMAC helper:

```python
import os
from mcp_release_check.fingerprints import context_fingerprint
from mcp_release_check.context_fence import ContextBinding, ContextEpochFence

key = bytes.fromhex(os.environ["MCP_CONTEXT_HMAC_KEY"])
binding = ContextBinding(
    authorization_context_fingerprint=context_fingerprint(
        key,
        "authorization_context",
        {
            "issuer": issuer,
            "subject": subject,
            "tenant": tenant,
            "audience": audience,
            "effective_scopes": sorted(scopes),
            "policy_revision": policy_revision,
        },
    ),
    server_identity_fingerprint=context_fingerprint(
        key,
        "server_identity",
        trusted_server_identity,
    ),
    protocol_revision=negotiated_protocol_version,
    tool_catalog_fingerprint=context_fingerprint(
        key,
        "tool_catalog",
        canonical_tool_definitions,
    ),
)
fence = ContextEpochFence(binding)
```

The HMAC key must contain at least 256 bits and be held by the trusted host. Never pass access tokens or model-provided claims to the helper. The helper does not validate the source claims; it only creates a stable, domain-separated fingerprint. Rotate the key through a deliberate context transition.

## Wrap the official client

```python
from mcp import Client
from mcp_release_check.client_adapter import ContextFencedMCPClient, OperationEffect

raw_client = Client("http://127.0.0.1:8000/mcp", mode="2026-07-28")
async with ContextFencedMCPClient(raw_client, fence) as client:
    tools = await client.list_tools()
    result = await client.call_tool(
        "read_record",
        {"record_id": "r-17"},
        effect=OperationEffect.READ_ONLY,
    )
```

Every operation obtains one lease and atomically records request-dispatch permission against the current epoch before transport dispatch. It checks the epoch again after the response and immediately before the high-level method returns. A transition that commits before the dispatch permit blocks the request; a transition after the permit is ordered after that request's authorization. A single lease covers all automatic MRTR continuation rounds. The wrapped SDK cache is forcibly disabled because a cache hit bypasses middleware. SDK extensions are rejected until their inner middleware and result resolvers can be covered by the same assurance boundary.

## Mutating tools and ambiguous failures

`tools/call` defaults to `UNKNOWN`. The caller may explicitly classify a tool as `READ_ONLY`, but that is an assertion about side effects, not authorization and not a fact inferred from tool annotations or schemas.

For mutating or unknown tools, the adapter blocks a second send within the same operation unless it is a valid MRTR continuation following an `input_required` result. If the context changes after dispatch, the result is discarded and the exception reports `remote_outcome="unknown"`. The adapter does not retry, roll back, or assert whether the remote side effect occurred. Reconcile through a provider idempotency key, authoritative read-back, or human review before starting a new operation.

A `HEADER_MISMATCH` is surfaced as `ToolCatalogRefreshRequiredError` instead of allowing the SDK's automatic re-list/resend to reuse the old catalog lease. Refresh the catalog, derive the new catalog fingerprint, call `fence.transition(new_binding)`, then make a new operation.

The per-operation HMAC binds the tool name and JSON arguments. It does not freeze every middleware field or arbitrary `_meta` value. Only use trusted middleware in this pipeline, and include every behavior-changing tenant, policy, or request-metadata dimension in the trusted context binding. Reject untrusted middleware that can rewrite such values.

## MRTR callback transitions

Configured sampling, elicitation, and roots callbacks are wrapped. The adapter checks the lease before entering a callback and again after it completes. If the context becomes stale while awaiting user input, it returns an MCP `ErrorData` so the SDK's MRTR driver aborts the continuation normally. It does not send the callback result to the server.

## Multi-page tools/list

`list_tools_pages(max_pages=...)` follows the server's opaque cursor chain under one lease. It rejects repeated cursors, duplicate tool names, invalid cursors, and page-cap exhaustion. It does not prove that the server maintained a transactional snapshot while pages were collected.

## Tests and evidence scope

The dedicated workflow installs the pinned SDK and runs the adapter against a local Streamable HTTP ASGI server. Its intended cases include:
- a response arriving after an authorization-context transition;
- a transition while application middleware pauses before transport dispatch;
- a transition while an MRTR elicitation callback is awaiting;
- direct/unwrapped protected requests and SDK-cache bypass;
- suppression of an ambiguous second mutating send.

These are controlled integration tests, not tests against a public third-party server, a production identity provider, or multiple worker processes. Passing them does not establish a cross-tenant disclosure vulnerability or prove ecosystem-wide prevalence.

## Hard limits

- The fence and its lock are in-memory and process-local. There is no durable epoch, cross-worker CAS, multi-region authority, or shared invocation queue.
- The adapter covers high-level `tools/call`, `tools/list`, and the SDK callbacks used by MRTR. It is not a complete guard for every MCP method, every notification, every extension, or every host framework.
- The SDK middleware API is provisional; the adapter is pinned to one release.
- The final host delivery and context transition must be coordinated by the same event-loop authority. A distributed host needs a durable fence authority and an invocation-bound delivery queue before claiming cross-worker isolation.
- Fingerprints supplied by callers are only as trustworthy as the middleware that derives them.
- No remote effect can be undone by dropping a stale result.

This is the first client integration gate, not a production-readiness claim.
