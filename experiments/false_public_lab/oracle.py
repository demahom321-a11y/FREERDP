"""Local-only oracle for detecting variance in MCP responses labelled public.

This is an experimental Phase 0 proof of concept. It compares observations made
under distinct, verified authorization contexts for the same server, protocol,
method, request, and pagination cursor. It never stores raw principals,
request parameters, or response bodies in its evidence report.

A variance finding means the tested response was not interchangeable across
the observed principals. It is not, by itself, proof that a real gateway served
one tenant's data to another tenant.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

_HEX_256 = re.compile(r"^[0-9a-f]{64}$")
_CACHEABLE_METHODS = frozenset(
    {
        "tools/list",
        "prompts/list",
        "resources/list",
        "resources/read",
        "resources/templates/list",
        "server/discover",
    }
)
CacheScope = Literal["public", "private"]


def _canonical_json(value: Any) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("fingerprint input must be finite JSON data") from exc


def fingerprint(key: bytes, *, domain: str, value: Any) -> str:
    """Return a domain-separated HMAC-SHA256 fingerprint for JSON-compatible data.

    Use one ephemeral run key for all compared observations in one experiment.
    Keep the key outside evidence artifacts. Do not reuse it across customers or
    independent investigations.
    """
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("fingerprint key must contain at least 32 bytes")
    if not isinstance(domain, str) or not domain.strip():
        raise ValueError("fingerprint domain must be a non-empty string")
    message = domain.encode("utf-8") + b"\x00" + _canonical_json(value)
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _validate_fingerprint(value: str, field: str) -> None:
    if not isinstance(value, str) or _HEX_256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256/HMAC hex fingerprint")


@dataclass(frozen=True, slots=True)
class CacheObservation:
    """A redacted observation; all identity and payload values are fingerprints."""

    server_fingerprint: str
    protocol_revision: str
    method: str
    request_fingerprint: str
    comparison_round_fingerprint: str
    principal_fingerprint: str
    cache_scope: CacheScope
    ttl_ms: int
    response_fingerprint: str
    page_chain_fingerprint: str | None = None
    page_index: int | None = None
    cursor_fingerprint: str | None = None

    def __post_init__(self) -> None:
        for field in (
            "server_fingerprint",
            "request_fingerprint",
            "comparison_round_fingerprint",
            "principal_fingerprint",
            "response_fingerprint",
        ):
            _validate_fingerprint(getattr(self, field), field)
        if self.page_chain_fingerprint is not None:
            _validate_fingerprint(self.page_chain_fingerprint, "page_chain_fingerprint")
        if self.cursor_fingerprint is not None:
            _validate_fingerprint(self.cursor_fingerprint, "cursor_fingerprint")
        if not isinstance(self.protocol_revision, str) or not self.protocol_revision.strip():
            raise ValueError("protocol_revision must be a non-empty string")
        if self.method not in _CACHEABLE_METHODS:
            raise ValueError(f"method is not cacheable under SEP-2549: {self.method!r}")
        if self.cache_scope not in ("public", "private"):
            raise ValueError("cache_scope must be 'public' or 'private'")
        if isinstance(self.ttl_ms, bool) or not isinstance(self.ttl_ms, int) or self.ttl_ms < 0:
            raise ValueError("ttl_ms must be a non-negative integer")
        if self.page_index is not None and (
            isinstance(self.page_index, bool)
            or not isinstance(self.page_index, int)
            or self.page_index < 0
        ):
            raise ValueError("page_index must be a non-negative integer")
        if (self.page_chain_fingerprint is None) != (self.page_index is None):
            raise ValueError("page_chain_fingerprint and page_index must be set together")


def build_observation(
    *,
    key: bytes,
    server_identity: str,
    protocol_revision: str,
    method: str,
    request_params: Any,
    verified_principal: str,
    comparison_round: str,
    cache_scope: CacheScope,
    ttl_ms: int,
    response: Any,
    page_chain: Any | None = None,
    page_index: int | None = None,
    cursor: Any | None = None,
) -> CacheObservation:
    """Create a redacted observation from values held by trusted test middleware."""
    if not isinstance(server_identity, str) or not server_identity:
        raise ValueError("server_identity must be non-empty")
    if not isinstance(verified_principal, str) or not verified_principal:
        raise ValueError("verified_principal must be non-empty")
    if not isinstance(comparison_round, str) or not comparison_round:
        raise ValueError("comparison_round must be non-empty")
    return CacheObservation(
        server_fingerprint=fingerprint(key, domain="mcp-cache/server/v1", value=server_identity),
        protocol_revision=protocol_revision,
        method=method,
        request_fingerprint=fingerprint(
            key,
            domain="mcp-cache/request/v1",
            value={"method": method, "params": request_params, "cursor": cursor},
        ),
        comparison_round_fingerprint=fingerprint(
            key, domain="mcp-cache/comparison-round/v1", value=comparison_round
        ),
        principal_fingerprint=fingerprint(
            key, domain="mcp-cache/principal/v1", value=verified_principal
        ),
        cache_scope=cache_scope,
        ttl_ms=ttl_ms,
        response_fingerprint=fingerprint(key, domain="mcp-cache/response/v1", value=response),
        page_chain_fingerprint=(
            fingerprint(
                key,
                domain="mcp-cache/page-chain/v1",
                value={
                    "page_chain": page_chain,
                    "server_identity": server_identity,
                    "protocol_revision": protocol_revision,
                    "method": method,
                    "request_params": request_params,
                    "verified_principal": verified_principal,
                    "comparison_round": comparison_round,
                },
            )
            if page_chain is not None
            else None
        ),
        page_index=page_index,
        cursor_fingerprint=(
            fingerprint(key, domain="mcp-cache/cursor/v1", value=cursor)
            if cursor is not None
            else None
        ),
    )


def _comparison_key(
    observation: CacheObservation,
) -> tuple[str, str, str, str, str, str | None]:
    return (
        observation.server_fingerprint,
        observation.protocol_revision,
        observation.method,
        observation.request_fingerprint,
        observation.comparison_round_fingerprint,
        observation.cursor_fingerprint,
    )


def evaluate_public_variance(observations: list[CacheObservation]) -> dict[str, Any]:
    """Compare only like-for-like observations made by distinct principals."""
    if not observations:
        return {
            "format": "mcp-cache-boundary.public-variance-report",
            "schema_version": 1,
            "status": "INDETERMINATE",
            "summary": {
                "observations": 0,
                "comparable_groups": 0,
                "cross_principal_groups": 0,
                "variant_groups": 0,
            },
            "findings": [],
            "limitations": ["No observations were supplied."],
        }

    grouped: dict[
        tuple[str, str, str, str, str, str | None], list[CacheObservation]
    ] = defaultdict(list)
    for observation in observations:
        if not isinstance(observation, CacheObservation):
            raise TypeError("observations must contain CacheObservation values")
        grouped[_comparison_key(observation)].append(observation)

    findings: list[dict[str, Any]] = []
    comparable_groups = 0
    cross_principal_groups = 0
    page_groups: dict[str, list[CacheObservation]] = defaultdict(list)

    for group_key, group in sorted(grouped.items(), key=lambda item: repr(item[0])):
        scopes = {item.cache_scope for item in group}
        principals = {item.principal_fingerprint for item in group}
        if len(scopes) != 1:
            findings.append(
                {
                    "rule_id": "MCP-CACHE-SCOPE-001",
                    "kind": "SCOPE_DISAGREEMENT",
                    "server_fingerprint": group_key[0],
                    "protocol_revision": group_key[1],
                    "method": group_key[2],
                    "request_fingerprint": group_key[3],
                    "comparison_round_fingerprint": group_key[4],
                    "principal_count": len(principals),
                    "scope_values": sorted(scopes),
                    "message": (
                        "Comparable observations disagree on cacheScope; review whether "
                        "this is an intentional context-specific policy."
                    ),
                }
            )
            continue
        if len(principals) < 2:
            continue
        comparable_groups += 1
        cross_principal_groups += 1
        if "public" not in scopes:
            continue
        response_fingerprints = {item.response_fingerprint for item in group}
        if len(response_fingerprints) > 1:
            findings.append(
                {
                    "rule_id": "MCP-CACHE-PUBLIC-001",
                    "kind": "PUBLIC_RESPONSE_VARIANCE",
                    "server_fingerprint": group_key[0],
                    "protocol_revision": group_key[1],
                    "method": group_key[2],
                    "request_fingerprint": group_key[3],
                    "comparison_round_fingerprint": group_key[4],
                    "cursor_fingerprint": group_key[5],
                    "principal_count": len(principals),
                    "response_variant_count": len(response_fingerprints),
                    "message": (
                        "The same request returned different response content across "
                        "verified principals while marked cacheScope=public."
                    ),
                }
            )

    for observation in observations:
        if observation.page_chain_fingerprint is not None:
            page_groups[observation.page_chain_fingerprint].append(observation)

    for chain_fingerprint, pages in sorted(page_groups.items()):
        scopes = {item.cache_scope for item in pages}
        if len(scopes) > 1:
            findings.append(
                {
                    "rule_id": "MCP-CACHE-PAGE-001",
                    "kind": "PAGINATION_SCOPE_INCONSISTENCY",
                    "page_chain_fingerprint": chain_fingerprint,
                    "page_count": len(pages),
                    "page_indices": sorted(
                        {item.page_index for item in pages if item.page_index is not None}
                    ),
                    "scope_values": sorted(scopes),
                    "message": (
                        "Pages in one list request disagree on cacheScope; SEP-2549 "
                        "requires one scope across all pages of that request."
                    ),
                }
            )

    public_variance = any(
        item["kind"] == "PUBLIC_RESPONSE_VARIANCE" for item in findings
    )
    scope_problem = any(
        item["kind"] in {"SCOPE_DISAGREEMENT", "PAGINATION_SCOPE_INCONSISTENCY"}
        for item in findings
    )
    if public_variance:
        status = "PUBLIC_VARIANCE_DETECTED"
    elif scope_problem:
        status = "SCOPE_INCONSISTENCY_DETECTED"
    elif cross_principal_groups == 0:
        status = "INDETERMINATE"
    else:
        status = "NO_PUBLIC_VARIANCE_OBSERVED"

    return {
        "format": "mcp-cache-boundary.public-variance-report",
        "schema_version": 1,
        "status": status,
        "summary": {
            "observations": len(observations),
            "comparable_groups": comparable_groups,
            "cross_principal_groups": cross_principal_groups,
            "variant_groups": sum(
                item["kind"] == "PUBLIC_RESPONSE_VARIANCE" for item in findings
            ),
        },
        "findings": findings,
        "limitations": [
            (
                "A variance finding shows that the tested response is not interchangeable "
                "across the observed principals."
            ),
            (
                "It does not alone prove that a shared cache served one principal's response "
                "to another."
            ),
            (
                "The experiment requires verified principal identities and comparable "
                "server/protocol/request context within a bounded comparison round."
            ),
            (
                "HMAC keys must remain outside evidence bundles and must be ephemeral per "
                "investigation."
            ),
            "Matching finite observations do not prove universal public invariance.",
        ],
    }


class SharedCacheSimulator:
    """Tiny deterministic model of public sharing versus private partitioning."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str, str, str], tuple[str, Any]] = {}

    def put(
        self,
        *,
        server_fingerprint: str,
        method: str,
        request_fingerprint: str,
        principal_fingerprint: str,
        cache_scope: CacheScope,
        value: Any,
    ) -> None:
        partition = "" if cache_scope == "public" else principal_fingerprint
        key = (server_fingerprint, method, request_fingerprint, partition)
        self._entries[key] = (principal_fingerprint, value)

    def get(
        self,
        *,
        server_fingerprint: str,
        method: str,
        request_fingerprint: str,
        principal_fingerprint: str,
        cache_scope: CacheScope,
    ) -> tuple[str, Any] | None:
        partition = "" if cache_scope == "public" else principal_fingerprint
        key = (server_fingerprint, method, request_fingerprint, partition)
        return self._entries.get(key)
