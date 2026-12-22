"""Run the Cache Boundary Lab oracle against the shared comparison fixture."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from pathlib import Path
from uuid import uuid4

from experiments.false_public_lab.oracle import evaluate_public_variance
from experiments.false_public_lab.python_sdk_adapter import observe_python_sdk_result
from experiments.false_public_lab.redis_store import RedisResponseCacheStore

import httpx2
from mcp import Client
from mcp.client.caching import CacheConfig
from mcp.client.streamable_http import streamable_http_client
from redis.asyncio import Redis

_PROTOCOL_REVISION = "2026-07-28"


async def _read_metrics(client: httpx2.AsyncClient, base_url: str) -> dict[str, int]:
    response = await client.get(f"{base_url}/_phase0/metrics")
    response.raise_for_status()
    payload = response.json()
    return {name: int(value) for name, value in payload.items()}


def _names(result: object) -> list[str]:
    tools = getattr(result, "tools", None)
    if not isinstance(tools, list):
        return []
    return [str(tool.name) for tool in tools]


async def _capture() -> dict[str, object]:
    base_url = os.environ.get("PHASE0_FIXTURE_BASE_URL", "http://127.0.0.1:8765")
    server_url = os.environ.get("PHASE0_AUTH_URL", f"{base_url}/auth/mcp")
    redis_url = os.environ["MCPRC_REDIS_URL"]
    token_a = os.environ.get("PHASE0_TOKEN_A", "phase0-tenant-a-token")
    token_b = os.environ.get("PHASE0_TOKEN_B", "phase0-tenant-b-token")

    writer_redis = Redis.from_url(redis_url)
    reader_redis = Redis.from_url(redis_url)
    prefix = f"phase0-competitor-oracle:{uuid4().hex}"
    writer_store = RedisResponseCacheStore(writer_redis, prefix=prefix)
    reader_store = RedisResponseCacheStore(reader_redis, prefix=prefix)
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
        async with httpx2.AsyncClient(timeout=10.0) as probe:
            invalid = await probe.post(
                server_url,
                json={},
                headers={"Authorization": "Bearer invalid-phase0-token"},
            )
            before = await _read_metrics(probe, base_url)

        async with (
            httpx2.AsyncClient(
                timeout=20.0,
                headers={"Authorization": f"Bearer {token_a}"},
            ) as writer_http,
            httpx2.AsyncClient(
                timeout=20.0,
                headers={"Authorization": f"Bearer {token_b}"},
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

                tenant_a_names = _names(tenant_a_result)
                tenant_b_direct_names = _names(tenant_b_direct_result)
                if not tenant_a_names or not tenant_b_direct_names:
                    raise RuntimeError("The fixture returned an empty tool listing.")
                if tenant_a_names == tenant_b_direct_names:
                    raise RuntimeError("The fixture did not produce principal-dependent listings.")
                if (
                    tenant_a_result.cache_scope != "public"
                    or tenant_b_direct_result.cache_scope != "public"
                ):
                    raise RuntimeError(
                        "The fixture did not preserve the intended public classification."
                    )

                key = secrets.token_bytes(32)
                comparison_round = str(uuid4())
                oracle_report = evaluate_public_variance(
                    [
                        observe_python_sdk_result(
                            key=key,
                            server_identity=server_url,
                            protocol_revision=_PROTOCOL_REVISION,
                            method="tools/list",
                            request_params={"cursor": None},
                            verified_principal="tenant-a-subject",
                            comparison_round=comparison_round,
                            result=tenant_a_result,
                        ),
                        observe_python_sdk_result(
                            key=key,
                            server_identity=server_url,
                            protocol_revision=_PROTOCOL_REVISION,
                            method="tools/list",
                            request_params={"cursor": None},
                            verified_principal="tenant-b-subject",
                            comparison_round=comparison_round,
                            result=tenant_b_direct_result,
                        ),
                    ]
                )
                after_direct = await _read_metrics(writer_http, base_url)
                tenant_b_cached_result = await reader.list_tools()
                after_cached = await _read_metrics(reader_http, base_url)

                replayed_names = _names(tenant_b_cached_result)
                cross_principal_replay = replayed_names == tenant_a_names
                no_new_server_request_on_replay = after_cached == after_direct

        metrics_delta = {
            name: after_direct.get(name, 0) - before.get(name, 0)
            for name in ("tenant_a", "tenant_b")
        }
        passed = (
            invalid.status_code == 401
            and oracle_report["status"] == "PUBLIC_VARIANCE_DETECTED"
            and cross_principal_replay
            and no_new_server_request_on_replay
            and metrics_delta["tenant_a"] > 0
            and metrics_delta["tenant_b"] > 0
        )
        return {
            "status": "PASS" if passed else "FAIL",
            "oracle": oracle_report,
            "invalid_bearer_http_status": invalid.status_code,
            "redis_cross_principal_public_replay": cross_principal_replay,
            "replay_did_not_reach_server": no_new_server_request_on_replay,
            "server_tool_list_call_delta": metrics_delta,
            "response_names_differ_between_principals": tenant_a_names != tenant_b_direct_names,
            "raw_principals_tokens_and_response_bodies_written": False,
        }
    finally:
        await writer_store.clear()
        await reader_store.clear()
        await writer_redis.aclose()
        await reader_redis.aclose()


def main() -> None:
    output_root = Path(os.environ.get("MCPRC_COMPARISON_OUT", "phase0-comparison-results"))
    output = output_root / "oracle" / "oracle-capture.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    report = asyncio.run(_capture())
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Oracle evidence written to {output}")
    if report["status"] != "PASS":
        raise SystemExit("The principal-variance/shared-Redis oracle did not pass.")


if __name__ == "__main__":
    main()
