# False-public response-cache proof of concept

**Status: Phase 0 local-only PoC.** This experiment checks whether a response labelled cacheScope=public is interchangeable across two or more verified authorization contexts for the same server, protocol revision, method, request parameters, and cursor.

## Why this test is required

Under SEP-2549, public permits a shared cache or gateway to store and serve a result to any user; private restricts sharing to the requesting user's authorization context. The server is making a classification assertion. cacheScope is not an access-control mechanism.

A server that labels per-principal data as public can therefore cause a shared cache to return one principal's response to another. The PoC uses two synthetic tenants and a deliberately mislabelled response to demonstrate that cache-key behavior.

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
  and `clear()` only deletes keys in the adapter's namespace.

Run locally after starting Redis and installing the pinned test dependencies:

    python -m pip install "mcp==2.4.0" "redis==5.2.1"
    MCPRC_REDIS_URL=redis://localhost:6379/15 python -m pytest -q tests/integration/test_python_sdk_redis_store.py

The GitHub Actions job starts a disposable Redis 7.4.2 service and runs this
integration alongside the in-memory SDK adapter tests.

**Security boundary:** this adapter hashes Redis key identities, but cached
response payloads are stored in Redis in serialized form. Production use must
configure Redis authentication, TLS, network isolation, appropriate ACLs,
retention, and monitoring. Never use a client-supplied principal identifier;
the SDK partition must originate from verified authentication context.

## Known distributed-invalidation limitation

The Redis integration also characterizes an important limit in the pinned SDK
2.4.0 coordinator. Its stale-write generation map is held by each
ClientResponseCache instance, not by the shared ResponseCacheStore. A
notification received by client B deletes the shared Redis key, but it does not
advance client A's local generation. If A has a tools/list fetch in flight, A
can write that pre-notification result after B's delete and repopulate the
shared public key.

The integration test
`test_notification_on_one_client_does_not_fence_another_clients_inflight_write`
records this behavior deliberately. It is not marked as a security finding:
it demonstrates that per-operation Redis atomicity does not provide
cross-client generation fencing. A distributed fix needs a protocol that
carries a generation/version token through capture, invalidation, and
conditional write (or an equivalent shared coordination mechanism). The
current ResponseCacheStore get/set/delete contract does not expose that token,
so this adapter cannot guarantee cross-process stale-write prevention by
itself.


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

- It does not scan or connect to a real MCP server.
- It does not authenticate JWTs or derive a trusted principal. The caller must receive the principal from verified host middleware.
- It does not prove any named product is vulnerable.
- It does not measure ecosystem prevalence or false-positive rates.
- It does not replace full end-to-end testing against a production-like gateway and SDK.
- Exact response fingerprinting can flag benign user-dependent metadata. Findings require interpretation and, where needed, a schema-aware or field-projection review before escalation.
