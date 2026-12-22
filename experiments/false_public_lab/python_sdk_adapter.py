"""Adapter from official MCP Python SDK cacheable results to the Phase 0 oracle.

The adapter intentionally depends only on the result object's stable Pydantic
surface. The integration tests install a pinned official SDK and exercise its
real cache coordinator and ResponseCacheStore protocol.
"""

from __future__ import annotations

from typing import Any

from .oracle import CacheObservation, build_observation


def observe_python_sdk_result(
    *,
    key: bytes,
    server_identity: str,
    protocol_revision: str,
    method: str,
    request_params: Any,
    verified_principal: str,
    comparison_round: str,
    result: Any,
    page_chain: Any | None = None,
    page_index: int | None = None,
    cursor: Any | None = None,
) -> CacheObservation:
    """Convert an official SDK cacheable Pydantic result into a redacted observation.

    verified_principal must come from trusted authentication middleware. It
    must never be copied from MCP request parameters or an unverified header.
    Cache hints are read from the parsed SDK model; raw bodies are fingerprinted
    and are not written to the returned evidence record.
    """
    model_dump = getattr(result, "model_dump", None)
    if not callable(model_dump):
        raise TypeError("result must expose the Pydantic model_dump method")

    cache_scope = getattr(result, "cache_scope", None)
    ttl_ms = getattr(result, "ttl_ms", None)
    if cache_scope not in ("public", "private"):
        raise ValueError("result.cache_scope must be 'public' or 'private'")
    if isinstance(ttl_ms, bool) or not isinstance(ttl_ms, int) or ttl_ms < 0:
        raise ValueError("result.ttl_ms must be a non-negative integer")

    response = model_dump(
        mode="json",
        by_alias=True,
        exclude={"ttl_ms", "cache_scope"},
    )
    return build_observation(
        key=key,
        server_identity=server_identity,
        protocol_revision=protocol_revision,
        method=method,
        request_params=request_params,
        verified_principal=verified_principal,
        comparison_round=comparison_round,
        cache_scope=cache_scope,
        ttl_ms=ttl_ms,
        response=response,
        page_chain=page_chain,
        page_index=page_index,
        cursor=cursor,
    )
