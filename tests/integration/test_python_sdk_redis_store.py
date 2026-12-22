from __future__ import annotations

import json
import os
import time
from uuid import uuid4

import pytest

pytest.importorskip("mcp.client.caching")
pytest.importorskip("redis.asyncio")

import httpx2  # noqa: E402
from experiments.false_public_lab.oracle import evaluate_public_variance  # noqa: E402
from experiments.false_public_lab.python_sdk_adapter import (  # noqa: E402
    observe_python_sdk_result,
)
from experiments.false_public_lab.redis_store import RedisResponseCacheStore  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.caching import (  # noqa: E402
    CacheConfig,
    CacheEntry,
    CacheKey,
    ClientResponseCache,
)
from mcp.client.streamable_http import streamable_http_client  # noqa: E402
from mcp.server import Server, ServerRequestContext  # noqa: E402
from mcp.server.auth.provider import AccessToken  # noqa: E402
from mcp.server.auth.settings import AuthSettings  # noqa: E402
from mcp_types import (  # noqa: E402
    ListToolsResult,
    PaginatedRequestParams,
    Tool,
    ToolListChangedNotification,
)
from redis.asyncio import Redis  # noqa: E402

pytestmark = pytest.mark.anyio

KEY = b"redis-phase0-integration-key-material-32-bytes"
PROTOCOL_REVISION = "2026-07-28"
SERVER_ID = "synthetic://redis-response-cache-boundary"
REQUEST_PARAMS = {"cursor": None}
ROUND = "redis-phase0-round"


@pytest.fixture
def redis_url() -> str:
    value = os.getenv("MCPRC_REDIS_URL")
    if not value:
        pytest.skip("MCPRC_REDIS_URL is not set; the Redis integration service is optional")
    return value


