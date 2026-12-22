# False-public response-cache proof of concept

**Status: Phase 0 controlled integration PoC.** This experiment checks whether a response labelled cacheScope=public is interchangeable across two or more verified authorization contexts for the same server, protocol revision, method, request parameters, and cursor. It now includes an end-to-end local Streamable HTTP MCP server/client setup with Bearer authentication middleware and a shared Redis store.

## Why this test is required

Under SEP-2549, public permits a shared cache or gateway to store and serve a result to any user; private restricts sharing to the requesting user's authorization context. The server is making a classification assertion. cacheScope is not an access-control mechanism.

A server that labels per-principal data as public can therefore cause a shared cache to return one principal's response to another. The PoC uses two synthetic tenants and a deliberately mislabelled response to demonstrate that cache-key behavior. The HTTP integration reads each principal from the SDK-authenticated request context after the test TokenVerifier maps a fixture Bearer token to its subject. The tenant identity is not read from MCP request parameters.

## Run

From the repository root:

    python -m pytest tests/test_false_public_oracle.py -q

## Redis-backed official SDK integration

The branch also includes `RedisResponseCacheStore`, an experimental adapter
implementing the official Python SDK's `ResponseCacheStore` methods. It keeps
the SDK responsible for computing the public/private partition key and
invalidation generation, while Redis provides atomic per-key get/set/delete
operations shared by separate SDK clients.

The integration test uses two independent `redis.asyncio.Redis` clients
connected to the same Redis service and exercises the real SDK
`ClientResponseCache`:

- a deliberately tenant-specific result labelled public is written by tenant A
  and read by tenant B when `share_public=True`; the variance oracle flags the
  mismatch;
- private entries remain isolated even when public sharing is enabled;
- public entries remain isolated under the SDK's default
  `share_public=False`;
- `tools/list_changed` prevents an in-flight stale write from being stored;
- Redis TTL is set server-side, malformed serialized entries become misses,
  and `clear()` only deletes keys in the adapter's namespace;
- namespace prefixes containing Redis glob metacharacters are rejected, so
  `clear()` cannot broaden its SCAN pattern through a caller-controlled prefix;
- entries with `expires_at=None` are deleted instead of being persisted
  indefinitely even though the SDK will never consider them fresh.

The current Redis test module contains 14 collected cases (11 test functions,
including a four-value parametrized namespace-prefix test). The latest
Redis-backed CI job passed after these boundary tests were added.

Run locally after starting Redis and installing the pinned test dependencies:

    python -m pip install "mcp==2.4.0" "redis==5.2.1"
    MCPRC_REDIS_URL=redis://localhost:6379/15 python -m pytest -q tests/integration/test_python_sdk_redis_store.py

The GitHub Actions job starts a disposable Redis 7.4.2 service and runs this
integration alongside the in-memory SDK adapter tests.

## Authenticated Streamable HTTP end-to-end test

The Redis suite includes
`test_real_http_clients_with_verified_bearer_subjects_share_public_redis_entry`.
It creates a real low-level Python MCP SDK `Server` and exposes it through
`Server.streamable_http_app` using the official Bearer authentication
middleware. A test `TokenVerifier` maps two fixture tokens to distinct
subjects; the server's `tools/list` handler reads the subject from the
authenticated request context and returns different tenant-specific tool
catalogs, both incorrectly marked public.

Two independent official SDK `Client` instances use separate HTTP clients,
separate Redis connections, different fixed partitions, the same server
identity, and `share_public=True`:

1. Client A fetches tenant A's tools and writes the public result to Redis.
2. Client B bypasses the cache once and fetches its own different tools.
3. The Oracle compares the two server responses under their authenticated
   test subjects and reports `PUBLIC_VARIANCE_DETECTED`.
4. Client B performs a normal lookup and receives tenant A's cached tools from
   Redis. The server handler is not called a third time.
5. A request with an unrecognized fixture Bearer token receives HTTP 401 before
   the MCP handler runs.

This proves the false-public cache-hit mechanism through the actual SDK
Streamable HTTP client/server and Redis adapter. The test identities and data
are synthetic, and the verifier is a test verifier rather than a production
IdP or JWT-signature verifier. It exercises the SDK's real Bearer middleware,
but it does not validate production JWT signatures or integrate with an external
identity provider.

