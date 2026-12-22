"""Conservative equivalence checks for trusted MCP authorization contexts.

This module does not authenticate tokens or decide application authorization.
It compares context facts supplied by trusted host middleware and can produce a
keyed, non-reversible fingerprint suitable for a ContextBinding.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from .fingerprints import context_fingerprint

_CONTEXT_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "issuer",
        "subject",
        "oauth_client_id",
        "audiences",
        "tenant",
        "effective_scopes",
        "roles",
        "entitlements",
        "policy_revision",
        "authentication_context",
    }
)

DEFAULT_EQUIVALENCE_DIMENSIONS: Final[tuple[str, ...]] = (
    "issuer",
    "subject",
    "oauth_client_id",
    "audiences",
    "tenant",
    "effective_scopes",
    "roles",
    "policy_revision",
)


class ContextEquivalenceStatus(StrEnum):
    """Three-valued answer: known same, known different, or insufficient facts."""

    EQUIVALENT = "equivalent"
    DIFFERENT = "different"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True, slots=True)
class AuthorizationContext:
    """Security-relevant facts projected by trusted host authentication middleware.

    None means a dimension was not observed or could not be trusted.
    An empty tuple means the dimension was observed and is explicitly empty.
    Credential material and token-lifetime metadata (access token, refresh
    token, jti, iat and exp) are deliberately not represented: rotating a
    credential without changing effective authorization should not by itself
    make two contexts different.

    Values must be derived by the host from verified identity and policy
    sources. Never construct this object from caller-supplied JSON claims.
    """

    issuer: str | None
    subject: str | None
    oauth_client_id: str | None
    audiences: tuple[str, ...] | None
    tenant: str | None
    effective_scopes: tuple[str, ...] | None
    roles: tuple[str, ...] | None
    policy_revision: str | int | None
    entitlements: tuple[str, ...] | None = None
    authentication_context: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        for name in ("issuer", "subject", "oauth_client_id", "tenant"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string or None")

        for name in (
            "audiences",
            "effective_scopes",
            "roles",
            "entitlements",
            "authentication_context",
        ):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, (str, bytes)) or not isinstance(
                value, (tuple, list, set, frozenset)
            ):
                raise TypeError(f"{name} must be a sequence of strings or None")
            normalized: set[str] = set()
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f"{name} entries must be non-empty strings")
                normalized.add(item)
            object.__setattr__(self, name, tuple(sorted(normalized)))

        revision = self.policy_revision
        if revision is not None:
            if isinstance(revision, bool) or not isinstance(revision, (str, int)):
                raise TypeError(
                    "policy_revision must be a non-negative integer, string, or None"
                )
            if isinstance(revision, int) and revision < 0:
                raise ValueError("policy_revision must be non-negative")
            if isinstance(revision, str) and not revision.strip():
                raise ValueError("policy_revision must be a non-empty string or None")

    def _canonical_document(self, dimensions: tuple[str, ...]) -> dict[str, object]:
        """Return only selected, normalized dimensions; never includes credentials."""
        return {
            "format": "mcp-release-check/authorization-context/v1",
            **{name: getattr(self, name) for name in dimensions},
        }


@dataclass(frozen=True, slots=True)
class ContextEquivalencePolicy:
    """Select which trusted dimensions determine effective-context equality.

    The default policy compares issuer, subject, OAuth client, resource
    audiences, tenant, effective scopes, roles, and the host policy revision.
    Applications may add entitlements or authentication_context when those
    dimensions affect access decisions.
    """

    dimensions: tuple[str, ...] = DEFAULT_EQUIVALENCE_DIMENSIONS

    def __post_init__(self) -> None:
        if isinstance(self.dimensions, (str, bytes)) or not self.dimensions:
            raise ValueError("dimensions must be a non-empty sequence of known names")
        if len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("dimensions must not contain duplicates")
        unknown = tuple(name for name in self.dimensions if name not in _CONTEXT_FIELDS)
        if unknown:
            raise ValueError(f"unsupported context dimensions: {', '.join(unknown)}")


@dataclass(frozen=True, slots=True)
class ContextEquivalenceVerdict:
    """Safe comparison output; it contains dimension names, never values."""

    status: ContextEquivalenceStatus
    changed_dimensions: tuple[str, ...]
    unknown_dimensions: tuple[str, ...]

    @property
    def equivalent(self) -> bool:
        return self.status is ContextEquivalenceStatus.EQUIVALENT


class ContextEquivalenceOracle:
    """Compare authorization contexts without confusing credential rotation.

    A known difference is decisive even if another dimension is missing.
    Otherwise, any missing required dimension makes the answer indeterminate.
    Only complete equality over the configured dimensions returns equivalent.
    """

    def __init__(self, policy: ContextEquivalencePolicy | None = None) -> None:
        self.policy = policy or ContextEquivalencePolicy()

    def compare(
        self,
        previous: AuthorizationContext,
        candidate: AuthorizationContext,
    ) -> ContextEquivalenceVerdict:
        changed: list[str] = []
        unknown: list[str] = []

        for dimension in self.policy.dimensions:
            before = getattr(previous, dimension)
            after = getattr(candidate, dimension)
            if before is None or after is None:
                unknown.append(dimension)
            elif before != after:
                changed.append(dimension)

        if changed:
            status = ContextEquivalenceStatus.DIFFERENT
        elif unknown:
            status = ContextEquivalenceStatus.INDETERMINATE
        else:
            status = ContextEquivalenceStatus.EQUIVALENT

        return ContextEquivalenceVerdict(
            status=status,
            changed_dimensions=tuple(changed),
            unknown_dimensions=tuple(unknown),
        )

    def fingerprint(self, context: AuthorizationContext, *, secret: bytes) -> str:
        """Create a host-keyed HMAC over the selected context dimensions.

        The function refuses incomplete contexts rather than fingerprinting
        missing facts as if they were known empty values.
        """
        missing = tuple(
            name for name in self.policy.dimensions if getattr(context, name) is None
        )
        if missing:
            raise ValueError(
                "cannot fingerprint an incomplete authorization context; missing: "
                + ", ".join(missing)
            )
        return context_fingerprint(
            secret,
            "authorization_context",
            context._canonical_document(self.policy.dimensions),
        )
