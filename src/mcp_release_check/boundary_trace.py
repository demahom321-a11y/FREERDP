"""Bounded, credential-free correlation of MCP authorization and delivery boundaries.

This is an evidence model, not middleware or a policy engine. Callers must
supply fingerprints and decisions from trusted components. Raw credentials,
claims, parameters, and results are deliberately not representable here.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

FORMAT: Final[str] = "mcp-release-check.boundary-trace"
SCHEMA_VERSION: Final[int] = 1
MAX_TRACE_BYTES: Final[int] = 32 * 1024
MAX_OBSERVATIONS: Final[int] = 3

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_METHOD = re.compile(r"^[a-z][A-Za-z0-9._/-]{0,127}$")
_REASON = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_STAGE_ORDER: Final[tuple[TraceStage, ...]]


class TraceStage(StrEnum):
    """The three boundaries that a trace correlates."""

    CACHE_GATEWAY = "cache_gateway"
    SERVER_AUTHORIZATION = "server_authorization"
    RECIPIENT = "recipient"


class BoundaryDecision(StrEnum):
    """Decision recorded by a trusted component."""

    ALLOW = "allow"
    DENY = "deny"
    UNKNOWN = "unknown"


class CacheMode(StrEnum):
    """How the cache/gateway boundary handled this request."""

    HIT = "hit"
    MISS = "miss"
    BYPASS = "bypass"
    NOT_USED = "not_used"


class BoundaryTraceStatus(StrEnum):
    """Conservative aggregate outcome; incomplete traces never pass."""

    DELIVERED = "delivered"
    DENIED = "denied"
    INDETERMINATE = "indeterminate"


_STAGE_ORDER = (
    TraceStage.CACHE_GATEWAY,
    TraceStage.SERVER_AUTHORIZATION,
    TraceStage.RECIPIENT,
)


def _require_text(value: object, field: str, pattern: re.Pattern[str] = _IDENTIFIER) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{field} must be a bounded, non-empty safe identifier")
    return value


def _require_digest(value: object, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 hex digest")
    return value


def _enum_value(enum_type: type[StrEnum], value: object, field: str) -> StrEnum:
    try:
        return enum_type(value)  # type: ignore[call-arg]
    except (TypeError, ValueError) as exc:
        raise ValueError(f"unsupported {field}: {value!r}") from exc


@dataclass(frozen=True, slots=True)
class BoundaryContext:
    """Non-secret fingerprints identifying the authorization and contract state."""

    authorization_context_fingerprint: str
    server_identity_fingerprint: str
    protocol_revision: str
    tool_catalog_fingerprint: str
    tool_schema_fingerprint: str | None = None

    def __post_init__(self) -> None:
        _require_digest(self.authorization_context_fingerprint, "authorization_context_fingerprint")
        _require_digest(self.server_identity_fingerprint, "server_identity_fingerprint")
        _require_digest(self.tool_catalog_fingerprint, "tool_catalog_fingerprint")
        _require_digest(self.tool_schema_fingerprint, "tool_schema_fingerprint", optional=True)
        _require_text(self.protocol_revision, "protocol_revision")


@dataclass(frozen=True, slots=True)
class BoundaryRequest:
    """Safe request metadata; parameters and result bodies are never stored."""

    request_id: str
    method: str
    transport: str
    tool_name: str | None = None
    request_fingerprint: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.request_id, "request_id")
        if not isinstance(self.method, str) or not _METHOD.fullmatch(self.method):
            raise ValueError("method must be a bounded MCP method identifier")
        if not isinstance(self.transport, str) or self.transport not in {
            "stdio",
            "streamable_http",
        }:
            raise ValueError("transport must be 'stdio' or 'streamable_http'")
        if self.tool_name is not None:
            _require_text(self.tool_name, "tool_name")
        _require_digest(self.request_fingerprint, "request_fingerprint", optional=True)


@dataclass(frozen=True, slots=True)
class BoundaryObservation:
    """One ordered decision from a cache/gateway, server, or final recipient."""

    stage: TraceStage
    decision: BoundaryDecision
    sequence: int
    reason_code: str | None = None
    cache_mode: CacheMode | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", _enum_value(TraceStage, self.stage, "stage"))
        object.__setattr__(
            self, "decision", _enum_value(BoundaryDecision, self.decision, "decision")
        )
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int):
            raise TypeError("sequence must be an integer")
        if not 1 <= self.sequence <= 9_007_199_254_740_991:
            raise ValueError("sequence must be a positive safe integer")
        if self.reason_code is not None and (
            not isinstance(self.reason_code, str) or not _REASON.fullmatch(self.reason_code)
        ):
            raise ValueError("reason_code must be a short machine-readable code")
        if self.cache_mode is not None:
            object.__setattr__(
                self, "cache_mode", _enum_value(CacheMode, self.cache_mode, "cache_mode")
            )
        if self.stage is not TraceStage.CACHE_GATEWAY and self.cache_mode is not None:
            raise ValueError("cache_mode is only valid for the cache_gateway stage")


@dataclass(frozen=True, slots=True)
class BoundaryTrace:
    """A bounded trace correlating one MCP request across three trust boundaries.

    A complete DELIVERED verdict requires an explicit ALLOW at all three
    stages. Missing or unknown observations remain INDETERMINATE. A DENY at
    any stage is decisive. The trace intentionally has no fields for tokens,
    raw claims, request parameters, prompts, tool results, or response bodies.
    """

    trace_id: str
    context: BoundaryContext
    request: BoundaryRequest
    observations: tuple[BoundaryObservation, ...]

    def __post_init__(self) -> None:
        _require_text(self.trace_id, "trace_id")
        if not isinstance(self.context, BoundaryContext):
            raise TypeError("context must be a BoundaryContext")
        if not isinstance(self.request, BoundaryRequest):
            raise TypeError("request must be a BoundaryRequest")
        if not isinstance(self.observations, (tuple, list)):
            raise TypeError("observations must be a sequence")
        observations = tuple(self.observations)
        if len(observations) > MAX_OBSERVATIONS:
            raise ValueError(f"observations cannot exceed {MAX_OBSERVATIONS}")
        if any(not isinstance(item, BoundaryObservation) for item in observations):
            raise TypeError("every observation must be a BoundaryObservation")
        stages = tuple(item.stage for item in observations)
        if len(set(stages)) != len(stages):
            raise ValueError("each trace stage may appear at most once")
        order = tuple(_STAGE_ORDER.index(stage) for stage in stages)
        if order != tuple(sorted(order)):
            raise ValueError(
                "observations must follow cache_gateway, server_authorization, recipient order"
            )
        sequences = tuple(item.sequence for item in observations)
        if sequences != tuple(sorted(sequences)) or len(set(sequences)) != len(sequences):
            raise ValueError("observation sequence values must be strictly increasing")
        object.__setattr__(self, "observations", observations)

    @property
    def status(self) -> BoundaryTraceStatus:
        """Return a conservative aggregate verdict from the recorded observations."""
        decisions = {item.stage: item.decision for item in self.observations}
        if BoundaryDecision.DENY in decisions.values():
            return BoundaryTraceStatus.DENIED
        if set(decisions) != set(_STAGE_ORDER):
            return BoundaryTraceStatus.INDETERMINATE
        if any(decisions[stage] is not BoundaryDecision.ALLOW for stage in _STAGE_ORDER):
            return BoundaryTraceStatus.INDETERMINATE
        return BoundaryTraceStatus.DELIVERED

    def to_dict(self) -> dict[str, Any]:
        """Return the versioned, allowlisted evidence document."""
        return {
            "format": FORMAT,
            "schema_version": SCHEMA_VERSION,
            "trace_id": self.trace_id,
            "context": {
                "authorization_context_fingerprint": self.context.authorization_context_fingerprint,
                "server_identity_fingerprint": self.context.server_identity_fingerprint,
                "protocol_revision": self.context.protocol_revision,
                "tool_catalog_fingerprint": self.context.tool_catalog_fingerprint,
                "tool_schema_fingerprint": self.context.tool_schema_fingerprint,
            },
            "request": {
                "request_id": self.request.request_id,
                "method": self.request.method,
                "transport": self.request.transport,
                "tool_name": self.request.tool_name,
                "request_fingerprint": self.request.request_fingerprint,
            },
            "observations": [
                {
                    "stage": item.stage.value,
                    "decision": item.decision.value,
                    "sequence": item.sequence,
                    "reason_code": item.reason_code,
                    "cache_mode": None if item.cache_mode is None else item.cache_mode.value,
                }
                for item in self.observations
            ],
            "status": self.status.value,
        }

    def to_json(self) -> str:
        """Serialize deterministically and enforce the evidence size bound."""
        encoded = json.dumps(
            self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        if len(encoded.encode("utf-8")) > MAX_TRACE_BYTES:
            raise ValueError(f"serialized boundary trace exceeds {MAX_TRACE_BYTES} bytes")
        return encoded

    @property
    def sha256(self) -> str:
        """Return an integrity digest of the canonical serialized trace."""
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()

    @classmethod
    def from_json(cls, document: str) -> BoundaryTrace:
        """Parse only the versioned allowlist; reject duplicate and unknown fields."""
        if not isinstance(document, str):
            raise TypeError("document must be text")
        if len(document.encode("utf-8")) > MAX_TRACE_BYTES:
            raise ValueError(f"boundary trace exceeds {MAX_TRACE_BYTES} bytes")

        def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"duplicate JSON key: {key}")
                result[key] = value
            return result

        try:
            payload = json.loads(document, object_pairs_hook=unique_object)
        except (json.JSONDecodeError, UnicodeEncodeError) as exc:
            raise ValueError("invalid boundary trace JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("boundary trace must be a JSON object")
        _exact_fields(
            payload,
            {
                "format",
                "schema_version",
                "trace_id",
                "context",
                "request",
                "observations",
                "status",
            },
            "trace",
        )
        schema_version = payload["schema_version"]
        if (
            payload["format"] != FORMAT
            or isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != SCHEMA_VERSION
        ):
            raise ValueError("unsupported boundary trace format or schema version")
        if not isinstance(payload["context"], dict):
            raise ValueError("context must be an object")
        if not isinstance(payload["request"], dict):
            raise ValueError("request must be an object")
        _exact_fields(
            payload["context"],
            {
                "authorization_context_fingerprint",
                "server_identity_fingerprint",
                "protocol_revision",
                "tool_catalog_fingerprint",
                "tool_schema_fingerprint",
            },
            "context",
        )
        _exact_fields(
            payload["request"],
            {"request_id", "method", "transport", "tool_name", "request_fingerprint"},
            "request",
        )
        if not isinstance(payload["observations"], list):
            raise ValueError("observations must be an array")
        observations: list[BoundaryObservation] = []
        for index, item in enumerate(payload["observations"]):
            if not isinstance(item, dict):
                raise ValueError(f"observations[{index}] must be an object")
            _exact_fields(
                item,
                {"stage", "decision", "sequence", "reason_code", "cache_mode"},
                f"observations[{index}]",
            )
            observations.append(BoundaryObservation(**item))
        trace = cls(
            trace_id=payload["trace_id"],
            context=BoundaryContext(**payload["context"]),
            request=BoundaryRequest(**payload["request"]),
            observations=tuple(observations),
        )
        if payload["status"] != trace.status.value:
            raise ValueError("serialized status does not match the derived trace status")
        return trace


def _exact_fields(payload: dict[str, Any], expected: set[str], field: str) -> None:
    actual = set(payload)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        raise ValueError(f"{field} fields mismatch (missing={missing}, unknown={unknown})")