Run locally after starting Redis and installing the pinned test dependencies:

    python -m pip install "mcp==2.4.0" "redis==5.2.1" "httpx2"
    MCPRC_REDIS_URL=redis://localhost:6379/15 python -m pytest -q tests/integration/test_python_sdk_redis_store.py


**Security boundary:** this adapter hashes Redis key identities, but cached
response payloads are stored in Redis in serialized form. Production use must
configure Redis authentication, TLS, network isolation, appropriate ACLs,
retention, and monitoring. Never use a client-supplied principal identifier;
the SDK partition must originate from verified authentication context.

## Known distributed-invalidation limitation

The Redis integration also characterizes a documented limit in the
pinned SDK 2.4.0 coordinator. Its stale-write generation map is held by each
ClientResponseCache instance, not by the shared ResponseCacheStore. A
notification received by client B deletes the shared Redis key, but it does not
advance client A's local generation. If A has a tools/list fetch in flight, A
can write that pre-notification result after B's delete and repopulate the
shared public key.

The integration test
`test_notification_on_one_client_does_not_fence_another_clients_inflight_write`
reproduces this behavior. It is **not a newly discovered SDK vulnerability**:
the official SDK v2.4.0 cache guide explicitly documents the co-tenant race as
an accepted shared-store window bounded by the TTL cap. See
[the pinned SDK documentation, lines 99-112](https://github.com/modelcontextprotocol/python-sdk/blob/v2.4.0/docs/client/caching.md#L99-L112).
The test makes the documented behavior reproducible against a real Redis
service. A stronger cross-process fence would require a protocol that carries
a generation/version token through capture, invalidation, and conditional write
(or an equivalent shared coordination mechanism); the current
ResponseCacheStore CRUD contract does not expose that token.


## Observation model

The harness compares only observations collected in the same bounded comparison round and with the same:

- server identity fingerprint;
- protocol revision;
- cacheable MCP method;
- request-parameter fingerprint;
- pagination cursor fingerprint;
- a bounded comparison-round fingerprint so unrelated captures from different windows are not merged.

It requires at least two distinct verified principal fingerprints. Response bodies, request parameters, and principal identifiers are not written to reports. Instead, the caller supplies one ephemeral HMAC key for the whole experiment. Keep that key outside evidence artifacts and do not reuse it across investigations.

Pagination-chain fingerprints are bound to the server, protocol, method, request, verified principal, and comparison round. Reusing a caller-supplied chain label across unrelated requests or principals therefore does not merge them into one pagination sequence.

## Outcomes

- PUBLIC_VARIANCE_DETECTED: same request and server, different response fingerprints across principals while labelled public.
- SCOPE_INCONSISTENCY_DETECTED: comparable observations or pages disagree on cacheScope; cross-principal scope variation is a review signal, not automatically a protocol violation.
- NO_PUBLIC_VARIANCE_OBSERVED: comparable multi-principal observations did not vary in the tested sample.
- INDETERMINATE: insufficient cross-principal evidence.

A variance finding is not automatically a production data-leak finding. It establishes that the sampled response is not interchangeable across those principals. To establish a shared-cache exposure, the experiment must also show a shared cache serving one principal's entry to another. The SharedCacheSimulator test is synthetic and demonstrates that mechanism only.

## Important protocol boundaries

- ttlMs is a freshness hint, not a promise that data cannot change before expiry.
- A relevant notification invalidates a cached response even while its TTL is active.
- TTL is checked on access; it is not inherently a polling interval.
- Every page in a single paginated list request must retain the same cacheScope.
- A cursor-invalid response should cause cached pages to be discarded and the list to be fetched again from the beginning.
- A public label is not an authorization grant. The gateway still owns identity validation, access control, and safe cache partitioning.

## What this does not prove

- It does not scan or connect to an externally operated or production MCP server. The integration does connect to a local MCP server implemented by the official Python SDK over Streamable HTTP.
- The HTTP test exercises the official Bearer middleware and a test TokenVerifier that maps opaque fixture tokens to subjects. It does not validate production JWT signatures or integrate with an external identity provider. The Oracle API expects its principal identity from trusted, already-verified host middleware.
- It does not prove any named product is vulnerable.
- It does not measure ecosystem prevalence or false-positive rates.
- It does not replace full end-to-end testing against a production-like gateway and SDK.
- Exact response fingerprinting can flag benign user-dependent metadata. Findings require interpretation and, where needed, a schema-aware or field-projection review before escalation.
