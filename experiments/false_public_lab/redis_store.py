"""Redis-backed implementation of the official MCP Python SDK ResponseCacheStore protocol.

This adapter is an experimental Phase 0 reference implementation. The SDK
coordinator remains responsible for authorization partitions, public/private
arms, TTL policy, and invalidation generations. Redis provides durable,
atomic per-key operations shared by separate SDK clients/processes.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from typing import Any

from mcp.client.caching import CacheEntry, CacheKey
from mcp_types import (
    DiscoverResult,
    ListPromptsResult,
    ListResourcesResult,
    ListResourceTemplatesResult,
    ListToolsResult,
    ReadResourceResult,
)

_RESULT_MODELS = {
    "server/discover": DiscoverResult,
    "tools/list": ListToolsResult,
    "prompts/list": ListPromptsResult,
    "resources/list": ListResourcesResult,
    "resources/templates/list": ListResourceTemplatesResult,
    "resources/read": ReadResourceResult,
}
_SCHEMA_VERSION = 1


class RedisResponseCacheStore:
    """Redis adapter for the MCP SDK ResponseCacheStore protocol.

    A Redis client compatible with redis.asyncio.Redis is injected, keeping
    the redis-py dependency optional for users of the rest of the lab.

    The cache key is a SHA-256 digest of a canonical JSON tuple containing the
    method, params discriminator, and coordinator-computed partition. This
    avoids delimiter collisions and does not expose raw partition identifiers
    in Redis key names. Cached values remain in Redis and therefore still
    require normal Redis authentication, network isolation, and TLS controls.
    """

    def __init__(self, client: Any, *, prefix: str = "mcp-cache-boundary:v1") -> None:
        if not isinstance(prefix, str) or not prefix.strip():
            raise ValueError("prefix must be a non-empty string")
        normalized_prefix = prefix.rstrip(":")
        if not normalized_prefix:
            raise ValueError("prefix must contain a non-colon character")
        if any(character in normalized_prefix for character in "*?[]\\"):
            raise ValueError("prefix must not contain Redis glob metacharacters")
        self._client = client
        self._prefix = normalized_prefix

    def _key(self, key: CacheKey) -> str:
        identity = json.dumps(
            [key.method, key.params_key, key.partition],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        digest = hashlib.sha256(identity).hexdigest()
        return f"{self._prefix}:{digest}"

    async def get(self, key: CacheKey) -> CacheEntry | None:
        redis_key = self._key(key)
        raw = await self._client.get(redis_key)
        if raw is None:
            return None

        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("cached Redis entry must be an object")
            if payload.get("schema_version") != _SCHEMA_VERSION:
                raise ValueError("unsupported Redis cache entry schema")
            model = _RESULT_MODELS.get(key.method)
            if model is None or payload.get("model") != model.__name__:
                raise ValueError("cached result model does not match the MCP method")

            value = model.model_validate(payload["value"])
            scope = payload["scope"]
            expires_at = payload["expires_at"]
            if scope not in ("public", "private"):
                raise ValueError("invalid cache scope")
            if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
            ):
                raise ValueError("invalid cache expiry")
            if value.cache_scope not in (None, "public", "private"):
                raise ValueError("invalid result cache scope")
            # A public-arm entry is shareable across authorization partitions.
            # Never trust stored scope metadata to promote a result with no
            # public hint (or an explicit private hint). Private entries may
            # wrap a public or unhinted result when a legacy protocol era
            # deliberately forces all results into the private arm.
            if scope == "public" and value.cache_scope != "public":
                raise ValueError("public cache entry contains a result without a public hint")
            return CacheEntry(
                value=value,
                scope=scope,
                expires_at=None if expires_at is None else float(expires_at),
            )
        except (KeyError, TypeError, ValueError):
            # The SDK contract treats malformed or wrong-shape serialized
            # entries as misses, not failed MCP calls.
            await self._client.delete(redis_key)
            return None

    async def set(self, key: CacheKey, entry: CacheEntry) -> None:
        model = _RESULT_MODELS.get(key.method)
        if model is None or not isinstance(entry.value, model):
            raise TypeError("entry value type does not match the MCP cacheable method")
        if entry.scope not in ("public", "private"):
            raise ValueError("entry scope must be public or private")
        # A legacy protocol may intentionally put a public-hinted or unhinted
        # result in the private arm; the reverse is never safe because public
        # entries can be shared across authorization partitions.
        if entry.value.cache_scope not in (None, "public", "private"):
            raise ValueError("entry value has an invalid cache scope")
        if entry.scope == "public" and entry.value.cache_scope != "public":
            raise ValueError("public cache entry requires an explicit public hint")
        if entry.expires_at is not None and (
            isinstance(entry.expires_at, bool)
            or not isinstance(entry.expires_at, (int, float))
            or not math.isfinite(entry.expires_at)
        ):
            raise ValueError("entry expiry must be a finite number or None")

        payload = {
            "schema_version": _SCHEMA_VERSION,
            "model": model.__name__,
            "scope": entry.scope,
            "expires_at": entry.expires_at,
            "value": entry.value.model_dump(mode="json", by_alias=True),
        }
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

        redis_key = self._key(key)
        if entry.expires_at is None:
            # The SDK contract defines None as never fresh; do not retain an
            # unservable entry indefinitely in a persistent store.
            await self._client.delete(redis_key)
            return

        remaining_ms = math.ceil((entry.expires_at - time.time()) * 1000)
        if remaining_ms <= 0:
            await self._client.delete(redis_key)
            return
        await self._client.set(redis_key, encoded, px=remaining_ms)

    async def delete(self, key: CacheKey) -> None:
        await self._client.delete(self._key(key))

    async def clear(self) -> None:
        pattern = f"{self._prefix}:*"
        async for redis_key in self._client.scan_iter(match=pattern):
            await self._client.delete(redis_key)
