"""Domain-separated, non-reversible fingerprints for MCP context bindings."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Literal

FingerprintDimension = Literal["authorization_context", "server_identity", "tool_catalog"]


def context_fingerprint(secret: bytes, dimension: FingerprintDimension, value: Any) -> str:
    """Return a stable HMAC-SHA-256 fingerprint for a canonical JSON value.

    Use a host-held key of at least 256 bits. The HMAC key must be shared only
    by workers that intentionally share one fence authority. The dimension is
    domain-separated so identical JSON in two dimensions cannot collide.

    The helper never stores or returns ``value``. Callers must still construct
    ``value`` from trusted middleware; do not pass access tokens or model-supplied
    claims. Use effective issuer/subject/tenant/audience/scope/policy
    identifiers for authorization context and canonical tool definitions for
    the catalog dimension.
    """
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("secret must contain at least 32 bytes")
    if dimension not in {"authorization_context", "server_identity", "tool_catalog"}:
        raise ValueError("unsupported context fingerprint dimension")
    try:
        canonical = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ValueError("context fingerprint value must be finite JSON data") from exc

    domain = f"mcp-release-check/context-fingerprint/v1\0{dimension}\0".encode("ascii")
    return hmac.new(secret, domain + canonical, hashlib.sha256).hexdigest()
