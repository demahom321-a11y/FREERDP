from __future__ import annotations

from importlib.metadata import version

import pytest

pytest.importorskip("mcp.client.caching")

from mcp.client.caching import (  # noqa: E402
    CacheConfig,
    ClientResponseCache,
    InMemoryResponseCacheStore,
)
from mcp_types import ListToolsResult, ToolListChangedNotification  # noqa: E402

from experiments.false_public_lab.oracle import evaluate_public_variance  # noqa: E402
from experiments.false_public_lab.python_sdk_adapter import (  # noqa: E402
    observe_python_sdk_result,
)

KEY = b"pinned-python-sdk-adapter-test-key-32-bytes-minimum"
PROTOCOL_REVISION = "2026-07-28"
SERVER_ID = "synthetic://python-sdk-cache-adapter"
REQUEST_PARAMS = {"cursor": None}
ROUND = "python-sdk-integration-round"


def _list_result(tool_name: str, *, scope: str = "public") -> ListToolsResult:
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


def _client_cache(
    store: InMemoryResponseCacheStore,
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
        arm_id="same-synthetic-server",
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


def test_pinned_official_sdk_version_and_cache_config_contract() -> None:
    assert version("mcp") == "2.4.1"

    store = InMemoryResponseCacheStore()
    config = CacheConfig(
        store=store,
        partition="verified-subject-1",
        target_id=SERVER_ID,
        share_public=True,
    )

    assert config.store is store
    assert config.partition == "verified-subject-1"
    assert config.share_public is True


def test_oracle_adapts_real_sdk_results_and_detects_public_variance() -> None:
    tenant_a = _list_result("tenant-a-private-tool")
    tenant_b = _list_result("tenant-b-private-tool")

    report = evaluate_public_variance(
        [
            _observation("verified-tenant-a", tenant_a),
            _observation("verified-tenant-b", tenant_b),
        ]
    )

    assert report["status"] == "PUBLIC_VARIANCE_DETECTED"
    assert report["findings"][0]["rule_id"] == "MCP-CACHE-PUBLIC-001"
    serialized = str(report)
    assert "tenant-a-private-tool" not in serialized
    assert "tenant-b-private-tool" not in serialized


@pytest.mark.anyio
async def test_real_sdk_coordinator_shares_public_entry_when_explicitly_enabled() -> None:
    store = InMemoryResponseCacheStore()
    cache_a = _client_cache(store, principal="verified-tenant-a", share_public=True)
    cache_b = _client_cache(store, principal="verified-tenant-b", share_public=True)
    result_a = _list_result("tenant-a-private-tool")

    generation = cache_a.capture("tools/list", "")
    await cache_a.write("tools/list", "", result_a, generation, "use")

    served_to_b = await cache_b.read("tools/list", "")

    assert served_to_b is not None
    assert served_to_b.tools[0].name == "tenant-a-private-tool"


@pytest.mark.anyio
async def test_real_sdk_does_not_share_even_public_entries_by_default() -> None:
    store = InMemoryResponseCacheStore()
    cache_a = _client_cache(store, principal="verified-tenant-a", share_public=False)
    cache_b = _client_cache(store, principal="verified-tenant-b", share_public=False)
    result_a = _list_result("tenant-a-public-catalog")

    generation = cache_a.capture("tools/list", "")
    await cache_a.write("tools/list", "", result_a, generation, "use")

    assert await cache_b.read("tools/list", "") is None


@pytest.mark.anyio
async def test_real_sdk_never_shares_private_result_even_when_public_sharing_is_enabled() -> None:
    store = InMemoryResponseCacheStore()
    cache_a = _client_cache(store, principal="verified-tenant-a", share_public=True)
    cache_b = _client_cache(store, principal="verified-tenant-b", share_public=True)
    result_a = _list_result("tenant-a-private-tool", scope="private")

    generation = cache_a.capture("tools/list", "")
    await cache_a.write("tools/list", "", result_a, generation, "use")

    assert await cache_b.read("tools/list", "") is None


@pytest.mark.anyio
async def test_real_sdk_zero_ttl_result_is_not_stored() -> None:
    store = InMemoryResponseCacheStore()
    cache = _client_cache(store, principal="verified-tenant-a", share_public=True)
    result = ListToolsResult.model_validate(
        {
            "tools": [{"name": "zero-ttl", "inputSchema": {"type": "object", "properties": {}}}],
            "ttlMs": 0,
            "cacheScope": "public",
        }
    )

    generation = cache.capture("tools/list", "")
    await cache.write("tools/list", "", result, generation, "use")

    assert await cache.read("tools/list", "") is None

@pytest.mark.anyio
async def test_real_sdk_notification_invalidation_blocks_an_in_flight_stale_write() -> None:
    store = InMemoryResponseCacheStore()
    cache = _client_cache(store, principal="verified-tenant-a", share_public=True)
    stale_result = _list_result("stale-tool")

    generation = cache.capture("tools/list", "")
    await cache.evict_for_notification(ToolListChangedNotification())
    await cache.write("tools/list", "", stale_result, generation, "use")

    assert await cache.read("tools/list", "") is None