def _result(tool_name: str, *, scope: str = "public") -> ListToolsResult:
    return ListToolsResult.model_validate(
        {
            "tools": [
                {
                    "name": tool_name,
                    "description": "Synthetic tenant-specific tool fixture",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ],
            "ttlMs": 60_000,
            "cacheScope": scope,
        }
    )


def _cache(
    store: RedisResponseCacheStore,
    *,
    principal: str,
    share_public: bool,
) -> ClientResponseCache:
    config = CacheConfig(
        store=store,
        partition=principal,
        target_id=SERVER_ID,
        default_ttl_ms=0,
        share_public=share_public,
    )
    return ClientResponseCache(
        store=config.store,
        partition=config.partition,
        arm_id=SERVER_ID,
        default_ttl_ms=config.default_ttl_ms,
        clock=config.clock,
        share_public=config.share_public,
        negotiated_version=lambda: PROTOCOL_REVISION,
    )


def _observation(principal: str, result: ListToolsResult):
    return observe_python_sdk_result(
        key=KEY,
        server_identity=SERVER_ID,
        protocol_revision=PROTOCOL_REVISION,
        method="tools/list",
        request_params=REQUEST_PARAMS,
        verified_principal=principal,
        comparison_round=ROUND,
        result=result,
    )


async def _close(*clients: Redis) -> None:
    for client in clients:
        await client.aclose()


@pytest.mark.anyio
async def test_redis_store_round_trips_real_sdk_result_and_sets_server_side_ttl(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-roundtrip:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", '["private","2026-07-28","server","tenant-a"]')
    value = _result("tenant-a-tool")

    try:
        expiry = time.time() + 30
        await store.set(key, CacheEntry(value=value, scope="public", expires_at=expiry))

        loaded = await store.get(key)

        assert loaded is not None
        assert loaded.scope == "public"
        assert loaded.expires_at == pytest.approx(expiry)
        assert loaded.value == value
        redis_keys = [item async for item in client.scan_iter(match=f"{prefix}:*")]
        assert len(redis_keys) == 1
        assert await client.pttl(redis_keys[0]) > 0
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_shared_public_entry_crosses_two_real_sdk_clients_and_oracle_detects_variance(
    redis_url: str,
) -> None:
    writer_client = Redis.from_url(redis_url)
    reader_client = Redis.from_url(redis_url)
    prefix = f"phase0-public-sharing:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_client, prefix=prefix)
    reader_store = RedisResponseCacheStore(reader_client, prefix=prefix)
    writer = _cache(writer_store, principal="verified-tenant-a", share_public=True)
    reader = _cache(reader_store, principal="verified-tenant-b", share_public=True)
    response_a = _result("tenant-a-private-tool")
    response_b = _result("tenant-b-private-tool")

    try:
        generation = writer.capture("tools/list", "")
        await writer.write("tools/list", "", response_a, generation, "use")

        served_to_b = await reader.read("tools/list", "")
        assert served_to_b is not None
        assert served_to_b.tools[0].name == "tenant-a-private-tool"

        report = evaluate_public_variance(
            [
                _observation("verified-tenant-a", response_a),
                _observation("verified-tenant-b", response_b),
            ]
        )
        assert report["status"] == "PUBLIC_VARIANCE_DETECTED"
        assert report["findings"][0]["rule_id"] == "MCP-CACHE-PUBLIC-001"
    finally:
        await writer_store.clear()
        await _close(writer_client, reader_client)


@pytest.mark.anyio
async def test_redis_private_entries_remain_isolated_with_public_sharing_enabled(
    redis_url: str,
) -> None:
    writer_client = Redis.from_url(redis_url)
    reader_client = Redis.from_url(redis_url)
    prefix = f"phase0-private-isolation:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_client, prefix=prefix)
    reader_store = RedisResponseCacheStore(reader_client, prefix=prefix)
    writer = _cache(writer_store, principal="verified-tenant-a", share_public=True)
    reader = _cache(reader_store, principal="verified-tenant-b", share_public=True)

    try:
        generation = writer.capture("tools/list", "")
        await writer.write(
            "tools/list",
            "",
            _result("tenant-a-private-tool", scope="private"),
            generation,
            "use",
        )

        assert await reader.read("tools/list", "") is None
    finally:
        await writer_store.clear()
        await _close(writer_client, reader_client)


@pytest.mark.anyio
async def test_redis_default_configuration_does_not_share_public_entries(
    redis_url: str,
) -> None:
    writer_client = Redis.from_url(redis_url)
    reader_client = Redis.from_url(redis_url)
    prefix = f"phase0-default-isolation:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_client, prefix=prefix)
    reader_store = RedisResponseCacheStore(reader_client, prefix=prefix)
    writer = _cache(writer_store, principal="verified-tenant-a", share_public=False)
    reader = _cache(reader_store, principal="verified-tenant-b", share_public=False)

    try:
        generation = writer.capture("tools/list", "")
        await writer.write("tools/list", "", _result("public-catalog"), generation, "use")

        assert await reader.read("tools/list", "") is None
    finally:
        await writer_store.clear()
        await _close(writer_client, reader_client)


@pytest.mark.anyio
async def test_redis_notification_invalidation_blocks_an_in_flight_stale_write(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-stale-write:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    cache = _cache(store, principal="verified-tenant-a", share_public=True)

    try:
        generation = cache.capture("tools/list", "")
        await cache.evict_for_notification(ToolListChangedNotification())
        await cache.write("tools/list", "", _result("stale-tool"), generation, "use")

        assert await cache.read("tools/list", "") is None
        assert [item async for item in client.scan_iter(match=f"{prefix}:*")] == []
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_clear_is_limited_to_the_store_namespace(redis_url: str) -> None:
    client = Redis.from_url(redis_url)
    prefix_a = f"phase0-clear-a:{uuid4().hex}"
    prefix_b = f"phase0-clear-b:{uuid4().hex}"
    store_a = RedisResponseCacheStore(client, prefix=prefix_a)
    store_b = RedisResponseCacheStore(client, prefix=prefix_b)
    key = CacheKey("tools/list", "", "partition")

    try:
        expiry = time.time() + 30
        await store_a.set(key, CacheEntry(_result("a"), "public", expiry))
        await store_b.set(key, CacheEntry(_result("b"), "public", expiry))

        await store_a.clear()

        assert await store_a.get(key) is None
        retained = await store_b.get(key)
        assert retained is not None
        assert retained.value.tools[0].name == "b"
    finally:
        await store_a.clear()
        await store_b.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_malformed_entry_degrades_to_miss_and_is_removed(redis_url: str) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-corrupt:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", "partition")
    redis_key = store._key(key)

    try:
        await client.set(redis_key, '{"schema_version":999,"value":{}}')

        assert await store.get(key) is None
        assert await client.exists(redis_key) == 0
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_notification_on_one_client_does_not_fence_another_clients_inflight_write(
    redis_url: str,
) -> None:
    """Characterize the SDK's per-client generation boundary over a shared store."""
    writer_client = Redis.from_url(redis_url)
    invalidator_client = Redis.from_url(redis_url)
    prefix = f"phase0-cross-client-generation:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_client, prefix=prefix)
    invalidator_store = RedisResponseCacheStore(invalidator_client, prefix=prefix)
    writer = _cache(writer_store, principal="verified-tenant-a", share_public=True)
    invalidator = _cache(
        invalidator_store,
        principal="verified-tenant-b",
        share_public=True,
    )

    try:
        # Client A starts a request and records generation 0 in its own coordinator.
        generation = writer.capture("tools/list", "")

        # Client B receives a notification and deletes the shared Redis key.
        # It has no local generation entry for A's in-flight request.
        await invalidator.evict_for_notification(ToolListChangedNotification())

        # A's local generation is still 0, so its late response can repopulate Redis.
        await writer.write(
            "tools/list",
            "",
            _result("late-stale-public-tool"),
            generation,
            "use",
        )

        resurrected = await invalidator.read("tools/list", "")
        assert resurrected is not None
        assert resurrected.tools[0].name == "late-stale-public-tool"
    finally:
        await writer_store.clear()
        await _close(writer_client, invalidator_client)


class _Phase0TokenVerifier:
    """Test verifier that supplies a verified subject to the SDK's real bearer middleware."""

    async def verify_token(self, token: str) -> AccessToken | None:
        principal = {
            "phase0-tenant-a-token": "tenant-a-subject",
            "phase0-tenant-b-token": "tenant-b-subject",
        }.get(token)
        if principal is None:
            return None
        return AccessToken(
            token=token,
            client_id="phase0-test-client",
            scopes=["tools:list"],
            subject=principal,
            claims={"iss": "https://phase0-issuer.example"},
        )


@pytest.mark.anyio
async def test_real_http_clients_with_verified_bearer_subjects_share_public_redis_entry(
    redis_url: str,
) -> None:
    """Exercise HTTP auth, SDK Client.list_tools, the oracle, and Redis as one connected system."""
    server_url = "http://127.0.0.1:8765/mcp"
    observed_principals: list[str] = []

    async def list_tools(
        ctx: ServerRequestContext,
        params: PaginatedRequestParams | None,
    ) -> ListToolsResult:
        assert ctx.request is not None
        principal = ctx.request.user.access_token.subject
        assert principal in {"tenant-a-subject", "tenant-b-subject"}
        observed_principals.append(principal)
        return ListToolsResult(
            tools=[
                Tool(
                    name=f"{principal}-private-tool",
                    input_schema={"type": "object", "properties": {}},
                )
            ],
            ttl_ms=60_000,
            cache_scope="public",
        )

    server = Server("Phase 0 authenticated cache fixture", on_list_tools=list_tools)
    app = server.streamable_http_app(
        json_response=True,
        auth=AuthSettings(
            issuer_url="https://phase0-issuer.example",
            resource_server_url=None,
            required_scopes=["tools:list"],
        ),
        token_verifier=_Phase0TokenVerifier(),
    )
    writer_client = Redis.from_url(redis_url)
    reader_client = Redis.from_url(redis_url)
    prefix = f"phase0-real-http-public:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_client, prefix=prefix)
    reader_store = RedisResponseCacheStore(reader_client, prefix=prefix)
    writer_config = CacheConfig(
        store=writer_store,
        partition="tenant-a-subject",
        target_id=server_url,
        default_ttl_ms=0,
        share_public=True,
    )
    reader_config = CacheConfig(
        store=reader_store,
        partition="tenant-b-subject",
        target_id=server_url,
        default_ttl_ms=0,
        share_public=True,
    )

    try:
        async with server.session_manager.run():
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="http://127.0.0.1:8765",
                headers={"Authorization": "Bearer unrecognized-phase0-token"},
            ) as invalid_http:
                denied = await invalid_http.post("/mcp", json={})
                assert denied.status_code == 401

            async with (
                httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(app=app),
                    base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer phase0-tenant-a-token"},
                ) as writer_http,
                httpx2.AsyncClient(
                    transport=httpx2.ASGITransport(app=app),
                    base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer phase0-tenant-b-token"},
                ) as reader_http,
            ):
                async with (
                    Client(
                        streamable_http_client(server_url, http_client=writer_http),
                        cache=writer_config,
                    ) as writer,
                    Client(
                        streamable_http_client(server_url, http_client=reader_http),
                        cache=reader_config,
                    ) as reader,
                ):
                    tenant_a_result = await writer.list_tools()
                    tenant_b_direct_result = await reader.list_tools(cache_mode="bypass")

                    assert [tool.name for tool in tenant_a_result.tools] == [
                        "tenant-a-subject-private-tool"
                    ]
                    assert [tool.name for tool in tenant_b_direct_result.tools] == [
                        "tenant-b-subject-private-tool"
                    ]
                    assert observed_principals == ["tenant-a-subject", "tenant-b-subject"]

                    report = evaluate_public_variance(
                        [
                            observe_python_sdk_result(
                                key=KEY,
                                server_identity=server_url,
                                protocol_revision=PROTOCOL_REVISION,
                                method="tools/list",
                                request_params=REQUEST_PARAMS,
                                verified_principal=observed_principals[0],
                                comparison_round="real-http-authenticated-round",
                                result=tenant_a_result,
                            ),
                            observe_python_sdk_result(
                                key=KEY,
                                server_identity=server_url,
                                protocol_revision=PROTOCOL_REVISION,
                                method="tools/list",
                                request_params=REQUEST_PARAMS,
                                verified_principal=observed_principals[1],
                                comparison_round="real-http-authenticated-round",
                                result=tenant_b_direct_result,
                            ),
                        ]
                    )
                    assert report["status"] == "PUBLIC_VARIANCE_DETECTED"

                    tenant_b_cached_result = await reader.list_tools()
                    assert [tool.name for tool in tenant_b_cached_result.tools] == [
                        "tenant-a-subject-private-tool"
                    ]
                    # Only two server requests occurred. The final tenant-B result came from Redis.
                    assert observed_principals == ["tenant-a-subject", "tenant-b-subject"]
    finally:
        await writer_store.clear()
        await reader_store.clear()
        await _close(writer_client, reader_client)


@pytest.mark.parametrize(
    "prefix",
    ["phase0:*", "phase0:?", "phase0:[ab]", r"phase0:\\*"],
)
async def test_redis_store_rejects_glob_metacharacters_in_prefix(prefix: str) -> None:
    with pytest.raises(ValueError, match="Redis glob metacharacters"):
        RedisResponseCacheStore(object(), prefix=prefix)


async def test_redis_store_does_not_persist_entries_without_freshness_expiry(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-no-expiry:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", "partition")

    try:
        await store.set(key, CacheEntry(_result("never-fresh"), "public", None))

        assert await client.exists(store._key(key)) == 0
        assert await store.get(key) is None
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_store_rejects_promoting_a_private_result_to_the_public_arm(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-scope-mismatch-set:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", "partition")

    try:
        private_result = _result("private-result", scope="private")
        with pytest.raises(ValueError, match="explicit public hint"):
            await store.set(
                key,
                CacheEntry(
                    value=private_result,
                    scope="public",
                    expires_at=time.time() + 30,
                ),
            )
        assert await client.exists(store._key(key)) == 0
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_store_treats_tampered_public_scope_with_private_result_as_a_miss(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-scope-mismatch-get:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", "partition")
    redis_key = store._key(key)

    try:
        await store.set(
            key,
            CacheEntry(
                value=_result("private-result", scope="private"),
                scope="private",
                expires_at=time.time() + 30,
            ),
        )
        raw = await client.get(redis_key)
        assert raw is not None
        payload = json.loads(raw)
        payload["scope"] = "public"
        await client.set(redis_key, json.dumps(payload), px=30_000)

        assert await store.get(key) is None
        assert await client.exists(redis_key) == 0
    finally:
        await store.clear()
        await client.aclose()


@pytest.mark.anyio
async def test_redis_store_preserves_unhinted_legacy_results_in_private_arm(
    redis_url: str,
) -> None:
    client = Redis.from_url(redis_url)
    prefix = f"phase0-legacy-private:{uuid4().hex}"
    store = RedisResponseCacheStore(client, prefix=prefix)
    key = CacheKey("tools/list", "", "partition")
    legacy_value = ListToolsResult.model_validate(
        {
            "tools": [
                {
                    "name": "legacy-tool",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ],
            "ttlMs": 30_000,
        }
    )

    try:
        assert legacy_value.cache_scope is None
        await store.set(
            key,
            CacheEntry(
                value=legacy_value,
                scope="private",
                expires_at=time.time() + 30,
            ),
        )
        loaded = await store.get(key)
        assert loaded is not None
        assert loaded.scope == "private"
        assert loaded.value.cache_scope is None
        assert loaded.value.tools[0].name == "legacy-tool"
    finally:
        await store.clear()
        await client.aclose()

