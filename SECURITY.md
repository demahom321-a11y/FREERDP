# Security Policy

## Scope

MCP Release Check analyzes user-supplied MCP tool-catalog snapshots and consumer profiles locally. The current analyzer parses bounded JSON documents, validates tool input and optional output schemas with JSON Schema Draft 2020-12, and compares declared context and contract evidence.

The core analysis path does not connect to MCP servers, invoke declared tools, execute configuration commands, or fetch remote JSON Schema references. External schema references are rejected. Input files are untrusted and must not contain credentials.

## Reporting a vulnerability

Please do not publish exploit details for an unpatched vulnerability in a public issue. Use GitHub's private vulnerability reporting feature for this repository when available. If private reporting is unavailable, contact the maintainer through the contact method listed on the GitHub profile and request a private reporting channel.

Please include:
- A concise description of the issue and its impact.
- A minimal reproduction that uses synthetic data.
- The affected commit or release, if known.
- Any suggested mitigation.

Do not include real credentials, private customer manifests, or sensitive production data.

## Security design commitments

- Treat snapshots, consumer profiles, and schema content as untrusted input.
- Enforce size and nesting limits on JSON documents.
- Reject duplicate JSON object keys.
- Do not invoke declared MCP tools or connect to MCP servers during static analysis.
- Do not fetch external JSON Schema references.
- Do not require credentials, telemetry, or cloud services.
- Distinguish declared-contract findings from verified runtime behavior.
- Never silently suppress or rewrite source snapshots.

## Experimental cache-boundary components

The repository includes experimental material outside the core offline snapshot analyzer:

- `experiments/false_public_lab/redis_store.py` is a reference implementation of the official MCP Python SDK `ResponseCacheStore` contract. It writes only the values and keys passed by its caller. The adapter does not provide Redis authentication, TLS, network policy, secret rotation, or tenant identity verification. Those remain the responsibility of the integrating application. Use authenticated Redis, TLS where traffic crosses a trust boundary, restrictive ACLs, isolated databases or key prefixes, bounded TTLs, and an independently verified principal partition. Do not point the test harness at a production Redis deployment.
- A cache entry placed in the shared public arm must carry an explicit `cacheScope=public` result hint. A private or unhinted result must never be promoted into that arm, even if stored metadata is malformed or modified. The adapter rejects that mismatch and treats a tampered public-arm record as a cache miss. Results that default to private under older protocol revisions remain in the private arm.
- `experiments/competitor_comparison/server.py` is a synthetic fixture with fixed test-only bearer subjects and an unauthenticated local metrics endpoint. It may bind only to an IPv4 or IPv6 loopback address. Do not remove the loopback guard, put real tokens into fixture environment variables, or expose this service through a reverse proxy or public tunnel.
- `src/mcp_release_check/context_fence.py` is an in-memory reference model, not middleware or a production authorization system. An integrating host must derive its context binding from trusted authentication and server identity state, and must place the actual local cache write or delivery enqueue inside the guarded commit callback. It does not secure an application that bypasses it.

The Phase 0 comparison fixtures use synthetic principals, tokens, resource data, and Redis keys. Their results demonstrate behaviour of the local test fixture only. They are not evidence of a production incident, cross-user disclosure, or vulnerability in Mistral Vibe, DeerFlow, Anthropic, or any other named product.

## External testing boundary

A public MCP endpoint being reachable does not authorize testing. Obtain written operator permission for the exact endpoint, methods, time window, and data handling before sending capture requests. Do not attempt cross-user cache testing, authentication bypass, tool execution, configuration mutation, or private resource reads on a third-party service without explicit authorization. The project's documented upstream-reproduction alternative is technical evidence only and must not be described as a live production capture.
